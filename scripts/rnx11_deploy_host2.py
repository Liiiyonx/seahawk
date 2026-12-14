"""seasight-mcp-host2 部署脚本(ECS 开机后运行)。

阶段化执行,可重复调用(幂等段自动跳过):
  python scripts/rnx11_deploy_host2.py --stage probe    # 环境探测
  python scripts/rnx11_deploy_host2.py --stage init     # apt/git/docker/swap
  python scripts/rnx11_deploy_host2.py --stage repo     # clone仓库+env
  python scripts/rnx11_deploy_host2.py --stage compose  # 生产编排启动
  python scripts/rnx11_deploy_host2.py --stage seed     # 演示库核验
  python scripts/rnx11_deploy_host2.py --stage tls      # 自签证书+nginx+隧道
"""
from __future__ import annotations

import argparse
import os
import json
import sys
from pathlib import Path

import paramiko

from rnx11_full_acceptance import SECRET_ENV, load_secret_env

ROOT = Path(__file__).resolve().parent.parent
SECRETS = os.environ.get("SEASIGHT_AGENTARTS_ENV", SECRET_ENV)
HOST = "1.95.77.145"
PRIVATE_IP = "192.168.0.182"


def load_env() -> dict[str, str]:
    return load_secret_env(SECRETS)


def connect() -> paramiko.SSHClient:
    env = load_env()
    password = env.get("SEASIGHT_MCP_HOST2_PASSWORD", "")
    username = env.get("SEASIGHT_MCP_HOST2_USERNAME", "")
    if not password or not username:
        raise RuntimeError("missing required ECS configuration")
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(os.environ.get("SEASIGHT_MCP_HOST2_HOST", HOST), username=username, password=password, timeout=30)
    return client


def run(client: paramiko.SSHClient, cmd: str, *, timeout: int = 600, show: bool = True) -> int:
    transport = client.get_transport()
    chan = transport.open_session()
    chan.settimeout(timeout)
    chan.exec_command(cmd)
    while True:
        if chan.recv_ready():
            data = chan.recv(4096).decode("utf-8", "replace")
            if show:
                print(data, end="")
        if chan.exit_status_ready() and not chan.recv_ready():
            break
    code = chan.recv_exit_status()
    if show:
        print(f"\n[exit={code}]")
    return code


NGINX_CONF = (
    "server {\n"
    "    listen 8080 ssl;\n"
    "    ssl_certificate     /etc/seasight-tls/server.crt;\n"
    "    ssl_certificate_key /etc/seasight-tls/server.key;\n"
    "    location /v1/ { proxy_pass http://127.0.0.1:18080; }\n"
    "    location /mcp { proxy_pass http://127.0.0.1:18082; proxy_http_version 1.1; proxy_read_timeout 300s; }\n"
    "}\n"
)

TUNNEL_UNIT = (
    "[Unit]\n"
    "Description=seasight mcp quick tunnel\n"
    "After=network-online.target docker.service\n"
    "[Service]\n"
    "ExecStart=/usr/local/bin/cloudflared tunnel --url https://127.0.0.1:8080 --no-autoupdate\n"
    "Restart=always\n"
    "RestartSec=5\n"
    "[Install]\n"
    "WantedBy=multi-user.target\n"
)

TLS_CMD = (
    "set -e\n"
    "mkdir -p /etc/seasight-tls\n"
    "cd /etc/seasight-tls\n"
    "if [ ! -f server.crt ]; then\n"
    "  openssl req -x509 -newkey rsa:2048 -nodes -keyout server.key -out server.crt -days 3650 -subj /CN=seasight-mcp-host2 > /dev/null 2>&1\n"
    "fi\n"
    "apt-get install -y -qq nginx > /dev/null 2>&1 || true\n"
    "printf '%s' " + json.dumps(NGINX_CONF) + " > /etc/nginx/sites-available/seasight-mcp\n"
    "ln -sf /etc/nginx/sites-available/seasight-mcp /etc/nginx/sites-enabled/seasight-mcp\n"
    "rm -f /etc/nginx/sites-enabled/default\n"
    "nginx -t && systemctl reload nginx\n"
    "if ! command -v cloudflared >/dev/null; then\n"
    "  curl -fsSL -o /usr/local/bin/cloudflared https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 && chmod +x /usr/local/bin/cloudflared\n"
    "fi\n"
    "printf '%s' " + json.dumps(TUNNEL_UNIT) + " > /etc/systemd/system/seasight-mcp-tunnel.service\n"
    "systemctl daemon-reload && systemctl enable --now seasight-mcp-tunnel\n"
    "sleep 8\n"
    "journalctl -u seasight-mcp-tunnel --no-pager -n 50 | grep -oE 'https://[a-z0-9-]+[.]trycloudflare[.]com' | tail -1\n"
)

