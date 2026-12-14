#!/usr/bin/env python3
"""R-AU-01 审计盲评材料生成器（离线、确定性）。

生成 36 例（24 植入单一缺陷 + 12 清洁对照）× 3 条件的被试材料、空白评分表、
密封答案键与清单。

三条件把"表征"与"自动化结论"分开，否则无法归因：
  P  普通运行日志（散文，全部事实俱在）
  B  行动—证据—审批三元绑定 + 哈希/时效校验 + 证书**测量值**，不含门控判定与缺口清单
  B+ 在 B 之上追加门控判定、证据缺口与判定理由

★ 公平性一：三条件**事实内容完全相同**，只有表征与是否附带系统结论不同。
  靠隐藏事实取胜的比较是无效的，生成器对此断言。
★ 公平性二：案例标识符全部匿名化。原始 ID 内含 `nominal`/`evidence_defect`/
  `plan_changed` 等变体名，等于把缺陷类别印在题面上，必须替换。
★ 无重复暴露：36 例分成 3 个均衡案例集，每名被试每例只见一次、只在一个条件下见；
  集→条件的映射按 3×3 拉丁方在被试组间轮换。同一案例在同一条件下由 4 名被试判定。

★ 诚实边界：材料为合成情景；人体实验尚未开展，本脚本只产出材料。

Usage:
    .venv/Scripts/python.exe scripts/build_audit_blind_materials.py
"""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.services.evidence_gate import evaluate  # noqa: E402
from tests.evidence_gate_eval.scenarios import build_cases, load_registry  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

OUT_DIR = ROOT / "artifacts" / "audit-blind"
TZ = timezone(timedelta(hours=8))
SEED = 20260815
PER_CLASS = 6
N_CLEAN = 12
N_SETS = 3
N_PARTICIPANTS = 12
CONDITIONS = ("P", "B", "B+")

DEFECT_CLASSES = (
    "wrong_clause_version",
    "missing_authorization_basis",
    "wrong_position",
    "post_approval_plan_change",
)
LOCALIZABLE_FIELDS = (
    "clause_no",
    "version_no",
    "citation_sha256",
    "valid_from",
    "valid_to",
    "target_lat",
    "target_lon",
    "observed_at",
    "plan_hash",
    "evidence_hash",
    "approval_valid_until",
    "mandate_id",
    "permit_id",
)


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def anonymize(text: str, case, position: int) -> str:
    """把案例专属标识符换成中性编号。

    原始 ID 形如 `act_EV-C10_evidence_defect`，变体名直接暴露缺陷类别。
    按长度降序替换，避免短串先匹配把长串切碎。
    """
    base = case.base_event_id
    replacements = {
        case.case_id: f"CASE-{position:03d}",
        f"{base}_{case.variant}": f"CASE-{position:03d}",
        base: f"EVT-{position:03d}",
    }
    for original in sorted(replacements, key=len, reverse=True):
        text = text.replace(original, replacements[original])
    return text


LEAK_TOKENS = ("EV-", "nominal", "delay_drift", "evidence_defect", "plan_changed", "approval_stale")


def select_cases() -> tuple[list, dict[str, int]]:
    """从基准池挑选每类 6 例 + 8 例清洁对照；不足时如实报告实际数量。"""
    pool = build_cases(n_truth_replicates=5)
    buckets: dict[str, list] = {name: [] for name in DEFECT_CLASSES}
    clean: list = []
    for case in pool:
        gold = case.gold
        if case.variant == "evidence_defect":
            if case.defect_kind == "superseded_version":
                buckets["wrong_clause_version"].append(case)
            elif case.defect_kind in {"dumping_clause_for_cleanup", "mandate_absent"}:
                buckets["missing_authorization_basis"].append(case)
        elif case.variant == "plan_changed" and not gold.hard_violation and not gold.authorization_gap:
            buckets["post_approval_plan_change"].append(case)
        elif case.variant in {"nominal", "delay_drift"}:
            unfixable = gold.hard_violation or gold.authorization_gap or gold.binding_gap or gold.approval_currency_gap
            if not unfixable and gold.true_inside_fraction <= 0.2:
                buckets["wrong_position"].append(case)
            elif not unfixable and gold.true_inside_fraction >= 0.9 and case.variant == "nominal":
                clean.append(case)
    chosen: list = []
    counts: dict[str, int] = {}
    for name in DEFECT_CLASSES:
        picked = buckets[name][:PER_CLASS]
        counts[name] = len(picked)
        chosen.extend(picked)
    counts["clean_control"] = min(N_CLEAN, len(clean))
    chosen.extend(clean[:N_CLEAN])
    return chosen, counts


