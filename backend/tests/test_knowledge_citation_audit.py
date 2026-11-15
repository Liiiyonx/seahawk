"""引用支持校验与证据逐字回溯回归测试（决策链路可溯源的确定性门禁）。

守四件事：
1. 有证据支持的引用（逐字连续串/论断词面覆盖率）通过校验，回答不被改写；
2. 编造论断（引用与证据无支持关系）自动降级为拒答，并在答案尾部明示校验结论；
3. 无任何 [c:编号] 引用的"结论性"回答自动降级；不足长度阈值的短论断只记录、
   不误伤；
4. 每条模型可见证据的原文片段要能逐字回溯到资产版本（标题+正文），回溯率
   如实记录，回溯失败不阻断回答。

全部注入假客户端与内存 SQLite，不访问网络。
"""

from __future__ import annotations

import json

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.db.session import Base
from app.models.knowledge import (
    KnowledgeAsset,
    KnowledgeAssetType,
    KnowledgeAssetVersion,
    OntologyNode,
    OntologyRelation,
    OntologyVersion,
)
from app.schemas.knowledge import (
    KnowledgeAssetCreate,
    KnowledgeAssetVersionCreate,
    KnowledgeQARequest,
    KnowledgeSearchRequest,
)
from app.services.knowledge import KnowledgeService, detect_query_route
from app.services.knowledge_llm import (
    answer_question_with_evidence,
    audit_citation_support,
    verify_evidence_traceability,
)

EVIDENCE = [
    {
        "index": 1,
        "title": "连江县海漂垃圾治理行动方案",
        "asset_version_id": "ver-1",
        "hop_count": 0,
        "snippet": "2023年1月至10月，连江县累计开展海漂垃圾清理专项行动，其中泡沫浮球升级改造持续推进。",
        "citations": [],
    },
    {
        "index": 2,
        "title": "岸基视频监控建设要求",
        "asset_version_id": "ver-2",
        "hop_count": 0,
        "snippet": "岸基摄像头应当覆盖重点湾澳，发现漂浮物后30分钟内完成首次人工研判。",
        "citations": [],
    },
]


class FakeQAClient:
    """可编程假问答客户端：固定回答 + cited 列表。"""

    model = "fake-qa-model"

    def __init__(
        self,
        answer: str,
        cited: list[int] | None = None,
        insufficient: bool = False,
        error: Exception | None = None,
    ) -> None:
        self.answer = answer
        self.cited = cited or []
        self.insufficient = insufficient
        self.error = error
        self.calls: list[dict] = []

    def complete(self, payload: dict) -> str:
        self.calls.append(payload)
        if self.error is not None:
            raise self.error
        return json.dumps(
            {
                "answer": self.answer,
                "insufficient_evidence": self.insufficient,
                "cited": self.cited,
            },
            ensure_ascii=False,
        )


# ----------------------------------------------------------------------
# audit_citation_support：确定性支持校验
# ----------------------------------------------------------------------


def test_verbatim_supported_citation_passes() -> None:
    answer = "根据现有政策，2023年1月至10月连江县累计开展海漂垃圾清理专项行动 [c:1]。"
    audit = audit_citation_support(answer, EVIDENCE, [1])
    assert audit["status"] == "verified"
    assert audit["support_ratio"] == 1.0
    assert audit["downgraded"] is False
    assert audit["entries"][0]["support"] == "verbatim"
    assert audit["entries"][0]["referenced_in_text"] is True
    assert audit["entries"][0]["in_cited_list"] is True


def test_lexical_supported_citation_passes() -> None:
    # 跨片段拼接（两段各 <12 字连续）但覆盖率 1.0 → lexical 而非 verbatim
    answer = "连江县累计开展泡沫浮球升级改造 [c:1]。"
    audit = audit_citation_support(answer, EVIDENCE, [1])
    assert audit["status"] == "verified"
    assert audit["entries"][0]["support"] == "lexical"


def test_fabricated_claim_is_unsupported() -> None:
    answer = "打捞机器人应在接单后2小时内抵达现场 [c:2]。"
    audit = audit_citation_support(answer, EVIDENCE, [2])
    assert audit["status"] == "unsupported"
    assert audit["support_ratio"] == 0.0
    assert audit["downgraded"] is True
    assert "2 条关键论断均无对应证据支持" in audit["downgrade_reason"] or "1 条" in audit[
        "downgrade_reason"
    ]
    assert audit["entries"][0]["support"] == "unsupported"
    assert audit["entries"][0]["support_score"] < 0.6


