#!/usr/bin/env python3
"""R-NX-08 one-shot rerun: hosted AgentArts managed-agent Skill QA via WebSocket.

Rebuilds the invocation channel verified on 2026-10-02 (R-NX-08 record) on top
of Huawei's official ``managed_agents_client`` protocol:

    wss://<endpoint>/runtimes/<runtime_name>/ws
    headers: Authorization Bearer <Agent Identity API Key>,
             x-hw-agentarts-session-id / X-HW-AgentArts-Claw-User-Id /
             X-HW-AgentGateway-Chat-Id / Origin
    compression disabled; watchdog.initialized + connection.ack then chat.send.

Credentials are read from ``SEASIGHT_AGENTARTS_ENV`` (default
``D:/VeriCall_data/secrets/seasight_agentarts.env``, never committed) or the
process environment. Credential values are never included in evidence.

Evidence is written to a unique run directory and includes ``run_id``,
``session_id``, ``chat_id``, all frames and the final answer. A run only counts
as complete after a successful terminal frame with a non-empty answer that does
not contain a model/runtime error.

Usage:
    python scripts/rnx08_hosted_qa_run.py                # standard question
    python scripts/rnx08_hosted_qa_run.py --max-seconds 480
    python scripts/rnx08_hosted_qa_run.py --question "..."
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SECRET_ENV = os.environ.get(
    "SEASIGHT_AGENTARTS_ENV", "D:/VeriCall_data/secrets/seasight_agentarts.env"
)
STANDARD_QUESTION = (
    "连江县海漂垃圾治理中，岸基监控发现疑似漏油事件，"
    "请按照现有政策给出评估与处置建议，并给出证据链。"
)

EXIT_COMPLETED = 0
EXIT_INCOMPLETE = 1
EXIT_NOT_CONFIGURED = 2


def load_secret_env(path: str) -> dict[str, str]:
    values = {
        key: os.environ.get(key, "")
        for key in (
            "SEASIGHT_AGENTARTS_API_KEY",
            "SEASIGHT_AGENTARTS_ENDPOINT",
            "SEASIGHT_AGENTARTS_RUNTIME_NAME",
        )
    }
    env_path = Path(path)
    if not env_path.is_file():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        line = re.sub(r"^export\s+", "", line)
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key in values and not values[key]:
            values[key] = value.strip().strip('"').strip("'")
    return values


def mask(text: str) -> str:
    secret = os.environ.get("_RNX08_KEY", "")
    if secret and secret in text:
        return text.replace(secret, "***MASKED***")
    return text


async def run(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    import websockets

    env = load_secret_env(args.secret_env)
    api_key = env.get("SEASIGHT_AGENTARTS_API_KEY", "")
    endpoint = env.get("SEASIGHT_AGENTARTS_ENDPOINT", "")
    runtime_name = env.get("SEASIGHT_AGENTARTS_RUNTIME_NAME", "")
    if not (api_key and endpoint and runtime_name):
        print(
            "[not-configured] 密钥文件缺少 SEASIGHT_AGENTARTS_API_KEY / "
            "_ENDPOINT / _RUNTIME_NAME"
        )
        return EXIT_NOT_CONFIGURED, {}
    os.environ["_RNX08_KEY"] = api_key

    ws_url = f"wss://{endpoint}/runtimes/{runtime_name}/ws"
    run_id = args.run_id or str(uuid.uuid4())
    session_id = args.session_id or f"seasight-{args.acceptance_id.lower()}-{run_id}"
    chat_id = f"chat-{run_id}"
    user_id = "user_default"
    channel_id = "officeclaw"
    question = args.question or STANDARD_QUESTION
    route = args.route or "unspecified"
    started_at = datetime.now(timezone.utc).isoformat()

    headers = {
        "Authorization": f"Bearer {api_key}",
        "x-hw-agentarts-session-id": session_id,
        "X-HW-AgentArts-Claw-User-Id": user_id,
        "X-HW-AgentGateway-Chat-Id": chat_id,
        "Origin": "https://" + endpoint,
    }

    frames: list[dict[str, Any]] = []
    log: list[str] = []
    request_ids: list[str] = []
    reply = ""
    verdict = "not_completed"
    terminal_error = False
    close_reason = ""
    stage = "ack"

    def send_frame(frame: dict[str, Any]) -> str:
        return json.dumps(frame, ensure_ascii=False)

    try:
        try:
            ws = await websockets.connect(
                ws_url, additional_headers=headers, compression=None,
                open_timeout=30,
            )
        except TypeError:  # websockets<12
            ws = await websockets.connect(
                ws_url, extra_headers=headers, compression=None, open_timeout=30
            )
        log.append("ws open")
    except Exception as exc:
        error = mask(f"{type(exc).__name__}: {exc}")
        print(f"[failed] WebSocket 握手失败: {error}")
        summary = _summarize([], "", "not_completed", f"handshake: {error}", [])
        summary.update({
            "run_id": run_id,
            "session_id": session_id,
            "chat_id": chat_id,
            "request_ids": [],
            "acceptance_id": args.acceptance_id,
            "question": question,
            "route": route,
            "stage": "handshake",
            "error_type": type(exc).__name__,
            "started_at": started_at,
            "ended_at": datetime.now(timezone.utc).isoformat(),
            "ws_url_host": endpoint,
            "runtime_name": runtime_name,
        })
        return EXIT_INCOMPLETE, summary

    started = time.monotonic()

    async def deadline_left() -> float:
        return args.max_seconds - (time.monotonic() - started)

    async def receive_frame() -> str:
        remaining = await deadline_left()
        if remaining <= 0:
            raise TimeoutError
        return await asyncio.wait_for(ws.recv(), timeout=remaining)

    try:
        # 1) 等 connection.ack
        acked = False
        while True:
            try:
                raw = await receive_frame()
            except TimeoutError:
                break
            frame = json.loads(raw)
            frames.append(frame)
            if (
                frame.get("type") == "event"
                and frame.get("event") == "connection.ack"
            ):
                acked = True
                break
        if not acked:
            summary = _summarize(frames, reply, verdict, "no connection.ack within budget", log)
            summary.update({
                "run_id": run_id,
                "session_id": session_id,
                "chat_id": chat_id,
                "request_ids": request_ids,
                "acceptance_id": args.acceptance_id,
                "question": question,
                "route": route,
                "stage": "ack",
                "started_at": started_at,
                "ended_at": datetime.now(timezone.utc).isoformat(),
                "ws_url_host": endpoint,
                "runtime_name": runtime_name,
            })
            return EXIT_INCOMPLETE, summary
        log.append("ack -> send query")

        # 2) chat.send
        stage = "chat_send"
        request_id = str(uuid.uuid4())
        request_ids.append(request_id)
        await ws.send(send_frame({
            "request_id": request_id,
            "channel_id": channel_id,
            "session_id": session_id,
            "chat_id": chat_id,
            "req_method": "chat.send",
            "params": {"query": question, "mode": "agent.plan", "interactive_ask": True},
            "metadata": {"user_id": user_id, "run_id": run_id},
            "is_stream": True,
            "timestamp": time.time(),
        }))

        # 3) 收帧直到 chat.final/done/error 或预算耗尽
        stage = "chat"
        while True:
            try:
                raw = await receive_frame()
            except TimeoutError:
                close_reason = "budget exhausted"
                log.append("deadline hit")
                break
            try:
                frame = json.loads(raw)
            except json.JSONDecodeError:
                continue
            frames.append(frame)

            payload = frame.get("payload") or {}
            body = frame.get("body") or {}
            if frame.get("response_kind"):
                event = (
                    (body.get("result") or {}).get("event_type", "chat.final")
                    if frame.get("is_final")
                    else body.get("event_type", "chat.delta")
                )
                delta = body.get("delta")
                text = (
                    (body.get("result") or {}).get("content", "")
                    if frame.get("is_final")
                    else (delta if isinstance(delta, str) else "")
                )
                if frame.get("response_kind") == "e2a.error":
                    terminal_error = True
                    close_reason = str(body.get("message", "e2a error"))
                    log.append(f"e2a.error: {close_reason}")
                    break
            else:
                event = payload.get("event_type", "")
                text = payload.get("content", "")

            if frame.get("tag") == "TOOL_PERMISSION" and frame.get("decision") == "ASK":
                await ws.send(send_frame(
                    {**frame, "decision": "GRANT", "source": "user", "scope": "once"}
                ))
                log.append("tool permission granted")
                continue
            if event == "chat.ask_user_question":
                questions = payload.get("questions") or []
                options = (questions[0] if questions else {}).get("options") or []
                answer = options[0].get("label", "") if options else ""
                is_perm = payload.get("source", "permission_interrupt") == "permission_interrupt"
                await ws.send(send_frame({
                    "request_id": str(uuid.uuid4()),
                    "channel_id": channel_id,
                    "session_id": session_id,
                    "chat_id": chat_id,
                    "req_method": "chat.resume" if is_perm else "chat.user_answer",
                    "params": {
                        "request_id": payload.get("request_id", ""),
                        "answers": [{"selected_options": [answer]}],
                        "source": payload.get("source", "permission_interrupt"),
                    },
                    "metadata": {"user_id": user_id},
                    "is_stream": is_perm,
                    "timestamp": time.time(),
                }))
                log.append(f"ask_user answered: {answer[:40]}")
                continue

            if text and event in ("chat.delta", "chat.final"):
                reply += text
                print(text, end="", flush=True)
            if event in ("chat.final", "chat.done", "chat.error"):
                terminal_error = event == "chat.error"
                verdict = "completed" if reply.strip() and not terminal_error else "not_completed"
                log.append(f"terminal frame: {event}")
                break
            if frame.get("is_complete") or frame.get("type") == "done":
                verdict = "completed" if reply.strip() and not terminal_error else "not_completed"
                log.append("done frame")
                break
    except Exception as exc:  # noqa: BLE001
        close_reason = f"{type(exc).__name__}: {exc}"
        log.append(f"exception: {close_reason}")
    finally:
        try:
            await ws.close()
        except Exception:  # noqa: BLE001
            pass

    elapsed = round(time.monotonic() - started, 1)
    summary = _summarize(frames, reply, verdict, close_reason or f"closed after {elapsed}s", log)
    summary.update(
        {
            "run_id": run_id,
            "session_id": session_id,
            "chat_id": chat_id,
            "request_ids": request_ids,
            "acceptance_id": args.acceptance_id,
            "question": question,
            "route": route,
            "stage": stage,
            "started_at": started_at,
            "ended_at": datetime.now(timezone.utc).isoformat(),
            "duration_s": elapsed,
            "ws_url_host": endpoint,
            "runtime_name": runtime_name,
        }
    )
    return (EXIT_COMPLETED if verdict == "completed" else EXIT_INCOMPLETE), summary


def _summarize(
    frames: list[dict[str, Any]],
    reply: str,
    verdict: str,
    close_reason: str,
    log: list[str],
) -> dict[str, Any]:
    event_types: dict[str, int] = {}
    for frame in frames:
        kind = frame.get("type", "?")
        event = frame.get("event") or (frame.get("payload") or {}).get("event_type") or ""
        key = f"{kind}.{event}" if event else kind
        event_types[key] = event_types.get(key, 0) + 1
    model_error_pattern = any(
        marker in reply
        for marker in ("模型调用异常", "请求超时", "模型调用失败", "运行时异常", "sandbox 启动失败")
    )
    frame_error = any(
        frame.get("response_kind") == "e2a.error"
        or frame.get("type") == "error"
        or (frame.get("payload") or {}).get("event_type") == "chat.error"
        for frame in frames
    )
    if model_error_pattern or frame_error:
        verdict = "model_error"
    return {
        "ok": verdict == "completed",
        "verdict": verdict,
        "close_reason": close_reason,
        "frame_count": len(frames),
        "event_types": event_types,
        "answer": reply,
        "frames": frames,
        "log": log,
    }


def save_evidence(summary: dict[str, Any], out_dir: Path | None = None) -> Path:
    now = datetime.now(timezone.utc)
    if out_dir is None:
        date = now.strftime("%Y-%m-%d")
        run_stamp = now.strftime("%H%M%S")
        out_dir = (
            ROOT
            / "artifacts"
            / "nexent-platform-acceptance"
            / "evidence"
            / f"hosted-qa-{date}"
            / f"{run_stamp}-{summary.get('verdict', 'run')}"
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    frames_path = out_dir / "hosted-ws-run-frames.json"
    document = {
        "platform": "huawei-agentarts-hosted",
        "generated_at": now.isoformat(),
        **{k: v for k, v in summary.items()},
    }
    frames_path.write_text(
        mask(json.dumps(document, ensure_ascii=False, indent=1)), encoding="utf-8"
    )
    answer_path = out_dir / "hosted-ws-answer.txt"
    answer_path.write_text(
        mask(summary.get("answer", "")), encoding="utf-8"
    )
    return out_dir


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secret-env", default=DEFAULT_SECRET_ENV)
    parser.add_argument("--question", default="")
    parser.add_argument("--max-seconds", type=int, default=840)
    parser.add_argument("--acceptance-id", default="R-NX-08")
    parser.add_argument("--run-id", default="")
    parser.add_argument("--session-id", default="")
    parser.add_argument("--out-dir", default="")
    parser.add_argument("--route", choices=("a1", "vpc2"), default="")
    args = parser.parse_args()

    code, summary = asyncio.run(run(args))
    if not summary:
        return code
    out_dir = save_evidence(summary, Path(args.out_dir) if args.out_dir else None)
    print()
    print("=" * 46)
    print(f"verdict: {summary.get('verdict')}")
    print(f"frames: {summary.get('frame_count')} | duration: {summary.get('duration_s')}s")
    print(f"events: {summary.get('event_types')}")
    print(f"run_id: {summary.get('run_id')}")
    print(f"EVIDENCE_DIR={out_dir}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
