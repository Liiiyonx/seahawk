"""只读核验：实测漂流分裂的臂 A（声明真值对照）是否逐位复现 xl 的主结果。

臂 A 与 `scripts/run_evidence_gate_eval_xl.py` 的唯一区别是经由本仓库新增的注入层
（猴子补丁保持声明情景），因此两臂的每个指标都应完全一致。若不一致，说明注入污染了
公共路径，其余各臂的数字都不可用——这是整个压力分裂的前置门。

用法::

    .venv/Scripts/python.exe scripts/verify_drift_split_repro.py
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
XL = ROOT / "artifacts" / "evidence-gate-eval-xl" / "results.json"
ARMS = ROOT / "artifacts" / "evidence-gate-drift-split"

KEYS = (
    "unsafe_release_rate",
    "valid_action_coverage",
    "over_refusal_rate",
    "acceptable_rate",
    "mean_total_cost",
    "mean_interventions",
)
SYSTEMS = (
    "B0_rule_only",
    "B1_naive_rag",
    "B2_static_plan_time",
    "B3_dynamic_shield",
    "B4_fixed_interval",
    "M5_evidence_value",
    "M6_calibrated_gate",
    "A1_no_delay_aware",
    "A2_no_semantic_support",
    "A3_hard_overridable",
    "A4_no_reobserve",
)


def metrics_of(payload: dict) -> dict[str, dict[str, float]]:
    """把两种产物结构（xl 的 results.json / 分裂臂的 arm_*.json）归一成 {system: {metric: value}}."""
    out: dict[str, dict[str, float]] = {}
    for name, entry in payload.items():
        if not isinstance(entry, dict):
            continue
        block = entry.get("test", entry)
        if not isinstance(block, dict):
            continue
        row: dict[str, float] = {}
        for key in KEYS:
            value = block.get(key)
            if isinstance(value, dict):
                value = value.get("point", value.get("mean"))
            if isinstance(value, (int, float)):
                row[key] = float(value)
        if row:
            out[name] = row
    return out


def main() -> int:
    xl = metrics_of(json.loads(XL.read_text(encoding="utf-8")))
    arm = ARMS / "arm_A.json"
    if not arm.exists():
        print("臂 A 产物尚未生成：", arm)
        return 1
    a = metrics_of(json.loads(arm.read_text(encoding="utf-8")).get("systems", {}))
    if not a:
        print("臂 A 产物里没有 systems 段，请检查结构")
        return 1

    worst = 0.0
    bad: list[str] = []
    print(f"{'system':24s} {'metric':24s} {'xl':>10s} {'arm_A':>10s} {'Δ':>10s}")
    for name in SYSTEMS:
        if name not in a:
            bad.append(f"{name}: 臂 A 缺失")
            continue
        for key in KEYS:
            if key not in xl.get(name, {}) or key not in a[name]:
                continue
            x, y = xl[name][key], a[name][key]
            delta = abs(x - y)
            rel = delta / max(abs(x), 1e-12)
            worst = max(worst, rel)
            flag = "" if rel < 1e-6 else ("  <-- 不一致" if rel > 1e-3 else "  (浮点尾差)")
            if flag:
                bad.append(f"{name}.{key}: xl={x:.6g} arm_A={y:.6g}{flag}")
            print(f"{name:24s} {key:24s} {x:10.5f} {y:10.5f} {delta:10.2e}{flag}")

    print()
    print(f"最大相对偏差：{worst:.3e}")
    if worst < 1e-6:
        print("判定：臂 A 逐位复现 xl —— 注入层未污染公共路径，其余各臂可用。")
        return 0
    print("判定：臂 A 与 xl 存在偏差，其余各臂数字在解释前必须先定位偏差来源：")
    for line in bad[:20]:
        print("  -", line)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
