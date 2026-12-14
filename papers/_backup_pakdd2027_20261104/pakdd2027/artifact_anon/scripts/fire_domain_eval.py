# -*- coding: utf-8 -*-
"""Second-domain (fire safety) benchmark build + retrieval evaluation.

Extends the PAKDD hardening (package 6): does the marine-domain conclusion
(no single config wins per type; dense+rerank worst; rule router ~= oracle)
transfer to a second regulatory domain built by the same recipe?

Pipeline (all deterministic, zero model calls except cached embeddings):
  1. load the 9 fire-safety assets from the isolated stack (port 18001)
  2. build questions from titles / published ontology nodes / 2-hop chains,
     with fixed templates exactly as the marine benchmark recipe
  3. run BM25, Lex+Graph (production search API on 18001), Dense+Rerank
  4. report per-type hit@1/5/MRR + router behaviour

Writes fire_domain_eval.json.
"""
from __future__ import annotations

import json
import math
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AR = ROOT / "artifacts" / "knowledge-retrieval-eval"
API = "http://127.0.0.1:18001/api/v1"
MaaS_URL = "https://api.modelarts-maas.com/v1"
EMBED_MODEL = "bge-m3"
RERANK_MODEL = "bge-reranker-v2-m3"
CHUNK_CHARS = 800
TOPK_RERANK = 20
K1, B = 1.5, 0.75

REFUSE = [
    "海洋倾倒区的选划依据是什么？",
    "船舶含油污水的排放标准如何规定？",
    "海岛旅游民宿的补贴政策有哪些？",
    "水产养殖用海的海域使用权如何续期？",
    "海上石油勘探的溢油应急计划要求是什么？",
    "海岸工程建设项目环境影响评价的审批流程？",
    "渔业船舶检验的周期是怎样规定的？",
    "海洋生态红线的划定标准由哪个文件规定？",
    "滨海湿地修复的验收规范是什么？",
    "无居民海岛开发利用的审批权限在哪个部门？",
    "海洋观测站点的布设规范有什么要求？",
    "海水养殖尾水排放的监测频率如何确定？",
    "海洋工程拆除的环境影响后评价要求？",
    "海底电缆铺设的路由勘测规范是什么？",
    "海洋牧场建设的选址技术要求有哪些？",
]


def load_key() -> str:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("KNOWLEDGE_LLM_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("KNOWLEDGE_LLM_API_KEY not found")


def http_json(url, payload, headers, timeout=120):
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers}, method="POST")
    for attempt in range(30):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 29:
                time.sleep(min(60, 8 + 6 * attempt))
                continue
            raise
        except Exception:
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


def token_headers() -> dict:
    d = http_json(f"{API}/auth/login",
                  {"username": "admin", "password": "admin123456"}, {})
    return {"Authorization": "Bearer " + d["data"]["access_token"]}


def get(path: str, H: dict) -> dict:
    req = urllib.request.Request(API + path, headers=H)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8")).get("data", {})


def chunk_text(text: str, size: int = CHUNK_CHARS) -> list[str]:
    text = (text or "").strip()
    return [text[i:i + size] for i in range(0, len(text), size)] if text else []


TOKEN_RE = re.compile(r"[\u4e00-\u9fff]+|[A-Za-z0-9]+")


def tokenize(text: str) -> list[str]:
    toks = []
    for run in TOKEN_RE.findall((text or "").lower()):
        if re.match(r"[\u4e00-\u9fff]", run):
            toks.extend(run[i:i + 2] for i in range(len(run) - 1))
        else:
            toks.append(run)
    return toks


class BM25Index:
    def __init__(self, docs):
        from collections import Counter
        self.tf = [Counter(d) for d in docs]
        self.N = len(docs)
        self.dlen = [len(d) for d in docs]
        self.avgdl = sum(self.dlen) / self.N if self.N else 1.0
        df = Counter()
        for c in self.tf:
            df.update(c.keys())
        self.idf = {t: math.log(1.0 + (self.N - n + 0.5) / (n + 0.5))
                    for t, n in df.items()}

    def scores(self, qtoks):
        out = []
        for i in range(self.N):
            tf, dl = self.tf[i], self.dlen[i]
            s = 0.0
            for t in qtoks:
                f = tf.get(t)
                if f:
                    s += self.idf.get(t, 0.0) * f * (K1 + 1) / (
                        f + K1 * (1 - B + B * dl / self.avgdl))
            out.append(s)
        return out


def embed(texts, key, cache):
    missing = [t for t in texts if t not in cache]
    for i in range(0, len(missing), 16):
        batch = missing[i:i + 16]
        d = http_json(f"{MaaS_URL}/embeddings",
                      {"model": EMBED_MODEL, "input": batch},
                      {"Authorization": f"Bearer {key}"})
        vecs = [it["embedding"] for it in sorted(d["data"], key=lambda x: x["index"])]
        for t, v in zip(batch, vecs):
            cache[t] = v
        time.sleep(0.3)
    return [cache[t] for t in texts]


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def rank_assets(pairs):
    best = {}
    for aid, s in pairs:
        if aid not in best or s > best[aid]:
            best[aid] = s
    return [a for a, _ in sorted(best.items(), key=lambda kv: -kv[1])]


