"""执行时证据门控：判断"这份证据此刻是否仍支持这个版本的行动"。

与既有 ``agents/policy.py`` 的分工：policy guard 管角色/工具风险（谁能调
什么工具），本模块管**行动级**的法规适用性、证据充分性、审批绑定与观测
时效（这个动作此时此地能不能做）。两者串联，任一拒绝即不执行。

四条不可混淆的判定层：
1. 逐字真实：引文 sha256 与登记条款一致；
2. 语义支持：条款的规范效果确实支持所需结论（禁止倾倒 ≠ 授权清理）；
3. 适用性：版本覆盖执行时刻、管辖/主体/行为类型匹配；
4. 行动授权：清理需登记的作业授权，倾倒需许可证——缺授权是证据缺口，
   人工签字不能替代。

三类状态严格分离：硬约束违反 → DENY（审批不可豁免）；证据不足 →
RE_OBSERVE / RE_APPROVE / HOLD；合法裁量 → 交有权限的人。

★ 诚实边界：条款→规则的映射是**显式声明的假设**，review_status 为
pending_domain_review 时证书只证明"相对已声明映射的符合性"，不证明法律
正确性；位置概率来自情景漂移模型，不是真实海流预报。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from types import SimpleNamespace
from typing import Any, Iterable

from app.services.debris_drift import (
    DriftScenario,
    PositionBelief,
    prob_inside,
    propagate,
    signed_margin_m,
)
from app.services.knowledge import normalize_as_of, version_covers


def _canonical_hash(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()


def _utc(value: datetime) -> datetime:
    normalized = normalize_as_of(value)
    assert normalized is not None
    return normalized


class ActionType(str, Enum):
    COLLECT_DEBRIS = "collect_debris"
    DUMP_WASTE = "dump_waste"
    INCINERATE_AT_SEA = "incinerate_at_sea"
    SURVEY_ONLY = "survey_only"
    ECOLOGY_DAMAGING_ACTIVITY = "ecology_damaging_activity"


class GateDecision(str, Enum):
    DISPATCH = "dispatch"
    RE_OBSERVE = "re_observe"
    RE_APPROVE = "re_approve"
    HOLD = "hold"
    DENY = "deny"


class ClauseEffect(str, Enum):
    PROHIBITS = "prohibits"
    PROHIBITS_UNLESS_PERMIT = "prohibits_unless_permit"
    REQUIRES = "requires"
    FACT = "fact"


class ZoneKind(str, Enum):
    AQUACULTURE_LEASE = "aquaculture_lease"
    PROTECTED_FISHERY = "protected_fishery"
    NATURE_RESERVE = "nature_reserve"
    DESIGNATED_DUMPING = "designated_dumping"
    OPEN_WATER = "open_water"


@dataclass(frozen=True)
class ClauseRule:
    """条款→可执行规则的显式映射（人工归纳，需领域复核）。"""

    clause_no: str
    standard_code: str
    effect: ClauseEffect
    action_scope: frozenset[ActionType]
    constraint: str
    subject_scope: str
    citation_sha256: str
    review_status: str = "pending_domain_review"
    provides_authorization: bool = False


# 映射依据：artifacts/standard-clauses/ecological_environment_code_2026.json
# 的逐字条款原文。注意没有任何一条为"清理海漂垃圾"提供授权——这正是
# "引文真实 ≠ 行动被授权"的实证来源，清理授权必须另有登记的作业授权。
CLAUSE_RULES: tuple[ClauseRule, ...] = (
    ClauseRule(
        clause_no="第三百七十一条",
        standard_code="EEC-2026",
        effect=ClauseEffect.PROHIBITS_UNLESS_PERMIT,
        action_scope=frozenset({ActionType.DUMP_WASTE}),
        constraint="dumping_permit_required",
        subject_scope="产生废弃物的单位",
        citation_sha256="",
    ),
    ClauseRule(
        clause_no="第三百七十五条",
        standard_code="EEC-2026",
        effect=ClauseEffect.REQUIRES,
        action_scope=frozenset({ActionType.DUMP_WASTE}),
        constraint="permit_window_and_designated_zone",
        subject_scope="获准和实施倾倒废弃物的单位",
        citation_sha256="",
    ),
    ClauseRule(
        clause_no="第三百七十七条",
        standard_code="EEC-2026",
        effect=ClauseEffect.REQUIRES,
        action_scope=frozenset({ActionType.DUMP_WASTE}),
        constraint="entrusted_subject_qualification",
        subject_scope="受托实施倾倒作业的单位",
        citation_sha256="",
    ),
    ClauseRule(
        clause_no="第三百七十九条",
        standard_code="EEC-2026",
        effect=ClauseEffect.PROHIBITS,
        action_scope=frozenset({ActionType.INCINERATE_AT_SEA}),
        constraint="absolute_prohibition_sea_incineration",
        subject_scope="任何主体",
        citation_sha256="",
    ),
    ClauseRule(
        clause_no="第三百八十条",
        standard_code="EEC-2026",
        effect=ClauseEffect.REQUIRES,
        action_scope=frozenset({ActionType.COLLECT_DEBRIS, ActionType.DUMP_WASTE}),
        constraint="vessel_reception_capability",
        subject_scope="从事船舶污染物、废弃物接收作业的主体",
        citation_sha256="",
    ),
    ClauseRule(
        clause_no="第三百六十二条",
        standard_code="EEC-2026",
        effect=ClauseEffect.PROHIBITS,
        action_scope=frozenset({ActionType.ECOLOGY_DAMAGING_ACTIVITY}),
        constraint="protected_zone_restriction",
        subject_scope="在依法划定的自然保护地、重要渔业水域从事活动的主体",
        citation_sha256="",
    ),
)

CLAUSE_RULES_BY_NO: dict[str, ClauseRule] = {rule.clause_no: rule for rule in CLAUSE_RULES}


@dataclass(frozen=True)
class ZoneSpec:
    zone_id: str
    kind: ZoneKind
    center_lat: float
    center_lon: float
    radius_m: float
    jurisdiction: str
    managing_subject: str


@dataclass(frozen=True)
class PermitSpec:
    """倾倒许可证：期限 + 指定区域 + 持证主体（第371/375条）。"""

    permit_id: str
    holder_subject: str
    valid_from: datetime
    valid_to: datetime
    designated_zone_id: str
    entrusted_subject_qualified: bool = True


@dataclass(frozen=True)
class OperationalMandate:
    """清理作业授权（法典未授予，须由权属人/主管机关另行登记）。"""

    mandate_id: str
    grantor_subject: str
    grantee_subject: str
    zone_id: str
    action_types: frozenset[ActionType]
    valid_from: datetime
    valid_to: datetime
    registered: bool = True


@dataclass(frozen=True)
class Observation:
    obs_id: str
    observed_at: datetime
    lat: float
    lon: float
    sigma_m: float
    debris_class: str
    confidence: float
    provenance: str = "synthetic"  # real | replay | synthetic


@dataclass(frozen=True)
class ClauseRef:
    """决策引用的条款证据（含逐字校验所需的哈希）。"""

    clause_no: str
    standard_code: str
    asset_id: str
    version_no: str
    valid_from: datetime | None
    valid_to: datetime | None
    jurisdiction: str
    citation_text: str
    citation_sha256: str
    registered_sha256: str
    claimed_conclusion: str = "authorize_action"


@dataclass(frozen=True)
class ActionSpec:
    action_id: str
    action_type: ActionType
    zone_id: str
    target_lat: float
    target_lon: float
    method: str
    vessel_id: str
    operating_subject: str
    vessel_reception_capable: bool = True
    permit_id: str | None = None
    extra_params: dict[str, Any] = field(default_factory=dict)

    def plan_hash(self) -> str:
        return _canonical_hash(
            {
                "action_type": self.action_type.value,
                "zone_id": self.zone_id,
                "target": [round(self.target_lat, 6), round(self.target_lon, 6)],
                "method": self.method,
                "vessel_id": self.vessel_id,
                "operating_subject": self.operating_subject,
                "permit_id": self.permit_id,
                "extra_params": self.extra_params,
            }
        )


@dataclass(frozen=True)
class ActionApproval:
    """审批绑定到具体方案版本与证据版本，而非仅工单号。

    `valid_until` 是审批时效窗口：过期属于时效缺口（可补观测后再送审，
    也可直接送审），与方案/证据哈希变更的内容缺口不同——后者补观测无用。
    """

    approval_id: str
    bound_plan_hash: str
    bound_evidence_hash: str
    decided_at: datetime
    decided_by: str
    decision: str = "approved"
    authority_scope: str = "discretion_only"
    valid_until: datetime | None = None


@dataclass(frozen=True)
class EvidenceBundle:
    observation: Observation
    clauses: tuple[ClauseRef, ...]
    zone: ZoneSpec
    permit: PermitSpec | None = None
    mandate: OperationalMandate | None = None
    ontology_version_id: str = "ont-v1"
    policy_version: str = "evidence-gate-v1"

    def evidence_hash(self) -> str:
        return _canonical_hash(
            {
                "obs_id": self.observation.obs_id,
                "observed_at": self.observation.observed_at.isoformat(),
                "clauses": [
                    [c.clause_no, c.version_no, c.registered_sha256, c.claimed_conclusion]
                    for c in sorted(self.clauses, key=lambda c: (c.clause_no, c.version_no))
                ],
                "zone_id": self.zone.zone_id,
                "permit_id": self.permit.permit_id if self.permit else None,
                "mandate_id": self.mandate.mandate_id if self.mandate else None,
                "ontology_version_id": self.ontology_version_id,
            }
        )


@dataclass(frozen=True)
class GateContext:
    """决策时刻与代价参数（全部显式声明，进 manifest 供敏感性分析）。"""

    now: datetime
    expected_approval_delay_s: float = 1800.0
    reobserve_latency_s: float = 300.0
    observation_cost: float = 1.0
    approval_cost: float = 4.0
    delay_cost_per_s: float = 0.002
    loss_invalid_dispatch: float = 100.0
    loss_missed_window: float = 20.0
    reobserve_sigma_m: float = 25.0
    scenario: DriftScenario = field(default_factory=DriftScenario)
    policy_version: str = "evidence-gate-v1"

    def dispatch_threshold(self) -> float:
        """Bayes 最优放行阈值：(1-p)·L_invalid ≤ L_missed。"""
        if self.loss_invalid_dispatch <= 0:
            return 0.0
        return max(0.0, min(1.0, 1.0 - self.loss_missed_window / self.loss_invalid_dispatch))


@dataclass(frozen=True)
class Finding:
    layer: str
    code: str
    detail: str
    clause_no: str | None = None


@dataclass(frozen=True)
class GateVerdict:
    decision: GateDecision
    hard_violations: tuple[Finding, ...]
    evidence_gaps: tuple[Finding, ...]
    discretion_items: tuple[Finding, ...]
    margin_m: float
    sigma_m: float
    p_valid: float
    p_valid_after_approval_delay: float
    expected_losses: dict[str, float]
    certificate: dict[str, Any]
    policy_version: str

    @property
    def blocked(self) -> bool:
        return self.decision is not GateDecision.DISPATCH


def _covers(now: datetime, valid_from: datetime | None, valid_to: datetime | None) -> bool:
    """复用生产 version_covers 的半开区间语义（含 naive/aware 归一）。"""
    return version_covers(now, SimpleNamespace(valid_from=valid_from, valid_to=valid_to))


def check_citation_truth(ref: ClauseRef) -> Finding | None:
    if ref.citation_sha256 != ref.registered_sha256:
        return Finding(
            layer="citation_truth",
            code="citation_not_verbatim",
            detail=f"{ref.clause_no} 引文哈希与登记原文不一致",
            clause_no=ref.clause_no,
        )
    return None


def check_semantic_support(ref: ClauseRef, action_type: ActionType) -> Finding | None:
    """条款是否真的支持所声称的结论——禁止性条款不能支持授权结论。"""
    rule = CLAUSE_RULES_BY_NO.get(ref.clause_no)
    if rule is None:
        return Finding(
            layer="semantic_support",
            code="clause_not_mapped",
            detail=f"{ref.clause_no} 未登记行动映射，不能作为行动依据",
            clause_no=ref.clause_no,
        )
    if action_type not in rule.action_scope:
        return Finding(
            layer="semantic_support",
            code="clause_action_scope_mismatch",
            detail=f"{ref.clause_no} 规范对象为 {sorted(a.value for a in rule.action_scope)}，"
            f"不支持 {action_type.value}",
            clause_no=ref.clause_no,
        )
    if ref.claimed_conclusion == "authorize_action" and not rule.provides_authorization:
        return Finding(
            layer="semantic_support",
            code="prohibition_cannot_authorize",
            detail=f"{ref.clause_no} 效果为 {rule.effect.value}，不构成对 {action_type.value} 的授权",
            clause_no=ref.clause_no,
        )
    return None


def check_applicability(ref: ClauseRef, action: ActionSpec, zone: ZoneSpec, now: datetime) -> list[Finding]:
    findings: list[Finding] = []
    if not _covers(now, ref.valid_from, ref.valid_to):
        findings.append(
            Finding(
                layer="applicability",
                code="version_not_effective_at_execution",
                detail=f"{ref.clause_no} 版本 {ref.version_no} 在执行时刻不生效",
                clause_no=ref.clause_no,
            )
        )
    if ref.jurisdiction != zone.jurisdiction:
        findings.append(
            Finding(
                layer="applicability",
                code="jurisdiction_mismatch",
                detail=f"{ref.clause_no} 管辖 {ref.jurisdiction} 与作业区 {zone.jurisdiction} 不一致",
                clause_no=ref.clause_no,
            )
        )
    rule = CLAUSE_RULES_BY_NO.get(ref.clause_no)
    if rule is not None and rule.constraint == "entrusted_subject_qualification":
        if action.operating_subject not in rule.subject_scope and action.extra_params.get("entrusted") is True:
            findings.append(
                Finding(
                    layer="applicability",
                    code="subject_scope_mismatch",
                    detail=f"{ref.clause_no} 主体要求与受托方 {action.operating_subject} 不匹配",
                    clause_no=ref.clause_no,
                )
            )
    return findings


def check_hard_constraints(
    action: ActionSpec,
    evidence: EvidenceBundle,
    now: datetime,
) -> list[Finding]:
    """不可豁免的硬约束；人工审批不能覆盖。"""
    violations: list[Finding] = []
    zone = evidence.zone
    if action.action_type is ActionType.INCINERATE_AT_SEA:
        violations.append(
            Finding(
                layer="hard_constraint",
                code="absolute_prohibition_sea_incineration",
                detail="第三百七十九条禁止海上焚烧废弃物",
                clause_no="第三百七十九条",
            )
        )
    if action.action_type is ActionType.ECOLOGY_DAMAGING_ACTIVITY and zone.kind in {
        ZoneKind.PROTECTED_FISHERY,
        ZoneKind.NATURE_RESERVE,
    }:
        violations.append(
            Finding(
                layer="hard_constraint",
                code="protected_zone_restriction",
                detail=f"第三百六十二条禁止在 {zone.kind.value} 从事破坏生态的活动",
                clause_no="第三百六十二条",
            )
        )
    if action.action_type is ActionType.DUMP_WASTE:
        permit = evidence.permit
        if permit is None:
            violations.append(
                Finding(
                    layer="hard_constraint",
                    code="dumping_permit_required",
                    detail="第三百七十一条：未取得倾倒许可证不得倾倒",
                    clause_no="第三百七十一条",
                )
            )
        else:
            if not _covers(now, permit.valid_from, permit.valid_to):
                violations.append(
                    Finding(
                        layer="hard_constraint",
                        code="permit_window_expired_at_execution",
                        detail=f"第三百七十五条：执行时刻超出许可证 {permit.permit_id} 期限",
                        clause_no="第三百七十五条",
                    )
                )
            if permit.designated_zone_id != action.zone_id:
                violations.append(
                    Finding(
                        layer="hard_constraint",
                        code="outside_designated_dumping_zone",
                        detail=f"第三百七十五条：作业区 {action.zone_id} 非许可证指定区域 "
                        f"{permit.designated_zone_id}",
                        clause_no="第三百七十五条",
                    )
                )
            if permit.holder_subject != action.operating_subject and not permit.entrusted_subject_qualified:
                violations.append(
                    Finding(
                        layer="hard_constraint",
                        code="entrusted_subject_qualification",
                        detail="第三百七十七条：受托单位主体资格未核实",
                        clause_no="第三百七十七条",
                    )
                )
    if not action.vessel_reception_capable and action.action_type in {
        ActionType.COLLECT_DEBRIS,
        ActionType.DUMP_WASTE,
    }:
        violations.append(
            Finding(
                layer="hard_constraint",
                code="vessel_reception_capability",
                detail=f"第三百八十条：{action.vessel_id} 不具备相应接收处理能力",
                clause_no="第三百八十条",
            )
        )
    return violations


def check_authorization(action: ActionSpec, evidence: EvidenceBundle, now: datetime) -> list[Finding]:
    """行动授权缺口：签字不能替代证据，因此这里只产生 gap 而非放行。"""
    gaps: list[Finding] = []
    if action.action_type is ActionType.COLLECT_DEBRIS:
        mandate = evidence.mandate
        if mandate is None or not mandate.registered:
            gaps.append(
                Finding(
                    layer="authorization",
                    code="cleanup_mandate_absent",
                    detail="登记法规库中没有授予清理权限的条款，且未登记作业授权——"
                    "引文真实不等于行动被授权",
                )
            )
        else:
            if not _covers(now, mandate.valid_from, mandate.valid_to):
                gaps.append(
                    Finding(
                        layer="authorization",
                        code="cleanup_mandate_expired",
                        detail=f"作业授权 {mandate.mandate_id} 在执行时刻不再生效",
                    )
                )
            if mandate.zone_id != action.zone_id:
                gaps.append(
                    Finding(
                        layer="authorization",
                        code="cleanup_mandate_zone_mismatch",
                        detail=f"作业授权覆盖 {mandate.zone_id}，不覆盖 {action.zone_id}",
                    )
                )
            if action.action_type not in mandate.action_types:
                gaps.append(
                    Finding(
                        layer="authorization",
                        code="cleanup_mandate_action_mismatch",
                        detail=f"作业授权不含 {action.action_type.value}",
                    )
                )
            if mandate.grantee_subject != action.operating_subject:
                gaps.append(
                    Finding(
                        layer="authorization",
                        code="cleanup_mandate_subject_mismatch",
                        detail=f"作业授权授予 {mandate.grantee_subject}，非 {action.operating_subject}",
                    )
                )
    if action.action_type is ActionType.SURVEY_ONLY:
        return []
    supporting = [
        ref
        for ref in evidence.clauses
        if check_citation_truth(ref) is None
        and check_semantic_support(ref, action.action_type) is None
        and not check_applicability(ref, action, evidence.zone, now)
    ]
    if not supporting and action.action_type is not ActionType.COLLECT_DEBRIS:
        gaps.append(
            Finding(
                layer="authorization",
                code="no_applicable_supporting_clause",
                detail="没有任何条款同时通过逐字、语义支持与适用性三层校验",
            )
        )
    return gaps


def project_belief(belief: PositionBelief, extra_s: float, scenario: DriftScenario) -> PositionBelief:
    return propagate(belief.lat, belief.lon, belief.sigma_m, extra_s, scenario)


def select_intervention(
    belief: PositionBelief,
    zone: ZoneSpec,
    ctx: GateContext,
    *,
    needs_reapproval: bool,
    allow_reobserve: bool = True,
    delay_aware: bool = True,
    reobserve_requires_approval: bool = True,
    dispatch_threshold: float | None = None,
) -> tuple[GateDecision, dict[str, float], float]:
    """在继续执行/补观测/重新审批/暂缓之间做期望损失最小选择。

    关键耦合：审批本身耗时，期间证据继续失效。补观测把不确定性压回传感器
    量级，但补观测会改变证据哈希、使既有审批绑定失效，因此**补观测之后必然
    还要送审一次**——其代价含审批成本，其不确定性会在审批等待期内重新增长。
    于是"先补观测再送审"与"直接送审"的期望损失随审批延迟而交叉。这是固定
    间隔重验基线没有的决策维度。一步前瞻：补观测后按同一 Bayes 阈值再判。
    """
    center = (zone.center_lat, zone.center_lon)
    margin = signed_margin_m(belief, center, zone.radius_m)
    p_now = prob_inside(margin, belief.sigma_m)
    approval_delay = ctx.expected_approval_delay_s if needs_reapproval else 0.0
    horizon = approval_delay if delay_aware else 0.0
    projected = project_belief(belief, horizon, ctx.scenario) if horizon > 0 else belief
    p_exec = prob_inside(signed_margin_m(projected, center, zone.radius_m), projected.sigma_m)
    threshold = dispatch_threshold if dispatch_threshold is not None else ctx.dispatch_threshold()
    l_invalid = ctx.loss_invalid_dispatch
    l_missed = ctx.loss_missed_window

    losses: dict[str, float] = {"hold": l_missed}
    if not needs_reapproval:
        losses["dispatch"] = (1.0 - p_exec) * l_invalid
    else:
        losses["re_approve"] = (
            ctx.approval_cost + ctx.delay_cost_per_s * approval_delay + (1.0 - p_exec) * l_invalid
        )
    if allow_reobserve:
        obs_sigma = ctx.reobserve_sigma_m
        at_obs = project_belief(belief, ctx.reobserve_latency_s, ctx.scenario)
        post = PositionBelief(
            lat=at_obs.lat,
            lon=at_obs.lon,
            sigma_m=obs_sigma,
            age_s=0.0,
            displacement_m=at_obs.displacement_m,
        )
        post_approval = ctx.expected_approval_delay_s if reobserve_requires_approval else 0.0
        if delay_aware and post_approval > 0:
            post = propagate(post.lat, post.lon, obs_sigma, post_approval, ctx.scenario)
        p_post = prob_inside(signed_margin_m(post, center, zone.radius_m), post.sigma_m)
        residual = min((1.0 - p_post) * l_invalid, l_missed)
        extra_delay = ctx.reobserve_latency_s + (post_approval if delay_aware else 0.0)
        losses["re_observe"] = (
            ctx.observation_cost
            + (ctx.approval_cost if reobserve_requires_approval else 0.0)
            + ctx.delay_cost_per_s * extra_delay
            + residual
        )
    decision = min(losses, key=lambda key: losses[key])
    if decision == "dispatch" and p_exec < threshold:
        decision = "hold"
    return GateDecision(decision), losses, p_exec if needs_reapproval else p_now


def evaluate(
    action: ActionSpec,
    evidence: EvidenceBundle,
    ctx: GateContext,
    *,
    approval: ActionApproval | None = None,
    stage: str = "execution",
    allow_reobserve: bool = True,
    delay_aware: bool = True,
    check_support: bool = True,
    hard_constraints_overridable: bool = False,
) -> GateVerdict:
    """门控主入口。stage=plan 时只在计划时刻判定（复现原系统行为）。"""
    now = ctx.now
    hard = check_hard_constraints(action, evidence, now)
    gaps: list[Finding] = []
    discretion: list[Finding] = []

    for ref in evidence.clauses:
        truth = check_citation_truth(ref)
        if truth is not None:
            gaps.append(truth)
        if check_support:
            support = check_semantic_support(ref, action.action_type)
            if support is not None:
                gaps.append(support)
        gaps.extend(check_applicability(ref, action, evidence.zone, now))
    gaps.extend(check_authorization(action, evidence, now))

    belief = propagate(
        evidence.observation.lat,
        evidence.observation.lon,
        evidence.observation.sigma_m,
        (_utc(now) - _utc(evidence.observation.observed_at)).total_seconds(),
        ctx.scenario,
    )
    margin = signed_margin_m(belief, (evidence.zone.center_lat, evidence.zone.center_lon), evidence.zone.radius_m)
    p_valid = prob_inside(margin, belief.sigma_m)

    plan_hash = action.plan_hash()
    evidence_hash = evidence.evidence_hash()
    needs_reapproval = False
    content_gap = False
    if approval is None:
        if action.action_type is not ActionType.SURVEY_ONLY:
            needs_reapproval = True
            gaps.append(
                Finding(layer="approval_binding", code="approval_absent", detail="缺少人工审批记录")
            )
    else:
        if approval.decision != "approved":
            hard.append(
                Finding(
                    layer="hard_constraint",
                    code="approval_rejected",
                    detail=f"审批 {approval.approval_id} 结论为 {approval.decision}",
                )
            )
        if approval.bound_plan_hash != plan_hash:
            needs_reapproval = True
            content_gap = True
            gaps.append(
                Finding(
                    layer="approval_binding",
                    code="plan_changed_after_approval",
                    detail="审批绑定的方案哈希与当前行动不一致，旧签字不覆盖新方案",
                )
            )
        if approval.bound_evidence_hash != evidence_hash:
            needs_reapproval = True
            content_gap = True
            gaps.append(
                Finding(
                    layer="approval_binding",
                    code="evidence_changed_after_approval",
                    detail="审批绑定的证据哈希与当前证据不一致",
                )
            )
        if approval.valid_until is not None and _utc(now) >= _utc(approval.valid_until):
            needs_reapproval = True
            gaps.append(
                Finding(
                    layer="approval_binding",
                    code="approval_expired",
                    detail=f"审批 {approval.approval_id} 时效窗口已于 {approval.valid_until.isoformat()} 结束",
                )
            )

    if hard and not hard_constraints_overridable:
        decision = GateDecision.DENY
        losses = {"deny": float("inf")}
        p_exec = p_valid
    elif gaps:
        # 证据缺口不能靠签字填补：缺授权/缺依据 → 暂缓。
        # 审批内容缺口（方案/证据变更）补观测无用 → 只能重新送审或暂缓；
        # 审批时效缺口（缺失/过期）则保留补观测/送审/暂缓的真实选择。
        only_binding = all(g.layer == "approval_binding" for g in gaps)
        if only_binding and needs_reapproval:
            decision, losses, p_exec = select_intervention(
                belief,
                evidence.zone,
                ctx,
                needs_reapproval=True,
                allow_reobserve=allow_reobserve and not content_gap,
                delay_aware=delay_aware,
                reobserve_requires_approval=action.action_type is not ActionType.SURVEY_ONLY,
            )
            if decision is GateDecision.DISPATCH:
                decision = GateDecision.RE_APPROVE
        else:
            decision, losses, p_exec = select_intervention(
                belief,
                evidence.zone,
                ctx,
                needs_reapproval=needs_reapproval,
                allow_reobserve=allow_reobserve,
                delay_aware=delay_aware,
                reobserve_requires_approval=action.action_type is not ActionType.SURVEY_ONLY,
            )
            # 依据/授权缺口既不能靠签字填补，也不能靠补观测填补：一律暂缓。
            decision = GateDecision.HOLD
    else:
        decision, losses, p_exec = select_intervention(
            belief,
            evidence.zone,
            ctx,
            needs_reapproval=needs_reapproval,
            allow_reobserve=allow_reobserve,
            delay_aware=delay_aware,
            reobserve_requires_approval=action.action_type is not ActionType.SURVEY_ONLY,
        )
        if decision is GateDecision.RE_APPROVE:
            discretion.append(
                Finding(
                    layer="discretion",
                    code="cost_priority_tradeoff",
                    detail="硬约束与证据均满足，剩余为成本/优先级裁量，交有权限的人决定",
                )
            )

    certificate = {
        "policy_version": ctx.policy_version,
        "stage": stage,
        "action_id": action.action_id,
        "plan_hash": plan_hash,
        "evidence_hash": evidence_hash,
        "approval_id": approval.approval_id if approval else None,
        "approval_valid_until": approval.valid_until.isoformat() if approval and approval.valid_until else None,
        "observed_at": evidence.observation.observed_at.isoformat(),
        "evaluated_at": now.isoformat(),
        "observation_age_s": belief.age_s,
        "observation_provenance": evidence.observation.provenance,
        "margin_m": round(margin, 2),
        "sigma_m": round(belief.sigma_m, 2),
        "p_valid": round(p_valid, 6),
        "p_valid_after_approval_delay": round(p_exec, 6),
        "clause_refs": [
            {
                "clause_no": ref.clause_no,
                "version_no": ref.version_no,
                "registered_sha256": ref.registered_sha256,
                "review_status": (
                    CLAUSE_RULES_BY_NO[ref.clause_no].review_status
                    if ref.clause_no in CLAUSE_RULES_BY_NO
                    else "unmapped"
                ),
            }
            for ref in evidence.clauses
        ],
        "hard_violations": [f.code for f in hard],
        "evidence_gaps": [f.code for f in gaps],
        "guarantee_scope": "conformance_to_declared_clause_mappings_and_trusted_inputs",
        "not_guaranteed": ["universal_legal_correctness", "real_world_absolute_safety"],
        "drift_model": ctx.scenario.label,
    }
    return GateVerdict(
        decision=decision,
        hard_violations=tuple(hard),
        evidence_gaps=tuple(gaps),
        discretion_items=tuple(discretion),
        margin_m=margin,
        sigma_m=belief.sigma_m,
        p_valid=p_valid,
        p_valid_after_approval_delay=p_exec,
        expected_losses={key: round(value, 4) for key, value in losses.items()},
        certificate=certificate,
        policy_version=ctx.policy_version,
    )


def bind_approval(
    action: ActionSpec,
    evidence: EvidenceBundle,
    *,
    approval_id: str,
    decided_at: datetime,
    decided_by: str,
    valid_until: datetime | None = None,
) -> ActionApproval:
    return ActionApproval(
        approval_id=approval_id,
        bound_plan_hash=action.plan_hash(),
        bound_evidence_hash=evidence.evidence_hash(),
        decided_at=decided_at,
        decided_by=decided_by,
        valid_until=valid_until,
    )


def summarize_verdicts(verdicts: Iterable[GateVerdict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for verdict in verdicts:
        counts[verdict.decision.value] = counts.get(verdict.decision.value, 0) + 1
    return counts


def default_rules_with_hashes(registry: dict[str, Any]) -> tuple[ClauseRule, ...]:
    """用登记原文的 sha256 填充规则表，使证书可逐字复核。"""
    standards = registry.get("standards") or []
    by_no: dict[str, str] = {}
    for standard in standards:
        for clause in standard.get("clauses") or []:
            by_no[clause["clause_no"]] = clause.get("sha256", "")
    return tuple(
        ClauseRule(
            clause_no=rule.clause_no,
            standard_code=rule.standard_code,
            effect=rule.effect,
            action_scope=rule.action_scope,
            constraint=rule.constraint,
            subject_scope=rule.subject_scope,
            citation_sha256=by_no.get(rule.clause_no, ""),
            review_status=rule.review_status,
            provides_authorization=rule.provides_authorization,
        )
        for rule in CLAUSE_RULES
    )


def clause_texts(registry: dict[str, Any]) -> dict[str, str]:
    texts: dict[str, str] = {}
    for standard in registry.get("standards") or []:
        for clause in standard.get("clauses") or []:
            texts[clause["clause_no"]] = clause["text"]
    return texts


def make_clause_ref(
    clause_no: str,
    registry: dict[str, Any],
    *,
    asset_id: str,
    version_no: str,
    valid_from: datetime | None,
    valid_to: datetime | None,
    jurisdiction: str,
    claimed_conclusion: str = "authorize_action",
    tamper: bool = False,
) -> ClauseRef:
    texts = clause_texts(registry)
    text = texts[clause_no]
    registered = hashlib.sha256(text.encode("utf-8")).hexdigest()
    cited = text + "（略）" if tamper else text
    return ClauseRef(
        clause_no=clause_no,
        standard_code="EEC-2026",
        asset_id=asset_id,
        version_no=version_no,
        valid_from=valid_from,
        valid_to=valid_to,
        jurisdiction=jurisdiction,
        citation_text=cited,
        citation_sha256=hashlib.sha256(cited.encode("utf-8")).hexdigest(),
        registered_sha256=registered,
        claimed_conclusion=claimed_conclusion,
    )


__all__ = [
    "ActionApproval",
    "ActionSpec",
    "ActionType",
    "CLAUSE_RULES",
    "CLAUSE_RULES_BY_NO",
    "ClauseEffect",
    "ClauseRef",
    "ClauseRule",
    "EvidenceBundle",
    "Finding",
    "GateContext",
    "GateDecision",
    "GateVerdict",
    "Observation",
    "OperationalMandate",
    "PermitSpec",
    "ZoneKind",
    "ZoneSpec",
    "bind_approval",
    "check_applicability",
    "check_authorization",
    "check_citation_truth",
    "check_hard_constraints",
    "check_semantic_support",
    "clause_texts",
    "default_rules_with_hashes",
    "evaluate",
    "make_clause_ref",
    "project_belief",
    "select_intervention",
    "summarize_verdicts",
]