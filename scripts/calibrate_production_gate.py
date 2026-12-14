"""生产打分口径的冻结 306 题校准（评审提分项5：拒答阈值 + 路由验证）。

本脚本直接调用生产与评测共用的 rank_documents，对冻结 306 题做路由验证、
拒答阈值校准和生产分量表输出；不调用模型。

--corpus-snapshot 可读取完全离线的 JSON：
  {"documents": [...], "nodes": [...], "relations": [...]}
document 字段为 asset_id/asset_version_id/title/text（或 content_text/content_json）/
asset_type/source_uri/standard_codes/asset_attributes；node 字段为 node_id/name/
canonical_name/aliases/review_status/source_version_id；relation 字段为 relation_id/
source_node_id/target_node_id/relation_type/review_status。
不传快照时仅从进程环境变量读取 POSTGRES_HOST/PORT/USER/PASSWORD/DB，默认值为
localhost/5432/seasight/seasight/seasight；本脚本不加载环境文件。
默认写入 production_calibration_306.rank_documents.json，不覆盖冻结旧产物。

用法：
  python scripts/calibrate_production_gate.py --corpus-snapshot corpus.json \
      --ontology-version ont_xxx --out artifacts/new_calibration.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from app.services.knowledge import (  # noqa: E402
    DocumentCandidate,
    detect_query_route,
    rank_documents,
)

AR = ROOT / "artifacts" / "knowledge-retrieval-eval"
BENCH_PATH = AR / "benchmark.json"
OUT = AR / "production_calibration_306.rank_documents.json"
ONTOLOGY_VERSION = "ont_20261025131815_936b3738"


def _json_list(value: Any) -> list:
    if isinstance(value, str):
        return json.loads(value or "[]")
    return list(value or [])


def _snapshot_document(record: dict) -> DocumentCandidate:
    content_json = record.get("content_json") or {}
    if isinstance(content_json, str):
        content_json = json.loads(content_json or "{}") or {}
    text = record.get("text")
    if text is None:
        text = record.get("content_text")
    if not text:
        text = json.dumps(content_json, ensure_ascii=False)
    return DocumentCandidate(
        asset_id=record["asset_id"],
        asset_version_id=record["asset_version_id"],
        title=record["title"],
        # Match KnowledgeService.search's PDF-region cleanup before scoring.
        text=re.sub(r"〔[^〕]*〕", " ", text),
        asset_type=record.get("asset_type") or "document",
        source_uri=record.get("source_uri"),
        standard_codes=_json_list(record.get("standard_codes")),
        asset_attributes=record.get("asset_attributes") or record.get("attributes_json") or {},
    )


def load_snapshot(path: Path) -> tuple[list[DocumentCandidate], list, list]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    documents = [_snapshot_document(record) for record in payload["documents"]]
    nodes = [
        SimpleNamespace(
            node_id=record["node_id"],
            name=record["name"],
            canonical_name=record.get("canonical_name") or record["name"],
            aliases=_json_list(record.get("aliases")),
            review_status=record.get("review_status", "proposed"),
            source_version_id=record.get("source_version_id"),
        )
        for record in payload["nodes"]
    ]
    relations = [
        SimpleNamespace(
            relation_id=record["relation_id"],
            source_node_id=record["source_node_id"],
            target_node_id=record["target_node_id"],
            relation_type=record["relation_type"],
            review_status=record.get("review_status", "proposed"),
        )
        for record in payload["relations"]
    ]
    return documents, nodes, relations


async def load_corpus_and_ontology(
    *,
    corpus_snapshot: Path | None = None,
    ontology_version: str = ONTOLOGY_VERSION,
) -> tuple[list[DocumentCandidate], list, list]:
    if corpus_snapshot is not None:
        return load_snapshot(corpus_snapshot)

    import asyncpg

    conn = await asyncpg.connect(
        host=os.environ.get("POSTGRES_HOST", "localhost"),
        port=int(os.environ.get("POSTGRES_PORT", "5432")),
        user=os.environ.get("POSTGRES_USER", "seasight"),
        password=os.environ.get("POSTGRES_PASSWORD", "seasight"),
        database=os.environ.get("POSTGRES_DB", "seasight"),
    )
    try:
        rows = await conn.fetch(
            """
            select a.asset_id, a.title, a.asset_type, a.source_uri, a.standard_codes,
                   a.attributes_json, v.version_id, v.content_text, v.content_json
            from t_knowledge_asset a
            join t_knowledge_asset_version v
              on v.asset_id = a.asset_id and v.version_no = a.current_version
            where a.status = 'active' and a.asset_id not like 'ast_20261114%'
            order by a.asset_id
            """
        )
        documents = [_snapshot_document(dict(r)) for r in rows]
        node_rows = await conn.fetch(
            "select node_id, name, canonical_name, aliases, review_status, source_version_id "
            "from t_ontology_node where ontology_version_id = $1",
            ontology_version,
        )
        nodes = [
            SimpleNamespace(
                node_id=r["node_id"],
                name=r["name"],
                canonical_name=r["canonical_name"],
                aliases=r["aliases"] or [],
                review_status=r["review_status"],
                source_version_id=r["source_version_id"],
            )
            for r in node_rows
        ]
        relation_rows = await conn.fetch(
            "select relation_id, source_node_id, target_node_id, relation_type, review_status "
            "from t_ontology_relation where ontology_version_id = $1",
            ontology_version,
        )
        relations = [
            SimpleNamespace(
                relation_id=r["relation_id"],
                source_node_id=r["source_node_id"],
                target_node_id=r["target_node_id"],
                relation_type=r["relation_type"],
                review_status=r["review_status"],
            )
            for r in relation_rows
        ]
        return documents, nodes, relations
    finally:
        await conn.close()


def metrics(ranked: list[str], gold: set[str]) -> dict:
    hit1 = 1.0 if ranked and ranked[0] in gold else 0.0
    hit5 = 1.0 if any(a in gold for a in ranked[:5]) else 0.0
    rr = 0.0
    for i, a in enumerate(ranked[:5], start=1):
        if a in gold:
            rr = 1.0 / i
            break
    return {"hit@1": hit1, "hit@5": hit5, "mrr": rr}


def youden(answerable_scores: list[float], refusal_scores: list[float]) -> dict:
    """Youden 最优阈值 c：answerable>=c 视为放行，refuse<c 视为拒答。"""
    best = None
    candidates = sorted(set(refusal_scores) | set(answerable_scores))
    for c in candidates:
        tpr = sum(1 for s in refusal_scores if s < c) / max(len(refusal_scores), 1)
        tnr = sum(1 for s in answerable_scores if s >= c) / max(len(answerable_scores), 1)
        j = tpr + tnr
        if best is None or j > best["j"]:
            best = {"cutoff": c, "j": round(j, 4), "refusal_recall": round(tpr, 4),
                    "false_refusal_rate": round(1 - tnr, 4)}
    # 约束工作点：在误拒率<=0.10 的约束下取最大拒答召回(验收目标 95/10)
    feasible = None
    for c in candidates:
        tpr = sum(1 for s in refusal_scores if s < c) / max(len(refusal_scores), 1)
        fpr = sum(1 for s in answerable_scores if s < c) / max(len(answerable_scores), 1)
        if fpr <= 0.10 and (feasible is None or tpr > feasible["refusal_recall"]):
            feasible = {"cutoff": c, "refusal_recall": round(tpr, 4),
                        "false_refusal_rate": round(fpr, 4)}
    best["operating_point"] = feasible
    best["meets_target"] = bool(
        feasible is not None and feasible["refusal_recall"] >= 0.95 and feasible["false_refusal_rate"] <= 0.10
    )
    return best


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--corpus-snapshot", type=Path)
    parser.add_argument("--ontology-version", default=ONTOLOGY_VERSION)
    args = parser.parse_args(argv)
    frozen_output = AR / "production_calibration_306.json"
    if args.out.resolve() == frozen_output.resolve():
        parser.error("冻结产物 production_calibration_306.json 不可覆盖，请使用 --out 指定新路径")

    bench = json.loads(BENCH_PATH.read_text(encoding="utf-8"))
    items = bench["items"]
    documents, nodes, relations = await load_corpus_and_ontology(
        corpus_snapshot=args.corpus_snapshot,
        ontology_version=args.ontology_version,
    )
    assert len(documents) == bench["asset_count"], f"冻结语料不符: {len(documents)} != {bench['asset_count']}"
    print(f"corpus={len(documents)} nodes={len(nodes)} relations={len(relations)}")

    from retrieval_extension_eval import REFUSE_EXT  # noqa: E402

    refuse_questions = [q["question"] for q in items if q["category"] == "refuse"] + list(REFUSE_EXT)
    answerable = [it for it in items if it["category"] != "refuse"]

    per_item: dict[str, dict] = {}
    dist: dict[str, dict[str, list[float]]] = {
        m: {"answerable": [], "refusal": []} for m in ("pure_lexical", "lex_graph")
    }
    route_correct = 0
    route_total = 0
    for it in items:
        q = it["question"]
        gold = set(it["gold_asset_ids"])
        rec = {"category": it["category"]}
        for mode in ("pure_lexical", "lex_graph"):
            ranked = rank_documents(
                q, documents, nodes, relations, mode=mode
            )
            ids = [candidate.document.asset_id for candidate in ranked]
            rec[mode] = metrics(ids, gold)
            rec[mode + "_top1_score"] = round(ranked[0].score, 4) if ranked else 0.0
            (dist[mode]["refusal"] if it["category"] == "refuse" else dist[mode]["answerable"]).append(
                rec[mode + "_top1_score"]
            )
        route, reason = detect_query_route(q, documents)
        rec["route"] = route
        rec["route_reason"] = reason
        routed = rank_documents(
            q, documents, nodes, relations,
            mode="pure_lexical" if route == "title" else "lex_graph",
        )
        routed_ids = [candidate.document.asset_id for candidate in routed]
        rec["routed"] = metrics(routed_ids, gold)
        if it["category"] != "refuse":
            route_total += 1
            route_correct += 1 if ((it["category"] == "single") == (route == "title")) else 0
        per_item[it["id"]] = rec
    for j, q in enumerate(refuse_questions[len([i for i in items if i["category"] == 'refuse']):], start=1):
        qid = f"refuse-ext-{j:02d}"
        rec = {"category": "refuse_ext"}
        for mode in ("pure_lexical", "lex_graph"):
            ranked = rank_documents(
                q, documents, nodes, relations, mode=mode
            )
            rec[mode] = {"hit@1": None, "hit@5": None, "mrr": None}
            rec[mode + "_top1_score"] = round(ranked[0].score, 4) if ranked else 0.0
            dist[mode]["refusal"].append(rec[mode + "_top1_score"])
        per_item[qid] = rec

    # 汇总指标
    summary: dict[str, dict] = {}
    for sysname in ("pure_lexical", "lex_graph", "routed"):
        key = sysname if sysname != "routed" else "routed"
        by_cat: dict[str, dict] = {}
        for cat in ("single", "single2", "multihop"):
            sub = [per_item[i["id"]][key] for i in items if i["category"] == cat]
            by_cat[cat] = {
                "n": len(sub),
                "hit@1": round(sum(x["hit@1"] for x in sub) / len(sub), 4),
                "hit@5": round(sum(x["hit@5"] for x in sub) / len(sub), 4),
                "mrr": round(sum(x["mrr"] for x in sub) / len(sub), 4),
            }
        answerable_all = [per_item[i["id"]][key] for i in answerable]
        summary[sysname] = {
            "by_category": by_cat,
            "answerable_overall": {
                "n": len(answerable_all),
                "hit@1": round(sum(x["hit@1"] for x in answerable_all) / len(answerable_all), 4),
                "hit@5": round(sum(x["hit@5"] for x in answerable_all) / len(answerable_all), 4),
                "mrr": round(sum(x["mrr"] for x in answerable_all) / len(answerable_all), 4),
            },
        }
    # 逐类 oracle（title->pure_lexical, entity/multihop->lex_graph）
    oracle = {"hit@1": [], "hit@5": [], "mrr": []}
    for it in answerable:
        sysname = "pure_lexical" if it["category"] == "single" else "lex_graph"
        oracle["hit@1"].append(per_item[it["id"]][sysname]["hit@1"])
        oracle["hit@5"].append(per_item[it["id"]][sysname]["hit@5"])
        oracle["mrr"].append(per_item[it["id"]][sysname]["mrr"])
    summary["oracle_v2"] = {
        "hit@1": round(sum(oracle["hit@1"]) / len(oracle["hit@1"]), 4),
        "hit@5": round(sum(oracle["hit@5"]) / len(oracle["hit@5"]), 4),
        "mrr": round(sum(oracle["mrr"]) / len(oracle["mrr"]), 4),
    }

    # 拒答阈值校准（生产分数量表）
    calibration: dict[str, dict] = {}
    for mode in ("pure_lexical", "lex_graph"):
        y = youden(dist[mode]["answerable"], dist[mode]["refusal"])
        y["n_answerable"] = len(dist[mode]["answerable"])
        y["n_refusal"] = len(dist[mode]["refusal"])
        calibration[mode] = y

    routed = summary["routed"]["answerable_overall"]
    baseline = summary["lex_graph"]["answerable_overall"]
    operating_points = {
        mode: calibration[mode].get("operating_point")
        for mode in ("pure_lexical", "lex_graph")
    }
    result = {
        "artifact_type": "production_score_calibration_frozen306",
        "generated_at": __import__("time").strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "registration": "R-KN-07-production-calibration",
        "benchmark": {"built_at": bench["built_at"], "asset_count": bench["asset_count"],
                      "ontology_version_id": args.ontology_version},
        "scoring": "生产与评测共用 rank_documents 直调（无模型调用）",
        "routing": {"rule": "title_char_bigram_coverage>=0.5 -> pure_lexical, else lex_graph",
                    "correct_rate": round(route_correct / max(route_total, 1), 4),
                    "n_judged": route_total},
        "summary": summary,
        "refusal_calibration": calibration,
        "note": (
            "本次为冻结306题开发集的当前生产函数重算，不是独立测试或现场泛化证明。"
            f"routed Hit@1={routed['hit@1']:.4f}（lex_graph={baseline['hit@1']:.4f}），"
            f"Hit@5={routed['hit@5']:.4f}（lex_graph={baseline['hit@5']:.4f}），"
            f"MRR={routed['mrr']:.4f}（lex_graph={baseline['mrr']:.4f}）；"
            "差值只作描述，显著性以 statistical_audit 的配对区间为准。"
            f"拒答约束工作点：pure_lexical={operating_points['pure_lexical']}，"
            f"lex_graph={operating_points['lex_graph']}；"
            "未达95%拒答召回/10%误拒目标时，不将纯分数门禁表述为可行。"
            "生产拒答仍以引用审计与模型判断为主，分数阈值仅作 advisory 信号；"
            "阈值属当前生产分数量表，语料或打分变更后必须重新校准。"
        ),
        "per_item": per_item,
    }
    from analyze_calibration_report import build_audit, self_test

    result["statistical_audit"] = build_audit(result, bench)
    result["statistical_audit_self_test"] = self_test()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("routing", "summary", "refusal_calibration")}, ensure_ascii=False, indent=1)[:1500])
    print("saved:", args.out)


if __name__ == "__main__":
    asyncio.run(main())
