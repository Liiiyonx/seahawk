"""Offline unit tests for NOAA data-quality acceptance; no external services."""

from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

try:
    from scripts import noaa_data_quality_acceptance as acceptance
except ModuleNotFoundError:  # Allows direct execution from the scripts directory.
    import noaa_data_quality_acceptance as acceptance


UNITS = list(acceptance.DEFAULT_UNITS)


def valid_row(number: int = 1, **overrides: str) -> dict[str, str]:
    row = {column: "" for column in acceptance.REQUIRED_COLUMNS}
    row.update({
        "OBJECTID": str(number),
        "GlobalID": f"00000000-0000-4000-8000-{number:012d}",
        acceptance.LATITUDE_COLUMN: "31.2304",
        acceptance.LONGITUDE_COLUMN: "121.4737",
        acceptance.OCEAN_COLUMN: "Pacific Ocean",
        acceptance.DATE_COLUMN: "1704067200000",
        acceptance.MEASUREMENT_COLUMN: "0.5",
        acceptance.UNIT_COLUMN: "pieces/m3",
        acceptance.RANGE_COLUMN: "0.005-1",
        acceptance.RANGE_TEXT_COLUMN: "Medium",
        "DOI": "https://doi.org/10.1038/s41597-023-02632-y",
        "NCEI_Accession_No": "211007",
        "NCEI_Accession_No__Link": "https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.nodc:211007",
        "Short_Reference": "Example et al. 2023",
    })
    row.update(overrides)
    return row


def analyze(*rows: dict[str, str]) -> tuple[list[acceptance.Decision], dict]:
    decisions = acceptance.analyze_rows(list(rows), UNITS)
    return decisions, acceptance.build_summary(list(rows), decisions, UNITS)


def csv_bytes(rows: list[dict[str, str]], columns: list[str] | None = None) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=columns or list(acceptance.REQUIRED_COLUMNS), lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


