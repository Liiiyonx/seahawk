"""知识域 LLM 通道：本体候选抽取主通道 + 生成式问答，规则与检索始终兜底。

默认不装配：未配齐 ``KNOWLEDGE_LLM_*`` 三要素（base_url / model / api_key）时
``build_knowledge_llm_client`` 返回 ``None``，抽取与问答走纯规则/纯检索路径，
行为与未引入本模块的历史版本完全一致。测试注入假 ``complete`` 可调用对象，
绝不访问网络。

诚实边界：本模块只负责通道机制（请求装配、schema 校验、合并、兜底、可观测）。
模型质量必须由配好真实端点后的评测脚本给出，规则通道的历史评测数字不因本模块
存在而改变。
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from app.core.config import settings
from app.services.knowledge import (
    DocumentCandidate,
    TermCandidate,
    _normalize_term,
    cooccurrence_relations,
    extract_term_candidates,
)

logger = logging.getLogger(__name__)

# 与 knowledge._RELATION_TYPE_NAMES 保持一致的关系类型词表（抽取与校验共用）。
RELATION_TYPES: frozenset[str] = frozenset(
    {
        "applies_to",
        "includes",
        "dispatches_to",
        "executes",
        "monitors",
        "uses",
        "associated_with",
        "co_occurs_with",
    }
)

# 与 _entity_type_for_asset 的映射保持一致；LLM 给出词表外的实体类型时回退 concept。
ENTITY_TYPES: frozenset[str] = frozenset(
    {"concept", "metric", "observation", "event", "measurement", "dataset"}
)

# 单次抽取送入模型的文档预算：超限文档截断，防止请求体失控。
PER_DOC_CHAR_BUDGET = 4000
TOTAL_CHAR_BUDGET = 12000

EXTRACTION_SYSTEM_PROMPT = (
    "你是县域海洋环境治理知识库的本体抽取组件。"
    "从给定的资产文档中抽取候选实体术语与候选关系，只输出一个 JSON 对象："
    '{"nodes": [{"term": "...", "entity_type": "concept|metric|observation|event|measurement|dataset",'
    ' "confidence": 0.0-1.0, "evidence_quote": "原文片段"}],'
    ' "relations": [{"source": "术语", "target": "术语",'
    ' "relation_type": "applies_to|includes|dispatches_to|executes|monitors|uses|associated_with|co_occurs_with",'
    ' "confidence": 0.0-1.0, "evidence_quote": "原文片段"}]}。'
    "要求：术语必须是文档中实际出现的领域词汇（如政策条款、设备、乡镇、垃圾类别、业务动作），"
    "不要输出通用词、代词或数字；关系两端必须是 nodes 中出现过的术语；"
    "evidence_quote 必须摘自原文；不要输出 markdown、注释或解释。"
)

QA_SYSTEM_PROMPT = (
    "你是海洋环境治理决策支持组件。只依据提供的检索证据回答问题，"
    "输出一个 JSON 对象："
    '{"answer": "结论性回答，每个关键论断后用 [c:编号] 标注所依据的证据",'
    ' "insufficient_evidence": true|false,'
    ' "cited": [依据的证据编号列表]}。'
    "要求：证据不足时必须置 insufficient_evidence 为 true 并说明缺口，"
    "禁止在无证据引用的前提下给出政策依据或处置动作；"
    "不要输出 markdown、注释或解释。"
)

CompleteFn = Callable[[dict[str, Any]], str]


class LLMChannelError(Exception):
    """LLM 通道任何环节失败时抛出；上层据此回退规则通道并记录原因。"""


@dataclass
class ExtractionOutcome:
    """一次候选抽取的通道结果：节点、合并后的关系与可观测信息。"""

    nodes: list[TermCandidate]
    channel: str  # "llm" | "rule"
    fallback_reason: str | None = None
    model: str | None = None
    llm_relation_specs: list[dict[str, Any]] = field(default_factory=list)
    method_by_canonical: dict[str, str] = field(default_factory=dict)
    confidence_by_canonical: dict[str, float] = field(default_factory=dict)
    entity_type_by_canonical: dict[str, str] = field(default_factory=dict)

    def method_for(self, canonical_name: str) -> str:
        return self.method_by_canonical.get(canonical_name, "rule")

    @property
    def used_llm(self) -> bool:
        return self.channel == "llm"


@dataclass
class QAOutcome:
    """一次生成式问答的通道结果。"""

    answer: str
    insufficient_evidence: bool
    cited_indexes: list[int]
    model: str | None
    fallback_reason: str | None = None
    channel: str = "llm"  # "llm" | "degraded"
    citation_audit: dict[str, Any] | None = None
    # 模型 JSON 里**声明**的引用编号（可与正文实际标注不一致，审计用）；
    # cited_indexes 对外主口径 = 正文合法 [c:n] 的有效引用集（2026-11-15 拆分）。
    model_declared_cited: list[int] | None = None


@dataclass
class EvidenceQAResult:
    """检索-生成问答的服务层结果：模型回答 + 检索证据原样返回。"""

    answer: str
    insufficient_evidence: bool
    mode: str
    ontology_version_id: str | None
    hits: list[Any]
    cited_indexes: list[int]
    model: str | None
    fallback_reason: str | None
    channel: str
    citation_audit: dict[str, Any] | None = None
    route_decision: dict[str, Any] | None = None
    model_declared_cited: list[int] | None = None
    # 政策时间旅行（R-KN-12）：本次问答的政策时点与门控提示（无时点时为 None）。
    as_of: Any | None = None
    as_of_notice: str | None = None


def build_knowledge_llm_client(
    *,
    system_prompt: str,
) -> tuple[Any | None, str | None]:
    """按 KNOWLEDGE_LLM_* 配置装配 OpenAI 兼容客户端。

    返回 ``(client, None)`` 或 ``(None, 缺失原因)``。未启用开关直接返回
    ``(None, None)``——这是正常路径（规则兜底），不是错误。
    """
    if not settings.knowledge_llm_enabled:
        return None, None
    missing = [
        name
        for name, value in (
            ("KNOWLEDGE_LLM_BASE_URL", settings.knowledge_llm_base_url),
            ("KNOWLEDGE_LLM_MODEL", settings.knowledge_llm_model),
        )
        if not str(value or "").strip()
    ]
    if missing:
        return None, f"缺少 {', '.join(missing)}"
    # 延迟导入：未启用时不应为本模块引入 agents 包的依赖链。
    from app.services.agents.model_adapter import OpenAICompatibleModelClient

    client = OpenAICompatibleModelClient(
        base_url=settings.knowledge_llm_base_url,
        model=settings.knowledge_llm_model,
        api_key=settings.knowledge_llm_api_key,
        timeout_ms=settings.knowledge_llm_timeout_ms,
        max_output_tokens=settings.knowledge_llm_max_output_tokens,
        system_prompt=system_prompt,
    )
    return client, None


def _strip_fences(text: str) -> str:
    cleaned = str(text or "").strip()
    fence = re.search(r"```(?:json)?\s*(.+?)\s*```", cleaned, re.DOTALL)
    if fence:
        return fence.group(1).strip()
    return cleaned


def _parse_llm_json(text: str) -> dict[str, Any]:
    try:
        payload = json.loads(_strip_fences(text))
    except (TypeError, ValueError) as exc:
        raise LLMChannelError(f"模型输出不是合法 JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise LLMChannelError(f"模型输出不是 JSON 对象: {type(payload).__name__}")
    return payload


def _clean_llm_term(raw: Any, *, min_term_length: int) -> str | None:
    if not isinstance(raw, str):
        return None
    term = _normalize_term(raw)
    if not (min_term_length <= len(term) <= 16):
        return None
    if term.isdigit():
        return None
    if not re.fullmatch(r"[\w\u4e00-\u9fff.]+", term):
        return None
    return term


def _confidence(raw: Any, default: float) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return min(0.95, max(0.05, value))


def _resolve_source_doc(
    documents: list[DocumentCandidate], evidence_quote: str, term: str
) -> DocumentCandidate:
    """优先按引文定位来源文档，其次按术语出现，最后取首篇。"""
    quote = " ".join(str(evidence_quote or "").split()).lower()
    if quote:
        for doc in documents:
            if quote in doc.text.lower() or quote in doc.title.lower():
                return doc
    for doc in documents:
        if term in doc.text.lower() or term in doc.title.lower():
            return doc
    return documents[0]


def _truncate_documents(documents: list[DocumentCandidate]) -> list[dict[str, Any]]:
    payload: list[dict[str, Any]] = []
    total = 0
    for doc in documents:
        if total >= TOTAL_CHAR_BUDGET:
            break
        text = doc.text or ""
        if len(text) > PER_DOC_CHAR_BUDGET:
            text = text[:PER_DOC_CHAR_BUDGET] + "…[截断]"
        total += len(text) + len(doc.title or "")
        payload.append(
            {
                "asset_id": doc.asset_id,
                "asset_version_id": doc.asset_version_id,
                "asset_type": doc.asset_type,
                "title": doc.title,
                "text": text,
            }
        )
    return payload


# ---------------------------------------------------------------------------
# 引用支持校验（确定性，不调用模型）：回答中的 [c:编号] 必须能被其引用的证据
# 支持，且证据原文要能回溯到资产版本。校验失败时自动降级为"不可作为依据"，
# 绝不放行无证据支撑的结论性论断。
# ---------------------------------------------------------------------------

CITATION_MARKER_RE = re.compile(r"\[c:(\d+)\]")

# 逐字支持：论断句在证据片段中的最短归一化连续公共串（字符数），且需覆盖论断
# 长度的一半以上；词面支持：论断的字符二元组被证据覆盖率下限（对整个 snippet
# 算 F1 会因 snippet 更长而系统性偏低，故只看论断侧覆盖率）；两者都达不到视为
# "未受支持"。
VERBATIM_MIN_RUN = 12
LEXICAL_SUPPORT_COVERAGE = 0.6
# 短于该长度的论断句无法可靠校验支持关系，单独记录、不进支持率分母。
MIN_CLAIM_LENGTH = 8

# 否定性论断线索：这类片段说的是"证据不包含什么"（拒答/划界的正常形态），
# 词面覆盖率对它无意义——单独归类记录，不进支持率分母，也不触发降级。
_NEGATION_CUE_RE = re.compile(
    r"未(提供|涉及|包含|提及|规定|给出|涵盖|见于|涉及)"
    r"|不(涉及|包含|适用|是|能|会|存在)"
    r"|并非|而非|无关|不足以|无法|没有(任何|记录|提到|证据)"
    r"|无(适用|相关|任何|记录|提到|证据|依据)|均不|均未"
)

# 归一化：去空白与中英文标点，仅保留可比较的字符。
_SUPPORT_STRIP_RE = re.compile(
    r"[\s。，、；：！？（）【】《》“”‘’「」.,;:!?()<>\"'`\-—…·/|*_+=～~]"
)


def _normalize_for_support(text: Any) -> str:
    return _SUPPORT_STRIP_RE.sub("", str(text or "")).lower()


def _strip_citation_markers(text: str) -> str:
    return CITATION_MARKER_RE.sub("", str(text or ""))


def _split_claims(answer: str) -> list[tuple[str, list[int]]]:
    """按 [c:编号] 标注把回答切分成"支撑片段"。

    模型常见粒度是一个句子里多个 [c:n] 分别支撑各自的子论断
    （"…汇总数据 [c:2]、流程要求 [c:1] 以及时间节点 [c:6]"），按句切分会把
    多个子论断混成一条、对任何单条证据的覆盖率都偏低。这里改为：标记前的
    文本片段由紧随其后的编号支撑；连续标记（[c:1][c:2]）共同支撑同一片段；
    标记前的空文本并入上一片段的支撑集合。
    """
    segments: list[list[Any]] = []  # [text, markers]
    pos = 0
    answer = str(answer or "")
    for match in CITATION_MARKER_RE.finditer(answer):
        text = answer[pos : match.start()]
        number = int(match.group(1))
        if segments and not text.strip():
            segments[-1][1].append(number)  # 连续/句首标记：并入上一片段
        elif text.strip():
            segments.append([text, [number]])
        else:  # 开头就是标记且无前文
            segments.append(["", [number]])
        pos = match.end()
    tail = answer[pos:]
    if tail.strip():
        # 最后一个标注之后的尾段：无引用文本也要进审计——肯定句视为未受
        # 支持(关键结论必须有证据编号),否定句按否定线索归类。
        segments.append([tail, []])
    return [(str(text), [int(m) for m in markers]) for text, markers in segments]


def _longest_common_run(a: str, b: str) -> int:
    """最长连续公共子串长度（字符级 DP，规模上限 240×420，防长句失控）。"""
    if not a or not b:
        return 0
    a, b = a[:240], b[:420]
    prev = [0] * (len(b) + 1)
    best = 0
    for ca in a:
        cur = [0] * (len(b) + 1)
        for j, cb in enumerate(b, 1):
            if ca == cb:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def _support_of_claim(claim_norm: str, ev_norm: str) -> tuple[str, float]:
    """单条论断对单条证据的支持判定：verbatim > lexical > unsupported。"""
    if not ev_norm or len(claim_norm) < MIN_CLAIM_LENGTH:
        return "unverifiable", 0.0
    run = _longest_common_run(claim_norm, ev_norm)
    if run >= VERBATIM_MIN_RUN and run * 2 >= len(claim_norm):
        return "verbatim", round(run / max(len(claim_norm), 1), 4)
    coverage = _claim_bigram_coverage(claim_norm, ev_norm)
    if coverage >= LEXICAL_SUPPORT_COVERAGE:
        return "lexical", round(coverage, 4)
    return "unsupported", round(coverage, 4)


def _claim_bigram_coverage(claim: str, evidence_text: str) -> float:
    """论断的字符二元组被证据覆盖率：越高说明证据越可能支撑该论断。"""
    if len(claim) > 1:
        claim_grams = {claim[i : i + 2] for i in range(len(claim) - 1)}
    elif claim:
        claim_grams = {claim}
    else:
        return 0.0
    if not evidence_text:
        return 0.0
    if len(evidence_text) > 1:
        evidence_grams = {
            evidence_text[i : i + 2] for i in range(len(evidence_text) - 1)
        }
    else:
        evidence_grams = {evidence_text}
    return len(claim_grams & evidence_grams) / len(claim_grams)


def audit_citation_support(
    answer: str,
    evidence: list[dict[str, Any]],
    cited_indexes: list[int],
) -> dict[str, Any]:
    """对回答中的 [c:编号] 引用做确定性支持校验。

    判定分级：verbatim（论断片段在证据中有足够长的逐字连续串）、lexical（论断
    字符二元组被证据覆盖率达 0.6）、unsupported（两者都达不到）、unreferenced
    （编号出现在 cited 列表但从未在回答正文中被引用）。支撑片段按 [c:编号]
    前的文本切分（句内多个标注各自支撑子论断），整体 status：

    - ``verified``：全部可校验论断都有支持，且文内标记与 cited 列表一致；
    - ``partial``：部分论断有支持，或标记/列表存在一致性缺口；
    - ``unsupported``：存在论断但全部无支持；
    - ``no_citations``：回答既无文内标记也无 cited 列表；
    - ``no_verifiable_claims``：有标记但论断句都太短无法校验。
    """
    evidence_by_index = {
        int(item.get("index")): item
        for item in evidence
        if isinstance(item, dict) and isinstance(item.get("index"), int)
    }
    claims = _split_claims(answer)
    used_in_text = sorted({m for _, markers in claims for m in markers})
    cited_set = sorted({int(v) for v in cited_indexes if isinstance(v, int)})

    # 逐论断判定：每条论断片段独立对它引用的每条证据打分，任一证据给出
    # verbatim/lexical 支持即视为有依据；entry 只做聚合展示，不替代论断级
    # 判定——多条论断共用一个引用编号时，编造的那条不得蹭到支持。
    # 否定性判定降到子句级：一个片段里"证据无法给出全国比例；2019年公报
    # 显示劣四类比例为11.7%"混排时，否定子句单独归类不计分，肯定数字子句
    # 照常进支持率分母——不因同段含否定线索而放走具体论断（2026-11-15 修）。
    verifiable_claims: list[dict[str, Any]] = []
    negative_claims: list[dict[str, Any]] = []
    claim_records: list[dict[str, Any]] = []
    for seg_text, markers in claims:
        sub_clauses = [
            c.strip()
            for c in re.split(r"(?<=[。；;！!?？])", _strip_citation_markers(seg_text))
            if c.strip()
        ] or [seg_text]
        for clause in sub_clauses:
            claim_norm = _normalize_for_support(clause)
            best_support, best_score = "unverifiable", 0.0
            is_negative = bool(_NEGATION_CUE_RE.search(clause))
            if not is_negative and len(claim_norm) >= MIN_CLAIM_LENGTH:
                for index in markers:
                    ev = evidence_by_index.get(index)
                    if not ev:
                        continue
                    verdict, score = _support_of_claim(
                        claim_norm, _normalize_for_support(ev.get("snippet"))
                    )
                    if verdict == "verbatim":
                        best_support, best_score = verdict, max(best_score, score)
                        break
                    if verdict == "lexical" and best_support != "verbatim":
                        best_support = "lexical"
                        best_score = max(best_score, score)
                    if verdict == "unsupported":
                        best_score = max(best_score, score)
                        if best_support == "unverifiable":
                            best_support = "unsupported"
            if is_negative:
                best_support = "negative_claim"
            record = {
                "claim": clause,
                "markers": markers,
                "support": best_support,
                "score": best_score,
            }
            claim_records.append(record)
            if len(claim_norm) >= MIN_CLAIM_LENGTH:
                if is_negative:
                    negative_claims.append({"claim": clause, "markers": markers})
                else:
                    verifiable_claims.append(
                        {
                            "claim": clause,
                            "markers": markers,
                            "supported": best_support in ("verbatim", "lexical"),
                        }
                    )

    entries: list[dict[str, Any]] = []
    rank = {
        "unverifiable": 0,
        "unreferenced": 0,
        "negative_claim": 0,
        "unsupported": 1,
        "lexical": 2,
        "verbatim": 3,
    }
    for index in sorted(set(used_in_text) | set(cited_set)):
        records_for_index = [
            rec for rec in claim_records if index in rec["markers"] and rec["claim"].strip()
        ]
        support: str | None = None
        score = 0.0
        for rec in records_for_index:
            if support is None or rank.get(rec["support"], 0) > rank.get(support, 0):
                support = rec["support"]
            score = max(score, rec["score"])
        if support is None:  # 编号在 cited 列表但从未在正文中被引用
            support = "unreferenced"
        entries.append(
            {
                "index": index,
                "referenced_in_text": index in used_in_text,
                "in_cited_list": index in cited_set,
                "claims": [rec["claim"] for rec in records_for_index],
                "support": support,
                "support_score": score,
            }
        )

    total = len(verifiable_claims)
    supported_n = sum(1 for item in verifiable_claims if item["supported"])
    ratio = round(supported_n / total, 4) if total else None
    missing_from_list = [i for i in used_in_text if i not in cited_set]
    phantom_in_list = [i for i in cited_set if i not in used_in_text]
    if not used_in_text and not cited_set:
        status = "no_citations"
    elif not total:
        status = "no_verifiable_claims"
    elif supported_n == 0:
        status = "unsupported"
    elif supported_n < total or missing_from_list or phantom_in_list:
        status = "partial"
    else:
        status = "verified"

    downgraded = status == "unsupported"
    downgrade_reason = None
    if status == "unsupported":
        downgrade_reason = f"引用支持校验未通过：{total} 条关键论断均无对应证据支持"
    elif status == "no_citations":
        # 只是提示：模型如实拒答（insufficient_evidence=true）或证据为空时，
        # 无引用是正常形态，不算违规——是否降级由问答层结合语义决定。
        downgrade_reason = "回答未标注任何 [c:编号] 证据引用"

    return {
        "status": status,
        "support_ratio": ratio,
        "verifiable_claims": total,
        "supported_claims": supported_n,
        "negative_claims": len(negative_claims),
        "negative_claim_samples": [item["claim"][:80] for item in negative_claims[:3]],
        "verifiable_claim_samples": [
            {"claim": item["claim"][:80], "supported": item["supported"]}
            for item in verifiable_claims[:6]
        ],
        "entries": entries,
        "consistency": {
            "markers_missing_from_cited_list": missing_from_list,
            "cited_but_unreferenced": phantom_in_list,
        },
        "downgraded": downgraded,
        "downgrade_reason": downgrade_reason,
    }


def build_evidence_payload(search_payload: dict[str, Any]) -> list[dict[str, Any]]:
    """把检索结果装配成模型可见的证据列表（服务层与问答共用，保证口径一致）。"""
    evidence: list[dict[str, Any]] = []
    for index, hit in enumerate(search_payload.get("results") or [], start=1):
        entry = {
            "index": index,
            "title": hit.get("title"),
            "asset_version_id": hit.get("asset_version_id"),
            "hop_count": hit.get("hop_count", 0),
            "snippet": (hit.get("snippet") or "")[:400],
            "citations": hit.get("citations") or [],
        }
        # 时效标注（R-KN-12）：有则透传，模型据此把论断落到当时有效的版本。
        validity = hit.get("validity")
        if validity:
            entry["validity"] = validity
        evidence.append(entry)
    return evidence


def verify_evidence_traceability(
    evidence: list[dict[str, Any]],
    text_by_version: dict[str, str],
    cited_indexes: list[int] | None = None,
) -> dict[str, Any]:
    """逐字回溯：证据片段能否在对应资产版本文本中原样找到。

    双口径（2026-11-15 拆分）：
    - ``all_evidence_traceability``：模型看到的全部证据片段的回溯情况；
    - ``cited_evidence_traceability``：**回答实际引用**（cited_indexes）的
      证据片段回溯情况——这才是"答案引用链可追溯"的对外主指标，避免把
      "8 条都能回溯"夸大成"3 条引用形成完整闭环"。

    服务层负责取全文（标题 + content_text，缺失时 content_json 序列化兜底，
    与检索打分时看到的文档口径一致）；本函数只做确定性比对。回溯失败不阻断
    回答，只如实记录。
    """
    cited_set = {int(v) for v in (cited_indexes or []) if isinstance(v, int)}

    def _check(items: list[dict[str, Any]]) -> dict[str, Any]:
        checks: list[dict[str, Any]] = []
        for item in items:
            version_id = str(item.get("asset_version_id") or "")
            snippet = _normalize_for_support(item.get("snippet"))
            asset_text = _normalize_for_support(text_by_version.get(version_id))
            found = bool(snippet) and bool(asset_text) and snippet in asset_text
            checks.append(
                {
                    "index": item.get("index"),
                    "asset_version_id": version_id,
                    "verbatim_in_asset_version": found,
                }
            )
        total = len(checks)
        found_n = sum(1 for item in checks if item["verbatim_in_asset_version"])
        return {
            "total": total,
            "verbatim_found": found_n,
            "ratio": round(found_n / total, 4) if total else None,
            "checks": checks,
        }

    cited_items = [
        item for item in evidence if item.get("index") in cited_set
    ] if cited_set else []
    result = {
        "all_evidence_traceability": _check(evidence),
        "cited_evidence_traceability": _check(cited_items),
    }
    result["note"] = (
        "对外主指标为 cited_evidence_traceability(回答实际引用的证据的回溯率);"
        "all_evidence_traceability 仅描述模型可见证据整体质量"
    )
    return result


def llm_extract_candidates(
    documents: list[DocumentCandidate],
    *,
    complete: CompleteFn,
    max_nodes: int,
    min_term_length: int,
) -> tuple[list[TermCandidate], list[dict[str, Any]], dict[str, str]]:
    """调用模型抽取候选节点与关系，严格校验后返回。

    任何结构性失败抛 ``LLMChannelError``；部分非法条目静默丢弃。
    返回 ``(节点, 关系 spec, 实体类型映射)``；关系 spec 与
    ``cooccurrence_relations`` 同形，另带 ``extraction_method`` 与
    预计算的 ``confidence``。
    """
    if not documents:
        raise LLMChannelError("没有可抽取的文档")
    payload = {
        "task": "ontology_candidate_extraction",
        "relation_types": sorted(RELATION_TYPES),
        "documents": _truncate_documents(documents),
    }
    try:
        raw = complete(payload)
    except Exception as exc:  # 传输层任何异常都归一为通道失败
        raise LLMChannelError(f"模型调用失败: {exc}") from exc
    parsed = _parse_llm_json(raw)

    doc_by_version = {doc.asset_version_id: doc for doc in documents}
    nodes: list[TermCandidate] = []
    node_confidence: dict[str, float] = {}
    node_entity_type: dict[str, str] = {}
    seen: set[str] = set()
    for item in parsed.get("nodes") or []:
        if not isinstance(item, dict) or len(nodes) >= max_nodes:
            continue
        term = _clean_llm_term(item.get("term"), min_term_length=min_term_length)
        if term is None or term in seen:
            continue
        source_doc = _resolve_source_doc(
            documents, str(item.get("evidence_quote") or ""), term
        )
        confidence = _confidence(item.get("confidence"), default=0.75)
        entity_type = str(item.get("entity_type") or "").strip()
        nodes.append(
            TermCandidate(
                term=term,
                canonical_name=term,
                score=round(confidence * 100, 4),
                source_asset_id=source_doc.asset_id,
                source_version_id=source_doc.asset_version_id,
            )
        )
        seen.add(term)
        node_confidence[term] = confidence
        if entity_type in ENTITY_TYPES:
            node_entity_type[term] = entity_type
    if not nodes:
        raise LLMChannelError("模型未返回任何合法候选术语")

    candidate_by_key = {node.canonical_name: node for node in nodes}
    relations: list[dict[str, Any]] = []
    relation_keys: set[tuple[str, str, str]] = set()
    for item in parsed.get("relations") or []:
        if not isinstance(item, dict):
            continue
        source_key = _clean_llm_term(item.get("source"), min_term_length=min_term_length)
        target_key = _clean_llm_term(item.get("target"), min_term_length=min_term_length)
        relation_type = str(item.get("relation_type") or "").strip()
        if source_key not in candidate_by_key or target_key not in candidate_by_key:
            continue
        if relation_type not in RELATION_TYPES:
            continue
        forward = (source_key, target_key, relation_type)
        reverse = (target_key, source_key, relation_type)
        if forward in relation_keys or reverse in relation_keys:
            continue
        quote = str(item.get("evidence_quote") or "").strip()
        source_doc = doc_by_version.get(
            candidate_by_key[source_key].source_version_id
        ) or documents[0]
        citation = " ".join(quote.split())[:320] or (
            f"{source_key} 与 {target_key} 在资产 {source_doc.asset_id} 中被联合抽取"
        )
        relation_keys.add(forward)
        relations.append(
            {
                "source": candidate_by_key[source_key],
                "target": candidate_by_key[target_key],
                "relation_type": relation_type,
                "count": 1,
                "score": round(_confidence(item.get("confidence"), default=0.75), 4),
                "distance": 0,
                "confidence": _confidence(item.get("confidence"), default=0.75),
                "extraction_method": "llm",
                "evidence": [
                    {
                        "asset_id": source_doc.asset_id,
                        "asset_version_id": source_doc.asset_version_id,
                        "citation": citation,
                    }
                ],
            }
        )
    return nodes, relations, node_entity_type


def extract_candidates(
    documents: list[DocumentCandidate],
    *,
    max_nodes: int,
    min_term_length: int,
    client: Any | None = None,
) -> ExtractionOutcome:
    """抽取编排：LLM 主通道 + 规则兜底合并。

    - ``client is None`` → 纯规则（与历史行为逐位一致）。
    - LLM 成功 → LLM 候选在前，规则候选按 canonical 去重后补位到 ``max_nodes``。
    - LLM 失败 → 整体回退规则通道并记录 ``fallback_reason``。
    """
    rule_nodes = extract_term_candidates(
        documents, max_nodes=max_nodes, min_term_length=min_term_length
    )
    if client is None:
        return ExtractionOutcome(
            nodes=rule_nodes,
            channel="rule",
            method_by_canonical={node.canonical_name: "rule" for node in rule_nodes},
        )

    model_name = getattr(client, "model", None)
    try:
        llm_nodes, llm_relations, llm_entity_types = llm_extract_candidates(
            documents,
            complete=client.complete,
            max_nodes=max_nodes,
            min_term_length=min_term_length,
        )
    except LLMChannelError as exc:
        logger.warning("[Knowledge] LLM 抽取通道失败，回退规则通道: %s", exc)
        return ExtractionOutcome(
            nodes=rule_nodes,
            channel="rule",
            fallback_reason=str(exc),
            model=model_name,
            method_by_canonical={node.canonical_name: "rule" for node in rule_nodes},
        )

    merged: list[TermCandidate] = list(llm_nodes)
    method: dict[str, str] = {node.canonical_name: "llm" for node in llm_nodes}
    confidence: dict[str, float] = {
        node.canonical_name: min(0.95, max(0.05, node.score / 100)) for node in llm_nodes
    }
    for node in rule_nodes:
        if len(merged) >= max_nodes:
            break
        if node.canonical_name in method:
            continue
        merged.append(node)
        method[node.canonical_name] = "rule"
    return ExtractionOutcome(
        nodes=merged,
        channel="llm",
        model=model_name,
        llm_relation_specs=llm_relations,
        method_by_canonical=method,
        confidence_by_canonical=confidence,
        entity_type_by_canonical=llm_entity_types,
    )


def merge_relation_specs(
    llm_specs: list[dict[str, Any]],
    rule_specs: list[dict[str, Any]],
    *,
    limit: int,
    valid_keys: set[str],
) -> list[dict[str, Any]]:
    """关系合并：LLM 关系在前，规则关系补位；双向前缀去重并过滤悬挂引用。"""
    merged: list[dict[str, Any]] = []
    keys: set[tuple[str, str, str]] = set()

    def _push(spec: dict[str, Any], method: str) -> None:
        if len(merged) >= limit:
            return
        source_key = spec["source"].canonical_name
        target_key = spec["target"].canonical_name
        if source_key not in valid_keys or target_key not in valid_keys:
            return
        forward = (source_key, target_key, spec["relation_type"])
        reverse = (target_key, source_key, spec["relation_type"])
        if forward in keys or reverse in keys:
            return
        keys.add(forward)
        enriched = dict(spec)
        enriched["extraction_method"] = method
        merged.append(enriched)

    for spec in llm_specs:
        _push(spec, "llm")
    for spec in rule_specs:
        _push(spec, "rule")
    return merged


async def answer_question_with_evidence(
    *,
    complete: CompleteFn,
    question: str,
    search_payload: dict[str, Any],
) -> QAOutcome:
    """检索-生成问答：把检索证据交给模型，产出带 [c:编号] 引用的回答。

    模型只允许依据证据作答；解析失败或回答为空时抛 ``LLMChannelError``，
    由调用方决定降级输出（附原始检索证据，不伪装成模型结论）。
    回答产出后追加确定性引用支持校验：关键论断的 [c:编号] 引用必须能被证据
    支持，全部无支持或全无引用时自动降级为拒答（诚实边界，不伪装成模型判断）。
    """
    evidence = build_evidence_payload(search_payload)
    payload = {
        "task": "evidence_grounding_qa",
        "search_mode": search_payload.get("mode"),
        "question": question,
        "evidence": evidence,
    }
    # 政策时间旅行（R-KN-12）：指定 as_of 时向模型声明时点框架——证据按"该时点
    # 有效版本"选出，政策类回答必须落到当时有效的版本，而不是现行版本。
    as_of_context = search_payload.get("as_of_context")
    if as_of_context:
        payload["as_of_context"] = as_of_context
    try:
        raw = complete(payload)
    except Exception as exc:
        raise LLMChannelError(f"模型调用失败: {exc}") from exc
    parsed = _parse_llm_json(raw)
    answer = str(parsed.get("answer") or "").strip()
    if not answer:
        raise LLMChannelError("模型未返回有效回答")
    # 双口径引用（2026-11-15 拆分）：
    # - model_declared：模型 JSON ``cited`` 字段的**声明**（仅审计，不参与回溯）；
    # - effective（对外 cited_indexes）：**回答正文实际标注**的合法 [c:n] 集合。
    #   正文标记才是"答案实际引用"——模型声明缺失/虚报时不得把引用率清零，
    #   也不得让声明虚报蹭到正文没有的引用。两者差异写进 audit 供审计对照。
    cited_raw = parsed.get("cited") or []
    model_declared: list[int] = []
    if isinstance(cited_raw, list):
        for value in cited_raw:
            try:
                index = int(value)
            except (TypeError, ValueError):
                continue
            if index not in model_declared:
                model_declared.append(index)
    declared_valid = [i for i in model_declared if 1 <= i <= len(evidence)]
    effective: set[int] = set()
    for _, markers in _split_claims(answer):
        for marker in markers:
            if 1 <= marker <= len(evidence):
                effective.add(marker)
    cited = sorted(effective)
    audit = audit_citation_support(answer, evidence, cited)
    audit["model_declared_cited"] = model_declared
    audit["effective_cited"] = cited
    audit["declared_vs_effective"] = {
        "declared_only": sorted(set(declared_valid) - effective),
        "effective_only": sorted(effective - set(declared_valid)),
        "declared_out_of_range": [i for i in model_declared if i not in declared_valid],
        "note": "对外主口径为 effective_cited（正文合法 [c:n]）；model_declared 仅审计对照",
    }
    insufficient = bool(parsed.get("insufficient_evidence"))
    # 自动降级策略：编造论断（unsupported）一律拒答；无引用的"结论性"回答
    # （no_citations 且模型自称证据充足且证据确实存在）降级为拒答。
    # 模型如实拒答或检索证据为空时，无引用是诚实行为，不追加校验注释。
    apply_downgrade = audit["status"] == "unsupported" or (
        audit["status"] == "no_citations" and evidence and not insufficient
    )
    if apply_downgrade:
        reason = audit["downgrade_reason"] or "回答未标注证据引用"
        answer = (
            answer[:8000] + f"\n[引用支持校验] {reason}，本回答不可作为政策依据。"
        )
        insufficient = True
        audit["downgraded"] = True
        audit["downgrade_applied"] = True
    return QAOutcome(
        answer=answer,
        insufficient_evidence=insufficient,
        cited_indexes=cited,
        model=getattr(complete, "__self__", None) and getattr(complete.__self__, "model", None),
        citation_audit=audit,
        model_declared_cited=model_declared,
    )
