#!/usr/bin/env python3
"""Template leave-one-out robustness for the R-KN-07 benchmark conclusions.

Motivation (PAKDD 2027 rebuttal-proofing): the benchmark's fixed templates
could, in principle, manufacture the paper's headline conclusions. This
script recomputes every per-type conclusion after removing each template
family in turn, entirely offline from the frozen artifacts:

  - single:   3 template families (prefix-matched, exact strings from
              build_retrieval_benchmark.py SINGLE_TEMPLATES)
  - entity:   2 template families (ENTITY_TEMPLATES)
  - multihop: single template -> not foldable, checked as-is

Configs ranked per item: BM25, Lex+Graph, Dense+Rerank, RRF Hybrid, TB Hybrid,
Rule Router (frozen per_item rankings; no retrieval reruns).

Conclusion checks per fold:
  C1  BM25 keeps the best title hit@1 among all six configs
  C2  Lex+Graph keeps the best entity hit@5
  C3  Dense+Rerank stays worst-or-tied-worst on every answerable type
  C4  Rule router overall hit@5 >= every single config on the reduced set

Writes artifacts/knowledge-retrieval-eval/robustness_template_loo.json.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AR = ROOT / "artifacts" / "knowledge-retrieval-eval"

SINGLE_MARKS = [
    ("t0", lambda q: q.startswith("根据") and "的有关规定" in q),
    ("t1", lambda q: "相关的管理文件主要讲了" in q),
    ("t2", lambda q: q.startswith("请检索与")),
]
ENTITY_MARKS = [
    ("e0", lambda q: q.startswith("关于") and "管理要求是什么" in q),
    ("e1", lambda q: q.endswith("工作应遵循哪些规定？")),
]


def load_all():
    bench = json.loads((AR / "benchmark.json").read_text(encoding="utf-8"))
    snap = json.loads((AR / "eval_306_snapshot.json").read_text(encoding="utf-8"))
    bm25 = json.loads((AR / "bm25_ablation.json").read_text(encoding="utf-8"))
    rout = json.loads((AR / "routing_eval.json").read_text(encoding="utf-8"))
    configs = {
        "bm25": bm25["per_item"],
        "lex_graph": snap["per_item"]["baseline"],
        "dense_rerank": snap["per_item"]["twostage"],
        "rrf_hybrid": snap["per_item"]["hybrid_rrf"],
        "tb_hybrid": snap["per_item"]["hybrid_v3_titleboost"],
        "rule_router": rout["per_item"],
    }
    golds = {q["id"]: (set(q["gold_asset_ids"]), q["category"], q["question"])
             for q in bench["items"]}
    return configs, golds


def metrics(rankings: dict, ids: list[str], golds: dict, k5: int = 5) -> dict:
    h1 = h5 = rr = 0.0
    for qid in ids:
        ranked = rankings.get(qid, {}).get("ranked_assets", [])
        gold = golds[qid][0]
        pos = next((i + 1 for i, a in enumerate(ranked) if a in gold), 0)
        h1 += pos == 1
        h5 += 1 <= pos <= k5
        rr += 1.0 / pos if pos else 0.0
    n = len(ids)
    return {"n": n, "hit@1": round(h1 / n, 4), "hit@5": round(h5 / n, 4),
            "mrr": round(rr / n, 4)} if n else {"n": 0}


def template_family(question: str, category: str):
    if category == "single":
        for name, pred in SINGLE_MARKS:
            if pred(question):
                return name
    elif category == "single2":
        for name, pred in ENTITY_MARKS:
            if pred(question):
                return name
    return None


def main() -> None:
    configs, golds = load_all()
    fam = {qid: template_family(q[2], q[1]) for qid, q in golds.items()}

    answerable = [qid for qid, g in golds.items() if g[1] != "refuse"]
    full = {}
    for cat in ("single", "single2", "multihop"):
        ids = [q for q in answerable if golds[q][1] == cat]
        full[cat] = {c: metrics(r, ids, golds) for c, r in configs.items()}
    overall = {c: metrics(r, answerable, golds) for c, r in configs.items()}

    folds = []
    checks_summary = {"C1_bm25_title_hit1": 0, "C2_lex_entity_hit5": 0,
                      "C3_dense_worst_all_types": 0, "C4_router_ge_singles": 0}
    n_folds = 0
    # entity questions all use one template family (build used
    # ENTITY_TEMPLATES[:1]); only the title type has foldable families
    fold_spec = [("single", ["t0", "t1", "t2"])]
    for cat, families in fold_spec:
        for drop in families:
            n_folds += 1
            keep = [q for q in answerable
                    if golds[q][1] != cat or fam[q] != drop]
            per_cat = {}
            for c2 in ("single", "single2", "multihop"):
                ids = [q for q in keep if golds[q][1] == c2]
                per_cat[c2] = {c: metrics(r, ids, golds) for c, r in configs.items()}
            over = {c: metrics(r, keep, golds) for c, r in configs.items()}

            c1 = max(per_cat["single"], key=lambda c: per_cat["single"][c]["hit@1"]) == "bm25"
            c2 = max(per_cat["single2"], key=lambda c: per_cat["single2"][c]["hit@5"]) == "lex_graph"
            c3 = all(min(per_cat[t2], key=lambda c: per_cat[t2][c]["hit@5"]) == "dense_rerank"
                     for t2 in ("single", "single2", "multihop"))
            singles = ["bm25", "lex_graph", "dense_rerank", "rrf_hybrid", "tb_hybrid"]
            c4 = all(over["rule_router"]["hit@5"] >= over[s]["hit@5"] for s in singles)
            checks_summary["C1_bm25_title_hit1"] += c1
            checks_summary["C2_lex_entity_hit5"] += c2
            checks_summary["C3_dense_worst_all_types"] += c3
            checks_summary["C4_router_ge_singles"] += c4
            folds.append({
                "drop": f"{cat}:{drop}",
                "kept_n": len(keep),
                "title_hit@1": {c: per_cat["single"][c]["hit@1"] for c in configs},
                "entity_hit@5": {c: per_cat["single2"][c]["hit@5"] for c in configs},
                "multihop_hit@5": {c: per_cat["multihop"][c]["hit@5"] for c in configs},
                "overall": {"router_hit@5": over["rule_router"]["hit@5"],
                            "router_mrr": over["rule_router"]["mrr"],
                            "best_single_hit@5": max(over[s]["hit@5"] for s in singles)},
                "checks": {"C1": c1, "C2": c2, "C3": c3, "C4": c4},
            })

    # template coverage sanity: every single/single2 item must match a family
    unmatched = [qid for qid in answerable
                 if golds[qid][1] in ("single", "single2") and fam[qid] is None]
    out = {
        "registration": "R-KN-07-robustness",
        "run_at": datetime.now(timezone.utc).isoformat(),
        "method": ("offline recomputation over frozen per-item rankings; "
                   "template family prefix-matched from the fixed template "
                   "strings in build_retrieval_benchmark.py"),
        "foldable_types": {"single": 3, "single2": 1, "multihop": 1},
        "note": ("entity and multihop types each rest on a single template "
                 "family, so only the title type is leave-one-out foldable; "
                 "C2/C3 are checked unfolded for those types"),
        "folds": n_folds,
        "unmatched_template_items": unmatched,
        "checks_summary": checks_summary,
        "full_metrics": {"per_category": full, "overall": overall},
        "loo_folds": folds,
    }
    out_path = AR / "robustness_template_loo.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"folds={n_folds} unmatched={len(unmatched)}")
    print("checks:", checks_summary)
    for f in folds:
        print(f["drop"], f["checks"], "router_hit@5", f["overall"]["router_hit@5"],
              "best_single", f["overall"]["best_single_hit@5"])


if __name__ == "__main__":
    main()
