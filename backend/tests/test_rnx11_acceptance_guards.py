from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]


def load_script(name: str):
    path = ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


runner = load_script("rnx08_hosted_qa_run.py")
acceptance = load_script("rnx11_full_acceptance.py")
auto = load_script("rnx11_auto_acceptance.py")


def tool_frame(event_type: str, call_id: str, tool_name: str, **extra):
    payload = {"event_type": event_type, "tool_call_id": call_id, "tool_name": tool_name, **extra}
    return {"timestamp": "2026-11-24T01:00:00Z", "body": {"delta": payload}}


def valid_document() -> dict:
    phrase = "连江县海漂垃圾治理巡查处置流程依据"
    frames = [
        tool_frame("chat.tool_call", "skill-1", "read_skill_md", arguments={"skill": "policy-evidence-qa"}),
        tool_frame("chat.tool_result", "skill-1", "read_skill_md", result={"success": True}),
        tool_frame("chat.tool_call", "mcp-1", "knowledge_search", arguments={"query": "巡查处置", "as_of": "2024-03-01", "run_id": "run-unit"}),
        tool_frame("chat.tool_result", "mcp-1", "knowledge_search", result={"success": True, "data": {"content": phrase}}),
        {"timestamp": "2026-11-24T01:00:03Z", "response_kind": "e2a.chat", "is_final": True,
         "body": {"result": {"content": f"依据检索结果：{phrase}[c:1]"}}},
    ]
    return {
        "acceptance_id": "R-NX-11",
        "run_id": "run-unit",
        "session_id": "session-unit",
        "chat_id": "chat-unit",
        "request_ids": ["request-unit"],
        "runtime_name": "runtime-unit",
        "route": "vpc2",
        "verdict": "completed",
        "started_at": "2026-11-24T01:00:00Z",
        "ended_at": "2026-11-24T01:00:05Z",
        "frames": frames,
    }


def write_document(tmp_path: Path, document: dict) -> Path:
    path = tmp_path / "hosted-ws-run-frames.json"
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "hosted-ws-answer.txt").write_text(
        "依据检索结果：连江县海漂垃圾治理巡查处置流程依据[c:1]", encoding="utf-8"
    )
    return path


def test_nonempty_model_error_is_never_completed():
    summary = runner._summarize([], "模型调用异常：请求超时", "completed", "closed", [])
    assert summary["verdict"] == "model_error"
    assert summary["ok"] is False


def test_chat_error_frame_is_never_completed():
    frames = [{"type": "event", "payload": {"event_type": "chat.error"}}]
    summary = runner._summarize(frames, "非空错误文本", "completed", "closed", [])
    assert summary["verdict"] == "model_error"


def test_evidence_uses_requested_identity_and_masks_secret(tmp_path):
    summary = {
        "acceptance_id": "R-NX-11", "run_id": "run-unit", "session_id": "session-unit",
        "chat_id": "chat-unit", "answer": "unit-test-secret", "frames": [{"text": "unit-test-secret"}],
        "verdict": "completed",
    }
    old_key = runner.os.environ.get("_RNX08_KEY")
    runner.os.environ["_RNX08_KEY"] = "unit-test-secret"
    try:
        out_dir = runner.save_evidence(summary, tmp_path)
    finally:
        if old_key is None:
            runner.os.environ.pop("_RNX08_KEY", None)
        else:
            runner.os.environ["_RNX08_KEY"] = old_key
    document = json.loads((out_dir / "hosted-ws-run-frames.json").read_text(encoding="utf-8"))
    assert document["acceptance_id"] == "R-NX-11"
    assert document["run_id"] == "run-unit"
    assert "unit-test-secret" not in (out_dir / "hosted-ws-run-frames.json").read_text(encoding="utf-8")
    assert "unit-test-secret" not in (out_dir / "hosted-ws-answer.txt").read_text(encoding="utf-8")


def test_valid_same_trace_passes_c1_to_c4(tmp_path):
    criteria = acceptance.analyze_frames(write_document(tmp_path, valid_document()), {"run_id": "run-unit"})
    assert criteria["identity_valid"] is True
    assert criteria["c1_skill_events"] is True
    assert criteria["c2_mcp_200"] is True
    assert criteria["c3_citation_or_refusal"] is True
    assert criteria["c4_derives_from_mcp"] is True


