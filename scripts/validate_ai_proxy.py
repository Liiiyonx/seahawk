#!/usr/bin/env python3
"""Validate the backend AI proxy against a live AI HTTP service.

This is an integration check, not a production authentication test. Anonymous
requests are rejected before the authentication dependency is overridden for
the authenticated smoke calls. The override supplies a deterministic admin
identity so the proxy routes can be exercised without a database.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx


ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
OUT_DIR = ROOT / "artifacts" / "model-validation"
OUT_PATH = OUT_DIR / "backend-proxy.json"
AI_SERVICE_URL = os.environ.get("AI_SERVICE_URL", "http://127.0.0.1:18081")
DEFAULT_IMAGE = ROOT / "frontend" / "public" / "demo" / "beach-mixed-debris-4k.webp"
VALIDATION_IMAGE = Path(
    os.environ.get("AI_VALIDATION_IMAGE", str(DEFAULT_IMAGE))
).expanduser()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


async def main() -> int:
    os.environ["AI_SERVICE_URL"] = AI_SERVICE_URL
    os.environ.setdefault("APP_ENV", "development")
    os.environ.setdefault("BACKGROUND_WORKERS_ENABLED", "false")

    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))

    from app.core.deps import CurrentUser, get_current_user
    from app.main import app
    from app.services.ai.contracts import (
        AI_HEALTH_FIELDS,
        AI_PROXY_EXTRA_FIELDS,
    )

    manifest_path = ROOT / "ml" / "models" / "model_manifest.json"
    model_path = ROOT / "ml" / "models" / "best.onnx"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected_sha = str(manifest["artifact"]["sha256"]).strip().lower()
    actual_model_sha = _sha256_file(model_path)
    checks: list[dict[str, Any]] = []
    failures: list[str] = []

    def check(name: str, passed: bool, detail: Any) -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})
        if not passed:
            failures.append(f"{name}: {detail}")
        print(f"[{'PASS' if passed else 'FAIL'}] {name}")

    check(
        "manifest SHA matches ONNX artifact",
        expected_sha == actual_model_sha,
        {"declared": expected_sha, "actual": actual_model_sha},
    )
    check(
        "validation image exists",
        VALIDATION_IMAGE.is_file(),
        str(VALIDATION_IMAGE),
    )

    headers = {}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://backend.test",
        timeout=20.0,
    ) as client:
        unauth_response = await client.get("/api/v1/ai/model-status")
        check(
            "unauthenticated model-status is rejected",
            unauth_response.status_code == 401,
            {
                "status_code": unauth_response.status_code,
                "body": unauth_response.json(),
            },
        )
        unauth_detect = await client.post(
            "/api/v1/ai/detect",
            files={"file": ("demo.webp", VALIDATION_IMAGE.read_bytes(), "image/webp")},
        )
        check(
            "unauthenticated detect is rejected",
            unauth_detect.status_code == 401,
            {
                "status_code": unauth_detect.status_code,
                "body": unauth_detect.json(),
            },
        )

        async def override_authenticated() -> CurrentUser:
            return CurrentUser("model-acceptance", "admin", None)

        app.dependency_overrides[get_current_user] = override_authenticated
        try:
            status_response = await client.get(
                "/api/v1/ai/model-status",
                headers=headers,
            )
            detect_response = await client.post(
                "/api/v1/ai/detect",
                files={
                    "file": (
                        VALIDATION_IMAGE.name,
                        VALIDATION_IMAGE.read_bytes(),
                        "image/webp",
                    )
                },
                headers=headers,
            )
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    try:
        payload = status_response.json()
    except ValueError:
        payload = None

    check(
        "proxy status HTTP status is 200",
        status_response.status_code == 200,
        status_response.status_code,
    )
    check("proxy response is JSON object", isinstance(payload, dict), type(payload).__name__)

    body = payload if isinstance(payload, dict) else {}
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    check("proxy business code is 0", body.get("code") == 0, body.get("code"))
    check("proxy reports AI service reachable", data.get("reachable") is True, data.get("reachable"))
    check("proxy reports real mode", data.get("mode") == "real", data.get("mode"))
    check("proxy reports exactly litter class", data.get("classes") == ["litter"], data.get("classes"))
    check(
        "proxy reports strict manifest contract",
        data.get("manifest_contract") == "strict",
        data.get("manifest_contract"),
    )
    check(
        "proxy reports manifest SHA match",
        data.get("sha256_match") is True,
        data.get("sha256_match"),
    )
    check(
        "proxy reports expected model SHA",
        str(data.get("sha256") or "").lower() == expected_sha,
        {"expected": expected_sha, "actual": data.get("sha256")},
    )
    check(
        "proxy does not allow simulated output",
        data.get("simulated_allowed") is False,
        data.get("simulated_allowed"),
    )
    allowed_health_fields = set(AI_HEALTH_FIELDS) | set(AI_PROXY_EXTRA_FIELDS)
    unexpected_health_fields = sorted(set(data) - allowed_health_fields)
    check(
        "model-status data uses the health allowlist",
        not unexpected_health_fields,
        unexpected_health_fields,
    )
    forbidden_fields = {
        "manifest",
        "model_path",
        "manifest_path",
        "runtime_path",
        "control_token",
        "reload_token",
    }
    leaked_status_fields = sorted(forbidden_fields.intersection(data))
    check(
        "model-status does not expose internal control fields",
        not leaked_status_fields,
        leaked_status_fields,
    )
    status_text = status_response.text
    check(
        "model-status text does not expose absolute model paths",
        str(model_path) not in status_text
        and str(manifest_path) not in status_text
        and str(model_path.parent) not in status_text,
        "absolute paths absent",
    )

    try:
        detect_payload = detect_response.json()
    except ValueError:
        detect_payload = None
    check(
        "proxy detect HTTP status is 200",
        detect_response.status_code == 200,
        detect_response.status_code,
    )
    check(
        "proxy detect response is JSON object",
        isinstance(detect_payload, dict),
        type(detect_payload).__name__,
    )
    detect_body = detect_payload if isinstance(detect_payload, dict) else {}
    detect_data = (
        detect_body.get("data")
        if isinstance(detect_body.get("data"), dict)
        else {}
    )
    detect_items = (
        detect_data.get("detections")
        if isinstance(detect_data.get("detections"), list)
        else []
    )
    check("proxy detect business code is 0", detect_body.get("code") == 0, detect_body.get("code"))
    check("proxy detect reports real mode", detect_data.get("mode") == "real", detect_data.get("mode"))
    check("proxy detect reports not simulated", detect_data.get("simulated") is False, detect_data.get("simulated"))
    check(
        "proxy detect SHA matches manifest",
        str(detect_data.get("sha256") or "").lower() == expected_sha,
        {"expected": expected_sha, "actual": detect_data.get("sha256")},
    )
    check(
        "proxy detect returns at least one reviewable litter target",
        bool(detect_items),
        {"count": len(detect_items)},
    )
    mapping_errors = []
    for item in detect_items:
        if not isinstance(item, dict):
            mapping_errors.append({"item": item, "reason": "not an object"})
            continue
        if (
            item.get("model_class") != "litter"
            or item.get("main_class") != "other"
            or item.get("class") != "other"
            or item.get("class_mapping_rule")
            != "litter_to_other_review_required"
            or item.get("review_required") is not True
        ):
            mapping_errors.append(item)
    check(
        "every detection maps litter to other with review required",
        not mapping_errors,
        mapping_errors,
    )
    aggregate = (
        detect_data.get("aggregate")
        if isinstance(detect_data.get("aggregate"), dict)
        else {}
    )
    check(
        "proxy detect aggregate requires review",
        aggregate.get("review_required") is True
        and detect_data.get("review_required") is True,
        {
            "aggregate_review_required": aggregate.get("review_required"),
            "response_review_required": detect_data.get("review_required"),
        },
    )
    detect_text = detect_response.text
    detect_leaks = sorted(
        field for field in forbidden_fields if f'"{field}"' in detect_text
    )
    check(
        "proxy detect does not expose internal control fields",
        not detect_leaks,
        detect_leaks,
    )
    check(
        "proxy detect text does not expose absolute model paths",
        str(model_path) not in detect_text
        and str(manifest_path) not in detect_text
        and str(model_path.parent) not in detect_text,
        "absolute paths absent",
    )

    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "passed": not failures,
        "failure_count": len(failures),
        "failures": failures,
        "checks": checks,
        "ai_service_url": AI_SERVICE_URL,
        "request": {
            "methods": ["GET", "POST"],
            "paths": ["/api/v1/ai/model-status", "/api/v1/ai/detect"],
            "transport": "httpx.ASGITransport",
            "validation_image": str(VALIDATION_IMAGE),
        },
        "auth_override_used": True,
        "auth_override_scope": "acceptance process only",
        "unauthenticated_rejection_verified": any(
            item["name"] == "unauthenticated model-status is rejected"
            and item["passed"]
            for item in checks
        ),
        "production_auth_unchanged": True,
        "model_status_response": payload,
        "detect_response": detect_payload,
        "claim_boundary": (
            "Backend proxy integration only. The ONNX artifact natively emits "
            "litter and is mapped to other with mandatory review. This does not "
            "claim four-class ONNX accuracy, field accuracy, or Lianjiang "
            "deployment accuracy."
        ),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    _write_json(OUT_PATH, result)
    print(json.dumps({"passed": result["passed"], "output": str(OUT_PATH)}, ensure_ascii=False))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
