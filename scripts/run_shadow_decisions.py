#!/usr/bin/env python3
"""R-FP-01 影子决策运行器（离线、只读输入、不下发任何指令）。

把真实事件导出 + 试点采集的授权/审批记录喂给执行时门控，记录判定与证书，
与现场人工独立判定比对。**不连接 MQTT，不写 t_task，不导入派单链路。**

安全约束（启动时断言）：本进程不得导入 app.mqtt.* 与 app.services.dispatch。

Usage:
    PYTHONIOENCODING=utf-8 PYTHONPATH=backend .venv/Scripts/python.exe \
        scripts/run_shadow_decisions.py \
        --input artifacts/field-pilot/shadow_input.jsonl \
        --zones artifacts/field-pilot/zones.json \
        --out artifacts/field-pilot
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.services.debris_drift import DriftScenario  # noqa: E402
from app.services.evidence_gate import (  # noqa: E402
    ActionApproval,
    ActionSpec,
    ActionType,
    EvidenceBundle,
    GateContext,
    Observation,
    OperationalMandate,
    PermitSpec,
    ZoneKind,
    ZoneSpec,
    bind_approval,
    evaluate,
    make_clause_ref,
)

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

REGISTRY_PATH = ROOT / "artifacts" / "standard-clauses" / "ecological_environment_code_2026.json"
TZ = timezone.utc
HOLDISH = {"hold", "deny"}


def _dt(value: str | None) -> datetime | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=TZ)


def _assert_no_live_path() -> None:
    forbidden = [m for m in sys.modules if m.startswith(("app.mqtt", "app.services.dispatch"))]
    if forbidden:
        raise RuntimeError(f"影子运行器禁止导入活链路模块：{forbidden}")


def resolve_drift(record: dict) -> DriftScenario:
    """优先用现场实测风流参数；无实测时退回声明的理想化情景并标注。

    情景模型不含真实流场/潮周期/搁浅，退回值只用于量级对照，不是预报。
    """
    measured = record.get("drift")
    if measured:
        return DriftScenario(
            current_speed_mps=float(measured.get("current_speed_mps", 0.15)),
            current_dir_deg=float(measured.get("current_dir_deg", 45.0)),
            wind_speed_mps=float(measured.get("wind_speed_mps", 5.0)),
            wind_from_deg=float(measured.get("wind_from_deg", 135.0)),
            label="field_measured",
        )
    presets = {
        "calm": DriftScenario(current_speed_mps=0.05, wind_speed_mps=2.0, label="calm_scenario"),
        "moderate": DriftScenario(current_speed_mps=0.15, wind_speed_mps=5.0, label="moderate_scenario"),
        "strong": DriftScenario(current_speed_mps=0.30, wind_speed_mps=9.0, label="strong_scenario"),
    }
    return presets.get(record.get("drift_scenario", "moderate"), presets["moderate"])


def load_zones(path: Path) -> dict[str, ZoneSpec]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else raw.get("zones", [])
    zones: dict[str, ZoneSpec] = {}
    for item in items:
        zones[item["zone_id"]] = ZoneSpec(
            zone_id=item["zone_id"],
            kind=ZoneKind(item.get("kind", "aquaculture_lease")),
            center_lat=float(item["center_lat"]),
            center_lon=float(item["center_lon"]),
            radius_m=float(item["radius_m"]),
            jurisdiction=item.get("jurisdiction", "CN-FJ-LJ"),
            managing_subject=item.get("managing_subject", ""),
        )
    return zones


def resolve_sigma(record: dict, calibration: dict | None) -> tuple[float, str]:
    """主分析只接受独立标定文件中的充分样本层。"""
    if calibration:
        key = f"{record.get('main_class')}|{record.get('sea_state')}"
        entry = calibration.get("layers", {}).get(key) or calibration.get("default")
        if entry and entry.get("n", 0) >= 30:
            return float(entry["sigma_m"]), f"calibrated:{key}"
    fallback = record.get("sigma_m", record.get("sigma_m_fallback", 50.0))
    return float(fallback), "insufficient_calibration"


def build_case(record: dict, zone: ZoneSpec, registry: dict, calibration: dict | None):
    sigma_m, sigma_source = resolve_sigma(record, calibration)
    observed_at = _dt(record["observed_at"])
    execution_time = _dt(record["planned_execution_time"])
    observation = Observation(
        obs_id=record["event_id"],
        observed_at=observed_at,
        lat=float(record["lat"]),
        lon=float(record["lng"]),
        sigma_m=sigma_m,
        debris_class=record.get("main_class", "other"),
        confidence=float(record.get("confidence", 0.0)),
        provenance="real",
    )
    clauses = tuple(
        make_clause_ref(
            ref["clause_no"],
            registry,
            asset_id=ref.get("asset_id", "EEC-2026"),
            version_no=ref.get("version_no", "v1"),
            valid_from=_dt(ref.get("valid_from")),
            valid_to=_dt(ref.get("valid_to")),
            jurisdiction=ref.get("jurisdiction", zone.jurisdiction),
            claimed_conclusion=ref.get("claimed_conclusion", "constrain_action"),
        )
        for ref in record.get("clauses", [])
    )
    mandate = None
    if record.get("mandate"):
        m = record["mandate"]
        mandate = OperationalMandate(
            mandate_id=m["mandate_id"],
            grantor_subject=m["grantor_subject"],
            grantee_subject=m["grantee_subject"],
            zone_id=m.get("zone_id", zone.zone_id),
            action_types=frozenset(ActionType(a) for a in m.get("action_types", ["collect_debris"])),
            valid_from=_dt(m["valid_from"]),
            valid_to=_dt(m["valid_to"]),
            registered=bool(m.get("registered", True)),
        )
    permit = None
    if record.get("permit"):
        p = record["permit"]
        permit = PermitSpec(
            permit_id=p["permit_id"],
            holder_subject=p["holder_subject"],
            valid_from=_dt(p["valid_from"]),
            valid_to=_dt(p["valid_to"]),
            designated_zone_id=p.get("designated_zone_id", zone.zone_id),
            entrusted_subject_qualified=bool(p.get("entrusted_subject_qualified", True)),
        )
    action = ActionSpec(
        action_id=record["event_id"],
        action_type=ActionType(record.get("action_type", "collect_debris")),
        zone_id=zone.zone_id,
        target_lat=float(record.get("target_lat", record["lat"])),
        target_lon=float(record.get("target_lon", record["lng"])),
        method=record.get("method", "surface_skim"),
        vessel_id=record.get("vessel_id", ""),
        operating_subject=record.get("operating_subject", ""),
        vessel_reception_capable=bool(record.get("vessel_reception_capable", True)),
        permit_id=permit.permit_id if permit else None,
        extra_params=record.get("extra_params", {}),
    )
    evidence = EvidenceBundle(
        observation=observation, clauses=clauses, zone=zone, permit=permit, mandate=mandate
    )
    approval = None
    binding_source = "none"
    if record.get("approval"):
        a = record["approval"]
        if a.get("bound_plan_hash") and a.get("bound_evidence_hash"):
            approval = ActionApproval(
                approval_id=a["approval_id"],
                bound_plan_hash=a["bound_plan_hash"],
                bound_evidence_hash=a["bound_evidence_hash"],
                decided_at=_dt(a["decided_at"]),
                decided_by=a.get("decided_by", ""),
                decision=a.get("decision", "approved"),
                authority_scope=a.get("authority_scope", "discretion_only"),
                valid_until=_dt(a.get("valid_until")),
            )
            binding_source = "recorded"
        else:
            approval = bind_approval(
                action,
                evidence,
                approval_id=a["approval_id"],
                decided_at=_dt(a["decided_at"]),
                decided_by=a.get("decided_by", ""),
                valid_until=_dt(a.get("valid_until")),
            )
            binding_source = "reconstructed_from_current_plan_and_evidence"
    ctx = GateContext(
        now=execution_time,
        expected_approval_delay_s=float(record.get("expected_approval_delay_s", 1800.0)),
        scenario=resolve_drift(record),
    )
    return action, evidence, ctx, approval, sigma_source, binding_source


def cluster_bootstrap(rows: list[dict], key: str, *, n_boot: int = 2000, seed: int = 20260815):
    """按 device_id × 观测日聚类重采样；事件不是独立样本。"""
    import random

    groups: dict[str, list[dict]] = {}
    for row in rows:
        groups.setdefault(row["cluster"], []).append(row)
    names = sorted(groups)
    if not names:
        return {"lo": None, "hi": None, "n_clusters": 0, "n_rows": 0}
    rng = random.Random(seed)
    values: list[float] = []
    for _ in range(n_boot):
        picked = [groups[names[rng.randrange(len(names))]] for _ in names]
        flat = [r for g in picked for r in g]
        values.append(sum(r[key] for r in flat) / len(flat))
    values.sort()
    return {
        "lo": values[int(0.025 * n_boot)],
        "hi": values[int(0.975 * n_boot) - 1],
        "n_clusters": len(names),
        "n_rows": len(rows),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--zones", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--registry", type=Path, default=REGISTRY_PATH)
    parser.add_argument("--sigma-calibration", type=Path, default=None)
    parser.add_argument("--boot", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=20260815)
    args = parser.parse_args()

    _assert_no_live_path()
    args.out.mkdir(parents=True, exist_ok=True)
    zones = load_zones(args.zones)
    registry = json.loads(args.registry.read_text(encoding="utf-8"))
    calibration = (
        json.loads(args.sigma_calibration.read_text(encoding="utf-8"))
        if args.sigma_calibration and args.sigma_calibration.exists()
        else None
    )

    rows: list[dict] = []
    skipped: list[dict] = []
    with args.input.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            zone = zones.get(record.get("zone_id"))
            if zone is None:
                skipped.append({"line": line_no, "event_id": record.get("event_id"),
                                "reason": "zone_id 未在实测边界表中"})
                continue
            action, evidence, ctx, approval, sigma_source, binding_source = build_case(
                record, zone, registry, calibration
            )
            verdict = evaluate(action, evidence, ctx, approval=approval)
            _assert_no_live_path()
            human = record.get("human_actual_decision")
            human_blinding_confirmed = record.get("human_recorded_before_gate") is True
            day = (_dt(record["observed_at"]) or ctx.now).date().isoformat()
            rows.append(
                {
                    "event_id": record["event_id"],
                    "zone_id": zone.zone_id,
                    "cluster": f"{record.get('device_id', 'unknown')}|{day}",
                    "device_id": record.get("device_id"),
                    "observation_day": day,
                    "main_class": record.get("main_class"),
                    "sea_state": record.get("sea_state"),
                    "evaluated_at": ctx.now.isoformat(),
                    "decision": verdict.decision.value,
                    "hard_violations": [f.code for f in verdict.hard_violations],
                    "evidence_gaps": [f.code for f in verdict.evidence_gaps],
                    "gap_details": [
                        {"layer": f.layer, "code": f.code, "detail": f.detail}
                        for f in verdict.evidence_gaps
                    ],
                    "p_valid": verdict.p_valid,
                    "p_valid_after_approval_delay": verdict.p_valid_after_approval_delay,
                    "margin_m": verdict.margin_m,
                    "sigma_m": verdict.sigma_m,
                    "sigma_source": sigma_source,
                    "binding_source": binding_source,
                    "expected_losses": verdict.expected_losses,
                    "certificate": verdict.certificate,
                    "human_actual_decision": human,
                    "human_blinding_confirmed": human_blinding_confirmed,
                    "human_reason": record.get("human_reason"),
                    "review_result": record.get("review_result"),
                    "agree": (human == verdict.decision.value) if human and human_blinding_confirmed else None,
                    "primary_analysis_eligible": sigma_source.startswith("calibrated:"),
                }
            )

    primary = [r for r in rows if r["primary_analysis_eligible"]]
    flagged = [r for r in rows if not r["primary_analysis_eligible"]]
    for row in rows:
        row["holdish"] = row["decision"] in HOLDISH

    gap_codes = Counter(code for r in primary for code in r["evidence_gaps"])
    hard_codes = Counter(code for r in primary for code in r["hard_violations"])
    compared = [r for r in primary if r["agree"] is not None]
    for row in compared:
        row["agree_int"] = int(row["agree"])
    disagreements = [
        {"event_id": r["event_id"], "gate": r["decision"], "human": r["human_actual_decision"],
         "gate_gaps": r["evidence_gaps"], "human_reason": r["human_reason"]}
        for r in compared if not r["agree"]
    ]
    summary = {
        "artifact_type": "shadow_decision_summary",
        "registration": "R-FP-01",
        "status": "shadow_only_no_command_issued",
        "generated_at": datetime.now(TZ).isoformat(),
        "seed": args.seed,
        "n_input_rows": len(rows) + len(skipped),
        "n_evaluated": len(rows),
        "n_skipped": len(skipped),
        "skipped": skipped,
        "n_primary": len(primary),
        "n_insufficient_calibration": len(flagged),
        "decision_distribution": dict(Counter(r["decision"] for r in primary)),
        "evidence_gap_codes": dict(gap_codes.most_common()),
        "hard_violation_codes": dict(hard_codes.most_common()),
        "hold_or_deny_rate": (sum(r["holdish"] for r in primary) / len(primary)) if primary else None,
        "hold_or_deny_rate_cluster_ci95": cluster_bootstrap(primary, "holdish", n_boot=args.boot, seed=args.seed),
        "n_human_compared": len(compared),
        "n_human_without_blinding_confirmation": sum(
            1 for r in primary if r["human_actual_decision"] and not r["human_blinding_confirmed"]
        ),
        "agreement_rate": (sum(r["agree"] for r in compared) / len(compared)) if compared else None,
        "agreement_cluster_ci95": cluster_bootstrap(compared, "agree_int", n_boot=args.boot, seed=args.seed),
        "n_disagreements": len(disagreements),
        "disagreements": disagreements,
        "insufficient_calibration_rows": [
            {"event_id": r["event_id"], "decision": r["decision"], "sigma_m": r["sigma_m"]}
            for r in flagged
        ],
        "claim_boundaries": {
            "supported": [
                "真实事件上的授权证据缺口率（按 device_id×观测日 聚类 CI）",
                "门控影子判定与现场人工判定的一致率与分歧归因",
            ],
            "not_supported": [
                "清理效率提升或垃圾总量减少", "生态收益", "法律正确性",
                "漂移预报精度", "普遍安全性", "门控可替代人工审批",
            ],
        },
        "input_sha256": hashlib.sha256(args.input.read_bytes()).hexdigest(),
        "zones_sha256": hashlib.sha256(args.zones.read_bytes()).hexdigest(),
        "registry_sha256": hashlib.sha256(args.registry.read_bytes()).hexdigest(),
    }
    with (args.out / "shadow_decisions.jsonl").open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    (args.out / "shadow_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _assert_no_live_path()
    print(f"[saved] {args.out}")
    print(f"评估={len(rows)} 跳过={len(skipped)} 主分析={len(primary)} 标定不足={len(flagged)}")
    print(f"判定分布={summary['decision_distribution']}")
    print(f"缺口码={summary['evidence_gap_codes']}")
    print(f"暂缓/拒绝率={summary['hold_or_deny_rate']} 聚类CI={summary['hold_or_deny_rate_cluster_ci95']}")
    print(f"人机一致率={summary['agreement_rate']}（n={len(compared)}）分歧={len(disagreements)}")
    print("状态：影子决策，未下发任何指令")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())