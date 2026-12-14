"""Deterministic, offline E1 data-quality acceptance for the NOAA marine dataset.

Boundary: this is public global data, not Lianjiang/China field data. It supports
data-quality review routing only; it does not measure identification accuracy,
governance effectiveness, or an E3 pilot. No network, environment file, database,
or third-party package is used. The input CSV and manifest are read-only.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

SCRIPT_VERSION = "1.0.2"
RULES_VERSION = "noaa-dq-1.0.0"
DEFAULT_GENERATED_AT = "2026-11-24T00:00:00Z"
DEFAULT_SAMPLE_LIMIT = 20
ROOT = Path(__file__).resolve().parents[1]

REQUIRED_COLUMNS = (
    "OBJECTID",
    "Latitude__degree_",
    "Longitude_degree_",
    "Location_Oceans",
    "Location_Regions",
    "Location_SubRegions",
    "Country",
    "State",
    "Beach_Location",
    "Medium",
    "Ocean_Bottom_Depth__m_",
    "Water_Sample_Depth__m_",
    "Sediment_Sample_Depth__m_",
    "Sampling_Method",
    "Mesh_size__mm_",
    "Transect_No",
    "Sampling_point_on_beach",
    "Volunteers_Number",
    "Collecting_Time__min_",
    "Standardized_Nurdle__Amount",
    "Microplastics_measurement",
    "Unit",
    "Concentration_class_range",
    "Concentration_class_text",
    "Short_Reference",
    "Long_Reference",
    "DOI",
    "ORGANIZATION",
    "KEYWORDS",
    "NCEI_Accession_No",
    "NCEI_Accession_No__Link",
    "Symbology",
    "GlobalID",
    "Date_m_d_yyyy",
)

LATITUDE_COLUMN = "Latitude__degree_"
LONGITUDE_COLUMN = "Longitude_degree_"
MEASUREMENT_COLUMN = "Microplastics_measurement"
UNIT_COLUMN = "Unit"
RANGE_COLUMN = "Concentration_class_range"
RANGE_TEXT_COLUMN = "Concentration_class_text"
DATE_COLUMN = "Date_m_d_yyyy"
OCEAN_COLUMN = "Location_Oceans"
REFERENCE_COLUMNS = ("DOI", "NCEI_Accession_No", "NCEI_Accession_No__Link")
GOVERNANCE_PRESENCE_COLUMNS = (
    "OBJECTID",
    "GlobalID",
    LATITUDE_COLUMN,
    LONGITUDE_COLUMN,
    OCEAN_COLUMN,
    DATE_COLUMN,
    MEASUREMENT_COLUMN,
    UNIT_COLUMN,
    RANGE_COLUMN,
    RANGE_TEXT_COLUMN,
)
DEFAULT_UNITS = ("pieces/m3", "pieces/10 mins", "pieces kg-1 d.w.")
SEVERITY_ORDER = {"none": 0, "low": 1, "medium": 2, "high": 3}

# The registry is the single source for rule order, severity, and JSON disclosure.
RULE_DEFINITIONS = (
    ("OBJECTID_MISSING", "high", "OBJECTID is blank."),
    ("OBJECTID_DUPLICATE", "high", "Normalized OBJECTID occurs in more than one row; all members are routed."),
    ("GLOBAL_ID_MISSING", "high", "GlobalID is blank."),
    ("GLOBAL_ID_DUPLICATE", "high", "Case-insensitive trimmed GlobalID occurs in more than one row; all members are routed."),
    ("LATITUDE_MISSING", "high", "Latitude is blank."),
    ("LATITUDE_NON_NUMERIC", "high", "Latitude is not a finite decimal number."),
    ("LATITUDE_OUT_OF_RANGE", "high", "Latitude is outside the inclusive [-90, 90] bounds."),
    ("LONGITUDE_MISSING", "high", "Longitude is blank."),
    ("LONGITUDE_NON_NUMERIC", "high", "Longitude is not a finite decimal number."),
    ("LONGITUDE_OUT_OF_RANGE", "high", "Longitude is outside the inclusive [-180, 180] bounds."),
    ("DATE_MISSING", "medium", "Sampling date is blank."),
    ("DATE_INVALID", "medium", "Date is neither integral Unix epoch milliseconds nor a supported calendar date."),
    ("MEASUREMENT_MISSING", "medium", "Numeric microplastics measurement is absent; no concentration conclusion is inferred."),
    ("MEASUREMENT_NON_NUMERIC", "high", "Measurement is not a finite decimal number."),
    ("MEASUREMENT_NEGATIVE", "high", "Measurement is below zero."),
    ("UNIT_MISSING", "medium", "Unit is blank."),
    ("UNIT_UNKNOWN", "high", "Trimmed, case-insensitive unit is outside the manifest-approved unit vocabulary."),
    ("CONCENTRATION_RANGE_MISSING", "medium", "Raw concentration range is blank."),
    ("CONCENTRATION_RANGE_UNPARSED", "medium", "Raw range cannot be parsed; it is unparsed, never treated as normal."),
    ("CONCENTRATION_RANGE_MISMATCH", "high", "Finite measurement violates the parsed raw concentration range."),
    ("CONCENTRATION_TEXT_MISSING", "low", "Raw concentration class text is blank."),
    ("METADATA_REFERENCE_MISSING", "high", "DOI, NCEI accession number, and NCEI accession link are all blank."),
    ("OCEAN_MISSING", "medium", "Ocean label is blank, preventing complete ocean stratification."),
)
RULE_BY_CODE = {code: {"severity": severity, "message": message} for code, severity, message in RULE_DEFINITIONS}
RULE_ORDER = {code: index for index, (code, _, _) in enumerate(RULE_DEFINITIONS)}
REFERENCE_POSITIVE_CODES = frozenset(("CONCENTRATION_RANGE_MISMATCH", "UNIT_UNKNOWN"))

BOUNDARIES = {
    "data_scope": "公开全球数据，不是连江/中国现场。",
    "purpose": "这是数据质量与复核分流，不是识别精度、治理效果或E3试点。",
    "conclusions": "不虚构污染结论；缺失、未知和不可解析均进入复核或明确标记。",
    "metadata_consistency": "区间矛盾率和元数据矛盾率只描述可解析字段的一致性，不是精确率、召回率、F1或污染识别精度。",
    "review_queue": "复核队列同时包含缺失、不完整和元数据矛盾记录；矛盾记录占比不是复核队列精确率。",
}

NUMBER_PATTERN = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
NUMBER_RE = re.compile(rf"^{NUMBER_PATTERN}$")
RANGE_RE = re.compile(rf"^({NUMBER_PATTERN})\s*[-–—−]\s*({NUMBER_PATTERN})$")
INEQUALITY_RE = re.compile(rf"^(>=|<=|>|<|≥|≤)\s*({NUMBER_PATTERN})$")
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
MIN_EPOCH_MS = (datetime.min.replace(tzinfo=timezone.utc) - EPOCH).days * 86_400_000
MAX_EPOCH_MS = (datetime.max.replace(tzinfo=timezone.utc) - EPOCH) // timedelta(milliseconds=1)


class AcceptanceError(ValueError):
    """A fail-closed input, output, or self-check error."""


@dataclass(frozen=True)
class RangeSpec:
    kind: str
    raw: str
    lower: Decimal | None = None
    upper: Decimal | None = None

    def contains(self, value: Decimal) -> bool:
        if self.kind == "range":
            return self.lower <= value <= self.upper  # type: ignore[operator]
        if self.kind == "eq":
            return value == self.lower
        if self.kind == "ge":
            return value >= self.lower  # type: ignore[operator]
        if self.kind == "gt":
            return value > self.lower  # type: ignore[operator]
        if self.kind == "le":
            return value <= self.lower  # type: ignore[operator]
        if self.kind == "lt":
            return value < self.lower  # type: ignore[operator]
        return False

    def as_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "raw": self.raw,
            "lower": str(self.lower) if self.lower is not None else None,
            "upper": str(self.upper) if self.upper is not None else None,
            "bounds_inclusive": self.kind in ("range", "eq", "ge", "le"),
        }


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    message: str
    evidence: Mapping[str, Any]

    def as_json(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "evidence": dict(self.evidence),
        }


@dataclass(frozen=True)
class Decision:
    source_row_number: int
    row: Mapping[str, Any]
    findings: tuple[Finding, ...]
    evidence: Mapping[str, Any]

    @property
    def reason_codes(self) -> tuple[str, ...]:
        return tuple(finding.code for finding in self.findings)

    @property
    def severity(self) -> str:
        return max((finding.severity for finding in self.findings), key=SEVERITY_ORDER.get, default="none")

    @property
    def queued(self) -> bool:
        return bool(self.findings)

    def fingerprint(self) -> str:
        payload = [self.source_row_number, self.reason_codes, self.severity, dict(self.evidence)]
        return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def text(row: Mapping[str, Any], column: str) -> str:
    value = row.get(column, "")
    return "" if value is None else str(value).strip()


def raw(row: Mapping[str, Any], column: str) -> str:
    value = row.get(column, "")
    return "" if value is None else str(value)


def parse_decimal(value: str) -> Decimal | None:
    if not NUMBER_RE.fullmatch(value.strip()):
        return None
    try:
        number = Decimal(value.strip())
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def parse_range(value: str) -> RangeSpec | None:
    normalized = value.strip().replace("–", "-").replace("—", "-").replace("−", "-")
    if not normalized:
        return None
    match = INEQUALITY_RE.fullmatch(normalized)
    if match:
        bound = parse_decimal(match.group(2))
        operator = match.group(1)
        kind = {">=": "ge", "≥": "ge", "<=": "le", "≤": "le", ">": "gt", "<": "lt"}[operator]
        return RangeSpec(kind, value, lower=bound) if bound is not None else None
    match = RANGE_RE.fullmatch(normalized)
    if match:
        lower, upper = parse_decimal(match.group(1)), parse_decimal(match.group(2))
        if lower is None or upper is None or lower > upper:
            return None
        return RangeSpec("range", value, lower=lower, upper=upper)
    if NUMBER_RE.fullmatch(normalized):
        number = parse_decimal(normalized)
        return RangeSpec("eq", value, lower=number) if number is not None else None
    return None


def parse_date(value: str) -> tuple[datetime | None, str | None]:
    value = value.strip()
    if not value:
        return None, None
    if NUMBER_RE.fullmatch(value):
        number = parse_decimal(value)
        if number is None or number != number.to_integral_value():
            return None, None
        milliseconds = int(number)
        if not MIN_EPOCH_MS <= milliseconds <= MAX_EPOCH_MS:
            return None, None
        try:
            return EPOCH + timedelta(milliseconds=milliseconds), "unix_epoch_milliseconds"
        except (OverflowError, ValueError):
            return None, None
    for date_format in ("%m/%d/%Y", "%Y-%m-%d", "%m-%d-%Y"):
        try:
            return datetime.strptime(value, date_format).replace(tzinfo=timezone.utc), date_format
        except ValueError:
            pass
    return None, None


def normalize_objectid(value: str) -> str:
    value = value.strip()
    return str(int(value)) if re.fullmatch(r"[+-]?\d+", value) else value


def normalize_globalid(value: str) -> str:
    return value.strip().casefold()


def duplicate_index(rows: Sequence[Mapping[str, Any]], column: str, normalizer: Any) -> dict[str, list[int]]:
    groups: dict[str, list[int]] = defaultdict(list)
    for index, row in enumerate(rows):
        value = text(row, column)
        if value:
            groups[normalizer(value)].append(index + 2)
    return {key: sorted(numbers) for key, numbers in groups.items() if len(numbers) > 1}


def make_finding(code: str, evidence: Mapping[str, Any]) -> Finding:
    definition = RULE_BY_CODE[code]
    return Finding(code, definition["severity"], definition["message"], evidence)


def coordinate_check(row: Mapping[str, Any], column: str, prefix: str, bound: Decimal) -> tuple[Decimal | None, list[Finding]]:
    value = text(row, column)
    if not value:
        return None, [make_finding(f"{prefix}_MISSING", {"field": column, "raw_value": raw(row, column)})]
    number = parse_decimal(value)
    if number is None:
        return None, [make_finding(f"{prefix}_NON_NUMERIC", {"field": column, "raw_value": raw(row, column)})]
    if not -bound <= number <= bound:
        return number, [make_finding(f"{prefix}_OUT_OF_RANGE", {"field": column, "raw_value": raw(row, column), "parsed_value": str(number), "inclusive_bounds": [str(-bound), str(bound)]})]
    return number, []


def traceable_reference(row: Mapping[str, Any]) -> bool:
    return any(text(row, column) for column in REFERENCE_COLUMNS)


def analyze_rows(rows: Sequence[Mapping[str, Any]], approved_units: Iterable[str]) -> list[Decision]:
    if not rows:
        raise AcceptanceError("empty dataset: header-only or zero-byte input is not accepted")
    units = {unit.strip().casefold(): unit.strip() for unit in approved_units if unit.strip()}
    objectid_duplicates = duplicate_index(rows, "OBJECTID", normalize_objectid)
    globalid_duplicates = duplicate_index(rows, "GlobalID", normalize_globalid)
    decisions: list[Decision] = []

    for index, row in enumerate(rows):
        source_row_number = index + 2
        findings: list[Finding] = []
        objectid = text(row, "OBJECTID")
        globalid = text(row, "GlobalID")
        if not objectid:
            findings.append(make_finding("OBJECTID_MISSING", {"field": "OBJECTID", "raw_value": raw(row, "OBJECTID")}))
        elif normalize_objectid(objectid) in objectid_duplicates:
            peers = objectid_duplicates[normalize_objectid(objectid)]
            findings.append(make_finding("OBJECTID_DUPLICATE", {"field": "OBJECTID", "normalized_value": normalize_objectid(objectid), "group_size": len(peers), "source_row_numbers": peers}))
        if not globalid:
            findings.append(make_finding("GLOBAL_ID_MISSING", {"field": "GlobalID", "raw_value": raw(row, "GlobalID")}))
        elif normalize_globalid(globalid) in globalid_duplicates:
            peers = globalid_duplicates[normalize_globalid(globalid)]
            findings.append(make_finding("GLOBAL_ID_DUPLICATE", {"field": "GlobalID", "normalized_value": normalize_globalid(globalid), "group_size": len(peers), "source_row_numbers": peers}))

        latitude, latitude_findings = coordinate_check(row, LATITUDE_COLUMN, "LATITUDE", Decimal(90))
        longitude, longitude_findings = coordinate_check(row, LONGITUDE_COLUMN, "LONGITUDE", Decimal(180))
        findings.extend(latitude_findings + longitude_findings)

        date_raw = text(row, DATE_COLUMN)
        parsed_date, date_format = parse_date(date_raw)
        if not date_raw:
            findings.append(make_finding("DATE_MISSING", {"field": DATE_COLUMN, "raw_value": raw(row, DATE_COLUMN)}))
        elif parsed_date is None:
            findings.append(make_finding("DATE_INVALID", {"field": DATE_COLUMN, "raw_value": raw(row, DATE_COLUMN), "accepted_formats": ["unix_epoch_milliseconds", "%m/%d/%Y", "%Y-%m-%d", "%m-%d-%Y"]}))

        measurement_raw = text(row, MEASUREMENT_COLUMN)
        measurement = parse_decimal(measurement_raw) if measurement_raw else None
        if not measurement_raw:
            findings.append(make_finding("MEASUREMENT_MISSING", {"field": MEASUREMENT_COLUMN, "raw_value": raw(row, MEASUREMENT_COLUMN), "inference": "none"}))
        elif measurement is None:
            findings.append(make_finding("MEASUREMENT_NON_NUMERIC", {"field": MEASUREMENT_COLUMN, "raw_value": raw(row, MEASUREMENT_COLUMN)}))
        elif measurement < 0:
            findings.append(make_finding("MEASUREMENT_NEGATIVE", {"field": MEASUREMENT_COLUMN, "raw_value": raw(row, MEASUREMENT_COLUMN), "parsed_value": str(measurement), "minimum_inclusive": "0"}))

        unit_raw = text(row, UNIT_COLUMN)
        canonical_unit = units.get(unit_raw.casefold()) if unit_raw else None
        if not unit_raw:
            findings.append(make_finding("UNIT_MISSING", {"field": UNIT_COLUMN, "raw_value": raw(row, UNIT_COLUMN)}))
        elif canonical_unit is None:
            findings.append(make_finding("UNIT_UNKNOWN", {"field": UNIT_COLUMN, "raw_value": raw(row, UNIT_COLUMN), "normalized_value": unit_raw.casefold(), "approved_units": sorted(units.values(), key=str.casefold)}))

        range_raw = text(row, RANGE_COLUMN)
        range_spec = parse_range(range_raw) if range_raw else None
        range_status = "missing" if not range_raw else "parsed" if range_spec is not None else "unparsed"
        if not range_raw:
            findings.append(make_finding("CONCENTRATION_RANGE_MISSING", {"field": RANGE_COLUMN, "raw_value": raw(row, RANGE_COLUMN)}))
        elif range_spec is None:
            findings.append(make_finding("CONCENTRATION_RANGE_UNPARSED", {"field": RANGE_COLUMN, "raw_value": raw(row, RANGE_COLUMN), "accepted_forms": ["a-b", ">x", ">=x", "<x", "<=x", "x"]}))
        elif measurement is not None and not range_spec.contains(measurement):
            findings.append(make_finding("CONCENTRATION_RANGE_MISMATCH", {
                "field": RANGE_COLUMN,
                "measurement_raw": raw(row, MEASUREMENT_COLUMN),
                "measurement_parsed": str(measurement),
                "range_raw": raw(row, RANGE_COLUMN),
                "parsed_range": range_spec.as_json(),
                "comparison": "Decimal exact comparison; range endpoints inclusive, inequality endpoints exclusive unless >= or <=",
            }))

        if not text(row, RANGE_TEXT_COLUMN):
            findings.append(make_finding("CONCENTRATION_TEXT_MISSING", {"field": RANGE_TEXT_COLUMN, "raw_value": raw(row, RANGE_TEXT_COLUMN)}))
        if not traceable_reference(row):
            findings.append(make_finding("METADATA_REFERENCE_MISSING", {"reference_fields": list(REFERENCE_COLUMNS), "raw_values": {column: raw(row, column) for column in REFERENCE_COLUMNS}, "minimum_requirement": "at least one nonblank DOI/NCEI accession/NCEI link"}))
        if not text(row, OCEAN_COLUMN):
            findings.append(make_finding("OCEAN_MISSING", {"field": OCEAN_COLUMN, "raw_value": raw(row, OCEAN_COLUMN)}))

        findings.sort(key=lambda finding: RULE_ORDER[finding.code])
        presence = {column: bool(text(row, column)) for column in GOVERNANCE_PRESENCE_COLUMNS}
        presence["traceable_reference"] = traceable_reference(row)
        evidence = {
            "source_row_number": source_row_number,
            "OBJECTID": raw(row, "OBJECTID"),
            "GlobalID": raw(row, "GlobalID"),
            "latitude": str(latitude) if latitude is not None else None,
            "longitude": str(longitude) if longitude is not None else None,
            "date": parsed_date.date().isoformat() if parsed_date is not None else None,
            "date_format": date_format,
            "measurement": str(measurement) if measurement is not None else None,
            "unit": canonical_unit,
            "range_status": range_status,
            "parsed_range": range_spec.as_json() if range_spec is not None else None,
            "ocean": text(row, OCEAN_COLUMN) or None,
            "reference_present": {column: bool(text(row, column)) for column in REFERENCE_COLUMNS},
            "governance_field_presence": presence,
            "governance_fields_complete": all(presence.values()),
        }
        decisions.append(Decision(source_row_number, dict(row), tuple(findings), evidence))
    return decisions


def id_statistics(rows: Sequence[Mapping[str, Any]], column: str, normalizer: Any) -> dict[str, Any]:
    present = [text(row, column) for row in rows if text(row, column)]
    normalized = [normalizer(value) for value in present]
    groups = duplicate_index(rows, column, normalizer)
    return {
        "nonblank_rows": len(present),
        "missing_rows": len(rows) - len(present),
        "unique_nonblank_ids": len(set(normalized)),
        "all_ids_unique": len(set(normalized)) == len(normalized) and len(present) == len(rows),
        "duplicate_groups": len(groups),
        "duplicate_rows": sum(len(numbers) for numbers in groups.values()),
        "duplicate_excess_rows": sum(len(numbers) - 1 for numbers in groups.values()),
        "normalization": "trim whitespace; GlobalID case-insensitive; integer OBJECTID canonicalized",
    }


def ratio_metric(numerator: int, denominator: int, definition: str) -> dict[str, Any]:
    if denominator <= 0:
        return {"status": "not_evaluated", "numerator": numerator, "denominator": denominator, "value": None, "percent": None, "definition": definition, "reason": "empty denominator"}
    value = numerator / denominator
    return {"status": "evaluated", "numerator": numerator, "denominator": denominator, "value": round(value, 12), "percent": round(value * 100, 6), "definition": definition}


def not_evaluated(definition: str, reason: str) -> dict[str, Any]:
    return {"status": "not_evaluated", "value": None, "percent": None, "definition": definition, "reason": reason}


def consistency_metrics(decisions: Sequence[Decision]) -> dict[str, Any]:
    evaluable = [
        decision for decision in decisions
        if decision.evidence["range_status"] == "parsed"
        and decision.evidence["measurement"] is not None
    ]
    range_mismatch_rows = [
        decision for decision in evaluable
        if "CONCENTRATION_RANGE_MISMATCH" in decision.reason_codes
    ]
    metadata_contradiction_rows = [
        decision for decision in decisions
        if REFERENCE_POSITIVE_CODES.intersection(decision.reason_codes)
    ]
    queued = [decision for decision in decisions if decision.queued]
    return {
        "range_consistency_evaluable_rows": len(evaluable),
        "range_consistency_mismatch_rate": ratio_metric(
            len(range_mismatch_rows), len(evaluable),
            "rows whose parsed measurement contradicts the parsed concentration range / rows with both values evaluable",
        ),
        "metadata_contradiction_rate": ratio_metric(
            len(metadata_contradiction_rows), len(decisions),
            "rows with CONCENTRATION_RANGE_MISMATCH or UNIT_UNKNOWN / all rows",
        ),
        "review_queue_metadata_contradiction_share": ratio_metric(
            len(metadata_contradiction_rows), len(queued),
            "queued rows with CONCENTRATION_RANGE_MISMATCH or UNIT_UNKNOWN / all queued rows; composition only, not precision",
        ),
        "precision": not_evaluated(
            "review-queue precision",
            "no expert-labelled reference set; metadata contradictions are not confirmed pollution anomalies",
        ),
    }


def grouped_statistics(decisions: Sequence[Decision], key_function: Any) -> dict[str, Any]:
    groups: dict[str, list[Decision]] = defaultdict(list)
    for decision in decisions:
        groups[key_function(decision)].append(decision)
    output: dict[str, Any] = {}
    for key in sorted(groups, key=lambda value: (value == "<missing>", value.casefold())):
        members = groups[key]
        queued = sum(decision.queued for decision in members)
        complete = sum(bool(decision.evidence["governance_fields_complete"]) for decision in members)
        output[key] = {
            "rows": len(members),
            "clean_rows": len(members) - queued,
            "queued_rows": queued,
            "field_complete_rows": complete,
            "field_completeness_rate": ratio_metric(complete, len(members), "rows with all governance presence fields / rows in group"),
            "anomaly_rate": ratio_metric(queued, len(members), "queued rows / rows in group"),
        }
    return output


def build_summary(rows: Sequence[Mapping[str, Any]], decisions: Sequence[Decision], approved_units: Sequence[str]) -> dict[str, Any]:
    reason_counts = Counter(code for decision in decisions for code in decision.reason_codes)
    queued = [decision for decision in decisions if decision.queued]
    complete = sum(bool(decision.evidence["governance_fields_complete"]) for decision in decisions)
    dates = [decision.evidence["date"] for decision in decisions if decision.evidence["date"]]
    objectid_stats = id_statistics(rows, "OBJECTID", normalize_objectid)
    globalid_stats = id_statistics(rows, "GlobalID", normalize_globalid)
    duplicate_rows = len({decision.source_row_number for decision in queued if {"OBJECTID_DUPLICATE", "GLOBAL_ID_DUPLICATE"}.intersection(decision.reason_codes)})
    reference_complete = sum(traceable_reference(row) for row in rows)
    consistency = consistency_metrics(decisions)
    return {
        "row_count": len(rows),
        "column_count": len(REQUIRED_COLUMNS),
        "clean_rows": len(decisions) - len(queued),
        "queued_rows": len(queued),
        "reason_occurrences": sum(reason_counts.values()),
        "reason_counts": {code: reason_counts.get(code, 0) for code, _, _ in RULE_DEFINITIONS},
        "severity_counts": {severity: sum(decision.severity == severity for decision in decisions) for severity in ("none", "low", "medium", "high")},
        "unique_ids": {"OBJECTID": objectid_stats, "GlobalID": globalid_stats},
        "quality_counts": {
            "latitude_missing": reason_counts["LATITUDE_MISSING"],
            "latitude_non_numeric": reason_counts["LATITUDE_NON_NUMERIC"],
            "latitude_out_of_range": reason_counts["LATITUDE_OUT_OF_RANGE"],
            "longitude_missing": reason_counts["LONGITUDE_MISSING"],
            "longitude_non_numeric": reason_counts["LONGITUDE_NON_NUMERIC"],
            "longitude_out_of_range": reason_counts["LONGITUDE_OUT_OF_RANGE"],
            "date_missing": reason_counts["DATE_MISSING"],
            "date_invalid": reason_counts["DATE_INVALID"],
            "measurement_missing": reason_counts["MEASUREMENT_MISSING"],
            "measurement_non_numeric": reason_counts["MEASUREMENT_NON_NUMERIC"],
            "measurement_negative": reason_counts["MEASUREMENT_NEGATIVE"],
            "unit_missing": reason_counts["UNIT_MISSING"],
            "unit_unknown": reason_counts["UNIT_UNKNOWN"],
            "range_missing": reason_counts["CONCENTRATION_RANGE_MISSING"],
            "range_unparsed": reason_counts["CONCENTRATION_RANGE_UNPARSED"],
            "range_parsed": sum(decision.evidence["range_status"] == "parsed" for decision in decisions),
            "range_mismatch": reason_counts["CONCENTRATION_RANGE_MISMATCH"],
            "range_consistency_evaluable_rows": consistency["range_consistency_evaluable_rows"],
            "metadata_reference_missing": reason_counts["METADATA_REFERENCE_MISSING"],
            "metadata_reference_complete": reference_complete,
            "ocean_missing": reason_counts["OCEAN_MISSING"],
        },
        "metrics": {
            "governance_field_completeness": ratio_metric(complete, len(decisions), "rows where every governance presence field is nonblank / all rows; presence is not validity"),
            "governance_field_complete_rows": complete,
            "workflow_ready_rows": len(decisions) - len(queued),
            "workflow_ready_rate": ratio_metric(len(decisions) - len(queued), len(decisions), "clean rows with complete and valid required governance data / all rows"),
            **consistency,
            "duplicate_rate": ratio_metric(duplicate_rows, len(decisions), "rows belonging to any duplicate GlobalID/OBJECTID group / all rows"),
            "anomaly_or_incomplete_rate": ratio_metric(len(queued), len(decisions), "rows with at least one reason code / all rows"),
            "recall": not_evaluated("anomaly recall", "no trusted complete expert-labelled anomaly reference set"),
            "f1": not_evaluated("anomaly F1", "no trusted complete expert-labelled anomaly reference set; metadata consistency rates are not substituted"),
            "identification_accuracy": not_evaluated("microplastics identification accuracy", "this dataset-quality workflow has no image/model identification labels"),
            "governance_effectiveness": not_evaluated("governance effectiveness", "no intervention/outcome design or E3 field pilot"),
            "labor_savings_hours": not_evaluated("labor savings", "no measured reviewer-time baseline or controlled time study"),
        },
        "date_range": {"min": min(dates) if dates else None, "max": max(dates) if dates else None, "valid_rows": len(dates)},
        "approved_units": list(approved_units),
        "by_unit": grouped_statistics(decisions, lambda decision: text(decision.row, UNIT_COLUMN) or "<missing>"),
        "by_ocean": grouped_statistics(decisions, lambda decision: text(decision.row, OCEAN_COLUMN) or "<missing>"),
    }


def rule_disclosure(approved_units: Sequence[str]) -> dict[str, Any]:
    return {
        "rules_version": RULES_VERSION,
        "fail_closed": True,
        "rules": [{"order": index + 1, "code": code, "severity": severity, "description": message} for index, (code, severity, message) in enumerate(RULE_DEFINITIONS)],
        "thresholds": {
            "latitude_inclusive": [-90, 90],
            "longitude_inclusive": [-180, 180],
            "measurement_minimum_inclusive": 0,
            "approved_units_case_insensitive": list(approved_units),
            "range_interval_endpoints": "inclusive",
            "range_gt_lt_endpoints": "exclusive",
            "range_ge_le_endpoints": "inclusive",
            "range_single_number": "exact equality",
            "range_comparison": "finite Decimal, exact, no tolerance or rounding",
            "unparsed_ranges": "queued as CONCENTRATION_RANGE_UNPARSED and counted separately; never accepted as normal",
            "date_accepted_formats": ["integral Unix epoch milliseconds", "%m/%d/%Y", "%Y-%m-%d", "%m-%d-%Y"],
            "date_timezone_for_normalization": "UTC",
            "traceability_requirement": "at least one nonblank DOI, NCEI accession number, or NCEI accession link",
            "duplicate_membership": "all rows in a duplicate group are queued",
        },
        "governance_presence_fields": list(GOVERNANCE_PRESENCE_COLUMNS) + ["traceable_reference"],
        "not_required_for_completeness": ["Country", "Location_Regions", "Location_SubRegions"],
        "optional_fields_not_required_for_completeness_reason": "Open-ocean records may legitimately lack country/region; absence alone is not labelled an anomaly.",
    }


def validate_report_counts(report: Mapping[str, Any], decisions: Sequence[Decision], recalculated_fingerprints: Sequence[str] | None = None) -> dict[str, Any]:
    summary = report["summary"]
    total = len(decisions)
    queued = sum(decision.queued for decision in decisions)
    clean = total - queued
    reason_counts = Counter(code for decision in decisions for code in decision.reason_codes)
    reason_occurrences = sum(reason_counts.values())
    consistency = consistency_metrics(decisions)
    fingerprints = [decision.fingerprint() for decision in decisions]
    checks = {
        "total_equals_clean_plus_queued": total == summary["clean_rows"] + summary["queued_rows"],
        "clean_count_matches_decisions": summary["clean_rows"] == clean,
        "queued_count_matches_decisions": summary["queued_rows"] == queued,
        "every_row_partitioned_once": total == clean + queued and len({decision.source_row_number for decision in decisions}) == total,
        "clean_rows_have_no_reasons": all(not decision.reason_codes for decision in decisions if not decision.queued),
        "queued_rows_have_reasons": all(decision.reason_codes for decision in decisions if decision.queued),
        "reason_codes_are_registered": all(code in RULE_BY_CODE for decision in decisions for code in decision.reason_codes),
        "reason_counts_recompute": all(summary["reason_counts"].get(code, 0) == reason_counts.get(code, 0) for code in RULE_BY_CODE),
        "reason_occurrences_recompute": summary["reason_occurrences"] == reason_occurrences,
        "severity_counts_recompute": summary["severity_counts"] == {severity: sum(decision.severity == severity for decision in decisions) for severity in ("none", "low", "medium", "high")},
        "range_consistency_evaluable_rows_recompute": summary["quality_counts"]["range_consistency_evaluable_rows"] == consistency["range_consistency_evaluable_rows"],
        "range_and_evaluable_partition": summary["quality_counts"]["range_consistency_evaluable_rows"] + sum(decision.evidence["range_status"] != "parsed" or decision.evidence["measurement"] is None for decision in decisions) == total,
        "consistency_metrics_recompute": all(summary["metrics"].get(name) == metric for name, metric in consistency.items()),
        "source_row_numbers_are_contiguous": [decision.source_row_number for decision in decisions] == list(range(2, total + 2)),
        "reason_evidence_recalculation_matches": recalculated_fingerprints is None or list(recalculated_fingerprints) == fingerprints,
    }
    failed = [name for name, passed in checks.items() if not passed]
    if failed:
        raise AcceptanceError("self-check failed: " + ", ".join(failed))
    return {"status": "passed", "checks": checks, "failed_checks": [], "total_rows": total, "clean_rows": clean, "queued_rows": queued, "reason_occurrences": reason_occurrences}


def queue_record(decision: Decision) -> dict[str, Any]:
    row = decision.row
    return {
        "source_row_number": decision.source_row_number,
        "OBJECTID": raw(row, "OBJECTID"),
        "GlobalID": raw(row, "GlobalID"),
        "severity": decision.severity,
        "reason_codes": "|".join(decision.reason_codes),
        "reason_details_json": json.dumps([finding.as_json() for finding in decision.findings], ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        "evidence_json": json.dumps(dict(decision.evidence), ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        LATITUDE_COLUMN: raw(row, LATITUDE_COLUMN),
        LONGITUDE_COLUMN: raw(row, LONGITUDE_COLUMN),
        DATE_COLUMN: raw(row, DATE_COLUMN),
        MEASUREMENT_COLUMN: raw(row, MEASUREMENT_COLUMN),
        UNIT_COLUMN: raw(row, UNIT_COLUMN),
        RANGE_COLUMN: raw(row, RANGE_COLUMN),
        RANGE_TEXT_COLUMN: raw(row, RANGE_TEXT_COLUMN),
        OCEAN_COLUMN: raw(row, OCEAN_COLUMN),
        "Country": raw(row, "Country"),
        "DOI": raw(row, "DOI"),
        "NCEI_Accession_No": raw(row, "NCEI_Accession_No"),
        "NCEI_Accession_No__Link": raw(row, "NCEI_Accession_No__Link"),
        "Short_Reference": raw(row, "Short_Reference"),
    }


QUEUE_COLUMNS = (
    "source_row_number", "OBJECTID", "GlobalID", "severity", "reason_codes", "reason_details_json", "evidence_json",
    LATITUDE_COLUMN, LONGITUDE_COLUMN, DATE_COLUMN, MEASUREMENT_COLUMN, UNIT_COLUMN, RANGE_COLUMN, RANGE_TEXT_COLUMN,
    OCEAN_COLUMN, "Country", "DOI", "NCEI_Accession_No", "NCEI_Accession_No__Link", "Short_Reference",
    "input_sha256", "script_version",
)


def render_queue_csv(decisions: Sequence[Decision], input_sha256: str) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=QUEUE_COLUMNS, lineterminator="\n", extrasaction="raise")
    writer.writeheader()
    for decision in decisions:
        if decision.queued:
            record = queue_record(decision)
            record.update({"input_sha256": input_sha256, "script_version": SCRIPT_VERSION})
            writer.writerow(record)
    return stream.getvalue().encode("utf-8-sig")


def verify_queue_csv(payload: bytes, decisions: Sequence[Decision]) -> dict[str, Any]:
    reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""))
    rows = list(reader)
    expected = [decision for decision in decisions if decision.queued]
    checks = {
        "header_exact": reader.fieldnames == list(QUEUE_COLUMNS),
        "row_count_matches": len(rows) == len(expected),
        "only_anomalous_rows": all(row["reason_codes"] for row in rows),
        "source_rows_unique": len({row["source_row_number"] for row in rows}) == len(rows),
        "raw_ids_preserved": all(row["OBJECTID"] == raw(decision.row, "OBJECTID") and row["GlobalID"] == raw(decision.row, "GlobalID") for row, decision in zip(rows, expected)),
        "reason_codes_preserved": all(row["reason_codes"] == "|".join(decision.reason_codes) for row, decision in zip(rows, expected)),
        "evidence_round_trip": all(json.loads(row["evidence_json"]) == dict(decision.evidence) for row, decision in zip(rows, expected)),
    }
    failed = [name for name, passed in checks.items() if not passed]
    if failed:
        raise AcceptanceError("queue CSV self-check failed: " + ", ".join(failed))
    return {"status": "passed", "checks": checks, "rows": len(rows)}


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def load_manifest(payload: bytes) -> dict[str, Any]:
    try:
        manifest = json.loads(payload.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AcceptanceError(f"manifest is not valid UTF-8 JSON: {exc}") from exc
    if not isinstance(manifest, dict) or not isinstance(manifest.get("file"), dict):
        raise AcceptanceError("manifest must contain a file object")
    return manifest


def verify_manifest(manifest: Mapping[str, Any], csv_payload: bytes, header: Sequence[str] | None = None, input_path: Path | None = None, manifest_path: Path | None = None, manifest_payload: bytes | None = None) -> dict[str, Any]:
    file_info = manifest["file"]
    expected_sha = file_info.get("sha256")
    actual_sha = sha256_bytes(csv_payload)
    if not isinstance(expected_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha):
        raise AcceptanceError("manifest file.sha256 is missing or malformed")
    if actual_sha != expected_sha.lower():
        raise AcceptanceError(f"input SHA256 mismatch: manifest={expected_sha.lower()} actual={actual_sha}")
    for field in ("rows", "columns", "size_bytes"):
        value = file_info.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise AcceptanceError(f"manifest file.{field} must be a positive integer")
    if file_info["size_bytes"] != len(csv_payload):
        raise AcceptanceError(f"input size mismatch: manifest={file_info['size_bytes']} actual={len(csv_payload)}")
    if header is not None:
        if file_info["columns"] != len(header):
            raise AcceptanceError(f"column count mismatch: manifest={file_info['columns']} actual={len(header)}")
    declared_path = file_info.get("path")
    if not isinstance(declared_path, str) or not declared_path.strip():
        raise AcceptanceError("manifest file.path is missing")
    if input_path is not None and manifest_path is not None:
        declared = Path(declared_path)
        resolved_declared = (ROOT / declared).resolve() if not declared.is_absolute() else declared.resolve()
        if resolved_declared != input_path.resolve():
            raise AcceptanceError(f"manifest path mismatch: declared={declared_path} actual={input_path}")
    quick_stats = manifest.get("quick_stats")
    units = quick_stats.get("units") if isinstance(quick_stats, dict) else None
    if not isinstance(units, list) or not units or any(not isinstance(unit, str) or not unit.strip() for unit in units):
        raise AcceptanceError("manifest quick_stats.units must be a nonempty string list")
    return {
        "status": "passed",
        "manifest_sha256": sha256_bytes(manifest_payload) if manifest_payload is not None else None,
        "declared_input_sha256": expected_sha.lower(),
        "input_sha256": actual_sha,
        "size_bytes": len(csv_payload),
        "rows": file_info["rows"],
        "columns": file_info["columns"],
        "path": declared_path,
        "approved_units": sorted({unit.strip() for unit in units}, key=str.casefold),
    }


def parse_csv_payload(payload: bytes, expected_columns: int | None = None) -> tuple[list[str], list[dict[str, str]]]:
    if not payload:
        raise AcceptanceError("empty CSV: zero-byte input is not accepted")
    try:
        decoded = payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AcceptanceError(f"CSV is not valid UTF-8: {exc}") from exc
    reader = csv.reader(io.StringIO(decoded, newline=""), strict=True)
    try:
        header = next(reader)
    except StopIteration as exc:
        raise AcceptanceError("empty CSV: header is absent") from exc
    if not header or any(not column.strip() for column in header):
        raise AcceptanceError("CSV header is empty or contains blank column names")
    if len(set(header)) != len(header):
        raise AcceptanceError("CSV header contains duplicate column names")
    missing = [column for column in REQUIRED_COLUMNS if column not in header]
    if missing:
        raise AcceptanceError("CSV missing required columns: " + ", ".join(missing))
    if expected_columns is not None and len(header) != expected_columns:
        raise AcceptanceError(f"CSV column count mismatch: manifest={expected_columns} actual={len(header)}")
    rows: list[dict[str, str]] = []
    try:
        for record_number, values in enumerate(reader, start=1):
            if len(values) != len(header):
                raise AcceptanceError(f"CSV record {record_number} has {len(values)} fields; expected {len(header)}")
            rows.append(dict(zip(header, values)))
    except csv.Error as exc:
        raise AcceptanceError(f"malformed CSV: {exc}") from exc
    if not rows:
        raise AcceptanceError("empty dataset: header-only CSV is not accepted")
    return header, rows


def normalize_generated_at(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise AcceptanceError("--generated-at must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise AcceptanceError("--generated-at must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def sample_records(decisions: Sequence[Decision], limit: int) -> list[dict[str, Any]]:
    samples = []
    for decision in (item for item in decisions if item.queued):
        record = queue_record(decision)
        record.pop("reason_details_json")
        record.pop("evidence_json")
        record.update({"reason_details": [finding.as_json() for finding in decision.findings], "evidence": dict(decision.evidence)})
        samples.append(record)
        if len(samples) >= limit:
            break
    return samples


def atomic_write_pair(outputs: Sequence[tuple[Path, bytes]]) -> None:
    resolved = [path.resolve() for path, _ in outputs]
    if len(set(resolved)) != len(resolved):
        raise AcceptanceError("JSON and CSV output paths must be distinct")
    temporary: list[tuple[Path, Path]] = []
    try:
        for path, payload in outputs:
            if not path.parent.is_dir():
                raise AcceptanceError(f"output parent directory does not exist: {path.parent}")
            descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
            temporary_path = Path(temporary_name)
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            temporary.append((temporary_path, path))
        for temporary_path, path in temporary:
            os.replace(temporary_path, path)
    finally:
        for temporary_path, _ in temporary:
            if temporary_path.exists():
                temporary_path.unlink()


def run_acceptance(
    input_path: Path,
    manifest_path: Path,
    output_json: Path,
    output_csv: Path,
    generated_at: str = DEFAULT_GENERATED_AT,
    sample_limit: int = DEFAULT_SAMPLE_LIMIT,
    script_path: Path | None = None,
) -> dict[str, Any]:
    input_path, manifest_path, output_json, output_csv = map(Path, (input_path, manifest_path, output_json, output_csv))
    if not 0 <= sample_limit <= 100:
        raise AcceptanceError("sample limit must be between 0 and 100")
    protected = {input_path.resolve(), manifest_path.resolve()}
    if output_json.resolve() in protected or output_csv.resolve() in protected:
        raise AcceptanceError("outputs must not overwrite the input CSV or manifest")
    if output_json.resolve() == output_csv.resolve():
        raise AcceptanceError("JSON and CSV output paths must be distinct")
    csv_payload = input_path.read_bytes()
    manifest_payload = manifest_path.read_bytes()
    manifest = load_manifest(manifest_payload)
    header, rows = parse_csv_payload(csv_payload, manifest["file"].get("columns"))
    verification = verify_manifest(manifest, csv_payload, header, input_path, manifest_path, manifest_payload)
    if verification["rows"] != len(rows):
        raise AcceptanceError(f"row count mismatch: manifest={verification['rows']} actual={len(rows)}")
    approved_units = verification["approved_units"]
    timestamp = normalize_generated_at(generated_at)
    decisions = analyze_rows(rows, approved_units)
    recalculated = analyze_rows(rows, approved_units)
    fingerprints = [decision.fingerprint() for decision in recalculated]
    summary = build_summary(rows, decisions, approved_units)
    actual_script_path = Path(script_path or __file__).resolve()
    script_payload = actual_script_path.read_bytes()
    queue_payload = render_queue_csv(decisions, verification["input_sha256"])
    queue_self_check = verify_queue_csv(queue_payload, decisions)
    report = {
        "acceptance": {
            "name": "NOAA real public data E1 quality-controlled acceptance",
            "registration": "R-OD-03",
            "script_version": SCRIPT_VERSION,
            "rules_version": RULES_VERSION,
            "generated_at_utc": timestamp,
            "acceptance_date": timestamp[:10],
            "boundaries": BOUNDARIES,
            "status": "passed",
        },
        "input": {
            "csv_path": display_path(input_path),
            "manifest_path": display_path(manifest_path),
            "sha256": verification["input_sha256"],
            "manifest_sha256": verification["manifest_sha256"],
            "sha256_match": True,
            "size_bytes": verification["size_bytes"],
            "rows": len(rows),
            "columns": len(header),
            "encoding": "utf-8-sig",
        },
        "script": {"path": display_path(actual_script_path), "version": SCRIPT_VERSION, "sha256": sha256_bytes(script_payload)},
        "determinism": {
            "status": "guaranteed_for_fixed_parameters",
            "statement": "Same input bytes, script bytes, approved parameters, sample limit, and generated_at produce byte-identical JSON and CSV. Default generated_at is fixed, not wall-clock time.",
            "default_generated_at": DEFAULT_GENERATED_AT,
            "ordering": "input row order; reason codes by registry order; group keys sorted; JSON keys sorted",
            "network_access": False,
            "env_file_read": False,
            "randomness": False,
            "input_modified": False,
            "manifest_modified": False,
        },
        "manifest_verification": verification,
        "rules_and_thresholds": rule_disclosure(approved_units),
        "summary": summary,
        "samples": {"selection": "first queued rows in input order", "limit": sample_limit, "records": sample_records(decisions, sample_limit)},
        "outputs": {"acceptance_json": display_path(output_json), "review_queue_csv": display_path(output_csv), "review_queue_rows": summary["queued_rows"]},
        "self_check": {},
    }
    report["self_check"] = validate_report_counts(report, decisions, fingerprints)
    report["self_check"]["queue_csv_round_trip"] = queue_self_check
    report["self_check"]["conservation_statement"] = "Every input row is exactly one of clean or queued; queued rows have one or more recomputable reason codes."
    json_payload = (json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    atomic_write_pair(((output_json, json_payload), (output_csv, queue_payload)))
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "artifacts/real-industry-data/noaa_marine_microplastics.csv")
    parser.add_argument("--manifest", type=Path, default=ROOT / "artifacts/real-industry-data/manifest.json")
    parser.add_argument("--output-json", type=Path, default=ROOT / "artifacts/real-industry-data/noaa-data-quality-20261124.json")
    parser.add_argument("--output-csv", type=Path, default=ROOT / "artifacts/real-industry-data/noaa-review-queue-20261124.csv")
    parser.add_argument("--generated-at", default=DEFAULT_GENERATED_AT, help="Fixed ISO-8601 acceptance timestamp; default makes reruns byte-identical")
    parser.add_argument("--sample-limit", type=int, default=DEFAULT_SAMPLE_LIMIT)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = run_acceptance(args.input, args.manifest, args.output_json, args.output_csv, args.generated_at, args.sample_limit)
    except (AcceptanceError, OSError) as exc:
        print(f"FAIL-CLOSED: {exc}", file=sys.stderr)
        return 2
    summary = report["summary"]
    metrics = summary["metrics"]
    print(json.dumps({
        "status": report["acceptance"]["status"],
        "rows": summary["row_count"],
        "clean_rows": summary["clean_rows"],
        "queued_rows": summary["queued_rows"],
        "sha256": report["input"]["sha256"],
        "governance_field_completeness_percent": metrics["governance_field_completeness"]["percent"],
        "range_consistency_evaluable_rows": metrics["range_consistency_evaluable_rows"],
        "range_consistency_mismatch_rate_percent": metrics["range_consistency_mismatch_rate"]["percent"],
        "metadata_contradiction_rate_percent": metrics["metadata_contradiction_rate"]["percent"],
        "review_queue_metadata_contradiction_share_percent": metrics["review_queue_metadata_contradiction_share"]["percent"],
        "duplicate_rate_percent": metrics["duplicate_rate"]["percent"],
        "anomaly_or_incomplete_rate_percent": metrics["anomaly_or_incomplete_rate"]["percent"],
        "output_json": str(args.output_json),
        "output_csv": str(args.output_csv),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
