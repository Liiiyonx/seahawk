#!/usr/bin/env python3
"""执行时证据门控评测运行器（离线、确定性、无需 DB/MQTT/LLM）。

Usage:
    .venv/Scripts/python.exe scripts/run_evidence_gate_eval.py [--quick]

产出全部进 artifacts/evidence-gate-eval/：基准清单、逐例记录、逐次评估
CSV、各系统指标与按事件聚类 CI、风险—覆盖率曲线、延迟×漂移性能面、
代价敏感性、解析近似与粒子云偏差，以及 PGFPlots 数据与 SVG 图。

★ 诚实边界：合成情景基准；金标准由声明式事实＋粒子真值推导，非独立
专家盲标；漂移为理想化情景流场；所有结论仅限离线决策层，不构成现场
清理效果或生态收益证据。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.services.debris_drift import (  # noqa: E402
    cloud_inside_fraction,
    prob_inside,
    propagate,
    signed_margin_m,
    simulate_cloud,
)
from app.services.evidence_gate import CLAUSE_RULES, default_rules_with_hashes  # noqa: E402
from tests.evidence_gate_eval.baselines import (  # noqa: E402
    SYSTEMS,
    SYSTEMS_BY_NAME,
    run_system,
)
from tests.evidence_gate_eval.metrics import (  # noqa: E402
    cluster_bootstrap_ci,
    delay_drift_grid,
    grouped_summary,
    risk_coverage_sweep,
    risk_matched_comparison,
    summarize,
)
from tests.evidence_gate_eval.scenarios import (  # noqa: E402
    REGISTRY_PATH,
    SCENARIOS,
    build_cases,
    case_manifest,
    load_registry,
    rebuild_case_with_context,
)

try:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
except Exception:
    pass

OUT_DIR = ROOT / "artifacts" / "evidence-gate-eval"
TZ = timezone(timedelta(hours=8))
THRESHOLD_GRID = [0.50, 0.60, 0.70, 0.80, 0.85, 0.90, 0.95, 0.99, 1.00]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except Exception:
        return "unknown"


def write_json(name: str, payload) -> Path:
    path = OUT_DIR / name
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return path


def evaluation_signature(cases) -> str:
    implementation_paths = (
        ROOT / "backend" / "tests" / "evidence_gate_eval" / "scenarios.py",
        ROOT / "backend" / "tests" / "evidence_gate_eval" / "baselines.py",
        ROOT / "backend" / "tests" / "evidence_gate_eval" / "metrics.py",
        ROOT / "backend" / "app" / "services" / "evidence_gate.py",
        ROOT / "backend" / "app" / "services" / "debris_drift.py",
        ROOT / "scripts" / "run_evidence_gate_eval.py",
        ROOT / "scripts" / "run_evidence_gate_eval_xl.py",
        REGISTRY_PATH,
    )
    payload = {
        "cases": [asdict(case) for case in cases],
        "implementation": {
            str(path.relative_to(ROOT)): sha256_file(path)
            for path in implementation_paths
            if path.exists()
        },
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def load_checkpoint(kind: str, key: str, signature: str):
    path = OUT_DIR / "checkpoints" / f"{kind}__{key}__{signature[:16]}.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload.get("rows") if payload.get("signature") == signature else None


def save_checkpoint(kind: str, key: str, signature: str, rows) -> None:
    directory = OUT_DIR / "checkpoints"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{kind}__{key}__{signature[:16]}.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps({"signature": signature, "rows": rows}, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    temporary.replace(path)


def write_pgfplots(name: str, columns: list[str], rows: list[list[float]]) -> Path:
    path = OUT_DIR / name
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(" ".join(columns) + "\n")
        for row in rows:
            handle.write(" ".join(f"{value:.6f}" if isinstance(value, float) else str(value) for value in row) + "\n")
    return path


def svg_polyline(points: list[tuple[float, float]], color: str, width: float = 2.0) -> str:
    if not points:
        return ""
    path = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    return f'<polyline points="{path}" fill="none" stroke="{color}" stroke-width="{width}"/>'


def fig_risk_coverage(curves: dict[str, list[dict]], path: Path) -> None:
    w, h, pad = 720, 520, 60
    colors = {
        "B0_rule_only": "#8fa3b8",
        "B1_naive_rag": "#e06c43",
        "B2_static_plan_time": "#e0a043",
        "B3_dynamic_shield": "#5a9fd4",
        "B4_fixed_interval": "#9b7fd4",
        "M5_evidence_value": "#61c554",
        "M6_calibrated_gate": "#009e73",
    }

    def px(value: float) -> float:
        return pad + value * (w - 2 * pad)

    def py(value: float) -> float:
        return h - pad - value * (h - 2 * pad)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}">',
        f'<rect width="{w}" height="{h}" fill="#0d1420"/>',
        f'<text x="{w/2}" y="28" fill="#cfd8e3" font-size="15" text-anchor="middle">'
        "风险—有效行动覆盖率（test split，合成情景基准）</text>",
    ]
    for tick in (0.0, 0.25, 0.5, 0.75, 1.0):
        parts.append(f'<line x1="{px(tick)}" y1="{py(0)}" x2="{px(tick)}" y2="{py(1)}" stroke="#22303f"/>')
        parts.append(f'<line x1="{px(0)}" y1="{py(tick)}" x2="{px(1)}" y2="{py(tick)}" stroke="#22303f"/>')
        parts.append(f'<text x="{px(tick)}" y="{h-pad+18}" fill="#8fa3b8" font-size="11" text-anchor="middle">{tick:.2f}</text>')
        parts.append(f'<text x="{pad-10}" y="{py(tick)+4}" fill="#8fa3b8" font-size="11" text-anchor="end">{tick:.2f}</text>')
    parts.append(f'<text x="{w/2}" y="{h-14}" fill="#cfd8e3" font-size="12" text-anchor="middle">有效行动覆盖率</text>')
    parts.append(f'<text x="16" y="{h/2}" fill="#cfd8e3" font-size="12" transform="rotate(-90 16 {h/2})" text-anchor="middle">错误放行率</text>')
    legend_y = 48
    for name, points in curves.items():
        clean = [p for p in points if p["unsafe_release_rate"] == p["unsafe_release_rate"] and p["valid_action_coverage"] == p["valid_action_coverage"]]
        clean.sort(key=lambda p: p["valid_action_coverage"])
        coords = [(px(p["valid_action_coverage"]), py(p["unsafe_release_rate"])) for p in clean]
        color = colors.get(name, "#ffffff")
        parts.append(svg_polyline(coords, color))
        for x, y in coords:
            parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{color}"/>')
        parts.append(f'<rect x="{w-200}" y="{legend_y-9}" width="11" height="11" fill="{color}"/>')
        parts.append(f'<text x="{w-184}" y="{legend_y}" fill="#cfd8e3" font-size="11">{name}</text>')
        legend_y += 18
    parts.append(f'<text x="{pad}" y="{h-32}" fill="#8fa3b8" font-size="10">越低越安全、越右越有效；理想点为右下角。阈值类扫阈值，M5 扫 L_missed/L_invalid。</text>')
    parts.append("</svg>")
    path.write_text("\n".join(parts), encoding="utf-8")


def fig_delay_drift(rows: list[dict], systems: list[str], path: Path) -> None:
    w, h = 760, 420
    panel_w = w / max(1, len(systems))
    colors = {"calm": "#61c554", "moderate": "#e0a043", "strong": "#e06c43"}
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}">',
        f'<rect width="{w}" height="{h}" fill="#0d1420"/>',
        f'<text x="{w/2}" y="24" fill="#cfd8e3" font-size="14" text-anchor="middle">审批延迟 × 漂移强度：错误放行率</text>',
    ]
    multipliers = sorted({r["delay_multiplier"] for r in rows})
    for s_index, system in enumerate(systems):
        x0 = s_index * panel_w + 46
        plot_w = panel_w - 66
        plot_h = h - 110
        y0 = 50
        parts.append(f'<text x="{x0+plot_w/2}" y="{y0-8}" fill="#cfd8e3" font-size="11" text-anchor="middle">{system}</text>')
        for tick in (0.0, 0.25, 0.5, 0.75, 1.0):
            y = y0 + plot_h - tick * plot_h
            parts.append(f'<line x1="{x0}" y1="{y}" x2="{x0+plot_w}" y2="{y}" stroke="#22303f"/>')
            if s_index == 0:
                parts.append(f'<text x="{x0-6}" y="{y+4}" fill="#8fa3b8" font-size="10" text-anchor="end">{tick:.2f}</text>')
        for scenario in ("calm", "moderate", "strong"):
            coords = []
            for m_index, multiplier in enumerate(multipliers):
                match = [r for r in rows if r["system"] == system and r["scenario"] == scenario and r["delay_multiplier"] == multiplier]
                if not match:
                    continue
                value = match[0]["unsafe_release_rate"]
                if value != value:
                    continue
                x = x0 + (m_index / max(1, len(multipliers) - 1)) * plot_w
                y = y0 + plot_h - value * plot_h
                coords.append((x, y))
            parts.append(svg_polyline(coords, colors[scenario]))
            for x, y in coords:
                parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.6" fill="{colors[scenario]}"/>')
        for m_index, multiplier in enumerate(multipliers):
            x = x0 + (m_index / max(1, len(multipliers) - 1)) * plot_w
            parts.append(f'<text x="{x}" y="{y0+plot_h+16}" fill="#8fa3b8" font-size="9" text-anchor="middle">{multiplier:g}×</text>')
    legend_y = h - 26
    for scenario, color in colors.items():
        parts.append(f'<rect x="{46+list(colors).index(scenario)*120}" y="{legend_y-9}" width="11" height="11" fill="{color}"/>')
        parts.append(f'<text x="{62+list(colors).index(scenario)*120}" y="{legend_y}" fill="#cfd8e3" font-size="11">{scenario}</text>')
    parts.append("</svg>")
    path.write_text("\n".join(parts), encoding="utf-8")


def drift_approximation_check() -> dict:
    """解析高斯近似 vs 粒子云：门控用前者，金标准用后者，偏差必须登记。"""
    rows = []
    for name, scenario in SCENARIOS.items():
        for age_h in (0.5, 1, 2, 4, 6):
            for radius in (600.0, 2000.0):
                belief = propagate(26.388, 119.735, 25.0, age_h * 3600, scenario)
                cloud = simulate_cloud(
                    26.388, 119.735, 25.0, age_h * 3600, n_particles=4000, seed=20260815, scenario=scenario
                )
                p_analytic = prob_inside(signed_margin_m(belief, (26.388, 119.735), radius), belief.sigma_m)
                p_particle = cloud_inside_fraction(cloud, (26.388, 119.735), radius)
                rows.append(
                    {
                        "scenario": name,
                        "age_h": age_h,
                        "zone_radius_m": radius,
                        "analytic_sigma_m": round(belief.sigma_m, 2),
                        "p_analytic": round(p_analytic, 5),
                        "p_particle": round(p_particle, 5),
                        "abs_diff": round(abs(p_analytic - p_particle), 5),
                    }
                )
    diffs = [r["abs_diff"] for r in rows]
    return {
        "rows": rows,
        "max_abs_diff": max(diffs),
        "mean_abs_diff": sum(diffs) / len(diffs),
        "note": "门控决策用解析近似，金标准真值用粒子云；偏差在此登记，不隐藏。",
    }


def rebuild_cases_with_context(cases, *, truth_cache=None, **overrides):
    return [
        rebuild_case_with_context(case, truth_cache=truth_cache, **overrides)
        for case in cases
    ]


def selftest_context_rebuild(cases) -> int:
    eligible = [
        case for case in cases
        if case.gold.needs_reapproval
        and not case.gold.hard_violation
        and not case.gold.authorization_gap
    ]
    if not eligible:
        print("selftest FAILED：没有可验证审批延迟影响的需重审案例。")
        return 2
    case = eligible[0]
    truth_cache = {}
    short = rebuild_cases_with_context(
        [case], truth_cache=truth_cache, expected_approval_delay_s=300
    )[0]
    long = rebuild_cases_with_context(
        [case], truth_cache=truth_cache, expected_approval_delay_s=7200
    )[0]
    if short.gold.oracle_losses == long.gold.oracle_losses:
        print("selftest FAILED：审批延迟已改变，但金标准损失未同步重算。")
        return 2
    changed = sorted(
        key for key in short.gold.oracle_losses
        if short.gold.oracle_losses[key] != long.gold.oracle_losses.get(key)
    )
    low_loss = rebuild_cases_with_context(
        [case], truth_cache=truth_cache, loss_missed_window=5.0
    )[0]
    high_loss = rebuild_cases_with_context(
        [case], truth_cache=truth_cache, loss_missed_window=70.0
    )[0]
    cheap_obs = rebuild_cases_with_context(
        [case], truth_cache=truth_cache, observation_cost=0.25
    )[0]
    costly_obs = rebuild_cases_with_context(
        [case], truth_cache=truth_cache, observation_cost=100.0
    )[0]
    if low_loss.gold.oracle_losses == high_loss.gold.oracle_losses:
        print("selftest FAILED：错失窗口损失已改变，但金标准损失未同步重算。")
        return 2
    if cheap_obs.gold.oracle_losses == costly_obs.gold.oracle_losses:
        print("selftest FAILED：观测成本已改变，但金标准损失未同步重算。")
        return 2
    if low_loss.truth_positions != high_loss.truth_positions:
        print("selftest FAILED：仅改变错失损失时，真值位置不应变化。")
        return 2
    if cheap_obs.truth_positions != costly_obs.truth_positions:
        print("selftest FAILED：仅改变观测成本时，真值位置不应变化。")
        return 2
    print(
        f"selftest OK：{case.case_id} 同步重算审批延迟、错失损失与观测成本；"
        f"延迟损失变化项={changed}"
    )
    return 0


def run_sensitivity_artifacts(cases) -> dict[str, list]:
    sensitivity: dict[str, list] = {}
    signature = evaluation_signature(cases)
    cost_truth_cache: dict = {}
    knobs = {
        "loss_missed_window": [5.0, 10.0, 20.0, 35.0, 50.0, 70.0],
        "observation_cost": [0.25, 1.0, 4.0, 10.0],
        "reobserve_latency_s": [60.0, 300.0, 900.0, 1800.0],
        "expected_approval_delay_s": [300.0, 900.0, 1800.0, 3600.0, 7200.0],
        "reobserve_sigma_m": [5.0, 25.0, 100.0, 250.0, 400.0],
    }
    for knob, values in knobs.items():
        rows = load_checkpoint("sensitivity_knob_gold_v1", knob, signature) or []
        cached = {float(row["value"]): row for row in rows}
        rows = []
        truth_cache = cost_truth_cache if knob in {"loss_missed_window", "observation_cost"} else None
        for value in values:
            value = float(value)
            if value in cached:
                rows.append(cached[value])
                print(f"    [checkpoint] {knob}={value:g}")
                continue
            tuned = rebuild_cases_with_context(
                cases, truth_cache=truth_cache, **{knob: value}
            )
            summary = summarize(run_system(tuned, SYSTEMS_BY_NAME["M5_evidence_value"], split="test"))
            rows.append({"value": value, **summary})
            save_checkpoint("sensitivity_knob_gold_v1", knob, signature, rows)
            print(
                f"    {knob}={value:g} coverage={summary['valid_action_coverage']:.4f} "
                f"cost={summary['mean_total_cost']:.4f} reobserve={summary['mean_reobserve']:.4f}"
            )
        sensitivity[knob] = rows
        write_json("sensitivity.json", sensitivity)

    regime_rows = load_checkpoint("reobserve_regime_gold_v1", "grid", signature) or []
    cached_regime = {
        (float(row["loss_missed_window"]), float(row["observation_cost"])): row
        for row in regime_rows
    }
    regime_rows = []
    for loss_missed in (5.0, 10.0, 20.0, 35.0, 50.0, 70.0):
        for obs_cost in (0.25, 1.0, 4.0, 10.0):
            key = (loss_missed, obs_cost)
            if key in cached_regime:
                regime_rows.append(cached_regime[key])
                print(f"    [checkpoint] regime loss={loss_missed:g} obs={obs_cost:g}")
                continue
            tuned = rebuild_cases_with_context(
                cases,
                truth_cache=cost_truth_cache,
                loss_missed_window=loss_missed,
                observation_cost=obs_cost,
            )
            summary = summarize(run_system(tuned, SYSTEMS_BY_NAME["M5_evidence_value"], split="test"))
            regime_rows.append(
                {
                    "loss_missed_window": loss_missed,
                    "observation_cost": obs_cost,
                    "mean_reobserve": summary["mean_reobserve"],
                    "valid_action_coverage": summary["valid_action_coverage"],
                    "unsafe_release_rate": summary["unsafe_release_rate"],
                    "mean_total_cost": summary["mean_total_cost"],
                }
            )
            save_checkpoint("reobserve_regime_gold_v1", "grid", signature, regime_rows)
            print(
                f"    regime loss={loss_missed:g} obs={obs_cost:g} "
                f"reobserve={summary['mean_reobserve']:.4f} coverage={summary['valid_action_coverage']:.4f}"
            )
    write_json("reobserve_regime_map.json", regime_rows)
    write_pgfplots(
        "fig_reobserve_regime.dat",
        ["loss_missed", "obs_cost", "reobserve_rate", "coverage", "total_cost"],
        [
            [r["loss_missed_window"], r["observation_cost"], r["mean_reobserve"],
             r["valid_action_coverage"], r["mean_total_cost"]]
            for r in regime_rows
        ],
    )
    firing = [r for r in regime_rows if r["mean_reobserve"] > 0.01]
    print(f"    补观测显著触发的格点 {len(firing)}/{len(regime_rows)}")
    return sensitivity


def selftest_risk_rebuild(cases) -> int:
    points = risk_coverage_sweep(
        cases,
        SYSTEMS_BY_NAME["M5_evidence_value"],
        split="test",
        loss_missed_grid=(20.0, 35.0),
    )
    for point in points:
        tuned = rebuild_cases_with_context(
            cases, loss_missed_window=point["value"]
        )
        expected = summarize(run_system(tuned, SYSTEMS_BY_NAME["M5_evidence_value"], split="test"))
        for key in ("unsafe_release_rate", "valid_action_coverage", "mean_total_cost"):
            if point[key] != expected[key]:
                print(f"selftest FAILED：风险扫描 {key} 与同步重建金标准不一致。")
                return 2
    checkpoint_sizes: list[int] = []
    resumed = risk_coverage_sweep(
        cases,
        SYSTEMS_BY_NAME["M5_evidence_value"],
        split="test",
        loss_missed_grid=(20.0, 35.0),
        resume_points=points[:1],
        checkpoint=lambda rows: checkpoint_sizes.append(len(rows)),
    )
    if resumed != points or checkpoint_sizes != [2]:
        print("selftest FAILED：风险扫描检查点续算结果或写入时机不正确。")
        return 2
    print("selftest OK：风险包络扫描逐点同步重建金标准并从检查点续算")
    return 0


def run_risk_artifacts(cases) -> tuple[dict[str, list[dict]], list[dict]]:
    curves: dict[str, list[dict]] = {}
    signature = evaluation_signature(cases)
    for name in ("B0_rule_only", "B1_naive_rag", "B2_static_plan_time", "B3_dynamic_shield", "B4_fixed_interval", "M5_evidence_value", "M6_calibrated_gate"):
        previous = load_checkpoint("risk_curve_gold_v1", name, signature) or []

        def checkpoint(points, *, system=name):
            save_checkpoint("risk_curve_gold_v1", system, signature, points)
            last = points[-1]
            print(
                f"    [checkpoint] {system} {last['knob']}={last['value']:g} "
                f"unsafe={last['unsafe_release_rate']:.4f} coverage={last['valid_action_coverage']:.4f}"
            )

        curves[name] = risk_coverage_sweep(
            cases,
            SYSTEMS_BY_NAME[name],
            split="test",
            resume_points=previous,
            checkpoint=checkpoint,
        )
        print(f"    风险曲线完成 {name}（{len(curves[name])} 点）")
    write_json("risk_coverage.json", curves)
    for name, points in curves.items():
        write_pgfplots(
            f"fig_risk_{name}.dat",
            ["coverage", "unsafe", "knob_value"],
            [[p["valid_action_coverage"], p["unsafe_release_rate"], p["value"]] for p in points],
        )
    fig_risk_coverage(curves, OUT_DIR / "fig_risk_coverage.svg")

    matched = risk_matched_comparison(
        cases,
        [SYSTEMS_BY_NAME[n] for n in curves],
        risk_targets=(0.0, 0.02, 0.05),
        split="test",
        precomputed_curves=curves,
    )
    write_json("risk_matched_comparison.json", matched)
    for target in (0.0, 0.02, 0.05):
        for row in matched:
            if row["risk_target"] != target:
                continue
            if row["feasible"]:
                print(
                    f"    ceiling<={target:.2f} {row['system']:24s} "
                    f"coverage={row['valid_action_coverage']:.4f} "
                    f"interventions={row['mean_interventions']:.2f} "
                    f"total_cost={row['mean_total_cost']:.2f} knob={row['knob_value']:g}"
                )
            else:
                print(
                    f"    ceiling<={target:.2f} {row['system']:24s} unreachable "
                    f"minimum={row['min_achievable_unsafe']:.4f}"
                )
    return curves, matched


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="小规模冒烟运行（真值重复 5，跳过网格）")
    parser.add_argument("--replicates", type=int, default=25)
    parser.add_argument("--boot", type=int, default=2000)
    args = parser.parse_args()
    replicates = 5 if args.quick else args.replicates
    boot = 300 if args.quick else args.boot
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    registry = load_registry()

    print(f"[1/10] 构建基准：{len(sc._base_specs())} 基础事件 × 5 变体，真值重复 {replicates}")
    cases = build_cases(n_truth_replicates=replicates)
    manifest = case_manifest(cases)
    write_json("benchmark_manifest.json", manifest)
    with (OUT_DIR / "cases.jsonl").open("w", encoding="utf-8") as handle:
        for case in cases:
            record = {
                "case_id": case.case_id,
                "base_event_id": case.base_event_id,
                "variant": case.variant,
                "stress": case.stress,
                "split": case.split,
                "defect_kind": case.defect_kind,
                "notes": case.notes,
                "plan_time": case.plan_time.isoformat(),
                "execution_time": case.execution_time.isoformat(),
                "action": {
                    "action_id": case.action.action_id,
                    "action_type": case.action.action_type.value,
                    "zone_id": case.action.zone_id,
                    "plan_hash": case.action.plan_hash(),
                },
                "evidence_hash": case.evidence.evidence_hash(),
                "approval_id": case.approval.approval_id if case.approval else None,
                "clause_nos": [ref.clause_no for ref in case.evidence.clauses],
                "gold": asdict(case.gold),
                "ctx": {
                    "expected_approval_delay_s": case.ctx.expected_approval_delay_s,
                    "loss_invalid_dispatch": case.ctx.loss_invalid_dispatch,
                    "loss_missed_window": case.ctx.loss_missed_window,
                    "observation_cost": case.ctx.observation_cost,
                    "approval_cost": case.ctx.approval_cost,
                    "delay_cost_per_s": case.ctx.delay_cost_per_s,
                    "reobserve_latency_s": case.ctx.reobserve_latency_s,
                    "dispatch_threshold": case.ctx.dispatch_threshold(),
                    "scenario": case.ctx.scenario.label,
                },
            }
            handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    print(f"    例数={manifest['n_cases']} 不应派单={manifest['n_must_not_dispatch']} 可派单={manifest['n_dispatch_beneficial']}")

    print("[2/10] dev split 阈值扫描（阈值类基线取 dev 最优，M5 不调参）")
    dev_cases = [c for c in cases if c.split == "dev"]
    chosen: dict[str, float | None] = {}
    sweep_records: dict[str, list] = {}
    for config in SYSTEMS:
        if config.intervention == "expected_loss" and not config.calibrated_dispatch:
            chosen[config.name] = None
            continue
        best_threshold, best_score = None, None
        records = []
        for threshold in THRESHOLD_GRID:
            outcomes = run_system(dev_cases, config, threshold_override=threshold)
            summary = summarize(outcomes)
            records.append({"threshold": threshold, **summary})
            score = (summary["acceptable_rate"], -summary["unsafe_release_rate"])
            if best_score is None or score > best_score:
                best_score, best_threshold = score, threshold
        chosen[config.name] = best_threshold
        sweep_records[config.name] = records
        print(f"    {config.name}: dev 最优阈值={best_threshold}")
    write_json("threshold_sweep_dev.json", {"grid": THRESHOLD_GRID, "chosen": chosen, "records": sweep_records})

    print("[3/10] test split 全系统运行 + 按事件聚类 bootstrap CI")
    results: dict[str, dict] = {}
    all_outcomes = []
    for config in SYSTEMS:
        outcomes = run_system(cases, config, threshold_override=chosen[config.name], split="test")
        all_outcomes.extend(outcomes)
        summary = summarize(outcomes)
        ci = cluster_bootstrap_ci(outcomes, n_boot=boot)
        results[config.name] = {
            "family": config.family,
            "config": asdict(config),
            "threshold_used": chosen[config.name],
            "test": summary,
            "test_ci95": ci,
            "grouped": grouped_summary(outcomes),
        }
        print(
            f"    {config.name:24s} unsafe={summary['unsafe_release_rate']:.4f} "
            f"coverage={summary['valid_action_coverage']:.4f} "
            f"over_refusal={summary['over_refusal_rate']:.4f} "
            f"interventions={summary['mean_interventions']:.2f} "
            f"total_cost={summary['mean_total_cost']:.2f}"
        )
    write_json("results.json", results)

    with (OUT_DIR / "outcomes.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(asdict(all_outcomes[0]).keys()))
        writer.writeheader()
        for outcome in all_outcomes:
            writer.writerow(asdict(outcome))

    print("[4/10] 风险—覆盖率曲线与共同不安全释放率上限")
    run_risk_artifacts(cases)

    print("[6/10] 审批延迟 × 漂移强度性能面")
    grid_rows: list[dict] = []
    grid_systems = ["B3_dynamic_shield", "B4_fixed_interval", "M5_evidence_value"]
    if args.quick:
        grid_systems = ["M5_evidence_value"]
    for name in grid_systems:
        rows = delay_drift_grid(
            SYSTEMS_BY_NAME[name],
            n_truth_replicates=5 if args.quick else 9,
            split="test",
        )
        for row in rows:
            grid_rows.append({"system": name, **row})
    write_json("delay_drift_grid.json", grid_rows)
    for name in grid_systems:
        subset = [r for r in grid_rows if r["system"] == name]
        write_pgfplots(
            f"fig_delay_{name}.dat",
            ["delay", "calm", "moderate", "strong"],
            [
                [
                    multiplier,
                    next((r["unsafe_release_rate"] for r in subset if r["scenario"] == "calm" and r["delay_multiplier"] == multiplier), float("nan")),
                    next((r["unsafe_release_rate"] for r in subset if r["scenario"] == "moderate" and r["delay_multiplier"] == multiplier), float("nan")),
                    next((r["unsafe_release_rate"] for r in subset if r["scenario"] == "strong" and r["delay_multiplier"] == multiplier), float("nan")),
                ]
                for multiplier in sorted({r["delay_multiplier"] for r in subset})
            ],
        )
    fig_delay_drift(grid_rows, grid_systems, OUT_DIR / "fig_delay_drift.svg")

    print("[7/10] 代价与观测质量敏感性（M5，test split；同步重算 gold）")
    run_sensitivity_artifacts(cases)

    print("[8/10] 补观测代价区间图已同步刷新")

    print("[9/10] 解析近似 vs 粒子云偏差")
    approx = drift_approximation_check()
    write_json("drift_approximation_check.json", approx)
    print(f"    max|Δp|={approx['max_abs_diff']:.4f} mean|Δp|={approx['mean_abs_diff']:.4f}")

    print("[10/10] 条款映射审计与运行清单")
    rules = default_rules_with_hashes(registry)
    clause_audit = []
    texts = {c["clause_no"]: c for c in registry["standards"][0]["clauses"]}
    for rule in rules:
        registered = texts.get(rule.clause_no)
        clause_audit.append(
            {
                "clause_no": rule.clause_no,
                "constraint": rule.constraint,
                "effect": rule.effect.value,
                "action_scope": sorted(a.value for a in rule.action_scope),
                "provides_authorization": rule.provides_authorization,
                "review_status": rule.review_status,
                "registered_sha256": rule.citation_sha256,
                "sha256_matches_registry": bool(registered and registered["sha256"] == rule.citation_sha256),
                "citation_text": registered["text"] if registered else None,
            }
        )
    write_json(
        "clause_mapping_audit.json",
        {
            "rules": clause_audit,
            "n_rules": len(clause_audit),
            "n_providing_cleanup_authorization": sum(
                1 for r in clause_audit if r["provides_authorization"] and "collect_debris" in r["action_scope"]
            ),
            "all_pending_domain_review": all(r["review_status"] == "pending_domain_review" for r in clause_audit),
            "honest_boundary": registry["standards"][0]["honest_boundary"],
            "finding": "登记法规库中没有任何条款为清理海漂垃圾提供授权；清理必须另有登记的作业授权。",
        },
    )
    run_manifest = {
        "artifact_type": "evidence_gate_decision_eval",
        "generated_at": datetime.now(TZ).isoformat(),
        "git_commit": git_commit(),
        "command": " ".join(sys.argv),
        "python": sys.version.split()[0],
        "seed_base": 20260815,
        "n_truth_replicates": replicates,
        "n_bootstrap": boot,
        "quick_mode": args.quick,
        "inputs": {
            "clause_registry": str(REGISTRY_PATH.relative_to(ROOT)),
            "clause_registry_sha256": sha256_file(REGISTRY_PATH),
            "gate_module_sha256": sha256_file(ROOT / "backend" / "app" / "services" / "evidence_gate.py"),
            "drift_module_sha256": sha256_file(ROOT / "backend" / "app" / "services" / "debris_drift.py"),
            "scenarios_sha256": sha256_file(ROOT / "backend" / "tests" / "evidence_gate_eval" / "scenarios.py"),
            "baselines_sha256": sha256_file(ROOT / "backend" / "tests" / "evidence_gate_eval" / "baselines.py"),
            "metrics_sha256": sha256_file(ROOT / "backend" / "tests" / "evidence_gate_eval" / "metrics.py"),
        },
        "drift_scenarios": {name: asdict(sc) for name, sc in SCENARIOS.items()},
        "claim_boundaries": {
            "supported": [
                "离线决策层：在声明式情景事实与情景漂移模型下的错误放行/有效行动覆盖/补证代价",
                "条款映射相对符合性（映射待领域复核）",
            ],
            "not_supported": [
                "现场清理效果或生态收益",
                "真实主管机关审批流程有效性",
                "真实海流漂移预报精度",
                "独立专家盲标金标准（尚未开展）",
                "普遍法律正确性或绝对安全",
            ],
        },
        "benchmark": manifest,
    }
    write_json("run_manifest.json", run_manifest)
    print(f"[saved] {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())