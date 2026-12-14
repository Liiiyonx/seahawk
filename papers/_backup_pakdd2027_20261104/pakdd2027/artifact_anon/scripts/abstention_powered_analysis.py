#!/usr/bin/env python3
"""Powered abstention analysis: 47 refusal queries vs 301 answerable.

Combines the frozen 5-refusal run with the 42-question refusal extension
(refuse_ext_results.json) to give the abstention section statistical power
it previously lacked. For each abstention configuration (Lex+Graph, BM25,
Dense+Rerank) reports:

  - answerable top-1 score distribution (min, p5, median, max, n=301)
  - refusal top-1 score distribution (min, median, max, n=47)
  - the three behaviours: zero-floor overlap / inversion / low-tail overlap,
    now with a powered test (Mann-Whitney U + AUC of score-based refusal)
  - threshold portability: per-config Youden-optimal cutoff, and its
    accuracy when applied to the other two configurations

Writes abstention_powered.json.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from scipy.stats import mannwhitneyu

ROOT = Path(__file__).resolve().parent.parent
AR = ROOT / "artifacts" / "knowledge-retrieval-eval"


def scores(per_item, ids):
    return [per_item[i]["top1_score"] for i in ids if i in per_item]


def quantile(xs, q):
    xs = sorted(xs)
    if not xs:
        return None
    return xs[min(len(xs) - 1, int(q * (len(xs) - 1)))]


def auc(scored_pos, scored_neg):
    """scored_pos = answerable (higher = better-separable), neg = refusal."""
    n_pos, n_neg = len(scored_pos), len(scored_neg)
    if not n_pos or not n_neg:
        return None
    rank_sum = 0
    for p in scored_pos:
        for n in scored_neg:
            if p > n:
                rank_sum += 1
            elif p == n:
                rank_sum += 0.5
    return round(rank_sum / (n_pos * n_neg), 4)


def youden_cutoff(ans, ref):
    """Find the cutoff c that maximizes (TPR + TNR) for answerable>=c, refuse<c."""
    pts = sorted(set(ans + ref))
    best_c, best_y = 0, -1
    for c in pts:
        tp = sum(a >= c for a in ans)
        tn = sum(r < c for r in ref)
        tpr = tp / len(ans)
        tnr = tn / len(ref)
        y = tpr + tnr
        if y > best_y:
            best_y, best_c = y, c
    return best_c, round(best_y - 1, 4)  # Youden J


def accuracy_at(ans, ref, c):
    tp = sum(a >= c for a in ans)
    tn = sum(r < c for r in ref)
    return round((tp + tn) / (len(ans) + len(ref)), 4)


def main() -> None:
    snap = json.loads((AR / "eval_306_snapshot.json").read_text(encoding="utf-8"))
    bench = json.loads((AR / "benchmark.json").read_text(encoding="utf-8"))
    ext = json.loads((AR / "refuse_ext_results.json").read_text(encoding="utf-8"))

    answerable_ids = [q["id"] for q in bench["items"] if q["category"] != "refuse"]
    refuse_frozen_ids = [q["id"] for q in bench["items"] if q["category"] == "refuse"]

    configs = {
        "lex_graph": ("baseline", snap["per_item"]["baseline"]),
        "bm25": ("bm25", json.loads((AR / "bm25_ablation.json").read_text(encoding="utf-8"))["per_item"]),
        "dense_rerank": ("twostage", snap["per_item"]["twostage"]),
    }

    out = {"registration": "R-KN-07-abstention-powered",
           "run_at": datetime.now(timezone.utc).isoformat(),
           "n_answerable": len(answerable_ids), "n_refusal": 47,
           "configs": {}}
    for name, (key, per_) in configs.items():
        ans = scores(per_, answerable_ids)
        ref_fr = scores(per_, refuse_frozen_ids)
        ref_ex = [ext["per_item"][key][i["id"]]["top1_score"]
                  for i in [{"id": f"refuse-ext-{j:02d}"} for j in range(1, 43)]]
        ref = ref_fr + ref_ex
        ref = [r for r in ref if r is not None]

        # Mann-Whitney (one-sided: answerable > refusal)
        if len(ans) and len(ref):
            try:
                u, p = mannwhitneyu(ans, ref, alternative="greater")
                mw_p = round(float(p), 6)
            except Exception:
                mw_p = None
        else:
            mw_p = None

        c_opt, j = youden_cutoff(ans, ref)
        port = {}
        for other, (okey, oper) in configs.items():
            oans = scores(oper, answerable_ids)
            oref_fr = scores(oper, refuse_frozen_ids)
            oref_ex = [ext["per_item"][okey][i["id"]]["top1_score"]
                       for i in [{"id": f"refuse-ext-{j:02d}"} for j in range(1, 43)]]
            oref = [r for r in oref_fr + oref_ex if r is not None]
            port[other] = {"own_optimal_acc": accuracy_at(oans, oref, youden_cutoff(oans, oref)[0]),
                           "applied_from_" + name + "_cutoff_acc": accuracy_at(oans, oref, c_opt)}

        # behaviour classification
        ans_min = min(ans)
        ref_max = max(ref)
        if ans_min == 0 and ref_max > quantile(ans, 0.5):
            behaviour = "zero-floor overlap"
        elif ref_max > ans_min and ref_max > quantile(ans, 0.25):
            behaviour = "inversion" if quantile(ref, 0.5) > ans_min else "low-tail overlap"
        else:
            behaviour = "separable" if auc(ans, ref) and auc(ans, ref) > 0.7 else "weak overlap"

        out["configs"][name] = {
            "answerable": {"min": ans_min, "p5": quantile(ans, 0.05),
                           "median": quantile(ans, 0.5), "max": max(ans), "n": len(ans)},
            "refusal": {"min": min(ref), "median": quantile(ref, 0.5),
                        "max": ref_max, "n": len(ref)},
            "mannwhitney_p_answerable_gt_refusal": mw_p,
            "score_auc_answerable_vs_refusal": auc(ans, ref),
            "youden_optimal_cutoff": c_opt, "youden_J": j,
            "optimal_cutoff_accuracy": accuracy_at(ans, ref, c_opt),
            "behaviour": behaviour,
            "threshold_portability": port,
        }
    (AR / "abstention_powered.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out["configs"], ensure_ascii=False, indent=1)[:2500])


if __name__ == "__main__":
    main()
