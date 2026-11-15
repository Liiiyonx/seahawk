#!/usr/bin/env python3
"""Corpus-growth drift experiment (F4 upgraded from observation to test).

The frozen 306-question benchmark was built and evaluated against the
27-asset corpus. On 2026-11-14 the live deployment grew to 34 assets
(7 new: ecology-code excerpts, 2018-2024 environmental bulletins, a
repealed 2023 marine-law version) -- the exact organic-growth phenomenon
Sect. F4 describes. This script re-runs the DEPLOYED CORE SYSTEM (BM25,
Lex+Graph, and the title-coverage router; two-system oracle = per-type
best of the two specialists) on the SAME frozen questions against the
GROWN corpus and measures per-type drift, plus per-query latency.

Dense-channel drift (twostage/RRF/TB) is NOT measured here: the shared
MaaS embedding endpoint was retired mid-project (ModelArts.81112), so new
assets cannot be embedded fairly; dense rows would silently ignore the
new assets. Honest scope: the two specialists and the router.

Golds stay pinned to the registration-time tables (strict scoring): new
assets compete for retrieval but cannot become gold.

Writes growth_drift.json (unique name; no shared caches needed).
"""
from __future__ import annotations

import json
import math
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AR = ROOT / "artifacts" / "knowledge-retrieval-eval"
BENCH = AR / "benchmark.json"

API_BASE = "http://127.0.0.1:18000/api/v1"
K1, B = 1.5, 0.75
TITLE_COVER = 0.5