INIT_CMD = (
    "set -e\n"
    "export DEBIAN_FRONTEND=noninteractive\n"
    "apt-get update -qq\n"
    "apt-get install -y -qq git curl ca-certificates jq > /dev/null\n"
    "if ! command -v docker >/dev/null; then\n"
    "  curl -fsSL https://get.docker.com | sh > /dev/null 2>&1 || apt-get install -y -qq docker.io docker-compose-v2 > /dev/null\n"
    "fi\n"
    "systemctl enable --now docker\n"
    "if ! swapon --show | grep -q swap; then\n"
    "  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile\n"
    "  echo '/swapfile none swap sw 0 0' >> /etc/fstab\n"
    "fi\n"
    "mkdir -p /etc/docker\n"
    "[ -f /etc/docker/daemon.json ] || echo '{\"registry-mirrors\":[\"https://docker.m.daocloud.io\"],\"log-driver\":\"json-file\",\"log-opts\":{\"max-size\":\"10m\"}}' > /etc/docker/daemon.json\n"
    "systemctl restart docker\n"
    "docker --version && docker compose version && free -h | head -3\n"
)

REPO_CMD = (
    "set -e\n"
    "if [ ! -d /opt/seasight/.git ]; then\n"
    "  git clone --depth 1 https://github.com/Liiiyonx/seasight /opt/seasight\n"
    "else\n"
    "  cd /opt/seasight && git pull --ff-only || true\n"
    "fi\n"
    "cd /opt/seasight\n"
    "python3 -c \"import secrets;print('token-ready')\"\n"
    "if [ ! -f .env.production ]; then\n"
    "  python3 - <<'PY'\n"
    "import secrets\n"
    "from pathlib import Path\n"
    "p = Path('/opt/seasight/.env.production')\n"
    "p.write_text('SEASIGHT_API_BASE_URL=http://backend:8000/api/v1\\n"
    "SEASIGHT_API_USERNAME=nexent_viewer\\n"
    "SEASIGHT_API_PASSWORD=__SEASIGHT_API_PASSWORD__"
    "SEASIGHT_MCP_ALLOW_WRITES=false\\n"
    "SEASIGHT_MCP_SERVER_TOKEN=__SEASIGHT_MCP_SERVER_TOKEN__"
    "SEASIGHT_MCP_PUBLIC_URL=http://192.168.0.182:8100/mcp\\n"
    "NEXENT_MCP_BIND_ADDR=0.0.0.0\\n"
    "NEXENT_MCP_PORT=8100\\n"
    "POSTGRES_HOST=postgres\\n"
    "POSTGRES_PORT=5432\\n"
    "POSTGRES_DB=seasight\\n"
    "POSTGRES_USER=seasight\\n"
    "POSTGRES_PASSWORD=__POSTGRES_PASSWORD__"
    "REDIS_HOST=redis\\n"
    "REDIS_PORT=6379\\n"
    "KNOWLEDGE_LLM_ENABLED=false\\n"
    "')\n"
    "print('env ready')\n"
    "PY\n"
    "fi\n"
)

def repo_command(env: dict[str, str]) -> str:
    required = ("SEASIGHT_API_PASSWORD", "SEASIGHT_MCP_SERVER_TOKEN", "POSTGRES_PASSWORD")
    missing = [name for name in required if not env.get(name)]
    if missing:
        raise RuntimeError("missing required repository configuration")
    command = REPO_CMD
    for name in required:
        # The value is embedded in a single-quoted Python literal on the remote host.
        encoded = json.dumps(env[name]).replace("\\", "\\\\").replace("'", "\\'")
        command = command.replace(f"__{name}__", encoded)
    return command


COMPOSE_CMD = (
    "set -e\n"
    "cd /opt/seasight\n"
    "docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build postgres redis backend nexent-mcp\n"
    "sleep 5\n"
    "docker compose --env-file .env.production -f docker-compose.prod.yml ps\n"
)

SEED_CMD = (
    "set -e\n"
    "cd /opt/seasight\n"
    "docker compose --env-file .env.production -f docker-compose.prod.yml ps\n"
)

PROBE_CMD = "uname -a && free -h && df -h / && (docker --version || echo NO_DOCKER)"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", required=True,
                        choices=["probe", "init", "repo", "compose", "seed", "tls"])
    args = parser.parse_args()
    client = connect()
    env = load_env()
    print("connected")
    stage_cmd = {
        "probe": PROBE_CMD,
        "init": INIT_CMD,
        "repo": repo_command(env),
        "compose": COMPOSE_CMD,
        "seed": SEED_CMD,
        "tls": TLS_CMD,
    }[args.stage]
    code = run(client, stage_cmd, timeout=1800 if args.stage == "compose" else 900)
    client.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
