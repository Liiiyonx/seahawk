"""编排:上传 relay 脚本 → 写 relay env(真实 DeepSeek key)→ nginx v2 修复 → 全链验证。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rnx11_deploy_host2 import connect, run  # noqa: E402
from rnx11_exec_remote import main as exec_main  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RELAY_SRC = ROOT / "artifacts/nexent-platform-acceptance/deployment/agentarts-vpc-model-relay.py"

# 1) 上传 relay 到 /opt/seasight/
client = connect()
sftp = client.open_sftp()
sftp.put(str(RELAY_SRC), "/opt/seasight/agentarts-vpc-model-relay.py")
print("relay uploaded")

# 2) 写 relay env(真实 DeepSeek key)
ds = {}
for line in open("D:/VeriCall_data/secrets/deepseek.env", encoding="utf-8"):
    line = line.strip()
    if line.startswith("export ") and "=" in line:
        k, _, v = line[7:].partition("=")
        if k.strip() == "DEEPSEEK_API_KEY":
            ds["key"] = v.strip().strip("'\"")
relay_env = (
    "UPSTREAM_BASE=https://api.deepseek.com/v1\n"
    f"UPSTREAM_KEY={ds['key']}\n"
    "RELAY_TOKEN=sk-seasight-relay-rnx11-2026\n"
    "ALLOW_NO_AUTH=1\n"
)
with sftp.open("/etc/seasight-relay.env", "w") as f:
    f.write(relay_env)
sftp.close()
client.close()
print("relay env written (key len:", len(ds["key"]), ")")

# 3) nginx v2 + relay systemd + 验证(复用 exec_main 上传执行 nginx_fix v2)
sys.argv = [sys.argv[0], str(ROOT / "scripts/rnx11_nginx_fix_remote.py")]
exec_main()
