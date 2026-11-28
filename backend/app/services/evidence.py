"""私有事件证据的受控读取。

业务库只保存对象存储内的相对 key。浏览器永远拿不到桶名、endpoint、
对象 key 或预签名 URL；所有读取都先经过 API 的登录与辖区校验，再由本
服务用服务端凭据读取，并施加路径、大小和图片格式白名单。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from minio import Minio
from minio.error import S3Error

from app.core.config import settings


class EvidenceError(ValueError):
    """证据读取失败的基础异常。"""


class EvidenceNotFound(EvidenceError):
    """对象不存在，或 key 不符合受控格式。"""


class EvidenceTooLarge(EvidenceError):
    """对象超过允许的证据图片大小。"""


class EvidenceUnavailable(EvidenceError):
    """对象存储暂时不可用。"""


@dataclass(frozen=True, slots=True)
class EvidencePayload:
    content: bytes
    media_type: str
    extension: str


_IMAGE_TYPES = (
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
)


def validate_evidence_key(key: str | None) -> str:
    """只接受对象存储内的相对 POSIX key。"""
    if not isinstance(key, str):
        raise EvidenceNotFound("证据不存在")
    normalized = key.strip()
    if (
        not normalized
        or len(normalized) > 512
        or "://" in normalized
        or normalized.startswith(("/", "\\"))
        or "\\" in normalized
        or "\x00" in normalized
    ):
        raise EvidenceNotFound("证据不存在")
    parts = normalized.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise EvidenceNotFound("证据不存在")
    return normalized


def sniff_image_type(content: bytes) -> tuple[str, str]:
    """按文件头识别允许的图片，不信任客户端声明的 Content-Type。"""
    for signature, media_type, extension in _IMAGE_TYPES:
        if content.startswith(signature):
            return media_type, extension
    if (
        len(content) >= 12
        and content[:4] == b"RIFF"
        and content[8:12] == b"WEBP"
    ):
        return "image/webp", "webp"
    raise EvidenceError("证据文件不是受支持的 JPEG、PNG 或 WebP 图片")


def _read_object_sync(key: str) -> EvidencePayload:
    """同步 SDK 调用必须在 ``asyncio.to_thread`` 中执行。"""
    client = Minio(
        settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=settings.minio_secure,
    )
    response = None
    try:
        response = client.get_object(settings.minio_bucket_events, key)
        declared = response.headers.get("Content-Length")
        if declared is not None:
            try:
                if int(declared) > settings.evidence_max_bytes:
                    raise EvidenceTooLarge("证据图片超过允许大小")
            except ValueError:
                pass
        content = response.read(settings.evidence_max_bytes + 1)
        if len(content) > settings.evidence_max_bytes:
            raise EvidenceTooLarge("证据图片超过允许大小")
        if not content:
            raise EvidenceNotFound("证据不存在")
        media_type, extension = sniff_image_type(content)
        return EvidencePayload(content, media_type, extension)
    except S3Error as exc:
        if exc.code in {"NoSuchKey", "NoSuchBucket", "NoSuchObject"}:
            raise EvidenceNotFound("证据不存在") from exc
        raise EvidenceUnavailable("证据存储暂时不可用") from exc
    except EvidenceError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise EvidenceUnavailable("证据存储暂时不可用") from exc
    finally:
        if response is not None:
            try:
                response.close()
            finally:
                response.release_conn()


async def read_evidence(key: str | None) -> EvidencePayload:
    """异步读取一条受控证据。"""
    safe_key = validate_evidence_key(key)
    return await asyncio.to_thread(_read_object_sync, safe_key)
