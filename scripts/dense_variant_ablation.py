#!/usr/bin/env python3
"""Dense-channel variants for the F2 robustness check (package 5).

Reviewer attack on F2 ("dense+reranker is significantly worst"): the result
could be an artefact of the chosen chunk size (800) or the reranker's
candidate window. This script runs two dense variants over the frozen
306-question benchmark and confirms (or refutes) F2 under each:

  V1 -- half-size chunks (400 chars, title-prefixed), same BGE-M3 + reranker.
  V2 -- bi-encoder only (BGE-M3 cosine, 800-char chunks), NO reranker.

Both reuse the cached corpus and query embeddings where possible; V1 needs
new 400-char chunk embeddings, V2 reuses the 800-char pool already cached.
Writes dense_variants.json with per-type hit@1/5/MRR for both variants and
the frozen Dense+Rerank row for side-by-side.
"""
from __future__ import annotations

import json
import math
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AR = ROOT / "artifacts" / "knowledge-retrieval-eval"
BENCH = AR / "benchmark.json"
EMB_CACHE = AR / "embeddings_cache.json"

API_BASE = "http://127.0.0.1:18000/api/v1"
MaaS_URL = "https://api.modelarts-maas.com/v1"
EMBED_MODEL = "bge-m3"
RERANK_MODEL = "bge-reranker-v2-m3"
CHUNK_400 = 400
CHUNK_800 = 800
TOPK_DENSE = 30
TOPK_RERANK = 20


def load_key() -> str:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("KNOWLEDGE_LLM_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("no key")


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


def get(path):
    with urllib.request.urlopen(API_BASE + path, timeout=60) as r:
        return json.loads(r.read().decode("utf-8")).get("data", {})


def chunk_text(text, size):
    text = (text or "").strip()
    return [text[i:i + size] for i in range(0, len(text), size)] if text else []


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
    best: dict[str, float] = {}
    for aid, s in pairs:
        if aid not in best or s > best[aid]:
            best[aid] = s
    return [a for a, _ in sorted(best.items(), key=lambda kv: -kv[1])]


def rerank(query, docs, key, rrcache):
    import hashlib
    k = hashlib.sha1(("|".join([query] + docs)).encode("utf-8")).hexdigest()
    if k in rrcache:
        return rrcache[k]
    d = http_json(f"{MaaS_URL}/rerank",
                  {"model": RERANK_MODEL, "query": query, "documents": docs},
                  {"Authorization": f"Bearer {key}"})
    rrcache[k] = d["results"]
    return d["results"]


def metrics(items, results, k5=5):
    h1 = h5 = rr_s = 0.0
    n = 0
    for it in items:
        if it["category"] == "refuse":
            continue
        ranked = results[it["id"]]["ranked_assets"]
        gold = set(it["gold_asset_ids"])
        pos = next((i + 1 for i, a in enumerate(ranked) if a in gold), 0)
        n += 1
        h1 += pos == 1
        h5 += 1 <= pos <= k5
        rr_s += 1.0 / pos if pos else 0.0
    return {"n": n, "hit@1": round(h1 / n, 4), "hit@5": round(h5 / n, 4),
            "mrr": round(rr_s / n, 4)}


def main() -> int:
    bench = json.loads(BENCH.read_text(encoding="utf-8"))
    items = bench["items"]
    key = load_key()
    cache = json.loads(EMB_CACHE.read_text(encoding="utf-8")) if EMB_CACHE.exists() else {}
    rrcache = json.loads((AR / "rerank_cache.json").read_text(encoding="utf-8")) \
        if (AR / "rerank_cache.json").exists() else {}

    page = get("/knowledge/assets?page=1&page_size=100")
    assets = page.get("items", [])

    # ---- V1: 400-char chunks ----
    chunks400 = []
    for a in assets:
        detail = get(f"/knowledge/assets/{a['asset_id']}")
        v0 = (detail.get("versions") or [{}])[0] or {}
        content = v0.get("content_text") or json.dumps(
            v0.get("content_json") or {}, ensure_ascii=False)
        title = a.get("title", "")
        for ci, ck in enumerate(chunk_text(content, CHUNK_400)):
            chunks400.append({"asset_id": a["asset_id"],
                              "text": f"{title}\n{ck}"[:1600]})
    print(f"V1 chunks: {len(chunks400)}")
    vecs400 = embed([c["text"] for c in chunks400], key, cache)

    # ---- V2 reuses cached 800-char chunk embeddings ----
    # rebuild 800-char chunks to align with cache keys
    chunks800 = []
    for a in assets:
        detail = get(f"/knowledge/assets/{a['asset_id']}")
        v0 = (detail.get("versions") or [{}])[0] or {}
        content = v0.get("content_text") or json.dumps(
            v0.get("content_json") or {}, ensure_ascii=False)
        title = a.get("title", "")
        for ck in chunk_text(content, CHUNK_800):
            chunks800.append({"asset_id": a["asset_id"], "text": f"{title}\n{ck}"[:1600]})
    vecs800 = embed([c["text"] for c in chunks800], key, cache)
    print(f"V2 chunks: {len(chunks800)}")

    v1, v2 = {}, {}
    for i, it in enumerate(items):
        if it["category"] == "refuse":
            continue
        q = it["question"]
        qvec = embed([q], key, cache)[0]
        # V1: 400-char + reranker
        scored = [(c["asset_id"], cosine(qvec, v)) for c, v in zip(chunks400, vecs400)]
        dense_ranked = rank_assets(scored)
        order = sorted(range(len(scored)), key=lambda j: -scored[j][1])[:TOPK_RERANK]
        cand = [chunks400[j] for j in order]
        rr = rerank(q, [c["text"][:1200] for c in cand], key, rrcache)
        pairs = [(cand[r["index"]]["asset_id"], r["relevance_score"]) for r in rr]
        v1[it["id"]] = {"ranked_assets": rank_assets(pairs)[:8]}
        # V2: 800-char, no reranker (bi-encoder only)
        v2[it["id"]] = {"ranked_assets": dense_ranked[:8] if False else
                        rank_assets([(c["asset_id"], cosine(qvec, v))
                                     for c, v in zip(chunks800, vecs800)])[:8]}
        if (i + 1) % 25 == 0:
            print(f"  {i+1}/{len(items)}", flush=True)

    EMB_CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    (AR / "rerank_cache.json").write_text(
        json.dumps(rrcache, ensure_ascii=False), encoding="utf-8")

    snap = json.loads((AR / "eval_306_snapshot.json").read_text(encoding="utf-8"))
    frozen_dense = snap["per_item"]["twostage"]
    by_cat = {}
    for cat in ("single", "single2", "multihop"):
        sub = [it for it in items if it["category"] == cat]
        by_cat[cat] = {
            "V1_400_rerank": metrics(sub, v1),
            "V2_800_bieencoder": metrics(sub, v2),
            "frozen_dense_rerank_800": metrics(sub, frozen_dense),
        }

    out = {"registration": "R-KN-07-dense-variants",
           "run_at": datetime.now(timezone.utc).isoformat(),
           "design": ("V1=400-char chunks + reranker (granularity ablation); "
                      "V2=800-char bi-encoder only (no reranker, candidate-window ablation); "
                      "frozen Dense+Rerank row from eval_306_snapshot for comparison"),
           "per_category": by_cat}
    (AR / "dense_variants.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(by_cat, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
