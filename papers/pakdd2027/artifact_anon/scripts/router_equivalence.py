#!/usr/bin/env python3
"""Router-vs-oracle agreement analysis over the frozen snapshot.

Reports, for the 301 answerable queries, how often the rule router and the
per-type oracle (title->BM25, entity/multi-hop->Lex+Graph) disagree, the
identical hit@5, the mean MRR difference and its paired-bootstrap 95% CI.
Deterministic (seed 0); no model calls.

Output: artifacts/router_equivalence.json
"""
from __future__ import annotations

import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AR = ROOT / "artifacts"


def rr(ranked: list[str], gold: set[str]) -> float:
    r = next((i + 1 for i, a in enumerate(ranked) if a in gold), None)
    return 1.0 / r if r else 0.0


def main() -> int:
    bench = json.loads((AR / "benchmark.json").read_text(encoding="utf-8"))
    rout = json.loads((AR / "routing_eval.json").read_text(encoding="utf-8"))
    snap = json.loads((AR / "eval_306_snapshot.json").read_text(encoding="utf-8"))
    bm = json.loads((AR / "bm25_ablation.json").read_text(encoding="utf-8"))
    items = [it for it in bench["items"] if it["category"] != "refuse"]

    router, oracle = [], []
    for it in items:
        g = set(it["gold_asset_ids"])
        router.append(rr(rout["per_item"][it["id"]]["ranked_assets"], g))
        src = bm["per_item"][it["id"]] if it["category"] == "single" \
            else snap["per_item"]["baseline"][it["id"]]
        oracle.append(rr(src["ranked_assets"], g))
    d = [a - b for a, b in zip(router, oracle)]

    random.seed(0)
    boot = []
    for _ in range(20000):
        s = [d[random.randrange(len(d))] for _ in range(len(d))]
        boot.append(sum(s) / len(s))
    boot.sort()
    n = len(items)
    out = {
        "n_answerable": n,
        "disagreeing_pairs": sum(1 for x in d if x != 0),
        "hit@1_router": round(sum(1 for x in router if x >= 1.0) / n, 4),
        "hit@1_oracle": round(sum(1 for x in oracle if x >= 1.0) / n, 4),
        "hit@5_router": round(sum(1 for x in router if x >= 0.2) / n, 4),
        "hit@5_oracle": round(sum(1 for x in oracle if x >= 0.2) / n, 4),
        "mrr_router": round(sum(router) / n, 4),
        "mrr_oracle": round(sum(oracle) / n, 4),
        "mean_mrr_diff": round(sum(d) / n, 4),
        "ci95_low": round(boot[500], 4),
        "ci95_high": round(boot[19499], 4),
        "bootstrap_resamples": 20000,
        "protocol": "paired bootstrap over the 301 answerable queries, seed 0; "
                    "oracle = per-type best system (title->BM25, entity/multi-hop->Lex+Graph)",
    }
    (AR / "router_equivalence.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