def backend_search(query, top_k=8):
    req = urllib.request.Request(
        f"{API_BASE}/knowledge/search",
        data=json.dumps({"query": query, "limit": top_k, "hop_depth": 1},
                        ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                d = json.loads(r.read().decode("utf-8"))
            break
        except Exception:
            if attempt == 4:
                raise
            time.sleep(2 * (attempt + 1))
    data = d.get("data") or d
    return data.get("results", []) or data.get("hits", [])


def get(path):
    with urllib.request.urlopen(API_BASE + path, timeout=60) as r:
        return json.loads(r.read().decode("utf-8")).get("data", {})


def chunk_text(text, size=800):
    text = (text or "").strip()
    return [text[i:i + size] for i in range(0, len(text), size)] if text else []


TOKEN_RE = re.compile(r"[\u4e00-\u9fff]+|[A-Za-z0-9]+")


def tokenize(text):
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


def rank_assets(pairs, top=8):
    best = {}
    for aid, s in pairs:
        if aid not in best or s > best[aid]:
            best[aid] = s
    return [a for a, _ in sorted(best.items(), key=lambda kv: -kv[1])][:top]


def bigrams(s):
    s = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]+", "", s or "")
    return {s[i:i + 2] for i in range(len(s) - 1)} | ({s} if len(s) <= 2 else set())


def main() -> int:
    bench = json.loads(BENCH.read_text(encoding="utf-8"))
    items = [q for q in bench["items"] if q["category"] != "refuse"]
    print(f"frozen questions: {len(items)}", flush=True)

    page = get("/knowledge/assets?page=1&page_size=100")
    assets = page.get("items", [])
    n_total = len(assets)
    n_new = sum(1 for a in assets if a["asset_id"].startswith("ast_"))
    print(f"live corpus: {n_total} assets (+{n_new} after freeze)", flush=True)

    chunks, titles = [], {}
    for a in assets:
        detail = get(f"/knowledge/assets/{a['asset_id']}")
        v0 = (detail.get("versions") or [{}])[0] or {}
        content = v0.get("content_text") or json.dumps(
            v0.get("content_json") or {}, ensure_ascii=False)
        t = a.get("title", "")
        titles[a["asset_id"]] = t
        for ck in chunk_text(content):
            chunks.append({"asset_id": a["asset_id"], "text": f"{t}\n{ck}"[:1600]})
    print(f"chunks: {len(chunks)}", flush=True)
    idx = BM25Index([tokenize(c["text"]) for c in chunks])

    per_item = {c: {} for c in ("baseline", "bm25", "router", "oracle2")}
    lat = {c: [] for c in ("baseline", "bm25", "router")}

    for i, it in enumerate(items):
        q = it["question"]
        # Lex+Graph (production HTTP)
        t0 = time.perf_counter()
        hits = backend_search(q, top_k=8)
        lat["baseline"].append(time.perf_counter() - t0)
        ranked_a = [h["asset_id"] for h in hits]
        per_item["baseline"][it["id"]] = {"ranked_assets": ranked_a}
        # BM25 (local)
        t0 = time.perf_counter()
        sc = idx.scores(tokenize(q))
        bm25_ranked = rank_assets([(c["asset_id"], s) for c, s in zip(chunks, sc)])
        lat["bm25"].append(time.perf_counter() - t0)
        per_item["bm25"][it["id"]] = {"ranked_assets": bm25_ranked}
        # router (title coverage over grown titles)
        qbi = bigrams(q)
        best_cover = 0.0
        for t in titles.values():
            tb = bigrams(t)
            if tb:
                best_cover = max(best_cover, len(qbi & tb) / len(tb))
        use = "bm25" if best_cover >= TITLE_COVER else "baseline"
        per_item["router"][it["id"]] = {
            "ranked_assets": per_item[use][it["id"]]["ranked_assets"],
            "title_cover": round(best_cover, 3), "route": use}
        # two-system oracle: per-type best (title->BM25, else->Lex+Graph)
        oracle_src = "bm25" if it["category"] == "single" else "baseline"
        per_item["oracle2"][it["id"]] = {
            "ranked_assets": per_item[oracle_src][it["id"]]["ranked_assets"]}
        if (i + 1) % 50 == 0:
            print(f"  {i+1}/{len(items)}", flush=True)

    def metrics(per, subset):
        h1 = h5 = rr_s = 0.0
        n = 0
        for it in subset:
            ranked = per[it["id"]]["ranked_assets"]
            pos = next((k + 1 for k, a in enumerate(ranked)
                        if a in set(it["gold_asset_ids"])), 0)
            n += 1
            h1 += pos == 1
            h5 += 1 <= pos <= 5
            rr_s += 1.0 / pos if pos else 0.0
        return {"n": n, "hit@1": round(h1 / n, 4), "hit@5": round(h5 / n, 4),
                "mrr": round(rr_s / n, 4)}

    by_cat = {}
    for cat in ("single", "single2", "multihop"):
        sub = [it for it in items if it["category"] == cat]
        by_cat[cat] = {c: metrics(per_item[c], sub)
                       for c in ("baseline", "bm25", "router", "oracle2")}
    overall = {c: metrics(per_item[c], items)
               for c in ("baseline", "bm25", "router", "oracle2")}
    lat_ms = {c: {"median_ms": round(sorted(v)[len(v)//2] * 1000, 1),
                  "p90_ms": round(sorted(v)[int(len(v)*0.9)] * 1000, 1)}
              for c, v in lat.items() if v}
    lat_ms["router"] = {"note": ("routing decision is a local title-bigram "
                                 "scan (~0.1 ms/query) plus the chosen "
                                 "specialist's latency; not timed separately")}

    # save results FIRST (post-processing must not lose the run)
    out = {
        "registration": "R-KN-07-growth-drift",
        "run_at": datetime.now(timezone.utc).isoformat(),
        "design": ("frozen 301 answerable questions re-scored against the grown "
                   "live corpus; deployed core system only (BM25, Lex+Graph, "
                   "title-coverage router, two-system oracle); golds pinned to "
                   "registration-time tables; dense-channel drift blocked "
                   "because the shared MaaS embedding endpoint was retired "
                   "mid-project (ModelArts.81112) and new assets cannot be "
                   "embedded fairly"),
        "corpus": {"frozen_assets": 27, "live_assets": n_total,
                   "assets_added_after_freeze": n_new,
                   "added_titles": [a.get("title", "") for a in assets
                                    if a["asset_id"].startswith("ast_")]},
        "per_category": by_cat,
        "overall": overall,
        "latency_ms": lat_ms,
        "per_item": per_item,
    }
    out_path = AR / "growth_drift.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    print("results saved before frozen-reference join", flush=True)

    # frozen references (27-asset run): per-type aggregates
    frozen_snap = json.loads((AR / "eval_306_snapshot.json").read_text(encoding="utf-8"))
    frozen_bm25 = json.loads((AR / "bm25_ablation.json").read_text(encoding="utf-8"))
    frozen = {}
    for cat in ("single", "single2", "multihop"):
        fb = frozen_snap["baseline"].get(cat)
        fm = frozen_bm25.get("bm25", {}).get(cat) or frozen_bm25.get(cat)
        oracle = None
        if fb and fm:
            oracle = {k: max(fb[k], fm[k]) for k in ("hit@1", "hit@5", "mrr")}
        frozen[cat] = {"baseline": fb, "bm25": fm, "two_system_oracle": oracle}
    out["frozen_reference"] = frozen
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    print(json.dumps({"per_category": by_cat, "overall": overall,
                      "latency_ms": lat_ms}, ensure_ascii=False, indent=1)[:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
