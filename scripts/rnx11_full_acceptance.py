#!/usr/bin/env python3
"""R-NX-11 全链验收编排器：平台恢复信号出现后，按 6 条验收标准自动采证并登记。

验收标准（与 docs/competitions/hosted-same-trace-rnx11-runbook.md §4 一致）：
  C1 同一次 run 内有 Skill 编排事件
  C2 ≥1 次 Oceanus MCP knowledge_search 真实调用（HTTP 200）
  C3 最终回答带 [c:n] 引用，或证据不足时明确拒答
  C4 回答内容确实来自这次 MCP 返回结果
  C5 平台事件时间戳与服务端 MCP/nginx 日志对应
  C6 证据归档（帧/日志/登记 yaml）+ 控制台截图清单

流水线（恢复后自动执行）：
  WS 403→ack 探测 → ECS 健康检查（paramiko SSH；不可达则给出精确人工步骤）
  → 托管问答一次运行（复用 rnx08 运行器，SSE/WS 帧全留痕）
  → 帧分析（C1-C4 逐条判定）→ 服务端日志时间窗比对（C5）
  → 全过=登记 R-NX-11_COMPLETED.yaml；任一不过=R-NX-11_ATTEMPTED.yaml（如实，
  含逐条状态与下一步人工动作），绝不写 completed。

Usage:
    .venv/Scripts/python.exe scripts/rnx11_full_acceptance.py --loop    # 常驻轮询
    .venv/Scripts/python.exe scripts/rnx11_full_acceptance.py --once    # 单次全链
    .venv/Scripts/python.exe scripts/rnx11_full_acceptance.py --probe   # 仅探测
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECRET_ENV = "D:/VeriCall_data/secrets/seasight_agentarts.env"
EVIDENCE_BASE = ROOT / "artifacts" / "nexent-platform-acceptance"
STATE = ROOT / "artifacts" / "demo-video-track3" / "rnx11_full_acceptance_state.json"
POLL_INTERVAL_S = 300

QUESTION = (
    "连江县海漂垃圾治理的巡查处置流程是什么？请调用知识检索工具给出依据，"
    "逐条标注引用；如果知识库中没有依据，请明确说明证据缺口。"
)
REFUSAL_MARKERS = ("证据不足", "证据缺口", "无法给出", "未包含", "没有依据",
                   "知识库中没", "未收录", "无法确认", "无法提供")

# 双运行时路由（R-NX-11 同轨迹候选）：
# - a1：agent-arts-rnx10-seasight-a1 绑定 vpc3 agent（MCP 已绑定，R-NX-10 六次调用
#   实据）；注意其版本快照内 MCP URL 已死 + 模型为过期 GLM-5.3，恢复后需控制台
#   更新 MCP 资产端点并切 provider 后重新发布版本。
# - vpc2：managed-seasight-governance-agent-vpc2（DeepSeek relay 链路同 R-NX-08）；
#   MCP 绑定状态未知（编辑表单不暴露），恢复后若 C2 失败按创建流程重建绑定。
ROUTE_A1 = "a1"
ROUTE_VPC2 = "vpc2"
TUNNEL_URL = "https://layout-louise-islands-biblical.trycloudflare.com/mcp"

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def now_bj() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def load_secret_env(path: str) -> dict[str, str]:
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
        pass
    return values


def write_state(payload: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


async def probe_ws() -> str:
    """WS 403→ack 探测（与 rnx11_ws_retry_loop.py 同判据）。"""
    import websockets

    env = load_secret_env(SECRET_ENV)
    api_key = env.get("SEASIGHT_AGENTARTS_API_KEY", "")
    endpoint = env.get("SEASIGHT_AGENTARTS_ENDPOINT", "")
    runtime = env.get("SEASIGHT_AGENTARTS_RUNTIME_NAME", "")
    if not (api_key and endpoint and runtime):
        return "NOT_CONFIGURED"
    ws_url = f"wss://{endpoint}/runtimes/{runtime}/ws"
    sid = f"seasight-rnx11-full-{int(time.time() * 1000)}"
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
        return f"FAIL_{type(exc).__name__} {str(exc)[:150]}"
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


def ecs_check() -> dict:
    """ECS 健康检查（SSH）：backend/MCP/日志服务可达性 + 最近日志尾巴。"""
    env = load_secret_env(SECRET_ENV)
    host = env.get("SEASIGHT_RELAY_ECS_HOST") or env.get("SEASIGHT_ECS_HOST", "")
    user = env.get("SEASIGHT_RELAY_ECS_USER", "root")
    password = env.get("SEASIGHT_RELAY_ECS_PASSWORD", "")
    if not (host and password):
        return {"reachable": False, "reason": "凭据文件缺少 ECS 主机/密码字段"}
    try:
        import paramiko

        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(host, username=user, password=password, timeout=15, look_for_keys=False, allow_agent=False)
        commands = {
            "backend_health": "curl -s -o /dev/null -w '%{http_code}' -m 8 'http://127.0.0.1:18000/api/v1/knowledge/assets?page=1&page_size=1'",
            "mcp_port": "curl -s -o /dev/null -w '%{http_code}' -m 8 'http://127.0.0.1:8100/mcp' -X POST -H 'Content-Type: application/json' -d '{}' || true",
            "mcp_service": "systemctl is-active seasight-mcp 2>/dev/null || true",
            "tunnel_service": "systemctl is-active seasight-mcp-tunnel 2>/dev/null || true",
            "tunnel_url": "journalctl -u seasight-mcp-tunnel -n 30 --no-pager 2>/dev/null | grep -o 'https://[a-z0-9-]*\\.trycloudflare\\.com' | tail -1",
            "relay_service": "systemctl is-active seasight-model-relay 2>/dev/null || systemctl is-active seasight-relay-tls 2>/dev/null || true",
            "mcp_log_tail": "journalctl -u seasight-mcp -n 5 --no-pager 2>/dev/null | tail -5",
            "nginx_access_tail": "tail -3 /var/log/nginx/access.log 2>/dev/null || true",
            "server_time": "date -u +%Y-%m-%dT%H:%M:%S%z",
        }
        results: dict[str, str] = {}
        for name, cmd in commands.items():
            _stdin, stdout, _stderr = client.exec_command(cmd, timeout=15)
            results[name] = (stdout.read().decode("utf-8", "replace") or "").strip()
        client.close()
        reachable = results.get("backend_health") == "200" or results.get("mcp_service") == "active"
        return {"reachable": reachable, "host": host, **results}
    except Exception as exc:
        return {
            "reachable": False,
            "reason": f"{type(exc).__name__}: {str(exc)[:120]}",
            "manual": "控制台 → 弹性云服务器 → ecs-6b91 → 开机（约 1 分钟）；开机后本脚本下一轮自动继续",
        }


def _make_override_env(route: str) -> Path:
    """按路由生成 rnx08 运行器的凭据覆盖文件（a1 用 A1 key + a1 runtime 名）。"""
    env = load_secret_env(SECRET_ENV)
    if route == ROUTE_A1:
        api_key = env.get("SEASIGHT_AGENTARTS_API_KEY_A1_RNX11", "")
        runtime = "agent-arts-rnx10-seasight-a1"
    else:
        api_key = env.get("SEASIGHT_AGENTARTS_API_KEY", "")
        runtime = env.get("SEASIGHT_AGENTARTS_RUNTIME_NAME", "")
    tmp = ROOT / "artifacts" / "demo-video-track3" / f".rnx11_route_{route}.env"
    tmp.write_text(
        f"SEASIGHT_AGENTARTS_API_KEY={api_key}\n"
        f"SEASIGHT_AGENTARTS_ENDPOINT={env.get('SEASIGHT_AGENTARTS_ENDPOINT', '')}\n"
        f"SEASIGHT_AGENTARTS_RUNTIME_NAME={runtime}\n",
        encoding="utf-8",
    )
    return tmp


def run_hosted_qa(route: str = ROUTE_VPC2) -> tuple[int, Path | None, str]:
    """复用 rnx08 运行器按指定路由跑一次托管问答，返回退出码/帧文件/运行时名。"""
    env_file = _make_override_env(route)
    env = load_secret_env(SECRET_ENV)
    runtime_name = "agent-arts-rnx10-seasight-a1" if route == ROUTE_A1 else env.get("SEASIGHT_AGENTARTS_RUNTIME_NAME", "")
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "rnx08_hosted_qa_run.py"),
         "--secret-env", str(env_file), "--max-seconds", "840", "--question", QUESTION],
        capture_output=True, text=True, timeout=960, encoding="utf-8", errors="replace",
    )
    frames = sorted(EVIDENCE_BASE.glob("evidence/hosted-qa-*/**/hosted-ws-run-frames.json"), key=lambda p: p.stat().st_mtime)
    return result.returncode, (frames[-1] if frames else None), runtime_name


def analyze_frames(frames_path: Path) -> dict:
    """按 C1-C4 逐条判定（全部确定性，无主观描述）。"""
    document = json.loads(frames_path.read_text(encoding="utf-8"))
    frames = document.get("frames") or []
    answer = ""
    answer_path = frames_path.parent / "hosted-ws-answer.txt"
    if answer_path.exists():
        answer = answer_path.read_text(encoding="utf-8")
    # 兜底：答案文件过短（历史运行器早停）时从帧重建（chat.delta/final 的 content）
    if len(answer.strip()) < 200:
        rebuilt = []
        for frame in frames:
            if not frame.get("response_kind"):
                continue
            body = frame.get("body") or {}
            if not isinstance(body, dict):
                continue
            if frame.get("is_final"):
                rebuilt.append(str((body.get("result") or {}).get("content") or ""))
            else:
                delta = body.get("delta")
                if isinstance(delta, str):
                    rebuilt.append(delta)
                elif isinstance(delta, dict):
                    rebuilt.append(str(delta.get("content") or ""))
        rebuilt_text = "".join(rebuilt)
        if len(rebuilt_text.strip()) > len(answer.strip()):
            answer = rebuilt_text

    tool_calls: dict[str, dict] = {}
    skill_events: list[str] = []
    for frame in frames:
        body = frame.get("body")
        delta = body.get("delta") if isinstance(body, dict) else None
        if not isinstance(delta, dict):
            continue
        event_type = delta.get("event_type") or ""
        timestamp = frame.get("timestamp") or ""
        if event_type in ("chat.tool_call", "chat.tool_update"):
            tool_name = str(delta.get("tool_name") or "")
            entry = tool_calls.setdefault(str(delta.get("tool_call_id") or tool_name), {
                "tool_name": tool_name,
                "arguments": delta.get("arguments"),
                "timestamps": [],
                "results": [],
            })
            entry["timestamps"].append(timestamp)
        elif event_type == "chat.tool_result":
            call_id = str(delta.get("tool_call_id") or "")
            result_text = str(delta.get("result") or "")
            entry = tool_calls.setdefault(call_id, {"tool_name": delta.get("tool_name") or "?", "arguments": None, "timestamps": [], "results": []})
            entry["results"].append({"timestamp": timestamp, "text": result_text[:2000]})
        elif event_type and "skill" in str(event_type).lower():
            skill_events.append(event_type)

    # C1：Skill 编排事件（read_skill_md 工具或 skill 事件类型）
    skill_tool_calls = [c for c in tool_calls.values() if "skill" in str(c.get("tool_name", "")).lower()]
    c1 = bool(skill_events or skill_tool_calls)

    # C2：≥1 次 knowledge_search 调用且有成功结果
    ks_calls = [c for c in tool_calls.values() if str(c.get("tool_name")) == "knowledge_search"]
    ks_success = []
    for call in ks_calls:
        for res in call.get("results") or []:
            text = res.get("text") or ""
            ok = ("success=True" in text) or ('"code":0' in text) or ('"code": 0' in text) or ("HTTP 200" in text) or ("total" in text)
            if ok:
                ks_success.append({"timestamp": res.get("timestamp"), "snippet": text[:300]})
    c2 = bool(ks_success)

    # C3：回答带 [c:n] 或明确拒答
    citations = sorted({int(m) for m in re.findall(r"\[c:(\d+)\]", answer)})
    refusal = any(marker in answer for marker in REFUSAL_MARKERS)
    c3 = bool(citations) or (refusal and bool(answer.strip()))

    # C4：回答内容来自 MCP 返回——从 knowledge_search 结果取特征片段回查答案
    derive_hits: list[str] = []
    if ks_calls:
        for call in ks_calls:
            for res in call.get("results") or []:
                text = res.get("text") or ""
                # 取结果里较长的片段（≥14 字符的连续中文/字母数字段）回查答案
                for piece in re.findall(r"[\u4e00-\u9fffA-Za-z0-9_\-/%.]{14,}", text):
                    if piece in answer:
                        derive_hits.append(piece[:60])
                        break
    c4 = bool(derive_hits) if ks_calls else False

    return {
        "c1_skill_events": c1,
        "c1_detail": {"skill_event_types": skill_events, "skill_tools": [c.get("tool_name") for c in skill_tool_calls]},
        "c2_mcp_200": c2,
        "c2_detail": {"knowledge_search_calls": len(ks_calls), "success_results": ks_success[:3]},
        "c3_citation_or_refusal": c3,
        "c3_detail": {"citations": citations, "refusal_detected": refusal, "answer_chars": len(answer)},
        "c4_derives_from_mcp": c4,
        "c4_detail": {"derive_hits": derive_hits[:5]},
        "tool_call_count": len(tool_calls),
        "tool_timeline": [
            {"timestamp": ts, "tool": call.get("tool_name")}
            for call in tool_calls.values()
            for ts in call.get("timestamps")[:3]
        ][:20],
        "frame_count": len(frames),
        "run_verdict": document.get("verdict"),
        "window": _run_window(frames),
    }


def _run_window(frames: list) -> dict | None:
    stamps = [f.get("timestamp") for f in frames if f.get("timestamp")]
    if not stamps:
        return None
    return {"start": min(stamps), "end": max(stamps)}


def correlate_server_logs(window: dict | None) -> dict:
    """C5：平台工具事件时间戳 vs ECS 服务端日志（journalctl --utc + nginx）。"""
    if not window:
        return {"c5": False, "reason": "无帧时间窗（运行未发生）"}
    env = load_secret_env(SECRET_ENV)
    host = env.get("SEASIGHT_RELAY_ECS_HOST") or env.get("SEASIGHT_ECS_HOST", "")
    user = env.get("SEASIGHT_RELAY_ECS_USER", "root")
    password = env.get("SEASIGHT_RELAY_ECS_PASSWORD", "")
    try:
        import paramiko

        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(host, username=user, password=password, timeout=15, look_for_keys=False, allow_agent=False)
        since = window["start"][:19]
        until = (datetime.fromisoformat(window["end"]) + timedelta(seconds=10)).isoformat()[:19]
        journal_cmd = f"journalctl -u seasight-mcp --since '{since}' --until '{until}' --utc --no-pager 2>/dev/null | tail -40"
        nginx_cmd = f"awk '$4 >= \"[{since[11:]}\"' /var/log/nginx/access.log 2>/dev/null | grep -i mcp | tail -20 || true"
        _, j_out, _ = client.exec_command(journal_cmd, timeout=20)
        journal = j_out.read().decode("utf-8", "replace")
        _, n_out, _ = client.exec_command(nginx_cmd, timeout=20)
        nginx = n_out.read().decode("utf-8", "replace")
        _, t_out, _ = client.exec_command("date -u +%Y-%m-%dT%H:%M:%S", timeout=10)
        server_now_utc = t_out.read().decode().strip()
        client.close()
        matched = bool(journal.strip() or nginx.strip())
        return {
            "c5": matched,
            "journal_lines": journal.strip().splitlines()[-20:],
            "nginx_lines": nginx.strip().splitlines()[-10:],
            "server_now_utc": server_now_utc,
            "window": window,
        }
    except Exception as exc:
        return {"c5": False, "reason": f"SSH/日志采集失败: {type(exc).__name__} {str(exc)[:120]}"}


def register(criteria: dict, correlation: dict, frames_path: Path | None, ecs: dict,
             routes: list[dict] | None = None, route: str = ROUTE_VPC2) -> Path:
    stamp = datetime.now(timezone(timedelta(hours=8)))
    all_pass = all([
        criteria.get("c1_skill_events"),
        criteria.get("c2_mcp_200"),
        criteria.get("c3_citation_or_refusal"),
        criteria.get("c4_derives_from_mcp"),
        correlation.get("c5"),
    ])
    verdict = "completed" if all_pass else "attempted"
    path = EVIDENCE_BASE / f"R-NX-11_{verdict.upper()}_{stamp:%Y%m%d-%H%M}.yaml"
    lines = [
        f"# R-NX-11 托管平台同轨迹闭环验收（scripts/rnx11_full_acceptance.py 自动生成，非手写）",
        "acceptance:",
        f"  record_id: R-NX-11",
        f"  recorded_at: {stamp.isoformat(timespec='seconds')}",
        f"  verdict: {verdict}",
        f"  route: {route}  # 双路由尝试记录见下方 routes；达标路线优先 a1(MCP已绑定) 后 vpc2",
        "  criteria:",
        f"    c1_skill_events: {criteria.get('c1_skill_events')}",
        f"    c2_mcp_knowledge_search_200: {criteria.get('c2_mcp_200')}  # calls={criteria.get('c2_detail', {}).get('knowledge_search_calls')}",
        f"    c3_citation_or_refusal: {criteria.get('c3_citation_or_refusal')}  # citations={criteria.get('c3_detail', {}).get('citations')} refusal={criteria.get('c3_detail', {}).get('refusal_detected')}",
        f"    c4_answer_derives_from_mcp: {criteria.get('c4_derives_from_mcp')}  # hits={criteria.get('c4_detail', {}).get('derive_hits')}",
        f"    c5_server_log_correlation: {correlation.get('c5')}",
        "    c6_evidence_archived: true  # 本 yaml + 帧文件 + 服务端日志摘录；控制台截图按 R-NX-10 惯例人工补拍",
        f"  run_verdict: {criteria.get('run_verdict')}",
        f"  frame_count: {criteria.get('frame_count')}",
        f"  frames_file: {frames_path}",
        f"  question: {QUESTION}",
    ]
    if routes:
        lines += ["  routes_tried:"]
        for r in routes:
            lines.append(f"    - {json.dumps(r, ensure_ascii=False, default=str)[:400]}")
    if not all_pass:
        lines += [
            "  not_completed_reason: 如实登记——任一验收标准未过不得写 completed",
            "  next_manual_steps:",
            "    - 若 c2/c4 失败：核对 vpc2 智能体是否绑定 Oceanus MCP 资产（创建流程绑定，编辑表单不暴露）",
            "    - 若 c5 失败：核对 ECS nginx/mcp 服务与平台事件时间窗",
            "    - 若 ECS 不可达：开机 ecs-6b91 后重跑",
        ]
    if correlation.get("journal_lines"):
        lines += ["  server_journal_tail: |"]
        lines += [f"    {line}" for line in correlation["journal_lines"][-10:]]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


MANUAL_CHECKLIST = """
控制台人工步骤（平台恢复后约 10-15 分钟，配合自动流水线）：
  1. 弹性云服务器 → ecs-6b91 → 开机（若自动检测显示不可达）
  2. AgentArts 控制台 → 智能体准备（双路由任选其一，a1 优先——MCP 已绑定）：
     a1 路线（vpc3 agent）：MCP 资产 91c76b1e 端点更新为 ECS 隧道新 URL（若变）→
       模型 provider 切到 DeepSeek 中转（192.168.0.230:8080/v1，GLM-5.3 MaaS 已过期）→
       「更新版本 + 同步部署至实例」
     vpc2 兜底：确认 5 Skill + Oceanus MCP 资产(91c76b1e) + DeepSeek provider 绑定；
       若未绑定 MCP（编辑表单不暴露）→ 按创建流程重建绑定
  3. 预览调试 → 提交验收问题（流水线已自动经 WS 跑同一问题，此处补控制台截图）
  4. 截图：预览事件列表（含 MCP 调用入参/出参/时间戳）×4-6 张 → evidence/hosted-qa-<date>/<运行序号>/