def test_wrong_as_of_fails_c2(tmp_path):
    document = valid_document()
    document["frames"][2]["body"]["delta"]["arguments"]["as_of"] = "2025-01-01"
    criteria = acceptance.analyze_frames(write_document(tmp_path, document), {"run_id": "run-unit"})
    assert criteria["c2_mcp_200"] is False


def test_old_run_identity_fails_even_when_answers_look_valid(tmp_path):
    criteria = acceptance.analyze_frames(write_document(tmp_path, valid_document()), {"run_id": "different-run"})
    assert criteria["identity_valid"] is False
    assert criteria["c2_mcp_200"] is True


def test_arbitrary_time_window_log_does_not_pass_c5():
    window = {"start": "2026-11-24T01:00:00Z", "end": "2026-11-24T01:00:05Z"}
    result = acceptance.match_server_logs(
        window, {"run_id": "run-unit", "tool_call_ids": ["mcp-1"]},
        ["2026-11-24T01:00:01Z unrelated service log"], [],
    )
    assert result["c5"] is False


def test_exact_tool_call_id_in_window_passes_c5():
    window = {"start": "2026-11-24T01:00:00Z", "end": "2026-11-24T01:00:05Z"}
    result = acceptance.match_server_logs(
        window, {"run_id": "run-unit", "tool_call_ids": ["mcp-1"]},
        ["2026-11-24T01:00:01Z knowledge_search tool_call_id=mcp-1"], [],
    )
    assert result["c5"] is True


def test_c6_is_required_for_completion(tmp_path):
    criteria = {
        "identity_valid": True, "c1_skill_events": True, "c2_mcp_200": True,
        "c3_citation_or_refusal": True, "c4_derives_from_mcp": True,
    }
    assert acceptance.all_criteria_pass(criteria, {"c5": True}, {"c6": False}) is False
    assert acceptance.all_criteria_pass(criteria, {"c5": True}, {"c6": True}) is True


def test_incomplete_archive_fails_c6(tmp_path):
    result = acceptance.evidence_complete(tmp_path, {})
    assert result["c6"] is False
    assert "hosted-ws-run-frames.json" in result["missing"]


