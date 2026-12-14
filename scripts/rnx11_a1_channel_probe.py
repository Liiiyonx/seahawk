#!/usr/bin/env python3
"""a1 runtime: sessions-start HTTP 通道 + WS 握手探测。"""
import asyncio, json, sys, time, re
sys.stdout.reconfigure(encoding="utf-8")
from rnx11_full_acceptance import SECRET_ENV, load_secret_env

env = load_secret_env(SECRET_ENV)
KEY = env.get("SEASIGHT_AGENTARTS_API_KEY_A1_RNX11", "")
ENDPOINT = env.get("SEASIGHT_AGENTARTS_ENDPOINT", "")
RUNTIME = "agent-arts-rnx10-seasight-a1"
if not KEY or not ENDPOINT:
    print("missing required AgentArts configuration")
    sys.exit(2)

async def sessions_start():
    import aiohttp
    url = f"https://{ENDPOINT}/runtimes/{RUNTIME}/sessions-start"
    sid = f"seasight-rnx11-a1-{int(time.time()*1000)}"
    headers = {
        "Authorization": f"Bearer {KEY}",
        "X-HW-AgentArts-Claw-User-Id": "user_default",
        "Content-Type": "application/json",
    }
    body = {"session_id": "session_default", "user_id": "user_default", "chat_id": f"chat-{sid}"}
    async with aiohttp.ClientSession() as s:
        async with s.post(url, headers=headers, json=body, timeout=aiohttp.ClientTimeout(total=60)) as resp:
            t = (await resp.text()).replace(KEY, "<redacted>")
            return {"channel": "sessions-start", "status": resp.status, "body": t[:500]}

async def ws_probe():
    import websockets
    ws_url = f"wss://{ENDPOINT}/runtimes/{RUNTIME}/ws"
    sid = f"seasight-rnx11-a1ws-{int(time.time()*1000)}"
    headers = {
        "Authorization": f"Bearer {KEY}",
        "x-hw-agentarts-session-id": sid,
        "X-HW-AgentArts-Claw-User-Id": "user_default",
        "X-HW-AgentGateway-Chat-Id": f"chat-{sid}",
        "Origin": f"https://{ENDPOINT}",
    }
    try:
        try:
            ws = await websockets.connect(ws_url, additional_headers=headers, compression=None, open_timeout=25)
        except TypeError:
            ws = await websockets.connect(ws_url, extra_headers=headers, compression=None, open_timeout=25)
        async def wait_ack():
            async for raw in ws:
                f = json.loads(raw)
                if f.get("type") == "event" and f.get("event") == "connection.ack":
                    return "ACK_OK"
                return "first:" + json.dumps(f, ensure_ascii=False)[:150]
        r = await asyncio.wait_for(wait_ack(), timeout=20)
        await ws.close()
        return {"channel": "ws", "result": r}
    except Exception as exc:
        m = re.search(r"(\d{3})", str(exc))
        return {"channel": "ws", "result": f"FAIL_{m.group(1) if m else '?'}", "detail": str(exc).replace(KEY, "<redacted>")[:150]}

async def main():
    print(json.dumps(await sessions_start(), ensure_ascii=False))
    print(json.dumps(await ws_probe(), ensure_ascii=False))

asyncio.run(main())
