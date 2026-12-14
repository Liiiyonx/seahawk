"""通过 SFTP 上传本地脚本到远端执行(避免多层引号嵌套)。

用法: python scripts/rnx11_exec_remote.py <local_script.py> [args...]
"""
from __future__ import annotations

import sys
from pathlib import Path

import paramiko

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rnx11_deploy_host2 import HOST, connect  # noqa: E402


def main() -> int:
    local = Path(sys.argv[1])
    remote_args = " ".join(sys.argv[2:])
    remote_path = f"/tmp/{local.name}"
    client = connect()
    sftp = client.open_sftp()
    sftp.put(str(local), remote_path)
    sftp.close()
    cmd = f"python3 {remote_path} {remote_args}"
    transport = client.get_transport()
    chan = transport.open_session()
    chan.settimeout(600)
    chan.exec_command(cmd)
    while True:
        if chan.recv_ready():
            print(chan.recv(4096).decode("utf-8", "replace"), end="")
        if chan.exit_status_ready() and not chan.recv_ready():
            break
    code = chan.recv_exit_status()
    print(f"\n[exit={code}]")
    client.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
