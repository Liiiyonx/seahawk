"""Knowledge asset, ontology, multi-hop retrieval, and evidence services.

This module deliberately uses deterministic extraction and graph traversal.
It does not pretend that a lexical extractor is a trained domain model.  The
output is marked as ``proposed`` and cannot be published until a human reviewer
approves or rejects it.  An external model can replace the extraction methods
later without changing the API or evidence contracts.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Iterable

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException, ErrorCode
from app.models.knowledge import (
    DecisionEvidence,
    DecisionTrace,
    DecisionTraceStatus,
    KnowledgeAsset,
    KnowledgeAssetStatus,
    KnowledgeAssetType,
    KnowledgeAssetVersion,
    KnowledgeVersionStatus,
    OntologyNode,
    OntologyRelation,
    OntologyReviewStatus,
    OntologyVersion,
    OntologyVersionStatus,
)
from app.schemas.knowledge import (
    DecisionCreate,
    DecisionEvidenceIn,
    KnowledgeAssetCreate,
    KnowledgeAssetVersionCreate,
    KnowledgeQARequest,
    KnowledgeSearchRequest,
    OntologyExtractRequest,
    OntologyVersionCreate,
)


ASSET_NOT_FOUND = 7001
ASSET_VERSION_NOT_FOUND = 7002
ONTOLOGY_VERSION_NOT_FOUND = 7003
ONTOLOGY_NODE_NOT_FOUND = 7004
ONTOLOGY_RELATION_NOT_FOUND = 7005
ONTOLOGY_REVIEW_INVALID = 7006
ONTOLOGY_NOT_PUBLISHABLE = 7007
DECISION_TRACE_NOT_FOUND = 7008
KNOWLEDGE_CONFLICT = 7009
KNOWLEDGE_INPUT_INVALID = 7010
KNOWLEDGE_QA_NOT_CONFIGURED = 7011


_TERM_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.\-]{1,63}|[\u4e00-\u9fff]{2,32}")
_CHINESE_RE = re.compile(r"^[\u4e00-\u9fff]+$")
# 混合块（如“2023年连江县…”）中的连续中文段：数字/字母附着会绕过纯中文分支，
# 不补 n-gram 会导致带年份/数字的真实问句 0 召回。
_CHINESE_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
_SPLIT_RE = re.compile(r"[，。；：、,!?！？;:\s/\\|()（）\[\]【】<>《》“”\"'`]+")
_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "where",
    "policy", "data", "document", "system", "platform", "result",
    "关于", "以及", "进行", "相关", "问题", "情况", "工作", "管理", "一个",
    "我们", "他们", "可以", "需要", "通过", "根据", "对于", "其中", "进行",
    "数据", "文档", "系统", "平台", "结果", "信息", "内容", "方法",
}

_GENERIC_CANDIDATES = _STOPWORDS | {
    "意见", "征求", "征求意见", "征求意见稿", "通知", "公告", "公开", "标准",
    "环境", "海洋", "生态环境", "国家", "技术", "规范", "方案", "工作", "治理",
    "管理", "反馈", "联系人", "邮箱", "电话", "地址", "邮编", "附件", "单位",
    "名单", "编制说明", "要求", "单位名称", "公众", "网站", "发布", "实施",
    "查询", "登录", "办理", "承担", "负责", "申请", "审批", "许可", "设备",
    "垃圾",
    "监测", "处置", "执行", "回传", "照片", "数据", "编号", "时间", "结果",
    "事项", "工作", "相关", "有关", "进行", "情况", "问题", "内容", "方式",
}

# Seed heads are extraction hints, not gold labels.  They give the
# deterministic baseline a bounded place to expand a candidate phrase and
# avoid the all-n-gram explosion that produced fragments such as
# ``价规范`` and ``镇海漂垃圾``.
_CANDIDATE_HEADS = (
    "监督管理", "许可证", "摄像头", "机器人", "机械臂", "回收队伍",
    "在线监控", "政务服务", "行政许可", "海域", "监管部门",
    "红树林", "水质", "生态修复", "潮沟",
    "渔网", "网绳", "泡沫", "塑料", "垃圾", "废料", "疏浚物", "材料",
    "惰性无机地质材料",
    "台账", "回执", "闭环", "派单", "拾取", "研判", "复核", "缠绕",
    "称重", "风险", "规范", "导则", "指南", "法典", "许可证", "标准",
    "方案", "细则", "规则", "办法", "平台", "系统", "设备", "队伍",
    "镇", "县", "区", "乡", "村", "部", "厅", "司", "局", "物", "法",
)

_ADMIN_SUFFIXES = ("镇", "县", "区", "乡", "村")
_PROTECTED_HEADS = {
    "红树林", "水质", "潮沟", "海漂垃圾", "打捞机器人", "机械臂",
    "泡沫", "塑料", "渔网", "派单", "拾取",
    "惰性无机地质材料",
}
_ACTION_HEADS = (
    "值班", "研判", "复核", "派单", "拾取", "处置", "闭环",
    "称重", "回执", "回收", "队伍", "调度", "执行",
)
_DEVICE_HEADS = (
    "摄像头", "机器人", "机械臂", "在线监控", "设备", "平台",
)
_STANDARD_HEADS = (
    "规范", "导则", "指南", "标准", "法典", "法律", "办法", "许可证",
)
_PHRASE_BOUNDARIES = set(
    "，。；：、！？,;:()（）[]【】<>《》“”\"'` \n\t"
)
_FUNCTION_CHARS = set(
    "的了和与及或在对为是由通过按照根据包括主要应需其该本等并再从将向可实行以及"
    "我部各每这那有被把于以也仍均须即已未不无更最"
)
_TRAILING_ANNOTATIONS_RE = re.compile(
    r"[（(](?:征求意见稿|草案|演示|说明|修订稿|试行)[）)]"
)
_SENTENCE_RE = re.compile(r"[^。！？；!?;\n]+")

_RELATION_TYPE_NAMES = {
    "applies_to": "适用于",
    "includes": "包括或组成",
    "dispatches_to": "派单或调度至",
    "executes": "执行或处置",
    "monitors": "监测或研判",
    "uses": "使用或传输",
    "associated_with": "语义关联",
    "co_occurs_with": "在同一知识资产片段中共现",
}

_RELATION_CUE_RULES = (
    (re.compile(r"适用于|适用"), "applies_to", 7.0),
    (re.compile(r"派单|调度|下发|指令"), "dispatches_to", 6.0),
    (re.compile(r"包括|组成"), "includes", 5.0),
    (re.compile(r"执行|处置|拾取|回传|形成"), "executes", 4.0),
    (re.compile(r"监测|发现|监控|研判|复核"), "monitors", 4.0),
    (re.compile(r"使用|传输|依托"), "uses", 3.0),
)


@dataclass
class DocumentCandidate:
    asset_id: str
    asset_version_id: str
    title: str
    text: str
    asset_type: str
    source_uri: str | None
    standard_codes: list[str] = field(default_factory=list)
    # 资产级 attributes（含替代关系 superseded_by），供时效元数据透传。
    asset_attributes: dict[str, Any] = field(default_factory=dict)


@dataclass
class TermCandidate:
    term: str
    canonical_name: str
    score: float
    source_asset_id: str
    source_version_id: str


@dataclass
class RankedDocument:
    """Pure retrieval result before version metadata and SearchHitData assembly."""

    document: DocumentCandidate
    direct_score: float
    graph_score: float
    score: float
    snippet: str
    matched_nodes: list[OntologyNode]
    path: list[dict[str, Any]]
    node_depth: dict[str, int]


@dataclass
class SearchHitData:
    asset_id: str
    asset_version_id: str
    title: str
    asset_type: str
    source_uri: str | None
    score: float
    snippet: str
    matched_node_ids: list[str] = field(default_factory=list)
    matched_relation_ids: list[str] = field(default_factory=list)
    hop_count: int = 0
    path: list[dict[str, Any]] = field(default_factory=list)
    citations: list[str] = field(default_factory=list)
    # 版本时效元数据（R-KN-12 政策时间旅行）：随命中返回，供前端时间轴与
    # 模型证据标注使用；validity_state 语义见 KnowledgeSearchHit。
    version_no: int | None = None
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    validity_state: str | None = None
    superseded_by: str | None = None


_BEIJING_TZ = timezone(timedelta(hours=8))
_UTC_EPOCH_MIN = datetime.min.replace(tzinfo=timezone.utc)


def _select_versions_as_of(
    rows: list[tuple[KnowledgeAssetVersion, KnowledgeAsset]],
    as_of: datetime,
    excluded: list[dict[str, Any]],
) -> list[tuple[KnowledgeAssetVersion, KnowledgeAsset, str]]:
    """政策时点选版（R-KN-12）。

    - 带有效期（valid_from/valid_to 任一非空）的资产：**只有带有效期的版本**
      参与覆盖 as_of 的选版（后续追加的无日期内容刷新版本不视为"全时段有效"，
      否则会顶替带日期的历史版本造成时间旅行失真——法典 v2 实测教训）；
      多个覆盖时取最晚生效者；无覆盖时如实记入 excluded（不回退现行版本）。
    - 无有效期数据的资产：取现行版本，视为不受政策时效门控（unversioned）。
    """
    by_asset: dict[str, list[tuple[KnowledgeAssetVersion, KnowledgeAsset]]] = {}
    for row in rows:
        by_asset.setdefault(row[1].asset_id, []).append(row)
    selected: list[tuple[KnowledgeAssetVersion, KnowledgeAsset, str]] = []
    for group in by_asset.values():
        asset = group[0][1]
        dated_versions = [
            (version, _asset)
            for version, _asset in group
            if version.valid_from is not None or version.valid_to is not None
        ]
        if not dated_versions:
            for version, _asset in group:
                if version.version_no == asset.current_version:
                    selected.append((version, asset, "unversioned"))
            continue
        covering = [
            (version, _asset)
            for version, _asset in dated_versions
            if version_covers(as_of, version)
        ]
        if covering:
            version, _asset = max(
                covering,
                key=lambda pair: _as_utc(pair[0].valid_from) or _UTC_EPOCH_MIN,
            )
            selected.append((version, asset, "effective"))
        else:
            excluded.append(
                {
                    "asset_id": asset.asset_id,
                    "title": asset.title,
                    "reason": "库内没有该时点的有效版本",
                    "registered_versions": [
                        {
                            "version_no": version.version_no,
                            "valid_from": (
                                version.valid_from.isoformat()
                                if version.valid_from
                                else None
                            ),
                            "valid_to": (
                                version.valid_to.isoformat()
                                if version.valid_to
                                else None
                            ),
                        }
                        for version, _asset in group
                    ],
                }
            )
    return selected


def normalize_as_of(as_of: datetime | None) -> datetime | None:
    """时点归一：naive 值按北京时间解释，统一转 UTC 后做区间比较。

    SQLite（测试）返回 naive datetime，PostgreSQL（生产）返回 aware——
    统一归一后才可安全比较，否则会抛 TypeError。
    """
    if as_of is None:
        return None
    if as_of.tzinfo is None:
        return as_of.replace(tzinfo=_BEIJING_TZ).astimezone(timezone.utc)
    return as_of.astimezone(timezone.utc)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=_BEIJING_TZ).astimezone(timezone.utc)
    return value.astimezone(timezone.utc)


def version_covers(as_of: datetime, version: KnowledgeAssetVersion) -> bool:
    """版本是否在 as_of 时点有效：[valid_from, valid_to) 半开区间。

    边界与登记数据一致：旧法 valid_to=2026-08-15、法典 valid_from=2026-08-15，
    即 2026-08-14 命中旧法、2026-08-15 起命中法典（交替日旧法失效法典生效）。
    """
    as_of = normalize_as_of(as_of)  # 入参可能是 naive（视为北京时间）
    valid_from = _as_utc(version.valid_from)
    valid_to = _as_utc(version.valid_to)
    if valid_from is not None and as_of < valid_from:
        return False
    if valid_to is not None and as_of >= valid_to:
        return False
    return True


def new_business_id(prefix: str) -> str:
    """Return a compact, sortable-enough business identifier."""
    return f"{prefix}_{datetime.now(timezone.utc):%Y%m%d%H%M%S}_{uuid.uuid4().hex[:8]}"


def content_digest(
    content_text: str | None,
    content_json: dict[str, Any] | list[Any] | None,
) -> str:
    """Hash a version snapshot deterministically."""
    payload = json.dumps(
        {"text": content_text or "", "json": content_json},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _dedupe_nonempty(values: Iterable[str], *, limit: int = 128) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for raw in values:
        value = str(raw).strip()
        if not value or value in seen:
            continue
        seen.add(value)
        output.append(value)
        if len(output) >= limit:
            break
    return output


def query_terms(text: str, *, limit: int = 24) -> list[str]:
    """Extract English terms and Chinese n-grams for deterministic retrieval."""
    terms: list[str] = []
    for chunk in _SPLIT_RE.split(text.lower()):
        chunk = chunk.strip()
        if not chunk:
            continue
        if _CHINESE_RE.fullmatch(chunk):
            if len(chunk) >= 2:
                terms.append(chunk)
            for size in (2, 3, 4):
                if len(chunk) <= size:
                    continue
                terms.extend(chunk[i : i + size] for i in range(len(chunk) - size + 1))
        else:
            # 混合块：除英文/数字术语外，对每个连续中文段补 2/3/4-gram，
            # 与纯中文分支同一待遇（总量受 limit 截断约束）。
            for run in _CHINESE_RUN_RE.findall(chunk):
                if len(run) >= 2:
                    terms.append(run)
                for size in (2, 3, 4):
                    if len(run) <= size:
                        continue
                    terms.extend(run[i : i + size] for i in range(len(run) - size + 1))
            terms.extend(_TERM_RE.findall(chunk))

    output: list[str] = []
    seen: set[str] = set()
    for term in terms:
        term = _normalize_term(term)
        if len(term) < 2 or term in _STOPWORDS or term in seen:
            continue
        seen.add(term)
        output.append(term)
        if len(output) >= limit:
            break
    return output


def detect_query_route(query: str, documents: list[DocumentCandidate]) -> tuple[str, str]:
    """两系统规则路由（确定性信号，口径与 R-KN-07 路由评测一致）。

    查询的字符二元组被任一资产标题覆盖率 >= 0.5 → ``title``（查询像在问
    "某个具体文件"，BM25 词法已最优，图扩展反而稀释标题精确命中）；
    否则 → ``entity_or_multihop``（实体/跨文档问题，保留图扩展）。
    路由评测仅支持该规则在冻结开发集上达到逐题型 oracle；不证明统计显著提升、
    跨语料泛化或现场效果。
    """
    query_norm = "".join(str(query or "").split()).lower()
    if len(query_norm) < 2:
        return "entity_or_multihop", "query_too_short_default_graph"
    qgrams = {query_norm[i : i + 2] for i in range(len(query_norm) - 1)}
    best = 0.0
    for doc in documents[:200]:
        title_norm = "".join(str(doc.title or "").split()).lower()
        if len(title_norm) < 2:
            continue
        tgrams = {title_norm[i : i + 2] for i in range(len(title_norm) - 1)}
        if not tgrams:
            continue
        coverage = len(qgrams & tgrams) / len(qgrams)
        if coverage > best:
            best = coverage
        if best >= 0.5:
            break
    if best >= 0.5:
        return "title", f"max_title_char_bigram_coverage={best:.2f}>=0.5"
    return "entity_or_multihop", f"max_title_char_bigram_coverage={best:.2f}<0.5"


def _normalize_term(term: str) -> str:
    return term.strip().strip("._-").lower()


def score_document(query: str, document: DocumentCandidate) -> tuple[float, str]:
    """Score title, tags, content, and metadata without an opaque model."""
    terms = query_terms(query)
    if not terms:
        return 0.0, _snippet(document.text, [query]) if query else ""

    title = document.title.lower()
    text = document.text.lower()
    standards = " ".join(document.standard_codes).lower()
    title_hits = sum(1 for term in terms if term in title)
    text_hits = sum(text.count(term) for term in terms)
    standard_hits = sum(1 for term in terms if term in standards)
    score = title_hits * 6.0 + text_hits * 1.5 + standard_hits * 2.0
    return score, _snippet(f"{document.title} {document.text}", terms)


def _snippet(text: str, terms: list[str], *, limit: int = 320) -> str:
    clean = " ".join((text or "").split())
    if not clean:
        return ""
    lowered = clean.lower()
    # 选"词密度最高"的窗口做摘要：窗口内命中的不同词条数优先、总命中数次之。
    # 若仍取最早出现位置（旧口径），长文档的摘要会锚在封面/目录的首个弱命中，
    # 模型看到的证据就只剩目录页——这是真实问答里"答非所检"的直接来源。
    positions: list[int] = []
    for term in sorted(set(terms)):
        start = lowered.find(term)
        while start >= 0:
            positions.append(start)
            start = lowered.find(term, start + len(term))
    if not positions:
        return clean[:limit]
    unique_terms = sorted(set(terms))
    best_start, best_key = 0, (-1, -1, -1)
    # 命中位置最多取前 1200 个：长公报里高频词（如"2019年"）会占满 300 个
    # 位置配额，真正含关键数字的窗口（第38页的76.6%）根本进不了候选——
    # 实测教训（2026-11-15）：窗口选错导致模型把 76.6% 的年份归属读错。
    for pos in positions[:1200]:
        window_start = max(0, pos - 60)
        window = lowered[window_start : window_start + limit]
        distinct = sum(1 for term in unique_terms if term in window)
        total = sum(window.count(term) for term in unique_terms[:8])
        # 第三优先：窗口内的百分数数量——水质/污染指标类问答的关键数字
        # （"劣四类比例为11.7%"）必须进入摘要窗口，否则模型只能凭无数字的
        # 泛化片段作答，引用支持校验必然落空（2026-11-15 加）。
        pct_count = len(re.findall(r"\d+(?:\.\d+)?%", window))
        if (distinct, total, pct_count) > best_key:
            best_key = (distinct, total, pct_count)
            best_start = window_start
    excerpt = clean[best_start : best_start + limit]
    return ("..." if best_start else "") + excerpt + ("..." if best_start + limit < len(clean) else "")


_YEAR_RE = re.compile(r"(?:19|20)\d{2}")
_AREA_SCOPE_RE = re.compile(r"面积|平方公里|km²")
_POINT_SCOPE_RE = re.compile(r"点位|监测站(位|点)")


def _year_metric_rerank(
    query: str,
    hits: list[SearchHitData],
    text_by_version: dict[str, str],
) -> tuple[list[SearchHitData], dict[str, Any]]:
    """年份与指标口径感知重排（P1-4，2026-11-15）。

    - 数据年感知：问"2019 年…数据"时，优先 **2020 年公报**（海洋生态环境
      状况公报 P 年发布 Y=P-1 年数据）——标题发布年=数据年+1 加成最大，
      同年次之，远年按距离惩罚。
    - 指标口径感知：问"面积比例"优先含面积口径数值的文档；问"点位比例"
      优先监测点位口径，避免把监测点位比例混答成海域面积比例。

    重排体现为直接调整 hit.score（bonus 有明确的 reason 逐条留痕，可审计），
    仅调整顺序不增删命中。返回 ``(hits, rerank_info)``。
    """
    if not hits:
        return hits, {"applied": False, "reason": "no_hits"}
    years_in_query = [int(y) for y in _YEAR_RE.findall(query)]
    # "2019 年近岸海域数据"的查询里公报名可能带发布年；数据年取最后出现的年份，
    # 若查询同时含"公报"则以首个年份为发布年语义（数据年=发布年-1）。
    data_year = years_in_query[-1] if years_in_query else None
    if data_year and ("公报" in query and len(years_in_query) >= 1 and len(years_in_query) == 1):
        data_year -= 1
    want_area = bool(_AREA_SCOPE_RE.search(query))
    want_point = bool(_POINT_SCOPE_RE.search(query))

    reasons: dict[str, list[str]] = {}
    top_base = max(hit.score for hit in hits)
    for hit in hits:
        bonus = 0.0
        hit_reasons: list[str] = []
        text = text_by_version.get(hit.asset_version_id) or ""
        pub_years = [int(y) for y in _YEAR_RE.findall(hit.title or "")]
        pub_year = pub_years[0] if pub_years else None
        is_bulletin = "公报" in (hit.title or "")
        # 公报类硬排序：公报 P 年发布 P-1 年数据（生态环境/海洋公报同口径）。
        # 问"2019 年数据" → 2020 年公报(P=Y+1)必须置顶。bonus 以基础第一名为
        # 基准分层（+6/+3/+2）——软 bonus(+3) 打不过词频分差 >100 的文档
        # （2026-11-15 实测：684.5 vs 504.0，软加成后仍排第三）。
        if data_year is not None and pub_year is not None and is_bulletin:
            gap = abs(pub_year - (data_year + 1))
            if gap == 0:
                hit.score = round(top_base + 6.0, 6)
                hit_reasons.append(f"bulletin_pub_year={pub_year}=data_year+1(guaranteed_top)")
            elif gap == 1:
                hit.score = round(top_base + 3.0, 6)
                hit_reasons.append("bulletin_gap=1(prev_year_data)")
            else:
                hit.score = round(max(0.0, top_base + 2.0 - gap), 6)
                hit_reasons.append(f"bulletin_gap={gap}")
            bonus = 0.0  # 层级分已替换 score，不再叠加
            # 数据年聚焦摘要：公报正文含"{Y}年"+百分数的句子才是答案所在，
            # 把 snippet 换到该句子窗口，模型才能把 76.6% 读对年份归属。
            # 必须先剥离 PDF 区域标记（〔p38-r1149:text〕）——"面积"会被标记
            # 切成"面|积"，窗口匹配落空、聚焦到错误段落（2026-11-15 实测）。
            if text and f"{data_year}年" in text and re.search(r"\d+(?:\.\d+)?%", text):
                clean_text = re.sub(r"〔[^〕]*〕", " ", text)
                focus_terms = [f"{data_year}年"]
                focus_terms += [t for t in ("面积", "优良", "劣四类", "水质", "比例", "无机氮") if t in query]
                focused = _snippet(clean_text, focus_terms or [f"{data_year}年"])
                if focused:
                    hit.snippet = focused
                    hit_reasons.append("snippet_focused_on_data_year_sentence")
            if hit_reasons:
                reasons[hit.asset_version_id] = hit_reasons
                continue  # 公报已定层级并聚焦摘要，不再叠加口径 bonus
        elif data_year is not None and pub_year is not None:
            if pub_year == data_year + 1:
                bonus += 3.0
                hit_reasons.append(f"pub_year={pub_year}=data_year+1")
            elif pub_year == data_year:
                bonus += 1.0
                hit_reasons.append(f"pub_year={pub_year}=data_year")
        if want_area and not want_point:
            if _AREA_SCOPE_RE.search(text):
                bonus += 1.0
                hit_reasons.append("metric_scope=area_present")
            if _POINT_SCOPE_RE.search(text) and not _AREA_SCOPE_RE.search(text):
                bonus -= 1.0
                hit_reasons.append("metric_scope_mismatch=point_only_text")
        elif want_point and not want_area:
            if _POINT_SCOPE_RE.search(text):
                bonus += 1.0
                hit_reasons.append("metric_scope=point_present")
            if _AREA_SCOPE_RE.search(text) and not _POINT_SCOPE_RE.search(text):
                bonus -= 1.0
                hit_reasons.append("metric_scope_mismatch=area_only_text")
        if bonus:
            hit.score = round(max(0.0, hit.score + bonus), 6)
            reasons[hit.asset_version_id] = hit_reasons
    if not reasons:
        return hits, {"applied": False, "reason": "no_signals", "data_year": data_year}
    hits.sort(key=lambda hit: (-hit.score, hit.title))
    info: dict[str, Any] = {
        "applied": True,
        "data_year": data_year,
        "metric_scope": ("area" if want_area else None) or ("point" if want_point else None),
        "adjusted": reasons,
    }
    return hits, info


def extract_term_candidates(
    documents: list[DocumentCandidate],
    *,
    max_nodes: int,
    min_term_length: int,
) -> list[TermCandidate]:
    """Extract frequency/title-weighted candidate phrases.

    The output is intentionally conservative.  Phrases that appear once still
    qualify when they occur in a title; all others need at least two mentions.
    """
    scores: defaultdict[str, float] = defaultdict(float)
    document_frequency: Counter[str] = Counter()
    title_frequency: Counter[str] = Counter()
    source: dict[str, tuple[str, str]] = {}

    for doc in documents:
        title_counts = _candidate_counts(doc.title, min_term_length)
        body_counts = _candidate_counts(doc.text, min_term_length)
        for term in set(title_counts) | set(body_counts):
            document_frequency[term] += 1
            source.setdefault(term, (doc.asset_id, doc.asset_version_id))
        for term, count in title_counts.items():
            title_frequency[term] += count
            scores[term] += count * 8.0
        for term, count in body_counts.items():
            scores[term] += count * 1.5

    candidates: list[TermCandidate] = []
    for key in set(scores) | set(document_frequency):
        title_count = title_frequency[key]
        frequency = document_frequency[key]
        if frequency < 2 and title_count == 0:
            continue
        score = scores[key] + frequency * 3.0 + len(key) * 0.1
        if any(key.endswith(suffix) for suffix in _ADMIN_SUFFIXES):
            score += 2.0
        if _is_standard_term(key):
            score += 5.0
        if any(head in key for head in _ACTION_HEADS):
            score += 12.0
        if any(head in key for head in _DEVICE_HEADS):
            score += 10.0
        if key[:1] in _ADMIN_SUFFIXES:
            score -= 24.0
        candidates.append(
            TermCandidate(
                term=key,
                canonical_name=key,
                score=score,
                source_asset_id=source[key][0],
                source_version_id=source[key][1],
            )
        )
    candidates.sort(key=lambda item: (-item.score, -len(item.term), item.term))

    # Equal-or-higher-score overlap pruning: when a longer phrase is already
    # kept, drop its contained sub-ngrams. This keeps the top-N proposal list
    # readable and reduces redundant human review without changing scores.
    kept: list[TermCandidate] = []
    for candidate in candidates:
        if candidate.canonical_name in _PROTECTED_HEADS:
            kept.append(candidate)
            continue
        if any(
            candidate.canonical_name != item.canonical_name
            and candidate.canonical_name in item.canonical_name
            and item.score >= candidate.score
            for item in kept
        ):
            continue
        kept.append(candidate)
    return kept[:max_nodes]


def _candidate_counts(text: str, min_term_length: int) -> Counter[str]:
    """Count conservative title/body candidates with short Chinese n-grams."""
    counts: Counter[str] = Counter()
    lowered = (text or "").lower()

    # Standards are commonly written as book-title phrases.  Preserve the
    # complete standard name and its meaningful title components before the
    # generic punctuation splitter can turn them into fragments.
    for raw_title in re.findall(r"《([^》]{2,120})》", lowered):
        cleaned_title = _TRAILING_ANNOTATIONS_RE.sub("", raw_title)
        for part in re.split(r"[\s，。；：、,!?！？;:/\\|()（）\[\]【】<>《》“”\"'`]+", cleaned_title):
            _add_standard_variants(counts, part, min_term_length)

    # Use bounded neighbourhoods around domain heads.  This is deliberately
    # stricter than all-n-gram expansion: a candidate must be anchored by a
    # known domain morpheme and may extend by only a few characters.
    for head in _CANDIDATE_HEADS:
        start = 0
        while True:
            position = lowered.find(head, start)
            if position < 0:
                break
            for left_size in range(0, 5):
                for right_size in range(0, 3):
                    phrase = lowered[
                        max(0, position - left_size) : position + len(head) + right_size
                    ]
                    normalized = _clean_candidate(phrase, min_term_length)
                    if normalized is not None:
                        counts[normalized] += 1
            start = position + len(head)

    for term in _TERM_RE.findall(lowered):
        normalized = _normalize_term(term)
        if normalized and not _CHINESE_RE.fullmatch(normalized):
            cleaned = _clean_candidate(normalized, min_term_length)
            if cleaned is not None:
                counts[cleaned] += 1
    return counts


def _add_standard_variants(
    counts: Counter[str],
    raw_part: str,
    min_term_length: int,
) -> None:
    part = _TRAILING_ANNOTATIONS_RE.sub("", raw_part).strip()
    cleaned = _clean_candidate(part, min_term_length)
    if cleaned is not None:
        counts[cleaned] += 1
    if not _CHINESE_RE.fullmatch(part):
        return
    for head in _STANDARD_HEADS:
        position = part.rfind(head)
        if position < 0:
            continue
        base = part[:position]
        for variant in (part, base, base[-12:]):
            cleaned_variant = _clean_candidate(variant, min_term_length)
            if cleaned_variant is not None:
                counts[cleaned_variant] += 1


def _clean_candidate(term: str, min_term_length: int) -> str | None:
    candidate = _TRAILING_ANNOTATIONS_RE.sub("", str(term or "")).strip()
    candidate = candidate.strip(" \t\r\n._-，。；：、,!?！？;:")
    if not candidate or any(char in _PHRASE_BOUNDARIES for char in candidate):
        return None
    if not re.fullmatch(r"[\w\u4e00-\u9fff.]+", candidate):
        return None
    while candidate and candidate[0] in _FUNCTION_CHARS:
        candidate = candidate[1:]
    while candidate and candidate[-1] in _FUNCTION_CHARS:
        candidate = candidate[:-1]
    if candidate in _GENERIC_CANDIDATES:
        return None
    if len(candidate) < min_term_length or len(candidate) > 16:
        return None
    if (
        any(char in _FUNCTION_CHARS for char in candidate)
        and candidate not in _PROTECTED_HEADS
    ):
        return None
    if candidate.isdigit():
        return None
    return _normalize_term(candidate)


def _is_standard_term(term: str) -> bool:
    return len(term) >= 6 and any(term.endswith(head) for head in _STANDARD_HEADS)


def cooccurrence_relations(
    documents: list[DocumentCandidate],
    nodes: list[TermCandidate],
    *,
    max_relations: int,
) -> list[dict[str, Any]]:
    """Build candidate relations from co-occurrence in source documents."""
    """Build scored candidate relations from sentence-local evidence.

    Shortest-distance same-sentence pairs receive the strongest score.  A
    small deterministic cue lexicon assigns a relation type when the text
    between two candidates contains an explicit predicate; otherwise the
    relation is kept as an untyped co-occurrence candidate for human review.
    """
    by_key = {node.canonical_name: node for node in nodes}
    pair_scores: defaultdict[tuple[str, str], float] = defaultdict(float)
    pair_counts: Counter[tuple[str, str]] = Counter()
    pair_distances: defaultdict[tuple[str, str], list[int]] = defaultdict(list)
    pair_document_ids: defaultdict[tuple[str, str], set[str]] = defaultdict(set)
    pair_type_scores: defaultdict[tuple[str, str], defaultdict[str, float]] = defaultdict(
        lambda: defaultdict(float)
    )
    evidence: defaultdict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    for doc in documents:
        segments = [(doc.title, True)] + [
            (match.group(0), False) for match in _SENTENCE_RE.finditer(doc.text)
        ]
        for segment, is_title in segments:
            mentions = _sentence_mentions(segment, nodes)
            for index, source_mention in enumerate(mentions):
                source_key = source_mention[2]
                for target_mention in mentions[index + 1 :]:
                    target_key = target_mention[2]
                    if source_key == target_key:
                        continue
                    edge = (source_key, target_key)
                    distance = max(0, target_mention[0] - source_mention[1])
                    between = segment[source_mention[1] : target_mention[0]]
                    relation_type, cue_score = _relation_type_for(
                        source_key,
                        target_key,
                        between,
                        is_title=is_title,
                    )
                    observation_score = _relation_observation_score(
                        distance=distance,
                        cue_score=cue_score,
                        is_title=is_title,
                    )
                    pair_scores[edge] += observation_score
                    pair_counts[edge] += 1
                    pair_distances[edge].append(distance)
                    pair_document_ids[edge].add(doc.asset_id)
                    pair_type_scores[edge][relation_type] += observation_score
                    if len(evidence[edge]) < 3:
                        evidence[edge].append(
                            {
                                "asset_id": doc.asset_id,
                                "asset_version_id": doc.asset_version_id,
                                "citation": _snippet(segment, [source_key, target_key]),
                            }
                        )

    ranked = sorted(
        pair_scores.items(),
        key=lambda item: (
            -item[1],
            -len(pair_document_ids[item[0]]),
            item[0][0],
            item[0][1],
        ),
    )
    output: list[dict[str, Any]] = []
    for edge, score in ranked[:max_relations]:
        source_key, target_key = edge
        type_scores = pair_type_scores[edge]
        relation_type = min(type_scores, key=lambda key: (-type_scores[key], key))
        output.append(
            {
                "source": by_key[source_key],
                "target": by_key[target_key],
                "count": pair_counts[edge],
                "relation_type": relation_type,
                "score": round(score, 4),
                "distance": min(pair_distances[edge]),
                "evidence": evidence[edge],
            }
        )
    return output


def _sentence_mentions(
    sentence: str,
    nodes: list[TermCandidate],
) -> list[tuple[int, int, str]]:
    lowered = sentence.lower()
    occurrences: list[tuple[int, int, str]] = []
    for node in nodes:
        key = node.canonical_name
        positions: list[int] = []
        start = 0
        while True:
            position = lowered.find(key, start)
            if position < 0:
                break
            positions.append(position)
            start = position + len(key)
        for position in positions:
            occurrences.append((position, position + len(key), key))

    selected: list[tuple[int, int, str]] = []
    for occurrence in sorted(
        occurrences,
        key=lambda item: (item[0], -(item[1] - item[0])),
    ):
        if any(
            occurrence[1] > existing[0] and occurrence[0] < existing[1]
            for existing in selected
        ):
            continue
        selected.append(occurrence)
    return selected


def _relation_type_for(
    source_key: str,
    target_key: str,
    between: str,
    *,
    is_title: bool,
) -> tuple[str, float]:
    if is_title and _is_standard_term(source_key) and not _is_standard_term(target_key):
        return "applies_to", 9.0
    for pattern, relation_type, cue_score in _RELATION_CUE_RULES:
        if pattern.search(between):
            return relation_type, cue_score
    return "co_occurs_with", 0.0


def _relation_observation_score(
    *,
    distance: int,
    cue_score: float,
    is_title: bool,
) -> float:
    if distance <= 12:
        distance_score = 5.0
    elif distance <= 32:
        distance_score = 3.0
    elif distance <= 80:
        distance_score = 1.0
    else:
        distance_score = 0.25
    return 2.0 + distance_score + cue_score + (2.0 if is_title else 0.0)


def relation_paths(
    seed_node_ids: set[str],
    relations: list[OntologyRelation],
    *,
    hop_depth: int,
) -> dict[str, list[dict[str, Any]]]:
    """Breadth-first traversal over approved ontology edges."""
    adjacency: defaultdict[str, list[OntologyRelation]] = defaultdict(list)
    for relation in relations:
        if relation.review_status != OntologyReviewStatus.APPROVED:
            continue
        adjacency[relation.source_node_id].append(relation)
        adjacency[relation.target_node_id].append(relation)

    paths: dict[str, list[dict[str, Any]]] = {node_id: [] for node_id in seed_node_ids}
    queue: deque[tuple[str, int]] = deque((node_id, 0) for node_id in seed_node_ids)
    while queue:
        node_id, depth = queue.popleft()
        if depth >= hop_depth:
            continue
        for relation in adjacency.get(node_id, []):
            if relation.source_node_id == node_id:
                target = relation.target_node_id
            elif relation.target_node_id == node_id:
                target = relation.source_node_id
            else:
                continue
            if target in paths:
                continue
            paths[target] = paths[node_id] + [
                {
                    "hop_no": depth + 1,
                    "source_node_id": node_id,
                    "relation_id": relation.relation_id,
                    "target_node_id": target,
                    "relation_type": relation.relation_type,
                }
            ]
            queue.append((target, depth + 1))
    return paths


def rank_documents(
    query: str,
    documents: list[DocumentCandidate],
    nodes: list[OntologyNode],
    relations: list[OntologyRelation],
    *,
    mode: str,
    hop_depth: int = 2,
    graph_weight: float = 3.0,
) -> list[RankedDocument]:
    """Score and order candidates without I/O, a session, or model calls.

    ``auto`` is deliberately not accepted: callers first use
    :func:`detect_query_route` and pass ``pure_lexical`` for a title route or
    ``lex_graph`` otherwise.  Scores use the production rounding point before
    sorting, with title as the deterministic tie-break.
    """
    if mode not in ("pure_lexical", "lex_graph"):
        raise ValueError("mode must be 'pure_lexical' or 'lex_graph'")

    terms = query_terms(query)
    approved_nodes = [
        node for node in nodes
        if node.review_status == OntologyReviewStatus.APPROVED
    ]
    seed_nodes = {
        node.node_id
        for node in approved_nodes
        if _matches_terms(
            " ".join([node.name, node.canonical_name, *(node.aliases or [])]),
            terms,
        )
    }
    approved_node_ids = {node.node_id for node in approved_nodes}
    approved_relations = [
        relation for relation in relations
        if relation.review_status == OntologyReviewStatus.APPROVED
        and relation.source_node_id in approved_node_ids
        and relation.target_node_id in approved_node_ids
    ]
    paths = relation_paths(
        seed_nodes, approved_relations, hop_depth=hop_depth
    )
    node_depth = {node_id: len(path) for node_id, path in paths.items()}

    ranked: list[RankedDocument] = []
    for document in documents:
        direct_score, snippet = score_document(query, document)
        matched_nodes = [
            node for node in approved_nodes
            if node.source_version_id == document.asset_version_id
            and node.node_id in node_depth
        ]
        graph_score = (
            sum(graph_weight / (1 + node_depth[node.node_id]) for node in matched_nodes)
            if mode == "lex_graph"
            else 0.0
        )
        if direct_score + graph_score <= 0:
            continue
        path_steps: list[dict[str, Any]] = []
        for node in matched_nodes:
            for step in paths.get(node.node_id, []):
                if step not in path_steps:
                    path_steps.append(step)
        ranked.append(
            RankedDocument(
                document=document,
                direct_score=direct_score,
                graph_score=graph_score,
                score=round(direct_score + graph_score, 6),
                snippet=snippet,
                matched_nodes=matched_nodes,
                path=path_steps,
                node_depth={node.node_id: node_depth[node.node_id] for node in matched_nodes},
            )
        )
    ranked.sort(key=lambda candidate: (-candidate.score, candidate.document.title))
    return ranked


class KnowledgeService:
    """Database-backed knowledge operations shared by HTTP and Nexent MCP."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_asset(
        self,
        payload: KnowledgeAssetCreate,
        *,
        username: str,
        township_scope: str | None = None,
    ) -> tuple[KnowledgeAsset, KnowledgeAssetVersion]:
        township = payload.township
        if township_scope:
            if township and township != township_scope:
                raise AppException(
                    code=ErrorCode.FORBIDDEN,
                    message="当前账号无权在其他辖区登记知识资产",
                    http_status=403,
                )
            township = township_scope

        asset_id = payload.asset_id or new_business_id("ast")
        existing = await self.session.scalar(
            select(KnowledgeAsset).where(KnowledgeAsset.asset_id == asset_id)
        )
        if existing is not None:
            raise AppException(
                code=KNOWLEDGE_CONFLICT,
                message=f"知识资产 {asset_id} 已存在",
                http_status=200,
            )

        asset = KnowledgeAsset(
            asset_id=asset_id,
            asset_type=payload.asset_type,
            title=payload.title,
            description=payload.description,
            source_uri=payload.source_uri,
            source_system=payload.source_system,
            mime_type=payload.mime_type,
            region=payload.region,
            township=township,
            security_level=payload.security_level,
            status=payload.status,
            current_version=1,
            standard_codes=_dedupe_nonempty(payload.standard_codes),
            tags=_dedupe_nonempty(payload.tags),
            attributes_json=dict(payload.attributes),
            created_by=username,
            updated_by=username,
        )
        self.session.add(asset)

        initial = payload.initial_content or KnowledgeAssetVersionCreate()
        version = self._build_asset_version(asset_id, 1, initial, username)
        self.session.add(version)
        await self.session.flush()
        return asset, version

    def _build_asset_version(
        self,
        asset_id: str,
        version_no: int,
        payload: KnowledgeAssetVersionCreate,
        username: str,
    ) -> KnowledgeAssetVersion:
        return KnowledgeAssetVersion(
            version_id=new_business_id("kav"),
            asset_id=asset_id,
            version_no=version_no,
            status=KnowledgeVersionStatus.ACTIVE,
            content_hash=content_digest(payload.content_text, payload.content_json),
            content_text=payload.content_text,
            content_json=payload.content_json,
            extraction_method=payload.extraction_method,
            extraction_confidence=(
                Decimal(str(payload.extraction_confidence))
                if payload.extraction_confidence is not None
                else None
            ),
            language=payload.language,
            valid_from=payload.valid_from,
            valid_to=payload.valid_to,
            metadata_json=dict(payload.metadata),
            created_by=username,
        )

    async def append_asset_version(
        self,
        asset_id: str,
        payload: KnowledgeAssetVersionCreate,
        *,
        username: str,
    ) -> KnowledgeAssetVersion:
        asset = await self.session.scalar(
            select(KnowledgeAsset).where(KnowledgeAsset.asset_id == asset_id)
        )
        if asset is None:
            raise AppException(
                code=ASSET_NOT_FOUND,
                message=f"知识资产 {asset_id} 不存在",
                http_status=200,
            )
        previous = (
            await self.session.scalars(
                select(KnowledgeAssetVersion).where(
                    KnowledgeAssetVersion.asset_id == asset_id,
                    KnowledgeAssetVersion.status == KnowledgeVersionStatus.ACTIVE,
                )
            )
        ).all()
        for version in previous:
            version.status = KnowledgeVersionStatus.SUPERSEDED

        next_no = asset.current_version + 1
        asset.current_version = next_no
        asset.updated_by = username
        version = self._build_asset_version(asset_id, next_no, payload, username)
        self.session.add(version)
        await self.session.flush()
        return version

    async def list_assets(
        self,
        *,
        asset_type: str | None,
        status: str | None,
        region: str | None,
        township: str | None,
        query: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[KnowledgeAsset], int]:
        conditions = []
        if asset_type:
            conditions.append(KnowledgeAsset.asset_type == asset_type)
        if status:
            conditions.append(KnowledgeAsset.status == status)
        if region:
            conditions.append(KnowledgeAsset.region == region)
        if township:
            conditions.append(KnowledgeAsset.township == township)
        if query:
            pattern = f"%{query}%"
            conditions.append(
                or_(
                    KnowledgeAsset.title.ilike(pattern),
                    KnowledgeAsset.description.ilike(pattern),
                    KnowledgeAsset.asset_id.ilike(pattern),
                )
            )

        total_stmt = select(func.count(KnowledgeAsset.id))
        stmt = select(KnowledgeAsset)
        if conditions:
            total_stmt = total_stmt.where(*conditions)
            stmt = stmt.where(*conditions)
        total = int((await self.session.scalar(total_stmt)) or 0)
        rows = (
            await self.session.scalars(
                stmt.order_by(KnowledgeAsset.updated_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        return list(rows), total

    async def get_asset(
        self,
        asset_id: str,
    ) -> tuple[KnowledgeAsset, list[KnowledgeAssetVersion]]:
        asset = await self.session.scalar(
            select(KnowledgeAsset).where(KnowledgeAsset.asset_id == asset_id)
        )
        if asset is None:
            raise AppException(
                code=ASSET_NOT_FOUND,
                message=f"知识资产 {asset_id} 不存在",
                http_status=200,
            )
        versions = (
            await self.session.scalars(
                select(KnowledgeAssetVersion)
                .where(KnowledgeAssetVersion.asset_id == asset_id)
                .order_by(KnowledgeAssetVersion.version_no.desc())
            )
        ).all()
        return asset, list(versions)

    async def get_asset_version(self, version_id: str) -> KnowledgeAssetVersion:
        version = await self.session.scalar(
            select(KnowledgeAssetVersion).where(
                KnowledgeAssetVersion.version_id == version_id
            )
        )
        if version is None:
            raise AppException(
                code=ASSET_VERSION_NOT_FOUND,
                message=f"知识资产版本 {version_id} 不存在",
                http_status=200,
            )
        return version

    async def create_ontology_version(
        self,
        payload: OntologyVersionCreate,
        *,
        username: str,
    ) -> OntologyVersion:
        version_no = payload.version_no
        if version_no is None:
            max_no = await self.session.scalar(
                select(func.max(OntologyVersion.version_no)).where(
                    OntologyVersion.name == payload.name
                )
            )
            version_no = int(max_no or 0) + 1

        existing = await self.session.scalar(
            select(OntologyVersion).where(
                OntologyVersion.name == payload.name,
                OntologyVersion.version_no == version_no,
            )
        )
        if existing is not None:
            raise AppException(
                code=KNOWLEDGE_CONFLICT,
                message=f"本体 {payload.name} v{version_no} 已存在",
                http_status=200,
            )
        if payload.parent_version_id:
            parent = await self.session.scalar(
                select(OntologyVersion).where(
                    OntologyVersion.version_id == payload.parent_version_id
                )
            )
            if parent is None:
                raise AppException(
                    code=ONTOLOGY_VERSION_NOT_FOUND,
                    message=f"父本体版本 {payload.parent_version_id} 不存在",
                    http_status=200,
                )

        version = OntologyVersion(
            version_id=new_business_id("ont"),
            name=payload.name,
            version_no=version_no,
            status=OntologyVersionStatus.DRAFT,
            parent_version_id=payload.parent_version_id,
            description=payload.description,
            standard_codes=_dedupe_nonempty(payload.standard_codes),
            metadata_json=dict(payload.metadata),
            created_by=username,
        )
        self.session.add(version)
        await self.session.flush()
        return version

    async def list_ontology_versions(self) -> list[OntologyVersion]:
        """Return every ontology version, newest package first."""
        rows = (
            await self.session.scalars(
                select(OntologyVersion).order_by(
                    OntologyVersion.created_at.desc(),
                    OntologyVersion.name,
                    OntologyVersion.version_no.desc(),
                )
            )
        ).all()
        return list(rows)

    async def get_ontology_version(self, version_id: str) -> OntologyVersion:
        version = await self.session.scalar(
            select(OntologyVersion).where(OntologyVersion.version_id == version_id)
        )
        if version is None:
            raise AppException(
                code=ONTOLOGY_VERSION_NOT_FOUND,
                message=f"本体版本 {version_id} 不存在",
                http_status=200,
            )
        return version

    async def list_ontology_nodes(self, version_id: str) -> list[OntologyNode]:
        await self.get_ontology_version(version_id)
        rows = (
            await self.session.scalars(
                select(OntologyNode)
                .where(OntologyNode.ontology_version_id == version_id)
                .order_by(OntologyNode.confidence.desc(), OntologyNode.name)
            )
        ).all()
        return list(rows)

    async def list_ontology_relations(self, version_id: str) -> list[OntologyRelation]:
        await self.get_ontology_version(version_id)
        rows = (
            await self.session.scalars(
                select(OntologyRelation)
                .where(OntologyRelation.ontology_version_id == version_id)
                .order_by(OntologyRelation.confidence.desc(), OntologyRelation.relation_id)
            )
        ).all()
        return list(rows)

    async def extract_ontology(
        self,
        payload: OntologyExtractRequest,
        *,
        username: str,
        township_scope: str | None = None,
        llm_client: Any | None = None,
    ) -> tuple[OntologyVersion, list[OntologyNode], list[OntologyRelation], int, int]:
        version = await self.get_ontology_version(payload.ontology_version_id)
        if version.status not in (OntologyVersionStatus.DRAFT, OntologyVersionStatus.IN_REVIEW):
            raise AppException(
                code=ONTOLOGY_REVIEW_INVALID,
                message=f"本体版本状态 {version.status} 不允许继续抽取候选",
                http_status=200,
            )

        rows = (
            await self.session.execute(
                select(KnowledgeAssetVersion, KnowledgeAsset)
                .join(
                    KnowledgeAsset,
                    KnowledgeAsset.asset_id == KnowledgeAssetVersion.asset_id,
                )
                .where(KnowledgeAssetVersion.version_id.in_(payload.asset_version_ids))
            )
        ).all()
        if len(rows) != len(set(payload.asset_version_ids)):
            found = {version_row.version_id for version_row, _asset in rows}
            missing = sorted(set(payload.asset_version_ids) - found)
            raise AppException(
                code=ASSET_VERSION_NOT_FOUND,
                message=f"知识资产版本不存在: {', '.join(missing)}",
                http_status=200,
            )
        if township_scope:
            out_of_scope = sorted(
                {
                    asset.asset_id
                    for _asset_version, asset in rows
                    if asset.township != township_scope
                }
            )
            if out_of_scope:
                raise AppException(
                    code=ErrorCode.FORBIDDEN,
                    message="当前账号无权抽取其他辖区知识资产",
                    http_status=403,
                    detail={"asset_ids": out_of_scope},
                )

        documents = [
            DocumentCandidate(
                asset_id=asset.asset_id,
                asset_version_id=asset_version.version_id,
                title=asset.title,
                # 剥离 PDF 区域标记（〔p38-r1149:text〕）：打分、snippet、回溯
                # 必须同口径——标记把"面积"切成"面|积"会漏计词频、污染模型
                # 证据、且逐字回溯必然失败（2026-11-15 实测）。
                text=re.sub(
                    r"〔[^〕]*〕",
                    " ",
                    asset_version.content_text
                    or json.dumps(asset_version.content_json or {}, ensure_ascii=False),
                ),
                asset_type=asset.asset_type,
                source_uri=asset.source_uri,
                standard_codes=list(asset.standard_codes or []),
            )
            for asset_version, asset in rows
        ]
        # LLM 主通道 + 规则兜底（未启用/失败时与历史纯规则行为逐位一致）。
        # 延迟导入避免与 knowledge_llm 的反向依赖成环。
        from app.services.knowledge_llm import extract_candidates

        outcome = extract_candidates(
            documents,
            max_nodes=payload.max_nodes,
            min_term_length=payload.min_term_length,
            client=llm_client,
        )
        candidates = outcome.nodes

        existing_nodes = (
            await self.session.scalars(
                select(OntologyNode).where(
                    OntologyNode.ontology_version_id == version.version_id
                )
            )
        ).all()
        node_by_key = {node.canonical_name: node for node in existing_nodes}
        created_nodes: list[OntologyNode] = []
        for candidate in candidates:
            if candidate.canonical_name in node_by_key:
                continue
            llm_confidence = outcome.confidence_by_canonical.get(candidate.canonical_name)
            confidence = (
                llm_confidence
                if llm_confidence is not None
                else min(0.95, 0.45 + candidate.score * 0.05)
            )
            entity_type = outcome.entity_type_by_canonical.get(
                candidate.canonical_name
            ) or _entity_type_for_asset(
                next(
                    doc.asset_type
                    for doc in documents
                    if doc.asset_version_id == candidate.source_version_id
                )
            )
            node = OntologyNode(
                node_id=new_business_id("nod"),
                ontology_version_id=version.version_id,
                entity_type=entity_type,
                name=candidate.term,
                canonical_name=candidate.canonical_name,
                description=f"从资产 {candidate.source_asset_id} 半自动抽取的候选实体",
                aliases=[],
                properties_json={
                    "extraction_score": candidate.score,
                    "extraction_method": outcome.method_for(candidate.canonical_name),
                },
                source_asset_id=candidate.source_asset_id,
                source_version_id=candidate.source_version_id,
                confidence=Decimal(str(round(confidence, 4))),
                review_status=OntologyReviewStatus.PROPOSED,
            )
            self.session.add(node)
            node_by_key[candidate.canonical_name] = node
            created_nodes.append(node)

        candidate_by_key = {candidate.canonical_name: candidate for candidate in candidates}
        all_candidate_nodes = [
            candidate_by_key.get(node.canonical_name)
            or TermCandidate(
                term=node.name,
                canonical_name=node.canonical_name,
                score=float(node.confidence or 0),
                source_asset_id=node.source_asset_id or "",
                source_version_id=node.source_version_id or "",
            )
            for node in node_by_key.values()
        ]
        from app.services.knowledge_llm import merge_relation_specs

        relation_specs = merge_relation_specs(
            outcome.llm_relation_specs,
            cooccurrence_relations(
                documents,
                all_candidate_nodes,
                max_relations=payload.max_relations,
            ),
            limit=payload.max_relations,
            valid_keys={node.canonical_name for node in all_candidate_nodes},
        )

        existing_relations = (
            await self.session.scalars(
                select(OntologyRelation).where(
                    OntologyRelation.ontology_version_id == version.version_id
                )
            )
        ).all()
        relation_keys = {
            (
                relation.source_node_id,
                relation.target_node_id,
                relation.relation_type,
            )
            for relation in existing_relations
        }
        created_relations: list[OntologyRelation] = []
        for spec in relation_specs:
            source = node_by_key[spec["source"].canonical_name]
            target = node_by_key[spec["target"].canonical_name]
            relation_type = spec["relation_type"]
            key = (source.node_id, target.node_id, relation_type)
            reverse_key = (target.node_id, source.node_id, relation_type)
            if key in relation_keys or reverse_key in relation_keys:
                continue
            spec_confidence = spec.get("confidence")
            confidence = (
                spec_confidence
                if spec_confidence is not None
                else min(0.9, 0.45 + spec["score"] * 0.015)
            )
            relation = OntologyRelation(
                relation_id=new_business_id("rel"),
                ontology_version_id=version.version_id,
                source_node_id=source.node_id,
                target_node_id=target.node_id,
                relation_type=relation_type,
                description=_RELATION_TYPE_NAMES.get(relation_type, relation_type),
                properties_json={
                    "cooccurrence_count": spec["count"],
                    "extraction_score": spec["score"],
                    "min_distance": spec["distance"],
                    "extraction_method": spec.get("extraction_method", "rule"),
                },
                evidence_json=spec["evidence"],
                confidence=Decimal(str(round(confidence, 4))),
                review_status=OntologyReviewStatus.PROPOSED,
            )
            self.session.add(relation)
            relation_keys.add(key)
            created_relations.append(relation)

        version.status = OntologyVersionStatus.IN_REVIEW
        channel_meta: dict[str, Any] = {"extraction_channel": outcome.channel}
        if outcome.fallback_reason:
            channel_meta["extraction_fallback_reason"] = outcome.fallback_reason
        if outcome.model:
            channel_meta["extraction_model"] = outcome.model
        version.metadata_json = {
            **dict(version.metadata_json or {}),
            "last_extracted_by": username,
            "last_extracted_at": datetime.now(timezone.utc).isoformat(),
            **channel_meta,
        }
        await self.session.flush()
        # ``updated_at`` is populated by the database and may be expired after
        # flush.  Refresh before the API serializer reads it.
        await self.session.refresh(version)
        return version, created_nodes, created_relations, len(created_nodes), len(created_relations)

    async def review_node(
        self,
        node_id: str,
        decision: str,
        *,
        username: str,
        reason: str | None,
    ) -> OntologyNode:
        node = await self.session.scalar(
            select(OntologyNode).where(OntologyNode.node_id == node_id)
        )
        if node is None:
            raise AppException(
                code=ONTOLOGY_NODE_NOT_FOUND,
                message=f"本体节点 {node_id} 不存在",
                http_status=200,
            )
        await self._ensure_reviewable(node.ontology_version_id)
        node.review_status = decision
        node.reviewed_by = username
        node.reviewed_at = datetime.now(timezone.utc)
        node.properties_json = {
            **dict(node.properties_json or {}),
            "review_reason": reason,
        }
        await self.session.flush()
        await self.session.refresh(node)
        return node

    async def review_relation(
        self,
        relation_id: str,
        decision: str,
        *,
        username: str,
        reason: str | None,
    ) -> OntologyRelation:
        relation = await self.session.scalar(
            select(OntologyRelation).where(OntologyRelation.relation_id == relation_id)
        )
        if relation is None:
            raise AppException(
                code=ONTOLOGY_RELATION_NOT_FOUND,
                message=f"本体关系 {relation_id} 不存在",
                http_status=200,
            )
        await self._ensure_reviewable(relation.ontology_version_id)
        relation.review_status = decision
        relation.reviewed_by = username
        relation.reviewed_at = datetime.now(timezone.utc)
        relation.properties_json = {
            **dict(relation.properties_json or {}),
            "review_reason": reason,
        }
        await self.session.flush()
        await self.session.refresh(relation)
        return relation

    async def _ensure_reviewable(self, version_id: str) -> OntologyVersion:
        version = await self.get_ontology_version(version_id)
        if version.status not in (OntologyVersionStatus.DRAFT, OntologyVersionStatus.IN_REVIEW):
            raise AppException(
                code=ONTOLOGY_REVIEW_INVALID,
                message=f"本体版本状态 {version.status} 不允许审核",
                http_status=200,
            )
        return version

    async def publish_ontology(
        self,
        version_id: str,
        *,
        username: str,
    ) -> tuple[OntologyVersion, dict[str, int]]:
        version = await self.get_ontology_version(version_id)
        if version.status not in (OntologyVersionStatus.DRAFT, OntologyVersionStatus.IN_REVIEW):
            raise AppException(
                code=ONTOLOGY_REVIEW_INVALID,
                message=f"本体版本状态 {version.status} 不允许发布",
                http_status=200,
            )
        nodes = await self.list_ontology_nodes(version_id)
        relations = await self.list_ontology_relations(version_id)
        if any(node.review_status == OntologyReviewStatus.PROPOSED for node in nodes):
            raise AppException(
                code=ONTOLOGY_NOT_PUBLISHABLE,
                message="仍有未审核节点，禁止发布本体",
                http_status=200,
            )
        if any(relation.review_status == OntologyReviewStatus.PROPOSED for relation in relations):
            raise AppException(
                code=ONTOLOGY_NOT_PUBLISHABLE,
                message="仍有未审核关系，禁止发布本体",
                http_status=200,
            )
        if not any(node.review_status == OntologyReviewStatus.APPROVED for node in nodes):
            raise AppException(
                code=ONTOLOGY_NOT_PUBLISHABLE,
                message="本体至少需要一个已审核通过的节点",
                http_status=200,
            )

        previous_versions = (
            await self.session.scalars(
                select(OntologyVersion).where(
                    OntologyVersion.name == version.name,
                    OntologyVersion.status == OntologyVersionStatus.PUBLISHED,
                    OntologyVersion.version_id != version.version_id,
                )
            )
        ).all()
        for previous in previous_versions:
            previous.status = OntologyVersionStatus.RETIRED

        version.status = OntologyVersionStatus.PUBLISHED
        version.reviewed_by = username
        version.reviewed_at = datetime.now(timezone.utc)
        version.published_by = username
        version.published_at = datetime.now(timezone.utc)
        await self.session.flush()
        await self.session.refresh(version)
        return version, {
            "approved_nodes": sum(
                node.review_status == OntologyReviewStatus.APPROVED for node in nodes
            ),
            "rejected_nodes": sum(
                node.review_status == OntologyReviewStatus.REJECTED for node in nodes
            ),
            "approved_relations": sum(
                relation.review_status == OntologyReviewStatus.APPROVED
                for relation in relations
            ),
            "rejected_relations": sum(
                relation.review_status == OntologyReviewStatus.REJECTED
                for relation in relations
            ),
        }

    # 查询感知路由的生产化实现（口径与 R-KN-07 路由评测一致）：查询的字符
    # 二元组被某资产标题覆盖率 >= 0.5 → title（纯词法，抑制图扩展）；否则 →
    # entity/multihop（词法 + 图扩展）。评测结论：无单一配置全能，title 型
    # 走 BM25、实体/多跳走图扩展显著优于全量无差别混合。
    TITLE_ROUTE_COVERAGE = 0.5

    async def search(
        self,
        payload: KnowledgeSearchRequest,
        *,
        township_scope: str | None = None,
    ) -> tuple[
        str,
        str | None,
        list[SearchHitData],
        dict[str, Any] | None,
        dict[str, Any] | None,
    ]:
        ontology = None
        if payload.ontology_version_id:
            ontology = await self.get_ontology_version(payload.ontology_version_id)
            if ontology.status != OntologyVersionStatus.PUBLISHED:
                raise AppException(
                    code=ONTOLOGY_REVIEW_INVALID,
                    message="多跳检索只允许使用已发布本体",
                    http_status=200,
                )
        else:
            ontology = await self.session.scalar(
                select(OntologyVersion)
                .where(OntologyVersion.status == OntologyVersionStatus.PUBLISHED)
                .order_by(OntologyVersion.published_at.desc())
                .limit(1)
            )

        # 政策时点门控（R-KN-12）：指定 as_of 时不再锁定 current_version，
        # 加载资产全部版本后按 [valid_from, valid_to) 选版；未指定时保持
        # 原口径（仅现行版本参与检索），行为完全不变。
        as_of = normalize_as_of(getattr(payload, "as_of", None))
        if as_of is None:
            conditions = [
                KnowledgeAsset.status == KnowledgeAssetStatus.ACTIVE,
                KnowledgeAsset.current_version == KnowledgeAssetVersion.version_no,
            ]
        else:
            conditions = [KnowledgeAsset.status == KnowledgeAssetStatus.ACTIVE]
        if payload.asset_types:
            conditions.append(KnowledgeAsset.asset_type.in_(payload.asset_types))
        if township_scope:
            conditions.append(KnowledgeAsset.township == township_scope)

        rows = (
            await self.session.execute(
                select(KnowledgeAssetVersion, KnowledgeAsset)
                .join(
                    KnowledgeAsset,
                    KnowledgeAsset.asset_id == KnowledgeAssetVersion.asset_id,
                )
                .where(*conditions)
                .order_by(KnowledgeAsset.updated_at.desc())
                .limit(1000)
            )
        ).all()
        excluded_records: list[dict[str, Any]] = []
        as_of_rows: list[tuple[KnowledgeAssetVersion, KnowledgeAsset, str]]
        if as_of is None:
            as_of_rows = [(version, asset, "current") for version, asset in rows]
        else:
            as_of_rows = _select_versions_as_of(rows, as_of, excluded_records)
        documents = [
            DocumentCandidate(
                asset_id=asset.asset_id,
                asset_version_id=asset_version.version_id,
                title=asset.title,
                # 剥离 PDF 区域标记（〔p38-r1149:text〕）：打分、snippet、回溯
                # 必须同口径——标记把"面积"切成"面|积"会漏计词频、污染模型
                # 证据、且逐字回溯必然失败（2026-11-15 实测）。
                text=re.sub(
                    r"〔[^〕]*〕",
                    " ",
                    asset_version.content_text
                    or json.dumps(asset_version.content_json or {}, ensure_ascii=False),
                ),
                asset_type=asset.asset_type,
                source_uri=asset.source_uri,
                standard_codes=list(asset.standard_codes or []),
                asset_attributes=dict(asset.attributes_json or {}),
            )
            for asset_version, asset, _validity_state in as_of_rows
        ]
        if payload.standard_codes:
            required = set(payload.standard_codes)
            documents = [
                doc for doc in documents if required.intersection(doc.standard_codes)
            ]

        # auto 路由：title 型抑制图扩展（纯词法），entity/multihop 保留图扩展。
        # 决策原因随响应返回，便于审计与演示"为什么这么路由"。
        graph_boost_enabled = True
        route_decision: dict[str, Any] | None = None
        if getattr(payload, "retrieval_mode", "lexical") == "auto":
            route, reason = detect_query_route(payload.query, documents)
            graph_boost_enabled = route != "title"
            route_decision = {
                "route": route,
                "reason": reason,
                "graph_boost_enabled": graph_boost_enabled,
                "ontology_available": ontology is not None,
            }

        nodes: list[OntologyNode] = []
        relations: list[OntologyRelation] = []
        if ontology is not None:
            nodes = await self.list_ontology_nodes(ontology.version_id)
            relations = await self.list_ontology_relations(ontology.version_id)
        node_by_id = {node.node_id: node for node in nodes}
        version_by_id = {
            version.version_id: version for version, _asset, _state in as_of_rows
        }
        state_by_version = {
            version.version_id: state for version, _asset, state in as_of_rows
        }
        rank_mode = "lex_graph" if graph_boost_enabled else "pure_lexical"
        ranked_documents = rank_documents(
            payload.query,
            documents,
            nodes,
            relations,
            mode=rank_mode,
            hop_depth=payload.hop_depth,
            graph_weight=3.0,
        )

        hits: list[SearchHitData] = []
        for candidate in ranked_documents:
            document = candidate.document
            path_steps = candidate.path
            relation_ids = {
                step["relation_id"] for step in path_steps
            }
            hop_count = max(candidate.node_depth.values(), default=0)
            citations = [
                f"{document.title} [{document.asset_version_id}]"
            ]
            for step in path_steps:
                source_node = node_by_id.get(step["source_node_id"])
                target_node = node_by_id.get(step["target_node_id"])
                citations.append(
                    f"{source_node.name if source_node else step['source_node_id']} "
                    f"-[{step['relation_type']}]-> "
                    f"{target_node.name if target_node else step['target_node_id']}"
                )
            version_row = version_by_id[document.asset_version_id]
            hits.append(
                SearchHitData(
                    asset_id=document.asset_id,
                    asset_version_id=document.asset_version_id,
                    title=document.title,
                    asset_type=document.asset_type,
                    source_uri=document.source_uri,
                    score=candidate.score,
                    snippet=candidate.snippet,
                    matched_node_ids=sorted(
                        {node.node_id for node in candidate.matched_nodes}
                    ),
                    matched_relation_ids=sorted(relation_ids),
                    hop_count=hop_count,
                    path=path_steps,
                    citations=citations,
                    version_no=version_row.version_no,
                    valid_from=version_row.valid_from,
                    valid_to=version_row.valid_to,
                    validity_state=state_by_version.get(document.asset_version_id),
                    superseded_by=(document.asset_attributes or {}).get(
                        "superseded_by"
                    ),
                )
            )

        hybrid_applied = False
        if getattr(payload, "retrieval_mode", "lexical") == "hybrid":
            hits, hybrid_applied = await self._hybrid_reorder(
                payload.query, documents, hits, payload.limit
            )
        # 年份+指标口径感知重排（P1-4）：在词法/图/稠密融合排序之后做确定性
        # 加成——"2019 年数据"优先 2020 年公报、"面积比例"优先面积口径。
        # 只调顺序与分值，不增删命中；理由逐条留痕进 route_decision 可审计。
        rerank_info: dict[str, Any] | None = None
        if getattr(payload, "retrieval_mode", "lexical") in ("lexical", "auto", "hybrid"):
            doc_text_by_version = {
                doc.asset_version_id: doc.text for doc in documents
            }
            hits, rerank_info = _year_metric_rerank(payload.query, hits, doc_text_by_version)
            if rerank_info is not None and rerank_info.get("applied"):
                if route_decision is None:
                    route_decision = {}
                route_decision["year_metric_rerank"] = rerank_info
        mode = ("hybrid_" if hybrid_applied else "") + (
            "ontology_graph" if ontology is not None else "keyword"
        )
        if route_decision and route_decision.get("route"):
            mode = f"{mode}_auto_{route_decision['route']}"

        # 时点提示语（R-KN-12）：相关资产在库内无该时点有效版本时如实说明，
        # 绝不回退现行版本——这是"历史可查询、版本可解释、结论可追责"的底线。
        as_of_info: dict[str, Any] | None = None
        if as_of is not None:
            notice = None
            if excluded_records:
                shown = [record["title"] for record in excluded_records[:3]]
                names = "、".join(shown)
                if len(excluded_records) > len(shown):
                    names += f" 等 {len(excluded_records)} 个资产"
                as_of_text = f"{as_of.astimezone(_BEIJING_TZ):%Y-%m-%d %H:%M}（北京时间）"
                has_effective = any(
                    state == "effective" for _v, _a, state in as_of_rows
                )
                if has_effective:
                    notice = (
                        f"时点 {as_of_text}：{names} 在库内没有该时点的有效版本，"
                        "已如实排除，不回退现行版本。"
                    )
                else:
                    notice = (
                        f"库内未收录 {as_of_text} 时点的有效政策版本"
                        f"（涉及：{names}）；已如实排除，不回退现行版本。"
                    )
            as_of_info = {
                "as_of": as_of,
                "notice": notice,
                "excluded": excluded_records,
            }
        return (
            mode,
            ontology.version_id if ontology is not None else None,
            hits[: payload.limit],
            route_decision,
            as_of_info,
        )

    async def _hybrid_reorder(
        self,
        query: str,
        documents: list[DocumentCandidate],
        hits: list[SearchHitData],
        limit: int,
    ) -> tuple[list[SearchHitData], bool]:
        """RRF 融合词法/图排序与 BGE-M3 稠密排序；任何失败回退原排序（尽力而为）。"""
        import asyncio

        from app.services.knowledge_embed import HYBRID_INDEX, embed_texts, rrf_fuse

        docs = [(d.asset_id, d.asset_version_id, d.title, d.text) for d in documents]
        try:
            ready = await asyncio.to_thread(HYBRID_INDEX.ensure, docs)
            if not ready:
                return hits[:limit], False
            qvec = (await asyncio.to_thread(embed_texts, [query]))[0]
            dense = await asyncio.to_thread(HYBRID_INDEX.rank_assets, qvec)
        except Exception:
            return hits[:limit], False
        lexical = [h.asset_id for h in hits]
        fused = rrf_fuse([lexical, dense])
        order = {asset_id: idx for idx, asset_id in enumerate(fused)}
        reordered = sorted(hits, key=lambda h: order.get(h.asset_id, len(order)))
        return reordered[:limit], True

    async def answer_question(
        self,
        payload: KnowledgeQARequest,
        *,
        township_scope: str | None = None,
        llm_client: Any | None = None,
        recorder: Any | None = None,
    ) -> Any:
        """检索-生成问答：先检索后生成，模型只允许依据检索证据作答。

        未配 LLM 客户端时抛 ``KNOWLEDGE_QA_NOT_CONFIGURED``；模型调用失败时
        降级为确定性证据列表输出（channel="degraded"），绝不伪装成模型结论。
        传入 ``recorder``（RunTraceRecorder）时，检索/模型/审计/回溯四步按
        真实发生顺序记录哈希步骤（R-KN-14 统一 run trace）。
        返回 ``knowledge_llm.EvidenceQAResult``。
        """
        from app.services.knowledge_llm import (
            EvidenceQAResult,
            LLMChannelError,
            answer_question_with_evidence,
            build_evidence_payload,
            verify_evidence_traceability,
        )
        from app.services.knowledge_run_trace import truncate_text as truncate_for_trace

        if llm_client is None:
            raise AppException(
                code=KNOWLEDGE_QA_NOT_CONFIGURED,
                message="生成式问答未配置 LLM 端点（KNOWLEDGE_LLM_*），检索通道仍可用",
                http_status=200,
            )
        retrieval_input = {
            "query": payload.query,
            "retrieval_mode": getattr(payload, "retrieval_mode", "lexical"),
            "hop_depth": payload.hop_depth,
            "limit": payload.limit,
            "ontology_version_id": payload.ontology_version_id,
            "as_of": (
                payload.as_of.astimezone(timezone(timedelta(hours=8))).isoformat()
                if getattr(payload, "as_of", None)
                else None
            ),
        }
        retrieval_seq = None
        if recorder is not None:
            retrieval_seq = recorder.start_step(
                "retrieval",
                "knowledge.search",
                input=retrieval_input,
                tool_version="knowledge-service",
            )
        mode, ontology_version_id, hits, route_decision, as_of_info = await self.search(
            KnowledgeSearchRequest(
                query=payload.query,
                ontology_version_id=payload.ontology_version_id,
                hop_depth=payload.hop_depth,
                limit=payload.limit,
                retrieval_mode=getattr(payload, "retrieval_mode", "lexical"),
                as_of=getattr(payload, "as_of", None),
            ),
            township_scope=township_scope,
        )
        if recorder is not None and retrieval_seq is not None:
            recorder.finish_step(
                retrieval_seq,
                output={
                    "mode": mode,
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
                },
                output_summary=f"检索命中 {len(hits)} 条（mode={mode}）",
                refs={
                    "asset_version_ids": [hit.asset_version_id for hit in hits],
                    "ontology_version_id": ontology_version_id,
                },
            )
        search_payload = {
            "mode": mode,
            "results": [
                {
                    "title": hit.title,
                    "asset_version_id": hit.asset_version_id,
                    "hop_count": hit.hop_count,
                    "snippet": hit.snippet,
                    "citations": hit.citations,
                    # 时效标注（R-KN-12）：模型可见的证据携带版本区间与时点状态，
                    # 回答政策问题时必须落到"当时有效的版本"上。
                    "validity": (
                        {
                            "version_no": hit.version_no,
                            "valid_from": (
                                hit.valid_from.isoformat() if hit.valid_from else None
                            ),
                            "valid_to": (
                                hit.valid_to.isoformat() if hit.valid_to else None
                            ),
                            "validity_state": hit.validity_state,
                            "superseded_by": hit.superseded_by,
                        }
                        if hit.validity_state
                        in ("effective", "unversioned")
                        else None
                    ),
                }
                for hit in hits
            ],
        }
        if as_of_info:
            search_payload["as_of_context"] = {
                "as_of": as_of_info["as_of"].isoformat(),
                "notice": as_of_info.get("notice"),
            }
        model_input = {
            "question": payload.query,
            "evidence": build_evidence_payload(search_payload),
            "as_of_context": search_payload.get("as_of_context"),
        }
        model_seq = None
        if recorder is not None:
            model_seq = recorder.start_step(
                "model",
                "knowledge.answer_question_with_evidence",
                input=model_input,
                tool_version=getattr(llm_client, "model", None),
            )
        try:
            outcome = await answer_question_with_evidence(
                complete=llm_client.complete,
                question=payload.query,
                search_payload=search_payload,
            )
            if recorder is not None and model_seq is not None:
                recorder.finish_step(
                    model_seq,
                    output={
                        "answer": outcome.answer,
                        "insufficient_evidence": outcome.insufficient_evidence,
                        "model_declared_cited": outcome.model_declared_cited or [],
                    },
                    output_summary=truncate_for_trace(outcome.answer, 200),
                    refs={"cited_indexes": outcome.cited_indexes},
                )
        except LLMChannelError as exc:
            if recorder is not None and model_seq is not None:
                recorder.finish_step(
                    model_seq,
                    output={"answer": None, "model_declared_cited": []},
                    status="failed",
                    error=str(exc),
                    output_summary="模型调用失败（降级输出）",
                )
            # 降级输出的编号用 [证据N]（非 [c:n]）——[c:n] 是模型引用专用语法，
            # 降级路径没有模型引用，cited_indexes 为空必须与正文形态一致，
            # 否则审计会出现"正文有 [c:n] 但引用集为空"的自相矛盾。
            evidence_lines = [
                f"[证据{index}] {hit.title}：{hit.snippet[:160]}"
                for index, hit in enumerate(hits[:5], start=1)
            ]
            degraded_answer = (
                "模型调用失败，以下为检索通道返回的原始证据（未生成模型结论，"
                "不作为政策依据；[证据N] 为检索通道编号，非模型引用标注）：\n"
                + ("\n".join(evidence_lines) if evidence_lines else "（无检索命中）")
            )
            return EvidenceQAResult(
                answer=degraded_answer,
                insufficient_evidence=True,
                mode=mode,
                ontology_version_id=ontology_version_id,
                hits=hits,
                cited_indexes=[],
                model=getattr(llm_client, "model", None),
                fallback_reason=str(exc),
                channel="degraded",
                model_declared_cited=[],
                as_of=(as_of_info or {}).get("as_of"),
                as_of_notice=(as_of_info or {}).get("notice"),
            )
        # 引用逐字回溯（确定性）：每条模型可见证据的原文片段，要能在对应资产
        # 版本（标题 + 正文/JSON 兜底）中逐字找到；回溯率是决策链路可溯源的
        # 硬指标。回溯失败不阻断回答，只如实记录进审计。
        citation_audit = dict(outcome.citation_audit or {})
        evidence_payload = build_evidence_payload(search_payload)
        audit_seq = None
        if recorder is not None:
            audit_seq = recorder.start_step(
                "audit",
                "knowledge.audit_citation_support",
                input={
                    "answer": outcome.answer,
                    "evidence": evidence_payload,
                    "cited_indexes": outcome.cited_indexes,
                },
            )
        traceability_seq = None
        if recorder is not None:
            traceability_seq = recorder.start_step(
                "traceability",
                "knowledge.verify_evidence_traceability",
                input={
                    "evidence": evidence_payload,
                    "cited_indexes": outcome.cited_indexes,
                    "version_ids": sorted({hit.asset_version_id for hit in hits}),
                },
            )
        audit_done = False
        trace_done = False
        try:
            version_ids = {hit.asset_version_id for hit in hits}
            text_by_version: dict[str, str] = {}
            if version_ids:
                rows = await self.session.execute(
                    select(KnowledgeAssetVersion, KnowledgeAsset)
                    .join(
                        KnowledgeAsset,
                        KnowledgeAsset.asset_id == KnowledgeAssetVersion.asset_id,
                    )
                    .where(KnowledgeAssetVersion.version_id.in_(version_ids))
                )
                for version_row, asset_row in rows.all():
                    content = version_row.content_text or json.dumps(
                        version_row.content_json or {}, ensure_ascii=False
                    )
                    # 剥离 PDF 区域标记（〔p38-r1149:text〕）——聚焦摘要生成于
                    # 去标记文本，回溯比对必须同口径，否则"面|积"被标记切断
                    # 导致 76.6% 段落逐字回溯必然失败（2026-11-15 实测）。
                    content_clean = re.sub(r"〔[^〕]*〕", " ", content)
                    text_by_version[version_row.version_id] = (
                        f"{asset_row.title} {content_clean}"
                    )
            if recorder is not None and audit_seq is not None:
                # 存基础审计（剥掉 model_declared/effective/declared_vs_effective——
                # 这三个是回答链路的后处理字段，回放复算的对象是 audit_citation_support
                # 的直接返回，口径必须一致才能逐哈希比对）。
                audit_view = {
                    key: value
                    for key, value in citation_audit.items()
                    if key
                    not in (
                        "traceability",
                        "model_declared_cited",
                        "effective_cited",
                        "declared_vs_effective",
                    )
                }
                recorder.finish_step(
                    audit_seq,
                    output=audit_view,
                    output_summary=f"audit status={audit_view.get('status')} support_ratio={audit_view.get('support_ratio')}",
                )
                audit_done = True
            citation_audit["traceability"] = verify_evidence_traceability(
                evidence_payload,
                text_by_version,
                cited_indexes=outcome.cited_indexes,
            )
            if recorder is not None and traceability_seq is not None:
                recorder.finish_step(
                    traceability_seq,
                    output=citation_audit["traceability"],
                    output_summary=f"cited_trace={(citation_audit['traceability'].get('cited_evidence_traceability') or {}).get('ratio')}",
                    refs={"version_ids": sorted(version_ids)},
                )
                trace_done = True
        except Exception as exc:  # 回溯链路异常不阻断问答，只留痕
            citation_audit["traceability_error"] = str(exc)
            if recorder is not None:
                for seq, done in ((audit_seq, audit_done), (traceability_seq, trace_done)):
                    if seq is not None and not done:
                        recorder.finish_step(
                            seq,
                            output={"error": str(exc)},
                            status="failed",
                            error=str(exc),
                            output_summary="审计/回溯异常（不阻断回答）",
                        )
        return EvidenceQAResult(
            answer=outcome.answer,
            insufficient_evidence=outcome.insufficient_evidence,
            mode=mode,
            ontology_version_id=ontology_version_id,
            hits=hits,
            cited_indexes=outcome.cited_indexes,
            model=getattr(llm_client, "model", None),
            fallback_reason=None,
            channel="llm",
            citation_audit=citation_audit,
            route_decision=route_decision,
            model_declared_cited=outcome.model_declared_cited or [],
            as_of=(as_of_info or {}).get("as_of"),
            as_of_notice=(as_of_info or {}).get("notice"),
        )

    async def create_decision(
        self,
        payload: DecisionCreate,
        *,
        username: str,
        township_scope: str | None = None,
    ) -> DecisionTrace:
        evidence_payload = list(payload.evidence)
        search_meta: dict[str, Any] = {}
        if not evidence_payload:
            _mode, ontology_version_id, hits, _route, _as_of_info = await self.search(
                KnowledgeSearchRequest(
                    query=payload.question,
                    ontology_version_id=payload.ontology_version_id,
                    hop_depth=payload.hop_depth,
                    limit=10,
                ),
                township_scope=township_scope,
            )
            search_meta = {
                "search_mode": _mode,
                "ontology_version_id": ontology_version_id,
                "result_count": len(hits),
            }
            # A decision trace is a path-shaped artifact: keep direct matches
            # ahead of bridge documents so readers can follow the evidence
            # chain instead of seeing it reordered by a question-specific
            # lexical score.
            for hit in sorted(
                hits,
                key=lambda item: (item.hop_count, -item.score, item.title),
            ):
                evidence_payload.append(
                    DecisionEvidenceIn(
                        asset_id=hit.asset_id,
                        asset_version_id=hit.asset_version_id,
                        relation_id=(
                            hit.matched_relation_ids[0]
                            if hit.matched_relation_ids
                            else None
                        ),
                        hop_no=hit.hop_count,
                        citation_text=hit.citations[0]
                        if hit.citations
                        else hit.snippet or hit.title,
                        source_uri=hit.source_uri,
                        score=hit.score,
                        metadata={
                            "citations": hit.citations,
                            "path": hit.path,
                            "matched_node_ids": hit.matched_node_ids,
                        },
                    )
                )

        await self._ensure_evidence_scope(evidence_payload, township_scope)

        trace = DecisionTrace(
            trace_id=new_business_id("dtr"),
            run_id=payload.run_id,
            question=payload.question,
            answer_summary=payload.answer_summary,
            status=(
                DecisionTraceStatus.COMPLETED
                if evidence_payload
                else DecisionTraceStatus.INSUFFICIENT_EVIDENCE
            ),
            ontology_version_id=payload.ontology_version_id,
            policy_version=payload.policy_version,
            metadata_json={
                **dict(payload.metadata),
                **search_meta,
                "township": township_scope,
            },
            created_by=username,
        )
        self.session.add(trace)
        # The evidence rows reference trace_id through a plain FK, not an ORM
        # relationship, so persist the trace first to guarantee insert order.
        await self.session.flush()
        for rank, item in enumerate(evidence_payload, start=1):
            self.session.add(
                DecisionEvidence(
                    evidence_id=new_business_id("evd"),
                    trace_id=trace.trace_id,
                    rank_no=rank,
                    asset_id=item.asset_id,
                    asset_version_id=item.asset_version_id,
                    node_id=item.node_id,
                    relation_id=item.relation_id,
                    hop_no=item.hop_no,
                    citation_text=item.citation_text,
                    source_uri=item.source_uri,
                    score=Decimal(str(round(item.score, 6))),
                    metadata_json=dict(item.metadata),
                )
            )
        await self.session.flush()
        return trace

    async def _ensure_evidence_scope(
        self,
        evidence: list[DecisionEvidenceIn],
        township_scope: str | None,
    ) -> None:
        """Reject direct evidence references outside an operator's township."""
        if not township_scope or not evidence:
            return

        version_ids = {
            item.asset_version_id
            for item in evidence
            if item.asset_version_id
        }
        asset_ids = {
            item.asset_id
            for item in evidence
            if item.asset_id
        }

        if version_ids:
            version_rows = (
                await self.session.execute(
                    select(KnowledgeAssetVersion, KnowledgeAsset)
                    .join(
                        KnowledgeAsset,
                        KnowledgeAsset.asset_id == KnowledgeAssetVersion.asset_id,
                    )
                    .where(KnowledgeAssetVersion.version_id.in_(version_ids))
                )
            ).all()
            found_versions = {
                asset_version.version_id for asset_version, _asset in version_rows
            }
            missing_versions = sorted(version_ids - found_versions)
            if missing_versions:
                raise AppException(
                    code=ASSET_VERSION_NOT_FOUND,
                    message=f"知识资产版本不存在: {', '.join(missing_versions)}",
                    http_status=200,
                )
            if any(
                asset.township and asset.township != township_scope
                for _version, asset in version_rows
            ):
                raise AppException(
                    code=ErrorCode.FORBIDDEN,
                    message="决策证据包含其他辖区知识资产",
                    http_status=403,
                )

        # Versioned evidence was already checked through the joined asset row.
        # Only query assets referenced without an explicit version.
        versioned_asset_ids = {
            item.asset_id
            for item in evidence
            if item.asset_id and item.asset_version_id
        }
        asset_only_ids = asset_ids - versioned_asset_ids
        if asset_only_ids:
            assets = (
                await self.session.scalars(
                    select(KnowledgeAsset).where(
                        KnowledgeAsset.asset_id.in_(asset_only_ids)
                    )
                )
            ).all()
            found_assets = {asset.asset_id for asset in assets}
            missing_assets = sorted(asset_only_ids - found_assets)
            if missing_assets:
                raise AppException(
                    code=ASSET_NOT_FOUND,
                    message=f"知识资产不存在: {', '.join(missing_assets)}",
                    http_status=200,
                )
            # township=None denotes county-level shared knowledge and is
            # intentionally available to every township operator.
            if any(
                asset.township and asset.township != township_scope
                for asset in assets
            ):
                raise AppException(
                    code=ErrorCode.FORBIDDEN,
                    message="决策证据包含其他辖区知识资产",
                    http_status=403,
                )

    async def get_decision(self, trace_id: str) -> tuple[DecisionTrace, list[DecisionEvidence]]:
        trace = await self.session.scalar(
            select(DecisionTrace).where(DecisionTrace.trace_id == trace_id)
        )
        if trace is None:
            raise AppException(
                code=DECISION_TRACE_NOT_FOUND,
                message=f"决策轨迹 {trace_id} 不存在",
                http_status=200,
            )
        evidence = (
            await self.session.scalars(
                select(DecisionEvidence)
                .where(DecisionEvidence.trace_id == trace_id)
                .order_by(DecisionEvidence.rank_no)
            )
        ).all()
        return trace, list(evidence)

    async def list_decisions(
        self,
        *,
        run_id: str | None,
        township_scope: str | None = None,
        page: int,
        page_size: int,
    ) -> tuple[list[DecisionTrace], int]:
        conditions = []
        if run_id:
            conditions.append(DecisionTrace.run_id == run_id)
        if township_scope:
            conditions.append(
                DecisionTrace.metadata_json["township"].astext == township_scope
            )
        total_stmt = select(func.count(DecisionTrace.id))
        stmt = select(DecisionTrace)
        if conditions:
            total_stmt = total_stmt.where(*conditions)
            stmt = stmt.where(*conditions)
        total = int((await self.session.scalar(total_stmt)) or 0)
        rows = (
            await self.session.scalars(
                stmt.order_by(DecisionTrace.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        return list(rows), total


def _entity_type_for_asset(asset_type: str) -> str:
    return {
        KnowledgeAssetType.DOCUMENT: "concept",
        KnowledgeAssetType.TABLE: "metric",
        KnowledgeAssetType.IMAGE: "observation",
        KnowledgeAssetType.EVENT: "event",
        KnowledgeAssetType.TELEMETRY: "measurement",
        KnowledgeAssetType.DATASET: "dataset",
    }.get(asset_type, "concept")


def _matches_terms(value: str, terms: list[str]) -> bool:
    lowered = value.lower()
    return any(term in lowered for term in terms)
