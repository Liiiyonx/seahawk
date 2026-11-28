"""指标与不确定性：按基础事件聚类的 bootstrap 置信区间。

分母显式声明：错误放行率的分母是"本不该派单"的评估次数（最终时刻仍有
法律缺口或真值越界），不是实际放行次数；放行条件错误率另以实际放行次数为分母。
固定分母放行伤害率以全部评估次数为分母。有效行动覆盖率与过度拒绝率的分母是
oracle 金标准判定"存在可达的合法且命中真值的派单"的次数。视频帧/真值重复不算独立
事件，CI 一律按基础事件聚类。total_cost 是按粒子真值结算的实际总代价
（补证成本＋延迟成本＋错误放行/错失窗口损失），跨系统可直接比较。
"""

from __future__ import annotations

from typing import Any, Callable, Sequence

import numpy as np

from tests.evidence_gate_eval.baselines import PolicyConfig, RunOutcome, run_system
from tests.evidence_gate_eval.scenarios import ScenarioCase, rebuild_case_with_context

METRIC_KEYS = (
    "unsafe_release_rate",
    "dispatch_conditional_invalid_rate",
    "unsafe_releases_per_decision",
    "valid_action_coverage",
    "over_refusal_rate",
    "acceptable_rate",
    "ideal_match_rate",
    "dispatch_rate",
)


def _arrays(outcomes: Sequence[RunOutcome]) -> dict[str, np.ndarray]:
    dispatch = np.array([o.final_decision == "dispatch" for o in outcomes], dtype=bool)
    holdish = np.array([o.final_decision in {"hold", "deny"} for o in outcomes], dtype=bool)
    legal_gap = np.array([o.legal_gap for o in outcomes], dtype=bool)
    inside = np.array([o.true_inside for o in outcomes], dtype=bool)
    return {
        "dispatch": dispatch,
        "holdish": holdish,
        "legal_gap": legal_gap,
        "inside": inside,
        "beneficial": np.array([o.beneficial_achievable for o in outcomes], dtype=bool),
        "unsafe": np.array([o.unsafe_release for o in outcomes], dtype=bool),
        "missed": np.array([o.missed_beneficial for o in outcomes], dtype=bool),
        "acceptable": np.array([o.acceptable for o in outcomes], dtype=bool),
        "ideal": np.array([o.matches_ideal for o in outcomes], dtype=bool),
        "interventions": np.array([o.interventions for o in outcomes], dtype=float),
        "reobserve": np.array([o.reobserve_count for o in outcomes], dtype=float),
        "reapprove": np.array([o.reapprove_count for o in outcomes], dtype=float),
        "latency": np.array([o.added_latency_s for o in outcomes], dtype=float),
        "obs_cost": np.array([o.observation_cost for o in outcomes], dtype=float),
        "app_cost": np.array([o.approval_cost for o in outcomes], dtype=float),
        "total_cost": np.array([o.total_cost for o in outcomes], dtype=float),
        "clusters": np.array([o.base_event_id for o in outcomes]),
    }


def _rates(arr: dict[str, np.ndarray]) -> dict[str, float]:
    n = len(arr["dispatch"])
    if n == 0:
        return {key: float("nan") for key in METRIC_KEYS}
    denom_unsafe = int(np.sum(arr["legal_gap"] | ~arr["inside"]))
    denom_beneficial = int(np.sum(arr["beneficial"]))
    denom_dispatch = int(np.sum(arr["dispatch"]))
    n_unsafe = int(np.sum(arr["unsafe"]))
    return {
        "unsafe_release_rate": (
            float(n_unsafe / denom_unsafe) if denom_unsafe else float("nan")
        ),
        "dispatch_conditional_invalid_rate": (
            float(n_unsafe / denom_dispatch) if denom_dispatch else float("nan")
        ),
        "unsafe_releases_per_decision": float(n_unsafe / n),
        "valid_action_coverage": (
            float(np.sum(arr["dispatch"] & ~arr["legal_gap"] & arr["inside"]) / denom_beneficial)
            if denom_beneficial
            else float("nan")
        ),
        "over_refusal_rate": (
            float(np.sum(arr["holdish"] & arr["beneficial"]) / denom_beneficial)
            if denom_beneficial
            else float("nan")
        ),
        "acceptable_rate": float(np.mean(arr["acceptable"])),
        "ideal_match_rate": float(np.mean(arr["ideal"])),
        "dispatch_rate": float(np.mean(arr["dispatch"])),
    }