def bigrams(s):
    s = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]+", "", s or "")
    return {s[i:i + 2] for i in range(len(s) - 1)} | ({s} if len(s) <= 2 else set())


def build_questions(assets, texts, nodes, rels):
    titles = {a["asset_id"]: a["title"] for a in assets}
    items = []
    # -- title lookup: 3 fixed templates per asset (mirrors marine recipe)
    for aid, title in titles.items():
        core = re.sub(r"[（(].*?[)）]", "", title)
        items += [
            {"id": f"fire-title-{len(items)+1:02d}", "category": "title",
             "question": f"《{title}》的主要内容是什么？请检索依据文件。",
             "gold_asset_ids": [aid]},
            {"id": f"fire-title-{len(items)+1:02d}", "category": "title",
             "question": f"根据《{title}》的有关规定，管理要求是什么？",
             "gold_asset_ids": [aid]},
            {"id": f"fire-title-{len(items)+1:02d}", "category": "title",
             "question": f"查找关于{core}的文件。",
             "gold_asset_ids": [aid]},
        ]
    # -- entity/content: ontology nodes occurring in >=1 asset text
    seen = set()
    for n in nodes:
        name = (n.get("name") or "").strip()
        if len(name) < 2 or name in seen:
            continue
        gold = [aid for aid, t in texts.items() if name in t]
        if not gold:
            continue
        seen.add(name)
        items.append({"id": f"fire-ent-{len(items)+1:02d}", "category": "entity",
                      "question": f"关于{name}的管理要求是什么？请检索依据文件。",
                      "gold_asset_ids": sorted(set(gold))})
        if len(seen) >= 25:
            break
    # -- multi-hop: 2-hop chains over co_occurs_with relations
    by_node = {}
    for r in rels:
        by_node.setdefault(r["source_node_id"], []).append(r["target_node_id"])
    node_name = {n["node_id"]: (n.get("name") or "").strip() for n in nodes}
    used = set()
    for a_id, b_list in by_node.items():
        for b_id in b_list:
            for c_id in by_node.get(b_id, []):
                names = (node_name.get(a_id, ""), node_name.get(c_id, ""))
                if not all(names) or names in used or len(names[0]) < 2 or len(names[1]) < 2:
                    continue
                gold = sorted({aid for aid, t in texts.items()
                               if names[0] in t or names[1] in t})
                if not gold:
                    continue
                used.add(names)
                items.append({"id": f"fire-hop-{len(items)+1:02d}",
                              "category": "multihop",
                              "question": f"{names[0]}与{names[1]}在消防安全管理流程中有什么关联？请检索依据文件。",
                              "gold_asset_ids": gold})
                if len(used) >= 15:
                    break
            if len(used) >= 15:
                break
        if len(used) >= 15:
            break
    # -- refusal: out-of-domain (marine governance)
    for i, q in enumerate(REFUSE):
        items.append({"id": f"fire-refuse-{i+1:02d}", "category": "refuse",
                      "question": q, "gold_asset_ids": []})
    return items


