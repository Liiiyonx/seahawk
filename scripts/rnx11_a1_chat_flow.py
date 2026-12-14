#!/usr/bin/env python3
"""a1 runtime: sessions-start → /invocations 完整对话流。"""
import json, sys, time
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

def req(path, method="POST", body=None, timeout=180):
    url = f"https://{ENDPOINT}{path}"
    data = json.dumps(body).encode() if body else None
    r = urllib.request.Request(url, data=data, method=method)
    r.add_header("Authorization", f"Bearer {KEY}")
    r.add_header("Content-Type", "application/json")
    r.add_header("X-HW-AgentArts-Claw-User-Id", "user_default")
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return {"status": resp.status, "body": resp.read().decode().replace(KEY, "<redacted>")[:2000]}
    except urllib.error.HTTPError as e:
        return {"status": e.code, "body": e.read().decode().replace(KEY, "<redacted>")[:600]}
    except Exception as e:
        return {"status": "ERR", "body": str(e).replace(KEY, "<redacted>")[:200]}

# 1) sessions-start
s = req(f"/runtimes/{RUNTIME}/sessions-start", body={"user_id": "user_default", "chat_id": f"chat-{int(time.time()*1000)}"})
print("sessions-start:", json.dumps(s, ensure_ascii=False)[:400])
try:
    sid = json.loads(s["body"])["data"]["session_id"]
except Exception as e:
    print("no session id:", e); sys.exit(1)
print("session_id:", sid)

# 2) invocations 测试消息
t0 = time.time()
r = req(f"/runtimes/{RUNTIME}/invocations", body={
    "session_id": sid,
    "query": "连通性测试:请只回复 pong 两个字母。",
    "user_id": "user_default",
})
print("invocations:", json.dumps({"elapsed": round(time.time()-t0,1), **r}, ensure_ascii=False)[:1500])
