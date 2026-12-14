#!/usr/bin/env python3
"""R-NX-11 background retry: probe hosted WebSocket until ACK or attempt limit.

Credentials are read from SEASIGHT_AGENTARTS_ENV or the three
SEASIGHT_AGENTARTS_* environment variables. The script never writes or prints
credential values.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "artifacts" / "demo-video-track3" / "rnx11_ws_retry_state.json"
DEFAULT_SECRET_ENV = "D:/VeriCall_data/secrets/seasight_agentarts.env"
CONFIG_KEYS = (
    "SEASIGHT_AGENTARTS_API_KEY",
    "SEASIGHT_AGENTARTS_ENDPOINT",
    "SEASIGHT_AGENTARTS_RUNTIME_NAME",
)


def load_config(path: str) -> dict[str, str]:
    values = {key: os.environ.get(key, "") for key in CONFIG_KEYS}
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
        key = key.strip()
        if key in values and not values[key]:
            values[key] = value.strip().strip('"').strip("'")
    return values


def safe_error(exc: Exception, api_key: str) -> str:
    text = str(exc)
    if api_key:
        text = text.replace(api_key, "***MASKED***")
    return text[:240]


async def once(config: dict[str, str]) -> str:
    import websockets

    api_key = config["SEASIGHT_AGENTARTS_API_KEY"]
    endpoint = config["SEASIGHT_AGENTARTS_ENDPOINT"]
    runtime = config["SEASIGHT_AGENTARTS_RUNTIME_NAME"]
    if not (api_key and endpoint and runtime):
        return "NOT_CONFIGURED"
    ws_url = f"wss://{endpoint}/runtimes/{runtime}/ws"
    sid = f"seasight-rnx11-retry-{time.time_ns()}"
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
            async for raw in ws:
                frame = json.loads(raw)
                if frame.get("type") == "event" and frame.get("event") == "connection.ack":
                    return "ACK_OK"
        return "FAIL_no_ack"
    except Exception as exc:
        match = re.search(r"(\d{3})", safe_error(exc, api_key))
        return f"FAIL_{match.group(1) if match else '?'} {safe_error(exc, api_key)}"


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secret-env", default=os.environ.get("SEASIGHT_AGENTARTS_ENV", DEFAULT_SECRET_ENV))
    parser.add_argument("--attempts", type=int, default=48)
    parser.add_argument("--interval", type=float, default=600)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if args.attempts < 1 or args.interval < 0:
        parser.error("--attempts must be positive and --interval must be non-negative")

    config = load_config(args.secret_env)
    limit = 1 if args.once else args.attempts
    for attempt in range(1, limit + 1):
        result = await once(config)
        state = {
            "attempt": attempt,
            "at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "result": result,
            "done": result == "ACK_OK",
        }
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(state, ensure_ascii=False), flush=True)
        if result == "NOT_CONFIGURED":
            print("Missing hosted runtime configuration; no credential values printed.", flush=True)
            return 2
        if state["done"]:
            print("SUCCESS — stop loop", flush=True)
            return 0
        if attempt < limit:
            await asyncio.sleep(args.interval)
    print(f"{limit} attempts exhausted", flush=True)
    return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
