#!/usr/bin/env python3
"""Learned-router baseline for the two-system rule router (PAKDD rebuttal).

Question a reviewer will ask: "one string statistic suffices" is claimed but
never compared against a LEARNED router. This script trains a logistic
regression on runtime-computable features (no benchmark-label leakage:

    title_cover  - max character-bigram coverage vs any registered title
    nodes_matched- ontology nodes matched by the query
    q_len        - query length in characters

label = which system ranks the gold higher for that question (BM25 vs
Lex+Graph, from frozen per-item rankings). 5-fold stratified CV; all routed
metrics are out-of-fold. Compares rule router (title_cover >= 0.5), learned
router, per-type oracle, and the best single system, plus paired Wilcoxon
(rule vs learned, out-of-fold RR).

Writes artifacts/knowledge-retrieval-eval/learned_router_baseline.json.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from scipy.stats import wilcoxon
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parent.parent
AR = ROOT / "artifacts" / "knowledge-retrieval-eval"


def rr_of(ranked: list[str], gold: set[str]) -> float:
    pos = next((i + 1 for i, a in enumerate(ranked) if a in gold), 0)
    return 1.0 / pos if pos else 0.0


def hit(ranked: list[str], gold: set[str], k: int) -> float:
    return 1.0 if any(a in gold for a in ranked[:k]) else 0.0


def main() -> None:
    bench = json.loads((AR / "benchmark.json").read_text(encoding="utf-8"))
    snap = json.loads((AR / "eval_306_snapshot.json").read_text(encoding="utf-8"))
    bm25 = json.loads((AR / "bm25_ablation.json").read_text(encoding="utf-8"))
    rout = json.loads((AR / "routing_eval.json").read_text(encoding="utf-8"))

    base = snap["per_item"]["baseline"]
    golds = {q["id"]: (set(q["gold_asset_ids"]), q["category"])
             for q in bench["items"] if q["category"] != "refuse"}
    rp = rout["per_item"]

    ids = sorted(golds)
    X, y, meta = [], [], []
    for qid in ids:
        gold, cat = golds[qid]
        rr_b = rr_of(bm25["per_item"][qid]["ranked_assets"], gold)
        rr_g = rr_of(base[qid]["ranked_assets"], gold)
        feat = [rp[qid]["title_cover"], rp[qid]["nodes_matched"],
                len(rp[qid].get("question", "")) or
                len(next(q["question"] for q in bench["items"] if q["id"] == qid))]
        X.append(feat)
        y.append(1 if rr_b > rr_g else 0)  # 1 -> route to BM25
        meta.append(qid)
    X = np.array(X, dtype=float)
    y = np.array(y)
    lens = np.array([
        len(next(q["question"] for q in bench["items"] if q["id"] == qid))
        for qid in meta], dtype=float)
    X[:, 2] = lens  # question length from the benchmark itself

    # ---- out-of-fold learned router ----
    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=20261026)
    learned_route = np.zeros(len(ids), dtype=int)
    for tr, te in skf.split(X, y):
        sc = StandardScaler().fit(X[tr])
        clf = LogisticRegression(max_iter=2000).fit(sc.transform(X[tr]), y[tr])
        learned_route[te] = clf.predict(sc.transform(X[te]))

    def routed_metrics(route: np.ndarray) -> dict:
        h1 = h5 = rr = 0.0
        per_rr = []
        for i, qid in enumerate(ids):
            use_bm25 = route[i] == 1
            ranked = (bm25["per_item"][qid]["ranked_assets"] if use_bm25
                      else base[qid]["ranked_assets"])
            gold = golds[qid][0]
            h1 += hit(ranked, gold, 1)
            h5 += hit(ranked, gold, 5)
            r = rr_of(ranked, gold)
            rr += r
            per_rr.append(r)
        n = len(ids)
        return {"hit@1": round(h1 / n, 4), "hit@5": round(h5 / n, 4),
                "mrr": round(rr / n, 4)}, np.array(per_rr)

    rule_route = np.array([1 if rp[qid]["title_cover"] >= 0.5 else 0 for qid in ids])
    # per-type oracle (upper bound): route by category
    oracle_route = np.array(
        [1 if golds[qid][1] == "single" else 0 for qid in ids])

    learned, rr_learned = routed_metrics(learned_route)
    rule, rr_rule = routed_metrics(rule_route)
    oracle, _ = routed_metrics(oracle_route)

    # label agreement / route accuracy
    acc_learned = float((learned_route == y).mean())
    acc_rule = float((rule_route == y).mean())

    # best single system overall (from frozen artifacts)
    singles = {}
    for name, per in (("bm25", bm25["per_item"]), ("lex_graph", base)):
        h1 = h5 = rr = 0.0
        for qid in ids:
            gold = golds[qid][0]
            h1 += hit(per[qid]["ranked_assets"], gold, 1)
            h5 += hit(per[qid]["ranked_assets"], gold, 5)
            rr += rr_of(per[qid]["ranked_assets"], gold)
        singles[name] = {"hit@1": round(h1 / len(ids), 4),
                         "hit@5": round(h5 / len(ids), 4),
                         "mrr": round(rr / len(ids), 4)}

    # paired Wilcoxon: rule vs learned (out-of-fold)
    diff = rr_rule - rr_learned
    if np.allclose(diff, 0):
        w_p = 1.0
    else:
        w_p = float(wilcoxon(diff, zero_method="wilcox").pvalue)

    out = {
        "registration": "R-KN-07-learned-router",
        "run_at": datetime.now(timezone.utc).isoformat(),
        "design": ("logistic regression on runtime-computable features "
                   "[title_cover, nodes_matched, q_len]; label = which "
                   "system ranks gold higher; 5-fold stratified CV, "
                   "out-of-fold routed metrics; no category feature used"),
        "label_balance": {"to_bm25": int(y.sum()), "to_graph": int((1 - y).sum())},
        "route_accuracy_vs_system_choice": {
            "learned": round(acc_learned, 4), "rule": round(acc_rule, 4)},
        "overall": {"rule_router": rule, "learned_router": learned,
                    "per_type_oracle": oracle, "singles": singles},
        "wilcoxon_rule_vs_learned_rr": {"p": w_p,
                                        "mean_rr_diff": round(float(diff.mean()), 5)},
        "coefs_note": "coefficients vary per fold; feature importance via CV scores only",
    }
    (AR / "learned_router_baseline.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out["overall"], indent=1))
    print("route-acc:", out["route_accuracy_vs_system_choice"],
          "wilcoxon p:", w_p)


if __name__ == "__main__":
    main()