def complete_archive(tmp_path: Path, document: dict | None = None) -> Path:
    document = document or valid_document()
    (tmp_path / "hosted-ws-run-frames.json").write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "hosted-ws-answer.txt").write_text("依据检索结果：连江县海漂垃圾治理巡查处置流程依据[c:1]", encoding="utf-8")
    captured_at = document.get("started_at", document["ended_at"])
    config = {
        "schema_version": "1", "captured_at": captured_at, "source": "unit-test-console",
        "route": document["route"], "run_id": document["run_id"], "runtime_name": document["runtime_name"],
        "runtime_id": "runtime-id", "agent_id": "agent-id", "agent_name": "Oceanus", "version": "1",
        "network_mode": "VPC", "skill_count": 1, "skills": ["policy-evidence-qa"], "mcp_bound": True,
        "mcp_assets": ["Oceanus MCP"], "model_provider": "unit-provider", "model_name": "unit-model",
    }
    (tmp_path / "config-export.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "server-logs.txt").write_text("log", encoding="utf-8")
    trace = {"http_status": 200, "trace": {"data": {
        "run_id": document["run_id"], "kind": "search", "status": "completed",
        "chain_hash": "a" * 64, "steps": [{"seq": 1}], "created_at": captured_at,
    }}}
    (tmp_path / "backend-run-trace.json").write_text(json.dumps(trace), encoding="utf-8")
    analysis = {
        "criteria": {"window": {"start": captured_at, "end": document["ended_at"]}},
        "correlation": {"c5": True, "c5_source": "backend_run_trace"},
    }
    (tmp_path / "rnx11-criteria-analysis.json").write_text(json.dumps(analysis), encoding="utf-8")
    screenshots = tmp_path / "screenshots"
    screenshots.mkdir()
    shot = screenshots / "run.png"
    shot.write_bytes(b"unit-test-image")
    (screenshots / "manifest.json").write_text(json.dumps({
        "run_id": document["run_id"],
        "files": [{"path": "run.png", "captured_at": "2026-11-24T01:00:04Z", "sha256": hashlib.sha256(shot.read_bytes()).hexdigest()}],
    }), encoding="utf-8")
    acceptance.write_hash_manifest(tmp_path)
    return tmp_path


def test_complete_sanitized_archive_passes_c6(tmp_path):
    result = acceptance.evidence_complete(complete_archive(tmp_path), {})
    assert result["c6"] is True


def test_stale_config_snapshot_fails_c6(tmp_path):
    complete_archive(tmp_path)
    config_path = tmp_path / "config-export.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["captured_at"] = "2026-11-23T01:00:00Z"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    acceptance.write_hash_manifest(tmp_path)
    result = acceptance.evidence_complete(tmp_path, {})
    assert result["c6"] is False
    assert "captured_at" in result["reason"]


def test_missing_run_start_fails_c6(tmp_path):
    document = valid_document()
    del document["started_at"]
    result = acceptance.evidence_complete(complete_archive(tmp_path, document), {})
    assert result["c6"] is False
    assert "captured_at" in result["reason"]


def test_non_object_evidence_json_fails_c6_without_exception(tmp_path):
    filenames = (
        "config-export.json", "screenshots/manifest.json", "hosted-ws-run-frames.json",
        "backend-run-trace.json", "rnx11-criteria-analysis.json",
    )
    for index, filename in enumerate(filenames):
        case_dir = tmp_path / f"case-{index}"
        case_dir.mkdir()
        complete_archive(case_dir)
        (case_dir / filename).write_text("[]", encoding="utf-8")
        acceptance.write_hash_manifest(case_dir)
        result = acceptance.evidence_complete(case_dir, {})
        assert result["c6"] is False
        assert "objects" in result["reason"]


def test_non_object_config_snapshot_is_rejected(tmp_path):
    try:
        acceptance.write_config_export(tmp_path, [], "vpc2", "run-unit", "2026-11-24T01:00:00Z")
    except ValueError as exc:
        assert "JSON object" in str(exc)
    else:
        raise AssertionError("non-object config snapshot was accepted")


def test_tampered_archive_fails_c6_even_with_manifest_present(tmp_path):
    complete_archive(tmp_path)
    (tmp_path / "hosted-ws-answer.txt").write_text("tampered", encoding="utf-8")
    result = acceptance.evidence_complete(tmp_path, {})
    assert result["c6"] is False
    assert "hash mismatch" in result["reason"]


def test_screenshot_path_traversal_fails_c6(tmp_path):
    complete_archive(tmp_path)
    outside = tmp_path.parent / "outside.png"
    outside.write_bytes(b"outside")
    manifest_path = tmp_path / "screenshots" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][0].update({"path": "../outside.png", "sha256": hashlib.sha256(b"outside").hexdigest()})
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    acceptance.write_hash_manifest(tmp_path)
    assert acceptance.evidence_complete(tmp_path, {})["c6"] is False


