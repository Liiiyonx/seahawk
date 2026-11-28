r"""只读核验：实测漂流分裂的臂 A（声明真值对照）是否逐位复现 xl 的主结果。

臂 A 与 `scripts/run_evidence_gate_eval_xl.py` 的唯一区别是经由本仓库新增的注入层
（猴子补丁保持声明情景），因此两臂的每个指标都应完全一致。若不一致，说明注入污染了
公共路径，其余各臂的数字都不可用——这是整个压力分裂的前置门。

用法::

    .venv/Scripts/python.exe scripts/verify_drift_split_repro.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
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


def decimals(value: float) -> int:
    """xl 的 results.json 把指标存成定圆小数，这里还原它保留了几位。"""
    text = repr(float(value))
    if "e" in text or "E" in text:
        return 12
    return len(text.split(".", 1)[1]) if "." in text else 12


def metrics_of(payload: dict) -> dict[str, dict[str, float]]:
    """把两种产物结构（xl 的 results.json / 分裂臂的 arm_*.json）归一成 {system: {metric: value}}."""
    if isinstance(payload, dict) and "results" in payload:
        payload = payload["results"]
    elif isinstance(payload, dict) and "systems" in payload:
        payload = payload["systems"]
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
    a = metrics_of(json.loads(arm.read_text(encoding="utf-8")))
    if not a:
        print("臂 A 产物里没有 systems/results 段，请检查结构")
        return 1

    worst = 0.0
    bad: list[str] = []
    print(f"{'system':24s} {'metric':24s} {'xl':>10s} {'arm_A':>12s} {'Δ':>10s} {'栅格':>9s}")
    for name in SYSTEMS:
        if name not in a:
            bad.append(f"{name}: 臂 A 缺失")
            continue
        for key in KEYS:
            if key not in xl.get(name, {}) or key not in a[name]:
                continue
            x, y = xl[name][key], a[name][key]
            delta = abs(x - y)
            grid = 0.5 * 10.0 ** -decimals(x)
            worst = max(worst, delta - grid)
            flag = "" if delta <= grid else "  <-- 超出 xl 取整栅格"
            if flag:
                bad.append(f"{name}.{key}: xl={x:.6g} arm_A={y:.6g}{flag}")
            print(f"{name:24s} {key:24s} {x:10.5f} {y:12.8f} {delta:10.2e} {grid:9.1e}{flag}")

    print()
    print(f"超出取整栅格的最大残差：{worst:.3e}")
    if worst <= 0.0:
        print("判定：臂 A 在 xl 存储精度内逐位复现 —— 注入层未污染公共路径，其余各臂可用。")
        return 0
    print("判定：臂 A 与 xl 存在超出取整精度的偏差，其余各臂数字在解释前必须先定位来源：")
    for line in bad[:20]:
        print("  -", line)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
