#!/usr/bin/env python3
"""从冻结 outcomes 补算放行风险口径，不改写原始评测结果。"""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
XL_PATH = ROOT / "artifacts" / "evidence-gate-eval-xl" / "outcomes.csv.gz"
DRIFT_DIR = ROOT / "artifacts" / "evidence-gate-drift-split"
N_BOOT = 2000
SEED = 20260815


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_rows(path: Path) -> list[dict[str, str]]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def summarize(rows: list[dict[str, str]]) -> dict:
    by_cluster: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        by_cluster[row["base_event_id"]].append(row)
    clusters = sorted(by_cluster)
    counts = []
    for cluster in clusters:
        group = by_cluster[cluster]
        counts.append(
            (
                len(group),
                sum(row["final_decision"] == "dispatch" for row in group),
                sum(row["unsafe_release"] == "True" for row in group),
                sum(row["legal_gap"] == "True" or row["true_inside"] == "False" for row in group),
            )
        )
    stats = np.asarray(counts, dtype=np.int64)
    n, dispatched, unsafe, invalid = map(int, stats.sum(axis=0))
    rates = {
        "unsafe_release_rate": unsafe / invalid if invalid else None,
        "dispatch_conditional_invalid_rate": unsafe / dispatched if dispatched else None,
        "unsafe_releases_per_decision": unsafe / n,
    }
    rng = np.random.default_rng(SEED)
    picks = rng.integers(0, len(clusters), size=(N_BOOT, len(clusters)))
    sampled = stats[picks].sum(axis=1)
    boot_rates = {
        "unsafe_release_rate": np.divide(
            sampled[:, 2], sampled[:, 3], out=np.full(N_BOOT, np.nan), where=sampled[:, 3] > 0
        ),
        "dispatch_conditional_invalid_rate": np.divide(
            sampled[:, 2], sampled[:, 1], out=np.full(N_BOOT, np.nan), where=sampled[:, 1] > 0
        ),
        "unsafe_releases_per_decision": sampled[:, 2] / sampled[:, 0],
    }
    intervals = {}
    for key, values in boot_rates.items():
        valid = values[np.isfinite(values)]
        intervals[key] = {
            "lo": float(np.quantile(valid, 0.025)) if len(valid) else None,
            "hi": float(np.quantile(valid, 0.975)) if len(valid) else None,
            "n_valid_boot": int(len(valid)),
        }
    return {
        **rates,
        "n_evaluations": n,
        "n_base_events": len(clusters),
        "n_dispatches": dispatched,
        "n_unsafe_releases": unsafe,
        "denominator_unsafe": invalid,
        "ci95": intervals,
    }


def group_rows(rows: list[dict[str, str]]) -> dict[str, dict]:
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        if row["split"] == "test":
            grouped[row["system"]].append(row)
    return {name: summarize(group) for name, group in sorted(grouped.items())}


def write_csv(path: Path, systems: dict[str, dict], arm: str | None = None) -> None:
    fields = [
        "arm", "system", "n_evaluations", "n_dispatches", "n_unsafe_releases",
        "denominator_unsafe", "unsafe_release_rate", "unsafe_release_rate_lo",
        "unsafe_release_rate_hi", "dispatch_conditional_invalid_rate",
        "dispatch_conditional_invalid_rate_lo", "dispatch_conditional_invalid_rate_hi",
        "unsafe_releases_per_decision", "unsafe_releases_per_decision_lo",
        "unsafe_releases_per_decision_hi",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for system, result in systems.items():
            writer.writerow(
                {
                    "arm": arm or "XL",
                    "system": system,
                    "n_evaluations": result["n_evaluations"],
                    "n_dispatches": result["n_dispatches"],
                    "n_unsafe_releases": result["n_unsafe_releases"],
                    "denominator_unsafe": result["denominator_unsafe"],
                    "unsafe_release_rate": result["unsafe_release_rate"],
                    "unsafe_release_rate_lo": result["ci95"]["unsafe_release_rate"]["lo"],
                    "unsafe_release_rate_hi": result["ci95"]["unsafe_release_rate"]["hi"],
                    "dispatch_conditional_invalid_rate": result["dispatch_conditional_invalid_rate"],
                    "dispatch_conditional_invalid_rate_lo": result["ci95"]["dispatch_conditional_invalid_rate"]["lo"],
                    "dispatch_conditional_invalid_rate_hi": result["ci95"]["dispatch_conditional_invalid_rate"]["hi"],
                    "unsafe_releases_per_decision": result["unsafe_releases_per_decision"],
                    "unsafe_releases_per_decision_lo": result["ci95"]["unsafe_releases_per_decision"]["lo"],
                    "unsafe_releases_per_decision_hi": result["ci95"]["unsafe_releases_per_decision"]["hi"],
                }
            )


def main() -> None:
    xl_rows = read_rows(XL_PATH)
    xl = group_rows(xl_rows)
    payload = {
        "source": str(XL_PATH.relative_to(ROOT)).replace("\\", "/"),
        "source_sha256": sha256(XL_PATH),
        "definitions": {
            "unsafe_release_rate": "unsafe releases / opportunities invalid at the system settlement instant; not P(invalid | dispatch)",
            "dispatch_conditional_invalid_rate": "unsafe releases / dispatched decisions; undefined when no dispatch occurs",
            "unsafe_releases_per_decision": "unsafe releases / all test decisions; common N=11000 denominator",
        },
        "bootstrap": {"n_resamples": N_BOOT, "seed": SEED, "cluster": "base_event_id"},
        "systems": xl,
    }
    xl_json = XL_PATH.parent / "release_metric_audit.json"
    xl_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    write_csv(XL_PATH.parent / "release_metric_audit.csv", xl)

    drift_payload = {
        "source": "cache/outcomes_<arm>__<system>.csv.gz",
        "definitions": payload["definitions"],
        "bootstrap": payload["bootstrap"],
        "arms": {},
    }
    for arm in "ABCDEF":
        arm_systems: dict[str, dict] = {}
        for path in sorted((DRIFT_DIR / "cache").glob(f"outcomes_{arm}__*.csv.gz")):
            rows = [row for row in read_rows(path) if row["split"] == "test"]
            if rows:
                arm_systems[rows[0]["system"]] = summarize(rows)
        drift_payload["arms"][arm] = arm_systems
    drift_json = DRIFT_DIR / "release_metric_audit.json"
    drift_json.write_text(json.dumps(drift_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    with (DRIFT_DIR / "release_metric_summary.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = None
        for arm, systems in drift_payload["arms"].items():
            temporary = DRIFT_DIR / f"_release_{arm}.csv"
            write_csv(temporary, systems, arm)
            with temporary.open("r", encoding="utf-8", newline="") as source:
                reader = csv.DictReader(source)
                if writer is None:
                    writer = csv.DictWriter(handle, fieldnames=reader.fieldnames)
                    writer.writeheader()
                writer.writerows(reader)
            temporary.unlink()

    for name in ("B2_static_plan_time", "B3_dynamic_shield", "M5_evidence_value"):
        result = xl[name]
        print(
            name,
            f"unsafe/invalid={result['n_unsafe_releases']}/{result['denominator_unsafe']}",
            f"rate={result['unsafe_release_rate']:.6f}",
            f"unsafe/dispatch={result['n_unsafe_releases']}/{result['n_dispatches']}",
            f"conditional={result['dispatch_conditional_invalid_rate']:.6f}",
            f"per_decision={result['unsafe_releases_per_decision']:.6f}",
        )
    print(xl_json)
    print(drift_json)


if __name__ == "__main__":
    main()
