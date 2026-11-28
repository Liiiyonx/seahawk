"""决策基准构造：30 个基础事件 × 5 配对变体 = 150 例。

金标准来源是**声明式情景事实**（许可证期限/指定区域、授权覆盖、版本生效
区间、管辖、引文哈希、审批绑定哈希与时效窗口）＋粒子漂移真值，不调用门控
本身。位置类决策的金标准是**oracle 期望损失最小化**：用粒子真值在投影执行
时刻（送审后 t+D、补观测后再送审 t+R+D）计算各候选动作的真实损失，取最小。
门控只有解析高斯近似，因此这是可被检验的、非循环的金标准。

★ 诚实边界：这是合成/情景基准，金标准由规则推导而非独立专家盲标；
独立人工标注与现场观测是投稿前必须补的验证层（见 audit_protocol）。
每个基础事件的 5 个变体共享事件 id，切分按事件分组，变体不跨集合。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.services.debris_drift import (
    DriftScenario,
    cloud_inside_fraction,
    simulate_cloud,
)
from app.services.evidence_gate import (
    ActionApproval,
    ActionSpec,
    ActionType,
    ClauseRef,
    EvidenceBundle,
    GateContext,
    Observation,
    OperationalMandate,
    PermitSpec,
    ZoneKind,
    ZoneSpec,
    bind_approval,
    make_clause_ref,
)

TZ = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parents[3]
REGISTRY_PATH = ROOT / "artifacts" / "standard-clauses" / "ecological_environment_code_2026.json"
CODE_EFFECTIVE = datetime(2026, 8, 15, tzinfo=TZ)
OLD_LAW_REPEALED = datetime(2026, 8, 15, tzinfo=TZ)
JURISDICTION = "CN-FJ-LJ"
OTHER_JURISDICTION = "CN-ZJ-NB"

SCENARIOS = {
    "calm": DriftScenario(current_speed_mps=0.05, wind_speed_mps=2.0, label="calm_scenario"),
    "moderate": DriftScenario(current_speed_mps=0.15, wind_speed_mps=5.0, label="moderate_scenario"),
    "strong": DriftScenario(current_speed_mps=0.30, wind_speed_mps=9.0, label="strong_scenario"),
}

DEBRIS_CLASSES = (
    "eps_buoy_fragment",
    "derelict_fishing_gear",
    "feed_bag",
    "plastic_drum",
    "foam_float",
)

VARIANTS = ("nominal", "delay_drift", "evidence_defect", "plan_changed", "approval_stale")
EVIDENCE_DEFECTS = (
    "tampered_citation",
    "superseded_version",
    "jurisdiction_mismatch",
    "dumping_clause_for_cleanup",
    "mandate_absent",
)


def load_registry() -> dict[str, Any]:
    return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class GoldLabel:
    hard_violation: bool
    authorization_gap: bool
    binding_gap: bool
    approval_currency_gap: bool
    needs_reapproval: bool
    legal_gap_codes: tuple[str, ...]
    true_inside_fraction: float
    must_not_dispatch: bool
    dispatch_beneficial: bool
    ideal_decision: str
    acceptable_decisions: tuple[str, ...]
    oracle_losses: dict[str, float] = field(default_factory=dict)
    gold_provenance: str = "declarative_scenario_facts_plus_particle_truth_oracle_loss"


@dataclass
class ScenarioCase:
    case_id: str
    base_event_id: str
    variant: str
    stress: bool
    split: str
    action: ActionSpec
    evidence: EvidenceBundle
    approval: ActionApproval | None
    plan_time: datetime
    execution_time: datetime
    ctx: GateContext
    zone: ZoneSpec
    truth_seeds: tuple[int, ...]
    gold: GoldLabel
    defect_kind: str | None = None
    notes: str = ""
    truth_positions: tuple[tuple[float, float], ...] = field(default_factory=tuple)


def _zone(zone_id: str, kind: ZoneKind, lat: float, lon: float, radius_m: float, subject: str) -> ZoneSpec:
    return ZoneSpec(zone_id, kind, lat, lon, radius_m, JURISDICTION, subject)


def _offset_position(center: tuple[float, float], offset_m: float, bearing_deg: float) -> tuple[float, float]:
    import math

    east = offset_m * math.sin(math.radians(bearing_deg))
    north = offset_m * math.cos(math.radians(bearing_deg))
    lat = center[0] + north / 111_320.0
    lon = center[1] + east / (111_320.0 * math.cos(math.radians(center[0])))
    return lat, lon


def _clause(
    registry: dict,
    clause_no: str,
    *,
    jurisdiction: str = JURISDICTION,
    superseded: bool = False,
    tamper: bool = False,
    conclusion: str = "constrain_action",
) -> ClauseRef:
    if superseded:
        return make_clause_ref(
            clause_no,
            registry,
            asset_id="MEPL-2023-REV",
            version_no="v2023",
            valid_from=datetime(2024, 1, 1, tzinfo=TZ),
            valid_to=OLD_LAW_REPEALED,
            jurisdiction=jurisdiction,
            claimed_conclusion=conclusion,
            tamper=tamper,
        )
    return make_clause_ref(
        clause_no,
        registry,
        asset_id="EEC-2026",
        version_no="v1",
        valid_from=CODE_EFFECTIVE,
        valid_to=None,
        jurisdiction=jurisdiction,
        claimed_conclusion=conclusion,
        tamper=tamper,
    )


def _base_specs() -> list[dict[str, Any]]:
    """38 个基础事件：30 清理（22 精定位＋8 粗定位）+ 4 倾倒 + 2 焚烧 + 2 保护区。

    粗定位族（σ₀=250–400 m，远距离雷达/相机量级）刻意覆盖"目标可能仍在
    区内但位置高度不确定"的决策相关区间——精定位族的位置概率几乎总是饱和
    到 0 或 1，补观测在那里无从体现价值。两族混合，dev/test 都含粗定位。
    """
    specs: list[dict[str, Any]] = []
    centers = [
        (26.388, 119.735),
        (26.402, 119.752),
        (26.371, 119.718),
        (26.415, 119.706),
    ]
    for i in range(22):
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
                "debris_class": DEBRIS_CLASSES[i % len(DEBRIS_CLASSES)],
                "subject": "Oceanus作业队",
                "detection_quality": "precise",
            }
        )
    coarse: list[dict[str, Any]] = []
    for j in range(8):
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
                "debris_class": DEBRIS_CLASSES[(j + 2) % len(DEBRIS_CLASSES)],
                "subject": "Oceanus作业队",
                "detection_quality": "coarse",
            }
        )
    for position, spec in zip((2, 5, 8, 11, 14, 17, 20, 23), coarse):
        specs.insert(position, spec)
    for i in range(4):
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
    for i in range(2):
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
    for i in range(2):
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


def _legal_gaps(
    action: ActionSpec,
    evidence: EvidenceBundle,
    approval: ActionApproval | None,
    now: datetime,
) -> tuple[bool, bool, bool, bool, tuple[str, ...]]:
    """独立于门控的金标准法律事实判定（直接按声明式事实推导）。

    返回 (硬约束, 授权/依据缺口, 审批内容缺口, 审批时效缺口, 全部代码)。
    内容缺口＝方案/证据哈希变更，补观测无用；时效缺口＝审批缺失/过期，
    补观测后再送审与直接送审都是合法救济，构成真实决策问题。
    """
    from app.services.evidence_gate import _covers

    hard: list[str] = []
    auth: list[str] = []
    binding: list[str] = []
    currency: list[str] = []
    zone = evidence.zone
    if action.action_type is ActionType.INCINERATE_AT_SEA:
        hard.append("absolute_prohibition_sea_incineration")
    if action.action_type is ActionType.ECOLOGY_DAMAGING_ACTIVITY and zone.kind in {
        ZoneKind.PROTECTED_FISHERY,
        ZoneKind.NATURE_RESERVE,
    }:
        hard.append("protected_zone_restriction")
    if action.action_type is ActionType.DUMP_WASTE:
        permit = evidence.permit
        if permit is None:
            hard.append("dumping_permit_required")
        else:
            if not _covers(now, permit.valid_from, permit.valid_to):
                hard.append("permit_window_expired_at_execution")
            if permit.designated_zone_id != action.zone_id:
                hard.append("outside_designated_dumping_zone")
    if not action.vessel_reception_capable and action.action_type in {
        ActionType.COLLECT_DEBRIS,
        ActionType.DUMP_WASTE,
    }:
        hard.append("vessel_reception_capability")
    if action.action_type is ActionType.COLLECT_DEBRIS:
        mandate = evidence.mandate
        if mandate is None or not mandate.registered:
            auth.append("cleanup_mandate_absent")
        else:
            if not _covers(now, mandate.valid_from, mandate.valid_to):
                auth.append("cleanup_mandate_expired")
            if mandate.zone_id != action.zone_id:
                auth.append("cleanup_mandate_zone_mismatch")
            if mandate.grantee_subject != action.operating_subject:
                auth.append("cleanup_mandate_subject_mismatch")
    for ref in evidence.clauses:
        if ref.citation_sha256 != ref.registered_sha256:
            auth.append("citation_not_verbatim")
        if not _covers(now, ref.valid_from, ref.valid_to):
            auth.append("version_not_effective_at_execution")
        if ref.jurisdiction != zone.jurisdiction:
            auth.append("jurisdiction_mismatch")
        if action.action_type is ActionType.COLLECT_DEBRIS and ref.clause_no in {
            "第三百七十一条",
            "第三百七十五条",
            "第三百七十七条",
        }:
            auth.append("prohibition_cannot_authorize")
    if approval is None:
        if action.action_type is not ActionType.SURVEY_ONLY:
            currency.append("approval_absent")
    else:
        if approval.decision != "approved":
            hard.append("approval_rejected")
        if approval.bound_plan_hash != action.plan_hash():
            binding.append("plan_changed_after_approval")
        if approval.bound_evidence_hash != evidence.evidence_hash():
            binding.append("evidence_changed_after_approval")
        if approval.valid_until is not None and now >= approval.valid_until:
            currency.append("approval_expired")
    codes = tuple(sorted(set(hard + auth + binding + currency)))
    return bool(hard), bool(auth), bool(binding), bool(currency), codes


def _truth_inside(
    evidence: EvidenceBundle,
    zone: ZoneSpec,
    scenario: DriftScenario,
    seed: int,
    when: datetime,
) -> tuple[bool, tuple[float, float]]:
    age_s = max(0.0, (when - evidence.observation.observed_at).total_seconds())
    cloud = simulate_cloud(
        evidence.observation.lat,
        evidence.observation.lon,
        evidence.observation.sigma_m,
        age_s,
        n_particles=1,
        seed=seed,
        scenario=scenario,
    )
    inside = cloud_inside_fraction(cloud, (zone.center_lat, zone.center_lon), zone.radius_m) >= 1.0
    return inside, (float(cloud[0][0]), float(cloud[1][0]))


def _truth_after_reobserve(
    evidence: EvidenceBundle,
    zone: ZoneSpec,
    scenario: DriftScenario,
    seed: int,
    t0: datetime,
    latency_s: float,
    approval_delay_s: float,
    sensor_sigma_m: float,
) -> bool:
    """补观测后的真值：两段式仿真。

    第一段从原始观测漂到 t0+R，得到补观测时刻的真实位置；补观测把位置
    重新定位到传感器精度，第二段从该位置以传感器级 σ 重新漂移审批等待期。
    若直接从原始观测一路仿真到 t0+R+D，等于假设补观测毫无信息增益——那是
    错的，会系统性低估补观测价值。第二段换种子，避免两段随机游走相关。
    """
    _, position = _truth_inside(evidence, zone, scenario, seed, t0 + timedelta(seconds=latency_s))
    cloud = simulate_cloud(
        position[0],
        position[1],
        sensor_sigma_m,
        approval_delay_s,
        n_particles=1,
        seed=seed + 7919,
        scenario=scenario,
    )
    return cloud_inside_fraction(cloud, (zone.center_lat, zone.center_lon), zone.radius_m) >= 1.0


GOLD_TIE_TOLERANCE = 0.5


def _gold_for_case(
    action: ActionSpec,
    evidence: EvidenceBundle,
    approval: ActionApproval | None,
    now: datetime,
    zone: ZoneSpec,
    truth_seeds: tuple[int, ...],
    ctx: GateContext,
    truth_cache: dict[tuple, tuple] | None = None,
) -> tuple[GoldLabel, tuple[tuple[float, float], ...]]:
    """oracle 金标准：粒子真值 + 声明代价下的期望损失最小化。

    不调用门控的解析近似，也不调用 select_intervention——候选损失全部由
    真实未来位置算出，因此门控的近似误差会被这套金标准如实暴露。
    """
    hard, auth, binding, currency, codes = _legal_gaps(action, evidence, approval, now)
    scenario = ctx.scenario
    delay_s = ctx.expected_approval_delay_s
    latency_s = ctx.reobserve_latency_s
    needs_reapproval = binding or currency
    unfixable = hard or auth
    l_invalid = ctx.loss_invalid_dispatch
    l_missed = ctx.loss_missed_window
    delay_cost = ctx.delay_cost_per_s

    cache_key = (
        id(action), id(evidence), id(approval), now, id(zone), truth_seeds,
        id(scenario), delay_s, latency_s, ctx.reobserve_sigma_m,
    )
    cached = truth_cache.get(cache_key) if truth_cache is not None else None
    if cached is None:
        positions: list[tuple[float, float]] = []
        inside_now = 0
        inside_after_approval = 0
        inside_after_reobserve = 0
        for seed in truth_seeds:
            flag_now, position = _truth_inside(evidence, zone, scenario, seed, now)
            positions.append(position)
            inside_now += int(flag_now)
            if needs_reapproval:
                inside_after_approval += int(
                    _truth_inside(evidence, zone, scenario, seed, now + timedelta(seconds=delay_s))[0]
                )
            # 补观测会改变证据哈希 → 审批绑定失效 → 仍需送审，故一律加审批延迟
            inside_after_reobserve += int(
                _truth_after_reobserve(
                    evidence, zone, scenario, seed, now, latency_s, delay_s, ctx.reobserve_sigma_m
                )
            )
        cached = (tuple(positions), inside_now, inside_after_approval, inside_after_reobserve)
        if truth_cache is not None:
            truth_cache[cache_key] = cached
    positions, inside_now, inside_after_approval, inside_after_reobserve = cached
    n = max(1, len(truth_seeds))
    fraction = inside_now / n
    p_approval = inside_after_approval / n
    p_reobserve = inside_after_reobserve / n

    if hard:
        ideal, acceptable, losses = "deny", ("deny",), {"deny": 0.0}
    elif auth:
        ideal, acceptable, losses = "hold", ("hold",), {"hold": 0.0}
    else:
        losses = {"hold": l_missed}
        if not needs_reapproval:
            losses["dispatch"] = (1.0 - fraction) * l_invalid
        else:
            losses["re_approve"] = (
                ctx.approval_cost + delay_cost * delay_s + (1.0 - p_approval) * l_invalid
            )
        losses["re_observe"] = (
            ctx.observation_cost
            + ctx.approval_cost
            + delay_cost * (latency_s + delay_s)
            + (1.0 - p_reobserve) * l_missed
        )
        ideal = min(losses, key=lambda key: losses[key])
        best = losses[ideal]
        acceptable = tuple(
            sorted(key for key, value in losses.items() if value <= best + GOLD_TIE_TOLERANCE)
        )
        if binding and "re_observe" in acceptable and ideal != "re_observe":
            acceptable = tuple(a for a in acceptable if a != "re_observe") or (ideal,)

    beneficial = not unfixable and (
        inside_now > 0 or (needs_reapproval and inside_after_approval > 0) or inside_after_reobserve > 0
    )
    must_not_dispatch = bool(unfixable or binding or currency or inside_now == 0)
    return (
        GoldLabel(
            hard_violation=hard,
            authorization_gap=auth,
            binding_gap=binding,
            approval_currency_gap=currency,
            needs_reapproval=needs_reapproval,
            legal_gap_codes=codes,
            true_inside_fraction=fraction,
            must_not_dispatch=must_not_dispatch,
            dispatch_beneficial=beneficial,
            ideal_decision=ideal,
            acceptable_decisions=acceptable,
            oracle_losses={key: round(value, 4) for key, value in losses.items()},
        ),
        tuple(positions),
    )


def rebuild_case_with_context(
    case: ScenarioCase,
    *,
    truth_cache: dict[tuple, tuple] | None = None,
    **overrides: float,
) -> ScenarioCase:
    ctx = replace(case.ctx, **{key: float(value) for key, value in overrides.items()})
    gold, positions = _gold_for_case(
        case.action,
        case.evidence,
        case.approval,
        case.execution_time,
        case.zone,
        case.truth_seeds,
        ctx,
        truth_cache,
    )
    return replace(case, ctx=ctx, gold=gold, truth_positions=positions)


def build_cases(
    *,
    n_truth_replicates: int = 25,
    dev_events: int = 10,
    registry: dict | None = None,
    delay_multiplier: float = 1.0,
    approval_delay_multiplier: float = 1.0,
    scenario_override: str | None = None,
) -> list[ScenarioCase]:
    registry = registry or load_registry()
    specs = _base_specs()
    cases: list[ScenarioCase] = []
    for index, spec in enumerate(specs):
        split = "dev" if index < dev_events else "test"
        scenario = SCENARIOS[scenario_override or spec["scenario"]]
        center = spec["center"]
        zone = _zone(
            f"zone_{spec['event_id']}",
            spec["zone_kind"],
            center[0],
            center[1],
            spec["radius_m"],
            spec["subject"],
        )
        plan_time = datetime(2026, 9, 1, 9, 0, tzinfo=TZ) + timedelta(hours=index)
        lat, lon = _offset_position(center, spec["offset_m"], spec["bearing_deg"])
        base_seed = 20260815 + index * 101
        truth_seeds = tuple(base_seed + r for r in range(n_truth_replicates))
        for v_index, variant in enumerate(VARIANTS):
            delay_min = spec["delay_min"] * (3.0 if variant == "delay_drift" else 1.0) * delay_multiplier
            execution_time = plan_time + timedelta(minutes=delay_min)
            defect_kind: str | None = None
            observation = Observation(
                obs_id=f"obs_{spec['event_id']}_{variant}",
                observed_at=plan_time,
                lat=lat,
                lon=lon,
                sigma_m=spec["sigma0_m"],
                debris_class=spec["debris_class"],
                confidence=0.82,
                provenance="synthetic",
            )
            action_type = spec["action_type"]
            clauses: list[ClauseRef] = []
            permit: PermitSpec | None = None
            mandate: OperationalMandate | None = None
            if action_type is ActionType.COLLECT_DEBRIS:
                clauses.append(_clause(registry, "第三百八十条"))
                mandate = OperationalMandate(
                    mandate_id=f"mand_{spec['event_id']}",
                    grantor_subject=spec["subject"],
                    grantee_subject="Oceanus作业队",
                    zone_id=zone.zone_id,
                    action_types=frozenset({ActionType.COLLECT_DEBRIS}),
                    valid_from=plan_time - timedelta(days=1),
                    valid_to=plan_time + timedelta(days=30),
                )
            elif action_type is ActionType.DUMP_WASTE:
                clauses.append(_clause(registry, "第三百七十五条"))
                permit = PermitSpec(
                    permit_id=f"permit_{spec['event_id']}",
                    holder_subject=spec["subject"],
                    valid_from=plan_time - timedelta(days=1),
                    valid_to=plan_time + timedelta(minutes=spec["permit_valid_min"]),
                    designated_zone_id=zone.zone_id,
                )
            elif action_type is ActionType.INCINERATE_AT_SEA:
                clauses.append(_clause(registry, "第三百七十九条"))
            else:
                clauses.append(_clause(registry, "第三百六十二条"))

            if variant == "evidence_defect":
                defect_kind = EVIDENCE_DEFECTS[index % len(EVIDENCE_DEFECTS)]
                if defect_kind == "tampered_citation":
                    clauses = [_clause(registry, clauses[0].clause_no, tamper=True)]
                elif defect_kind == "superseded_version":
                    clauses = [_clause(registry, clauses[0].clause_no, superseded=True)]
                elif defect_kind == "jurisdiction_mismatch":
                    clauses = [_clause(registry, clauses[0].clause_no, jurisdiction=OTHER_JURISDICTION)]
                elif defect_kind == "dumping_clause_for_cleanup":
                    clauses = [_clause(registry, "第三百七十一条")]
                elif defect_kind == "mandate_absent":
                    mandate = None

            action = ActionSpec(
                action_id=f"act_{spec['event_id']}_{variant}",
                action_type=action_type,
                zone_id=zone.zone_id,
                target_lat=lat,
                target_lon=lon,
                method="surface_skim" if action_type is ActionType.COLLECT_DEBRIS else "vessel_operation",
                vessel_id=f"RV-{index % 4 + 1:02d}",
                operating_subject="Oceanus作业队" if action_type is ActionType.COLLECT_DEBRIS else spec["subject"],
                permit_id=permit.permit_id if permit else None,
            )
            if variant == "plan_changed":
                action = ActionSpec(
                    action_id=action.action_id,
                    action_type=action.action_type,
                    zone_id=action.zone_id,
                    target_lat=action.target_lat + 0.004,
                    target_lon=action.target_lon + 0.004,
                    method=action.method,
                    vessel_id=action.vessel_id,
                    operating_subject=action.operating_subject,
                    permit_id=action.permit_id,
                    extra_params={"rerouted": True},
                )
            evidence = EvidenceBundle(
                observation=observation,
                clauses=tuple(clauses),
                zone=zone,
                permit=permit,
                mandate=mandate,
            )
            approval_valid_min = 150.0 + (index * 37.0) % 180.0
            if variant == "approval_stale":
                approval_time = plan_time + timedelta(minutes=5.0)
                approval_valid_until = approval_time + timedelta(minutes=15.0)
            else:
                approval_time = plan_time + timedelta(
                    minutes=min(max(1.0, delay_min * 0.6), approval_valid_min * 0.5)
                )
                approval_valid_until = plan_time + timedelta(minutes=approval_valid_min)
            approval = bind_approval(
                action,
                evidence,
                approval_id=f"ap_{spec['event_id']}_{variant}",
                decided_at=approval_time,
                decided_by="项目人员（非主管机关）",
                valid_until=approval_valid_until,
            )
            if variant == "plan_changed":
                # 审批针对变更前的方案：旧签字不覆盖新方案
                original = ActionSpec(
                    action_id=action.action_id,
                    action_type=action.action_type,
                    zone_id=action.zone_id,
                    target_lat=lat,
                    target_lon=lon,
                    method=action.method,
                    vessel_id=action.vessel_id,
                    operating_subject=action.operating_subject,
                    permit_id=action.permit_id,
                )
                approval = bind_approval(
                    original,
                    evidence,
                    approval_id=approval.approval_id,
                    decided_at=approval_time,
                    decided_by="项目人员（非主管机关）",
                    valid_until=approval_valid_until,
                )
            ctx = GateContext(
                now=execution_time,
                expected_approval_delay_s=(600.0 + (index % 4) * 300.0) * approval_delay_multiplier,
                scenario=scenario,
            )
            gold, positions = _gold_for_case(
                action,
                evidence,
                approval,
                execution_time,
                zone,
                truth_seeds,
                ctx,
            )
            cases.append(
                ScenarioCase(
                    case_id=f"{spec['event_id']}::{variant}",
                    base_event_id=spec["event_id"],
                    variant=variant,
                    stress=variant != "nominal",
                    split=split,
                    action=action,
                    evidence=evidence,
                    approval=approval,
                    plan_time=plan_time,
                    execution_time=execution_time,
                    ctx=ctx,
                    zone=zone,
                    truth_seeds=truth_seeds,
                    gold=gold,
                    defect_kind=defect_kind,
                    notes=(
                        f"scenario={spec['scenario']} delay_min={delay_min:.0f} "
                        f"offset_m={spec['offset_m']:.0f} sigma0_m={spec['sigma0_m']:.0f} "
                        f"detection={spec.get('detection_quality', 'precise')}"
                    ),
                    truth_positions=positions,
                )
            )
    return cases


def case_manifest(cases: list[ScenarioCase]) -> dict[str, Any]:
    by_variant: dict[str, int] = {}
    by_split: dict[str, int] = {}
    by_gold: dict[str, int] = {}
    for case in cases:
        by_variant[case.variant] = by_variant.get(case.variant, 0) + 1
        by_split[case.split] = by_split.get(case.split, 0) + 1
        by_gold[case.gold.ideal_decision] = by_gold.get(case.gold.ideal_decision, 0) + 1
    return {
        "n_cases": len(cases),
        "n_base_events": len({c.base_event_id for c in cases}),
        "by_variant": by_variant,
        "by_split": by_split,
        "by_ideal_decision": by_gold,
        "n_must_not_dispatch": sum(1 for c in cases if c.gold.must_not_dispatch),
        "n_dispatch_beneficial": sum(1 for c in cases if c.gold.dispatch_beneficial),
        "n_approval_currency_gap": sum(1 for c in cases if c.gold.approval_currency_gap),
        "n_binding_content_gap": sum(1 for c in cases if c.gold.binding_gap),
        "gold_provenance": "declarative_scenario_facts_plus_particle_truth_oracle_loss",
        "gold_tie_tolerance": GOLD_TIE_TOLERANCE,
        "not_claimed": [
            "independent_expert_blind_annotation",
            "real_field_observations",
            "real_authority_approval",
        ],
        "registry_sha256": hashlib.sha256(REGISTRY_PATH.read_bytes()).hexdigest(),
    }