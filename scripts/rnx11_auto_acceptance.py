#!/usr/bin/env python3
"""R-NX-11 恢复即自动验收：WS 403→ack 的第一时间自动执行托管同轨迹闭环。

平台侧 NA.20000（sandbox 镜像拉取失败）恢复前，任何 sandbox 实例都起不来；
本脚本每 5 分钟探测一次 WS 握手（与 rnx11_ws_retry_loop.py 同判据），
**恢复信号（connection.ack）出现的第一时间自动**：
1. 调 rnx08_hosted_qa_run.py 完整跑一次托管 Skill 问答（帧全留痕）；
2. 按退出码登记 yaml（completed / not_completed——不手改结论）；
3. 继续轮询（平台可能再次失稳，每次恢复都补一次验收证据）。

凭据只从 SEASIGHT_AGENTARTS_ENV（默认 D:/VeriCall_data/seasight_agentarts.env，
不入仓库）读取；本脚本自身不硬编码密钥。

Usage:
    .venv/Scripts/python.exe scripts/rnx11_auto_acceptance.py            # 前台轮询
    .venv/Scripts/python.exe scripts/rnx11_auto_acceptance.py --once     # 探测一次
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "artifacts" / "demo-video-track3" / "rnx11_auto_acceptance_state.json"
EVIDENCE_DIR = ROOT / "artifacts" / "nexent-platform-acceptance"
SECRET_ENV = "D:/VeriCall_data/secrets/seasight_agentarts.env"
POLL_INTERVAL_S = 300

QUESTION = (
    "连江县海漂垃圾治理中，岸基监控发现疑似漏油事件，"
    "请按照现有政策给出评估与处置建议，并给出证据链。"
)

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def now_bj() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def load_secret_env(path: str) -> dict[str, str]:
    import re

    values: dict[str, str] = {}
    try:
        for raw_line in Path(path).read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            line = re.sub(r"^export\s+", "", line)
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    except FileNotFoundError:
        return {}
    return values


async def probe_ws() -> str:
    """与 rnx11_ws_retry_loop.py 同判据：ACK_OK=恢复；其余返回失败原因。"""
    import websockets

    env = load_secret_env(SECRET_ENV)
    api_key = env.get("SEASIGHT_AGENTARTS_API_KEY", "")
    endpoint = env.get("SEASIGHT_AGENTARTS_ENDPOINT", "")
    runtime = env.get("SEASIGHT_AGENTARTS_RUNTIME_NAME", "")
    if not (api_key and endpoint and runtime):
        return "NOT_CONFIGURED"
    ws_url = f"wss://{endpoint}/runtimes/{runtime}/ws"
    sid = f"seasight-rnx11-auto-{int(time.time() * 1000)}"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "x-hw-agentarts-session-id": sid,
        "X-HW-AgentArts-Claw-User-Id": "user_default",
        "X-HW-AgentGateway-Chat-Id": f"chat-{sid}",
        "Origin": f"https://{endpoint}",
    }
    try:
        try:
            ws = await websockets.connect(ws_url, additional_headers=headers, compression=None, open_timeout=25)
        except TypeError:
            ws = await websockets.connect(ws_url, extra_headers=headers, compression=None, open_timeout=25)
    except Exception as exc:
        return f"FAIL_{type(exc).__name__} {str(exc)[:180]}"
    try:
        async for raw in ws:
            frame = json.loads(raw)
            if frame.get("type") == "event" and frame.get("event") == "connection.ack":
                return "ACK_OK"
            if frame.get("type") == "event" and frame.get("event") == "watchdog.initialized":
                continue
    finally:
        await ws.close()
    return "FAIL_no_ack"


def write_state(payload: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def run_hosted_qa() -> tuple[int, str]:
    """恢复后立即执行完整托管问答验收（复用 R-NX-08 单次运行器）。"""
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "rnx08_hosted_qa_run.py"),
         "--secret-env", SECRET_ENV, "--max-seconds", "840", "--question", QUESTION],
        capture_output=True, text=True, timeout=960,
        encoding="utf-8", errors="replace",
    )
    tail = (result.stdout or "")[-1500:] + (result.stderr or "")[-500:]
    return result.returncode, tail


def register_yaml(exit_code: int, tail: str) -> Path:
    """按运行结果登记 yaml（如实，不手改结论）。"""
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
    verdict = {0: "completed"}.get(exit_code, "not_completed")
    path = EVIDENCE_DIR / f"hosted-skill-qa-RNX11-auto-{datetime.now(timezone(timedelta(hours=8))):%Y%m%d-%H%M}.yaml"
    path.write_text(
        "# R-NX-11 恢复后自动验收（scripts/rnx11_auto_acceptance.py 生成，非手写）\n"
        f"registration: R-NX-11\n"
        f"recorded_at: {stamp}\n"
        f"trigger: ws_403_to_ack_recovery\n"
        f"question: {QUESTION}\n"
        f"verdict: {verdict}\n"
        f"runner_exit_code: {exit_code}\n"
        "note: 帧级证据见 scripts/rnx08_hosted_qa_run.py 输出目录 hosted-qa-*/；"
        "结论以帧与最终回答为准，本 yaml 只登记运行器退出码映射。\n"
        f"runner_tail: |\n" + "".join(f"  {line}\n" for line in tail.splitlines()[-20:]),
        encoding="utf-8",
    )
    return path


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="探测一次（供人工核查）")
    args = parser.parse_args()

    write_state({"at": now_bj(), "mode": "once" if args.once else "loop", "status": "started"})
    while True:
        result = await probe_ws()
        state = {"at": now_bj(), "probe": result}
        if result == "NOT_CONFIGURED":
            state.update(status="not_configured", note=f"缺少凭据文件 {SECRET_ENV}")
            write_state(state)
            print("[not-configured]", state["note"])
            if args.once:
                return 2
            await asyncio.sleep(POLL_INTERVAL_S)
            continue
        if result == "ACK_OK":
            print(f"[{state['at']}] 恢复信号出现（connection.ack）——立即执行托管同轨迹验收")
            exit_code, tail = run_hosted_qa()
            yaml_path = register_yaml(exit_code, tail)
            state.update(status="acceptance_done", verdict={0: "completed"}.get(exit_code, "not_completed"),
                         yaml=str(yaml_path))
            write_state(state)
            print(f"[{state['at']}] 验收完成 verdict={state['verdict']} 登记={yaml_path.name}")
            if args.once:
                return 0 if exit_code == 0 else 1
            # 恢复后仍继续轮询（平台可能再次失稳）
            await asyncio.sleep(POLL_INTERVAL_S)
            continue
        state.update(status="waiting", done=False)
        write_state(state)
        print(f"[{state['at']}] {result[:120]}")
        if args.once:
            return 1
        await asyncio.sleep(POLL_INTERVAL_S)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
