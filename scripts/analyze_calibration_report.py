"""Offline paired audit of the frozen 306-question production calibration."""
from __future__ import annotations

import argparse
import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = ROOT / "artifacts" / "knowledge-retrieval-eval"
SEED = 20261124
REPLICATES = 10000
METRICS = ("hit@1", "hit@5", "mrr")
CATEGORIES = ("single", "single2", "multihop")


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def percentile(sorted_values: list[float], probability: float) -> float:
    position = (len(sorted_values) - 1) * probability
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    weight = position - lower
    return sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight


def bootstrap_mean(values: list[float], rng: random.Random) -> dict:
    if not values:
        raise ValueError("bootstrap input is empty")
    samples = []
    n = len(values)
    for _ in range(REPLICATES):
        samples.append(sum(values[rng.randrange(n)] for _ in range(n)) / n)
    samples.sort()
    return {
        "estimate": round(mean(values), 6),
        "ci95_percentile": [round(percentile(samples, 0.025), 6), round(percentile(samples, 0.975), 6)],
        "method": "question-level percentile bootstrap",
        "replicates": REPLICATES,
        "seed": SEED,
    }


def bootstrap_paired(left: list[float], right: list[float], rng: random.Random) -> dict:
    if len(left) != len(right) or not left:
        raise ValueError("paired bootstrap inputs must be non-empty and equal-length")
    differences = [a - b for a, b in zip(left, right)]
    samples = []
    n = len(differences)
    for _ in range(REPLICATES):
        samples.append(sum(differences[rng.randrange(n)] for _ in range(n)) / n)
    samples.sort()
    nonpositive = sum(value <= 0 for value in samples) / len(samples)
    return {
        "mean_difference": round(mean(differences), 6),
        "ci95_percentile": [round(percentile(samples, 0.025), 6), round(percentile(samples, 0.975), 6)],
        "bootstrap_probability_difference_le_0": round(nonpositive, 4),
        "n_pairs": n,
        "replicates": REPLICATES,
        "seed": SEED,
        "interpretation_boundary": "Fixed-corpus question resampling; not a new train/test split, retraining experiment or field-generalization test.",
    }


def expected_route(category: str) -> str:
    if category == "single":
        return "title"
    if category in {"single2", "multihop"}:
        return "entity_or_multihop"
    raise ValueError(f"no route label for category: {category}")


def domain_of(item_id: str) -> str:
    if "-" not in item_id:
        raise ValueError(f"cannot parse benchmark domain: {item_id}")
    match = re.match(r"^(.+?)-\d+(?:-\d+)?$", item_id.split("-", 1)[1])
    if not match:
        raise ValueError(f"cannot parse benchmark domain: {item_id}")
    return match.group(1)


def failure_kind(metrics: dict) -> str:
    if metrics["hit@1"] == 1:
        return "top1_hit"
    if metrics["hit@5"] == 1:
        return "top5_hit_not_top1"
    return "top5_miss"


def confusion_at(scores: dict[str, float], cutoff: float) -> dict:
    answerable = [item for item in scores.values() if item["category"] != "refuse" and item["category"] != "refuse_ext"]
    refusal = [item for item in scores.values() if item["category"] in {"refuse", "refuse_ext"}]
    if not answerable or not refusal:
        raise ValueError("refusal calibration requires both answerable and refusal samples")
    tp = sum(item["score"] < cutoff for item in refusal)
    fn = len(refusal) - tp
    fp = sum(item["score"] < cutoff for item in answerable)
    tn = len(answerable) - fp
    return {
        "cutoff": cutoff,
        "answerable_n": len(answerable),
        "refusal_n": len(refusal),
        "true_positive_refusal": tp,
        "false_negative_answer_escaped_gate": fn,
        "false_positive_answer_refused": fp,
        "true_negative_answer_passed": tn,
        "refusal_recall": round(tp / len(refusal), 6),
        "false_refusal_rate": round(fp / len(answerable), 6),
        "meets_95_10_target": tp / len(refusal) >= 0.95 and fp / len(answerable) <= 0.10,
    }


