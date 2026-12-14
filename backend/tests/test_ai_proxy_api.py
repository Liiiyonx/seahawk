"""AI 代理接口的安全与类别映射契约。

这些测试不依赖真实模型或网络：outbound ``httpx.AsyncClient`` 由内存桩替代。
它们守住三条上线底线：
- 健康响应只允许白名单字段，内部路径和令牌不得穿透代理；
- ONNX 原生 ``litter`` 只能受控映射为 ``other`` 且强制复核；
- 未知类别必须整批失败，不能静默降级。
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import ai as ai_api
from app.core.config import settings
from app.core.deps import CurrentUser, get_current_user
from app.middleware.response import register_exception_handlers

API = "/api/v1/ai"
CONTROL_SECRET = "server-only-control-token-0123456789abcdef"


class FakeAIHTTP:
    """Minimal async-client double that records the proxy's outbound request."""

    def __init__(self) -> None:
        self.get_response = _json_response(503, {"code": 5001, "message": "not set"})
        self.post_response = _json_response(503, {"code": 5001, "message": "not set"})
        self.get_calls: list[dict[str, Any]] = []
        self.post_calls: list[dict[str, Any]] = []

    async def __aenter__(self) -> "FakeAIHTTP":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def get(self, url: str, **kwargs: Any) -> httpx.Response:
        self.get_calls.append({"url": url, **kwargs})
        return self.get_response

    async def post(self, url: str, **kwargs: Any) -> httpx.Response:
        self.post_calls.append({"url": url, **kwargs})
        return self.post_response


def _json_response(
    status_code: int,
    payload: dict[str, Any],
    *,
    method: str = "GET",
) -> httpx.Response:
    return httpx.Response(
        status_code,
        json=payload,
        request=httpx.Request(method, "http://ai-service.test"),
    )


@contextmanager
def _as_admin(app: FastAPI) -> Generator[None, None, None]:
    async def override_user() -> CurrentUser:
        return CurrentUser("ai-contract", "admin", None)

    app.dependency_overrides[get_current_user] = override_user
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def ai_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[FastAPI, TestClient, FakeAIHTTP], None, None]:
    fake = FakeAIHTTP()
    monkeypatch.setattr(ai_api.httpx, "AsyncClient", lambda **_kwargs: fake)

    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(ai_api.router, prefix=API)
    with TestClient(app) as client:
        yield app, client, fake


def _real_detection() -> dict[str, Any]:
    return {
        "class": "litter",
        "confidence": 0.81234,
        "bbox": [10.2, 20.8, 110.9, 220.1],
    }


def test_model_status_rejects_anonymous(ai_proxy: tuple[FastAPI, TestClient, FakeAIHTTP]) -> None:
    _app, client, fake = ai_proxy

    response = client.get(f"{API}/model-status")

    assert response.status_code == 401
    assert response.json()["code"] == 1003
    assert fake.get_calls == []


def test_model_status_uses_allowlist_and_keeps_top_level_contract(
    ai_proxy: tuple[FastAPI, TestClient, FakeAIHTTP],
) -> None:
    app, client, fake = ai_proxy
    fake.get_response = _json_response(
        200,
        {
            "status": "ok",
            "mode": "real",
            "simulated": False,
            "simulated_allowed": False,
            "backend": "onnxruntime:CPUExecutionProvider",
            "model_version": "onnx640-seed0-20261121",
            "model_id": "floatwaste-detector",
            "artifact": "best.onnx",
            "sha256": "a" * 64,
            "classes": ["litter"],
            "input_size": 640,
            "manifest_contract": "strict",
            "manifest_sha256": "b" * 64,
            "declared_sha256": "a" * 64,
            "sha256_match": True,
            "manifest": {"model_path": "/ml/models/best.onnx"},
            "model_path": "/ml/models/best.onnx",
            "manifest_path": "/ml/models/model_manifest.json",
            "runtime_path": "/app/ai/server.py",
            "control_token": CONTROL_SECRET,
        },
    )

    with _as_admin(app):
        response = client.get(f"{API}/model-status")

    assert response.status_code == 200
    body = response.json()
    data = body["data"]
    assert body["code"] == 0
    assert data["mode"] == "real"
    assert data["classes"] == ["litter"]
    assert data["manifest_contract"] == "strict"
    assert data["sha256_match"] is True
    assert data["reachable"] is True
    assert data["http_status"] == 200
    for forbidden in (
        "manifest",
        "model_path",
        "manifest_path",
        "runtime_path",
        "control_token",
    ):
        assert forbidden not in data
    assert CONTROL_SECRET not in response.text
    assert "/ml/models" not in response.text


