#!/usr/bin/env python3
"""WS handshake probe with the newly PUT key."""
import asyncio, json, sys, time
sys.stdout.reconfigure(encoding="utf-8")
from rnx11_full_acceptance import SECRET_ENV, load_secret_env

env = load_secret_env(SECRET_ENV)
KEY = env.get("SEASIGHT_AGENTARTS_API_KEY", "")
ENDPOINT = env.get("SEASIGHT_AGENTARTS_ENDPOINT", "")
RUNTIME = "managed-seasight-governance-agent-vpc2"
if not KEY or not ENDPOINT:
    print("missing required AgentArts configuration")
    sys.exit(2)

async def main():
    import websockets, re
    ws_url = f"wss://{ENDPOINT}/runtimes/{RUNTIME}/ws"
    session_id = f"seasight-rnx11-probe-{int(time.time()*1000)}"
    headers = {
        "Authorization": f"Bearer {KEY}",
        "x-hw-agentarts-session-id": session_id,
        "X-HW-AgentArts-Claw-User-Id": "user_default",
        "X-HW-AgentGateway-Chat-Id": f"chat-{session_id}",
        "Origin": f"https://{ENDPOINT}",
    }
    try:
        try:
            ws = await websockets.connect(ws_url, additional_headers=headers, compression=None, open_timeout=25)
        except TypeError:
            ws = await websockets.connect(ws_url, extra_headers=headers, compression=None, open_timeout=25)
    except Exception as exc:
        m = re.search(r"(\d{3})", str(exc))
        print(json.dumps({"result": "HANDSHAKE_FAIL", "http": m.group(1) if m else "?", "detail": str(exc).replace(KEY, "<redacted>")[:130]}, ensure_ascii=False))
        return
    try:
        async def wait_ack():
            async for raw in ws:
                f = json.loads(raw)
                if f.get("type") == "event" and f.get("event") == "connection.ack":
                    return "ACK_OK"
                return "first_frame:" + json.dumps(f, ensure_ascii=False)[:150]
        r = await asyncio.wait_for(wait_ack(), timeout=15)
        await ws.close()
        print(json.dumps({"result": r}, ensure_ascii=False))
    except Exception as exc:
        try: await ws.close()
        except Exception: pass
        print(json.dumps({"result": "ACK_TIMEOUT/ERR", "detail": str(exc).replace(KEY, "<redacted>")[:130]}, ensure_ascii=False))

asyncio.run(main())
