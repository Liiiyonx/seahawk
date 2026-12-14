#!/usr/bin/env python3
"""Package 4 (R-KN-07): paraphrase robustness of the title-coverage router.

Compares the frozen single-category benchmark (81 title-lookup questions that
quote document titles) against the LLM-paraphrased variants of the same
questions. Reports per-system hit@1/hit@5/MRR, the title_bigram coverage
distribution, and the route share, so the paper can quantify how much of the
router's title signal is benchmark construction versus generalisable routing.

Inputs:  benchmark.json, eval_306_snapshot.json, bm25_ablation.json,
         routing_eval.json, title_para_results.json
Outputs: paraphrase_robustness.json
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AR = ROOT / "artifacts" / "knowledge-retrieval-eval"


def metrics(per, items):
    h1 = h5 = rr = 0.0
    for it in items:
        rec = per.get(it["id"])
        if not rec:
            continue
        ranked = rec.get("ranked_assets", [])
        gold = set(it["gold_asset_ids"])
        pos = next((k + 1 for k, a in enumerate(ranked) if a in gold), 0)
        h1 += pos == 1
        h5 += 1 <= pos <= 5
        rr += 1.0 / pos if pos else 0.0
    n = len(items)
    return {"n": n, "hit@1": round(h1 / n, 4), "hit@5": round(h5 / n, 4),
            "mrr": round(rr / n, 4)}


def quantile(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * (len(xs) - 1)))] if xs else None


def main() -> None:
    bench = json.loads((AR / "benchmark.json").read_text(encoding="utf-8"))
    snap = json.loads((AR / "eval_306_snapshot.json").read_text(encoding="utf-8"))
    bm25 = json.loads((AR / "bm25_ablation.json").read_text(encoding="utf-8"))
    routing = json.loads((AR / "routing_eval.json").read_text(encoding="utf-8"))
    para = json.loads((AR / "title_para_results.json").read_text(encoding="utf-8"))

    frozen_items = [q for q in bench["items"] if q["category"] == "single"]
    para_items = [dict(q, id=q["id"] + "-para") for q in frozen_items]

    frozen_sys = {
        "baseline": snap["per_item"]["baseline"],
        "bm25": bm25["per_item"],
        "twostage": snap["per_item"]["twostage"],
        "router": routing["per_item"],
    }
    para_sys = {k: para["per_item"][k] for k in
                ("baseline", "bm25", "twostage", "router")}

    frozen_cov = [routing["per_item"][q["id"]]["title_cover"] for q in frozen_items]
    para_cov = [para["per_item"]["router"][q["id"]] ["title_cover"] for q in para_items]
    frozen_routes = {q["id"]: ("bm25" if routing["per_item"][q["id"]]["title_cover"] >= 0.5 else "baseline") for q in frozen_items}
    para_routes = {q["id"]: para["per_item"]["router"][q["id"]]["route"] for q in para_items}

    def cover_stats(covs):
        return {"min": round(min(covs), 3), "median": round(quantile(covs, 0.5), 3),
                "p75": round(quantile(covs, 0.75), 3), "max": round(max(covs), 3),
                "ge_0.5": sum(c >= 0.5 for c in covs), "n": len(covs)}

    def route_share(rs):
        share = {}
        for v in rs.values():
            share[v] = share.get(v, 0) + 1
        return share

    out = {
        "registration": "R-KN-07-paraphrase-robustness",
        "run_at": datetime.now(timezone.utc).isoformat(),
        "n_questions": len(frozen_items),
        "paraphrase_models": para.get("models_used") or [para.get("model")],
        "frozen": {k: metrics(v, frozen_items) for k, v in frozen_sys.items()},
        "paraphrase": {k: metrics(v, para_items) for k, v in para_sys.items()},
        "delta_hit1": {k: round(metrics(para_sys[k], para_items)["hit@1"]
                                - metrics(frozen_sys[k], frozen_items)["hit@1"], 4)
                       for k in frozen_sys},
        "coverage_frozen": cover_stats(frozen_cov),
        "coverage_paraphrase": cover_stats(para_cov),
        "routes_frozen": route_share(frozen_routes),
        "routes_paraphrase": route_share(para_routes),
        "note": ("hit@5 saturates at 1.0 on both sets: the corpus has 27 assets "
                 "and lists are 8 long, so only hit@1 and MRR discriminate."),
    }
    (AR / "paraphrase_robustness.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: out[k] for k in
                      ("frozen", "paraphrase", "delta_hit1", "coverage_frozen",
                       "coverage_paraphrase", "routes_frozen", "routes_paraphrase")},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