class RuleTests(unittest.TestCase):
    def test_normal_row_is_clean_with_auditable_evidence(self):
        decisions, summary = analyze(valid_row())
        decision = decisions[0]
        self.assertFalse(decision.queued)
        self.assertEqual(decision.reason_codes, ())
        self.assertEqual(decision.severity, "none")
        self.assertEqual(decision.evidence["date"], "2024-01-01")
        self.assertEqual(decision.evidence["range_status"], "parsed")
        self.assertTrue(decision.evidence["governance_fields_complete"])
        self.assertEqual(summary["clean_rows"], 1)
        self.assertEqual(summary["queued_rows"], 0)
        self.assertEqual(summary["metrics"]["governance_field_completeness"]["percent"], 100.0)

    def test_negative_measurement_is_queued_without_pollution_inference(self):
        decisions, summary = analyze(valid_row(**{acceptance.MEASUREMENT_COLUMN: "-0.01"}))
        self.assertIn("MEASUREMENT_NEGATIVE", decisions[0].reason_codes)
        self.assertIn("CONCENTRATION_RANGE_MISMATCH", decisions[0].reason_codes)
        self.assertEqual(decisions[0].severity, "high")
        negative = next(item for item in decisions[0].findings if item.code == "MEASUREMENT_NEGATIVE")
        self.assertEqual(negative.evidence["minimum_inclusive"], "0")
        self.assertEqual(summary["quality_counts"]["measurement_negative"], 1)

    def test_out_of_range_coordinates_are_queued(self):
        decisions, summary = analyze(valid_row(**{acceptance.LATITUDE_COLUMN: "90.0001", acceptance.LONGITUDE_COLUMN: "-180.01"}))
        self.assertEqual(decisions[0].reason_codes, ("LATITUDE_OUT_OF_RANGE", "LONGITUDE_OUT_OF_RANGE"))
        self.assertEqual(summary["quality_counts"]["latitude_out_of_range"], 1)
        self.assertEqual(summary["quality_counts"]["longitude_out_of_range"], 1)

    def test_inclusive_coordinate_and_range_boundaries(self):
        rows = [
            valid_row(1, **{acceptance.LATITUDE_COLUMN: "-90", acceptance.LONGITUDE_COLUMN: "180", acceptance.RANGE_COLUMN: "1-10", acceptance.MEASUREMENT_COLUMN: "1"}),
            valid_row(2, **{acceptance.LATITUDE_COLUMN: "90", acceptance.LONGITUDE_COLUMN: "-180", acceptance.RANGE_COLUMN: "1-10", acceptance.MEASUREMENT_COLUMN: "10"}),
            valid_row(3, **{acceptance.RANGE_COLUMN: ">=10", acceptance.MEASUREMENT_COLUMN: "10"}),
            valid_row(4, **{acceptance.RANGE_COLUMN: "<=10", acceptance.MEASUREMENT_COLUMN: "10"}),
        ]
        decisions, _ = analyze(*rows)
        self.assertTrue(all(not decision.queued for decision in decisions))

    def test_strict_inequality_endpoint_is_mismatch(self):
        decisions, _ = analyze(
            valid_row(1, **{acceptance.RANGE_COLUMN: ">200", acceptance.MEASUREMENT_COLUMN: "200"}),
            valid_row(2, **{acceptance.RANGE_COLUMN: ">200", acceptance.MEASUREMENT_COLUMN: "200.0001"}),
        )
        self.assertIn("CONCENTRATION_RANGE_MISMATCH", decisions[0].reason_codes)
        self.assertFalse(decisions[1].queued)

    def test_duplicate_ids_route_every_group_member(self):
        decisions, summary = analyze(
            valid_row(1, GlobalID="ABC"),
            valid_row(2, OBJECTID="1", GlobalID="abc"),
            valid_row(3),
        )
        self.assertEqual(decisions[0].reason_codes, ("OBJECTID_DUPLICATE", "GLOBAL_ID_DUPLICATE"))
        self.assertEqual(decisions[1].reason_codes, ("OBJECTID_DUPLICATE", "GLOBAL_ID_DUPLICATE"))
        self.assertFalse(decisions[2].queued)
        self.assertEqual(summary["unique_ids"]["GlobalID"]["duplicate_rows"], 2)
        self.assertEqual(summary["unique_ids"]["OBJECTID"]["duplicate_excess_rows"], 1)
        self.assertEqual(summary["metrics"]["duplicate_rate"]["percent"], 66.666667)

    def test_unparsed_range_is_separate_and_never_clean(self):
        decisions, summary = analyze(valid_row(**{acceptance.RANGE_COLUMN: "approximately medium"}))
        self.assertEqual(decisions[0].reason_codes, ("CONCENTRATION_RANGE_UNPARSED",))
        self.assertEqual(decisions[0].evidence["range_status"], "unparsed")
        self.assertEqual(summary["quality_counts"]["range_unparsed"], 1)
        self.assertEqual(summary["quality_counts"]["range_mismatch"], 0)
        self.assertEqual(summary["queued_rows"], 1)

    def test_unknown_and_missing_units_are_distinct(self):
        decisions, summary = analyze(
            valid_row(1, Unit="items/L"),
            valid_row(2, Unit=""),
        )
        self.assertIn("UNIT_UNKNOWN", decisions[0].reason_codes)
        self.assertIn("UNIT_MISSING", decisions[1].reason_codes)
        self.assertEqual(summary["quality_counts"]["unit_unknown"], 1)
        self.assertEqual(summary["quality_counts"]["unit_missing"], 1)

    def test_missing_measurement_ocean_and_reference_are_incomplete(self):
        decisions, summary = analyze(valid_row(**{
            acceptance.MEASUREMENT_COLUMN: "",
            acceptance.OCEAN_COLUMN: "",
            "DOI": "",
            "NCEI_Accession_No": "",
            "NCEI_Accession_No__Link": "",
        }))
        self.assertEqual(decisions[0].reason_codes, ("MEASUREMENT_MISSING", "METADATA_REFERENCE_MISSING", "OCEAN_MISSING"))
        self.assertFalse(decisions[0].evidence["governance_fields_complete"])
        self.assertEqual(summary["metrics"]["governance_field_completeness"]["percent"], 0.0)

    def test_country_absence_is_not_automatically_an_open_ocean_anomaly(self):
        decisions, _ = analyze(valid_row(Country=""))
        self.assertFalse(decisions[0].queued)
        self.assertTrue(decisions[0].evidence["governance_fields_complete"])

    def test_calendar_date_and_invalid_date(self):
        decisions, summary = analyze(
            valid_row(1, **{acceptance.DATE_COLUMN: "01/31/2024"}),
            valid_row(2, **{acceptance.DATE_COLUMN: "02/30/2024"}),
            valid_row(3, **{acceptance.DATE_COLUMN: "1704067200000.5"}),
        )
        self.assertFalse(decisions[0].queued)
        self.assertEqual(decisions[0].evidence["date"], "2024-01-31")
        self.assertIn("DATE_INVALID", decisions[1].reason_codes)
        self.assertIn("DATE_INVALID", decisions[2].reason_codes)
        self.assertEqual(summary["quality_counts"]["date_invalid"], 2)

    def test_non_numeric_and_missing_coordinates_are_distinct(self):
        decisions, _ = analyze(
            valid_row(1, **{acceptance.LATITUDE_COLUMN: "north", acceptance.LONGITUDE_COLUMN: ""}),
        )
        self.assertEqual(decisions[0].reason_codes, ("LATITUDE_NON_NUMERIC", "LONGITUDE_MISSING"))

    def test_missing_ids_fail_row_not_silently_drop_it(self):
        decisions, _ = analyze(valid_row(OBJECTID="", GlobalID=""))
        self.assertEqual(decisions[0].reason_codes, ("OBJECTID_MISSING", "GLOBAL_ID_MISSING"))

    def test_consistency_metrics_are_not_accuracy_without_reference_rows(self):
        _, summary = analyze(valid_row())
        metrics = summary["metrics"]
        self.assertEqual(metrics["range_consistency_evaluable_rows"], 1)
        self.assertEqual(metrics["range_consistency_mismatch_rate"]["percent"], 0.0)
        self.assertEqual(metrics["metadata_contradiction_rate"]["percent"], 0.0)
        self.assertEqual(metrics["review_queue_metadata_contradiction_share"]["status"], "not_evaluated")
        self.assertEqual(metrics["precision"]["status"], "not_evaluated")
        for name in ("recall", "f1", "labor_savings_hours"):
            self.assertEqual(metrics[name]["status"], "not_evaluated")

    def test_consistency_metrics_use_explicit_denominators(self):
        _, summary = analyze(
            valid_row(1, **{acceptance.MEASUREMENT_COLUMN: ""}),
            valid_row(2, **{acceptance.RANGE_COLUMN: ">200", acceptance.MEASUREMENT_COLUMN: "200"}),
        )
        metrics = summary["metrics"]
        self.assertEqual(metrics["range_consistency_evaluable_rows"], 1)
        self.assertEqual(metrics["range_consistency_mismatch_rate"]["numerator"], 1)
        self.assertEqual(metrics["range_consistency_mismatch_rate"]["denominator"], 1)
        self.assertEqual(metrics["range_consistency_mismatch_rate"]["percent"], 100.0)
        self.assertEqual(metrics["metadata_contradiction_rate"]["percent"], 50.0)
        self.assertEqual(metrics["review_queue_metadata_contradiction_share"]["percent"], 50.0)
        self.assertEqual(metrics["precision"]["status"], "not_evaluated")

    def test_reason_evaluation_is_deterministic(self):
        rows = [valid_row(1), valid_row(2, Unit="unknown"), valid_row(3, **{acceptance.RANGE_COLUMN: "bad-range"})]
        first = acceptance.analyze_rows(rows, UNITS)
        second = acceptance.analyze_rows(rows, UNITS)
        self.assertEqual([item.fingerprint() for item in first], [item.fingerprint() for item in second])