def build_audit(calibration: dict, benchmark: dict) -> dict:
    items = benchmark["items"]
    per_item = calibration["per_item"]
    if len(items) != 306 or len(per_item) != 348:
        raise ValueError(f"unexpected frozen sample counts: benchmark={len(items)}, per_item={len(per_item)}")
    if benchmark["asset_count"] != calibration["benchmark"]["asset_count"]:
        raise ValueError("benchmark asset counts differ")
    if any(item["id"] not in per_item for item in items):
        raise ValueError("benchmark/calibration item IDs do not match")

    rng = random.Random(SEED)
    overall = {}
    for system in ("pure_lexical", "lex_graph", "routed"):
        overall[system] = {}
        for metric in METRICS:
            values = [per_item[item["id"]][system][metric] for item in items if item["category"] != "refuse"]
            overall[system][metric] = bootstrap_mean(values, rng)
    paired = {}
    for metric in METRICS:
        routed_values = [per_item[item["id"]]["routed"][metric] for item in items if item["category"] != "refuse"]
        baseline_values = [per_item[item["id"]]["lex_graph"][metric] for item in items if item["category"] != "refuse"]
        paired[f"routed_minus_lex_graph_{metric}"] = bootstrap_paired(routed_values, baseline_values, rng)

    category_rows = {}
    failure_rows = []
    domain_counts: dict[str, Counter] = defaultdict(Counter)
    for category in CATEGORIES:
        selected = [item for item in items if item["category"] == category]
        kinds = Counter(failure_kind(per_item[item["id"]]["routed"]) for item in selected)
        route_errors = sum(per_item[item["id"]]["route"] != expected_route(category) for item in selected)
        row = {
            "n": len(selected),
            "route_errors": route_errors,
            "top1_hit": kinds["top1_hit"],
            "top5_hit_not_top1": kinds["top5_hit_not_top1"],
            "top5_miss": kinds["top5_miss"],
        }
        if row["top1_hit"] + row["top5_hit_not_top1"] + row["top5_miss"] != row["n"]:
            raise ValueError(f"failure matrix does not sum to category n: {category}")
        category_rows[category] = row
    for item in items:
        if item["category"] == "refuse":
            continue
        record = per_item[item["id"]]
        kind = failure_kind(record["routed"])
        domain_counts[domain_of(item["id"])][kind] += 1
        if kind != "top1_hit":
            failure_rows.append({
                "id": item["id"],
                "category": item["category"],
                "domain": domain_of(item["id"]),
                "failure_kind": kind,
                "route": record["route"],
                "route_matches_category": record["route"] == expected_route(item["category"]),
                "routed": record["routed"],
            })
    domains = {
        domain: {
            "n": sum(counts.values()),
            "top1_hit": counts["top1_hit"],
            "top5_hit_not_top1": counts["top5_hit_not_top1"],
            "top5_miss": counts["top5_miss"],
        }
        for domain, counts in sorted(domain_counts.items())
    }

    refusal = {}
    for mode in ("pure_lexical", "lex_graph"):
        mode_scores = {
            item_id: {"category": record["category"], "score": record[f"{mode}_top1_score"]}
            for item_id, record in per_item.items()
        }
        setting = calibration["refusal_calibration"][mode]
        operating_point = setting.get("operating_point")
        refusal[mode] = {
            "youden_point": confusion_at(mode_scores, setting["cutoff"]),
            "constrained_operating_point": confusion_at(mode_scores, operating_point["cutoff"]) if operating_point else None,
            "reported_meets_target": setting.get("meets_target"),
            "operating_point_meets_target": bool(operating_point and operating_point["refusal_recall"] >= 0.95 and operating_point["false_refusal_rate"] <= 0.10),
        }

    summary_consistency = {}
    for system in ("pure_lexical", "lex_graph", "routed"):
        for metric in METRICS:
            reported = calibration["summary"][system]["answerable_overall"][metric]
            recomputed = overall[system][metric]["estimate"]
            summary_consistency[f"{system}_{metric}"] = abs(reported - recomputed) <= 0.00015
    if not all(summary_consistency.values()):
        raise ValueError(f"reported summary does not match per-item recomputation: {summary_consistency}")

    return {
        "artifact_type": "production_calibration_statistical_audit",
        "source_registration": calibration["registration"],
        "source_generated_at": calibration["generated_at"],
        "benchmark_built_at": benchmark["built_at"],
        "ontology_version_id": benchmark["ontology_version_id"],
        "answerable_n": 301,
        "refusal_n": 47,
        "bootstrap_unit": "question",
        "overall": overall,
        "paired_routed_vs_lex_graph": paired,
        "failure_matrix_by_category": category_rows,
        "failure_matrix_by_domain": domains,
        "non_top1_items": failure_rows,
        "refusal_confusion_at_reported_points": refusal,
        "summary_recomputation_consistency": summary_consistency,
        "boundaries": [
            "Bootstrap intervals quantify fixed-corpus question resampling uncertainty only.",
            "Routed-minus-lex_graph intervals are paired; a CI crossing zero does not establish equivalence.",
            "Failure kinds describe retrieval rank outcomes, not answer factual correctness or field accuracy.",
            "The 47 refusal samples are separate from the 301 answerable retrieval metrics.",
        ],
    }


