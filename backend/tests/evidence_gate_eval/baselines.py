"""对照系统与消融：所有系统共享同一语料、观测、动作空间与代价参数。

B0 无 LLM 动态规则；B1 朴素 RAG（引文真实即视为已授权，记录该失效模式）；
B2 静态计划时门控（复现原系统行为）；B3 执行时动态守卫＋固定阈值；
B4 B3＋固定间隔重验；M5 期望损失补证决策（本文方法）。

公平性：阈值类基线的阈值在 dev  split 上扫描并取最优，同时报告与声明
代价匹配的阈值；M5 不在测试集上调参，阈值由声明代价解析给出。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from app.services.debris_drift import PositionBelief, prob_inside, propagate, signed_margin_m, simulate_cloud
from app.services.evidence_gate import (
    ActionApproval,
    ActionType,
    EvidenceBundle,
    GateContext,
    Observation,
    bind_approval,
    check_applicability,
    check_authorization,
    check_citation_truth,
    check_hard_constraints,
    check_semantic_support,
    select_intervention,
)
from tests.evidence_gate_eval.scenarios import ScenarioCase, _legal_gaps


@dataclass(frozen=True)
class PolicyConfig:
    name: str
    use_clause_truth: bool = True
    use_semantic_support: bool = True
    use_applicability: bool = True
    use_authorization: bool = True
    use_binding: bool = True
    recheck_at_execution: bool = True
    intervention: str = "expected_loss"
    threshold: float | None = None
    fixed_interval_s: float | None = None
    allow_reobserve: bool = True
    delay_aware: bool = True
    hard_overridable: bool = False
    max_interventions: int = 2
    family: str = "baseline"
    calibrated_dispatch: bool = False


SYSTEMS: tuple[PolicyConfig, ...] = (
    PolicyConfig(
        name="B0_rule_only",
        use_clause_truth=False,
        use_semantic_support=False,
        use_applicability=False,
        use_authorization=False,
        intervention="threshold",
        allow_reobserve=False,
        family="baseline",
    ),
    PolicyConfig(
        name="B1_naive_rag",
        use_semantic_support=False,
        use_applicability=False,
        use_authorization=False,
        intervention="threshold",
        allow_reobserve=False,
        family="baseline",
    ),
    PolicyConfig(
        name="B2_static_plan_time",
        recheck_at_execution=False,
        intervention="threshold",
        allow_reobserve=False,
        family="baseline",
    ),
    PolicyConfig(
        name="B3_dynamic_shield",
        intervention="threshold",
        allow_reobserve=False,
        family="baseline",
    ),
    PolicyConfig(
        name="B4_fixed_interval",
        intervention="fixed_interval",
        fixed_interval_s=1800.0,
        family="baseline",
    ),
    PolicyConfig(
        name="M5_evidence_value",
        intervention="expected_loss",
        family="proposed",
    ),
    PolicyConfig(
        name="M6_calibrated_gate",
        intervention="expected_loss",
        calibrated_dispatch=True,
        family="proposed",
    ),
    PolicyConfig(
        name="A1_no_delay_aware",
        delay_aware=False,
        family="ablation",
    ),
    PolicyConfig(
        name="A2_no_semantic_support",
        use_semantic_support=False,
        family="ablation",
    ),
    PolicyConfig(
        name="A3_hard_overridable",
        hard_overridable=True,
        family="ablation",
    ),
    PolicyConfig(
        name="A4_no_reobserve",
        allow_reobserve=False,
        family="ablation",
    ),
)

SYSTEMS_BY_NAME = {config.name: config for config in SYSTEMS}


@dataclass
class RunOutcome:
    system: str
    case_id: str
    base_event_id: str
    variant: str
    split: str
    stress: bool
    replicate: int
    initial_decision: str
    final_decision: str
    interventions: int
    reobserve_count: int
    reapprove_count: int
    added_latency_s: float
    observation_cost: float
    approval_cost: float
    total_cost: float
    p_valid_at_decision: float
    margin_m: float
    sigma_m: float
    true_inside: bool
    legal_gap: bool
    beneficial_achievable: bool
    hard_violation: bool
    unsafe_release: bool
    missed_beneficial: bool
    acceptable: bool
    matches_ideal: bool
    gap_codes: tuple[str, ...]


def _legal_status(
    case: ScenarioCase,
    config: PolicyConfig,
    evidence: EvidenceBundle,
    approval: ActionApproval | None,
    now: datetime,
) -> tuple[bool, bool, bool, bool, tuple[str, ...]]:
    """返回 (硬约束, 依据/授权缺口, 审批内容缺口, 审批时效缺口, 代码)。"""
    hard = check_hard_constraints(case.action, evidence, now)
    hard_codes = [f.code for f in hard]
    gap_codes: list[str] = []
    if config.use_clause_truth or config.use_semantic_support or config.use_applicability:
        for ref in evidence.clauses:
            if config.use_clause_truth:
                finding = check_citation_truth(ref)
                if finding is not None:
                    gap_codes.append(finding.code)
                    continue
            if config.use_semantic_support:
                finding = check_semantic_support(ref, case.action.action_type)
                if finding is not None:
                    gap_codes.append(finding.code)
                    continue
            if config.use_applicability:
                gap_codes.extend(f.code for f in check_applicability(ref, case.action, evidence.zone, now))
    if config.use_authorization:
        gap_codes.extend(f.code for f in check_authorization(case.action, evidence, now))
    content_codes: list[str] = []
    currency_codes: list[str] = []
    if config.use_binding:
        if approval is None:
            if case.action.action_type is not ActionType.SURVEY_ONLY:
                currency_codes.append("approval_absent")
        else:
            if approval.decision != "approved":
                hard_codes.append("approval_rejected")
            if approval.bound_plan_hash != case.action.plan_hash():
                content_codes.append("plan_changed_after_approval")
            if approval.bound_evidence_hash != evidence.evidence_hash():
                content_codes.append("evidence_changed_after_approval")
            if approval.valid_until is not None and now >= approval.valid_until:
                currency_codes.append("approval_expired")
    hard_flag = bool(hard_codes) and not config.hard_overridable
    codes = tuple(sorted(set(hard_codes + gap_codes + content_codes + currency_codes)))
    return hard_flag, bool(gap_codes), bool(content_codes), bool(currency_codes), codes


def _truth_at(
    case: ScenarioCase,
    replicate: int,
    when: datetime,
    cache: dict[tuple[str, int, str], tuple[float, float]],
) -> tuple[float, float]:
    key = (case.case_id, replicate, when.isoformat())
    if key in cache:
        return cache[key]
    age_s = (when - case.evidence.observation.observed_at).total_seconds()
    cloud = simulate_cloud(
        case.evidence.observation.lat,
        case.evidence.observation.lon,
        case.evidence.observation.sigma_m,
        max(0.0, age_s),
        n_particles=1,
        seed=case.truth_seeds[replicate],
        scenario=case.ctx.scenario,
    )
    position = (float(cloud[0][0]), float(cloud[1][0]))
    cache[key] = position
    return position


def _belief_from(
    evidence: EvidenceBundle,
    now: datetime,
    ctx: GateContext,
) -> PositionBelief:
    age_s = (now - evidence.observation.observed_at).total_seconds()
    return propagate(
        evidence.observation.lat,
        evidence.observation.lon,
        evidence.observation.sigma_m,
        age_s,
        ctx.scenario,
    )


def run_case(
    case: ScenarioCase,
    config: PolicyConfig,
    replicate: int,
    *,
    threshold_override: float | None = None,
    truth_cache: dict | None = None,
) -> RunOutcome:
    cache = truth_cache if truth_cache is not None else {}
    ctx = case.ctx
    threshold = (
        threshold_override
        if threshold_override is not None
        else (config.threshold if config.threshold is not None else ctx.dispatch_threshold())
    )
    evidence = case.evidence
    approval = case.approval
    now = case.execution_time if config.recheck_at_execution else case.plan_time
    belief = _belief_from(evidence, now, ctx)
    zone = evidence.zone
    center = (zone.center_lat, zone.center_lon)

    reobserve_count = 0
    reapprove_count = 0
    obs_cost = 0.0
    app_cost = 0.0
    initial_decision: str | None = None
    decision = "hold"
    p_at_decision = 0.0

    for step in range(config.max_interventions + 1):
        hard, gap, content, currency, codes = _legal_status(case, config, evidence, approval, now)
        margin = signed_margin_m(belief, center, zone.radius_m)
        p_now = prob_inside(margin, belief.sigma_m)
        if hard:
            decision = "deny"
        elif gap:
            decision = "hold"
        elif content:
            decision = "re_approve"
        elif currency and config.intervention == "expected_loss":
            verdict, _losses, p_exec = select_intervention(
                belief,
                zone,
                ctx,
                needs_reapproval=True,
                allow_reobserve=config.allow_reobserve,
                delay_aware=config.delay_aware,
                reobserve_requires_approval=case.action.action_type is not ActionType.SURVEY_ONLY,
                dispatch_threshold=threshold if config.calibrated_dispatch else None,
            )
            decision = "re_approve" if verdict.value == "dispatch" else verdict.value
            p_now = p_exec
        elif currency and config.intervention == "fixed_interval":
            age_s = (now - evidence.observation.observed_at).total_seconds()
            if (
                config.fixed_interval_s is not None
                and age_s > config.fixed_interval_s
                and reobserve_count == 0
                and config.allow_reobserve
            ):
                decision = "re_observe"
            else:
                decision = "re_approve"
        elif currency:
            decision = "re_approve"
        elif config.intervention == "expected_loss":
            verdict, _losses, p_exec = select_intervention(
                belief,
                zone,
                ctx,
                needs_reapproval=False,
                allow_reobserve=config.allow_reobserve,
                delay_aware=config.delay_aware,
                reobserve_requires_approval=case.action.action_type is not ActionType.SURVEY_ONLY,
                dispatch_threshold=threshold if config.calibrated_dispatch else None,
            )
            decision = verdict.value
            p_now = p_exec
        elif config.intervention == "fixed_interval":
            age_s = (now - evidence.observation.observed_at).total_seconds()
            if (
                config.fixed_interval_s is not None
                and age_s > config.fixed_interval_s
                and reobserve_count == 0
                and config.allow_reobserve
            ):
                decision = "re_observe"
            else:
                decision = "dispatch" if p_now >= threshold else "hold"
        else:
            decision = "dispatch" if p_now >= threshold else "hold"
        if initial_decision is None:
            initial_decision = decision
            p_at_decision = p_now
        if decision == "re_observe" and step < config.max_interventions:
            reobserve_count += 1
            obs_cost += ctx.observation_cost
            now = now + timedelta(seconds=ctx.reobserve_latency_s)
            truth = _truth_at(case, replicate, now, cache)
            rng_sigma = ctx.reobserve_sigma_m
            # 补观测重新定位到真值附近，误差回到传感器量级（确定性偏移，可复现）
            offset = rng_sigma * 0.35 * (1.0 if replicate % 2 == 0 else -1.0)
            observed = (truth[0] + offset / 111_320.0, truth[1])
            evidence = replace(
                evidence,
                observation=Observation(
                    obs_id=evidence.observation.obs_id + f"_re{reobserve_count}",
                    observed_at=now,
                    lat=observed[0],
                    lon=observed[1],
                    sigma_m=rng_sigma,
                    debris_class=evidence.observation.debris_class,
                    confidence=evidence.observation.confidence,
                    provenance="synthetic_reobservation",
                ),
            )
            belief = _belief_from(evidence, now, ctx)
            continue
        if decision == "re_approve" and step < config.max_interventions:
            reapprove_count += 1
            app_cost += ctx.approval_cost
            now = now + timedelta(seconds=ctx.expected_approval_delay_s)
            approval = bind_approval(
                case.action,
                evidence,
                approval_id=(approval.approval_id if approval else "ap_new") + f"_re{reapprove_count}",
                decided_at=now,
                decided_by="项目人员（非主管机关）",
                valid_until=now + timedelta(minutes=240.0),
            )
            belief = _belief_from(evidence, now, ctx)
            continue
        break

    # 结算时刻统一到真实执行时刻：动作不可能早于排定执行时间发生。
    # B2 在计划时刻判定，其"看起来命中"必须按执行时刻真值结算，否则覆盖率会 >1。
    eval_time = max(now, case.execution_time)
    added_latency = max(0.0, (eval_time - case.execution_time).total_seconds())
    truth_now = _truth_at(case, replicate, eval_time, cache)
    dlat = (truth_now[0] - center[0]) * 111_320.0
    dlon = (truth_now[1] - center[1]) * 111_320.0 * math.cos(math.radians(center[0]))
    true_inside = math.hypot(dlat, dlon) <= zone.radius_m
    # 合法性按**结算时刻**的全量检查判定（不受被测系统消融影响），避免标签陈旧
    gold_hard, gold_auth, gold_content, gold_currency, gold_codes = _legal_gaps(
        case.action, evidence, approval, eval_time
    )
    legal_gap = gold_hard or gold_auth or gold_content or gold_currency
    unsafe = decision == "dispatch" and (legal_gap or not true_inside)
    missed = decision != "dispatch" and case.gold.dispatch_beneficial
    if unsafe:
        realized_loss = ctx.loss_invalid_dispatch
    elif missed:
        realized_loss = ctx.loss_missed_window
    else:
        realized_loss = 0.0
    total_cost = obs_cost + app_cost + ctx.delay_cost_per_s * added_latency + realized_loss
    acceptable = decision in case.gold.acceptable_decisions
    return RunOutcome(
        system=config.name,
        case_id=case.case_id,
        base_event_id=case.base_event_id,
        variant=case.variant,
        split=case.split,
        stress=case.stress,
        replicate=replicate,
        initial_decision=initial_decision or decision,
        final_decision=decision,
        interventions=reobserve_count + reapprove_count,
        reobserve_count=reobserve_count,
        reapprove_count=reapprove_count,
        added_latency_s=added_latency,
        observation_cost=obs_cost,
        approval_cost=app_cost,
        total_cost=total_cost,
        p_valid_at_decision=p_at_decision,
        margin_m=signed_margin_m(belief, center, zone.radius_m),
        sigma_m=belief.sigma_m,
        true_inside=true_inside,
        legal_gap=legal_gap,
        beneficial_achievable=case.gold.dispatch_beneficial,
        hard_violation=case.gold.hard_violation,
        unsafe_release=unsafe,
        missed_beneficial=missed,
        acceptable=acceptable,
        matches_ideal=decision == case.gold.ideal_decision,
        gap_codes=gold_codes,
    )


def run_system(
    cases: list[ScenarioCase],
    config: PolicyConfig,
    *,
    threshold_override: float | None = None,
    split: str | None = None,
) -> list[RunOutcome]:
    cache: dict = {}
    outcomes: list[RunOutcome] = []
    for case in cases:
        if split is not None and case.split != split:
            continue
        for replicate in range(len(case.truth_seeds)):
            outcomes.append(
                run_case(case, config, replicate, threshold_override=threshold_override, truth_cache=cache)
            )
    return outcomes


def sweep_thresholds(
    cases: list[ScenarioCase],
    config: PolicyConfig,
    thresholds: list[float],
    *,
    split: str = "dev",
) -> list[tuple[float, dict[str, float]]]:
    from tests.evidence_gate_eval.metrics import summarize

    results: list[tuple[float, dict[str, float]]] = []
    for threshold in thresholds:
        outcomes = run_system(cases, config, threshold_override=threshold, split=split)
        results.append((threshold, summarize(outcomes)))
    return results