from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def test_shadow_runner_excludes_uncalibrated_and_unblinded_rows(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    out = tmp_path / "out"
    zones = tmp_path / "zones.json"
    calibration = tmp_path / "sigma.json"
    input_path = tmp_path / "input.jsonl"
    zones.write_text(json.dumps({"zones": [{
        "zone_id": "LEASE-TEST",
        "center_lat": 26.0,
        "center_lon": 119.0,
        "radius_m": 1000,
    }]}), encoding="utf-8")
    calibration.write_text(json.dumps({"layers": {
        "foam|2": {"n": 30, "sigma_m": 12.0},
        "foam|3": {"n": 29, "sigma_m": 12.0},
    }}), encoding="utf-8")
    base = {
        "event_id": "evt_test",
        "zone_id": "LEASE-TEST",
        "device_id": "CAM-TEST",
        "observed_at": "2026-11-24T00:00:00+00:00",
        "planned_execution_time": "2026-11-24T00:30:00+00:00",
        "lat": 26.0,
        "lng": 119.0,
        "main_class": "foam",
        "sea_state": 2,
        "confidence": 0.8,
        "action_type": "survey_only",
        "human_actual_decision": "hold",
        "human_recorded_before_gate": True,
    }
    records = [
        base,
        {**base, "event_id": "evt_uncalibrated", "main_class": "plastic", "sea_state": 4,
         "sigma_m": 3.0, "sigma_source": "calibrated"},
        {**base, "event_id": "evt_unblinded", "human_recorded_before_gate": False},
    ]
    input_path.write_text("".join(json.dumps(row) + "\n" for row in records), encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root / "backend")
    env["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(
        [sys.executable, str(root / "scripts/run_shadow_decisions.py"),
         "--input", str(input_path), "--zones", str(zones),
         "--sigma-calibration", str(calibration), "--out", str(out), "--boot", "20"],
        cwd=root, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "影子决策，未下发任何指令" in result.stdout
    summary = json.loads((out / "shadow_summary.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in (out / "shadow_decisions.jsonl").read_text(encoding="utf-8").splitlines()]
    by_id = {row["event_id"]: row for row in rows}
    assert summary["n_evaluated"] == 3
    assert summary["n_primary"] == 2
    assert summary["n_insufficient_calibration"] == 1
    assert by_id["evt_uncalibrated"]["sigma_source"] == "insufficient_calibration"
    assert by_id["evt_uncalibrated"]["primary_analysis_eligible"] is False
    assert by_id["evt_unblinded"]["agree"] is None
    assert summary["n_human_without_blinding_confirmation"] == 1
    assert summary["hold_or_deny_rate_cluster_ci95"]["n_clusters"] == 1


def test_shadow_runner_empty_primary_analysis_uses_json_null(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    out = tmp_path / "out"
    zones = tmp_path / "zones.json"
    input_path = tmp_path / "input.jsonl"
    zones.write_text(json.dumps({"zones": [{
        "zone_id": "LEASE-TEST", "center_lat": 26.0, "center_lon": 119.0, "radius_m": 1000,
    }]}), encoding="utf-8")
    input_path.write_text(json.dumps({
        "event_id": "evt_test", "zone_id": "LEASE-TEST", "device_id": "CAM-TEST",
        "observed_at": "2026-11-24T00:00:00+00:00",
        "planned_execution_time": "2026-11-24T00:30:00+00:00",
        "lat": 26.0, "lng": 119.0, "main_class": "foam", "sea_state": 2,
        "confidence": 0.8, "action_type": "survey_only",
    }) + "\n", encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root / "backend")
    env["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(
        [sys.executable, str(root / "scripts/run_shadow_decisions.py"),
         "--input", str(input_path), "--zones", str(zones), "--out", str(out), "--boot", "20"],
        cwd=root, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, result.stderr
    text = (out / "shadow_summary.json").read_text(encoding="utf-8")
    summary = json.loads(text)
    assert summary["n_primary"] == 0
    assert summary["hold_or_deny_rate"] is None
    assert summary["hold_or_deny_rate_cluster_ci95"] == {
        "lo": None, "hi": None, "n_clusters": 0, "n_rows": 0,
    }
    assert "NaN" not in text
