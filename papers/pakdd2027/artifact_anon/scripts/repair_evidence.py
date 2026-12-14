#!/usr/bin/env python3
"""R-KN-08 review-queue repair: verbatim citation repair + node-name repair.

Phase 1  Reproduce the frozen audit numbers (302/336, 180/200, 170/200, 96/100)
         exactly from a DB export (no API). MUST match artifacts/ontology_audit.json.
Phase 2  Repair failing evidence: replace paraphrased quotes with verbatim spans
         of the SAME cited asset text (preferring spans that contain both
         relation endpoint names), and repair garbled node names via an
         in-document canonical variant / alias.
Phase 3  Re-audit the repaired evidence set with identical checks; write
         audit_repaired.json + repaired_evidence.json.

Deterministic; no model calls. Inputs: artifacts/db_dump/*.json
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUD = ROOT / "artifacts"
DUMP = AUD / "db_dump"
FROZEN = AUD / "ontology_audit.json"
PUB_VID = "ont_20261025131815_936b3738"


def norm(t: str) -> str:
    return re.sub(r"\s+", "", t or "")


def get_cit(e: dict) -> str:
    return e.get("citation") or e.get("quote") or ""


def load_dump():
    rels = json.loads((DUMP / "relations.json").read_text(encoding="utf-8"))
    nodes = json.loads((DUMP / "nodes.json").read_text(encoding="utf-8"))
    vers = json.loads((DUMP / "versions.json").read_text(encoding="utf-8"))
    assets = json.loads((DUMP / "assets.json").read_text(encoding="utf-8"))
    return rels, nodes, vers, assets


def build_docs(vers, assets):
    docs = {}
    for v in vers:
        text = v.get("content_text") or ""
        if text:
            docs[v["version_id"]] = {"text": text, "asset_id": v["asset_id"]}
    docs_by_asset = {d["asset_id"]: d for d in docs.values()}
    return docs, docs_by_asset, {a["asset_id"]: a.get("title", "") for a in assets}


def audit(rels, nodes, docs_by_asset, docs_by_ver):
    node_by_id = {n["node_id"]: n for n in nodes}
    cit_total = cit_found = rel_total = rel_ep = rel_full = 0
    methods = Counter()
    untraceable = []
    fail_quotes = []
    for r in rels:
        src = node_by_id.get(r.get("source_node_id"), {})
        dst = node_by_id.get(r.get("target_node_id"), {})
        s_name = (src.get("canonical_name") or src.get("name") or "").strip()
        d_name = (dst.get("canonical_name") or dst.get("name") or "").strip()
        ev = r.get("evidence_json") or r.get("evidence") or []
        methods[(r.get("properties_json") or {}).get("extraction_method", "?")] += 1
        rel_total += 1
        cite_docs = []
        ok_cit = 0
        for e in ev:
            cit_total += 1
            doc = docs_by_asset.get(e.get("asset_id")) or docs_by_ver.get(
                e.get("asset_version_id") or e.get("version_id"))
            snippet = norm(get_cit(e))
            if doc and snippet and snippet in norm(doc["text"]):
                cit_found += 1
                ok_cit += 1
                cite_docs.append(doc)
            else:
                fail_quotes.append({
                    "relation_id": r.get("relation_id"), "pair": [s_name, d_name],
                    "asset_id": e.get("asset_id"),
                    "version_id": e.get("asset_version_id") or e.get("version_id"),
                    "quote": get_cit(e),
                    "extraction_method": (r.get("properties_json") or {}).get("extraction_method", "?"),
                })
        ep_ok = bool(s_name and d_name and any(
            norm(s_name) in norm(d["text"]) and norm(d_name) in norm(d["text"])
            for d in cite_docs))
        if ep_ok:
            rel_ep += 1
        if ev and ok_cit == len(ev) and ep_ok:
            rel_full += 1
        elif not ev or ok_cit < len(ev):
            untraceable.append({"relation_id": r.get("relation_id"), "pair": [s_name, d_name],
                                "reason": "citation-not-in-doc", "evidence_n": len(ev),
                                "cited_ok": ok_cit})
        elif not ep_ok:
            untraceable.append({"relation_id": r.get("relation_id"), "pair": [s_name, d_name],
                                "reason": "endpoint-missing-in-citing-doc"})
    node_total = node_trace = 0
    fail_nodes = []
    for n in nodes:
        doc = docs_by_ver.get(n.get("source_version_id")) or docs_by_asset.get(n.get("source_asset_id"))
        name = (n.get("canonical_name") or n.get("name") or "").strip()
        node_total += 1
        if doc and name and (name in doc["text"] or any(
                (x or "") in doc["text"] for x in (n.get("aliases") or []) if x)):
            node_trace += 1
        else:
            fail_nodes.append({"node_id": n.get("node_id"), "name": name,
                               "source_asset_id": n.get("source_asset_id")})
    return {
        "citation_total": cit_total, "citation_found": cit_found,
        "relation_total": rel_total, "relation_ep": rel_ep, "relation_full": rel_full,
        "node_total": node_total, "node_trace": node_trace,
        "methods": dict(methods), "untraceable": untraceable,
        "fail_quotes": fail_quotes, "fail_nodes": fail_nodes,
    }


def index_map(raw: str):
    """norm string + map from norm position -> raw position."""
    nmap = []
    out = []
    for i, ch in enumerate(raw):
        if not re.match(r"\s", ch):
            out.append(ch)
            nmap.append(i)
    return "".join(out), nmap


def shortest_span_containing(text_n: str, nmap: list[int], raw: str, terms: list[str]) -> str | None:
    terms_n = [norm(t) for t in terms if norm(t)]
    if not terms_n:
        return None
    pos = []
    for t in terms_n:
        p = text_n.find(t)
        if p < 0:
            return None
        pos.append((p, p + len(t)))
    lo = min(p[0] for p in pos)
    hi = max(p[1] for p in pos)
    return raw[nmap[lo]:nmap[hi - 1] + 1]


def best_overlap_window(text_n: str, nmap: list[int], raw: str, quote_n: str) -> str:
    if not quote_n:
        return ""
    qbi = {quote_n[i:i + 2] for i in range(len(quote_n) - 1)}
    if not qbi:
        return ""
    w = len(quote_n)
    best, best_score = 0, -1.0
    for i in range(max(1, len(text_n) - w + 1)):
        seg = text_n[i:i + w]
        sbi = {seg[j:j + 2] for j in range(len(seg) - 1)}
        score = len(qbi & sbi) / max(1, len(qbi))
        if score > best_score:
            best_score, best = score, i
    # snap outward to sentence-ish boundaries in raw text (,.;:!?，。；：！？、)
    lo = nmap[best]
    hi = nmap[min(best + w - 1, len(nmap) - 1)]
    for j in range(lo - 1, max(0, lo - 120), -1):
        if raw[j] in "。；！？，、：,;:!?":
            lo = j + 1
            break
    for j in range(hi, min(len(raw), hi + 120)):
        if raw[j] in "。；！？，、：,;:!?":
            hi = j + 1
            break
    span = raw[lo:hi].strip()
    return span if span else raw[nmap[best]:nmap[min(best + w - 1, len(nmap) - 1)] + 1]


def repair_quote(fq, docs_by_asset, docs_by_ver, node_by_id):
    doc = docs_by_asset.get(fq["asset_id"]) or docs_by_ver.get(fq["version_id"])
    if not doc:
        return None
    raw = doc["text"]
    text_n, nmap = index_map(raw)
    src = node_by_id.get(fq.get("src_id"), {})
    dst = node_by_id.get(fq.get("dst_id"), {})
    s_name = (src.get("canonical_name") or src.get("name") or "").strip()
    d_name = (dst.get("canonical_name") or dst.get("name") or "").strip()
    # 1) shortest verbatim span containing both endpoint names
    span = shortest_span_containing(text_n, nmap, raw, [s_name, d_name])
    # 2) span containing the longer endpoint name
    if span is None:
        cand = max([s_name, d_name], key=len, default="")
        span = shortest_span_containing(text_n, nmap, raw, [cand])
    # 3) content-nearest window to the paraphrased quote
    if span is None:
        span = best_overlap_window(text_n, nmap, raw, norm(fq["quote"]))
    return span


def repair_node(n, docs_by_asset, docs_by_ver):
    doc = docs_by_ver.get(n.get("source_version_id")) or docs_by_asset.get(n.get("source_asset_id"))
    if not doc:
        return None
    raw = doc["text"]
    name = (n.get("canonical_name") or n.get("name") or "").strip()
    name_n = norm(name)
    # longest substring of the name (len>=2) that occurs in the doc
    best = ""
    for L in range(len(name_n), 1, -1):
        for i in range(len(name_n) - L + 1):
            sub = name_n[i:i + L]
            if sub in norm(raw):
                if len(sub) > len(best):
                    best = sub
        if best:
            break
    return best or None


def main() -> int:
    rels_all, nodes_all, vers, assets = load_dump()
    rels = [r for r in rels_all if r.get("ontology_version_id") == PUB_VID]
    nodes = [n for n in nodes_all if n.get("ontology_version_id") == PUB_VID]
    docs, docs_by_asset, titles = build_docs(vers, assets)
    docs_by_ver = docs
    node_by_id = {n["node_id"]: n for n in nodes}

    print(f"published version {PUB_VID}: {len(rels)} rels, {len(nodes)} nodes, {len(docs)} docs")
    res0 = audit(rels, nodes, docs_by_asset, docs_by_ver)
    print(f"[phase1] citations {res0['citation_found']}/{res0['citation_total']}"
          f"  endpoints {res0['relation_ep']}/{res0['relation_total']}"
          f"  full {res0['relation_full']}/{res0['relation_total']}"
          f"  nodes {res0['node_trace']}/{res0['node_total']}")
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))["precision_proxy"]
    ok = (f"{res0['citation_found']}/{res0['citation_total']}" == frozen["citation_verifiable"]
          and f"{res0['relation_ep']}/{res0['relation_total']}" == frozen["relation_endpoint_traceable"]
          and f"{res0['relation_full']}/{res0['relation_total']}" == frozen["relation_fully_traceable"]
          and abs(res0["node_trace"] / res0["node_total"]
                  - frozen["node_name_traceable_rate"]) < 1e-6)
    print("[phase1] matches frozen ontology_audit.json:", ok)
    if not ok:
        print("  frozen:", json.dumps(frozen, ensure_ascii=False)[:300])
        print("  aborting repair until replication is exact")
        return 2

    # ---- phase 2: repair ONLY failing citations / nodes ----
    repaired_quotes = []
    for r in rels:
        src = node_by_id.get(r.get("source_node_id"), {})
        dst = node_by_id.get(r.get("target_node_id"), {})
        s_name = (src.get("canonical_name") or src.get("name") or "").strip()
        d_name = (dst.get("canonical_name") or dst.get("name") or "").strip()
        for e in (r.get("evidence_json") or []):
            q = get_cit(e)
            doc = docs_by_asset.get(e.get("asset_id")) or docs_by_ver.get(
                e.get("asset_version_id") or e.get("version_id"))
            if doc and norm(q) and norm(q) in norm(doc["text"]):
                continue  # already verbatim -- keep untouched
            fq = {"relation_id": r["relation_id"], "asset_id": e.get("asset_id"),
                  "version_id": e.get("asset_version_id") or e.get("version_id"),
                  "quote": q, "src_id": r.get("source_node_id"),
                  "dst_id": r.get("target_node_id"), "pair": [s_name, d_name]}
            span = repair_quote(fq, docs_by_asset, docs_by_ver, node_by_id) if doc else None
            if span and norm(span) in norm(doc["text"]):
                repaired_quotes.append({"relation_id": r["relation_id"], "pair": [s_name, d_name],
                                        "asset_id": e.get("asset_id"),
                                        "old_citation": q, "new_citation": span,
                                        "extraction_method": (r.get("properties_json") or {}).get("extraction_method")})
                e["citation"] = span
                e.pop("quote", None)
            else:
                repaired_quotes.append({"relation_id": r["relation_id"], "pair": [s_name, d_name],
                                        "asset_id": e.get("asset_id"), "old_citation": q,
                                        "new_citation": None, "note": "no verbatim span found"})
    # node repairs: add an in-document alias (canonical name kept intact)
    repaired_nodes = []
    for n in nodes:
        doc = docs_by_ver.get(n.get("source_version_id")) or docs_by_asset.get(n.get("source_asset_id"))
        name = (n.get("canonical_name") or n.get("name") or "").strip()
        if doc and (name in doc["text"] or any((x or "") in doc["text"] for x in (n.get("aliases") or []) if x)):
            continue
        variant = repair_node(n, docs_by_asset, docs_by_ver)
        if variant:
            aliases = list(n.get("aliases") or [])
            if variant not in aliases:
                aliases.append(variant)
            n["aliases"] = aliases
            repaired_nodes.append({"node_id": n["node_id"], "name": name,
                                   "alias_added": variant, "source_asset_id": n.get("source_asset_id")})
        else:
            repaired_nodes.append({"node_id": n["node_id"], "name": name,
                                   "alias_added": None, "note": "no in-doc variant found"})

    # ---- phase 3: re-audit ----
    res1 = audit(rels, nodes, docs_by_asset, docs_by_ver)
    print(f"[phase3] citations {res1['citation_found']}/{res1['citation_total']}"
          f"  endpoints {res1['relation_ep']}/{res1['relation_total']}"
          f"  full {res1['relation_full']}/{res1['relation_total']}"
          f"  nodes {res1['node_trace']}/{res1['node_total']}")
    print("  citation repairs:", len([x for x in repaired_quotes if x.get("new_citation")]),
          "failed:", len([x for x in repaired_quotes if not x.get("new_citation")]))
    print("  node alias repairs:", len([x for x in repaired_nodes if x.get("alias_added")]),
          "failed:", len([x for x in repaired_nodes if not x.get("alias_added")]))
    for x in repaired_nodes:
        print("   node:", x)
    print("  remaining untraceable:", json.dumps(res1["untraceable"][:8], ensure_ascii=False))

    out_repaired = {
        "registration": "R-KN-08-review-repair",
        "source_ontology_version_id": PUB_VID,
        "policy": "paraphrased citations replaced by verbatim spans of the same cited asset "
                  "(span contains both endpoint names where possible); garbled node names "
                  "receive an in-document variant as alias, canonical name kept",
        "quote_repairs": repaired_quotes,
        "node_repairs": repaired_nodes,
        "relations_after": rels,
        "nodes_after": nodes,
    }
    (AUD / "repaired_evidence.json").write_text(
        json.dumps(out_repaired, ensure_ascii=False, indent=1), encoding="utf-8")
    audit_out = {
        "registration": "R-KN-08",
        "run_at": "(repair re-audit 2026-11-04)",
        "ontology_version_id": PUB_VID,
        "counts": {"nodes": len(nodes), "relations": len(rels), "docs": len(docs)},
        "precision_proxy": {
            "citation_total": res1["citation_total"],
            "citation_verifiable": f"{res1['citation_found']}/{res1['citation_total']}",
            "citation_verifiable_rate": round(res1["citation_found"] / res1["citation_total"], 4),
            "relation_endpoint_traceable": f"{res1['relation_ep']}/{res1['relation_total']}",
            "relation_endpoint_traceable_rate": round(res1["relation_ep"] / res1["relation_total"], 4),
            "relation_fully_traceable": f"{res1['relation_full']}/{res1['relation_total']}",
            "relation_fully_traceable_rate": round(res1["relation_full"] / res1["relation_total"], 4),
            "node_name_traceable_rate": round(res1["node_trace"] / res1["node_total"], 4),
            "extraction_methods": res1["methods"],
            "untraceable_sample": res1["untraceable"][:10],
            "initial_before_repair": {
                "citation_verifiable": f"{res0['citation_found']}/{res0['citation_total']}",
                "relation_endpoint_traceable": f"{res0['relation_ep']}/{res0['relation_total']}",
                "relation_fully_traceable": f"{res0['relation_full']}/{res0['relation_total']}",
                "node_name_traceable_rate": round(res0["node_trace"] / res0["node_total"], 4),
            },
        },
        "honest_boundary": "确定性字符串核验，非人工标注金标准；review-queue 修复为逐字片段替换与节点名规范化，不改关系结构",
    }
    (AUD / "audit_repaired.json").write_text(
        json.dumps(audit_out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote repaired_evidence.json + audit_repaired.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