def main() -> int:
    H = token_headers()
    key = load_key()
    cache_p = AR / "fire_embeddings_cache.json"
    cache = json.loads(cache_p.read_text(encoding="utf-8")) if cache_p.exists() else {}

    m = json.loads((AR / "fire_domain_manifest.json").read_text(encoding="utf-8"))
    ov = m["ontology_version_id"]
    nodes = get(f"/knowledge/ontology/versions/{ov}/nodes", H)
    rels = get(f"/knowledge/ontology/versions/{ov}/relations", H)

    page = get("/knowledge/assets?page=1&page_size=100", H)
    assets = page.get("items", [])
    texts = {}
    chunks = []
    for a in assets:
        d = get(f"/knowledge/assets/{a['asset_id']}", H)
        v0 = (d.get("versions") or [{}])[0] or {}
        content = v0.get("content_text") or json.dumps(
            v0.get("content_json") or {}, ensure_ascii=False)
        texts[a["asset_id"]] = content
        for ci, ck in enumerate(chunk_text(content)):
            chunks.append({"asset_id": a["asset_id"],
                           "text": f"{a['title']}\n{ck}"[:1600]})
    print(f"corpus: {len(assets)} assets -> {len(chunks)} chunks")

    items = build_questions(assets, texts, nodes, rels)
    cats = {}
    for it in items:
        cats[it["category"]] = cats.get(it["category"], 0) + 1
    print("questions:", len(items), cats)

    print("embedding chunks ...")
    chunk_vecs = embed([c["text"] for c in chunks], key, cache)
    idx = BM25Index([tokenize(c["text"]) for c in chunks])
    titles = {a["asset_id"]: a["title"] for a in assets}

    per_item = {"bm25": {}, "lex_graph": {}, "dense_rerank": {}, "router": {}}
    for i, it in enumerate(items):
        q = it["question"]
        # Lex+Graph (production search on the fire stack)
        d = http_json(f"{API}/knowledge/search",
                      {"query": q, "limit": 8, "hop_depth": 1}, {}, timeout=60)
        data = d.get("data") or d
        hits = data.get("results", []) or data.get("hits", [])
        ranked = [h["asset_id"] for h in hits]
        per_item["lex_graph"][it["id"]] = {
            "ranked_assets": ranked,
            "top1_score": hits[0].get("score", 0.0) if hits else 0.0}
        # BM25
        sc = idx.scores(tokenize(q))
        per_item["bm25"][it["id"]] = {
            "ranked_assets": rank_assets(
                [(c["asset_id"], s) for c, s in zip(chunks, sc)])[:8],
            "top1_score": max(sc) if sc else 0.0}
        # Dense + rerank
        qvec = embed([q], key, cache)[0]
        scored = [(c["asset_id"], cosine(qvec, v))
                  for c, v in zip(chunks, chunk_vecs)]
        order = sorted(range(len(scored)), key=lambda j: -scored[j][1])[:TOPK_RERANK]
        cand = [chunks[j] for j in order]
        rr = http_json(f"{MaaS_URL}/rerank",
                       {"model": RERANK_MODEL, "query": q,
                        "documents": [c["text"][:1200] for c in cand]},
                       {"Authorization": f"Bearer {key}"})
        pairs = [(cand[r["index"]]["asset_id"], r["relevance_score"])
                 for r in rr["results"]]
        per_item["dense_rerank"][it["id"]] = {
            "ranked_assets": rank_assets(pairs)[:8],
            "top1_score": max((p[1] for p in pairs), default=0.0)}
        # rule router (same title-coverage signal as marine benchmark)
        qbi = bigrams(q)
        best = 0.0
        for t in titles.values():
            tb = bigrams(t)
            if tb:
                best = max(best, len(qbi & tb) / len(tb))
        use = "bm25" if best >= 0.5 else "lex_graph"
        per_item["router"][it["id"]] = {
            **per_item[use][it["id"]], "title_cover": round(best, 3), "route": use}
        if (i + 1) % 15 == 0:
            print(f"  {i+1}/{len(items)}", flush=True)

    cache_p.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

    def metrics(sub):
        out = {}
        for cfg in ("bm25", "lex_graph", "dense_rerank", "router"):
            h1 = h5 = rr_s = 0.0
            n = 0
            for it in sub:
                gold = set(it["gold_asset_ids"])
                ranked = per_item[cfg][it["id"]]["ranked_assets"]
                pos = next((k + 1 for k, a in enumerate(ranked) if a in gold), 0)
                n += 1
                h1 += pos == 1
                h5 += 1 <= pos <= 5
                rr_s += 1.0 / pos if pos else 0.0
            out[cfg] = {"n": n, "hit@1": round(h1 / n, 4), "hit@5": round(h5 / n, 4),
                        "mrr": round(rr_s / n, 4)}
        return out

    by_cat = {}
    for cat in ("title", "entity", "multihop"):
        by_cat[cat] = metrics([it for it in items if it["category"] == cat])
    refuse_scores = {
        cfg: {"min": min(per_item[cfg][it["id"]]["top1_score"] for it in items if it["category"] == "refuse"),
              "max": max(per_item[cfg][it["id"]]["top1_score"] for it in items if it["category"] == "refuse")}
        for cfg in ("lex_graph", "bm25", "dense_rerank")}
    ans_scores = {
        cfg: {"min": min(per_item[cfg][it["id"]]["top1_score"] for it in items if it["category"] != "refuse"),
              "p5": sorted(per_item[cfg][it["id"]]["top1_score"] for it in items if it["category"] != "refuse")[max(0, int(0.05 * sum(1 for it in items if it["category"] != "refuse")) - 1)]}
        for cfg in ("lex_graph", "bm25", "dense_rerank")}
    routes = {}
    for it in items:
        if it["category"] == "refuse":
            continue
        r = per_item["router"][it["id"]]["route"]
        routes[it["category"]] = routes.get(it["category"], {})
        routes[it["category"]][r] = routes[it["category"]].get(r, 0) + 1

    out = {"registration": "R-KN-07-fire-domain-eval",
           "run_at": datetime.now(timezone.utc).isoformat(),
           "ontology_version_id": ov,
           "n_assets": len(assets), "n_chunks": len(chunks),
           "n_items": len(items), "categories": cats,
           "per_category": by_cat,
           "refuse_scores": refuse_scores, "answerable_low_tail": ans_scores,
           "router_routes": routes,
           "per_item": per_item}
    (AR / "fire_domain_eval.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(by_cat, ensure_ascii=False, indent=1))
    print("refuse:", json.dumps(refuse_scores, ensure_ascii=False))
    print("routes:", json.dumps(routes, ensure_ascii=False))
    print("written fire_domain_eval.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