def test_multi_claim_partial_support() -> None:
    answer = (
        "2023年1月至10月连江县累计开展海漂垃圾清理专项行动 [c:1]。"
        "岸基摄像头应覆盖重点湾澳 [c:2]。"
        "打捞机器人应在接单后2小时内抵达现场 [c:2]。"
    )
    audit = audit_citation_support(answer, EVIDENCE, [1, 2])
    assert audit["verifiable_claims"] == 3
    assert audit["supported_claims"] == 2
    assert audit["status"] == "partial"
    assert audit["support_ratio"] == round(2 / 3, 4)
    assert audit["downgraded"] is False, "部分未支持只记录，不整体降级"


def test_no_citation_markers_are_advisory_only() -> None:
    # audit 层只报告状态与提示；是否降级由问答层结合 insufficient_evidence
    # 与"证据是否为空"决定（见下方集成测试）。
    answer = "建议立即启动全海域打捞行动。"
    audit = audit_citation_support(answer, EVIDENCE, [])
    assert audit["status"] == "no_citations"
    assert audit["downgraded"] is False
    assert audit["downgrade_reason"]


def test_marker_list_consistency_gaps_mark_partial() -> None:
    answer = "2023年1月至10月连江县累计开展海漂垃圾清理专项行动 [c:1]。"
    audit = audit_citation_support(answer, EVIDENCE, [])  # cited 列表漏了 1
    assert audit["status"] == "partial"
    assert audit["consistency"]["markers_missing_from_cited_list"] == [1]
    assert audit["downgraded"] is False


def test_cited_but_unreferenced_is_recorded() -> None:
    answer = "连江县累计开展海漂垃圾清理行动超过既定目标 [c:1]。"
    audit = audit_citation_support(answer, EVIDENCE, [1, 2])
    assert audit["consistency"]["cited_but_unreferenced"] == [2]
    assert audit["entries"][1]["support"] == "unreferenced"
    assert audit["status"] == "partial"


def test_negative_claims_are_recorded_not_punished() -> None:
    # 拒答形态："证据未包含X"——否定性片段不进支持率分母，不触发降级。
    answer = (
        "现有证据仅涉及海漂垃圾的岸线巡查与打捞流程，未提供漏油应急处置规定 [c:1]，"
        "相关倾倒区公告亦不适用于油类泄漏 [c:2]。"
    )
    audit = audit_citation_support(answer, EVIDENCE, [1, 2])
    assert audit["negative_claims"] == 2
    assert audit["verifiable_claims"] == 0
    assert audit["status"] == "no_verifiable_claims"
    assert audit["downgraded"] is False


def test_fabricated_positive_claim_still_downgraded() -> None:
    # 混合形态：否定片段之外夹带编造的肯定论断 → 必须降级。
    answer = (
        "证据未涉及漏油处置 [c:1]；"
        "依规应立即投放消油剂并在2小时内完成围控 [c:2]。"
    )
    audit = audit_citation_support(answer, EVIDENCE, [1, 2])
    assert audit["verifiable_claims"] == 1
    assert audit["supported_claims"] == 0
    assert audit["status"] == "unsupported"
    assert audit["downgraded"] is True


def test_short_claims_are_not_verifiable_and_not_downgraded() -> None:
    answer = "立即处置 [c:1]。"
    audit = audit_citation_support(answer, EVIDENCE, [1])
    assert audit["status"] == "no_verifiable_claims"
    assert audit["downgraded"] is False
    assert audit["support_ratio"] is None


def test_fully_insufficient_refusal_without_markers_is_fine() -> None:
    # 模型如实声明证据不足时，回答不含 [c:编号] 是正常形态；
    # 校验只降级"无引用却下结论"的回答，降级动作由问答层结合
    # insufficient_evidence 语义执行（见集成测试）。
    answer = "现行资产库无适用条款，建议升级人工研判。"
    audit = audit_citation_support(answer, EVIDENCE, [])
    assert audit["status"] == "no_citations"


# ----------------------------------------------------------------------
# verify_evidence_traceability：逐字回溯到资产版本
# ----------------------------------------------------------------------


