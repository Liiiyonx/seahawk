"""Knowledge run trace tests: hash chain, persistence, and offline replay.

R-KN-14 统一 run trace：一次问答被串成 检索→模型→审计→回溯 的哈希证据链；
回放不调用模型——检索/审计/回溯真实复算逐哈希比对，模型步骤只做链校验；
篡改任何步骤都会被链完整性校验检出；失败 run（模型调用失败）如实落库并
在回放中显示失败。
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
    KnowledgeAssetVersion,
    KnowledgeRunTrace,
    OntologyNode,
    OntologyRelation,
    OntologyVersion,
)
from app.schemas.knowledge import KnowledgeAssetCreate, KnowledgeAssetVersionCreate, KnowledgeQARequest
from app.services.agents.schema import canonical_json
from app.services.knowledge import KnowledgeService
from app.services.assistant.tools import run_tool
from app.services.knowledge_run_trace import (
    QA_SKILL_VERSION,
    RunTraceRecorder,
    append_decision_step,
    load_trace,
    persist_trace,
    replay_trace,
    sha256_of,
)

RUN_TABLES = [
    KnowledgeAsset.__table__,
    KnowledgeAssetVersion.__table__,
    OntologyVersion.__table__,
    OntologyNode.__table__,
    OntologyRelation.__table__,
    KnowledgeRunTrace.__table__,
]


@pytest_asyncio.fixture
async def run_session() -> AsyncSession:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as connection:
        await connection.run_sync(
            lambda sync_connection: Base.metadata.create_all(
                sync_connection,
                tables=RUN_TABLES,
            )
        )
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    async with factory() as session:
        yield session
    await engine.dispose()


class _StubLLM:
    """确定性 stub：回答固定引用 [c:1]，供审计/回溯复算复现。"""

    model = "stub-model"

    def complete(self, payload: dict) -> str:
        evidence = payload.get("evidence") or []
        assert evidence, "模型调用必须携带证据"
        return json.dumps(
            {
                "answer": f"{evidence[0]['snippet']} [c:1]",
                "insufficient_evidence": False,
                "cited": [1],
            },
            ensure_ascii=False,
        )


class _BrokenLLM:
    """连接失败 stub：模拟真实模型通道故障（降级路径）。"""

    model = "stub-broken"

    def complete(self, payload: dict) -> str:
        raise RuntimeError("connection refused (simulated provider outage)")


async def _seed_asset(session: AsyncSession) -> None:
    service = KnowledgeService(session)
    await service.create_asset(
        KnowledgeAssetCreate(
            asset_type="document",
            title="连江县海漂垃圾巡查处置指南（演示样本）",
            initial_content=KnowledgeAssetVersionCreate(
                content_text=(
                    "连江县海漂垃圾巡查处置演示流程：发现泡沫塑料聚集后，"
                    "责任区域应启动岸线巡查，核实位置、范围和漂移方向，再生成打捞任务。"
                )
            ),
        ),
        username="operator-a",
    )


@pytest.mark.asyncio
async def test_qa_run_trace_persisted_and_replay_reproduces(run_session: AsyncSession) -> None:
    """成功 run：四步落库、链完整；回放不调模型、检索/审计复算一致。"""
    await _seed_asset(run_session)
    service = KnowledgeService(run_session)
    recorder = RunTraceRecorder(kind="qa", question="泡沫塑料聚集后怎么处置？")
    result = await service.answer_question(
        KnowledgeQARequest(query="泡沫塑料聚集后怎么处置？", limit=5),
        llm_client=_StubLLM(),
        recorder=recorder,
    )
    assert result.channel == "llm"
    assert result.cited_indexes == [1]

    await persist_trace(
        run_session,
        recorder,
        status="completed",
        channel=result.channel,
        model=result.model,
        answer=result.answer,
        created_by="tester",
    )
    trace = await load_trace(run_session, recorder.run_id)
    assert trace is not None
    assert trace.status == "completed"
    assert trace.skill_version == QA_SKILL_VERSION
    kinds = [step["kind"] for step in trace.steps_json]
    assert kinds == ["retrieval", "model", "audit", "traceability"]
    assert all(step["input_hash"] and step["output_hash"] for step in trace.steps_json)
    assert trace.chain_hash

    # 回放：不调用模型；检索与审计复算一致；链完整
    report = await replay_trace(run_session, recorder.run_id, service=service)
    assert report["found"] is True
    assert report["model_recalled"] is False
    assert report["chain_intact"] is True
    assert report["retrieval_reproduced"] is True
    assert report["audit_reproduced"] is True
    assert report["verdict"] == "pass"
    by_kind = {step["kind"]: step for step in report["steps"]}
    assert by_kind["model"]["note"].startswith("model step")


@pytest.mark.asyncio
async def test_assistant_knowledge_tool_cites_and_persists_trace(
    run_session: AsyncSession,
) -> None:
    """助手 knowledge.search：返回 [c:n] 引用、落 search run、回放可复现。"""
    await _seed_asset(run_session)
    result = await run_tool(
        "knowledge.search",
        run_session,
        {"query": "泡沫塑料聚集后怎么处置？", "limit": 5},
        actor="assistant-tester",
    )
    assert result["total"] >= 1
    first = result["results"][0]
    assert first["citation"] == "[c:1]"
    assert first["asset_version_id"]
    assert first["snippet"]
    assert result["run_id"]

    trace = await load_trace(run_session, result["run_id"])
    assert trace is not None
    assert trace.kind == "search"
    assert trace.status == "completed"
    assert trace.created_by == "assistant-tester"
    assert [step["kind"] for step in trace.steps_json] == ["retrieval"]

    report = await replay_trace(
        run_session, result["run_id"], service=KnowledgeService(run_session)
    )
    assert report["found"] is True
    assert report["retrieval_reproduced"] is True
    assert report["chain_intact"] is True
    assert report["verdict"] == "pass"


@pytest.mark.asyncio
async def test_replay_detects_tampered_steps(run_session: AsyncSession) -> None:
    """篡改步骤哈希/输出摘要 → 链完整性校验失败（verdict=mismatch）。"""
    await _seed_asset(run_session)
    service = KnowledgeService(run_session)
    recorder = RunTraceRecorder(kind="qa", question="打捞任务怎么生成？")
    await service.answer_question(
        KnowledgeQARequest(query="打捞任务怎么生成？", limit=5),
        llm_client=_StubLLM(),
        recorder=recorder,
    )
    await persist_trace(run_session, recorder, status="completed", channel="llm")

    trace = await load_trace(run_session, recorder.run_id)
    steps = list(trace.steps_json)
    # output_summary 是展示字段不在链上；直接改链上的 output_hash 模拟篡改
    steps[1]["output_hash"] = "0" * 64
    trace.steps_json = steps
    await run_session.flush()

    report = await replay_trace(run_session, recorder.run_id, service=service)
    assert report["chain_intact"] is False
    assert report["verdict"] == "mismatch"


@pytest.mark.asyncio
async def test_failed_run_recorded_and_replay_shows_failure(run_session: AsyncSession) -> None:
    """失败 run（模型通道故障）如实落库：status=failed、model 步骤 failed，
    回放显示失败而不伪装成功。"""
    await _seed_asset(run_session)
    service = KnowledgeService(run_session)
    recorder = RunTraceRecorder(kind="qa", question="巡查处置流程？")
    result = await service.answer_question(
        KnowledgeQARequest(query="巡查处置流程？", limit=5),
        llm_client=_BrokenLLM(),
        recorder=recorder,
    )
    assert result.channel == "degraded"
    await persist_trace(
        run_session,
        recorder,
        status="failed",
        channel=result.channel,
        model=result.model,
        answer=result.answer,
    )
    trace = await load_trace(run_session, recorder.run_id)
    assert trace.status == "failed"
    model_step = next(step for step in trace.steps_json if step["kind"] == "model")
    assert model_step["status"] == "failed"
    assert "connection refused" in (model_step["error"] or "")

    report = await replay_trace(run_session, recorder.run_id, service=service)
    assert report["status"] == "failed"
    assert report["chain_intact"] is True
    assert report["retrieval_reproduced"] is True
    assert report["model_recalled"] is False
    assert report["verdict"] == "pass"  # 链完整且确定性步骤复算一致；failed 状态如实呈现


@pytest.mark.asyncio
async def test_decision_step_appended_and_chain_updated(run_session: AsyncSession) -> None:
    """决策互链：append_decision_step 追加 decision 步骤并重算链根。"""
    await _seed_asset(run_session)
    service = KnowledgeService(run_session)
    recorder = RunTraceRecorder(kind="qa", question="巡查处置流程？")
    await service.answer_question(
        KnowledgeQARequest(query="巡查处置流程？", limit=5),
        llm_client=_StubLLM(),
        recorder=recorder,
    )
    await persist_trace(run_session, recorder, status="completed", channel="llm")
    before = (await load_trace(run_session, recorder.run_id)).chain_hash

    appended = await append_decision_step(
        run_session,
        recorder.run_id,
        decision_trace_id="dtr_test_001",
        question="巡查处置流程？",
        status="completed",
    )
    assert appended is True
    trace = await load_trace(run_session, recorder.run_id)
    kinds = [step["kind"] for step in trace.steps_json]
    assert kinds[-1] == "decision"
    assert trace.steps_json[-1]["refs"]["decision_trace_id"] == "dtr_test_001"
    assert trace.chain_hash != before

    report = await replay_trace(run_session, recorder.run_id, service=service)
    assert report["chain_intact"] is True


def test_recorder_hash_discipline() -> None:
    """单元：input 即刻定哈希且后续不可变；链随步骤单向推进。"""
    recorder = RunTraceRecorder(kind="search", question="测试问题")
    seq = recorder.start_step("retrieval", "knowledge.search", input={"query": "测试问题"})
    input_hash = recorder.steps[0].input_hash
    assert input_hash == sha256_of({"query": "测试问题"})
    chain_after_start = recorder.chain_hash  # start 不推进链（finish 才推进）
    recorder.finish_step(seq, output={"hits": 1})
    assert recorder.steps[0].input_hash == input_hash
    assert recorder.chain_hash != chain_after_start
    assert recorder.steps[0].output_hash == sha256_of({"hits": 1})
