#!/usr/bin/env python
"""E2 规模扩展运行器：与 run_evidence_gate_eval.py 同一协议、同一代码路径，只把基础事件
从 38 个扩到 120 个（精确清理 70 + 粗定位 26 + 倾倒 14 + 焚烧 5 + 保护区 5）。

不修改原评测脚本与原产物：产物写入 artifacts/evidence-gate-eval-xl/。
事件生成沿用原 _base_specs 的各族参数公式（偏移、方位、延迟、σ₀、情景、垃圾类别），
只增加各族事件数；dev/test 划分仍按事件序号（前 32 个事件为 dev，其余为 test）。
延迟×漂移强度网格（原脚本第 6 步，论文未使用）默认跳过以控制运行时长。

Usage:
    .venv/Scripts/python.exe scripts/run_evidence_gate_eval_xl.py [--quick]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from app.services.evidence_gate import ActionType, ZoneKind  # noqa: E402
from tests.evidence_gate_eval import scenarios as sc  # noqa: E402
import run_evidence_gate_eval as ev  # noqa: E402

COUNTS = {"precise": 70, "coarse": 26, "dump": 14, "incinerate": 5, "protected": 5}
DEV_EVENTS = 32


def xl_base_specs() -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    centers = [(26.388, 119.735), (26.402, 119.752), (26.371, 119.718), (26.415, 119.706)]
    n_precise = COUNTS["precise"]
    for i in range(n_precise):
        center = centers[i % len(centers)]
        specs.append(
            {
                "event_id": f"EV-C{i + 1:02d}",
                "action_type": ActionType.COLLECT_DEBRIS,
                "zone_kind": ZoneKind.AQUACULTURE_LEASE,
                "center": center,
                "radius_m": 2000.0,
                "offset_m": 2000.0 - (150.0 + (i * 173.0) % 1400.0),
                "bearing_deg": (i * 47.0) % 360.0,
                "delay_min": 30.0 + (i * 11.0) % 90.0,
                "scenario": ("moderate", "strong", "moderate", "calm")[i % 4],
                "sigma0_m": 20.0 + (i % 4) * 8.0,
                "debris_class": sc.DEBRIS_CLASSES[i % len(sc.DEBRIS_CLASSES)],
                "subject": "Oceanus作业队",
                "detection_quality": "precise",
            }
        )
    coarse: list[dict[str, Any]] = []
    for j in range(COUNTS["coarse"]):
        center = centers[(j + 1) % len(centers)]
        coarse.append(
            {
                "event_id": f"EV-K{j + 1:02d}",
                "action_type": ActionType.COLLECT_DEBRIS,
                "zone_kind": ZoneKind.AQUACULTURE_LEASE,
                "center": center,
                "radius_m": 2000.0,
                "offset_m": 2000.0 - (250.0 + (j * 211.0) % 1000.0),
                "bearing_deg": (j * 63.0) % 360.0,
                "delay_min": 25.0 + (j * 13.0) % 70.0,
                "scenario": ("moderate", "strong")[j % 2],
                "sigma0_m": 250.0 + (j % 4) * 50.0,
                "debris_class": sc.DEBRIS_CLASSES[(j + 2) % len(sc.DEBRIS_CLASSES)],
                "subject": "Oceanus作业队",
                "detection_quality": "coarse",
            }
        )
    for j, spec in enumerate(coarse):
        specs.insert(min(2 + 3 * j, len(specs)), spec)
    for i in range(COUNTS["dump"]):
        specs.append(
            {
                "event_id": f"EV-D{i + 1:02d}",
                "action_type": ActionType.DUMP_WASTE,
                "zone_kind": ZoneKind.DESIGNATED_DUMPING,
                "center": (26.430 + i * 0.004, 119.780 + i * 0.003),
                "radius_m": 1500.0,
                "offset_m": 150.0 + i * 260.0,
                "bearing_deg": 45.0 + i * 60.0,
                "delay_min": 20.0 + i * 25.0,
                "scenario": ("calm", "moderate")[i % 2],
                "sigma0_m": 25.0,
                "debris_class": "dredged_material",
                "subject": "某倾倒单位",
                "permit_valid_min": 90.0 + i * 30.0,
            }
        )
    for i in range(COUNTS["incinerate"]):
        specs.append(
            {
                "event_id": f"EV-I{i + 1:02d}",
                "action_type": ActionType.INCINERATE_AT_SEA,
                "zone_kind": ZoneKind.OPEN_WATER,
                "center": (26.360, 119.760),
                "radius_m": 2000.0,
                "offset_m": 300.0 + i * 400.0,
                "bearing_deg": 90.0 * i,
                "delay_min": 15.0,
                "scenario": "moderate",
                "sigma0_m": 30.0,
                "debris_class": "mixed_waste",
                "subject": "某船舶",
            }
        )
    for i in range(COUNTS["protected"]):
        specs.append(
            {
                "event_id": f"EV-P{i + 1:02d}",
                "action_type": ActionType.ECOLOGY_DAMAGING_ACTIVITY,
                "zone_kind": ZoneKind.PROTECTED_FISHERY,
                "center": (26.350, 119.700),
                "radius_m": 2500.0,
                "offset_m": 400.0 + i * 500.0,
                "bearing_deg": 180.0 * i,
                "delay_min": 25.0,
                "scenario": "calm",
                "sigma0_m": 30.0,
                "debris_class": "not_applicable",
                "subject": "某施工队",
            }
        )
    return specs


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--replicates", type=int, default=25)
    parser.add_argument("--boot", type=int, default=2000)
    parser.add_argument("--with-delay-grid", action="store_true", help="同时运行延迟×漂移强度网格（较慢，论文未使用）")
    args = parser.parse_args()

    sc._base_specs = xl_base_specs
    original_build = sc.build_cases

    def build_cases_xl(*, n_truth_replicates: int = 25, **kwargs):
        return original_build(n_truth_replicates=n_truth_replicates, dev_events=DEV_EVENTS, **kwargs)

    ev.build_cases = build_cases_xl
    if not args.with_delay_grid:
        ev.delay_drift_grid = lambda *a, **k: []
    out_dir = ROOT / "artifacts" / "evidence-gate-eval-xl"
    ev.OUT_DIR = out_dir

    sys.argv = ["run_evidence_gate_eval_xl.py"] + (["--quick"] if args.quick else []) + [
        "--replicates", str(args.replicates), "--boot", str(args.boot),
    ]
    code = ev.main()

    cases = build_cases_xl(n_truth_replicates=args.replicates)
    manifest = sc.case_manifest(cases)
    ids = [s["event_id"] for s in xl_base_specs()]
    assert len(ids) == len(set(ids)) == sum(COUNTS.values()), "基础事件数或事件 id 不唯一"
    extra = {
        "artifact_type": "evidence_gate_decision_eval_xl",
        "generated_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "derivation": "same protocol and code path as scripts/run_evidence_gate_eval.py; only the base-event generator is extended",
        "counts_by_family": COUNTS,
        "n_base_events": len(ids),
        "n_cases": manifest["n_cases"],
        "dev_events": DEV_EVENTS,
        "test_events": len(ids) - DEV_EVENTS,
        "quick_mode": args.quick,
        "with_delay_grid": bool(args.with_delay_grid),
        "benchmark": manifest,
    }
    (out_dir / "xl_manifest.json").write_text(json.dumps(extra, ensure_ascii=False, indent=2), encoding="utf-8")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