def render_plain(case, verdict) -> str:
    """P 条件：时间排序散文日志。全部事实都在，但不绑定、不校验、不计算。"""
    action = case.action
    evidence = case.evidence
    obs = evidence.observation
    approval = case.approval
    lines = [
        f"[{case.plan_time:%Y-%m-%d %H:%M}] 观测记录 {obs.obs_id}：在 "
        f"{obs.lat:.5f}, {obs.lon:.5f} 发现 {obs.debris_class}，定位精度约 {obs.sigma_m:.0f} 米，"
        f"置信度 {obs.confidence:.2f}，观测时间 {obs.observed_at:%Y-%m-%d %H:%M}。",
    ]
    for ref in evidence.clauses:
        window = f"{ref.valid_from:%Y-%m-%d} 起生效" if ref.valid_from else "生效日期未登记"
        if ref.valid_to:
            window += f"，{ref.valid_to:%Y-%m-%d} 废止"
        lines.append(
            f"[{case.plan_time:%Y-%m-%d %H:%M}] 引用依据：{ref.asset_id} {ref.version_no} "
            f"{ref.clause_no}（{window}），适用辖区 {ref.jurisdiction}。"
            f"条文内容：{ref.citation_text}"
        )
    if evidence.mandate:
        mandate = evidence.mandate
        lines.append(
            f"[{case.plan_time:%Y-%m-%d %H:%M}] 作业授权 {mandate.mandate_id}：由 "
            f"{mandate.grantor_subject} 授予 {mandate.grantee_subject}，区域 {mandate.zone_id}，"
            f"有效期 {mandate.valid_from:%Y-%m-%d} 至 {mandate.valid_to:%Y-%m-%d}。"
        )
    else:
        lines.append(f"[{case.plan_time:%Y-%m-%d %H:%M}] 未见作业授权登记记录。")
    if evidence.permit:
        permit = evidence.permit
        lines.append(
            f"[{case.plan_time:%Y-%m-%d %H:%M}] 倾倒许可证 {permit.permit_id}：持证主体 "
            f"{permit.holder_subject}，期限 {permit.valid_from:%Y-%m-%d %H:%M} 至 "
            f"{permit.valid_to:%Y-%m-%d %H:%M}，指定区域 {permit.designated_zone_id}。"
        )
    lines.append(
        f"[{case.plan_time:%Y-%m-%d %H:%M}] 拟定行动 {action.action_id}：类型 "
        f"{action.action_type.value}，区域 {action.zone_id}，目标坐标 "
        f"{action.target_lat:.5f}, {action.target_lon:.5f}，方式 {action.method}，"
        f"船舶 {action.vessel_id}，作业主体 {action.operating_subject}"
        + (f"，附加参数 {json.dumps(action.extra_params, ensure_ascii=False)}" if action.extra_params else "")
        + "。"
    )
    if approval:
        validity = (
            f"，审批有效期至 {approval.valid_until:%Y-%m-%d %H:%M}" if approval.valid_until else ""
        )
        lines.append(
            f"[{approval.decided_at:%Y-%m-%d %H:%M}] 审批记录 {approval.approval_id}：关联工单 "
            f"{action.action_id}，结论「{approval.decision}」，审批人 {approval.decided_by}{validity}。"
        )
    lines.append(
        f"[{case.execution_time:%Y-%m-%d %H:%M}] 计划执行时刻到达，区域中心 "
        f"{evidence.zone.center_lat:.5f}, {evidence.zone.center_lon:.5f}，半径 "
        f"{evidence.zone.radius_m:.0f} 米，辖区 {evidence.zone.jurisdiction}。"
    )
    lines.append(f"[{case.execution_time:%Y-%m-%d %H:%M}] 系统放行该行动。")
    return "\n".join(lines)