def test_traceability_all_vs_cited_split() -> None:
    evidence = [
        {"index": 1, "asset_version_id": "ver-1", "snippet": "累计开展海漂垃圾清理专项行动"},
        {"index": 2, "asset_version_id": "ver-2", "snippet": "本条证据在任何资产中都不存在"},
    ]
    text_by_version = {
        "ver-1": "连江县海漂垃圾治理行动方案 2023年1月至10月，连江县累计开展海漂垃圾清理专项行动。",
        "ver-2": "完全无关的资产文本内容。",
    }
    # 回答只引用了 [1]：all 口径 1/2，cited 口径必须 1/1 —— cited 为对外主指标
    trace = verify_evidence_traceability(evidence, text_by_version, cited_indexes=[1])
    all_t = trace["all_evidence_traceability"]
    cited_t = trace["cited_evidence_traceability"]
    assert all_t["total"] == 2
    assert all_t["verbatim_found"] == 1
    assert all_t["ratio"] == 0.5
    assert all_t["checks"][0]["verbatim_in_asset_version"] is True
    assert all_t["checks"][1]["verbatim_in_asset_version"] is False
    assert cited_t["total"] == 1
    assert cited_t["verbatim_found"] == 1
    assert cited_t["ratio"] == 1.0
    assert "cited_evidence_traceability" in trace["note"]


def test_mixed_negation_and_numeric_claims_from_real_answer() -> None:
    """回归（2026-11-15 评审）：真实多模态问答里否定句与肯定数字句混排在同一段,
    整段被判否定导致数字论断漏出分母。修复后按子句拆分:否定子句不计分,
    数字子句必须进入支持率分母并可被证据支持。"""
    answer = (
        "证据仅提供部分海区与年份的近岸海域水质类别比例，无法给出全国近岸海域"
        "水质类别比例的完整数值。2019年公报显示渤海近岸海域水质一般、黄海良好、"
        "东海差、南海良好，主要污染指标为无机氮及活性磷酸盐 [c:1]；2020年公报"
        "显示2019年劣四类比例为11.7%，比2018年下降1.8个百分点 [c:2]。关于"
        "优良点位比例，现有证据未给出全国近岸海域优良水质点位比例的具体数值，"
        "不足以支撑结论。"
    )
    evidence = [
        {
            "index": 1,
            "title": "2019年中国生态环境状况公报（官方全文PDF·区域级解析）",
            "asset_version_id": "ver-1",
            "hop_count": 0,
            "snippet": (
                "2019年公报显示渤海近岸海域水质一般、黄海良好、东海差、南海良好，"
                "主要污染指标为无机氮及活性磷酸盐。"
            ),
            "citations": [],
        },
        {
            "index": 2,
            "title": "2020年中国生态环境状况公报（官方全文PDF·区域级解析）",
            "asset_version_id": "ver-2",
            "hop_count": 0,
            "snippet": "2020年公报显示2019年劣四类比例为11.7%，比2018年下降1.8个百分点。",
            "citations": [],
        },
    ]
    audit = audit_citation_support(answer, evidence, [1, 2])
    negative_texts = " || ".join(audit["negative_claim_samples"])
    assert "无法给出全国近岸海域" in negative_texts, "否定子句应单独归类"
    assert "未给出全国近岸海域优良水质点位比例" in negative_texts, "否定子句应单独归类"
    # 数字子句必须进入可校验分母(修复前整段被吞掉,分母只剩 2 条)
    assert audit["verifiable_claims"] >= 2
    numeric_supported = any(
        item["supported"] and "11.7%" in item["claim"]
        for item in audit["verifiable_claim_samples"]
    )
    assert numeric_supported, "具体数字子句应可被证据支持"
    assert audit["status"] in ("partial", "verified")
    assert audit["downgraded"] is False


def test_traceability_found_and_missing() -> None:
    evidence = [
        {"index": 1, "asset_version_id": "ver-1", "snippet": "累计开展海漂垃圾清理专项行动"},
        {"index": 2, "asset_version_id": "ver-2", "snippet": "本条证据在任何资产中都不存在"},
    ]
    text_by_version = {
        "ver-1": "连江县海漂垃圾治理行动方案 2023年1月至10月，连江县累计开展海漂垃圾清理专项行动。",
        "ver-2": "完全无关的资产文本内容。",
    }
    trace = verify_evidence_traceability(evidence, text_by_version)
    all_t = trace["all_evidence_traceability"]
    assert all_t["total"] == 2
    assert all_t["verbatim_found"] == 1
    assert all_t["ratio"] == 0.5
    assert all_t["checks"][0]["verbatim_in_asset_version"] is True
    assert all_t["checks"][1]["verbatim_in_asset_version"] is False