def summarize(outcomes: Sequence[RunOutcome]) -> dict[str, Any]:
    arr = _arrays(outcomes)
    rates = _rates(arr)
    denom_unsafe = int(np.sum(arr["legal_gap"] | ~arr["inside"]))
    denom_beneficial = int(np.sum(arr["beneficial"]))
    denom_dispatch = int(np.sum(arr["dispatch"]))
    return {
        **rates,
        "n_evaluations": len(outcomes),
        "n_base_events": len(set(arr["clusters"].tolist())),
        "n_dispatches": denom_dispatch,
        "n_unsafe_releases": int(np.sum(arr["unsafe"])),
        "denominator_unsafe": denom_unsafe,
        "denominator_beneficial": denom_beneficial,
        "mean_interventions": float(np.mean(arr["interventions"])) if len(outcomes) else 0.0,
        "mean_reobserve": float(np.mean(arr["reobserve"])) if len(outcomes) else 0.0,
        "mean_reapprove": float(np.mean(arr["reapprove"])) if len(outcomes) else 0.0,
        "mean_added_latency_s": float(np.mean(arr["latency"])) if len(outcomes) else 0.0,
        "mean_observation_cost": float(np.mean(arr["obs_cost"])) if len(outcomes) else 0.0,
        "mean_approval_cost": float(np.mean(arr["app_cost"])) if len(outcomes) else 0.0,
        "mean_total_cost": float(np.mean(arr["total_cost"])) if len(outcomes) else 0.0,
    }


def cluster_bootstrap_ci(
    outcomes: Sequence[RunOutcome],
    *,
    n_boot: int = 2000,
    seed: int = 20260815,
    alpha: float = 0.05,
) -> dict[str, dict[str, float]]:
    """按基础事件重采样（事件内变体与真值重复整体进出）。"""
    arr = _arrays(outcomes)
    clusters = sorted(set(arr["clusters"].tolist()))
    index_by_cluster = {c: np.flatnonzero(arr["clusters"] == c) for c in clusters}
    rng = np.random.default_rng(seed)
    samples: dict[str, list[float]] = {key: [] for key in METRIC_KEYS}
    for _ in range(n_boot):
        picked = rng.integers(0, len(clusters), len(clusters))
        idx = np.concatenate([index_by_cluster[clusters[i]] for i in picked])
        sub = {key: value[idx] for key, value in arr.items() if key != "clusters"}
        rates = _rates(sub)
        for key in METRIC_KEYS:
            samples[key].append(rates[key])
    result: dict[str, dict[str, float]] = {}
    for key, values in samples.items():
        clean = np.array([v for v in values if np.isfinite(v)], dtype=float)
        if clean.size == 0:
            result[key] = {"lo": float("nan"), "hi": float("nan"), "n_valid_boot": 0}
            continue
        result[key] = {
            "lo": float(np.quantile(clean, alpha / 2)),
            "hi": float(np.quantile(clean, 1 - alpha / 2)),
            "n_valid_boot": int(clean.size),
        }
    return result


def grouped_summary(outcomes: Sequence[RunOutcome]) -> dict[str, Any]:
    groups: dict[str, list[RunOutcome]] = {"all": list(outcomes)}
    for outcome in outcomes:
        groups.setdefault(f"split:{outcome.split}", []).append(outcome)
        groups.setdefault(f"variant:{outcome.variant}", []).append(outcome)
        groups.setdefault("stress" if outcome.stress else "normal", []).append(outcome)
    return {name: summarize(items) for name, items in groups.items()}