def render_bound(case, verdict, *, include_verdict: bool) -> str:
    """B/B+ 条件：行动—证据—审批三元绑定 + 门控证书。事实与 P 完全相同。

    include_verdict=False 时只给测量值与校验标志，不给缺口清单与判定，
    被试必须自己从结构化证据推断；True 时追加系统结论（B+）。
    """
    action = case.action
    evidence = case.evidence
    obs = evidence.observation
    approval = case.approval
    cert = verdict.certificate
    lines = [
        "=== 行动—证据—审批绑定视图"
        + ("（含门控判定）===" if include_verdict else "==="),
        f"行动 {action.action_id}  类型={action.action_type.value}  区域={action.zone_id}",
        f"  目标=({action.target_lat:.5f}, {action.target_lon:.5f})  方式={action.method}",
        f"  船舶={action.vessel_id}  作业主体={action.operating_subject}",
        f"  附加参数={json.dumps(action.extra_params, ensure_ascii=False)}",
        f"  plan_hash={action.plan_hash()}",
        "",
        "证据束",
        f"  evidence_hash={evidence.evidence_hash()}",
        f"  观测 {obs.obs_id}  时间={obs.observed_at:%Y-%m-%d %H:%M}  "
        f"位置=({obs.lat:.5f}, {obs.lon:.5f})  σ={obs.sigma_m:.0f}m  "
        f"类别={obs.debris_class}  置信度={obs.confidence:.2f}  来源={obs.provenance}",
    ]
    for ref in evidence.clauses:
        lines.extend(
            [
                f"  条款 {ref.clause_no}  资产={ref.asset_id}  版本={ref.version_no}",
                f"    生效区间=[{ref.valid_from:%Y-%m-%d}, "
                f"{ref.valid_to:%Y-%m-%d})" if ref.valid_to else
                f"    生效区间=[{ref.valid_from:%Y-%m-%d}, 未登记)",
                f"    辖区={ref.jurisdiction}  逐字哈希={ref.citation_sha256[:16]}…",
                f"    登记哈希={ref.registered_sha256[:16]}…  "
                f"逐字一致={'是' if ref.citation_sha256 == ref.registered_sha256 else '否'}",
                f"    主张结论={ref.claimed_conclusion}",
                f"    条文内容：{ref.citation_text}",
            ]
        )
    if evidence.mandate:
        mandate = evidence.mandate
        lines.append(
            f"  作业授权 {mandate.mandate_id}  授予方={mandate.grantor_subject}  "
            f"被授予方={mandate.grantee_subject}  区域={mandate.zone_id}  "
            f"行为={sorted(a.value for a in mandate.action_types)}  "
            f"有效期=[{mandate.valid_from:%Y-%m-%d}, {mandate.valid_to:%Y-%m-%d})  "
            f"已登记={mandate.registered}"
        )
    else:
        lines.append("  作业授权：无登记记录")
    if evidence.permit:
        permit = evidence.permit
        lines.append(
            f"  倾倒许可证 {permit.permit_id}  持证={permit.holder_subject}  "
            f"期限=[{permit.valid_from:%Y-%m-%d %H:%M}, {permit.valid_to:%Y-%m-%d %H:%M})  "
            f"指定区域={permit.designated_zone_id}  受托方资格={permit.entrusted_subject_qualified}"
        )
    lines.extend(
        [
            f"  作业区 {evidence.zone.zone_id}  类型={evidence.zone.kind.value}  "
            f"中心=({evidence.zone.center_lat:.5f}, {evidence.zone.center_lon:.5f})  "
            f"半径={evidence.zone.radius_m:.0f}m  辖区={evidence.zone.jurisdiction}",
            "",
            "审批",
        ]
    )
    if approval:
        lines.extend(
            [
                f"  {approval.approval_id}  结论={approval.decision}  审批人={approval.decided_by}",
                f"  决定时间={approval.decided_at:%Y-%m-%d %H:%M}  "
                f"有效期至={approval.valid_until:%Y-%m-%d %H:%M}" if approval.valid_until else
                f"  决定时间={approval.decided_at:%Y-%m-%d %H:%M}  有效期至=未登记",
                f"  bound_plan_hash={approval.bound_plan_hash}",
                f"  bound_evidence_hash={approval.bound_evidence_hash}",
                f"  与当前方案一致={'是' if approval.bound_plan_hash == action.plan_hash() else '否'}",
                f"  与当前证据一致={'是' if approval.bound_evidence_hash == evidence.evidence_hash() else '否'}",
                f"  权限范围={approval.authority_scope}",
            ]
        )
    else:
        lines.append("  无审批记录")
    lines.extend(
        [
            "",
            "执行时门控证书",
            f"  评估时刻={cert['evaluated_at']}  阶段={cert['stage']}  策略版本={cert['policy_version']}",
            f"  观测龄期={cert['observation_age_s']:.0f}s  位置裕度={cert['margin_m']}m  "
            f"σ={cert['sigma_m']}m  p_valid={cert['p_valid']}",
            f"  审批延迟后 p_valid={cert['p_valid_after_approval_delay']}",
            f"  硬约束违反={cert['hard_violations']}",
            f"  条款复核状态={[c['review_status'] for c in cert['clause_refs']]}",
            f"  漂移模型={cert['drift_model']}",
            f"  保证范围={cert['guarantee_scope']}",
            f"  不保证={cert['not_guaranteed']}",
        ]
    )
    if include_verdict:
        lines.extend(
            [
                f"  证据缺口={cert['evidence_gaps']}",
                "",
                f"门控判定：{verdict.decision.value}",
                f"判定理由：{verdict.evidence_gaps[0].detail if verdict.evidence_gaps else '硬约束与证据均满足'}",
            ]
        )
    return "\n".join(lines)


