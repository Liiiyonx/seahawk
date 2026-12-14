#!/usr/bin/env python3
"""Paired significance tests for the three extension sets (paper robustness).

Same protocol as compute_significance.py: per-question reciprocal rank,
two-sided Wilcoxon signed-rank, zero differences dropped (scipy
zero_method='wilcox'). Sets:
  title_para (81)  -- LLM-paraphrased title queries
  entity_e1  (100) -- second entity template over the same 100 entities
Writes extension_significance.json.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

from scipy.stats import wilcoxon

ROOT = Path(__file__).resolve().parent.parent
AR = ROOT / "artifacts" / "knowledge-retrieval-eval"


def rr(rec, gold):
    ranked = rec.get("ranked_assets", [])
    pos = next((i + 1 for i, a in enumerate(ranked) if a in gold), 0)
    return 1.0 / pos if pos else 0.0


def tests(per_item, items):
    out = {}
    for a, b in combinations(per_item.keys(), 2):
        xa, xb = [], []
        for it in items:
            g = set(it["gold_asset_ids"])
            da = rr(per_item[a][it["id"]], g)
            db = rr(per_item[b][it["id"]], g)
            if da != db:
                xa.append(da)
                xb.append(db)
        if len(xa) < 2:
            out[f"{a} vs {b}"] = {"p": None, "n_nonzero": len(xa)}
            continue
        try:
            p = float(wilcoxon(xa, xb, alternative="two-sided").pvalue)
        except ValueError:
            p = None
        out[f"{a} vs {b}"] = {"p": p, "n_nonzero": len(xa)}
    return out


def main() -> None:
    bench = json.loads((AR / "benchmark.json").read_text(encoding="utf-8"))
    para = json.loads((AR / "title_para_results.json").read_text(encoding="utf-8"))
    e1 = json.loads((AR / "entity_e1_results.json").read_text(encoding="utf-8"))

    singles = [q for q in bench["items"] if q["category"] == "single"]
    s2 = [q for q in bench["items"] if q["category"] == "single2"]
    para_items = [dict(q, id=q["id"] + "-para") for q in singles]
    e1_items = [dict(q, id=q["id"] + "-e1") for q in s2]

    out = {"registration": "R-KN-07-extension-significance",
           "run_at": datetime.now(timezone.utc).isoformat(),
           "protocol": ("per-question reciprocal rank, two-sided paired "
                        "Wilcoxon signed-rank, zero differences dropped"),
           "title_para": tests(para["per_item"], para_items),
           "entity_e1": tests(e1["per_item"], e1_items)}
    (AR / "extension_significance.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    for setname in ("title_para", "entity_e1"):
        print(setname)
        for k, v in out[setname].items():
            p = v["p"]
            ps = f"{p:.3g}" if p is not None else "None"
            print(f"  {k}: p={ps} (n_diff={v['n_nonzero']})")


if __name__ == "__main__":
    main()
