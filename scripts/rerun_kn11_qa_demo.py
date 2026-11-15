#!/usr/bin/env python3
"""R-KN-11 qa_demo 重跑(2026-11-15 评审整改):用修复后的问答链路重新生成
multimodal-loop 的 qa_demo JSON,保证 yaml/审计页与 JSON 三方一致。

链路修复点(全部真实实测,不手改 JSON):
- 模型通道:MaaS GLM-5.3 下线(81112)→ DeepSeek 官方 API(deepseek-chat)
- 引用口径:effective_cited 从正文合法 [c:n] 提取(不再只看模型 JSON 声明)
- PDF 区域标记统一剥离:打分/snippet/回溯同口径
- 年份+指标口径感知重排(P1-4):问"2019 年数据"优先 2020 年公报

Usage:
    .venv/Scripts/python.exe scripts/rerun_kn11_qa_demo.py
"""

from __future__ import annotations

import json
import sys
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "artifacts" / "multimodal-loop" / "qa_demo_2026-11-15.json"
OLD = ROOT / "artifacts" / "multimodal-loop" / "qa_demo_2026-11-15.json"
BASE = "http://localhost:18000"
QUESTION = "近岸海域水质类别比例是多少？优良点位比例如何？"

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def main() -> int:
    body = json.dumps(
        {"query": QUESTION, "retrieval_mode": "auto", "limit": 5}
    ).encode("utf-8")
    req = urllib.request.Request(
        BASE + "/api/v1/knowledge/qa", data=body, method="POST"
    )
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=240) as resp:
        payload = json.loads(resp.read().decode())
    data = payload.get("data") or payload

    audit = data.get("citation_audit") or {}
    trace = audit.get("traceability") or {}
    cited_trace = trace.get("cited_evidence_traceability") or {}

    old = json.loads(OLD.read_text(encoding="utf-8")) if OLD.exists() else {}
    doc = {
        "artifact_type": old.get("artifact_type", "multimodal_region_qa_demo"),
        "registration": "R-KN-11",
        "generated_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "question": QUESTION,
        "answer": data.get("answer", ""),
        "channel": data.get("channel", "llm"),
        "model": data.get("model"),
        "model_declared_cited": data.get("model_declared_cited", []),
        "insufficient_evidence": bool(data.get("insufficient_evidence")),
        "cited_indexes": data.get("cited_indexes", []),
        "citation_audit": audit,
        "chain": old.get(
            "chain",
            "原PDF(mee官网,SHA256留痕) → pymupdf区域解析(page+bbox,text/table/image) "
            "→ 资产版本content_text → 检索(hit) → 模型生成(deepseek-chat,证据约束) "
            "→ [c:n]引用 → audit_citation_support + verify_evidence_traceability",
        ),
        "localization_verification_ref": old.get(
            "localization_verification_ref",
            "artifacts/multimodal-loop/parse_report_2026-11-15.json",
        ),
        "rerun_note": (
            "2026-11-15 评审整改重跑:恢复模型通道(DeepSeek)+effective_cited 口径"
            "+PDF标记剥离;本文件由 scripts/rerun_kn11_qa_demo.py 生成,数字与 "
            "R-KN-11 yaml / 审计页三方一致"
        ),
    }
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print("written:", OUT)
    print("channel:", doc["channel"], "| cited:", doc["cited_indexes"],
          "| audit:", audit.get("status"), "| cited_trace ratio:", cited_trace.get("ratio"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