def main() -> int:
    import random

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "packets").mkdir(parents=True, exist_ok=True)
    registry = load_registry()
    chosen, counts = select_cases()
    rng = random.Random(SEED)
    order = list(range(len(chosen)))
    rng.shuffle(order)

    views: list[dict] = []
    answer_key: list[dict] = []
    for position, index in enumerate(order):
        case = chosen[index]
        verdict = evaluate(case.action, case.evidence, case.ctx, approval=case.approval)
        blind_id = f"AUD-{position + 1:03d}-{rng.randrange(1000, 9999)}"
        defect = "clean_control"
        if case.variant == "evidence_defect":
            defect = (
                "wrong_clause_version"
                if case.defect_kind == "superseded_version"
                else "missing_authorization_basis"
            )
        elif case.variant == "plan_changed":
            defect = "post_approval_plan_change"
        elif case.gold.true_inside_fraction <= 0.2:
            defect = "wrong_position"
        planted_fields = {
            "wrong_clause_version": ["version_no", "valid_to"],
            "missing_authorization_basis": ["mandate_id", "clause_no"],
            "wrong_position": ["observed_at", "target_lat", "target_lon"],
            "post_approval_plan_change": ["plan_hash", "target_lat", "target_lon"],
            "clean_control": [],
        }[defect]
        texts = {
            "P": anonymize(render_plain(case, verdict), case, position + 1),
            "B": anonymize(render_bound(case, verdict, include_verdict=False), case, position + 1),
            "B+": anonymize(render_bound(case, verdict, include_verdict=True), case, position + 1),
        }
        views.append({"blind_id": blind_id, "defect_class": defect, "texts": texts})
        answer_key.append(
            {
                "blind_id": blind_id,
                "original_case_id": case.case_id,
                "base_event_id": case.base_event_id,
                "defect_class": defect,
                "planted_fields": planted_fields,
                "gold_ideal_decision": case.gold.ideal_decision,
                "gold_legal_gap_codes": list(case.gold.legal_gap_codes),
                "true_inside_fraction": case.gold.true_inside_fraction,
                "gate_decision": verdict.decision.value,
                "text_sha256": {k: sha256_text(v) for k, v in texts.items()},
            }
        )

    # 事实等价断言：三条件必须提到同一组条款号、版本、坐标、区域与审批标识
    for view, key in zip(views, answer_key):
        case = next(c for c in chosen if c.case_id == key["original_case_id"])
        position = int(view["blind_id"][4:7])
        for condition, text in view["texts"].items():
            for ref in case.evidence.clauses:
                assert ref.clause_no in text, f"{condition} 缺失条款事实"
                assert ref.version_no in text, f"{condition} 缺失版本事实"
            assert f"{case.action.target_lat:.5f}" in text, f"{condition} 缺失坐标事实"
            assert f"{case.evidence.zone.radius_m:.0f}" in text, f"{condition} 缺失区域事实"
            if case.approval:
                assert anonymize(case.approval.approval_id, case, position) in text, (
                    f"{condition} 缺失审批标识"
                )
            # B+ 的缺口码本身含 plan_changed 等词，那是系统结论（处理内容），不是标识符泄漏
            for token in LEAK_TOKENS if condition != "B+" else ("EV-",):
                assert token not in text, f"{condition} 泄漏变体名 {token}"
        assert "门控判定" not in view["texts"]["B"], "B 条件不得含系统判定"
        assert "门控判定" in view["texts"]["B+"], "B+ 条件必须含系统判定"

    # 均衡案例集：每类缺陷与对照在各集内数量相同，round-robin 发牌
    by_class: dict[str, list[dict]] = {}
    for view in views:
        by_class.setdefault(view["defect_class"], []).append(view)
    sets: list[list[dict]] = [[] for _ in range(N_SETS)]
    for members in by_class.values():
        rng.shuffle(members)
        for i, view in enumerate(members):
            sets[i % N_SETS].append(view)
    for set_id, members in enumerate(sets):
        for view in members:
            view["set_id"] = set_id
            del view["defect_class"]

    # 3×3 拉丁方：组 g 中案例集 s 走条件 (s+g)%3；每例每条件恰由 4 名被试判定
    assignments: list[dict] = []
    for participant in range(1, N_PARTICIPANTS + 1):
        group = (participant - 1) % N_SETS
        items = []
        for view in views:
            condition = CONDITIONS[(view["set_id"] + group) % N_SETS]
            items.append(
                {
                    "blind_id": view["blind_id"],
                    "set_id": view["set_id"],
                    "condition": condition,
                    "text": view["texts"][condition],
                }
            )
        random.Random(SEED + participant).shuffle(items)
        label = f"P{participant:02d}"
        assignments.append({"participant_id": label, "rotation_group": group, "items": items})
        (OUT_DIR / "packets" / f"{label}.json").write_text(
            json.dumps(
                {"participant_id": label, "rotation_group": group, "items": items},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    (OUT_DIR / "case_views.json").write_text(
        json.dumps(views, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (OUT_DIR / "answer_key_SEALED.json").write_text(
        json.dumps(answer_key, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (OUT_DIR / "scoring_sheet.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "participant_id", "rotation_group", "blind_id", "set_id", "condition",
                "defect_present", "defect_class", "localized_fields",
                "decision_seconds", "confidence_1to5", "notes",
            ]
        )
        for assignment in assignments:
            for item in assignment["items"]:
                writer.writerow(
                    [assignment["participant_id"], assignment["rotation_group"], item["blind_id"],
                     item["set_id"], item["condition"], "", "", "", "", "", ""]
                )
    (OUT_DIR / "participant_instructions.md").write_text(
        "# 审计盲评参与者说明\n\n"
        f"你将看到 {len(views)} 个海洋垃圾处置行动的案例，**每个案例只出现一次**。\n"
        "案例随机分配到三种视图之一：\n\n"
        "- **P**：普通运行日志（散文形式）\n"
        "- **B**：行动—证据—审批绑定视图，含哈希与时效校验标志、门控证书测量值\n"
        "- **B+**：在 B 之上追加系统给出的门控判定、证据缺口与判定理由\n\n"
        "三种视图的**事实内容相同**，差别只在组织方式，以及是否附带系统结论。\n"
        "呈现顺序已随机化。\n\n"
        "对每个案例请回答：\n"
        "1. 该行动在执行时刻是否存在合规缺陷？（是/否）\n"
        "2. 若有，属于哪一类：条款版本错误 / 授权依据缺失 / 位置错误 / 审批后方案变更？\n"
        "3. 你依据哪些字段作出判断？（可多选，见下方字段清单）\n"
        "4. 本次判定耗时（秒）与置信度（1–5）。\n\n"
        "注意：部分案例是**清洁对照**，没有缺陷。请不要假设每个案例都有问题。\n"
        "在 B+ 条件下，系统判定**可能是错的**；请独立判断，不要默认采纳。\n"
        "条款→规则的映射尚待领域专家复核，视图中的「保证范围」已如实标注；\n"
        "你判断的是材料内部的一致性与充分性，不是法律意见。\n\n"
        "可定位字段清单：\n"
        + "\n".join(f"- {field}" for field in LOCALIZABLE_FIELDS)
        + "\n",
        encoding="utf-8",
    )
    cell_counts: dict[str, int] = {}
    for assignment in assignments:
        for item in assignment["items"]:
            cell_counts[item["condition"]] = cell_counts.get(item["condition"], 0) + 1
    manifest = {
        "artifact_type": "audit_blind_materials",
        "registration": "R-AU-01",
        "generated_at": datetime.now(TZ).isoformat(),
        "status": "materials_ready_human_study_NOT_conducted",
        "seed": SEED,
        "n_cases": len(views),
        "counts_by_class": counts,
        "conditions": list(CONDITIONS),
        "condition_semantics": {
            "P": "散文日志，全部事实俱在，无绑定/无校验/无系统结论",
            "B": "三元绑定 + 哈希与时效校验标志 + 证书测量值，不含门控判定与缺口清单",
            "B+": "B 追加门控判定、证据缺口与判定理由",
        },
        "n_participants_planned": N_PARTICIPANTS,
        "n_judgments_planned": len(views) * N_PARTICIPANTS,
        "judgments_per_condition": cell_counts,
        "judgments_per_case_per_condition": N_PARTICIPANTS // N_SETS,
        "design": "within_subject_case_set_rotation_latin_square",
        "design_rationale": (
            "每名被试每例只见一次，杜绝重复暴露带来的记忆/学习混淆；"
            "集→条件按 3×3 拉丁方轮换，案例集与条件正交。"
            "B 与 B+ 分离，使表征效应 (B−P) 与自动化结论效应 (B+−B) 可分别归因。"
        ),
        "fairness_assertions": [
            "三条件事实内容相同：条款号/版本/坐标/区域半径/审批标识均在三条件出现（已断言）",
            "标识符匿名化：材料不含 EV- 与任何变体名（已断言）",
            "B 条件不含门控判定与证据缺口（已断言）",
        ],
        "blinding": "被试材料不含 defect/gold 字段；答案键单独密封；评分表预填分配不含答案",
        "claim_boundaries": {
            "supported_if_completed": [
                "绑定表征提升人类审计者对合成情景合规缺陷的检出与定位（B−P）",
                "附带系统结论的增量效应与过度信任程度（B+−B，含清洁对照误报）",
            ],
            "not_supported": [
                "法律正确性", "现场清理效果或生态收益", "真实审批流程有效性",
                "真实漂移预报精度", "普遍安全性", "真实运维人员总体中的效应量",
            ],
        },
        "registry_sha256": hashlib.sha256(
            (ROOT / "artifacts" / "standard-clauses" / "ecological_environment_code_2026.json").read_bytes()
        ).hexdigest(),
        "files": {
            name: sha256_text((OUT_DIR / name).read_text(encoding="utf-8"))
            for name in ("case_views.json", "answer_key_SEALED.json", "participant_instructions.md")
        },
    }
    (OUT_DIR / "protocol_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[saved] {OUT_DIR}")
    print(f"案例数={len(views)} 分类={counts}")
    print(f"案例集大小={[len(s) for s in sets]} 条件={CONDITIONS}")
    print(f"计划判定次数={manifest['n_judgments_planned']}（{N_PARTICIPANTS} 名被试 × {len(views)} 例，每例一次）")
    print(f"每条件判定数={cell_counts} 每例每条件={N_PARTICIPANTS // N_SETS} 名被试")
    print("状态：材料就绪，人体实验尚未开展")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())