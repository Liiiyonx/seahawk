"""R-NX-11 SSH 侧取证（ECS 开机后运行）：服务状态/隧道URL/MCP健康/journalctl 时间窗。

用法：python scripts/rnx11_ssh_capture.py [--since-minutes 90]
产出：artifacts/nexent-platform-acceptance/evidence/hosted-qa-<date>-rnx11/ 下的
      ecs-services.txt / ecs-tunnel-url.txt / ecs-mcp-health.txt / ecs-journalctl.log
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import paramiko

ROOT = Path(__file__).resolve().parent.parent
SECRETS = "D:/VeriCall_data/secrets/seasight_agentarts.env"
OUT_BASE = ROOT / "artifacts" / "nexent-platform-acceptance" / "evidence"


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for line in open(SECRETS, encoding="utf-8"):
        line = line.strip()
        if line.startswith("export ") and "=" in line:
            k, _, v = line[7:].partition("=")
            env[k.strip()] = v.strip().strip("'\"")
    return env


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--since-minutes", type=int, default=90)
    args = parser.parse_args()
    env = load_env()
    host = env.get("SEASIGHT_RELAY_ECS_HOST") or env.get("SEASIGHT_ECS_HOST") or "1.95.13.110"
    user = env.get("SEASIGHT_RELAY_ECS_USER", "root")
    password = env.get("SEASIGHT_RELAY_ECS_PASSWORD") or env.get("SEASIGHT_ECS_PASSWORD")
    if not password:
        for f in ("D:/VeriCall_data/secrets/seasight_ecs_root.txt",):
            if Path(f).exists():
                password = Path(f).read_text(encoding="utf-8").strip().splitlines()[0].strip()
    if not password:
        print("NO_ECS_PASSWORD")
        return 1

    out_dir = OUT_BASE / f"hosted-qa-{datetime.now(timezone.utc).strftime('%Y-%m-%d')}-rnx11"
    out_dir.mkdir(parents=True, exist_ok=True)

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(host, username=user, password=password, timeout=25)

    def run(name: str, cmd: str) -> None:
        _stdin, stdout, stderr = client.exec_command(cmd, timeout=60)
        out = stdout.read().decode("utf-8", "replace").strip()
        err = stderr.read().decode("utf-8", "replace").strip()
        (out_dir / name).write_text(out + ("\n[stderr] " + err if err else ""), encoding="utf-8")
        print(f"== {name} ==")
        print(out[:1200] or "(empty)")

    run("ecs-services.txt",
        "systemctl is-active seasight-mcp seasight-mcp-tunnel seasight-model-relay seasight-relay-tls nginx; "
        "docker ps --format '{{.Names}} {{.Status}}' | head -8")
    run("ecs-tunnel-url.txt",
        "journalctl -u seasight-mcp-tunnel --no-pager -n 200 | grep -oE 'https://[a-z0-9-]+\\.trycloudflare\\.com' | tail -1")
    run("ecs-mcp-health.txt",
        "curl -sk -m 10 https://127.0.0.1:18082/ -o /dev/null -w 'mcp-local:%{http_code}\\n'; "
        "docker ps --format '{{.Names}}' | grep -q backend && "
        "docker exec $(docker ps --format '{{.Names}}' | grep backend) curl -s -m 8 http://127.0.0.1:8000/api/v1/health | head -c 200")
    since = (datetime.now(timezone.utc) - timedelta(minutes=args.since_minutes)).strftime("%Y-%m-%d %H:%M:%S")
    run("ecs-journalctl.log",
        f"journalctl --no-pager --since '{since}' | grep -E 'seasight-mcp|mcp|POST|knowledge' | tail -400")
    client.close()
    print("evidence dir:", out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
