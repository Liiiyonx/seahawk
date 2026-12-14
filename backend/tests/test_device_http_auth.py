"""设备 HTTP 备用通道的验签、时间窗与防重放测试。"""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import events as events_api
from app.core.config import settings
from app.middleware.response import register_exception_handlers
from app.services.device_auth import (
    DeviceAuthError,
    compute_signature,
    reserve_device_request,
    verify_device_request,
)


SECRET = "test-device-secret-at-least-16-bytes"
DEVICE_ID = "CAM-HMAC-001"
EVENT_ID = "evt_hmac_001"
PATH = "/api/v1/events"
BODY = json.dumps(
    {
        "event_id": EVENT_ID,
        "device_id": DEVICE_ID,
        "device_type": "shore_camera",
        "timestamp": "2026-11-21T10:00:00+08:00",
        "location": {"lng": 119.6, "lat": 26.2},
        "detections": [],
        "aggregate": {
            "main_class": "foam",
            "count": 1,
            "max_confidence": 0.91,
        },
        "seq": 1,
    },
    separators=(",", ":"),
).encode()


def _signature(timestamp: str, body: bytes = BODY) -> str:
    return compute_signature(
        SECRET,
        method="POST",
        path=PATH,
        device_id=DEVICE_ID,
        timestamp=timestamp,
        event_id=EVENT_ID,
        body=body,
    )


def test_valid_signature_is_accepted() -> None:
    timestamp = "1763680800"
    verified = verify_device_request(
        {DEVICE_ID: SECRET},
        device_id=DEVICE_ID,
        timestamp=timestamp,
        signature=_signature(timestamp),
        method="POST",
        path=PATH,
        event_id=EVENT_ID,
        body=BODY,
        skew_seconds=300,
        now=int(timestamp),
    )
    assert verified.device_id == DEVICE_ID
    assert verified.signature_hex == _signature(timestamp)


def test_wrong_signature_body_and_expired_timestamp_are_rejected() -> None:
    timestamp = "1763680800"
    with pytest.raises(DeviceAuthError, match="签名无效"):
        verify_device_request(
            {DEVICE_ID: SECRET},
            device_id=DEVICE_ID,
            timestamp=timestamp,
            signature="0" * 64,
            method="POST",
            path=PATH,
            event_id=EVENT_ID,
            body=BODY,
            skew_seconds=300,
            now=int(timestamp),
        )
    with pytest.raises(DeviceAuthError, match="时间窗"):
        verify_device_request(
            {DEVICE_ID: SECRET},
            device_id=DEVICE_ID,
            timestamp=timestamp,
            signature=_signature(timestamp),
            method="POST",
            path=PATH,
            event_id=EVENT_ID,
            body=BODY,
            skew_seconds=300,
            now=int(timestamp) + 301,
        )


def test_replay_is_rejected_atomically() -> None:
    class FakeRedis:
        def __init__(self) -> None:
            self.keys: set[str] = set()

        async def set(self, key: str, value: str, **kwargs: object) -> bool:
            if key in self.keys:
                return False
            self.keys.add(key)
            return True

    timestamp = "1763680800"
    verified = verify_device_request(
        {DEVICE_ID: SECRET},
        device_id=DEVICE_ID,
        timestamp=timestamp,
        signature=_signature(timestamp),
        method="POST",
        path=PATH,
        event_id=EVENT_ID,
        body=BODY,
        skew_seconds=300,
        now=int(timestamp),
    )

    async def scenario() -> None:
        redis = FakeRedis()
        await reserve_device_request(redis, verified)
        with pytest.raises(DeviceAuthError, match="重放"):
            await reserve_device_request(redis, verified)

    asyncio.run(scenario())


def test_http_event_without_signature_headers_is_unauthorized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        settings,
        "device_http_hmac_keys",
        json.dumps({DEVICE_ID: SECRET}),
    )
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(events_api.router, prefix="/api/v1/events")
    client = TestClient(app)
    response = client.post(
        "/api/v1/events",
        content=BODY,
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 401
    assert "签名" in response.json()["message"]


def test_http_event_fails_closed_when_keys_are_not_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "device_http_hmac_keys", "")
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(events_api.router, prefix="/api/v1/events")
    client = TestClient(app)
    response = client.post(
        "/api/v1/events",
        content=BODY,
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 503
    assert "未配置" in response.json()["message"]
