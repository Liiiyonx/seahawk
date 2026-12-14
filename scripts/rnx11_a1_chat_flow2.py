#!/usr/bin/env python3
"""a1: invocations 头/字段变体迭代。"""
import json, sys, time, uuid
sys.stdout.reconfigure(encoding="utf-8")
from rnx11_full_acceptance import SECRET_ENV, load_secret_env

env = load_secret_env(SECRET_ENV)
KEY = env.get("SEASIGHT_AGENTARTS_API_KEY_A1_RNX11", "")
ENDPOINT = env.get("SEASIGHT_AGENTARTS_ENDPOINT", "")
RUNTIME = "agent-arts-rnx10-seasight-a1"
if not KEY or not ENDPOINT:
    print("missing required AgentArts configuration")
    sys.exit(2)
import urllib.request, urllib.error

def req(path, method="POST", body=None, headers=None, timeout=180):
    url = f"https://{ENDPOINT}{path}"
    data = json.dumps(body).encode() if body else None
    r = urllib.request.Request(url, data=data, method=method)
    r.add_header("Authorization", f"Bearer {KEY}")
    r.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        r.add_header(k, v)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return {"status": resp.status, "body": resp.read().decode().replace(KEY, "<redacted>")[:1200]}
    except urllib.error.HTTPError as e:
        return {"status": e.code, "body": e.read().decode().replace(KEY, "<redacted>")[:500]}
    except Exception as e:
        return {"status": "ERR", "body": str(e).replace(KEY, "<redacted>")[:200]}

sid_ret = json.loads(req(f"/runtimes/{RUNTIME}/sessions-start", body={"user_id": "user_default"})["body"])["data"]["session_id"]
print("session:", sid_ret)
chat = f"chat-{uuid.uuid4().hex[:12]}"
H = {
    "x-hw-agentarts-session-id": sid_ret,
    "X-HW-AgentArts-Claw-User-Id": "user_default",
    "X-HW-AgentGateway-Chat-Id": chat,
    "Origin": f"https://{ENDPOINT}",
}
variants = [
    ("headers+session_id", {"session_id": sid_ret, "query": "连通性测试:请只回复 pong", "user_id": "user_default"}),
    ("headers+sessionId", {"sessionId": sid_ret, "query": "连通性测试:请只回复 pong", "user_id": "user_default"}),
    ("headers+chat_id", {"chat_id": chat, "query": "连通性测试:请只回复 pong", "user_id": "user_default"}),
]
for name, body in variants:
    r = req(f"/runtimes/{RUNTIME}/invocations", body=body, headers=H)
    print(json.dumps({"v": name, "elapsed": None, **r}, ensure_ascii=False)[:800])
