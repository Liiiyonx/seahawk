"""设备 HTTP 上报认证与防重放。

HTTP 是 MQTT 主通道之外的备用入口。设备使用独立密钥对原始请求体签名，
服务端在解析业务对象前完成验签；验签通过后再用 Redis SET NX EX 原子
占用一次性 nonce。任何一步基础设施不可用都失败关闭。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Mapping

from redis.asyncio import Redis


class DeviceAuthError(Exception):
    """设备请求认证失败；``reason`` 不含密钥或签名原文。"""

    def __init__(self, reason: str, *, http_status: int = 401) -> None:
        self.reason = reason
        self.http_status = http_status
        super().__init__(reason)


@dataclass(frozen=True)
class VerifiedDevice:
    device_id: str
    timestamp: int
    signature_hex: str
    skew_seconds: int


def parse_device_keys(raw: str) -> dict[str, str]:
    """解析私有配置中的设备密钥 JSON，并拒绝空/过短密钥。"""
    text = (raw or "").strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DeviceAuthError(
            "设备 HTTP 签名密钥配置不是有效 JSON",
            http_status=503,
        ) from exc
    if not isinstance(data, dict):
        raise DeviceAuthError(
            "设备 HTTP 签名密钥配置必须是 JSON 对象",
            http_status=503,
        )

    keys: dict[str, str] = {}
    for device_id, secret in data.items():
        if not isinstance(device_id, str) or not device_id.strip():
            raise DeviceAuthError("设备 HTTP 密钥包含空设备号", http_status=503)
        if not isinstance(secret, str) or len(secret.encode("utf-8")) < 16:
            raise DeviceAuthError(
                f"设备 {device_id} 的 HTTP 密钥长度不足 16 字节",
                http_status=503,
            )
        keys[device_id.strip()] = secret
    return keys


def build_signature_message(
    *,
    method: str,
    path: str,
    device_id: str,
    timestamp: str,
    event_id: str,
    body: bytes,
) -> bytes:
    """构造稳定的待签名字节串。

    行分隔且每项都有固定字段名，避免简单拼接产生歧义。
    """
    body_sha256 = hashlib.sha256(body).hexdigest()
    return (
        f"method={method.upper()}\n"
        f"path={path}\n"
        f"device_id={device_id}\n"
        f"timestamp={timestamp}\n"
        f"event_id={event_id}\n"
        f"body_sha256={body_sha256}"
    ).encode("utf-8")


def compute_signature(
    secret: str,
    *,
    method: str,
    path: str,
    device_id: str,
    timestamp: str,
    event_id: str,
    body: bytes,
) -> str:
    message = build_signature_message(
        method=method,
        path=path,
        device_id=device_id,
        timestamp=timestamp,
        event_id=event_id,
        body=body,
    )
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def verify_device_request(
    keys: Mapping[str, str],
    *,
    device_id: str | None,
    timestamp: str | None,
    signature: str | None,
    method: str,
    path: str,
    event_id: str,
    body: bytes,
    skew_seconds: int,
    now: int | None = None,
) -> VerifiedDevice:
    if not device_id or not timestamp or not signature:
        raise DeviceAuthError("缺少设备签名请求头")
    if device_id not in keys:
        raise DeviceAuthError("设备号未配置 HTTP 上报密钥")

    try:
        timestamp_int = int(timestamp)
    except ValueError as exc:
        raise DeviceAuthError("设备时间戳格式无效") from exc

    current = int(time.time()) if now is None else int(now)
    if abs(current - timestamp_int) > skew_seconds:
        raise DeviceAuthError("设备请求时间戳超出允许时间窗")

    supplied = signature.strip()
    if supplied.lower().startswith("sha256="):
        supplied = supplied[7:]
    expected = compute_signature(
        keys[device_id],
        method=method,
        path=path,
        device_id=device_id,
        timestamp=str(timestamp_int),
        event_id=event_id,
        body=body,
    )
    if not hmac.compare_digest(supplied.lower(), expected):
        raise DeviceAuthError("设备请求签名无效")

    return VerifiedDevice(
        device_id=device_id,
        timestamp=timestamp_int,
        signature_hex=expected,
        skew_seconds=skew_seconds,
    )


async def reserve_device_request(
    redis: Redis,
    verified: VerifiedDevice,
) -> None:
    """原子占用 nonce；相同签名在时间窗内第二次出现即判重放。"""
    digest = hashlib.sha256(
        f"{verified.device_id}:{verified.signature_hex}".encode("utf-8")
    ).hexdigest()
    key = f"device:http:nonce:{digest}"
    try:
        accepted = await redis.set(
            key,
            "1",
            nx=True,
            ex=max(verified.skew_seconds * 2, 60),
        )
    except Exception as exc:  # noqa: BLE001
        raise DeviceAuthError(
            "设备防重放存储不可用，HTTP 上报入口已关闭",
            http_status=503,
        ) from exc
    if not accepted:
        raise DeviceAuthError("重复的设备请求（疑似重放）")
