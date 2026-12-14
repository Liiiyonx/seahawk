#!/usr/bin/env python3
"""a1 runtime: /invocations HTTP 对话通道形状探测。"""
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

def post(path, body, timeout=90):
    url = f"https://{ENDPOINT}{path}"
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Authorization", f"Bearer {KEY}")
    req.add_header("Content-Type", "application/json")
    req.add_header("X-HW-AgentArts-Claw-User-Id", "user_default")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return {"status": r.status, "body": r.read().decode().replace(KEY, "<redacted>")[:600]}
    except urllib.error.HTTPError as e:
        return {"status": e.code, "body": e.read().decode().replace(KEY, "<redacted>")[:400]}
    except Exception as e:
        return {"status": "ERR", "body": str(e).replace(KEY, "<redacted>")[:200]}

sid = f"seasight-rnx11-{int(time.time()*1000)}"
tests = [
    ("/runtimes/%s/invocations" % RUNTIME, {"query": "测试连通性:请回复 pong", "session_id": "session_default", "user_id": "user_default", "chat_id": f"chat-{sid}"}),
    ("/runtimes/%s/invocations" % RUNTIME, {"input": "测试连通性:请回复 pong", "session_id": "session_default"}),
    ("/runtimes/%s/messages" % RUNTIME, {"query": "测试连通性", "session_id": "session_default"}),
]
for path, body in tests:
    r = post(path, body)
    print(json.dumps({"path": path.split("/")[-1], "req_keys": list(body.keys()), **r}, ensure_ascii=False))
