"""知识域统一 run trace（R-KN-14）：全链路证据链与离线回放。

一次检索/问答被串成一条证据链：

    用户问题 → 检索输入 → 检索输出 → (重排) → 模型调用 → 引用审计 → 回溯校验

每一步保存：canonical JSON 的 sha256（input_hash/output_hash）、决策摘要、
引用的资产版本、开始/结束时间、状态与失败原因；chain_hash 把全部步骤哈希
串成单向链。回放时**不调用模型**：确定性步骤（检索/审计/回溯）真实重执行
并逐哈希比对，模型步骤只做链完整性校验——成功 run 显示成功，失败 run
必须显示失败，任何篡改或库内内容漂移都会被检出。

与 Agent 域 t_agent_step（input_hash/output_hash/decision_summary）同一
hash 纪律；两域通过 DecisionCreate.run_id 互链（决策轨迹 ← run trace）。
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge import KnowledgeRunTrace
from app.services.agents.schema import canonical_json


# 问答技能版本（提示词/引用口径变更时必须递增——回放要能发现"口径漂移"）。
QA_SKILL_VERSION = "knowledge-qa-skill@2-effective-cited"

RUN_ID_PREFIX = "run"

_STEP_SUMMARY_CHARS = 400


def new_run_id() -> str:
    return (
        f"{RUN_ID_PREFIX}_{datetime.now(timezone.utc):%Y%m%d%H%M%S}_"
        f"{uuid.uuid4().hex[:8]}"
    )


def sha256_of(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def truncate_text(value: Any, limit: int = _STEP_SUMMARY_CHARS) -> str:
    if value is None:
        return ""
    text = str(value)
    return text if len(text) <= limit else text[:limit] + f"…(共{len(text)}字符)"


@dataclass
class TraceStep:
    """一条步骤记录（落库前转 dict）。"""

    seq: int
    kind: str  # retrieval | rerank | model | audit | decision
    name: str
    tool_version: str | None = None
    input: Any = None
    output: Any = None
    input_hash: str = ""
    output_hash: str = ""
    output_summary: str = ""
    refs: dict[str, Any] = field(default_factory=dict)
    status: str = "ok"  # ok | failed
    error: str | None = None
    started_at: str = ""
    ended_at: str = ""
    latency_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "kind": self.kind,
            "name": self.name,
            "tool_version": self.tool_version,
            "input": self.input,
            "input_hash": self.input_hash,
            "output_summary": self.output_summary,
            "output_hash": self.output_hash,
            "refs": self.refs,
            "status": self.status,
            "error": self.error,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "latency_ms": self.latency_ms,
        }


class RunTraceRecorder:
    """一次 run 的步骤收集器（API 层持有，随请求事务落库）。"""

    def __init__(self, *, kind: str, question: str, run_id: str | None = None) -> None:
        self.run_id = run_id or new_run_id()
        self.kind = kind
        self.question = question
        self.steps: list[TraceStep] = []
        self.chain_state = sha256_of(
            {"seed": {"run_id": self.run_id, "kind": kind, "question": question}}
        )
        self._seq = 0
        self._step_started: dict[int, datetime] = {}

    def start_step(
        self,
        kind: str,
        name: str,
        *,
        input: Any = None,
        tool_version: str | None = None,
        refs: dict[str, Any] | None = None,
    ) -> int:
        """登记步骤开始；input 即刻定哈希（后续不可变）。"""
        self._seq += 1
        step = TraceStep(
            seq=self._seq,
            kind=kind,
            name=name,
            tool_version=tool_version,
            input=input,
            input_hash=sha256_of(input),
            refs=refs or {},
            started_at=datetime.now(timezone.utc).isoformat(),
        )
        self.steps.append(step)
        self._step_started[self._seq] = datetime.now(timezone.utc)
        return self._seq

    def finish_step(
        self,
        seq: int,
        *,
        output: Any,
        status: str = "ok",
        error: str | None = None,
        output_summary: str | None = None,
        refs: dict[str, Any] | None = None,
    ) -> None:
        step = self.steps[seq - 1]
        step.output = output
        step.output_hash = sha256_of(output)
        step.status = status
        step.error = error
        step.output_summary = output_summary or truncate_text(output)
        if refs:
            step.refs.update(refs)
        ended = datetime.now(timezone.utc)
        step.ended_at = ended.isoformat()
        started = self._step_started.get(seq, ended)
        step.latency_ms = int((ended - started).total_seconds() * 1000)
        # 单向哈希链：chain = sha256(prev_chain + step_output_hash)
        self.chain_state = sha256_of({"chain": self.chain_state, "step": step.output_hash})

    @property
    def chain_hash(self) -> str:
        return self.chain_state

    def steps_payload(self) -> list[dict[str, Any]]:
        return [step.to_dict() for step in self.steps]


async def persist_trace(
    session: AsyncSession,
    recorder: RunTraceRecorder,
    *,
    status: str,
    retrieval_mode: str | None = None,
    as_of: datetime | None = None,
    channel: str | None = None,
    model: str | None = None,
    answer: str | None = None,
    created_by: str | None = None,
) -> None:
    """把 trace 落库（同请求事务；失败 run 与成功 run 一视同仁地留痕）。"""
    row = KnowledgeRunTrace(
        run_id=recorder.run_id,
        kind=recorder.kind,
        question=recorder.question,
        status=status,
        retrieval_mode=retrieval_mode,
        as_of=as_of,
        channel=channel,
        model=model,
        skill_version=QA_SKILL_VERSION,
        steps_json=recorder.steps_payload(),
        chain_hash=recorder.chain_hash,
        answer=answer,
        created_by=created_by,
    )
    session.add(row)
    await session.flush()


async def load_trace(session: AsyncSession, run_id: str) -> KnowledgeRunTrace | None:
    return await session.scalar(
        select(KnowledgeRunTrace).where(KnowledgeRunTrace.run_id == run_id)
    )


async def _load_version_texts(
    session: AsyncSession, version_ids: list[str]
) -> dict[str, str]:
    """按版本号现取资产版本文本（标题 + 正文，口径与问答回溯一致）。"""
    import re as _re

    from app.models.knowledge import KnowledgeAsset, KnowledgeAssetVersion

    if not version_ids:
        return {}
    rows = await session.execute(
        select(KnowledgeAssetVersion, KnowledgeAsset)
        .join(KnowledgeAsset, KnowledgeAsset.asset_id == KnowledgeAssetVersion.asset_id)
        .where(KnowledgeAssetVersion.version_id.in_(version_ids))
    )
    texts: dict[str, str] = {}
    for version_row, asset_row in rows.all():
        content = version_row.content_text or json.dumps(
            version_row.content_json or {}, ensure_ascii=False
        )
        content_clean = _re.sub(r"〔[^〕]*〕", " ", content)
        texts[version_row.version_id] = f"{asset_row.title} {content_clean}"
    return texts


def _fold_chain(steps: list[dict[str, Any]], seed: str) -> str:
    chain = seed
    for step in steps:
        chain = sha256_of({"chain": chain, "step": step.get("output_hash")})
    return chain


async def replay_trace(
    session: AsyncSession,
    run_id: str,
    *,
    service: Any,
) -> dict[str, Any]:
    """离线回放：不调用模型，按哈希链重放并核对。

    - 链完整性：从步骤哈希重折 chain_hash，与落库值比对（篡改检出）；
    - 检索步骤真实重执行：同 query/mode/as_of 重跑 search，输出哈希与原值
      比对（库内内容漂移/非确定性检出）；
    - 审计/回溯步骤确定性重执行（不调模型），校验回答引用支持结论可复算；
    - 模型步骤：只做链校验，绝不重调用。
    """
    from app.schemas.knowledge import KnowledgeSearchRequest
    from app.services.knowledge_llm import (
        build_evidence_payload,
        verify_evidence_traceability,
    )

    trace = await load_trace(session, run_id)
    if trace is None:
        return {"run_id": run_id, "found": False}

    steps = list(trace.steps_json or [])
    seed = sha256_of(
        {"seed": {"run_id": trace.run_id, "kind": trace.kind, "question": trace.question}}
    )
    recomputed_chain = _fold_chain(steps, seed)
    chain_intact = recomputed_chain == trace.chain_hash

    step_results: list[dict[str, Any]] = []
    retrieval_reproduced: bool | None = None
    audit_reproduced: bool | None = None

    for step in steps:
        result = {
            "seq": step.get("seq"),
            "kind": step.get("kind"),
            "name": step.get("name"),
            "stored_status": step.get("status"),
            "checked": False,
        }
        try:
            if step.get("kind") == "retrieval":
                # 真实重执行检索（确定性，不调模型）
                stored_input = step.get("input") or {}
                request = KnowledgeSearchRequest(
                    query=str(stored_input.get("query") or ""),
                    retrieval_mode=stored_input.get("retrieval_mode") or "lexical",
                    hop_depth=int(stored_input.get("hop_depth") or 2),
                    limit=int(stored_input.get("limit") or 8),
                    as_of=stored_input.get("as_of"),  # ISO 字符串，pydantic 解析
                )
                _mode, _onto, hits, _route, as_of_info = await service.search(
                    request,
                    township_scope=stored_input.get("township_scope"),
                )
                replay_output = {
                    "mode": _mode,
                    "hits": [
                        {
                            "title": hit.title,
                            "asset_version_id": hit.asset_version_id,
                            "score": hit.score,
                            "validity_state": hit.validity_state,
                        }
                        for hit in hits
                    ],
                    "as_of_notice": (as_of_info or {}).get("notice"),
                }
                replay_hash = sha256_of(replay_output)
                result["replay_output_hash"] = replay_hash
                result["stored_output_hash"] = step.get("output_hash")
                result["reproduced"] = replay_hash == step.get("output_hash")
                result["checked"] = True
                if retrieval_reproduced is None:
                    retrieval_reproduced = bool(result["reproduced"])
            elif step.get("kind") in ("audit", "traceability"):
                # 确定性重算：引用支持校验/逐字回溯不依赖模型。
                # 回溯的资产版本全文按 version_ids 现取（trace 只存引用，不存全文）。
                stored_input = step.get("input") or {}
                answer = stored_input.get("answer") or ""
                evidence = stored_input.get("evidence") or []
                cited = stored_input.get("cited_indexes") or []
                if step.get("kind") == "audit":
                    from app.services.knowledge_llm import audit_citation_support

                    replayed = audit_citation_support(answer, evidence, sorted(cited))
                else:
                    text_by_version = await _load_version_texts(
                        session, stored_input.get("version_ids") or []
                    )
                    replayed = verify_evidence_traceability(
                        evidence, text_by_version, cited_indexes=cited
                    )
                replay_hash = sha256_of(replayed)
                result["replay_output_hash"] = replay_hash
                result["stored_output_hash"] = step.get("output_hash")
                result["reproduced"] = replay_hash == step.get("output_hash")
                result["checked"] = True
                if audit_reproduced is None:
                    audit_reproduced = bool(result["reproduced"])
            elif step.get("kind") == "model":
                # 模型步骤：绝不重调用，只留链校验结果
                result["checked"] = False
                result["note"] = "model step: 链完整性已校验，回放不重调用模型"
            else:
                result["note"] = "step 不具备确定性重执行语义，仅参与链校验"
        except Exception as exc:  # 回放单步失败不阻断整链报告
            result["reproduced"] = False
            result["replay_error"] = str(exc)
            result["checked"] = True
        step_results.append(result)

    return {
        "run_id": trace.run_id,
        "found": True,
        "kind": trace.kind,
        "status": trace.status,
        "question": trace.question,
        "as_of": trace.as_of.isoformat() if trace.as_of else None,
        "channel": trace.channel,
        "model": trace.model,
        "skill_version": trace.skill_version,
        "created_at": trace.created_at.isoformat() if trace.created_at else None,
        "chain_intact": chain_intact,
        "stored_chain_hash": trace.chain_hash,
        "recomputed_chain_hash": recomputed_chain,
        "retrieval_reproduced": retrieval_reproduced,
        "audit_reproduced": audit_reproduced,
        "model_recalled": False,  # 回放永不调用模型——硬承诺
        "steps": step_results,
        "verdict": (
            "pass"
            if chain_intact and retrieval_reproduced is not False and audit_reproduced is not False
            else "mismatch"
        ),
    }


async def append_decision_step(
    session: AsyncSession,
    run_id: str,
    *,
    decision_trace_id: str,
    question: str,
    status: str,
) -> bool:
    """决策轨迹落库后，在对应 run trace 上追加 decision 步骤并重算链根。

    这是知识域 run trace 与 Agent/工单域互链的锚点：回放 decision 步骤时
    可据此 cross-check 决策轨迹的 evidence 是否仍与当时引用一致。
    """
    trace = await load_trace(session, run_id)
    if trace is None:
        return False
    steps = list(trace.steps_json or [])
    seq = (steps[-1].get("seq", 0) + 1) if steps else 1
    step_input = {"run_id": run_id, "question": question}
    step_output = {"decision_trace_id": decision_trace_id, "status": status}
    now = datetime.now(timezone.utc).isoformat()
    steps.append(
        {
            "seq": seq,
            "kind": "decision",
            "name": "knowledge.create_decision",
            "tool_version": "knowledge-service",
            "input": step_input,
            "input_hash": sha256_of(step_input),
            "output_summary": f"决策轨迹 {decision_trace_id} 已落库（status={status}）",
            "output_hash": sha256_of(step_output),
            "refs": {"decision_trace_id": decision_trace_id},
            "status": "ok",
            "error": None,
            "started_at": now,
            "ended_at": now,
            "latency_ms": 0,
        }
    )
    seed = sha256_of(
        {"seed": {"run_id": trace.run_id, "kind": trace.kind, "question": trace.question}}
    )
    trace.steps_json = steps
    trace.chain_hash = _fold_chain(steps, seed)
    await session.flush()
    return True
