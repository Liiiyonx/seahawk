#!/usr/bin/env python3
"""E2 补全项：实测漂流压力分裂（measured-drift stress split）。

审稿风险 R6 是"金标签与门控同源"：位置真值由门控自己声明的漂移情景生成。
本脚本把**粒子真值的运动**换成由 NOAA GDP 拉格朗日浮标实测统计生成的 OU 漂移场
（平均流、涡动强度、积分时间尺度全部来自观测，见 backend/tests/evidence_gate_eval/measured_drift.py），
门控的信念模型按臂分别保持原声明情景 / 换入实测渐近扩散系数 / 换入实测色散曲线。
其余协议与 scripts/run_evidence_gate_eval_xl.py 完全一致：同一 120 事件基准、
同一 dev/test 划分、同一 dev 阈值选择规则、同一真值重复与按事件聚类的 bootstrap。

不修改原脚本与原产物：产物写入 artifacts/evidence-gate-drift-split/。
所有阶段按 (臂, 系统) 粒度落盘到 cache/，中断后重跑自动续算，--force 强制重算。

臂定义
    A  declared-truth control        真值=声明情景，信念=声明情景（复现 xl 主结果）
    B  measured x1.0, declared        真值=实测漂移，信念仍为声明情景（压力测试）
    C  measured x1.0, K_h from data   信念改为实测渐近扩散系数 σ_v²T（模型类不变）
    D  measured x1.0, OU belief        信念改为实测 OU 色散曲线（参数来自观测）
    E/F 同 B/D 但涡动强度 x0.5         处方—响应，避免单点结论
    G  measured x2.0, declared         更高一档压力（默认不跑）

Usage:
    .venv/Scripts/python.exe scripts/run_measured_drift_split.py [--quick] [--arms A,B,C,D,E,F]
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
import subprocess
import sys
import time
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

import numpy as np  # noqa: E402

from app.services import evidence_gate as eg  # noqa: E402
from app.services.debris_drift import (  # noqa: E402
    KH_RANGE,
    DriftScenario,
    PositionBelief,
    propagate,
)
from run_evidence_gate_eval_xl import DEV_EVENTS, COUNTS, xl_base_specs  # noqa: E402
from tests.evidence_gate_eval import baselines as bl  # noqa: E402
from tests.evidence_gate_eval import measured_drift as md  # noqa: E402
from tests.evidence_gate_eval import scenarios as sc  # noqa: E402
from tests.evidence_gate_eval.metrics import (  # noqa: E402
    cluster_bootstrap_ci,
    grouped_summary,
    summarize,
)
from tests.evidence_gate_eval.scenarios import rebuild_case_with_context  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

OUT_DIR = ROOT / "artifacts" / "evidence-gate-drift-split"
CACHE = OUT_DIR / "cache"
XL_DIR = ROOT / "artifacts" / "evidence-gate-eval-xl"
CSV_PATH = ROOT / "artifacts" / "drift-drifter-validation" / "drifter_cn_2023.csv"
TZ = timezone(timedelta(hours=8))
THRESHOLD_GRID = [0.50, 0.60, 0.70, 0.80, 0.85, 0.90, 0.95, 0.99, 1.00]
SWEEP_THRESHOLD_GRID = [0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99, 1.0]
SWEEP_LOSS_GRID = [2.0, 5.0, 10.0, 20.0, 35.0, 50.0, 70.0, 90.0]
DOSE_STRESS = (0.25, 0.5, 1.0, 2.0)
DOSE_SYSTEMS = ("B2_static_plan_time", "B3_dynamic_shield", "M5_evidence_value")
# 只有主对比臂跑风险—覆盖率扫描（对照臂 A 直接复用 xl 已算好的同协议产物）
SWEEP_ARMS = {"B", "D"}
SWEEP_SYSTEMS = (
    "B2_static_plan_time",
    "B3_dynamic_shield",
    "B4_fixed_interval",
    "M5_evidence_value",
    "M6_calibrated_gate",
)
RISK_TARGETS = (0.0, 0.02, 0.05)
CACHE_SIGNATURE: str | None = None
ARM_SYSTEMS = tuple(c.name for c in bl.SYSTEMS)
XL_HEADLINE = {"B2_static_plan_time": 0.3229, "B3_dynamic_shield": 0.0128, "M5_evidence_value": 0.0048}
OUTCOME_COLUMNS = (
    "system", "case_id", "base_event_id", "variant", "split", "replicate",
    "initial_decision", "final_decision", "interventions", "reobserve_count", "reapprove_count",
    "added_latency_s", "total_cost", "p_valid_at_decision", "true_inside", "legal_gap",
    "beneficial_achievable", "unsafe_release", "missed_beneficial", "acceptable", "matches_ideal",
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except Exception:
        return "unknown"


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def write_json(name: str, payload: Any, directory: Path | None = None) -> Path:
    directory = directory or OUT_DIR
    path = directory / name
    write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return path


def load_cache(kind: str, *tags: str) -> Any | None:
    if CACHE_SIGNATURE is None:
        return None
    path = CACHE / f"{kind}_{'__'.join(tags)}.json"
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return payload if payload.get("signature") == CACHE_SIGNATURE else None


def save_cache(payload: Any, kind: str, *tags: str) -> None:
    cached = dict(payload)
    cached["signature"] = CACHE_SIGNATURE
    write_text_atomic(
        CACHE / f"{kind}_{'__'.join(tags)}.json",
        json.dumps(cached, ensure_ascii=False, default=str),
    )


def build_cache_signature(params: md.MeasuredDrift, *, replicates: int, bootstrap: int) -> str:
    implementation_paths = (
        Path(__file__),
        ROOT / "scripts" / "run_evidence_gate_eval_xl.py",
        ROOT / "backend" / "tests" / "evidence_gate_eval" / "measured_drift.py",
        ROOT / "backend" / "tests" / "evidence_gate_eval" / "scenarios.py",
        ROOT / "backend" / "tests" / "evidence_gate_eval" / "baselines.py",
        ROOT / "backend" / "tests" / "evidence_gate_eval" / "metrics.py",
        ROOT / "backend" / "app" / "services" / "evidence_gate.py",
        ROOT / "backend" / "app" / "services" / "debris_drift.py",
        sc.REGISTRY_PATH,
    )
    payload = {
        "replicates": replicates,
        "bootstrap": bootstrap,
        "base_specs": xl_base_specs(),
        "measured_drift": asdict(params),
        "drifter_csv_sha256": sha256_file(CSV_PATH),
        "xl_arm_inputs": {
            name: sha256_file(XL_DIR / name)
            for name in ("results.json", "threshold_sweep_dev.json", "risk_coverage.json")
            if (XL_DIR / name).exists()
        },
        "implementation": {
            str(path.relative_to(ROOT)): sha256_file(path)
            for path in implementation_paths
            if path.exists()
        },
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- 信念模型变体

def make_ou_propagate(params: md.MeasuredDrift) -> Callable[..., PositionBelief]:
    """把 propagate 换成"实测平均流平流 + 实测 OU 单轴色散"，模型结构不变、参数进数据。"""

    def _propagate(lat: float, lon: float, sigma0_m: float, age_s: float,
                   scenario: DriftScenario | None = None, *args, **kwargs) -> PositionBelief:
        age_s = max(0.0, float(age_s))
        east = params.mean_u_mps * age_s
        north = params.mean_v_mps * age_s
        return PositionBelief(
            lat=lat + north / md.M_PER_DEG_LAT,
            lon=lon + east / md.m_per_deg_lon(lat),
            sigma_m=math.sqrt(sigma0_m**2 + params.sigma_ou_axis_m(age_s) ** 2),
            age_s=age_s,
            displacement_m=math.hypot(east, north),
        )

    return _propagate


def scenario_from_data(params: md.MeasuredDrift) -> DriftScenario:
    """同一 DriftScenario 模型类内，把扩散系数换成实测渐近值 σ_v²T、平流换成实测平均流。"""
    kh = params.kh_ou_m2s
    return DriftScenario(
        current_speed_mps=params.mean_speed_mps,
        current_dir_deg=params.mean_dir_deg,
        wind_speed_mps=0.0,
        wind_from_deg=135.0,
        windage_range=(0.0, 0.0),
        kh_range=(kh, kh),
        wind_deflect_deg=0.0,
        label="measured_gdp_kh",
    )


# ---------------------------------------------------------------- 评测主体（与 xl 同规则）

def dev_thresholds(cases: list[sc.ScenarioCase], label: str, *, force: bool) -> tuple[dict, dict, str]:
    """阈值类系统在 dev split 上按 (acceptable_rate, -unsafe) 取最优——与 xl 完全同规则。"""
    cached = None if force else load_cache("devsweep", label)
    if cached and cached.get("replicates") == len(cases[0].truth_seeds):
        print(f"    dev 阈值沿用缓存 {label}：{cached['chosen']}")
        return cached["chosen"], cached["records"], "cache"
    chosen: dict[str, float | None] = {}
    records: dict[str, list] = {}
    for config in bl.SYSTEMS:
        if config.intervention == "expected_loss" and not config.calibrated_dispatch:
            chosen[config.name] = None
            continue
        hit = None if force else load_cache("devsys", label, config.name)
        if hit:
            chosen[config.name] = hit["chosen"]
            records[config.name] = hit["records"]
            print(f"    dev 阈值沿用缓存 {config.name}: {hit['chosen']}")
            continue
        best_threshold, best_score, rows = None, None, []
        for threshold in THRESHOLD_GRID:
            summary = summarize(bl.run_system(cases, config, threshold_override=threshold, split="dev"))
            rows.append({"threshold": threshold, **summary})
            score = (summary["acceptable_rate"], -summary["unsafe_release_rate"])
            if best_score is None or score > best_score:
                best_score, best_threshold = score, threshold
        chosen[config.name] = best_threshold
        records[config.name] = rows
        save_cache({"chosen": best_threshold, "records": rows}, "devsys", label, config.name)
        print(f"    dev 最优阈值 {config.name}: {best_threshold}")
    payload = {"chosen": chosen, "records": records, "replicates": len(cases[0].truth_seeds)}
    save_cache(payload, "devsweep", label)
    return chosen, records, "computed"


def system_outcomes(cases, config, threshold, label, name, *, force):
    """单系统 test split 结局，带磁盘缓存；返回 (results_entry, 逐例 csv 路径)."""
    csv_path = CACHE / f"outcomes_{label}__{name}.csv.gz"
    hit = None if force else load_cache("testsys", label, name)
    csv_sha256 = sha256_file(csv_path) if csv_path.exists() else None
    if (
        hit
        and hit.get("boot") is not None
        and csv_sha256 is not None
        and hit.get("csv_sha256") == csv_sha256
    ):
        print(f"    [cache] {name:24s} unsafe={hit['entry']['test']['unsafe_release_rate']:.4f} "
              f"coverage={hit['entry']['test']['valid_action_coverage']:.4f}")
        return hit["entry"]
    outcomes = bl.run_system(cases, config, threshold_override=threshold, split="test")
    temporary_csv = csv_path.with_name(csv_path.name + ".tmp")
    with gzip.open(temporary_csv, "wt", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(OUTCOME_COLUMNS), extrasaction="ignore")
        writer.writeheader()
        for row in outcomes:
            writer.writerow(asdict(row))
    temporary_csv.replace(csv_path)
    summary = summarize(outcomes)
    entry = {
        "family": config.family,
        "threshold_used": threshold,
        "test": summary,
        "test_ci95": cluster_bootstrap_ci(outcomes, n_boot=BOOT),
        "grouped": grouped_summary(outcomes),
    }
    save_cache(
        {"entry": entry, "boot": BOOT, "csv_sha256": sha256_file(csv_path)},
        "testsys", label, name,
    )
    print(f"    {name:24s} unsafe={summary['unsafe_release_rate']:.4f} "
          f"coverage={summary['valid_action_coverage']:.4f} "
          f"over_refusal={summary['over_refusal_rate']:.4f} accept={summary['acceptable_rate']:.4f} "
          f"interventions={summary['mean_interventions']:.2f} cost={summary['mean_total_cost']:.2f}")
    return entry


BOOT = 2000  # 由 main() 按参数覆写，供缓存标记使用


def sweep_points(cases: list[sc.ScenarioCase], name: str, label: str, *, force: bool) -> list[dict[str, Any]]:
    """共同不安全释放率上限曲线；代价扫描同步重建 oracle 金标准。"""
    hit = None if force else load_cache("curve_gold_v2", label, name)
    if hit:
        print(f"    [cache] 风险曲线 {name}")
        return hit["points"]
    config = bl.SYSTEMS_BY_NAME[name]
    points: list[dict[str, Any]] = []
    keep = ("unsafe_release_rate", "valid_action_coverage", "over_refusal_rate",
            "mean_interventions", "mean_total_cost")
    if config.intervention == "expected_loss" and not config.calibrated_dispatch:
        truth_cache = {}
        for loss_missed in SWEEP_LOSS_GRID:
            tuned = [
                rebuild_case_with_context(
                    c,
                    truth_cache=truth_cache,
                    loss_missed_window=float(loss_missed),
                )
                for c in cases
            ]
            summary = summarize(bl.run_system(tuned, config, split="test"))
            points.append({"knob": "loss_missed_window", "value": float(loss_missed),
                           **{k: summary[k] for k in keep}})
    else:
        for threshold in SWEEP_THRESHOLD_GRID:
            summary = summarize(bl.run_system(cases, config, threshold_override=float(threshold), split="test"))
            points.append({"knob": "dispatch_threshold", "value": float(threshold),
                           **{k: summary[k] for k in keep}})
    save_cache({"points": points}, "curve_gold_v2", label, name)
    return points


def matched_from_points(points: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """共同不安全释放率上限内取最高覆盖率；系统相关分母，不作等风险因果对比。"""
    out: dict[str, dict[str, Any]] = {}
    for target in RISK_TARGETS:
        feasible = [
            p for p in points
            if math.isfinite(p["unsafe_release_rate"]) and p["unsafe_release_rate"] <= target + 1e-9
        ]
        if not feasible:
            out[str(target)] = {
                "feasible": False,
                "min_achievable_unsafe": min(
                    (p["unsafe_release_rate"] for p in points if math.isfinite(p["unsafe_release_rate"])),
                    default=float("nan"),
                ),
            }
            continue
        best = max(feasible, key=lambda p: (p["valid_action_coverage"], -p["mean_total_cost"]))
        out[str(target)] = {"feasible": True, **best}
    return out


def reproduction_check(results: dict[str, dict]) -> dict[str, Any]:
    """对照臂 A 必须复现 xl 已发表的主结果，否则说明注入污染了公共路径。

    两条独立判据：①与 `evidence-gate-eval-xl/results.json` 的**全精度**值逐位比较（真正的
    公共路径污染检测，阈值 1e-9）；②与稿件表 I 的**四舍五入**值比较，必须落在取整栅格内。
    只比栅格会漏掉小偏差，只比全精度则会因稿件取整而误报不一致——两者都要。
    """
    xl_full: dict[str, float] = {}
    xl_path = XL_DIR / "results.json"
    if xl_path.exists():
        payload = json.loads(xl_path.read_text(encoding="utf-8"))
        for name, entry in payload.items():
            block = entry.get("test", entry) if isinstance(entry, dict) else {}
            if isinstance(block, dict) and isinstance(block.get("unsafe_release_rate"), (int, float)):
                xl_full[name] = float(block["unsafe_release_rate"])
    out: dict[str, Any] = {}
    for name, table_value in XL_HEADLINE.items():
        actual = results[name]["test"]["unsafe_release_rate"]
        expected = xl_full.get(name)
        grid = 0.5 * 10.0 ** -len(repr(float(table_value)).split(".", 1)[1])
        out[name] = {
            "xl_table_rounded": table_value,
            "xl_full_precision": expected,
            "arm_A_unsafe_release_rate": actual,
            "abs_diff_vs_full": (abs(actual - expected) if expected is not None else None),
            "bitwise_match": bool(expected is not None and abs(actual - expected) < 1e-9),
            "table_grid_match": bool(abs(actual - table_value) <= grid),
        }
    return out


ARM_DEFS: dict[str, tuple[str, str, str, float]] = {
    "A": ("declared-truth control", "declared", "declared", 1.0),
    "B": ("measured drift x1.0, declared belief", "measured", "declared", 1.0),
    "C": ("measured drift x1.0, K_h from buoy data", "measured", "kh", 1.0),
    "D": ("measured drift x1.0, OU belief from buoy data", "measured", "ou", 1.0),
    "E": ("measured drift x0.5, declared belief", "measured", "declared", 0.5),
    "F": ("measured drift x0.5, OU belief", "measured", "ou", 0.5),
    "G": ("measured drift x2.0, declared belief", "measured", "declared", 2.0),
}


def run_arm(
    label: str,
    params: md.MeasuredDrift,
    *,
    replicates: int,
    boot: int,
    force: bool,
) -> dict[str, Any]:
    description, truth, belief, stress = ARM_DEFS[label]
    started = time.time()
    print(f"\n=== arm {label}: {description} ===")

    orig_sc_sim, orig_bl_sim = sc.simulate_cloud, bl.simulate_cloud
    orig_bl_prop, orig_eg_prop = bl.propagate, eg.propagate
    if truth == "measured":
        def cloud_measured(lat, lon, sigma0_m, age_s, *, n_particles=2000, dt_s=600.0,
                           seed=20260815, scenario=None):
            return md.simulate_cloud_measured(
                params, lat, lon, sigma0_m, age_s, n_particles=n_particles, dt_s=dt_s,
                seed=seed, scenario=scenario, stress_scale=stress,
            )

        sc.simulate_cloud = cloud_measured
        bl.simulate_cloud = cloud_measured
    if belief == "ou":
        bl.propagate = make_ou_propagate(params)
        eg.propagate = bl.propagate

    try:
        cases = sc.build_cases(n_truth_replicates=replicates, dev_events=DEV_EVENTS)
        if belief in {"kh", "ou"}:
            data_scenario = scenario_from_data(params)
            # 实测真值忽略 scenario；此处只替换门控信念，已有 gold 仍对应同一真值。
            cases = [replace(c, ctx=replace(c.ctx, scenario=data_scenario)) for c in cases]
        manifest = sc.case_manifest(cases)

        if label == "A":
            xl_sweep = json.loads((XL_DIR / "threshold_sweep_dev.json").read_text(encoding="utf-8"))
            chosen, sweep_dev, dev_source = xl_sweep["chosen"], xl_sweep["records"], "evidence-gate-eval-xl"
            print(f"    dev 阈值直接复用 xl 同协议产物：{chosen}")
        else:
            chosen, sweep_dev, dev_source = dev_thresholds(cases, label, force=force)

        results = {}
        for name in ARM_SYSTEMS:
            results[name] = system_outcomes(cases, bl.SYSTEMS_BY_NAME[name], chosen.get(name),
                                            label, name, force=force)

        curves: dict[str, list] = {}
        matched: dict[str, dict] = {}
        if label in SWEEP_ARMS:
            for name in SWEEP_SYSTEMS:
                curves[name] = sweep_points(cases, name, label, force=force)
                matched[name] = matched_from_points(curves[name])
        elif label == "A" and (XL_DIR / "risk_coverage.json").exists():
            xl_curves = json.loads((XL_DIR / "risk_coverage.json").read_text(encoding="utf-8"))
            if isinstance(xl_curves, dict):
                for name, points in xl_curves.items():
                    if isinstance(points, list):
                        curves[f"xl:{name}"] = points
                        matched[f"xl:{name}"] = matched_from_points(points)
                dev_source += " + xl risk_coverage.json"

        b2 = results["B2_static_plan_time"]["test"]["unsafe_release_rate"]
        b3 = results["B3_dynamic_shield"]["test"]["unsafe_release_rate"]
        m5 = results["M5_evidence_value"]["test"]["unsafe_release_rate"]
        arm: dict[str, Any] = {
            "label": label,
            "description": description,
            "truth": truth,
            "belief": belief,
            "stress_scale": stress,
            "truth_replicates": replicates,
            "bootstrap": boot,
            "cache_signature": CACHE_SIGNATURE,
            "dev_threshold_source": dev_source,
            "seconds": round(time.time() - started, 1),
            "threshold_chosen_on_dev": chosen,
            "dev_sweep": sweep_dev,
            "benchmark": manifest,
            "results": results,
            "risk_coverage_curves": curves,
            "risk_matched": matched,
            "headline": {
                "unsafe_B2_plan_time": b2,
                "unsafe_B3_exec_time": b3,
                "unsafe_M5_expected_loss": m5,
                "ratio_B2_over_B3": round(b2 / b3, 2) if b3 and math.isfinite(b3) and b3 > 0 else None,
                "ratio_B2_over_M5": round(b2 / m5, 2) if m5 and math.isfinite(m5) and m5 > 0 else None,
                "coverage_B2": results["B2_static_plan_time"]["test"]["valid_action_coverage"],
                "coverage_B3": results["B3_dynamic_shield"]["test"]["valid_action_coverage"],
                "coverage_M5": results["M5_evidence_value"]["test"]["valid_action_coverage"],
                "coverage_M5_ci95": results["M5_evidence_value"]["test_ci95"]["valid_action_coverage"],
                "unsafe_M5_ci95": results["M5_evidence_value"]["test_ci95"]["unsafe_release_rate"],
                "mean_interventions_M5": results["M5_evidence_value"]["test"]["mean_interventions"],
                "denominator_beneficial": results["M5_evidence_value"]["test"]["denominator_beneficial"],
                "denominator_unsafe": results["M5_evidence_value"]["test"]["denominator_unsafe"],
                "n_beneficial_cases": manifest["n_dispatch_beneficial"],
                "n_must_not_cases": manifest["n_must_not_dispatch"],
            },
        }
        if label == "A":
            arm["reproduction_vs_xl"] = reproduction_check(results)
            print(f"    复现检查 vs xl: {arm['reproduction_vs_xl']}")
        print(
            f"    B2={b2:.4f} B3={b3:.4f} M5={m5:.4f} 倍数={arm['headline']['ratio_B2_over_B3']} "
            f"cov_M5={arm['headline']['coverage_M5']:.4f} gold_beneficial="
            f"{manifest['n_dispatch_beneficial']}/{manifest['n_cases']} 耗时 {arm['seconds']}s"
        )
        return arm
    finally:
        sc.simulate_cloud, bl.simulate_cloud = orig_sc_sim, orig_bl_sim
        bl.propagate, eg.propagate = orig_bl_prop, orig_eg_prop


def refresh_arm_risk(label: str, params: md.MeasuredDrift, arm: dict[str, Any], *, force: bool) -> dict[str, Any]:
    """保留主结果，只按同步重建金标准的代价扫描刷新风险曲线。"""
    _, truth, belief, stress = ARM_DEFS[label]
    started = time.time()
    orig_sc_sim, orig_bl_sim = sc.simulate_cloud, bl.simulate_cloud
    orig_bl_prop, orig_eg_prop = bl.propagate, eg.propagate
    if truth == "measured":
        def cloud_measured(lat, lon, sigma0_m, age_s, *, n_particles=2000, dt_s=600.0,
                           seed=20260815, scenario=None):
            return md.simulate_cloud_measured(
                params, lat, lon, sigma0_m, age_s, n_particles=n_particles, dt_s=dt_s,
                seed=seed, scenario=scenario, stress_scale=stress,
            )

        sc.simulate_cloud = cloud_measured
        bl.simulate_cloud = cloud_measured
    if belief == "ou":
        bl.propagate = make_ou_propagate(params)
        eg.propagate = bl.propagate
    try:
        cases = sc.build_cases(n_truth_replicates=arm["truth_replicates"], dev_events=DEV_EVENTS)
        if belief in {"kh", "ou"}:
            data_scenario = scenario_from_data(params)
            # 实测真值忽略 scenario；此处只替换门控信念，已有 gold 仍对应同一真值。
            cases = [replace(c, ctx=replace(c.ctx, scenario=data_scenario)) for c in cases]
        curves = {name: sweep_points(cases, name, label, force=force) for name in SWEEP_SYSTEMS}
        arm["risk_coverage_curves"] = curves
        arm["risk_matched"] = {name: matched_from_points(points) for name, points in curves.items()}
        arm["risk_curve_rebuild"] = {
            "cache_namespace": "curve_gold_v2",
            "cache_signature": CACHE_SIGNATURE,
            "gold_rebuild": "loss_missed_window changes rebuild oracle gold and truth positions",
            "seconds": round(time.time() - started, 1),
        }
        return arm
    finally:
        sc.simulate_cloud, bl.simulate_cloud = orig_sc_sim, orig_bl_sim
        bl.propagate, eg.propagate = orig_bl_prop, orig_eg_prop


def dose_cell(params: md.MeasuredDrift, stress: float, belief: str, *, replicates: int,
              force: bool) -> list[dict[str, Any]]:
    tag = f"x{stress:g}_{belief}"
    hit = None if force else load_cache("dose", tag)
    if hit:
        print(f"    [cache] 处方格点 {tag}")
        return hit["rows"]
    orig_sc_sim, orig_bl_sim = sc.simulate_cloud, bl.simulate_cloud
    orig_bl_prop, orig_eg_prop = bl.propagate, eg.propagate

    def cloud(lat, lon, sigma0_m, age_s, *, n_particles=2000, dt_s=600.0, seed=20260815, scenario=None):
        return md.simulate_cloud_measured(
            params, lat, lon, sigma0_m, age_s, n_particles=n_particles, dt_s=dt_s,
            seed=seed, scenario=scenario, stress_scale=stress,
        )

    sc.simulate_cloud = cloud
    bl.simulate_cloud = cloud
    try:
        if belief == "ou":
            bl.propagate = make_ou_propagate(params)
            eg.propagate = bl.propagate
        cases = sc.build_cases(n_truth_replicates=replicates, dev_events=DEV_EVENTS)
        if belief == "ou":
            data_scenario = scenario_from_data(params)
            # 实测真值忽略 scenario；此处只替换门控信念，已有 gold 仍对应同一真值。
            cases = [replace(c, ctx=replace(c.ctx, scenario=data_scenario)) for c in cases]
        rows: list[dict[str, Any]] = []
        for name in DOSE_SYSTEMS:
            config = bl.SYSTEMS_BY_NAME[name]
            summary = summarize(bl.run_system(cases, config, split="test"))
            rows.append({"stress_scale": stress, "belief": belief, "system": name,
                         "n_truth_replicates": replicates, "cache_signature": CACHE_SIGNATURE, **{
                             k: summary[k] for k in (
                                 "unsafe_release_rate", "valid_action_coverage", "over_refusal_rate",
                                 "acceptable_rate", "mean_total_cost", "denominator_unsafe",
                                 "denominator_beneficial")}})
            print(f"    stress={stress:g} belief={belief:8s} {name:22s} "
                  f"unsafe={summary['unsafe_release_rate']:.4f} cov={summary['valid_action_coverage']:.4f}")
        save_cache({"rows": rows}, "dose", tag)
        return rows
    finally:
        sc.simulate_cloud, bl.simulate_cloud = orig_sc_sim, orig_bl_sim
        bl.propagate, eg.propagate = orig_bl_prop, orig_eg_prop


def dose_grid(params: md.MeasuredDrift, *, replicates: int, force: bool) -> list[dict[str, Any]]:
    """处方—响应：涡动强度倍数 × 信念来源，只看 B2/B3/M5 的错误放行率与覆盖率。"""
    rows: list[dict[str, Any]] = []
    for stress in DOSE_STRESS:
        for belief in ("declared", "ou"):
            rows.extend(dose_cell(params, stress, belief, replicates=replicates, force=force))
    return rows


def paper_citation_audit(params: md.MeasuredDrift) -> dict[str, Any]:
    """论文正文引用的"实测弥散是声明情景的 9.5–16.6 倍"按时间严格匹配后重算。"""
    declared = DriftScenario()
    spread2 = sum(v * v for v in declared.velocity_spread())
    kh_mean = sum(KH_RANGE) / 2.0
    rows: dict[str, Any] = {}
    for key, row in params.validation.items():
        tau = row["lag_h"] * 3600.0
        model = math.sqrt(2 * kh_mean * tau + spread2 * tau * tau)
        legacy = params.validation_index_lag.get(key, {}).get("observed_rms_m_index_lag_legacy")
        rows[key] = {
            "declared_calm_sigma_m": round(model, 1),
            "strict_time_matched_ratio": round(row["observed_rms_m"] / model, 2),
            "legacy_index_lag_ratio": round(legacy / model, 2) if legacy else None,
            "legacy_over_strict": params.validation_index_lag.get(key, {}).get("inflation_vs_strict"),
        }
    strict = [v["strict_time_matched_ratio"] for v in rows.values() if v["strict_time_matched_ratio"]]
    legacy = [v["legacy_index_lag_ratio"] for v in rows.values() if v["legacy_index_lag_ratio"]]
    published_lags = ("24h", "48h", "96h", "192h")  # scripts/validate_drift_drifters.py LAGS=[4,8,16,32] × 6h
    pub_strict = [rows[k]["strict_time_matched_ratio"] for k in published_lags if k in rows]
    pub_legacy = [rows[k]["legacy_index_lag_ratio"] for k in published_lags if k in rows]
    return {
        "per_lag": rows,
        "published_lag_subset": list(published_lags),
        "strict_range_published_lags": [min(pub_strict), max(pub_strict)],
        "legacy_range_published_lags": [min(pub_legacy), max(pub_legacy)],
        "strict_range_all_lags": [min(strict), max(strict)],
        "legacy_range_all_lags": [min(legacy), max(legacy)],
        "published_text_range": [9.5, 16.6],
        "fixes_needed": [
            "main_v4.tex: 9.5--16.6x -> 9.6--13.8x（时间戳严格匹配）",
            "extended_abstract_v4.tex: 同上",
            "fixes needed: '4,070 fixes' 属全部 22 条轨迹；参与统计的是 17 条 / 3,927 点",
        ],
        "note": (
            "旧口径 scripts/validate_drift_drifters.py 按数组索引取滞后，缺测（最长 738 h 间隔）"
            "使短滞后位移被当作 6 h 位移，系统性高估实测弥散；按时间戳严格匹配后同一滞后集合的上界下降。"
        ),
    }


def arm_view(arm: dict[str, Any]) -> dict[str, Any]:
    """汇总里只留主结果，逐系统明细留在 arm_X.json，避免单个 summary 过大。"""
    return {
        "description": arm["description"],
        "truth": arm["truth"],
        "belief": arm["belief"],
        "stress_scale": arm["stress_scale"],
        "cache_signature": arm.get("cache_signature"),
        "headline": arm["headline"],
        "benchmark": arm["benchmark"],
        "threshold_chosen_on_dev": arm["threshold_chosen_on_dev"],
        "risk_matched": arm["risk_matched"],
        "systems": {name: {"test": res["test"], "test_ci95": res["test_ci95"],
                           "threshold_used": res["threshold_used"]}
                    for name, res in arm["results"].items()},
        "seconds": arm["seconds"],
        **({"risk_curve_rebuild": arm["risk_curve_rebuild"]} if "risk_curve_rebuild" in arm else {}),
        **({"reproduction_vs_xl": arm["reproduction_vs_xl"]} if "reproduction_vs_xl" in arm else {}),
    }


def write_system_summary(arms: dict[str, Any]) -> None:
    """逐臂逐系统登记点估计、聚类 CI 与分母，避免只在正文保留部分系统。"""
    fields = [
        "arm", "truth", "belief", "stress_scale", "system", "threshold_used",
        "unsafe_release_rate", "unsafe_ci95_lo", "unsafe_ci95_hi",
        "valid_action_coverage", "coverage_ci95_lo", "coverage_ci95_hi",
        "mean_total_cost", "mean_interventions", "denominator_unsafe",
        "denominator_beneficial", "n_evaluations",
    ]
    with (OUT_DIR / "arm_system_summary.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for label, arm in arms.items():
            for name, result in arm["results"].items():
                test = result["test"]
                ci = result.get("test_ci95", {})
                unsafe_ci = ci.get("unsafe_release_rate", {})
                coverage_ci = ci.get("valid_action_coverage", {})
                writer.writerow({
                    "arm": label,
                    "truth": arm["truth"],
                    "belief": arm["belief"],
                    "stress_scale": arm["stress_scale"],
                    "system": name,
                    "threshold_used": result.get("threshold_used"),
                    "unsafe_release_rate": test["unsafe_release_rate"],
                    "unsafe_ci95_lo": unsafe_ci.get("lo", ""),
                    "unsafe_ci95_hi": unsafe_ci.get("hi", ""),
                    "valid_action_coverage": test["valid_action_coverage"],
                    "coverage_ci95_lo": coverage_ci.get("lo", ""),
                    "coverage_ci95_hi": coverage_ci.get("hi", ""),
                    "mean_total_cost": test["mean_total_cost"],
                    "mean_interventions": test["mean_interventions"],
                    "denominator_unsafe": test["denominator_unsafe"],
                    "denominator_beneficial": test["denominator_beneficial"],
                    "n_evaluations": test["n_evaluations"],
                })


def build_report(arms: dict[str, Any], dose: list[dict[str, Any]], audit: dict[str, Any],
                 drift_manifest: dict[str, Any]) -> str:
    fit = drift_manifest
    lines = ["# 实测漂流压力分裂（E2 补全项）结果登记", ""]
    lines += [
        "## 实测漂移场",
        f"- 浮标数据：{fit['n_trajectories_used']} 条轨迹 / {fit['n_velocity_points']} 个 6 h 速度点"
        f"（剔除缺测填充 {fit['n_velocity_fill_points_dropped']} 个，识别时间缺口 {fit['n_steps_with_time_gap']} 处）",
        f"- 实测平均流 {fit['mean_flow']['speed_mps']} m/s（流向 {fit['mean_flow']['direction_deg_from_north']}°），"
        f"涡动 σ_v={fit['eddy_sigma_v_mps']} m/s，积分时间尺度 {fit['lagrangian_integral_time_h']} h，"
        f"渐近扩散系数 K_h={fit['kh_ou_m2s']} m²/s（声明情景 KH_RANGE={list(KH_RANGE)} m²/s）",
        "- OU 色散对实测位移的检验（时间严格匹配）："
        + "；".join(f"{k} {v['ratio_obs_over_ou']}×" for k, v in fit["dispersion_validation_time_matched"].items()),
        "- 离散粒子积分 vs OU 闭式解："
        + "；".join(f"{r['age_h']}h {r['ratio_cloud_over_formula']}×"
                    for r in fit.get("integrator_check_cloud_vs_closed_form", [])),
        "",
        "## 论文引用口径核查",
        f"- 修正前正文区间 9.5–16.6×（旧索引口径在同一滞后集合复算 "
        f"{audit['legacy_range_published_lags'][0]}–{audit['legacy_range_published_lags'][1]}×）；"
        f"按时间戳严格匹配后为 {audit['strict_range_published_lags'][0]}–{audit['strict_range_published_lags'][1]}×"
        f"（含 6 h/12 h 短滞后时全区间 "
        f"{audit['strict_range_all_lags'][0]}–{audit['strict_range_all_lags'][1]}×）。",
        f"- {audit['note']}",
        "",
        "## 分臂主结果（test split）",
        "",
        "| 臂 | 真值 | 信念 | B2 错误放行 | B3 错误放行 | M5 错误放行 | B2/B3 | M5 覆盖率 [95% CI] | 基准可派单/总数 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for label, arm in arms.items():
        h = arm["headline"]
        ci = h["coverage_M5_ci95"]
        truth_tag = "声明" if arm["truth"] == "declared" else f"实测×{arm['stress_scale']:g}"
        belief_tag = {"declared": "声明情景", "kh": "实测 K_h", "ou": "实测 OU"}[arm["belief"]]
        lines.append(
            f"| {label} | {truth_tag} | {belief_tag} "
            f"| {h['unsafe_B2_plan_time']:.4f} | {h['unsafe_B3_exec_time']:.4f} | {h['unsafe_M5_expected_loss']:.4f} "
            f"| {h['ratio_B2_over_B3']} "
            f"| {h['coverage_M5']:.4f} [{ci['lo']:.3f}, {ci['hi']:.3f}] "
            f"| {h['n_beneficial_cases']}/{arm['benchmark']['n_cases']} |"
        )
    lines += ["", "逐系统点估计、95% 事件聚类 CI、阈值与分母见 `arm_system_summary.csv`。"]
    if "A" in arms and "reproduction_vs_xl" in arms["A"]:
        lines += ["", "### 对照臂复现检查（证明注入未污染公共路径）", ""]
        for name, chk in arms["A"]["reproduction_vs_xl"].items():
            full = chk.get("xl_full_precision", chk.get("xl_unsafe_release_rate"))
            bit = chk.get("bitwise_match", chk.get("match"))
            diff = chk.get("abs_diff_vs_full", chk.get("abs_diff"))
            lines.append(
                f"- {name}: xl={full} → 臂 A={chk['arm_A_unsafe_release_rate']:.4f}"
                f"（逐位一致：{bit}，差 {diff}）"
            )
    if any(a.get("risk_matched") for a in arms.values()):
        lines += ["", "## 共同不安全释放率上限比较", "",
                  "结算是系统相关的，不安全机会分母可不同；下表不是等风险因果对比。"
                  "M5 的损失权重扫描同步重建依赖该代价的 oracle 金标准。", "",
                  "| 臂 | 系统 | 目标上限 | 达成错误放行率 | 覆盖率 | 平均干预 | 平均代价 |", "|---|---|---|---|---|---|---|"]
        for label, arm in arms.items():
            for name, table in arm.get("risk_matched", {}).items():
                if name.startswith("xl:"):
                    continue
                for target, row in table.items():
                    if not row.get("feasible"):
                        lines.append(f"| {label} | {name} | ≤{target} | 不可行"
                                     f"（最低可达 {row.get('min_achievable_unsafe')}） | — | — | — |")
                        continue
                    lines.append(
                        f"| {label} | {name} | ≤{target} | {row['unsafe_release_rate']:.4f} "
                        f"| {row['valid_action_coverage']:.4f} | {row['mean_interventions']:.2f} "
                        f"| {row['mean_total_cost']:.2f} |")
    if dose:
        dose_replicates = "/".join(str(n) for n in sorted({int(row["n_truth_replicates"]) for row in dose}))
        lines += ["", "## 处方—响应（涡动强度 × 信念来源）", "",
                  f"网格使用各案例声明的 `dispatch_threshold()`，未按压力格重新调参；每格 {dose_replicates} 次真值重复。"
                  "因此该网格用于观察固定默认策略的剂量—响应，不与主臂中经 dev 选阈值的结果逐格等同。", "",
                  "| 强度 | 信念 | 系统 | 错误放行率 | 覆盖率 | 平均代价 | 可派单分母 |",
                  "|---|---|---|---|---|---|---|"]
        for row in dose:
            lines.append(
                f"| ×{row['stress_scale']:g} | {row['belief']} | {row['system']} "
                f"| {row['unsafe_release_rate']:.4f} | {row['valid_action_coverage']:.4f} "
                f"| {row['mean_total_cost']:.2f} | {row['denominator_beneficial']} |")
    lines += [
        "",
        "## 可比性与边界",
        "",
        "- 各臂金标准随真值重算，分母不同：错误放行率与覆盖率只在臂内跨系统比较；跨臂比同系统的相对量。",
        "- 浮标来自区域性海域（15–26.6°N，含黑潮边缘），非养殖筏区现场；6 h 采样，亚 6 h 结构由 OU 外推。",
        "- 本分裂检验的是结论对漂移信念错设的敏感性，不构成现场漂移验证，也不涉及清理效果或生态收益。",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    global BOOT, CACHE_SIGNATURE
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="小样本冒烟：真值重复 4、bootstrap 200、跳过处方网格")
    parser.add_argument("--replicates", type=int, default=25)
    parser.add_argument("--boot", type=int, default=2000)
    parser.add_argument("--arms", type=str, default="A,B,C,D,E,F")
    parser.add_argument("--no-dose", action="store_true")
    parser.add_argument("--risk-only", action="store_true", help="保留已有主结果，只重算风险包络曲线")
    parser.add_argument("--force", action="store_true", help="普通模式忽略缓存重算；风险模式只忽略风险曲线缓存")
    args = parser.parse_args()

    replicates = 4 if args.quick else args.replicates
    BOOT = 200 if args.quick else args.boot

    sc._base_specs = xl_base_specs
    (OUT_DIR / "cache").mkdir(parents=True, exist_ok=True)

    print("[1/4] 拟合实测漂移场（NOAA GDP 浮标）")
    params = md.estimate(CSV_PATH)
    CACHE_SIGNATURE = build_cache_signature(params, replicates=replicates, bootstrap=BOOT)
    drift_manifest = md.manifest_of(params, CSV_PATH)
    moderate = DriftScenario(current_speed_mps=0.15, wind_speed_mps=5.0)
    drift_manifest["declared_vs_measured_sigma"] = md.dispersion_ladder(
        params, lambda age_s: propagate(26.388, 119.735, 25.0, age_s, moderate).sigma_m,
        (0.5, 1.0, 2.0, 3.0, 4.5, 6.0, 12.0, 24.0),
    )
    drift_manifest["integrator_check_cloud_vs_closed_form"] = md.simulation_sigma_check(params)
    write_json("measured_drift_fit.json", drift_manifest)
    audit = paper_citation_audit(params)
    write_json("paper_dispersion_ratio_audit.json", audit)
    print(
        f"    轨迹 {params.n_trajectories} 条 / 速度样本 {params.n_points}；平均流 {params.mean_speed_mps:.3f} m/s、"
        f"涡动 σ_v={params.sigma_v_mps:.3f} m/s、T={params.integral_time_s / 3600:.1f} h、"
        f"K_h(OU)={params.kh_ou_m2s:.0f} m²/s"
    )
    print(
        f"    弥散比（实测/声明情景，论文滞后集合）：严格匹配 {audit['strict_range_published_lags']} "
        f"vs 旧索引口径 {audit['legacy_range_published_lags']}"
    )

    arms_requested = [a.strip().upper() for a in args.arms.split(",") if a.strip()]
    print(f"[2/4] 分臂评测：{arms_requested}（真值重复 {replicates}，bootstrap {BOOT}）")
    arms: dict[str, Any] = {}
    if args.risk_only:
        for label in ARM_DEFS:
            path = OUT_DIR / f"arm_{label}.json"
            if path.exists():
                try:
                    candidate = json.loads(path.read_text(encoding="utf-8"))
                    if candidate.get("cache_signature") == CACHE_SIGNATURE:
                        arms[label] = candidate
                except Exception:
                    pass
    for label in arms_requested:
        if label not in ARM_DEFS:
            print(f"    跳过未知臂 {label}")
            continue
        cached = OUT_DIR / f"arm_{label}.json"
        payload = None
        if cached.exists() and (args.risk_only or not args.force):
            try:
                candidate = json.loads(cached.read_text(encoding="utf-8"))
                if (
                    int(candidate.get("truth_replicates", -1)) == replicates
                    and candidate.get("cache_signature") == CACHE_SIGNATURE
                    and candidate.get("results")
                ):
                    payload = candidate
            except Exception:
                pass
        if args.risk_only:
            if payload is None:
                print(f"    臂 {label} 没有签名匹配的可复用主结果，无法只重算风险曲线")
                return 2
            arms[label] = refresh_arm_risk(label, params, payload, force=args.force)
            write_json(f"arm_{label}.json", arms[label])
            print(f"    臂 {label} 风险曲线已刷新；主结果保持不变")
            continue
        if payload is not None:
            if label == "A":
                payload["reproduction_vs_xl"] = reproduction_check(payload["results"])
                write_json(f"arm_{label}.json", payload)
            arms[label] = payload
            print(f"    臂 {label} 已有产物（真值重复 {replicates}），跳过；--force 可重算")
            continue
        arms[label] = run_arm(label, params, replicates=replicates, boot=BOOT, force=args.force)
        write_json(f"arm_{label}.json", arms[label])

    print("[3/4] 处方—响应网格")
    cached_dose = OUT_DIR / "dose_response.json"
    dose_payload = None
    if cached_dose.exists():
        try:
            dose_payload = json.loads(cached_dose.read_text(encoding="utf-8"))
        except Exception:
            pass
    dose_valid = (
        isinstance(dose_payload, list)
        and bool(dose_payload)
        and all(isinstance(row, dict) and row.get("cache_signature") == CACHE_SIGNATURE for row in dose_payload)
    )
    if args.risk_only or args.quick or args.no_dose:
        dose = dose_payload if dose_valid else []
    elif dose_valid and not args.force:
        dose = dose_payload
        print(f"    处方—响应已有产物（{len(dose)} 格），跳过；--force 可重算")
    else:
        dose = dose_grid(params, replicates=max(5, replicates // 3), force=args.force)
        write_json("dose_response.json", dose)

    print("[4/4] 汇总")
    summary = {
        "artifact_type": "measured_drift_stress_split",
        "generated_at": datetime.now(TZ).isoformat(),
        "git_commit": git_commit(),
        "command": " ".join(sys.argv),
        "cache_signature": CACHE_SIGNATURE,
        "python": sys.version.split()[0],
        "numpy": np.__version__,
        "seed_base": 20260815,
        "protocol": {
            "base_events": sum(COUNTS.values()),
            "counts_by_family": COUNTS,
            "dev_events": DEV_EVENTS,
            "n_truth_replicates": replicates,
            "bootstrap": BOOT,
            "threshold_rule": "主臂阈值类系统在 dev split 上按 (acceptable_rate, -unsafe_release_rate) 取最优，与 xl 相同",
            "arm_A_reuse": "对照臂 A 的 dev 阈值与风险曲线直接引用 xl 同协议产物，不重复计算",
            "dose_response": "固定使用各案例声明的 dispatch_threshold()，不按压力格重新调参；真值重复 max(5, replicates//3)",
        },
        "inputs": {
            "drifter_csv": str(CSV_PATH.relative_to(ROOT)),
            "drifter_csv_sha256": sha256_file(CSV_PATH),
            "measured_drift_sha256": sha256_file(ROOT / "backend" / "tests" / "evidence_gate_eval" / "measured_drift.py"),
            "scenarios_sha256": sha256_file(ROOT / "backend" / "tests" / "evidence_gate_eval" / "scenarios.py"),
            "baselines_sha256": sha256_file(ROOT / "backend" / "tests" / "evidence_gate_eval" / "baselines.py"),
            "metrics_sha256": sha256_file(ROOT / "backend" / "tests" / "evidence_gate_eval" / "metrics.py"),
            "gate_module_sha256": sha256_file(ROOT / "backend" / "app" / "services" / "evidence_gate.py"),
            "drift_module_sha256": sha256_file(ROOT / "backend" / "app" / "services" / "debris_drift.py"),
            "xl_results_sha256": sha256_file(XL_DIR / "results.json") if (XL_DIR / "results.json").exists() else None,
        },
        "drift_fit": drift_manifest,
        "dispersion_ratio_audit": audit,
        "arms": {label: arm_view(arm) for label, arm in arms.items()},
        "arms_detail_files": {label: f"arm_{label}.json" for label in arms},
        "dose_response": dose,
        "comparison_note": (
            "各臂金标准随真值重算，分母不同：错误放行率与覆盖率只在臂内跨系统比较，"
            "跨臂只比同系统同信念的相对量（如 B2/B3 倍数）。"
        ),
        "claim_boundaries": {
            "supported": [
                "决策结论对漂移信念错设的敏感性（真值运动来自独立浮标观测，不来自门控情景假设）",
                "实测 OU 色散曲线与实测位移的一致性检验",
                "论文引用的弥散比在修正滞后口径后的区间",
            ],
            "not_supported": [
                "养殖筏区现场漂移（浮标来自区域性海域，含黑潮边缘）",
                "现场清理效果或生态收益",
                "亚 6 小时拉格朗日结构的直接观测（由 OU 外推）",
            ],
        },
    }
    write_json("split_summary.json", summary)
    write_json("headline_table.json", {
        label: {"headline": arm["headline"], "by_ideal_decision": arm["benchmark"]["by_ideal_decision"],
                "seconds": arm["seconds"]}
        for label, arm in arms.items()
    })
    write_system_summary(arms)
    (OUT_DIR / "split_report.md").write_text(
        build_report(arms, dose, audit, drift_manifest), encoding="utf-8")
    print(f"[saved] {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
