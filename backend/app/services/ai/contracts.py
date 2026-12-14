"""Shared safety contracts for the AI service and its backend proxy.

The AI process is intentionally usable both as ``app.services.ai.server`` in
the backend test suite and as ``ai.server`` in the standalone image. Keep this
module dependency-light so both import layouts behave identically.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

MAX_IMAGE_BYTES = 10 * 1024 * 1024

SUPPORTED_IMAGE_TYPES = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}

# Public health responses use an allowlist. Internal paths and raw manifests
# must never be forwarded just because an upstream service added a field.
AI_HEALTH_FIELDS = (
    "status",
    "mode",
    "simulated",
    "reason",
    "simulated_allowed",
    "backend",
    "model_version",
    "model_id",
    "artifact",
    "sha256",
    "classes",
    "input_size",
    "loaded_at",
    "manifest_contract",
    "manifest_sha256",
    "declared_sha256",
    "sha256_match",
)

AI_PROXY_EXTRA_FIELDS = ("reachable", "http_status")


class ImageUploadError(ValueError):
    """A request-body validation error with an explicit HTTP contract."""

    def __init__(self, *, status_code: int, code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def detect_image_media_type(content: bytes) -> str:
    """Return the actual supported image media type based on magic bytes."""
    if len(content) >= 3 and content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if (
        len(content) >= 12
        and content.startswith(b"RIFF")
        and content[8:12] == b"WEBP"
    ):
        return "image/webp"
    raise ImageUploadError(
        status_code=415,
        code=4002,
        message="仅支持 JPEG、PNG 或 WebP 图片",
    )


async def read_validated_image(
    upload: Any,
    *,
    max_bytes: int = MAX_IMAGE_BYTES,
) -> tuple[bytes, str]:
    """Read an upload with a hard byte cap and magic-byte validation.

    ``max_bytes + 1`` deliberately reads one extra byte so oversized requests
    can be rejected without buffering the rest of an untrusted stream.
    """
    if upload is None:
        raise ImageUploadError(
            status_code=400,
            code=4001,
            message="缺少图片文件",
        )
    content = await upload.read(max_bytes + 1)
    if not content:
        raise ImageUploadError(
            status_code=400,
            code=4001,
            message="上传内容为空",
        )
    if len(content) > max_bytes:
        raise ImageUploadError(
            status_code=413,
            code=4003,
            message=f"图片不能超过 {max_bytes // (1024 * 1024)} MiB",
        )
    media_type = detect_image_media_type(content)
    return content, media_type


def sanitize_ai_health(
    payload: Any,
    *,
    include_proxy_fields: bool = False,
) -> dict[str, Any]:
    """Copy only contracted health fields from an untrusted payload."""
    if not isinstance(payload, dict):
        return {}
    allowed = (
        AI_HEALTH_FIELDS + AI_PROXY_EXTRA_FIELDS
        if include_proxy_fields
        else AI_HEALTH_FIELDS
    )
    return {key: payload[key] for key in allowed if key in payload}


def resolve_model_file(
    model_root: str | Path,
    requested: str | None,
    *,
    default_path: str = "",
) -> Path:
    """Resolve a reload target without allowing directory or symlink escape."""
    root = Path(model_root).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("模型目录不可用")

    raw = str(requested or "").strip()
    if not raw and default_path:
        candidate = Path(default_path).expanduser().resolve(strict=True)
    else:
        if not raw:
            raise ValueError("未指定模型文件")
        relative = Path(raw.replace("\\", "/"))
        if (
            relative.is_absolute()
            or raw.startswith(("/", "\\"))
            or ":" in relative.parts[0]
            or any(part in {"", ".", ".."} for part in relative.parts)
        ):
            raise ValueError("模型路径必须是模型目录内的相对文件名")
        candidate = (root / relative).resolve(strict=True)

    if candidate.suffix.lower() != ".onnx":
        raise ValueError("只允许加载 .onnx 模型文件")
    if not candidate.is_file():
        raise ValueError("模型文件不存在")
    if not candidate.is_relative_to(root):
        raise ValueError("模型路径不得超出受控模型目录")
    return candidate
