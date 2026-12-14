#!/usr/bin/env python3
"""WS probe printing the HTTP response body on rejection."""
import asyncio, sys, time, base64, os, json, hashlib
sys.stdout.reconfigure(encoding="utf-8")
from rnx11_full_acceptance import SECRET_ENV, load_secret_env

env = load_secret_env(SECRET_ENV)
KEY = env.get("SEASIGHT_AGENTARTS_API_KEY", "")
ENDPOINT = env.get("SEASIGHT_AGENTARTS_ENDPOINT", "")
RUNTIME = "managed-seasight-governance-agent-vpc2"
if not KEY or not ENDPOINT:
    print("missing required AgentArts configuration")
    sys.exit(2)

def ws_key():
    return base64.b64encode(os.urandom(16)).decode()

async def main():
    import aiohttp
    session_id = f"seasight-rnx11-probe-{int(time.time()*1000)}"
    url = f"https://{ENDPOINT}/runtimes/{RUNTIME}/ws"
    headers = {
        "Upgrade": "websocket", "Connection": "Upgrade",
        "Sec-WebSocket-Key": ws_key(), "Sec-WebSocket-Version": "13",
        "Authorization": f"Bearer {KEY}",
        "x-hw-agentarts-session-id": session_id,
        "X-HW-AgentArts-Claw-User-Id": "user_default",
        "X-HW-AgentGateway-Chat-Id": f"chat-{session_id}",
        "Origin": f"https://{ENDPOINT}",
    }
    async with aiohttp.ClientSession() as s:
        async with s.get(url, headers=headers) as resp:
            body = (await resp.text()).replace(KEY, "<redacted>")
            print(json.dumps({"status": resp.status, "body": body[:600],
                              "resp_headers": {k: v for k, v in resp.headers.items() if k.lower() in ("x-request-id", "server", "www-authenticate", "x-hw-gateway", "content-type")}}, ensure_ascii=False))

asyncio.run(main())
