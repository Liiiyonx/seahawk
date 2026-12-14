#!/usr/bin/env python3
"""R-NX-11 recovery watcher that delegates to the fail-closed C1—C6 runner.

This script never maps a non-empty model answer to completion. On connection.ack
it invokes rnx11_full_acceptance.py once and records only that runner's explicit
R-NX-11_COMPLETED/ATTEMPTED result.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "artifacts" / "demo-video-track3" / "rnx11_auto_acceptance_state.json"
EVIDENCE_DIR = ROOT / "artifacts" / "nexent-platform-acceptance"
SECRET_ENV = "D:/VeriCall_data/secrets/seasight_agentarts.env"
POLL_INTERVAL_S = 300


def now_bj() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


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


def write_state(payload: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


async def probe_ws() -> str:
    import websockets

    env = load_secret_env(SECRET_ENV)
    api_key = env.get("SEASIGHT_AGENTARTS_API_KEY", "")
    endpoint = env.get("SEASIGHT_AGENTARTS_ENDPOINT", "")
    runtime = env.get("SEASIGHT_AGENTARTS_RUNTIME_NAME", "")
    if not (api_key and endpoint and runtime):
        return "NOT_CONFIGURED"
    ws_url = f"wss://{endpoint}/runtimes/{runtime}/ws"
    sid = f"seasight-rnx11-auto-{time.time_ns()}"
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
        message = str(exc).replace(api_key, "***MASKED***")[:180]
        return f"FAIL_{type(exc).__name__} {message}"


def run_full_acceptance() -> tuple[int, str, Path | None]:
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "rnx11_full_acceptance.py"), "--once"],
        capture_output=True, text=True, timeout=1200, encoding="utf-8", errors="replace",
    )
    output = (result.stdout or "") + (result.stderr or "")
    match = re.search(r"^RNX11_RESULT=(.+)$", output, re.M)
    path = Path(match.group(1).strip()) if match else None
    return result.returncode, output[-1500:], path


def read_verdict(path: Path | None) -> str:
    if path is None or not path.is_file():
        return "not_completed"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        manifest_hash = hashlib.sha256((path.parent / "SHA256SUMS.txt").read_bytes()).hexdigest()
    except (OSError, json.JSONDecodeError):
        return "not_completed"
    verdict = payload.get("acceptance", {}).get("verdict")
    bound = payload.get("acceptance", {}).get("evidence_manifest_sha256")
    return "completed" if verdict == "completed" and path.name.startswith("R-NX-11_COMPLETED_") and bound == manifest_hash else "not_completed"


def register_auto_record(verdict: str, authoritative: Path | None, tail: str) -> Path:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone(timedelta(hours=8)))
    path = EVIDENCE_DIR / f"R-NX-11-AUTO-{stamp:%Y%m%d-%H%M}.yaml"
    payload = {
        "registration": "R-NX-11",
        "recorded_at": stamp.isoformat(timespec="seconds"),
        "trigger": "ws_ack_recovery",
        "verdict": verdict,
        "authoritative_record": str(authoritative) if authoritative else None,
        "note": "This watcher does not decide completion; verdict comes from the C1-C6 runner.",
        "runner_tail": tail.splitlines()[-20:],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    write_state({"at": now_bj(), "mode": "once" if args.once else "loop", "status": "started"})
    while True:
        result = await probe_ws()
        state = {"at": now_bj(), "probe": result}
        if result == "NOT_CONFIGURED":
            state.update(status="not_configured")
            write_state(state)
            print("[not-configured] hosted runtime credentials are incomplete")
            if args.once:
                return 2
        elif result == "ACK_OK":
            code, tail, authoritative = run_full_acceptance()
            verdict = read_verdict(authoritative)
            record = register_auto_record(verdict, authoritative, tail)
            state.update(
                status="acceptance_done", verdict=verdict,
                runner_exit_code=code, authoritative_record=str(authoritative) if authoritative else None,
                auto_record=str(record),
            )
            write_state(state)
            print(f"[{state['at']}] verdict={verdict} record={record.name}")
            if args.once:
                return 0 if verdict == "completed" else 1
        else:
            state.update(status="waiting", done=False)
            write_state(state)
            print(f"[{state['at']}] {result[:150]}")
            if args.once:
                return 1
        await asyncio.sleep(POLL_INTERVAL_S)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