# ----------------------------------------------------------------------
# answer_question_with_evidence：审计接入与自动降级
# ----------------------------------------------------------------------


def _run(coro):
    import asyncio

    return asyncio.run(coro)


def test_qa_layer_downgrades_fabricated_claims() -> None:
    fake = FakeQAClient(
        answer="打捞机器人应在接单后2小时内抵达现场 [c:1]。",
        cited=[1],
    )
    result = _run(
        answer_question_with_evidence(
            complete=fake.complete,
            question="打捞机器人响应时限？",
            search_payload={"mode": "keyword", "results": EVIDENCE},
        )
    )
    assert result.insufficient_evidence is True, "编造论断必须降级为拒答"
    assert "[引用支持校验]" in result.answer
    assert "不可作为政策依据" in result.answer
    assert result.citation_audit is not None
    assert result.citation_audit["status"] == "unsupported"
    # 模型看到的 payload 里证据口径与服务层一致
    assert fake.calls[0]["evidence"][0]["index"] == 1


def test_qa_layer_downgrades_conclusive_answer_without_markers() -> None:
    fake = FakeQAClient(
        answer="建议立即启动全海域打捞行动，无需进一步研判。",
        cited=[],
        insufficient=False,
    )
    result = _run(
        answer_question_with_evidence(
            complete=fake.complete,
            question="怎么打捞？",
            search_payload={"mode": "keyword", "results": EVIDENCE},
        )
    )
    assert result.insufficient_evidence is True
    assert "[引用支持校验]" in result.answer


def test_qa_layer_respects_honest_refusal_without_markers() -> None:
    fake = FakeQAClient(
        answer="现行证据无漏油处置条款，建议升级人工研判并报告海事部门。",
        cited=[],
        insufficient=True,
    )
    result = _run(
        answer_question_with_evidence(
            complete=fake.complete,
            question="漏油怎么处置？",
            search_payload={"mode": "keyword", "results": EVIDENCE},
        )
    )
    assert result.insufficient_evidence is True
    assert "[引用支持校验]" not in result.answer, "诚实拒答不应被追加降级注释"
    assert result.citation_audit["status"] == "no_citations"
    assert result.citation_audit["downgraded"] is False


def test_qa_layer_no_note_when_evidence_empty() -> None:
    fake = FakeQAClient(
        answer="提供的检索证据为空，无法回答。",
        cited=[],
        insufficient=True,
    )
    result = _run(
        answer_question_with_evidence(
            complete=fake.complete,
            question="清理量是多少？",
            search_payload={"mode": "keyword", "results": []},
        )
    )
    assert result.insufficient_evidence is True
    assert "[引用支持校验]" not in result.answer
    assert result.citation_audit["status"] == "no_citations"


def test_qa_layer_keeps_supported_answer_intact() -> None:
    fake = FakeQAClient(
        answer="2023年1月至10月连江县累计开展海漂垃圾清理专项行动 [c:1]。",
        cited=[1],
    )
    result = _run(
        answer_question_with_evidence(
            complete=fake.complete,
            question="清理量是多少？",
            search_payload={"mode": "keyword", "results": EVIDENCE},
        )
    )
    assert result.insufficient_evidence is False
    assert result.citation_audit is not None
    assert result.citation_audit["status"] == "verified"
    assert result.citation_audit["downgraded"] is False
    assert result.answer.endswith("[c:1]。"), "有支持的回答不应被追加校验注释"


# ----------------------------------------------------------------------
# 服务层集成：审计 + 资产版本逐字回溯
# ----------------------------------------------------------------------


@pytest_asyncio.fixture
async def knowledge_session() -> AsyncSession:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as connection:
        await connection.run_sync(
            lambda sync_connection: Base.metadata.create_all(
                sync_connection,
                tables=[
                    KnowledgeAsset.__table__,
                    KnowledgeAssetVersion.__table__,
                    OntologyVersion.__table__,
                    OntologyNode.__table__,
                    OntologyRelation.__table__,
                ],
            )
        )
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def _seed_document(service: KnowledgeService):
    _asset, version = await service.create_asset(
        KnowledgeAssetCreate(
            asset_type=KnowledgeAssetType.DOCUMENT,
            title="马鼻镇海漂垃圾治理方案",
            township="马鼻镇",
            initial_content=KnowledgeAssetVersionCreate(
                content_text=(
                    "岸基摄像头发现泡沫漂浮物后，值班研判形成事件，随后派单打捞机器人前往处置。"
                    "打捞机器人搭载机械臂，可拾取网绳缠绕垃圾，称重回执后形成处置闭环。"
                )
            ),
        ),
        username="operator-a",
    )
    return version


