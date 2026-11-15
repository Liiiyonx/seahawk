#!/usr/bin/env python3
"""Title-distinctiveness regime analysis (novel contribution candidate).

Question: WHY does BM25 own marine titles while dense owns fire-domain
titles? Hypothesis: the winner is predicted by intra-corpus title
similarity. Marine titles are near-duplicates (differ by edition numbers),
so few high-IDF bigrams discriminate them -- exactly what BM25's term
weighting exploits and what whole-chunk embeddings dilute. Fire-domain
titles are lexically distinct, so dense embeddings separate them easily.

This script computes, per corpus:
  - mean/median pairwise title bigram Jaccard similarity
  - mean title length (bigram count)
  - the fraction of title bigrams unique to one title (discriminative mass)
and correlates with who wins title queries in each domain (frozen results).

Writes title_distinctiveness.json.
"""
from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AR = ROOT / "artifacts" / "knowledge-retrieval-eval"
API = "http://127.0.0.1:18000/api/v1"


def bigrams(s: str) -> set[str]:
    s = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]+", "", s or "")
    return {s[i:i + 2] for i in range(len(s) - 1)} | ({s} if len(s) <= 2 else set())


def pairwise_stats(titles: list[str]) -> dict:
    sims = []
    all_bi = [bigrams(t) for t in titles]
    for a, b in combinations(all_bi, 2):
        union = a | b
        if union:
            sims.append(len(a & b) / len(union))
    from collections import Counter
    flat = [bg for s in all_bi for bg in s]
    counts = Counter(flat)
    uniq = len([bg for bg, c in counts.items() if c == 1])
    # near-duplicate cluster statistic: per-title max similarity to any sibling
    per_title_max = []
    for i, a in enumerate(all_bi):
        best = 0.0
        for j, b in enumerate(all_bi):
            if i == j:
                continue
            union = a | b
            if union:
                best = max(best, len(a & b) / len(union))
        per_title_max.append(best)
    n_clustered = sum(1 for m in per_title_max if m >= 0.5)
    n_titles = len(titles)
    return {
        "n_titles": n_titles,
        "mean_pairwise_jaccard": round(sum(sims) / len(sims), 4) if sims else 0.0,
        "median_pairwise_jaccard": round(sorted(sims)[len(sims)//2], 4) if sims else 0.0,
        "max_pairwise_jaccard": round(max(sims), 4) if sims else 0.0,
        "title_unique_bigram_fraction": round(uniq / len(set(flat)), 4) if flat else 0.0,
        "near_dup_cluster_fraction": round(n_clustered / n_titles, 4),
        "titles_with_near_dup_sibling": n_clustered,
        "mean_per_title_max_jaccard": round(sum(per_title_max) / n_titles, 4),
    }


def get(path: str) -> dict:
    with urllib.request.urlopen(API + path, timeout=60) as r:
        return json.loads(r.read().decode("utf-8")).get("data", {})


def main() -> None:
    # marine titles -- ORIGINAL 27 frozen-corpus assets only (exclude
    # ast_* registered 2026-11-14, after every frozen experiment)
    page = get("/knowledge/assets?page=1&page_size=100")
    marine_titles = [a.get("title", "") for a in page.get("items", [])
                     if not a["asset_id"].startswith("ast_")]
    # fire titles
    fire_manifest = json.loads((AR / "fire_domain_manifest.json").read_text(encoding="utf-8"))
    fire_titles = [a["title"] for a in fire_manifest["assets"]]

    marine = pairwise_stats(marine_titles)
    fire = pairwise_stats(fire_titles)

    out = {
        "registration": "R-KN-07-title-distinctiveness",
        "run_at": datetime.now(timezone.utc).isoformat(),
        "hypothesis": ("high intra-corpus title similarity (near-duplicate "
                       "titles) -> BM25 wins title queries; low similarity "
                       "-> dense wins; predicts the type->system mapping "
                       "per domain"),
        "marine": marine,
        "fire": fire,
        "title_query_winner": {"marine": "BM25 (.901 hit@1)",
                               "fire": "Dense+Rerank (1.000 hit@1)"},
    }
    (AR / "title_distinctiveness.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
