"""Aggregate the 3-seed perception repeat into mean/std and best-vs-last deltas.

Reads artifacts/metrics/public_floatwaste_yolo11_test_seed{s}_{best,last}.json
(produced by scripts/run_seed_repeats.sh) and writes seed_repeat_summary.json.
"""
from __future__ import annotations

import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MET = ROOT / "artifacts" / "metrics"
SEEDS = (0, 1, 2)
REGIONS = ("Indonesia", "NSW", "Hobart")


def load(seed: int, weights: str) -> dict:
    return json.loads(
        (MET / f"public_floatwaste_yolo11_test_seed{seed}_{weights}.json")
        .read_text(encoding="utf-8")
    )


def agg(vals: list[float]) -> dict:
    return {
        "mean": round(statistics.mean(vals), 4),
        "std": round(statistics.stdev(vals), 4),
        "min": round(min(vals), 4),
        "max": round(max(vals), 4),
        "values": [round(v, 4) for v in vals],
    }


def main() -> None:
    best = {s: load(s, "best") for s in SEEDS}
    last = {s: load(s, "last") for s in SEEDS}

    def headline(d: dict) -> tuple[float, float, float]:
        m = d["metrics"]
        return (m["headline"]["mAP50"], m["headline"]["mAP50_95"],
                m["per_class"]["litter"]["best_f1"]["f1"])

    hb = [headline(best[s]) for s in SEEDS]
    hl = [headline(last[s]) for s in SEEDS]
    summary = {
        "n_seeds": len(SEEDS),
        "stack": "torch 2.9.1+cu128 / ultralytics 8.4.115 (current at repeat time)",
        "best": {
            "mAP50": agg([h[0] for h in hb]),
            "mAP50_95": agg([h[1] for h in hb]),
            "best_f1": agg([h[2] for h in hb]),
            "by_region_mAP50": {
                r: agg([best[s]["metrics"]["by_region"][r]["litter"]["mAP50"]
                        for s in SEEDS])
                for r in REGIONS
            },
        },
        "last": {
            "mAP50": agg([h[0] for h in hl]),
            "mAP50_95": agg([h[1] for h in hl]),
            "by_region_mAP50": {
                r: agg([last[s]["metrics"]["by_region"][r]["litter"]["mAP50"]
                        for s in SEEDS])
                for r in REGIONS
            },
        },
        "last_minus_best_by_region_mAP50": {
            r: {
                "per_seed": [
                    round(last[s]["metrics"]["by_region"][r]["litter"]["mAP50"]
                          - best[s]["metrics"]["by_region"][r]["litter"]["mAP50"], 4)
                    for s in SEEDS
                ],
            }
            for r in REGIONS
        },
        "original_single_run_reference": {
            "mAP50": 0.5135, "mAP50_95": 0.3444, "best_f1": 0.5376,
            "note": "historical single run, older stack; superseded by 3-seed mean",
        },
    }
    for r in REGIONS:
        d = summary["last_minus_best_by_region_mAP50"][r]["per_seed"]
        summary["last_minus_best_by_region_mAP50"][r]["all_negative"] = all(x < 0 for x in d)
    dest = MET / "seed_repeat_summary.json"
    dest.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()