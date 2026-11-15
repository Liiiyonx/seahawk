#!/usr/bin/env python3
"""R-KN-12 政策时间旅行：真实验收（对运行中的后端，不改 JSON，不 mock）。

场景（与 scripts/register_standard_clauses.py 登记数据一致）：
- 2024-03-01 命中 2023 修订版《海洋环境保护法》（登记资产，[2024-01-01, 2026-08-15)）
- 2026-08-14 仍命中旧法（交替日之前）
- 2026-08-16 命中 2026《生态环境法典》（valid_from=2026-08-15）
- 2019-01-01 返回"库内未收录该时点版本"，不回退现行版本
- 回归：不指定 as_of 保持现行口径（validity_state=current）

问答级：as_of 注入 as_of_context 与证据 validity 标注；回答引用经
citation_audit 支持校验 + 逐字回溯。

Usage:
    .venv/Scripts/python.exe scripts/as_of_acceptance.py
"""

from __future__ import annotations

import json
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "artifacts" / "knowledge-time-travel" / "as_of_acceptance_2026-11-15.json"
BASE = "http://localhost:18000"

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def post(path: str, body: dict, timeout: int = 240) -> tuple[int, dict]:
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        method="POST",
    )
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:  # 记录失败而非中断
        return exc.code, {"error": str(exc), "body": exc.read().decode()[:500]}


def hit_summary(hit: dict) -> dict:
    return {
        "title": hit.get("title"),
        "asset_version_id": hit.get("asset_version_id"),
        "score": hit.get("score"),
        "version_no": hit.get("version_no"),
        "valid_from": hit.get("valid_from"),
        "valid_to": hit.get("valid_to"),
        "validity_state": hit.get("validity_state"),
        "superseded_by": hit.get("superseded_by"),
    }


def run_search_case(name: str, query: str, as_of: str | None) -> dict:
    body: dict = {"query": query, "retrieval_mode": "lexical", "limit": 8}
    if as_of:
        body["as_of"] = as_of
    http, payload = post("/api/v1/knowledge/search", body)
    data = payload.get("data") or {}
    case = {
        "case": name,
        "query": query,
        "as_of": as_of,
        "http": http,
        "mode": data.get("mode"),
        "hits": [hit_summary(hit) for hit in (data.get("results") or [])],
        "as_of_notice": data.get("as_of_notice"),
        "as_of_excluded": data.get("as_of_excluded"),
    }
    print(f"[search] {name}: http={http} hits={len(case['hits'])} notice={bool(case['as_of_notice'])}")
    return case


def run_qa_case(name: str, query: str, as_of: str | None) -> dict:
    body: dict = {"query": query, "retrieval_mode": "lexical", "limit": 5}
    if as_of:
        body["as_of"] = as_of
    http, payload = post("/api/v1/knowledge/qa", body)
    data = payload.get("data") or {}
    audit = data.get("citation_audit") or {}
    trace = (audit.get("traceability") or {}).get("cited_evidence_traceability") or {}
    case = {
        "case": name,
        "query": query,
        "as_of": as_of,
        "http": http,
        "channel": data.get("channel"),
        "model": data.get("model"),
        "insufficient_evidence": data.get("insufficient_evidence"),
        "cited_indexes": data.get("cited_indexes"),
        "answer": data.get("answer"),
        "as_of_notice": data.get("as_of_notice"),
        "hits": [hit_summary(hit) for hit in (data.get("results") or [])],
        "audit_status": audit.get("status"),
        "cited_traceability_ratio": trace.get("ratio"),
    }
    print(
        f"[qa] {name}: http={http} channel={case['channel']} "
        f"insufficient={case['insufficient_evidence']} cited={case['cited_indexes']} "
        f"trace={case['cited_traceability_ratio']}"
    )
    return case


