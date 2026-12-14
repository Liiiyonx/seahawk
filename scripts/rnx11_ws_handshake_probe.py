#!/usr/bin/env python3
"""R-NX-11: WS handshake probe with candidate API keys (ack only, no chat)."""
import asyncio, json, sys, time, uuid
sys.stdout.reconfigure(encoding="utf-8")
from rnx11_full_acceptance import SECRET_ENV, load_secret_env

env = load_secret_env(SECRET_ENV)

ENDPOINT = env.get("SEASIGHT_AGENTARTS_ENDPOINT", "")
RUNTIME = env.get("SEASIGHT_AGENTARTS_RUNTIME_NAME", "")
CANDIDATES = [
    ("legacy", env.get("SEASIGHT_AGENTARTS_API_KEY_LEGACY", "")),
    ("runtime_env", env.get("SEASIGHT_AGENTARTS_API_KEY", "")),
]
if not ENDPOINT or not RUNTIME or not all(key for _, key in CANDIDATES):
    print("missing required AgentArts configuration")
    sys.exit(2)

async def probe(name, key):
    import websockets
    ws_url = f"wss://{ENDPOINT}/runtimes/{RUNTIME}/ws"
    session_id = f"seasight-rnx11-probe-{int(time.time()*1000)}"
    headers = {
        "Authorization": f"Bearer {key}",
        "x-hw-agentarts-session-id": session_id,
        "X-HW-AgentArts-Claw-User-Id": "user_default",
        "X-HW-AgentGateway-Chat-Id": f"chat-{session_id}",
        "Origin": f"https://{ENDPOINT}",
    }
    t0 = time.monotonic()
    try:
        try:
            ws = await websockets.connect(ws_url, additional_headers=headers, compression=None, open_timeout=25)
        except TypeError:
            ws = await websockets.connect(ws_url, extra_headers=headers, compression=None, open_timeout=25)
    except Exception as exc:
        msg = str(exc).replace(key, "<redacted>")
        # 提取 HTTP 状态
        import re
        m = re.search(r"(\d{3})", msg)
        code = m.group(1) if m else "?"
        return name, "HANDSHAKE_FAIL", code, msg[:120], round(time.monotonic()-t0, 1)
    # 等 ack
    try:
        async def wait_ack():
            async for raw in ws:
                f = json.loads(raw)
                if f.get("type") == "event" and f.get("event") == "connection.ack":
                    return True
                if f.get("type") in ("error", "close") or f.get("event") in ("connection.error", "error"):
                    return f"error_frame:{json.dumps(f, ensure_ascii=False)[:150]}"
                return f"first_frame:{json.dumps(f, ensure_ascii=False)[:150]}"
        r = await asyncio.wait_for(wait_ack(), timeout=15)
        await ws.close()
        return name, "ACK_OK" if r is True else "FIRST_FRAME_NOT_ACK", "-", str(r), round(time.monotonic()-t0, 1)
    except Exception as exc:
        try: await ws.close()
        except Exception: pass
        return name, "ACK_TIMEOUT/ERR", "-", str(exc).replace(key, "<redacted>")[:120], round(time.monotonic()-t0, 1)

async def main():
    for name, key in CANDIDATES:
        r = await probe(name, key)
        print(json.dumps({"candidate": r[0], "result": r[1], "http": r[2], "detail": r[3], "elapsed_s": r[4]}, ensure_ascii=False))

asyncio.run(main())