def self_test() -> dict:
    synthetic = {
        "a": {"category": "single", "hit@1": 1.0, "hit@5": 1.0, "mrr": 1.0},
        "b": {"category": "single2", "hit@1": 0.0, "hit@5": 1.0, "mrr": 0.5},
        "c": {"category": "multihop", "hit@1": 0.0, "hit@5": 0.0, "mrr": 0.0},
    }
    checks = {
        "all_failure_kinds": {failure_kind(value) for value in synthetic.values()} == {"top1_hit", "top5_hit_not_top1", "top5_miss"},
        "route_labels": [expected_route(value) for value in CATEGORIES] == ["title", "entity_or_multihop", "entity_or_multihop"],
        "domain_parser": domain_of("hop2-nod_20-nod_20-nod_20-0") == "nod_20-nod_20-nod_20",
        "bootstrap_deterministic": bootstrap_mean([0.0, 1.0], random.Random(SEED)) == bootstrap_mean([0.0, 1.0], random.Random(SEED)),
        "bootstrap_bounds": all(0 <= value <= 1 for value in bootstrap_mean([0.0, 1.0], random.Random(SEED))["ci95_percentile"]),
        "paired_direction": bootstrap_paired([1.0, 1.0], [0.0, 0.0], random.Random(SEED))["mean_difference"] == 1.0,
        "refusal_confusion_arithmetic": confusion_at({"a": {"category": "single", "score": 10.0}, "b": {"category": "refuse", "score": 2.0}, "c": {"category": "refuse_ext", "score": 8.0}}, 5.0)["false_negative_answer_escaped_gate"] == 1,
        "empty_bootstrap_rejected": False,
    }
    try:
        bootstrap_mean([], random.Random(SEED))
    except ValueError:
        checks["empty_bootstrap_rejected"] = True
    if not all(checks.values()):
        raise ValueError(f"statistical audit self-test failed: {checks}")
    return {"status": "passed", "checks": checks, "check_count": len(checks)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--calibration", type=Path, default=DEFAULT_DIR / "production_calibration_306.json")
    parser.add_argument("--benchmark", type=Path, default=DEFAULT_DIR / "benchmark.json")
    parser.add_argument("--output", type=Path, default=DEFAULT_DIR / "production_calibration_306_statistical_audit.json")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    tests = self_test()
    if args.self_test:
        print(json.dumps(tests, ensure_ascii=False, indent=2))
        return 0
    calibration = json.loads(args.calibration.read_text(encoding="utf-8"))
    benchmark = json.loads(args.benchmark.read_text(encoding="utf-8"))
    audit = build_audit(calibration, benchmark)
    audit["self_test"] = tests
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "passed",
        "output": str(args.output),
        "self_test_checks": tests["check_count"],
        "answerable_n": audit["answerable_n"],
        "refusal_n": audit["refusal_n"],
        "failure_matrix_by_category": audit["failure_matrix_by_category"],
        "paired_routed_vs_lex_graph": audit["paired_routed_vs_lex_graph"],
        "refusal_confusion_at_reported_points": audit["refusal_confusion_at_reported_points"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
