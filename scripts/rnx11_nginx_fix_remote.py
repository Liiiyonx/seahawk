"""远端执行 v2:nginx(map 注入 MCP token + relay 上游)+ relay systemd + 隧道验证。

架构对齐 R-NX-10:nginx :8080 TLS 双路径,/v1/→relay:18080,/mcp→MCP 容器 8100
(无 Authorization 时 nginx 注入 MCP token)。
"""
import json
import sys

from rnx11_full_acceptance import SECRET_ENV, load_secret_env
import subprocess
import time
from pathlib import Path

env = load_secret_env(SECRET_ENV)
required = ("SEASIGHT_MCP_SERVER_TOKEN", "SEASIGHT_RELAY_TOKEN", "SEASIGHT_UPSTREAM_API_KEY")
missing = [name for name in required if not env.get(name)]
if missing:
    print("missing required relay configuration")
    sys.exit(2)
MCP_TOKEN = env["SEASIGHT_MCP_SERVER_TOKEN"]
RELAY_TOKEN = env["SEASIGHT_RELAY_TOKEN"]
UPSTREAM_KEY = env["SEASIGHT_UPSTREAM_API_KEY"]

NGINX = (
    "map $http_authorization $mcp_auth {\n"
    '    default       "Bearer ' + MCP_TOKEN + '";\n'
    '    "~^Bearer"    $http_authorization;\n'
    "}\n"
    "server {\n"
    "    listen 8080 ssl;\n"
    "    ssl_certificate     /etc/seasight-tls/server.crt;\n"
    "    ssl_certificate_key /etc/seasight-tls/server.key;\n"
    "    location /v1/ { proxy_pass http://127.0.0.1:18080; proxy_read_timeout 600s; }\n"
    '    location /mcp { proxy_pass http://127.0.0.1:8100/mcp; proxy_http_version 1.1; proxy_read_timeout 300s; proxy_set_header Authorization $mcp_auth; }\n'
    "}\n"
)

Path("/etc/nginx/sites-available/seasight-mcp").write_text(NGINX)
t = subprocess.run(["nginx", "-t"], capture_output=True, text=True)
print("nginx -t:", (t.stdout + t.stderr).strip()[-100:])
subprocess.run(["systemctl", "reload", "nginx"], check=False)

relay_env = (
    "UPSTREAM_BASE=https://api.deepseek.com/v1\n"
    f"UPSTREAM_KEY={UPSTREAM_KEY}\n"
    f"RELAY_TOKEN={RELAY_TOKEN}\n"
    "ALLOW_NO_AUTH=1\n"
)
Path("/etc/seasight-relay.env").write_text(relay_env)
subprocess.run(["chmod", "600", "/etc/seasight-relay.env"], check=False)

relay_unit = (
    "[Unit]\n"
    "Description=seasight model relay 18080\n"
    "After=network-online.target\n"
    "[Service]\n"
    "EnvironmentFile=/etc/seasight-relay.env\n"
    "ExecStart=/usr/bin/python3 /opt/seasight/agentarts-vpc-model-relay.py --port 18080\n"
    "Restart=always\n"
    "RestartSec=5\n"
    "[Install]\n"
    "WantedBy=multi-user.target\n"
)
Path("/etc/systemd/system/seasight-model-relay.service").write_text(relay_unit)
subprocess.run(["systemctl", "daemon-reload"], check=False)
subprocess.run(["systemctl", "enable", "--now", "seasight-model-relay"], check=False)

time.sleep(4)
r = subprocess.run(["curl", "-s", "-m", "10", "-o", "/dev/null", "-w", "%{http_code}",
                    "http://127.0.0.1:18080/v1/models"], capture_output=True, text=True)
print("relay /v1/models:", r.stdout)

url = ""
for _ in range(6):
    r = subprocess.run(
        ["journalctl", "-u", "seasight-mcp-tunnel", "--no-pager", "-n", "80"],
        capture_output=True, text=True, timeout=30,
    )
    for line in r.stdout.splitlines():
        if "trycloudflare.com" in line:
            for token_txt in line.split():
                if token_txt.startswith("https://") and "trycloudflare.com" in token_txt:
                    url = token_txt.strip(",;")
            if url:
                break
    if url:
        break
    time.sleep(4)
print("tunnel url:", url)
r = subprocess.run(["curl", "-sk", "-m", "15", "-X", "POST", "https://127.0.0.1:8080/mcp",
                    "-H", "Content-Type: application/json",
                    "-H", "Accept: application/json, text/event-stream",
                    "-d", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                      "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                                                 "clientInfo": {"name": "probe", "version": "1"}}})],
                   capture_output=True, text=True, timeout=30)
print("nginx->mcp init completed:", r.returncode == 0)