def test_detect_proxy_maps_litter_to_other_and_requires_review(
    ai_proxy: tuple[FastAPI, TestClient, FakeAIHTTP],
) -> None:
    app, client, fake = ai_proxy
    fake.post_response = _json_response(
        200,
        {
            "code": 0,
            "message": "ok",
            "data": {
                "detections": [_real_detection()],
                "mode": "real",
                "simulated": False,
                "sha256": "a" * 64,
                "backend": "onnxruntime:CPUExecutionProvider",
                "elapsed_ms": 17.25,
                "model_version": "onnx640-seed0-20261121",
                "model_id": "floatwaste-detector",
                "manifest_path": "/ml/models/model_manifest.json",
            },
        },
        method="POST",
    )

    with _as_admin(app):
        response = client.post(
            f"{API}/detect",
            files={"file": ("demo.png", b"\x89PNG\r\n\x1a\nnot-a-full-image", "image/png")},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    data = body["data"]
    detection = data["detections"][0]
    assert detection == {
        "class": "other",
        "model_class": "litter",
        "main_class": "other",
        "confidence": 0.8123,
        "bbox": [10, 20, 110, 220],
        "class_mapping_rule": "litter_to_other_review_required",
        "class_mapping_version": "1",
        "review_required": True,
    }
    assert data["aggregate"]["main_class"] == "other"
    assert data["aggregate"]["model_class"] == "litter"
    assert data["aggregate"]["review_required"] is True
    assert data["review_required"] is True
    assert data["mode"] == "real"
    assert data["simulated"] is False
    assert "manifest_path" not in response.text
    assert fake.post_calls[0]["url"].endswith("/infer/detect")
    assert "X-AI-Control-Token" not in fake.post_calls[0].get("headers", {})


def test_detect_proxy_rejects_unknown_model_class_for_whole_batch(
    ai_proxy: tuple[FastAPI, TestClient, FakeAIHTTP],
) -> None:
    app, client, fake = ai_proxy
    fake.post_response = _json_response(
        200,
        {
            "code": 0,
            "message": "ok",
            "data": {
                "detections": [
                    _real_detection(),
                    {
                        "class": "unreviewed_future_class",
                        "confidence": 0.9,
                        "bbox": [1, 2, 30, 40],
                    },
                ],
                "mode": "real",
                "simulated": False,
            },
        },
        method="POST",
    )

    with _as_admin(app):
        response = client.post(
            f"{API}/detect",
            files={"file": ("demo.png", b"\x89PNG\r\n\x1a\nnot-a-full-image", "image/png")},
        )

    body = response.json()
    assert body["code"] == 5002
    assert "不支持的模型类别" in body["message"]
    assert body["data"] is None


def test_reload_keeps_control_token_server_side(
    ai_proxy: tuple[FastAPI, TestClient, FakeAIHTTP],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, client, fake = ai_proxy
    monkeypatch.setattr(settings, "ai_reload_token", CONTROL_SECRET)
    fake.post_response = _json_response(
        200,
        {
            "code": 0,
            "message": "模型已原子重载",
            "data": {
                "mode": "real",
                "backend": "onnxruntime:CPUExecutionProvider",
                "model_version": "onnx640-seed0-20261121",
                "sha256": "a" * 64,
                "artifact": "best.onnx",
                "model_path": "/ml/models/best.onnx",
                "manifest_path": "/ml/models/model_manifest.json",
                "control_token": CONTROL_SECRET,
            },
        },
        method="POST",
    )

    with _as_admin(app):
        response = client.post(f"{API}/model/reload", json={"model_path": "best.onnx"})

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    assert body["data"]["mode"] == "real"
    assert body["data"]["sha256"] == "a" * 64
    assert CONTROL_SECRET not in response.text
    assert "model_path" not in response.text
    assert "manifest_path" not in response.text
    outbound = fake.post_calls[0]
    assert outbound["url"].endswith("/infer/reload")
    assert outbound["headers"] == {"X-AI-Control-Token": CONTROL_SECRET}
    assert outbound["data"] == {"model_path": "best.onnx"}
