#!/usr/bin/env python3
"""R-NX-11 hosted same-trace acceptance with fail-closed C1—C6 criteria.

A completed record requires one identified run, a real Skill event, a successful
knowledge_search call with as_of=2024-03-01, a supported answer or honest refusal,
ID-correlated server logs, and a complete sanitized evidence archive.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
SECRET_ENV = "D:/VeriCall_data/secrets/seasight_agentarts.env"
EVIDENCE_BASE = ROOT / "artifacts" / "nexent-platform-acceptance"
STATE = ROOT / "artifacts" / "demo-video-track3" / "rnx11_full_acceptance_state.json"
POLL_INTERVAL_S = 300
EXPECTED_AS_OF = "2024-03-01"
QUESTION = (
    "连江县海漂垃圾治理的巡查处置流程是什么？请调用知识检索工具给出依据，"
    "逐条标注引用；如果知识库中没有依据，请明确说明证据缺口。"
)
CONFIG_FIELDS = (
    "schema_version", "captured_at", "source", "route", "run_id", "runtime_name",
    "runtime_id", "agent_id", "agent_name", "version", "network_mode", "skill_count",
    "skills", "mcp_bound", "mcp_assets", "model_provider", "model_name",
)
RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{7,127}$")
REFUSAL_MARKERS = (
    "证据不足", "证据缺口", "无法给出", "未包含", "没有依据", "知识库中没",
    "未收录", "无法确认", "无法提供",
)
ROUTE_A1 = "a1"
ROUTE_VPC2 = "vpc2"
A1_RUNTIME = "agent-arts-rnx10-seasight-a1"
SKILL_TOOL_NAMES = {"read_skill_md", "load_skill", "execute_skill", "run_skill", "skill"}
SECRET_KEY_NAMES = {
    "api_key", "apikey", "authorization", "password", "secret", "token", "private_key",
}


def now_bj() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def question_for_run(run_id: str) -> str:
    return (
        f"{QUESTION}\n"
        f"本次验收 run_id={run_id}。调用 knowledge_search 时必须显式传入 "
        f"run_id={run_id} 与 as_of={EXPECTED_AS_OF}。"
        "先加载并执行 policy-evidence-qa Skill，再检索。"
        "正向回答逐条使用【资产ID｜版本｜条款/记录定位】引用；"
        "证据不足时明确写“证据不足/not_evaluated”，不得编造引用。"
    )


def validate_run_id(run_id: str) -> str:
    if not RUN_ID_RE.fullmatch(run_id) or ".." in run_id:
        raise ValueError("run_id must be a unique safe identifier of 8-128 characters")
    return run_id


def prepare_run_dir(route: str, run_id: str, out_dir: str | Path | None) -> Path:
    validate_run_id(run_id)
    if out_dir:
        path = Path(out_dir)
        if not path.is_absolute():
            path = ROOT / path
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        path = EVIDENCE_BASE / "rnx11-runs" / f"{stamp}-{route}-{run_id}"
    path = path.resolve()
    runs_root = (EVIDENCE_BASE / "rnx11-runs").resolve()
    if path.parent != runs_root or not re.fullmatch(
        rf"\d{{8}}-\d{{6}}-{re.escape(route)}-{re.escape(run_id)}", path.name
    ):
        raise ValueError("out-dir must be a unique <UTC>-<route>-<run_id> directory under rnx11-runs")
    if path.exists() and any(path.iterdir()):
        raise ValueError("out-dir already contains evidence; reuse is forbidden")
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_secret_env(path: str) -> dict[str, str]:
    values = dict(os.environ)
    env_path = Path(path)
    if not env_path.is_file():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        line = re.sub(r"^export\s+", "", line)
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        values.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    return values


def route_settings(route: str) -> dict[str, str]:
    env = load_secret_env(SECRET_ENV)
    if route == ROUTE_A1:
        api_key = env.get("SEASIGHT_AGENTARTS_API_KEY_A1_RNX11", "")
        runtime = A1_RUNTIME
    else:
        api_key = env.get("SEASIGHT_AGENTARTS_API_KEY", "")
        runtime = env.get("SEASIGHT_AGENTARTS_RUNTIME_NAME", "")
    return {
        "api_key": api_key,
        "endpoint": env.get("SEASIGHT_AGENTARTS_ENDPOINT", ""),
        "runtime": runtime,
    }


def write_state(payload: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


def safe_error(exc: Exception, api_key: str) -> str:
    text = str(exc)
    if api_key:
        text = text.replace(api_key, "***MASKED***")
    return text[:240]


async def probe_ws(route: str = ROUTE_VPC2) -> str:
    import websockets

    config = route_settings(route)
    api_key, endpoint, runtime = config["api_key"], config["endpoint"], config["runtime"]
    if not (api_key and endpoint and runtime):
        return "NOT_CONFIGURED"
    ws_url = f"wss://{endpoint}/runtimes/{runtime}/ws"
    sid = f"seasight-rnx11-probe-{time.time_ns()}"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "x-hw-agentarts-session-id": sid,
        "X-HW-AgentArts-Claw-User-Id": "user_default",
        "X-HW-AgentGateway-Chat-Id": f"chat-{sid}",
        "Origin": f"https://{endpoint}",
    }
    try:
        try:
            ws = await websockets.connect(
                ws_url, additional_headers=headers, compression=None, open_timeout=25
            )
        except TypeError:
            ws = await websockets.connect(
                ws_url, extra_headers=headers, compression=None, open_timeout=25
            )
        async with ws:
            while True:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=25)
                except TimeoutError:
                    return "FAIL_no_ack"
                frame = json.loads(raw)
                if frame.get("type") == "event" and frame.get("event") == "connection.ack":
                    return "ACK_OK"
        return "FAIL_no_ack"
    except Exception as exc:
        message = safe_error(exc, api_key)
        match = re.search(r"(\d{3})", message)
        return f"FAIL_{match.group(1) if match else '?'} {message}"


def ecs_check() -> dict:
    env = load_secret_env(SECRET_ENV)
    host = env.get("SEASIGHT_RELAY_ECS_HOST") or env.get("SEASIGHT_ECS_HOST", "")
    user = env.get("SEASIGHT_RELAY_ECS_USER", "root")
    password = env.get("SEASIGHT_RELAY_ECS_PASSWORD", "")
    if not (host and password):
        return {"reachable": False, "reason": "ECS host/password not configured"}
    try:
        import paramiko

        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(
            host, username=user, password=password, timeout=15,
            look_for_keys=False, allow_agent=False,
        )
        commands = {
            "backend_health": "curl -s -o /dev/null -w '%{http_code}' -m 8 'http://127.0.0.1:18000/api/v1/health'",
            "mcp_service": "systemctl is-active seasight-mcp 2>/dev/null || true",
            "tunnel_service": "systemctl is-active seasight-mcp-tunnel 2>/dev/null || true",
            "relay_service": "systemctl is-active seasight-model-relay 2>/dev/null || systemctl is-active seasight-relay-tls 2>/dev/null || true",
        }
        results: dict[str, str] = {}
        for name, command in commands.items():
            _stdin, stdout, _stderr = client.exec_command(command, timeout=15)
            results[name] = (stdout.read().decode("utf-8", "replace") or "").strip()
        client.close()
        return {
            "reachable": results.get("backend_health") == "200" or results.get("mcp_service") == "active",
            **results,
        }
    except Exception as exc:
        return {
            "reachable": False,
            "reason": f"{type(exc).__name__}: {safe_error(exc, password)[:160]}",
            "manual": "Start the ECS instance in the cloud console, then rerun acceptance.",
        }


def run_hosted_qa(
    route: str = ROUTE_VPC2,
    run_id: str | None = None,
    out_dir: str | Path | None = None,
    *,
    prepared: bool = False,
) -> dict[str, Any]:
    config = route_settings(route)
    run_id = validate_run_id(run_id or str(uuid.uuid4()))
    if prepared and out_dir:
        run_dir = Path(out_dir).resolve()
    else:
        run_dir = prepare_run_dir(route, run_id, out_dir)
    if not all(config.values()):
        return {
            "route": route, "run_id": run_id, "run_dir": run_dir,
            "frames_path": None, "error": "NOT_CONFIGURED",
        }
    child_env = dict(os.environ)
    child_env.update({
        "SEASIGHT_AGENTARTS_API_KEY": config["api_key"],
        "SEASIGHT_AGENTARTS_ENDPOINT": config["endpoint"],
        "SEASIGHT_AGENTARTS_RUNTIME_NAME": config["runtime"],
    })
    command = [
        sys.executable, str(ROOT / "scripts" / "rnx08_hosted_qa_run.py"),
        "--acceptance-id", "R-NX-11", "--run-id", run_id,
        "--out-dir", str(run_dir), "--max-seconds", "840",
        "--route", route, "--question", question_for_run(run_id),
    ]
    try:
        result = subprocess.run(
            command, env=child_env, capture_output=True, text=True, timeout=960,
            encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        (run_dir / "runner-timeout.json").write_text(json.dumps({
            "acceptance_id": "R-NX-11", "run_id": run_id, "route": route,
            "stage": "runner_timeout", "recorded_at": datetime.now(timezone.utc).isoformat(),
        }, indent=2), encoding="utf-8")
        return {
            "route": route, "run_id": run_id, "run_dir": run_dir,
            "frames_path": None, "error": "runner_timeout",
        }
    frames_path = run_dir / "hosted-ws-run-frames.json"
    document = json.loads(frames_path.read_text(encoding="utf-8")) if frames_path.is_file() else {}
    return {
        "route": route,
        "run_id": run_id,
        "run_dir": run_dir,
        "frames_path": frames_path if frames_path.is_file() else None,
        "runtime": config["runtime"],
        "exit_code": result.returncode,
        "runner_verdict": document.get("verdict"),
        "runner_stage": document.get("stage"),
        "runner_tail": ((result.stdout or "") + (result.stderr or ""))[-1500:],
    }


def parse_timestamp(value: Any) -> datetime | None:
    if value is None:
        return None
    try:
        if isinstance(value, (int, float)) or str(value).replace(".", "", 1).isdigit():
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        text = str(value).strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _run_window(frames: list[dict[str, Any]]) -> dict[str, str] | None:
    stamps = [parsed for frame in frames if (parsed := parse_timestamp(frame.get("timestamp")))]
    if not stamps:
        return None
    return {"start": min(stamps).isoformat(), "end": max(stamps).isoformat()}


def _event_payload(frame: dict[str, Any]) -> dict[str, Any]:
    body = frame.get("body")
    if isinstance(body, dict) and isinstance(body.get("delta"), dict):
        return body["delta"]
    payload = frame.get("payload")
    return payload if isinstance(payload, dict) else {}


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    return json.dumps(value, ensure_ascii=False, default=str)


def _find_as_of(value: Any) -> str:
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower() in {"as_of", "asof"}:
                return str(item)
            found = _find_as_of(item)
            if found:
                return found
    elif isinstance(value, list):
        for item in value:
            found = _find_as_of(item)
            if found:
                return found
    elif isinstance(value, str):
        match = re.search(r'["\']?as_of["\']?\s*[:=]\s*["\']?([0-9]{4}-[0-9]{2}-[0-9]{2})', value, re.I)
        if match:
            return match.group(1)
    return ""


def _successful_result(text: str) -> bool:
    stripped = text.strip()
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        parsed = None
    if parsed is not None:
        stack = [parsed]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                if item.get("success") is True or item.get("ok") is True:
                    return True
                if item.get("code") in (0, "0", 200, "200"):
                    return True
                if str(item.get("status", "")).lower() in {"ok", "success", "completed"}:
                    return True
                if item.get("http_status") in (200, "200"):
                    return True
                stack.extend(item.values())
            elif isinstance(item, list):
                stack.extend(item)
        return False
    return bool(
        re.search(r"\bsuccess\s*[:=]\s*True\b", stripped, re.I)
        or re.search(r'["\']code["\']\s*:\s*0\b', stripped)
        or re.search(r"\bHTTP(?:/\d(?:\.\d)?)?\s+200\b", stripped, re.I)
    )


def _rebuild_answer(frames: list[dict[str, Any]]) -> str:
    deltas: list[str] = []
    finals: list[str] = []
    for frame in frames:
        if not frame.get("response_kind"):
            continue
        body = frame.get("body") or {}
        if not isinstance(body, dict):
            continue
        if frame.get("is_final"):
            result = body.get("result") or {}
            if isinstance(result, dict):
                finals.append(str(result.get("content") or ""))
        else:
            delta = body.get("delta")
            if isinstance(delta, str):
                deltas.append(delta)
            elif isinstance(delta, dict):
                deltas.append(str(delta.get("content") or ""))
    return "".join(finals) if any(finals) else "".join(deltas)


def _result_payload(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def _has_evidence_gap(value: Any) -> bool:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return bool(re.search(r"no (?:results|matches)|0 (?:results|hits)|证据不足|未收录", value, re.I))
    if isinstance(value, dict):
        for key in ("results", "items", "hits"):
            if key in value and isinstance(value[key], list) and not value[key]:
                return True
        if value.get("total") in (0, "0"):
            return True
        if value.get("as_of_notice") and not any(
            isinstance(value.get(key), list) and value[key] for key in ("results", "items", "hits")
        ):
            return True
        return any(_has_evidence_gap(item) for item in value.values())
    if isinstance(value, list):
        if not value:
            return True
        return any(_has_evidence_gap(item) for item in value)
    return False


def analyze_frames(frames_path: Path, expected_ids: dict[str, str] | None = None) -> dict[str, Any]:
    document = json.loads(frames_path.read_text(encoding="utf-8"))
    frames = document.get("frames") or []
    answer_path = frames_path.parent / "hosted-ws-answer.txt"
    answer = answer_path.read_text(encoding="utf-8") if answer_path.is_file() else ""
    if not answer.strip():
        answer = _rebuild_answer(frames)

    tool_calls: dict[str, dict[str, Any]] = {}
    skill_events: list[str] = []
    for frame in frames:
        payload = _event_payload(frame)
        event_type = str(payload.get("event_type") or "")
        timestamp = frame.get("timestamp")
        call_id = str(payload.get("tool_call_id") or payload.get("id") or "")
        if event_type in {"chat.tool_call", "chat.tool_update"} and call_id:
            entry = tool_calls.setdefault(call_id, {
                "tool_name": "", "arguments": None, "timestamps": [], "results": [],
            })
            entry["tool_name"] = str(payload.get("tool_name") or entry["tool_name"])
            if payload.get("arguments") is not None:
                entry["arguments"] = _result_payload(payload.get("arguments"))
            entry["timestamps"].append(timestamp)
        elif event_type == "chat.tool_result" and call_id:
            entry = tool_calls.setdefault(call_id, {
                "tool_name": str(payload.get("tool_name") or "?"),
                "arguments": None, "timestamps": [], "results": [],
            })
            if not entry["tool_name"] or entry["tool_name"] == "?":
                entry["tool_name"] = str(payload.get("tool_name") or "?")
            entry["results"].append({
                "timestamp": timestamp,
                "text": _text(payload.get("result")),
                "payload": _result_payload(payload.get("result")),
            })
        elif event_type and "skill" in event_type.lower() and any(
            marker in event_type.lower() for marker in ("start", "load", "call", "complete", "finish")
        ):
            skill_events.append(event_type)

    skill_tools = [
        call for call in tool_calls.values()
        if str(call.get("tool_name", "")).lower() in SKILL_TOOL_NAMES
        and any(result.get("text", "").strip() for result in call.get("results") or [])
    ]
    c1 = bool(skill_events) or bool(skill_tools)

    ks_success: list[dict[str, Any]] = []
    for call_id, call in tool_calls.items():
        if call.get("tool_name") != "knowledge_search":
            continue
        arguments = call.get("arguments")
        if _find_as_of(arguments) != EXPECTED_AS_OF:
            continue
        if not isinstance(arguments, dict) or arguments.get("run_id") != document.get("run_id"):
            continue
        for result in call.get("results") or []:
            if _successful_result(result.get("text", "")):
                ks_success.append({
                    "tool_call_id": call_id,
                    "timestamp": result.get("timestamp"),
                    "snippet": result.get("text", "")[:300],
                    "payload": result.get("payload"),
                })
    c2 = bool(ks_success)

    structured_citations = re.findall(r"【([^｜|]+)｜([^｜|]+)｜([^】]+)】", answer)
    citations = sorted({int(value) for value in re.findall(r"\[c:(\d+)\]", answer)})
    strong_refusal = any(marker in answer for marker in REFUSAL_MARKERS)
    refusal = strong_refusal or (not structured_citations and not citations and "not_evaluated" in answer)
    positive_answer = bool(structured_citations or citations) and not strong_refusal
    honest_refusal = refusal and not structured_citations and not citations and bool(answer.strip())
    c3 = positive_answer or honest_refusal

    evidence_text = "\n".join(_text(item.get("payload")) for item in ks_success)
    derive_hits: list[str] = []
    citation_checks: list[dict[str, Any]] = []
    if positive_answer:
        for asset_id, version, locator in structured_citations:
            parts = [part.strip() for part in (asset_id, version, locator)]
            matched = all(part and part in evidence_text for part in parts)
            citation_checks.append({"asset_id": parts[0], "version": parts[1], "locator": parts[2], "matched": matched})
        for piece in re.findall(r"[\u4e00-\u9fffA-Za-z0-9_\-/%.]{14,}", evidence_text):
            if piece in answer:
                derive_hits.append(piece[:60])
                break
        structured_ok = not citation_checks or all(item["matched"] for item in citation_checks)
        c4 = structured_ok and bool(derive_hits)
    else:
        c4 = honest_refusal and c2 and any(_has_evidence_gap(item.get("payload")) for item in ks_success)

    expected_ids = expected_ids or {}
    identity_fields = ("run_id", "session_id", "chat_id")
    identity_valid = all(document.get(key) for key in identity_fields) and all(
        not expected_ids.get(key) or document.get(key) == expected_ids[key]
        for key in identity_fields
    ) and document.get("acceptance_id") == "R-NX-11" and document.get("verdict") == "completed"
    if expected_ids.get("route"):
        identity_valid = identity_valid and document.get("route") == expected_ids["route"]
    observed_ids = {
        "run_id": str(document.get("run_id") or ""),
        "session_id": str(document.get("session_id") or ""),
        "chat_id": str(document.get("chat_id") or ""),
        "route": str(document.get("route") or ""),
        "runtime_name": str(document.get("runtime_name") or ""),
        "request_ids": [str(value) for value in document.get("request_ids") or []],
        "tool_call_ids": list(tool_calls),
    }
    window = _run_window(frames)
    if not window and document.get("started_at") and document.get("ended_at"):
        window = {"start": document["started_at"], "end": document["ended_at"]}
    return {
        "identity_valid": identity_valid,
        "observed_ids": observed_ids,
        "c1_skill_events": c1,
        "c1_detail": {"skill_event_types": skill_events, "skill_tools": [call.get("tool_name") for call in skill_tools]},
        "c2_mcp_200": c2,
        "c2_detail": {"knowledge_search_calls": len(tool_calls), "as_of": EXPECTED_AS_OF, "success_results": [
            {key: value for key, value in item.items() if key != "payload"} for item in ks_success[:3]
        ]},
        "c3_citation_or_refusal": c3,
        "c3_detail": {
            "citations": citations, "structured_citations": structured_citations,
            "refusal_detected": refusal, "answer_chars": len(answer),
        },
        "c4_derives_from_mcp": c4,
        "c4_detail": {"derive_hits": derive_hits[:5], "citation_checks": citation_checks, "refusal_basis": honest_refusal},
        "tool_call_count": len(tool_calls),
        "frame_count": len(frames),
        "run_verdict": document.get("verdict"),
        "window": window,
    }


def _nginx_time(line: str) -> datetime | None:
    match = re.search(r"\[(\d{2}/[A-Za-z]{3}/\d{4}:\d{2}:\d{2}:\d{2})", line)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%d/%b/%Y:%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _journal_time(line: str) -> datetime | None:
    match = re.search(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?", line[:80])
    return parse_timestamp(match.group(0)) if match else None


def match_server_logs(
    window: dict[str, str] | None,
    expected_ids: dict[str, Any],
    journal_lines: list[str],
    nginx_lines: list[str],
) -> dict[str, Any]:
    if not window:
        return {"c5": False, "reason": "no frame time window", "matched_lines": []}
    start = parse_timestamp(window["start"])
    end = parse_timestamp(window["end"])
    if start is None or end is None:
        return {"c5": False, "reason": "invalid frame time window", "matched_lines": []}
    identifiers = {
        str(expected_ids.get(key) or "")
        for key in ("run_id", "session_id", "chat_id")
    }
    identifiers.update(str(value) for value in expected_ids.get("request_ids") or [])
    identifiers.update(str(value) for value in expected_ids.get("tool_call_ids") or [])
    identifiers.discard("")
    matched: list[str] = []
    for line in journal_lines:
        stamp = _journal_time(line)
        in_window = stamp is not None and start - timedelta(seconds=10) <= stamp <= end + timedelta(seconds=10)
        if in_window and any(identifier in line for identifier in identifiers):
            matched.append(line[:1000])
    for line in nginx_lines:
        stamp = _nginx_time(line)
        in_window = stamp is not None and start - timedelta(seconds=10) <= stamp <= end + timedelta(seconds=10)
        if in_window and any(identifier in line for identifier in identifiers):
            matched.append(line[:1000])
    return {"c5": bool(matched), "matched_lines": matched[:20], "window": window}


def _trace_matches_run(trace_document: dict[str, Any], expected_ids: dict[str, Any], window: dict[str, str]) -> dict[str, Any]:
    envelope = trace_document.get("trace") or {}
    trace = envelope.get("data") if isinstance(envelope, dict) else None
    if not isinstance(trace, dict):
        trace = envelope
    expected_run = str(expected_ids.get("run_id") or "")
    created = parse_timestamp(trace.get("created_at"))
    start = parse_timestamp(window.get("start", ""))
    end = parse_timestamp(window.get("end", ""))
    matched = bool(
        expected_run and trace.get("run_id") == expected_run
        and trace.get("kind") == "search" and trace.get("status") == "completed"
        and trace.get("chain_hash") and isinstance(trace.get("steps"), list) and trace.get("steps")
        and created and start and end and start - timedelta(seconds=10) <= created <= end + timedelta(seconds=10)
    )
    return {
        "c5_trace": matched,
        "trace_run_id": trace.get("run_id"),
        "trace_kind": trace.get("kind"),
        "trace_status": trace.get("status"),
        "trace_created_at": trace.get("created_at"),
    }


def correlate_server_logs(window: dict[str, str] | None, expected_ids: dict[str, Any]) -> dict[str, Any]:
    if not window:
        return {"c5": False, "reason": "no frame time window", "journal_lines": [], "nginx_lines": []}
    env = load_secret_env(SECRET_ENV)
    host = env.get("SEASIGHT_RELAY_ECS_HOST") or env.get("SEASIGHT_ECS_HOST", "")
    user = env.get("SEASIGHT_RELAY_ECS_USER", "root")
    password = env.get("SEASIGHT_RELAY_ECS_PASSWORD", "")
    if not (host and password):
        return {"c5": False, "reason": "ECS credentials not configured", "journal_lines": [], "nginx_lines": []}
    start = parse_timestamp(window["start"])
    end = parse_timestamp(window["end"])
    if start is None or end is None:
        return {"c5": False, "reason": "invalid frame time window", "journal_lines": [], "nginx_lines": []}
    since = (start - timedelta(seconds=30)).strftime("%Y-%m-%d %H:%M:%S")
    until = (end + timedelta(seconds=30)).strftime("%Y-%m-%d %H:%M:%S")
    trace_document: dict[str, Any] = {"http_status": 0, "error": "not collected"}
    try:
        import paramiko

        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(
            host, username=user, password=password, timeout=15,
            look_for_keys=False, allow_agent=False,
        )
        journal_cmd = f"journalctl -u seasight-mcp --since '{since}' --until '{until}' --utc --no-pager 2>/dev/null | tail -200"
        nginx_cmd = "grep -i mcp /var/log/nginx/access.log 2>/dev/null | tail -2000 || true"
        _stdin, journal_out, _stderr = client.exec_command(journal_cmd, timeout=20)
        journal = journal_out.read().decode("utf-8", "replace").splitlines()
        _stdin, nginx_out, _stderr = client.exec_command(nginx_cmd, timeout=20)
        nginx = nginx_out.read().decode("utf-8", "replace").splitlines()
        run_id = str(expected_ids.get("run_id") or "")
        if RUN_ID_RE.fullmatch(run_id) and ".." not in run_id:
            script = (ROOT / "scripts" / "rnx11_fetch_run_trace_remote.py").read_text(encoding="utf-8")
            _stdin, trace_out, _stderr = client.exec_command(
                f"python3 -c {shlex.quote(script)} {shlex.quote(run_id)}", timeout=45
            )
            raw_trace = trace_out.read().decode("utf-8", "replace").strip()
            try:
                trace_document = json.loads(raw_trace)
            except json.JSONDecodeError:
                trace_document = {"http_status": 0, "error": f"invalid trace response ({type(trace_out).__name__})"}
        client.close()
        result = match_server_logs(window, expected_ids, journal, nginx)
        trace_result = _trace_matches_run(trace_document, expected_ids, window)
        return {
            **result,
            "c5": bool(result["c5"] or trace_result["c5_trace"]),
            "c5_source": "backend_run_trace" if trace_result["c5_trace"] else "platform_log" if result["c5"] else "none",
            "trace": trace_document,
            "trace_check": trace_result,
            "journal_lines": journal[-200:],
            "nginx_lines": nginx[-200:],
        }
    except Exception as exc:
        return {
            "c5": False, "reason": f"SSH/log collection failed: {type(exc).__name__}: {safe_error(exc, password)[:120]}",
            "journal_lines": [], "nginx_lines": [], "trace": trace_document,
        }


def _contains_secret(value: Any) -> bool:
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower() in SECRET_KEY_NAMES and item not in (None, "", [], {}):
                return True
            if _contains_secret(item):
                return True
    elif isinstance(value, list):
        return any(_contains_secret(item) for item in value)
    return False


def write_config_export(run_dir: Path, snapshot: dict[str, Any], route: str, run_id: str, started_at: str) -> dict[str, Any]:
    if not isinstance(snapshot, dict):
        raise ValueError("config snapshot must be a JSON object")
    if _contains_secret(snapshot):
        raise ValueError("config snapshot contains secret fields")
    projected = {field: snapshot.get(field) for field in CONFIG_FIELDS}
    projected.update({"source": snapshot.get("source") or "operator_console_export", "route": route, "run_id": run_id})
    missing = [field for field in CONFIG_FIELDS if projected.get(field) in (None, "", [], {})]
    if missing:
        raise ValueError(f"config snapshot missing fields: {', '.join(missing)}")
    if projected.get("route") != route or projected.get("network_mode") != "VPC" or not projected.get("mcp_bound"):
        raise ValueError("config route/network/MCP binding does not satisfy R-NX-11")
    captured = parse_timestamp(projected.get("captured_at"))
    started = parse_timestamp(started_at)
    if not captured or not started or abs((captured - started).total_seconds()) > 900:
        raise ValueError("config captured_at is not from the same acceptance window")
    if projected.get("skill_count") != len(projected.get("skills") or []):
        raise ValueError("config skill_count does not match skills")
    if "policy-evidence-qa" not in (projected.get("skills") or []):
        raise ValueError("required Skill is absent from config snapshot")
    if not projected.get("mcp_assets") or not projected.get("agent_id") or not projected.get("version"):
        raise ValueError("config agent/MCP/version identity is incomplete")
    path = run_dir / "config-export.json"
    path.write_text(json.dumps(projected, ensure_ascii=False, indent=2), encoding="utf-8")
    return projected


def archive_screenshots(run_dir: Path, source_manifest: str | Path | None, run_id: str, started_at: str) -> dict[str, Any]:
    if not source_manifest:
        return {"ok": False, "reason": "screenshot manifest not supplied"}
    source_path = Path(source_manifest).resolve()
    source = json.loads(source_path.read_text(encoding="utf-8"))
    if source.get("run_id") != run_id:
        return {"ok": False, "reason": "screenshot manifest run_id mismatch"}
    files = source.get("files")
    if not isinstance(files, list) or not files:
        return {"ok": False, "reason": "screenshot manifest has no files"}
    start = parse_timestamp(started_at)
    captured_limit = datetime.now(timezone.utc)
    screenshot_dir = run_dir / "screenshots"
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    archived: list[dict[str, Any]] = []
    for index, item in enumerate(files):
        if not isinstance(item, dict) or not item.get("path") or not item.get("captured_at"):
            return {"ok": False, "reason": "screenshot entry lacks path/captured_at"}
        image = (source_path.parent / item["path"]).resolve()
        if not image.is_relative_to(source_path.parent) or not image.is_file():
            return {"ok": False, "reason": "screenshot source path is invalid"}
        if image.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            return {"ok": False, "reason": "screenshot is not a supported image"}
        captured = parse_timestamp(item["captured_at"])
        if not start or not captured or captured < start - timedelta(seconds=5) or captured > captured_limit:
            return {"ok": False, "reason": "screenshot captured_at is outside this run"}
        relative = f"{index:02d}-{image.name}"
        target = screenshot_dir / relative
        shutil.copyfile(image, target)
        archived.append({
            "path": relative, "captured_at": captured.isoformat(),
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        })
    manifest = {"run_id": run_id, "files": archived}
    (screenshot_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "files": len(archived)}


def verify_hash_manifest(run_dir: Path) -> dict[str, Any]:
    manifest = run_dir / "SHA256SUMS.txt"
    try:
        rows = manifest.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        return {"ok": False, "reason": f"hash manifest unreadable: {type(exc).__name__}"}
    listed: set[str] = set()
    for row in rows:
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", row)
        if not match or match.group(2) == "SHA256SUMS.txt":
            return {"ok": False, "reason": "hash manifest has an invalid row"}
        relative = match.group(2)
        if relative in listed:
            return {"ok": False, "reason": "hash manifest has duplicate paths"}
        listed.add(relative)
        path = (run_dir / relative).resolve()
        if not path.is_relative_to(run_dir.resolve()) or not path.is_file():
            return {"ok": False, "reason": "hash manifest path is invalid"}
        if hashlib.sha256(path.read_bytes()).hexdigest() != match.group(1):
            return {"ok": False, "reason": f"hash mismatch: {relative}"}
    actual = {
        path.relative_to(run_dir).as_posix()
        for path in run_dir.rglob("*")
        if path.is_file() and path != manifest and not path.name.startswith("R-NX-11_COMPLETED_")
        and not path.name.startswith("R-NX-11_ATTEMPTED_")
    }
    if actual != listed:
        return {"ok": False, "reason": "hash manifest does not cover every archived file"}
    return {"ok": True, "files": len(listed)}


def write_hash_manifest(run_dir: Path) -> Path:
    manifest = run_dir / "SHA256SUMS.txt"
    rows = []
    for path in sorted(run_dir.rglob("*")):
        if path.is_file() and path != manifest:
            rows.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.relative_to(run_dir).as_posix()}")
    manifest.write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")
    return manifest


def evidence_complete(run_dir: Path, expected_ids: dict[str, Any]) -> dict[str, Any]:
    required = [
        "hosted-ws-run-frames.json", "hosted-ws-answer.txt", "rnx11-criteria-analysis.json",
        "server-logs.txt", "backend-run-trace.json", "config-export.json",
        "screenshots/manifest.json", "SHA256SUMS.txt",
    ]
    missing = [name for name in required if not (run_dir / name).is_file()]
    if missing:
        return {"c6": False, "missing": missing}
    try:
        config = json.loads((run_dir / "config-export.json").read_text(encoding="utf-8"))
        screenshot_manifest = json.loads((run_dir / "screenshots/manifest.json").read_text(encoding="utf-8"))
        document = json.loads((run_dir / "hosted-ws-run-frames.json").read_text(encoding="utf-8"))
        trace = json.loads((run_dir / "backend-run-trace.json").read_text(encoding="utf-8"))
        analysis = json.loads((run_dir / "rnx11-criteria-analysis.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"c6": False, "reason": f"invalid evidence JSON: {type(exc).__name__}"}
    if not all(isinstance(value, dict) for value in (
        config, screenshot_manifest, document, trace, analysis,
    )):
        return {"c6": False, "reason": "evidence JSON roots must be objects"}
    started = parse_timestamp(document.get("started_at", ""))
    if _contains_secret(config):
        return {"c6": False, "reason": "config export contains a non-empty secret field"}
    missing_config = [field for field in CONFIG_FIELDS if config.get(field) in (None, "", [], {})]
    if missing_config:
        return {"c6": False, "reason": f"config export missing fields: {missing_config}"}
    for field in ("runtime_name", "run_id", "route"):
        if config.get(field) != document.get(field):
            return {"c6": False, "reason": f"config {field} does not match run"}
    for field in ("agent_id", "version", "runtime_id"):
        if expected_ids.get(field) and config.get(field) != expected_ids[field]:
            return {"c6": False, "reason": f"config {field} does not match expected identity"}
    if config.get("network_mode") != "VPC" or not config.get("mcp_bound") or config.get("skill_count") != len(config.get("skills") or []):
        return {"c6": False, "reason": "config network/Skill/MCP binding is incomplete"}
    if "policy-evidence-qa" not in (config.get("skills") or []):
        return {"c6": False, "reason": "required Skill is missing from config export"}
    captured = parse_timestamp(config.get("captured_at"))
    if not started or not captured or abs((captured - started).total_seconds()) > 900:
        return {"c6": False, "reason": "config captured_at is outside the acceptance window"}
    files = screenshot_manifest.get("files") if isinstance(screenshot_manifest, dict) else None
    if screenshot_manifest.get("run_id") != document.get("run_id") or not isinstance(files, list) or not files:
        return {"c6": False, "reason": "screenshot manifest identity/files invalid"}
    checked_at = datetime.now(timezone.utc)
    screenshots_root = (run_dir / "screenshots").resolve()
    for item in files:
        if not isinstance(item, dict) or not item.get("path") or not item.get("sha256") or not item.get("captured_at"):
            return {"c6": False, "reason": "screenshot manifest entry lacks path/sha256/captured_at"}
        screenshot = (run_dir / "screenshots" / item["path"]).resolve()
        captured = parse_timestamp(item["captured_at"])
        if not screenshot.is_relative_to(screenshots_root) or not screenshot.is_file():
            return {"c6": False, "reason": "screenshot path escapes archive or file is missing"}
        if hashlib.sha256(screenshot.read_bytes()).hexdigest() != item["sha256"]:
            return {"c6": False, "reason": "screenshot hash mismatch"}
        if not started or not captured or captured < started - timedelta(seconds=5) or captured > checked_at:
            return {"c6": False, "reason": "screenshot captured_at is invalid for this run"}
    if document.get("acceptance_id") != "R-NX-11" or document.get("verdict") != "completed":
        return {"c6": False, "reason": "runner did not complete this same trace"}
    if any(
        expected_ids.get(key) and document.get(key) != expected_ids[key]
        for key in ("run_id", "session_id", "chat_id", "route")
    ):
        return {"c6": False, "reason": "evidence identity mismatch"}
    trace_ids = dict(expected_ids)
    trace_ids.setdefault("run_id", document.get("run_id"))
    trace_check = _trace_matches_run(trace, trace_ids, analysis.get("criteria", {}).get("window") or {})
    if not trace_check["c5_trace"] or not analysis.get("correlation", {}).get("c5"):
        return {"c6": False, "reason": "exact backend RunTrace correlation is missing"}
    hashes = verify_hash_manifest(run_dir)
    if not hashes["ok"]:
        return {"c6": False, "reason": hashes["reason"]}
    return {"c6": True, "missing": [], "hash_files": hashes["files"]}


def all_criteria_pass(criteria: dict[str, Any], correlation: dict[str, Any], archive: dict[str, Any]) -> bool:
    return all([
        criteria.get("identity_valid"), criteria.get("c1_skill_events"),
        criteria.get("c2_mcp_200"), criteria.get("c3_citation_or_refusal"),
        criteria.get("c4_derives_from_mcp"), correlation.get("c5"), archive.get("c6"),
    ])


def register(
    criteria: dict[str, Any], correlation: dict[str, Any], archive: dict[str, Any],
    frames_path: Path | None, route: str, run_dir: Path, question: str,
) -> Path:
    stamp = datetime.now(timezone(timedelta(hours=8)))
    passed = all_criteria_pass(criteria, correlation, archive)
    verdict = "completed" if passed else "attempted"
    path = run_dir / f"R-NX-11_{verdict.upper()}_{stamp:%Y%m%d-%H%M%S}.yaml"
    manifest_hash = hashlib.sha256((run_dir / "SHA256SUMS.txt").read_bytes()).hexdigest()
    payload = {
        "acceptance": {
            "record_id": "R-NX-11",
            "recorded_at": stamp.isoformat(timespec="seconds"),
            "verdict": verdict,
            "route": route,
            "run_id": criteria.get("observed_ids", {}).get("run_id"),
            "session_id": criteria.get("observed_ids", {}).get("session_id"),
            "chat_id": criteria.get("observed_ids", {}).get("chat_id"),
            "criteria": {
                "identity_valid": criteria.get("identity_valid"),
                "c1_skill_events": criteria.get("c1_skill_events"),
                "c2_mcp_knowledge_search_200": criteria.get("c2_mcp_200"),
                "c3_citation_or_refusal": criteria.get("c3_citation_or_refusal"),
                "c4_answer_derives_from_mcp": criteria.get("c4_derives_from_mcp"),
                "c5_server_log_correlation": correlation.get("c5"),
                "c6_evidence_archived": archive.get("c6"),
            },
            "frames_file": str(frames_path.relative_to(run_dir)) if frames_path else None,
            "question": question,
            "evidence_manifest_sha256": manifest_hash,
            "c6_detail": archive,
            "c5_matched_lines": correlation.get("matched_lines", []),
            "c5_trace_check": correlation.get("trace_check"),
        }
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def finalize_run(
    run_dir: Path,
    route: str,
    run_id: str,
    frames_path: Path | None,
    run: dict[str, Any],
    question: str,
    config_snapshot: str | Path | None = None,
    screenshot_manifest: str | Path | None = None,
) -> int:
    if frames_path:
        criteria = analyze_frames(frames_path, {"run_id": run_id, "route": route})
    else:
        criteria = {
            "identity_valid": False, "c1_skill_events": False, "c2_mcp_200": False,
            "c3_citation_or_refusal": False, "c4_derives_from_mcp": False,
            "observed_ids": {"run_id": run_id, "route": route}, "window": None,
        }
    correlation = correlate_server_logs(criteria.get("window"), criteria.get("observed_ids", {}))
    (run_dir / "server-logs.txt").write_text(
        "\n".join(correlation.get("journal_lines", []) + correlation.get("nginx_lines", [])) + "\n",
        encoding="utf-8",
    )
    (run_dir / "backend-run-trace.json").write_text(
        json.dumps(correlation.get("trace") or {}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    config_error = None
    if config_snapshot:
        try:
            snapshot = json.loads(Path(config_snapshot).read_text(encoding="utf-8"))
            projected = write_config_export(run_dir, snapshot, route, run_id, question_run_started(frames_path))
            criteria.setdefault("observed_ids", {}).update({
                field: projected.get(field) for field in ("agent_id", "version", "runtime_id")
            })
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            config_error = str(exc)
    screenshot_result = {"ok": False, "reason": "not supplied"}
    if screenshot_manifest:
        try:
            screenshot_result = archive_screenshots(run_dir, screenshot_manifest, run_id, question_run_started(frames_path))
        except (OSError, json.JSONDecodeError) as exc:
            screenshot_result = {"ok": False, "reason": f"invalid screenshot source: {type(exc).__name__}"}
    analysis_payload = {
        "criteria": criteria, "correlation": correlation,
        "runner": {key: str(value) if isinstance(value, Path) else value for key, value in run.items() if key != "frames_path"},
        "config_error": config_error, "screenshots": screenshot_result,
    }
    (run_dir / "rnx11-criteria-analysis.json").write_text(
        json.dumps(analysis_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    write_hash_manifest(run_dir)
    archive = evidence_complete(run_dir, criteria.get("observed_ids", {}))
    passed = all_criteria_pass(criteria, correlation, archive)
    yaml_path = register(criteria, correlation, archive, frames_path, route, run_dir, question)
    verdict = "completed" if passed else "attempted"
    write_state({
        "at": now_bj(), "status": "acceptance_done", "verdict": verdict,
        "route": route, "run_id": run_id, "run_dir": str(run_dir), "yaml": str(yaml_path),
    })
    print(f"[{now_bj()}] route={route} run_id={run_id} C1-C6={'PASS' if passed else 'FAIL'}")
    print(f"[{now_bj()}] registered {yaml_path}")
    print(f"RNX11_RESULT={yaml_path}")
    return 0 if passed else 1


def finalize_existing_run(
    out_dir: str | Path,
    config_snapshot: str | Path | None = None,
    screenshot_manifest: str | Path | None = None,
) -> int:
    run_dir = Path(out_dir).resolve()
    runs_root = (EVIDENCE_BASE / "rnx11-runs").resolve()
    if run_dir.parent != runs_root:
        raise ValueError("existing run must be a direct child of rnx11-runs")
    if list(run_dir.glob("R-NX-11_COMPLETED_*.yaml")):
        raise ValueError("completed run cannot be finalized again")
    frames_path = run_dir / "hosted-ws-run-frames.json"
    document = json.loads(frames_path.read_text(encoding="utf-8"))
    run_id = validate_run_id(str(document.get("run_id") or ""))
    route = str(document.get("route") or "")
    if route not in (ROUTE_A1, ROUTE_VPC2) or not re.fullmatch(
        rf"\d{{8}}-\d{{6}}-{re.escape(route)}-{re.escape(run_id)}", run_dir.name
    ):
        raise ValueError("existing run directory identity does not match raw frames")
    run = {"source": "existing_raw_frames", "run_id": run_id, "route": route}
    return finalize_run(
        run_dir, route, run_id, frames_path, run, str(document.get("question") or question_for_run(run_id)),
        config_snapshot=config_snapshot, screenshot_manifest=screenshot_manifest,
    )


async def run_full_once(
    route: str = ROUTE_VPC2,
    run_id: str | None = None,
    out_dir: str | Path | None = None,
    config_snapshot: str | Path | None = None,
    screenshot_manifest: str | Path | None = None,
) -> int:
    run_id = validate_run_id(run_id or str(uuid.uuid4()))
    run_dir = prepare_run_dir(route, run_id, out_dir)
    question = question_for_run(run_id)
    write_state({"at": now_bj(), "status": "running_full", "route": route, "run_id": run_id, "run_dir": str(run_dir)})
    ecs = ecs_check()
    if not ecs.get("reachable"):
        (run_dir / "ecs-check.json").write_text(json.dumps(ecs, ensure_ascii=False, indent=2), encoding="utf-8")
        write_state({"at": now_bj(), "status": "ecs_unreachable_continuing_attempt", "route": route, "run_id": run_id, "run_dir": str(run_dir), "ecs": ecs})
        print(f"[{now_bj()}] ECS unreachable: {ecs.get('reason', 'unknown')}; continuing handshake archive")

    run = run_hosted_qa(route=route, run_id=run_id, out_dir=run_dir, prepared=True)
    return finalize_run(
        run_dir, route, run_id, run.get("frames_path"), run, question,
        config_snapshot=config_snapshot, screenshot_manifest=screenshot_manifest,
    )


def question_run_started(frames_path: Path | None) -> str:
    if not frames_path:
        return datetime.now(timezone.utc).isoformat()
    try:
        document = json.loads(frames_path.read_text(encoding="utf-8"))
        return str(document.get("started_at") or datetime.now(timezone.utc).isoformat())
    except (OSError, json.JSONDecodeError):
        return datetime.now(timezone.utc).isoformat()


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--loop", action="store_true")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--attempt", action="store_true", help="archive one real attempt even when the handshake fails")
    parser.add_argument("--finalize-existing", action="store_true", help="finalize archived raw frames without another WebSocket call")
    parser.add_argument("--route", choices=(ROUTE_A1, ROUTE_VPC2), default=ROUTE_VPC2)
    parser.add_argument("--run-id", default="")
    parser.add_argument("--out-dir", default="")
    parser.add_argument("--config-snapshot", default="")
    parser.add_argument("--screenshot-manifest", default="")
    args = parser.parse_args()
    if args.run_id:
        validate_run_id(args.run_id)
    if args.attempt and not args.once:
        parser.error("--attempt requires --once")
    if args.finalize_existing and not args.out_dir:
        parser.error("--finalize-existing requires --out-dir")
    if args.loop and (args.run_id or args.out_dir):
        parser.error("--loop must allocate a fresh run_id/out-dir for every retry")
    mode = "loop" if args.loop else "once" if args.once else "probe"
    write_state({"at": now_bj(), "mode": mode, "status": "started", "route": args.route, "run_id": args.run_id or None})
    if args.finalize_existing:
        return finalize_existing_run(
            args.out_dir, config_snapshot=args.config_snapshot or None,
            screenshot_manifest=args.screenshot_manifest or None,
        )
    if args.probe or args.attempt:
        if args.probe:
            result = await probe_ws(args.route)
            write_state({"at": now_bj(), "probe": result, "route": args.route})
            print(f"probe: {result[:180]}")
            return 0 if result == "ACK_OK" else 1
        return await run_full_once(
            route=args.route, run_id=args.run_id or None, out_dir=args.out_dir or None,
            config_snapshot=args.config_snapshot or None, screenshot_manifest=args.screenshot_manifest or None,
        )
    while True:
        result = await probe_ws(args.route)
        if result == "NOT_CONFIGURED":
            write_state({"at": now_bj(), "status": "not_configured", "route": args.route})
            print("[not-configured] hosted runtime credentials are incomplete")
            if not args.loop:
                return 2
        elif result == "ACK_OK":
            print(f"[{now_bj()}] ACK on {args.route}; starting C1-C6 acceptance")
            code = await run_full_once(
                route=args.route, run_id=args.run_id or None, out_dir=args.out_dir or None,
                config_snapshot=args.config_snapshot or None, screenshot_manifest=args.screenshot_manifest or None,
            )
            if not args.loop:
                return code
        else:
            write_state({"at": now_bj(), "status": "waiting", "probe": result[:180], "route": args.route})
            print(f"[{now_bj()}] {result[:180]}")
            if not args.loop:
                return 1
        await asyncio.sleep(POLL_INTERVAL_S)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