class FailClosedAndSelfCheckTests(unittest.TestCase):
    def test_zero_byte_and_header_only_csv_fail_closed(self):
        with self.assertRaisesRegex(acceptance.AcceptanceError, "zero-byte"):
            acceptance.parse_csv_payload(b"")
        with self.assertRaisesRegex(acceptance.AcceptanceError, "header-only"):
            acceptance.parse_csv_payload(csv_bytes([]))

    def test_missing_required_column_fails_closed(self):
        columns = [column for column in acceptance.REQUIRED_COLUMNS if column != acceptance.UNIT_COLUMN]
        with self.assertRaisesRegex(acceptance.AcceptanceError, "missing required columns: Unit"):
            acceptance.parse_csv_payload(csv_bytes([valid_row()], columns))

    def test_malformed_record_width_fails_closed(self):
        payload = csv_bytes([valid_row()]).replace(b",pieces/m3,", b",pieces/m3,EXTRA,", 1)
        with self.assertRaisesRegex(acceptance.AcceptanceError, "fields; expected"):
            acceptance.parse_csv_payload(payload)

    def test_manifest_hash_mismatch_fails_closed(self):
        row = valid_row()
        payload = csv_bytes([row])
        manifest = {
            "file": {"path": "input.csv", "rows": 1, "columns": 34, "size_bytes": len(payload), "sha256": "0" * 64},
            "quick_stats": {"units": UNITS},
        }
        with self.assertRaisesRegex(acceptance.AcceptanceError, "SHA256 mismatch"):
            acceptance.verify_manifest(manifest, payload)

    def test_manifest_hash_is_distinct_from_declared_input_hash(self):
        row = valid_row()
        payload = csv_bytes([row])
        manifest_payload = json.dumps({
            "file": {"path": "input.csv", "rows": 1, "columns": 34, "size_bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()},
            "quick_stats": {"units": UNITS},
        }, sort_keys=True).encode("utf-8")
        manifest = acceptance.load_manifest(manifest_payload)
        verification = acceptance.verify_manifest(manifest, payload, manifest_payload=manifest_payload)
        self.assertEqual(verification["manifest_sha256"], hashlib.sha256(manifest_payload).hexdigest())
        self.assertEqual(verification["declared_input_sha256"], hashlib.sha256(payload).hexdigest())
        self.assertNotEqual(verification["manifest_sha256"], verification["input_sha256"])

    def test_self_check_detects_count_drift(self):
        rows = [valid_row(1), valid_row(2, **{acceptance.MEASUREMENT_COLUMN: "-1"})]
        decisions, summary = analyze(*rows)
        report = {"summary": copy.deepcopy(summary)}
        acceptance.validate_report_counts(report, decisions)
        report["summary"]["clean_rows"] += 1
        with self.assertRaisesRegex(acceptance.AcceptanceError, "total_equals_clean_plus_queued"):
            acceptance.validate_report_counts(report, decisions)

    def test_self_check_detects_reason_count_and_recalculation_drift(self):
        rows = [valid_row(1), valid_row(2, **{acceptance.MEASUREMENT_COLUMN: "-1"})]
        decisions, summary = analyze(*rows)
        report = {"summary": copy.deepcopy(summary)}
        report["summary"]["reason_counts"]["MEASUREMENT_NEGATIVE"] = 0
        with self.assertRaisesRegex(acceptance.AcceptanceError, "reason_counts_recompute"):
            acceptance.validate_report_counts(report, decisions)
        report["summary"] = copy.deepcopy(summary)
        with self.assertRaisesRegex(acceptance.AcceptanceError, "recalculation_matches"):
            acceptance.validate_report_counts(report, decisions, ["0" * 64, "0" * 64])

    def test_self_check_detects_consistency_metric_drift(self):
        decisions, summary = analyze(
            valid_row(1),
            valid_row(2, **{acceptance.RANGE_COLUMN: ">200", acceptance.MEASUREMENT_COLUMN: "200"}),
        )
        report = {"summary": copy.deepcopy(summary)}
        acceptance.validate_report_counts(report, decisions)
        report["summary"]["metrics"]["range_consistency_mismatch_rate"]["percent"] = 0.0
        with self.assertRaisesRegex(acceptance.AcceptanceError, "consistency_metrics_recompute"):
            acceptance.validate_report_counts(report, decisions)

    def test_queue_csv_preserves_raw_values_and_evidence(self):
        decisions, _ = analyze(valid_row(**{acceptance.MEASUREMENT_COLUMN: "-0.01", "DOI": "doi:raw-value"}))
        payload = acceptance.render_queue_csv(decisions, "a" * 64)
        check = acceptance.verify_queue_csv(payload, decisions)
        self.assertEqual(check["status"], "passed")
        rows = list(csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline="")))
        self.assertEqual(rows[0][acceptance.MEASUREMENT_COLUMN], "-0.01")
        self.assertEqual(rows[0]["DOI"], "doi:raw-value")
        self.assertEqual(rows[0]["input_sha256"], "a" * 64)
        self.assertEqual(json.loads(rows[0]["evidence_json"])["measurement"], "-0.01")

    def test_end_to_end_outputs_are_byte_identical_for_fixed_time(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_path = root / "input.csv"
            manifest_path = root / "manifest.json"
            output_json = root / "result.json"
            output_csv = root / "queue.csv"
            rows = [valid_row(1), valid_row(2, **{acceptance.MEASUREMENT_COLUMN: "-0.01"})]
            payload = csv_bytes(rows)
            input_path.write_bytes(payload)
            manifest_path.write_text(json.dumps({
                "file": {"path": str(input_path), "rows": 2, "columns": 34, "size_bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()},
                "quick_stats": {"units": UNITS},
            }), encoding="utf-8")
            first = acceptance.run_acceptance(input_path, manifest_path, output_json, output_csv)
            first_bytes = (output_json.read_bytes(), output_csv.read_bytes())
            second = acceptance.run_acceptance(input_path, manifest_path, output_json, output_csv)
            self.assertEqual(first, second)
            self.assertEqual(first_bytes, (output_json.read_bytes(), output_csv.read_bytes()))
            self.assertEqual(first["self_check"]["status"], "passed")
            self.assertEqual(input_path.read_bytes(), payload)

    def test_end_to_end_hash_failure_writes_no_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_path = root / "input.csv"
            manifest_path = root / "manifest.json"
            output_json = root / "result.json"
            output_csv = root / "queue.csv"
            payload = csv_bytes([valid_row()])
            input_path.write_bytes(payload)
            manifest_path.write_text(json.dumps({
                "file": {"path": str(input_path), "rows": 1, "columns": 34, "size_bytes": len(payload), "sha256": "f" * 64},
                "quick_stats": {"units": UNITS},
            }), encoding="utf-8")
            with self.assertRaisesRegex(acceptance.AcceptanceError, "SHA256 mismatch"):
                acceptance.run_acceptance(input_path, manifest_path, output_json, output_csv)
            self.assertFalse(output_json.exists())
            self.assertFalse(output_csv.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
