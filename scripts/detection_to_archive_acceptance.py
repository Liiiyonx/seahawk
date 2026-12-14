"""真实检测到归档的端到端验收（E2，非现场证据）。

链路：
    真实 ONNX 推理 → 设备 HTTP 签名上报事件 → 人工复核批准
    → 统一派单 → 任务执行状态流转 → 打捞量/复核结果 → 事件归档
    → CSV 台账 + 审计日志

运行前提：
    - 后端已配置 DEVICE_HTTP_HMAC_KEYS，且包含 CAM-ANKAI-01；
    - AI 服务 /infer/health 为 real，模型 SHA 匹配；
    - 后端与 AI 服务地址由环境变量覆盖。

本脚本只推进业务状态，不控制真实机器人运动；边界写入 summary.json。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import shutil
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts" / "detection-to-archive"
BACKEND = os.getenv("SEASIGHT_E2E_BACKEND", "http://127.0.0.1:18001").rstrip("/")
AI = os.getenv("SEASIGHT_E2E_AI", "http://127.0.0.1:8081").rstrip("/")
IMAGE = ROOT / "frontend" / "public" / "demo" / "beach-mixed-debris-4k.webp"
DEVICE_ID = "CAM-ANKAI-01"
ADMIN = {"username": "admin", "password": "admin123456"}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def unwrap(response: httpx.Response, expected: int = 200) -> dict:
    if response.status_code != expected:
        raise AssertionError(
            f"{response.request.method} {response.request.url.path} "
            f"HTTP {response.status_code}: {response.text[:500]}"
        )
    payload = response.json()
    if payload.get("code") != 0:
        raise AssertionError(
            f"{response.request.method} {response.request.url.path} "
            f"业务失败: {payload.get('message')}"
        )
    return payload.get("data")


def login(client: httpx.Client, account: dict) -> str:
    data = unwrap(
        client.post("/api/v1/auth/login", json=account),
    )
    token = data.get("access_token")
    if not token:
        raise AssertionError("登录响应缺少 access_token")
    return token


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def device_key() -> str:
    raw = os.getenv("DEVICE_HTTP_HMAC_KEYS", "").strip()
    if not raw:
        raise SystemExit("DEVICE_HTTP_HMAC_KEYS 未设置：请先加载临时验收环境文件")
    keys = json.loads(raw)
    key = keys.get(DEVICE_ID)
    if not key:
        raise SystemExit(f"DEVICE_HTTP_HMAC_KEYS 未配置 {DEVICE_ID}")
    return key


def sign_event(body: bytes, timestamp: int, event_id: str) -> str:
    message = (
        "method=POST\n"
        f"path=/api/v1/events\n"
        f"device_id={DEVICE_ID}\n"
        f"timestamp={timestamp}\n"
        f"event_id={event_id}\n"
        f"body_sha256={sha256_bytes(body)}"
    ).encode("utf-8")
    return hmac.new(
        device_key().encode("utf-8"), message, hashlib.sha256
    ).hexdigest()


def transition_task(
    client: httpx.Client,
    token: str,
    task_id: str,
    status: str,
    **extra,
) -> dict:
    return unwrap(
        client.patch(
            f"/api/v1/tasks/{task_id}",
            headers=auth(token),
            json={"status": status, **extra},
        )
    )


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    detection_path = OUT / "latest-detection.json"
    event_path = OUT / "latest-event.json"
    review_path = OUT / "latest-review.json"
    task_path = OUT / "latest-task.json"
    audit_path = OUT / "latest-audit.json"
    csv_path = OUT / "latest-tasks.csv"
    image_copy = OUT / IMAGE.name
    summary_path = OUT / "latest-summary.json"

    if not IMAGE.exists():
        raise SystemExit(f"检测样本不存在：{IMAGE}")
    shutil.copy2(IMAGE, image_copy)
    image_sha = sha256_bytes(IMAGE.read_bytes())

    with httpx.Client(base_url=BACKEND, timeout=60.0, trust_env=False) as client:
        # 1) AI 健康：必须真实模式且 SHA 匹配
        ai_health = httpx.get(f"{AI}/infer/health", timeout=10.0).json()
        assert ai_health.get("mode") == "real", ai_health
        assert ai_health.get("simulated_allowed") is False, ai_health
        assert ai_health.get("sha256_match") is True, ai_health
        assert "litter" in (ai_health.get("classes") or []), ai_health

        admin_token = login(client, ADMIN)

        # 2) 真实 ONNX 检测（经后端受控代理）
        with IMAGE.open("rb") as f:
            detect = unwrap(
                client.post(
                    "/api/v1/ai/detect",
                    headers=auth(admin_token),
                    files={"file": (IMAGE.name, f, "image/webp")},
                )
            )
        detections = detect.get("detections") or []
        assert detections, "ONNX 未返回任何检测框"
        assert detect.get("mode") == "real", detect
        assert detect.get("simulated") is False, detect
        assert detect.get("sha256") == ai_health.get("sha256"), detect
        top = detections[0]
        assert top["model_class"] == "litter", top
        assert top["class"] == top["main_class"] == "other", top
        assert top["review_required"] is True, top
        detection_path.write_text(
            json.dumps(detect, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        # 3) 设备 HTTP 签名上报事件（真实生产入口）
        event_id = f"evt_e2e_{datetime.now():%Y%m%d%H%M%S}_{uuid.uuid4().hex[:8]}"
        seq = int(time.time() * 1000) % 2_000_000_000
        aggregate = detect["aggregate"]
        body_obj = {
            "event_id": event_id,
            "device_id": DEVICE_ID,
            "device_type": "shore_camera",
            "timestamp": now_iso(),
            "location": {"lng": 119.7605, "lat": 26.4198},
            "detections": [
                {
                    "class": item["class"],
                    "confidence": item["confidence"],
                    "bbox": item["bbox"],
                    "model_class": item["model_class"],
                }
                for item in detections
            ],
            "aggregate": {
                "main_class": aggregate["main_class"],
                "model_class": aggregate["model_class"],
                "count": aggregate["count"],
                "max_confidence": aggregate["max_confidence"],
            },
            "model_version": detect.get("model_version"),
            "seq": seq,
        }
        body = json.dumps(
            body_obj, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        ts = int(time.time())
        ingest = unwrap(
            client.post(
                "/api/v1/events",
                content=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Device-Id": DEVICE_ID,
                    "X-Device-Timestamp": str(ts),
                    "X-Device-Signature": sign_event(body, ts, event_id),
                },
            )
        )
        assert ingest["accepted"] is True, ingest
        assert ingest["event_id"] == event_id, ingest
        assert ingest["review_required"] is True, ingest
        assert ingest["model_class"] == "litter", ingest
        assert ingest["main_class"] == "other", ingest
        assert ingest["review_decision"] is None, ingest
        event_path.write_text(
            json.dumps(ingest, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        # 4) 人工复核批准 → 统一派单
        review = unwrap(
            client.post(
                f"/api/v1/events/{event_id}/review",
                headers=auth(admin_token),
                json={
                    "decision": "approved",
                    "note": "端到端验收：检测候选经人工复核确认，进入派单",
                },
            )
        )
        assert review["decision"] == "approved", review
        assert review["review_required"] is False, review
        assert review["task_id"], f"复核通过未派单：{review}"
        task_id = review["task_id"]
        review_path.write_text(
            json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        # 5) 任务执行：assigned → navigating → collecting → done
        task = unwrap(
            client.get(f"/api/v1/tasks/{task_id}", headers=auth(admin_token))
        )
        timeline = [{"status": task["status"], "label": task.get("status_label")}]
        assert task["event_id"] == event_id, task
        assert task["robot_id"], task
        for status in ("navigating", "collecting"):
            task = transition_task(client, admin_token, task_id, status)
            timeline.append(
                {"status": task["status"], "label": task.get("status_label")}
            )
            time.sleep(3)
        task = transition_task(
            client,
            admin_token,
            task_id,
            "done",
            collected_weight=12.5,
            review_result="confirmed",
            remark="端到端验收：打捞完成，人工复核确认清理",
        )
        timeline.append(
            {
                "status": task["status"],
                "label": task.get("status_label"),
                "collected_weight": str(task.get("collected_weight")),
                "review_result": task.get("review_result"),
            }
        )
        assert task["status"] == "done", task
        assert float(task["collected_weight"]) == 12.5, task
        assert task["review_result"] == "confirmed", task
        task_path.write_text(
            json.dumps(
                {"task": task, "timeline": timeline},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        # 6) 事件归档：任务完成 → 事件 resolved
        event = unwrap(
            client.get(f"/api/v1/events/{event_id}", headers=auth(admin_token))
        )
        assert event["status"] == "resolved", event
        assert event["review_decision"] == "approved", event

        # 7) CSV 台账
        csv_response = client.get(
            "/api/v1/tasks/export", headers=auth(admin_token)
        )
        assert csv_response.status_code == 200, csv_response.text[:300]
        csv_bytes = csv_response.content
        assert csv_bytes[:3] == b"\xef\xbb\xbf", "CSV 缺少 UTF-8 BOM"
        csv_text = csv_bytes.decode("utf-8-sig")
        assert task_id in csv_text, "CSV 未包含本次任务"
        assert "12.50" in csv_text, "CSV 未包含打捞量"
        assert "确认清理" in csv_text, "CSV 未包含复核结果"
        csv_path.write_bytes(csv_bytes)

        # 8) 审计：复核与状态流转
        audit = unwrap(
            client.get(
                "/api/v1/audit",
                headers=auth(admin_token),
                params={"page_size": 200},
            )
        )
        related = [
            item
            for item in audit["items"]
            if item.get("target_id") in {event_id, task_id}
            or event_id in (item.get("detail") or "")
        ]
        assert any(
            item["action"] == "event_review" and item["target_id"] == event_id
            for item in related
        ), "审计缺少 event_review"
        assert any(
            item["action"] == "task_status_update" and item["target_id"] == task_id
            for item in related
        ), "审计缺少 task_status_update"
        audit_path.write_text(
            json.dumps(related, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        # 9) 证据汇总
        summary = {
            "generated_at": now_iso(),
            "evidence_level": "E2",
            "mocked": False,
            "chain": [
                "real_onnx_detection",
                "signed_device_http_ingest",
                "human_event_review_approved",
                "unified_dispatch",
                "task_navigating_collecting_done",
                "task_review_confirmed",
                "event_resolved",
                "csv_export",
                "audit_trace",
            ],
            "state_transition_interval_seconds": 3,
            "ai": {
                "mode": ai_health["mode"],
                "model_version": ai_health["model_version"],
                "sha256": ai_health["sha256"],
                "classes": ai_health["classes"],
            },
            "image": {
                "path": str(IMAGE.relative_to(ROOT)),
                "sha256": image_sha,
                "bytes": IMAGE.stat().st_size,
            },
            "detection": {
                "count": len(detections),
                "top_model_class": top["model_class"],
                "top_main_class": top["main_class"],
                "top_confidence": top["confidence"],
                "review_required": top["review_required"],
                "mapping_rule": top.get("class_mapping_rule"),
                "mapping_version": top.get("class_mapping_version"),
            },
            "event": {
                "event_id": event_id,
                "device_id": DEVICE_ID,
                "seq": seq,
                "signed_http": True,
                "review_required": ingest["review_required"],
                "review_decision": event["review_decision"],
                "status": event["status"],
                "has_evidence": bool(event.get("has_evidence")),
            },
            "task": {
                "task_id": task_id,
                "robot_id": task["robot_id"],
                "timeline": timeline,
                "collected_weight_kg": float(task["collected_weight"]),
                "review_result": task["review_result"],
            },
            "artifacts": {
                "detection": str(detection_path.relative_to(ROOT)),
                "event": str(event_path.relative_to(ROOT)),
                "review": str(review_path.relative_to(ROOT)),
                "task": str(task_path.relative_to(ROOT)),
                "audit": str(audit_path.relative_to(ROOT)),
                "csv": str(csv_path.relative_to(ROOT)),
                "image": str(image_copy.relative_to(ROOT)),
            },
            "boundaries": [
                "检测输入为仓库内演示图的回放，不是现场摄像头实时画面。",
                "事件坐标借用 CAM-ANKAI-01 安装位置，不是由图像推断出的地理坐标。",
                "设备 HTTP 签名使用本地临时测试密钥；该密钥不在仓库内。",
                "任务执行与复核由平台 API 人工推进，未接入真实机器人运动控制与称重。",
                "MQTT 当前不可用；派单记录与业务状态真实落库，但机器人指令未实际送达。",
                "事件证据帧未留存：本机 MinIO 不可用，事件 has_evidence=false，本链路不伪造证据帧。",
            ],
        }
        summary_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        print(json.dumps({
            "ok": True,
            "event_id": event_id,
            "task_id": task_id,
            "robot_id": task["robot_id"],
            "event_status": event["status"],
            "summary": str(summary_path),
            "chain_steps": len(summary["chain"]),
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()