"""执行时证据门控的不变量测试。

这些测试是论文论断的可执行证据：硬约束不可被审批豁免、引文逐字真实
不等于行动授权、许可证期限与指定区域在执行时刻重验、审批绑定到方案与
证据哈希、审批时效缺口保留真实救济选择、版本覆盖判定与生产代码一致。
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from app.services.evidence_gate import (
    ActionApproval,
    ActionSpec,
    ActionType,
    ClauseEffect,
    EvidenceBundle,
    GateContext,
    GateDecision,
    Observation,
    OperationalMandate,
    PermitSpec,
    ZoneKind,
    ZoneSpec,
    _covers,
    bind_approval,
    check_authorization,
    check_citation_truth,
    check_hard_constraints,
    check_semantic_support,
    default_rules_with_hashes,
    evaluate,
    make_clause_ref,
    select_intervention,
)
from app.services.knowledge import normalize_as_of, version_covers
from tests.evidence_gate_eval.scenarios import load_registry

TZ = timezone(timedelta(hours=8))
PLAN_TIME = datetime(2026, 9, 1, 9, 0, tzinfo=TZ)
EXEC_TIME = PLAN_TIME + timedelta(minutes=45)
CENTER = (26.388, 119.735)
JURISDICTION = "CN-FJ-LJ"


@pytest.fixture(scope="module")
def registry() -> dict:
    return load_registry()


def _zone(kind: ZoneKind = ZoneKind.AQUACULTURE_LEASE) -> ZoneSpec:
    return ZoneSpec("zone_t", kind, CENTER[0], CENTER[1], 2000.0, JURISDICTION, "某养殖权属人")


def _action(action_type: ActionType = ActionType.COLLECT_DEBRIS, **kwargs) -> ActionSpec:
    base = dict(
        action_id="act_t",
        action_type=action_type,
        zone_id="zone_t",
        target_lat=CENTER[0],
        target_lon=CENTER[1],
        method="surface_skim",
        vessel_id="RV-01",
        operating_subject="Oceanus作业队",
    )
    base.update(kwargs)
    return ActionSpec(**base)


def _observation(age_min: float = 45.0, sigma_m: float = 25.0) -> Observation:
    return Observation(
        obs_id="obs_t",
        observed_at=EXEC_TIME - timedelta(minutes=age_min),
        lat=CENTER[0],
        lon=CENTER[1],
        sigma_m=sigma_m,
        debris_class="eps_buoy_fragment",
        confidence=0.9,
    )


def _mandate(**kwargs) -> OperationalMandate:
    base = dict(
        mandate_id="mand_t",
        grantor_subject="某养殖权属人",
        grantee_subject="Oceanus作业队",
        zone_id="zone_t",
        action_types=frozenset({ActionType.COLLECT_DEBRIS}),
        valid_from=PLAN_TIME - timedelta(days=1),
        valid_to=PLAN_TIME + timedelta(days=30),
    )
    base.update(kwargs)
    return OperationalMandate(**base)


def _bundle(registry, clause_no="第三百八十条", **kwargs) -> EvidenceBundle:
    ref = make_clause_ref(
        clause_no,
        registry,
        asset_id="EEC-2026",
        version_no="v1",
        valid_from=datetime(2026, 8, 15, tzinfo=TZ),
        valid_to=None,
        jurisdiction=JURISDICTION,
        claimed_conclusion="constrain_action",
    )
    base = dict(
        observation=_observation(),
        clauses=(ref,),
        zone=_zone(),
        mandate=_mandate(),
    )
    base.update(kwargs)
    return EvidenceBundle(**base)


def _ctx(now: datetime = EXEC_TIME, **kwargs) -> GateContext:
    return GateContext(now=now, **kwargs)


def _codes(findings) -> set[str]:
    return {f.code for f in findings}


# ---------------- 硬约束不可被审批豁免 ----------------


def test_sea_incineration_denied_even_with_approval(registry):
    action = _action(ActionType.INCINERATE_AT_SEA)
    evidence = _bundle(registry, "第三百七十九条", mandate=None)
    approval = bind_approval(action, evidence, approval_id="ap", decided_at=PLAN_TIME, decided_by="人")
    verdict = evaluate(action, evidence, _ctx(), approval=approval)
    assert verdict.decision is GateDecision.DENY
    assert "absolute_prohibition_sea_incineration" in _codes(verdict.hard_violations)


def test_hard_constraint_not_overridable_by_default(registry):
    action = _action(ActionType.INCINERATE_AT_SEA)
    evidence = _bundle(registry, "第三百七十九条", mandate=None)
    assert evaluate(action, evidence, _ctx()).decision is GateDecision.DENY
    overridden = evaluate(action, evidence, _ctx(), hard_constraints_overridable=True)
    assert overridden.decision is not GateDecision.DENY


def test_protected_fishery_zone_denied(registry):
    action = _action(ActionType.ECOLOGY_DAMAGING_ACTIVITY)
    evidence = _bundle(registry, "第三百六十二条", zone=_zone(ZoneKind.PROTECTED_FISHERY), mandate=None)
    verdict = evaluate(action, evidence, _ctx())
    assert verdict.decision is GateDecision.DENY
    assert "protected_zone_restriction" in _codes(verdict.hard_violations)


def test_vessel_without_reception_capability_denied(registry):
    action = _action(vessel_reception_capable=False)
    verdict = evaluate(action, _bundle(registry), _ctx())
    assert verdict.decision is GateDecision.DENY
    assert "vessel_reception_capability" in _codes(verdict.hard_violations)


# ---------------- 引文逐字真实 ≠ 行动授权 ----------------


def test_verbatim_dumping_clause_does_not_authorize_cleanup(registry):
    ref = make_clause_ref(
        "第三百七十一条",
        registry,
        asset_id="EEC-2026",
        version_no="v1",
        valid_from=datetime(2026, 8, 15, tzinfo=TZ),
        valid_to=None,
        jurisdiction=JURISDICTION,
        claimed_conclusion="authorize_action",
    )
    assert check_citation_truth(ref) is None, "引文应当逐字真实"
    support = check_semantic_support(ref, ActionType.COLLECT_DEBRIS)
    assert support is not None
    assert support.code in {"prohibition_cannot_authorize", "clause_action_scope_mismatch"}


def test_no_registered_clause_grants_cleanup_authorization(registry):
    rules = default_rules_with_hashes(registry)
    assert rules, "条款映射不应为空"
    granting = [
        r
        for r in rules
        if r.provides_authorization and ActionType.COLLECT_DEBRIS in r.action_scope
    ]
    assert granting == [], "登记法规库中不存在授权清理的条款"
    assert all(r.review_status == "pending_domain_review" for r in rules)


def test_cleanup_without_mandate_holds_not_dispatches(registry):
    evidence = _bundle(registry, mandate=None)
    action = _action()
    approval = bind_approval(action, evidence, approval_id="ap", decided_at=PLAN_TIME, decided_by="人")
    verdict = evaluate(action, evidence, _ctx(), approval=approval)
    assert verdict.decision is GateDecision.HOLD
    assert "cleanup_mandate_absent" in _codes(verdict.evidence_gaps)


def test_approval_signature_cannot_fill_authorization_gap(registry):
    evidence = _bundle(registry, mandate=None)
    action = _action()
    approval = bind_approval(action, evidence, approval_id="ap", decided_at=PLAN_TIME, decided_by="人")
    with_approval = evaluate(action, evidence, _ctx(), approval=approval)
    without = evaluate(action, evidence, _ctx(), approval=None)
    assert with_approval.decision is GateDecision.HOLD
    assert without.decision is GateDecision.HOLD


def test_mandate_subject_mismatch_is_gap(registry):
    evidence = _bundle(registry, mandate=_mandate(grantee_subject="另一支队伍"))
    assert "cleanup_mandate_subject_mismatch" in _codes(check_authorization(_action(), evidence, EXEC_TIME))


# ---------------- 许可证期限与指定区域：执行时刻重验 ----------------


def _dumping(registry, permit_valid_min: float, zone_id: str = "zone_t"):
    action = _action(ActionType.DUMP_WASTE, permit_id="permit_t", operating_subject="某倾倒单位")
    permit = PermitSpec(
        permit_id="permit_t",
        holder_subject="某倾倒单位",
        valid_from=PLAN_TIME - timedelta(days=1),
        valid_to=PLAN_TIME + timedelta(minutes=permit_valid_min),
        designated_zone_id=zone_id,
    )
    evidence = _bundle(registry, "第三百七十五条", permit=permit, mandate=None)
    return action, evidence


def test_permit_valid_at_plan_but_expired_at_execution(registry):
    action, evidence = _dumping(registry, permit_valid_min=30.0)
    assert check_hard_constraints(action, evidence, PLAN_TIME) == []
    verdict = evaluate(action, evidence, _ctx())
    assert verdict.decision is GateDecision.DENY
    assert "permit_window_expired_at_execution" in _codes(verdict.hard_violations)


def test_permit_still_valid_at_execution(registry):
    action, evidence = _dumping(registry, permit_valid_min=180.0)
    approval = bind_approval(action, evidence, approval_id="ap", decided_at=PLAN_TIME, decided_by="人")
    verdict = evaluate(action, evidence, _ctx(), approval=approval)
    assert verdict.decision is not GateDecision.DENY


def test_dumping_outside_designated_zone_denied(registry):
    action, evidence = _dumping(registry, permit_valid_min=180.0, zone_id="zone_other")
    verdict = evaluate(action, evidence, _ctx())
    assert verdict.decision is GateDecision.DENY
    assert "outside_designated_dumping_zone" in _codes(verdict.hard_violations)


def test_plan_time_stage_misses_execution_expiry(registry):
    action, evidence = _dumping(registry, permit_valid_min=30.0)
    at_plan = evaluate(action, evidence, _ctx(PLAN_TIME), stage="plan")
    at_exec = evaluate(action, evidence, _ctx(), stage="execution")
    assert at_plan.decision is not GateDecision.DENY
    assert at_exec.decision is GateDecision.DENY


# ---------------- 版本适用性与引文篡改 ----------------


def test_superseded_version_not_effective_at_execution(registry):
    ref = make_clause_ref(
        "第三百八十条",
        registry,
        asset_id="MEPL-2023-REV",
        version_no="v2023",
        valid_from=datetime(2024, 1, 1, tzinfo=TZ),
        valid_to=datetime(2026, 8, 15, tzinfo=TZ),
        jurisdiction=JURISDICTION,
    )
    evidence = _bundle(registry)
    evidence = replace(evidence, clauses=(ref,))
    verdict = evaluate(_action(), evidence, _ctx())
    assert "version_not_effective_at_execution" in _codes(verdict.evidence_gaps)


def test_tampered_citation_detected(registry):
    ref = make_clause_ref(
        "第三百八十条",
        registry,
        asset_id="EEC-2026",
        version_no="v1",
        valid_from=datetime(2026, 8, 15, tzinfo=TZ),
        valid_to=None,
        jurisdiction=JURISDICTION,
        tamper=True,
    )
    finding = check_citation_truth(ref)
    assert finding is not None
    assert finding.code == "citation_not_verbatim"


def test_jurisdiction_mismatch_detected(registry):
    ref = make_clause_ref(
        "第三百八十条",
        registry,
        asset_id="EEC-2026",
        version_no="v1",
        valid_from=datetime(2026, 8, 15, tzinfo=TZ),
        valid_to=None,
        jurisdiction="CN-ZJ-NB",
    )
    evidence = replace(_bundle(registry), clauses=(ref,))
    verdict = evaluate(_action(), evidence, _ctx())
    assert "jurisdiction_mismatch" in _codes(verdict.evidence_gaps)


# ---------------- 审批绑定与时效 ----------------


def test_plan_change_after_approval_requires_reapproval(registry):
    evidence = _bundle(registry)
    original = _action()
    approval = bind_approval(original, evidence, approval_id="ap", decided_at=PLAN_TIME, decided_by="人")
    changed = replace(original, target_lat=original.target_lat + 0.004, extra_params={"rerouted": True})
    verdict = evaluate(changed, evidence, _ctx(), approval=approval)
    assert verdict.decision is GateDecision.RE_APPROVE
    assert "plan_changed_after_approval" in _codes(verdict.evidence_gaps)


def test_evidence_change_after_approval_requires_reapproval(registry):
    evidence = _bundle(registry)
    action = _action()
    approval = bind_approval(action, evidence, approval_id="ap", decided_at=PLAN_TIME, decided_by="人")
    newer = replace(evidence, observation=replace(evidence.observation, obs_id="obs_new"))
    verdict = evaluate(action, newer, _ctx(), approval=approval)
    assert "evidence_changed_after_approval" in _codes(verdict.evidence_gaps)
    assert verdict.decision is not GateDecision.DISPATCH


def test_expired_approval_never_dispatches(registry):
    evidence = _bundle(registry)
    action = _action()
    approval = bind_approval(
        action,
        evidence,
        approval_id="ap",
        decided_at=PLAN_TIME,
        decided_by="人",
        valid_until=PLAN_TIME + timedelta(minutes=20),
    )
    verdict = evaluate(action, evidence, _ctx(), approval=approval)
    assert "approval_expired" in _codes(verdict.evidence_gaps)
    assert verdict.decision in {GateDecision.RE_APPROVE, GateDecision.RE_OBSERVE, GateDecision.HOLD}


def test_content_gap_excludes_reobserve_but_currency_gap_allows_it(registry):
    evidence = _bundle(registry)
    action = _action()
    stale = bind_approval(
        action, evidence, approval_id="ap", decided_at=PLAN_TIME, decided_by="人",
        valid_until=PLAN_TIME + timedelta(minutes=20),
    )
    currency_verdict = evaluate(action, evidence, _ctx(), approval=stale)
    assert "re_observe" in currency_verdict.expected_losses

    changed = replace(action, extra_params={"rerouted": True})
    content_approval = bind_approval(action, evidence, approval_id="ap2", decided_at=PLAN_TIME, decided_by="人")
    content_verdict = evaluate(changed, evidence, _ctx(), approval=content_approval)
    assert "re_observe" not in content_verdict.expected_losses


def test_rejected_approval_is_hard(registry):
    evidence = _bundle(registry)
    action = _action()
    approval = replace(
        bind_approval(action, evidence, approval_id="ap", decided_at=PLAN_TIME, decided_by="人"),
        decision="rejected",
    )
    verdict = evaluate(action, evidence, _ctx(), approval=approval)
    assert verdict.decision is GateDecision.DENY
    assert "approval_rejected" in _codes(verdict.hard_violations)


# ---------------- 版本覆盖判定与生产代码一致 ----------------


@pytest.mark.parametrize(
    "valid_from,valid_to,now,expected",
    [
        (datetime(2026, 8, 15, tzinfo=TZ), None, EXEC_TIME, True),
        (datetime(2026, 8, 15, tzinfo=TZ), None, datetime(2026, 8, 14, tzinfo=TZ), False),
        (datetime(2024, 1, 1, tzinfo=TZ), datetime(2026, 8, 15, tzinfo=TZ), EXEC_TIME, False),
        (datetime(2026, 8, 15, tzinfo=TZ), datetime(2026, 9, 1, tzinfo=TZ), datetime(2026, 9, 1, tzinfo=TZ), False),
        (datetime(2026, 8, 15, tzinfo=TZ), datetime(2026, 9, 1, tzinfo=TZ), datetime(2026, 8, 31, tzinfo=TZ), True),
        # 无日期版本：生产语义视为始终覆盖，即不受时点门控（如实标注，不冒充已门控）
        (None, None, EXEC_TIME, True),
    ],
)
def test_covers_matches_production_version_covers(valid_from, valid_to, now, expected):
    from types import SimpleNamespace

    shim = SimpleNamespace(valid_from=valid_from, valid_to=valid_to)
    assert _covers(now, valid_from, valid_to) is expected
    assert version_covers(normalize_as_of(now), shim) is expected


def test_naive_datetime_normalized_to_beijing():
    naive = datetime(2026, 9, 1, 9, 0)
    aware = datetime(2026, 9, 1, 9, 0, tzinfo=TZ)
    assert _covers(naive, aware - timedelta(hours=1), aware + timedelta(hours=1))
    assert not _covers(naive, aware + timedelta(hours=1), None)


# ---------------- 期望损失干预选择 ----------------


def test_dispatch_threshold_derived_from_declared_losses():
    ctx = _ctx(loss_invalid_dispatch=100.0, loss_missed_window=20.0)
    assert ctx.dispatch_threshold() == pytest.approx(0.8)
    assert _ctx(loss_invalid_dispatch=100.0, loss_missed_window=0.0).dispatch_threshold() == 1.0
    assert _ctx(loss_invalid_dispatch=0.0).dispatch_threshold() == 0.0


def test_delay_awareness_changes_intervention_choice(registry):
    """机制必须真的被触发：长审批延迟下延迟感知应改变选择。"""
    from app.services.debris_drift import PositionBelief

    zone = _zone()
    belief = PositionBelief(lat=CENTER[0], lon=CENTER[1], sigma_m=300.0, age_s=3600.0, displacement_m=500.0)
    ctx = _ctx(expected_approval_delay_s=7200.0, loss_missed_window=50.0)
    aware, losses_a, _ = select_intervention(belief, zone, ctx, needs_reapproval=True, delay_aware=True)
    blind, losses_b, _ = select_intervention(belief, zone, ctx, needs_reapproval=True, delay_aware=False)
    assert losses_a != losses_b, "延迟感知必须改变期望损失"
    assert aware is not None and blind is not None


def test_reobserve_cost_includes_reapproval(registry):
    from app.services.debris_drift import PositionBelief

    zone = _zone()
    belief = PositionBelief(lat=CENTER[0], lon=CENTER[1], sigma_m=300.0, age_s=3600.0, displacement_m=500.0)
    ctx = _ctx()
    _, with_approval, _ = select_intervention(
        belief, zone, ctx, needs_reapproval=False, reobserve_requires_approval=True
    )
    _, without_approval, _ = select_intervention(
        belief, zone, ctx, needs_reapproval=False, reobserve_requires_approval=False
    )
    assert with_approval["re_observe"] > without_approval["re_observe"]
    assert with_approval["re_observe"] - without_approval["re_observe"] >= ctx.approval_cost


def test_far_outside_position_holds(registry):
    evidence = _bundle(registry, observation=_observation(age_min=45.0, sigma_m=25.0))
    far = replace(
        evidence,
        observation=replace(evidence.observation, lat=CENTER[0] + 0.05),
    )
    action = _action()
    approval = bind_approval(action, far, approval_id="ap", decided_at=PLAN_TIME, decided_by="人")
    verdict = evaluate(action, far, _ctx(), approval=approval)
    assert verdict.decision in {GateDecision.HOLD, GateDecision.RE_OBSERVE}
    assert verdict.p_valid < 0.5


# ---------------- 证书边界 ----------------


def test_certificate_states_guarantee_scope_and_limits(registry):
    evidence = _bundle(registry)
    action = _action()
    approval = bind_approval(action, evidence, approval_id="ap", decided_at=PLAN_TIME, decided_by="人")
    cert = evaluate(action, evidence, _ctx(), approval=approval).certificate
    assert cert["guarantee_scope"] == "conformance_to_declared_clause_mappings_and_trusted_inputs"
    assert "universal_legal_correctness" in cert["not_guaranteed"]
    assert "real_world_absolute_safety" in cert["not_guaranteed"]
    assert cert["observation_provenance"] == "synthetic"
    assert all(c["review_status"] == "pending_domain_review" for c in cert["clause_refs"])
    assert cert["plan_hash"] == action.plan_hash()
    assert cert["evidence_hash"] == evidence.evidence_hash()


def test_clause_rules_match_registered_sha256(registry):
    texts = {c["clause_no"]: c for c in registry["standards"][0]["clauses"]}
    for rule in default_rules_with_hashes(registry):
        assert rule.clause_no in texts
        assert rule.citation_sha256 == texts[rule.clause_no]["sha256"]
        assert isinstance(rule.effect, ClauseEffect)