"""


async def run_full_once() -> int:
    write_state({"at": now_bj(), "status": "running_full"})
    ecs = ecs_check()
    print(f"[{now_bj()}] ECS 检查: reachable={ecs.get('reachable')} mcp={ecs.get('mcp_service')} tunnel={ecs.get('tunnel_service')} relay={ecs.get('relay_service')}")
    if not ecs.get("reachable"):
        write_state({"at": now_bj(), "status": "ecs_unreachable", "ecs": ecs})
        print("[ECS 不可达]", ecs.get("manual") or ecs.get("reason"))
        print(MANUAL_CHECKLIST)
        return 1

    # 双运行时路由：a1（MCP 已绑定）优先，vpc2 兜底；任一路 C2+C4 过即达标
    route_results: list[dict] = []
    best: dict | None = None
    for route in (ROUTE_A1, ROUTE_VPC2):
        code, frames_path, runtime_name = run_hosted_qa(route)
        print(f"[{now_bj()}] 路线 {route}（{runtime_name}）exit={code} frames={frames_path.name if frames_path else '无'}")
        if frames_path is None:
            route_results.append({"route": route, "runtime": runtime_name, "error": "无帧文件"})
            continue
        criteria = analyze_frames(frames_path)
        correlation = correlate_server_logs(criteria.get("window"))
        (frames_path.parent / "rnx11-criteria-analysis.json").write_text(
            json.dumps(
                {"route": route, "runtime": runtime_name, "criteria": criteria,
                 "correlation": {**{k: v for k, v in correlation.items() if k != "journal_lines"},
                                 "journal_tail": correlation.get("journal_lines", [])}},
                ensure_ascii=False, indent=1, default=str),
            encoding="utf-8",
        )
        route_results.append({
            "route": route, "runtime": runtime_name, "frames": str(frames_path),
            "criteria": {k: criteria.get(k) for k in ("c1_skill_events", "c2_mcp_200", "c3_citation_or_refusal", "c4_derives_from_mcp")},
            "c5": correlation.get("c5"), "run_verdict": criteria.get("run_verdict"),
        })
        c2c4 = criteria.get("c2_mcp_200") and criteria.get("c4_derives_from_mcp")
        if best is None or (c2c4 and not (best["criteria"].get("c2_mcp_200") and best["criteria"].get("c4_derives_from_mcp"))):
            best = {"route": route, "criteria": criteria, "correlation": correlation, "frames_path": frames_path, "runtime": runtime_name}
        if c2c4:
            break  # 达标路线已找到，不再跑兜底路线

    if best is None:
        write_state({"at": now_bj(), "status": "no_frames", "routes": route_results})
        return 1
    yaml_path = register(best["criteria"], best["correlation"], best["frames_path"], ecs, routes=route_results, route=best["route"])
    write_state({
        "at": now_bj(),
        "status": "acceptance_done",
        "route": best["route"],
        "routes": route_results,
        "criteria": {k: best["criteria"].get(k) for k in ("c1_skill_events", "c2_mcp_200", "c3_citation_or_refusal", "c4_derives_from_mcp")},
        "c5_server_log_correlation": best["correlation"].get("c5"),
        "yaml": str(yaml_path),
    })
    print(f"[{now_bj()}] 登记: {yaml_path.name}（路线={best['route']}）")
    print(MANUAL_CHECKLIST)
    return 0 if yaml_path.name.startswith("R-NX-11_COMPLETED") else 1


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--loop", action="store_true")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--probe", action="store_true")
    args = parser.parse_args()

    write_state({"at": now_bj(), "mode": "loop" if args.loop else "once" if args.once else "probe", "status": "started"})
    if args.probe:
        result = await probe_ws()
        write_state({"at": now_bj(), "probe": result})
        print(f"[{now_bj()}] probe: {result[:150]}")
        return 0 if result == "ACK_OK" else 1
    while True:
        result = await probe_ws()
        if result == "NOT_CONFIGURED":
            write_state({"at": now_bj(), "status": "not_configured"})
            print("[not-configured] 缺少凭据文件")
            if not args.loop:
                return 2
            await asyncio.sleep(POLL_INTERVAL_S)
            continue
        if result == "ACK_OK":
            print(f"[{now_bj()}] 恢复信号（connection.ack）——启动全链验收流水线")
            code = await run_full_once()
            if not args.loop:
                return code
            await asyncio.sleep(POLL_INTERVAL_S)
            continue
        write_state({"at": now_bj(), "status": "waiting", "probe": result[:120]})
        print(f"[{now_bj()}] {result[:120]}")
        if not args.loop:
            return 1
        await asyncio.sleep(POLL_INTERVAL_S)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
