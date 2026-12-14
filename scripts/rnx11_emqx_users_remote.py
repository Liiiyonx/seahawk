"""远端执行:登录 EMQX Dashboard,创建 backend 所需 MQTT 用户,验证 backend /ready。"""
import json
import sys

from rnx11_full_acceptance import SECRET_ENV, load_secret_env
import time
import urllib.request

BASE = "http://127.0.0.1:18083"


def api(path: str, payload: dict | None = None, token: str | None = None) -> tuple[int, str]:
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


env = load_secret_env(SECRET_ENV)
required = (
    "SEASIGHT_EMQX_ADMIN_USERNAME", "SEASIGHT_EMQX_ADMIN_PASSWORD",
    "SEASIGHT_EMQX_FALLBACK_USERNAME", "SEASIGHT_EMQX_FALLBACK_PASSWORD",
    "SEASIGHT_EMQX_SERVICE_USERNAME", "SEASIGHT_EMQX_SERVICE_PASSWORD",
    "SEASIGHT_EMQX_BACKEND_USERNAME", "SEASIGHT_EMQX_BACKEND_PASSWORD",
)
missing = [name for name in required if not env.get(name)]
if missing:
    print("missing required EMQX configuration")
    sys.exit(2)

token = ""
for user, pwd in (
    (env["SEASIGHT_EMQX_ADMIN_USERNAME"], env["SEASIGHT_EMQX_ADMIN_PASSWORD"]),
    (env["SEASIGHT_EMQX_FALLBACK_USERNAME"], env["SEASIGHT_EMQX_FALLBACK_PASSWORD"]),
):
    code, body = api("/api/v5/login", {"username": user, "password": pwd})
    print("login status:", code)
    if code == 200:
        token = json.loads(body).get("token", "")
        break
if not token:
    print("EMQX login failed")
    sys.exit(1)
print("token configured:", bool(token))

for index, (uid, pwd) in enumerate((
    (env["SEASIGHT_EMQX_SERVICE_USERNAME"], env["SEASIGHT_EMQX_SERVICE_PASSWORD"]),
    (env["SEASIGHT_EMQX_BACKEND_USERNAME"], env["SEASIGHT_EMQX_BACKEND_PASSWORD"]),
), 1):
    c2, b2 = api("/api/v5/users", {
        "user_id": uid, "password": pwd, "is_superuser": True,
    }, token)
    print("create status", index, "->", c2)

import subprocess
for _ in range(6):
    time.sleep(5)
    r = subprocess.run(
        ["docker", "exec", "seasight-prod-backend-1", "python", "-c",
         "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8000/ready',timeout=5).status)"],
        capture_output=True, text=True, timeout=30,
    )
    out = (r.stdout or r.stderr).strip()
    print("backend ready:", out)
    if "200" in out:
        break