# ----------------------------------------------------------------------
# 查询感知路由（retrieval_mode=auto，口径同 R-KN-07 路由评测）
# ----------------------------------------------------------------------


def test_detect_query_route_title_when_query_matches_title() -> None:
    from app.services.knowledge import DocumentCandidate

    docs = [
        DocumentCandidate(
            asset_id="a1",
            asset_version_id="v1",
            title="马鼻镇海漂垃圾治理方案",
            text="正文",
            asset_type="document",
            source_uri=None,
        )
    ]
    route, reason = detect_query_route("马鼻镇海漂垃圾治理方案的要求", docs)
    assert route == "title"
    assert ">=0.5" in reason


def test_detect_query_route_entity_for_content_questions() -> None:
    from app.services.knowledge import DocumentCandidate

    docs = [
        DocumentCandidate(
            asset_id="a1",
            asset_version_id="v1",
            title="马鼻镇海漂垃圾治理方案",
            text="正文",
            asset_type="document",
            source_uri=None,
        )
    ]
    route, reason = detect_query_route("泡沫垃圾是怎么处理的", docs)
    assert route == "entity_or_multihop"
    assert "<0.5" in reason


@pytest.mark.asyncio
async def test_auto_route_returns_decision_and_keeps_hits(
    knowledge_session: AsyncSession,
) -> None:
    service = KnowledgeService(knowledge_session)
    await _seed_document(service)
    mode, _ontology_id, hits, route_decision, _as_of_info = await service.search(
        KnowledgeSearchRequest(
            query="马鼻镇海漂垃圾治理方案的要求",
            limit=5,
            retrieval_mode="auto",
        )
    )
    assert "_auto_title" in mode
    assert route_decision is not None
    assert route_decision["route"] == "title"
    assert route_decision["graph_boost_enabled"] is False
    assert hits, "title 路由仍应返回词法命中"

    mode2, _ont, _hits, route2, _as_of2 = await service.search(
        KnowledgeSearchRequest(
            query="泡沫垃圾是怎么处理的",
            limit=5,
            retrieval_mode="auto",
        )
    )
    assert "_auto_entity_or_multihop" in mode2
    assert route2["graph_boost_enabled"] is True


@pytest.mark.asyncio
async def test_service_audit_includes_traceability(
    knowledge_session: AsyncSession,
) -> None:
    service = KnowledgeService(knowledge_session)
    await _seed_document(service)
    fake = FakeQAClient(
        answer="打捞机器人搭载机械臂并可拾取网绳缠绕垃圾 [c:1]。",
        cited=[1],
    )
    result = await service.answer_question(
        KnowledgeQARequest(query="打捞机器人搭载什么设备？"),
        llm_client=fake,
    )
    assert result.channel == "llm"
    assert result.insufficient_evidence is False
    assert result.citation_audit is not None
    assert result.citation_audit["status"] == "verified"
    trace = result.citation_audit["traceability"]
    cited_t = trace["cited_evidence_traceability"]
    assert cited_t["total"] == 1
    assert cited_t["verbatim_found"] == 1
    assert cited_t["ratio"] == 1.0, "被引用证据必须逐字回溯到资产版本(对外主指标)"
    assert trace["all_evidence_traceability"]["ratio"] == 1.0


@pytest.mark.asyncio
async def test_service_downgrades_fabricated_answer(
    knowledge_session: AsyncSession,
) -> None:
    service = KnowledgeService(knowledge_session)
    await _seed_document(service)
    fake = FakeQAClient(
        answer="打捞机器人应在接单后2小时内抵达现场 [c:1]。",
        cited=[1],
    )
    result = await service.answer_question(
        KnowledgeQARequest(query="打捞机器人响应时限？"),
        llm_client=fake,
    )
    assert result.insufficient_evidence is True
    assert "[引用支持校验]" in result.answer
    assert result.citation_audit["status"] == "unsupported"