def test_missing_screenshot_capture_time_fails_c6(tmp_path):
    complete_archive(tmp_path)
    manifest_path = tmp_path / "screenshots" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    del manifest["files"][0]["captured_at"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    acceptance.write_hash_manifest(tmp_path)
    assert acceptance.evidence_complete(tmp_path, {})["c6"] is False


def test_config_identity_mismatch_fails_c6(tmp_path):
    complete_archive(tmp_path)
    config_path = tmp_path / "config-export.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["agent_id"] = "different-agent"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    result = acceptance.evidence_complete(tmp_path, {"agent_id": "agent-id"})
    assert result["c6"] is False


def test_config_with_secret_field_fails_c6(tmp_path):
    (tmp_path / "config-export.json").write_text(
        json.dumps({"runtime_name": "runtime-unit", "api_key": "must-not-be-archived"}), encoding="utf-8"
    )
    assert acceptance._contains_secret(json.loads((tmp_path / "config-export.json").read_text())) is True


def test_structured_policy_citation_passes_c3_c4(tmp_path):
    document = valid_document()
    result = {"success": True, "data": {"content": "连江县海漂垃圾治理巡查处置流程依据 asset-policy-1 版本 v2 第3条"}}
    document["frames"][3]["body"]["delta"]["result"] = result
    answer = "依据连江县海漂垃圾治理巡查处置流程依据【asset-policy-1｜v2｜第3条】"
    write_document(tmp_path, document)
    (tmp_path / "hosted-ws-answer.txt").write_text(answer, encoding="utf-8")
    criteria = acceptance.analyze_frames(tmp_path / "hosted-ws-run-frames.json", {"run_id": "run-unit"})
    assert criteria["c3_citation_or_refusal"] is True
    assert criteria["c4_derives_from_mcp"] is True


def test_honest_refusal_requires_current_evidence_gap(tmp_path):
    document = valid_document()
    document["frames"][3]["body"]["delta"]["result"] = {"success": True, "data": {"results": [], "as_of_notice": "截止日前无有效资产"}}
    write_document(tmp_path, document)
    (tmp_path / "hosted-ws-answer.txt").write_text("证据不足，无法给出处置依据。not_evaluated", encoding="utf-8")
    path = tmp_path / "hosted-ws-run-frames.json"
    criteria = acceptance.analyze_frames(path, {"run_id": "run-unit"})
    assert criteria["c3_citation_or_refusal"] is True
    assert criteria["c4_derives_from_mcp"] is True
    document["frames"][3]["body"]["delta"]["result"] = {"success": True, "data": {"results": [{"content": "存在有效政策"}]}}
    path.write_text(json.dumps(document), encoding="utf-8")
    assert acceptance.analyze_frames(path, {"run_id": "run-unit"})["c4_derives_from_mcp"] is False


def test_tool_arguments_run_id_must_match_trace(tmp_path):
    document = valid_document()
    document["frames"][2]["body"]["delta"]["arguments"]["run_id"] = "different-run"
    criteria = acceptance.analyze_frames(write_document(tmp_path, document), {"run_id": "run-unit"})
    assert criteria["c2_mcp_200"] is False


def test_backend_trace_requires_exact_run_and_time():
    window = {"start": "2026-11-24T01:00:00Z", "end": "2026-11-24T01:00:05Z"}
    trace = {"trace": {"data": {
        "run_id": "run-unit", "kind": "search", "status": "completed", "chain_hash": "a" * 64,
        "steps": [{"seq": 1}], "created_at": "2026-11-24T01:00:02Z",
    }}}
    assert acceptance._trace_matches_run(trace, {"run_id": "run-unit"}, window)["c5_trace"] is True
    trace["trace"]["data"]["run_id"] = "other-run"
    assert acceptance._trace_matches_run(trace, {"run_id": "run-unit"}, window)["c5_trace"] is False
    trace["trace"]["data"].update({"run_id": "run-unit", "created_at": "2026-11-24T02:00:02Z"})
    assert acceptance._trace_matches_run(trace, {"run_id": "run-unit"}, window)["c5_trace"] is False


def test_no_ack_exits_on_deadline_with_ack_stage(monkeypatch):
    class FakeWebSocket:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def recv(self):
            raise AssertionError("recv must not be called after the deadline")

        async def close(self):
            return None

    async def connect(*args, **kwargs):
        return FakeWebSocket()

    old_module = sys.modules.get("websockets")
    old_loader = runner.load_secret_env
    old_key = runner.os.environ.get("_RNX08_KEY")
    monkeypatch.setitem(sys.modules, "websockets", SimpleNamespace(connect=connect))
    monkeypatch.setattr(runner, "load_secret_env", lambda path: {
        "SEASIGHT_AGENTARTS_API_KEY": "unit-key", "SEASIGHT_AGENTARTS_ENDPOINT": "unit.invalid",
        "SEASIGHT_AGENTARTS_RUNTIME_NAME": "runtime-unit",
    })
    try:
        args = SimpleNamespace(secret_env="", max_seconds=0, run_id="run-unit", acceptance_id="R-NX-11",
                               session_id="", question="", route="vpc2")
        code, summary = asyncio.run(runner.run(args))
    finally:
        monkeypatch.setattr(runner, "load_secret_env", old_loader)
        if old_key is None:
            runner.os.environ.pop("_RNX08_KEY", None)
        else:
            runner.os.environ["_RNX08_KEY"] = old_key
        if old_module is None:
            sys.modules.pop("websockets", None)
        else:
            sys.modules["websockets"] = old_module
    assert code == runner.EXIT_INCOMPLETE
    assert summary["stage"] == "ack"
    assert summary["run_id"] == "run-unit"


def test_prepared_run_dir_allows_precheck_artifact(tmp_path, monkeypatch):
    monkeypatch.setattr(acceptance, "route_settings", lambda route: {"api_key": "", "endpoint": "", "runtime": ""})
    run_dir = tmp_path / "prepared"
    run_dir.mkdir()
    (run_dir / "ecs-check.json").write_text("{}", encoding="utf-8")
    result = acceptance.run_hosted_qa("vpc2", "run-unit", run_dir, prepared=True)
    assert result["error"] == "NOT_CONFIGURED"
    assert result["run_dir"] == run_dir.resolve()


def test_existing_raw_frames_finalize_without_rerun(tmp_path, monkeypatch):
    monkeypatch.setattr(acceptance, "EVIDENCE_BASE", tmp_path / "evidence")
    monkeypatch.setattr(acceptance, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(acceptance, "correlate_server_logs", lambda window, ids: {
        "c5": False, "journal_lines": [], "nginx_lines": [], "trace": {},
    })
    document = valid_document()
    document.update({"verdict": "not_completed", "stage": "handshake", "started_at": "2026-11-24T01:00:00Z",
                     "ended_at": "2026-11-24T01:00:01Z", "frames": []})
    run_dir = tmp_path / "evidence" / "rnx11-runs" / "20261124-010000-vpc2-run-unit"
    run_dir.mkdir(parents=True)
    (run_dir / "hosted-ws-run-frames.json").write_text(json.dumps(document), encoding="utf-8")
    (run_dir / "hosted-ws-answer.txt").write_text("", encoding="utf-8")
    code = acceptance.finalize_existing_run(run_dir)
    assert code == 1
    record = next(run_dir.glob("R-NX-11_ATTEMPTED_*.yaml"))
    payload = json.loads(record.read_text(encoding="utf-8"))
    assert payload["acceptance"]["verdict"] == "attempted"
    assert payload["acceptance"]["run_id"] == "run-unit"


def test_acceptance_cli_exposes_single_run_contract():
    source = (ROOT / "scripts" / "rnx11_full_acceptance.py").read_text(encoding="utf-8")
    assert 'parser.add_argument("--run-id"' in source
    assert 'parser.add_argument("--out-dir"' in source
    assert "for route in (ROUTE_A1, ROUTE_VPC2)" not in source


def test_auto_watcher_does_not_infer_completion_from_exit_code(tmp_path):
    attempted = tmp_path / "R-NX-11_ATTEMPTED_unit.yaml"
    attempted.write_text(json.dumps({"acceptance": {"verdict": "attempted"}}), encoding="utf-8")
    assert auto.read_verdict(attempted) == "not_completed"
    manifest = tmp_path / "SHA256SUMS.txt"
    manifest.write_text("evidence", encoding="utf-8")
    completed = tmp_path / "R-NX-11_COMPLETED_unit.yaml"
    completed.write_text(json.dumps({"acceptance": {
        "verdict": "completed", "evidence_manifest_sha256": hashlib.sha256(b"evidence").hexdigest(),
    }}), encoding="utf-8")
    assert auto.read_verdict(completed) == "completed"
    manifest.write_text("tampered", encoding="utf-8")
    assert auto.read_verdict(completed) == "not_completed"
    assert auto.read_verdict(None) == "not_completed"


def test_retry_script_has_no_hardcoded_key_or_route_override_file():
    retry_source = (ROOT / "scripts" / "rnx11_ws_retry_loop.py").read_text(encoding="utf-8")
    full_source = (ROOT / "scripts" / "rnx11_full_acceptance.py").read_text(encoding="utf-8")
    assert not re.search(r'^KEY\s*=\s*["\']', retry_source, re.M)
    assert "_make_override_env" not in full_source
    assert ".rnx11_route_" not in full_source