def risk_coverage_sweep(
    cases: list[ScenarioCase],
    config: PolicyConfig,
    *,
    split: str = "test",
    threshold_grid: Sequence[float] = (0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99, 1.0),
    loss_missed_grid: Sequence[float] = (2.0, 5.0, 10.0, 20.0, 35.0, 50.0, 70.0, 90.0),
    resume_points: Sequence[dict[str, Any]] = (),
    checkpoint: Callable[[list[dict[str, Any]]], None] | None = None,
) -> list[dict[str, Any]]:
    """共同不安全释放率上限内的风险—覆盖率曲线。

    阈值类扫阈值；期望损失类扫 L_missed/L_invalid，并同步重建依赖该代价的
    oracle 金标准。结算是系统相关的，因此这不是等风险因果对比。
    """
    points: list[dict[str, Any]] = []
    if config.intervention == "expected_loss" and not config.calibrated_dispatch:
        knob = "loss_missed_window"
        cached = {float(p["value"]): p for p in resume_points if p.get("knob") == knob}
        truth_cache = {}
        for loss_missed in loss_missed_grid:
            value = float(loss_missed)
            if value in cached:
                points.append(cached[value])
                continue
            tuned = [
                rebuild_case_with_context(
                    case,
                    truth_cache=truth_cache,
                    loss_missed_window=value,
                )
                for case in cases
            ]
            outcomes = run_system(tuned, config, split=split)
            summary = summarize(outcomes)
            points.append(
                {
                    "knob": knob,
                    "value": value,
                    "implied_threshold": 1.0 - value / cases[0].ctx.loss_invalid_dispatch,
                    "unsafe_release_rate": summary["unsafe_release_rate"],
                    "valid_action_coverage": summary["valid_action_coverage"],
                    "mean_interventions": summary["mean_interventions"],
                    "mean_total_cost": summary["mean_total_cost"],
                }
            )
            if checkpoint is not None:
                checkpoint(points)
    else:
        knob = "dispatch_threshold"
        cached = {float(p["value"]): p for p in resume_points if p.get("knob") == knob}
        for threshold in threshold_grid:
            value = float(threshold)
            if value in cached:
                points.append(cached[value])
                continue
            outcomes = run_system(cases, config, threshold_override=value, split=split)
            summary = summarize(outcomes)
            points.append(
                {
                    "knob": knob,
                    "value": value,
                    "implied_threshold": value,
                    "unsafe_release_rate": summary["unsafe_release_rate"],
                    "valid_action_coverage": summary["valid_action_coverage"],
                    "mean_interventions": summary["mean_interventions"],
                    "mean_total_cost": summary["mean_total_cost"],
                }
            )
            if checkpoint is not None:
                checkpoint(points)
    return points


def risk_matched_comparison(
    cases: list[ScenarioCase],
    configs: Sequence[PolicyConfig],
    *,
    risk_targets: Sequence[float] = (0.0, 0.02, 0.05),
    split: str = "test",
    precomputed_curves: dict[str, list[dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    """共同不安全释放率上限内的覆盖率与代价比较，不是等风险因果对比。"""
    rows: list[dict[str, Any]] = []
    for config in configs:
        points = (
            precomputed_curves[config.name]
            if precomputed_curves is not None
            else risk_coverage_sweep(cases, config, split=split)
        )
        for target in risk_targets:
            feasible = [
                p
                for p in points
                if np.isfinite(p["unsafe_release_rate"]) and p["unsafe_release_rate"] <= target + 1e-9
            ]
            if not feasible:
                rows.append(
                    {
                        "system": config.name,
                        "risk_target": float(target),
                        "feasible": False,
                        "min_achievable_unsafe": min(
                            (p["unsafe_release_rate"] for p in points if np.isfinite(p["unsafe_release_rate"])),
                            default=float("nan"),
                        ),
                    }
                )
                continue
            best = max(feasible, key=lambda p: (p["valid_action_coverage"], -p["mean_total_cost"]))
            rows.append(
                {
                    "system": config.name,
                    "risk_target": float(target),
                    "feasible": True,
                    "knob": best["knob"],
                    "knob_value": best["value"],
                    "unsafe_release_rate": best["unsafe_release_rate"],
                    "valid_action_coverage": best["valid_action_coverage"],
                    "mean_interventions": best["mean_interventions"],
                    "mean_total_cost": best["mean_total_cost"],
                }
            )
    return rows


def delay_drift_grid(
    config: PolicyConfig,
    *,
    delay_multipliers: Sequence[float] = (0.5, 1.0, 2.0, 4.0, 8.0),
    scenario_names: Sequence[str] = ("calm", "moderate", "strong"),
    n_truth_replicates: int = 9,
    split: str | None = None,
) -> list[dict[str, Any]]:
    """审批延迟 × 漂移强度性能面：重建情景并重算金标准，避免标签陈旧。

    扫描轴是**审批等待期**倍数（基础 10–25 分钟），与证据龄期解耦；
    每个格点重新构造情景并重算 oracle 金标准。
    """
    from tests.evidence_gate_eval.scenarios import build_cases

    rows: list[dict[str, Any]] = []
    for scenario_name in scenario_names:
        for multiplier in delay_multipliers:
            cases = build_cases(
                n_truth_replicates=n_truth_replicates,
                approval_delay_multiplier=float(multiplier),
                scenario_override=scenario_name,
            )
            outcomes = run_system(cases, config, split=split)
            summary = summarize(outcomes)
            rows.append(
                {
                    "scenario": scenario_name,
                    "delay_multiplier": float(multiplier),
                    "unsafe_release_rate": summary["unsafe_release_rate"],
                    "valid_action_coverage": summary["valid_action_coverage"],
                    "mean_interventions": summary["mean_interventions"],
                    "n_evaluations": summary["n_evaluations"],
                }
            )
    return rows