def main() -> int:
    cases: list[dict] = [
        # 检索级四场景 + 回归
        run_search_case(
            "S1_2024-03-01_命中旧法",
            "海洋环境保护法 2023修订 施行",
            "2024-03-01T00:00:00+08:00",
        ),
        run_search_case(
            "S2_2026-08-14_仍命中旧法",
            "海洋环境保护法 2023修订 施行",
            "2026-08-14T23:59:00+08:00",
        ),
        run_search_case(
            "S3_2026-08-16_命中法典",
            "船舶防污设备 证书",
            "2026-08-16T00:00:00+08:00",
        ),
        run_search_case(
            "S4_2019-01-01_未收录不回退",
            "海洋环境保护法 2023修订 施行",
            "2019-01-01T00:00:00+08:00",
        ),
        run_search_case(
            "S5_回归_无as_of现行口径",
            "海洋环境保护法 2023修订 施行",
            None,
        ),
        # 问答级：时点上下文 + 引用完整性
        run_qa_case(
            "Q1_2026-08-16_法典条款问答",
            "船舶防污设备和证书有什么要求？",
            "2026-08-16T00:00:00+08:00",
        ),
        run_qa_case(
            "Q2_2024-03-01_旧法登记资产问答",
            "2024年海洋环境保护法对船舶有什么要求？",
            "2024-03-01T00:00:00+08:00",
        ),
    ]

    doc = {
        "artifact_type": "policy_time_travel_as_of_acceptance",
        "registration": "R-KN-12",
        "generated_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "backend": BASE,
        "note": (
            "政策时间旅行真实验收：检索按 as_of 时点选版（[valid_from, valid_to) 半开区间），"
            "无该时点有效版本时如实排除并提示，不回退现行版本。"
            "旧法登记资产不含条款原文（登记替代关系用），故 2024-03-01 问答对船舶条款"
            "如实拒答并给出版本说明——诚实边界，不编造历史法条。"
        ),
        "cases": cases,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[saved] {OUT}")

    # 断言式自检（失败退出码非 0，供 CI/答辩前一键复验）
    by_name = {case["case"]: case for case in cases}

    def titles(case):
        return {hit["title"] or "" for hit in case["hits"]}

    checks = {
        "S1_命中旧法": any("海洋环境保护法" in t for t in titles(by_name["S1_2024-03-01_命中旧法"])),
        "S1_旧法state=effective": any(
            hit["validity_state"] == "effective" and hit["superseded_by"] == "EEC-2026"
            for hit in by_name["S1_2024-03-01_命中旧法"]["hits"]
        ),
        "S2_仍命中旧法": any("海洋环境保护法" in t for t in titles(by_name["S2_2026-08-14_仍命中旧法"])),
        "S2_法典被排除": any(
            "生态环境法典" in (rec.get("title") or "")
            for rec in by_name["S2_2026-08-14_仍命中旧法"]["as_of_excluded"] or []
        ),
        "S3_命中法典": any("生态环境法典" in t for t in titles(by_name["S3_2026-08-16_命中法典"])),
        "S3_旧法被排除": any(
            "海洋环境保护法" in (rec.get("title") or "")
            for rec in by_name["S3_2026-08-16_命中法典"]["as_of_excluded"] or []
        ),
        "S4_无版本命中": not any(
            "生态环境法典" in t or "海洋环境保护法" in t
            for t in titles(by_name["S4_2019-01-01_未收录不回退"])
        ),
        "S4_未收录提示": "库内未收录" in (by_name["S4_2019-01-01_未收录不回退"]["as_of_notice"] or ""),
        "S5_现行口径": all(
            hit["validity_state"] == "current"
            for hit in by_name["S5_回归_无as_of现行口径"]["hits"]
        ),
        "Q1_法典问答_引用可回溯": (
            by_name["Q1_2026-08-16_法典条款问答"]["channel"] == "llm"
            and by_name["Q1_2026-08-16_法典条款问答"]["cited_traceability_ratio"] == 1.0
        ),
    }
    failed = [name for name, ok in checks.items() if not ok]
    print("[checks]", json.dumps(checks, ensure_ascii=False, indent=1))
    if failed:
        print("[FAILED]", failed)
        return 1
    print("[ALL PASS] 政策时间旅行四场景 + 回归 + 问答引用链 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
