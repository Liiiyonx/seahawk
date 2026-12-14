"""设备与机器人相关接口。"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import CurrentUser, require_authenticated
from app.core.exceptions import AppException, ApiResponse, ErrorCode, NotFoundError
from app.core.scope import ScopePolicy
from app.db.session import get_session
from app.repositories import DeviceRepository, TaskRepository
from app.schemas import DeviceOut
from app.services.dispatch import _parse_point

router = APIRouter()


def _stream_key(device) -> str:
    """返回 go2rtc 流 key；必须与 deploy/go2rtc/go2rtc.yaml 完全一致。"""
    if device.meta and device.meta.get("stream_key"):
        return str(device.meta["stream_key"]).strip()
    return str(device.device_id).strip()


def _stream_url(device, endpoint: str) -> str:
    """构造浏览器可达的视频地址。

    默认返回同源相对路径，由前端 Nginx 的 /stream/ 代理到 go2rtc。只有
    显式配置 STREAM_PUBLIC_BASE_URL 时才返回该基地址，避免把容器内的
    ``go2rtc:1984`` 暴露给浏览器。
    """
    key = quote(_stream_key(device), safe="")
    path = f"/stream/api/{endpoint}?src={key}"
    base = settings.stream_public_base_url.rstrip("/")
    return f"{base}{path}" if base else path


def _sanitize_meta(value):
    """递归移除设备元数据中的凭据和内部流密钥。"""
    sensitive_markers = (
        "password",
        "passwd",
        "secret",
        "token",
        "api_key",
        "apikey",
        "private_key",
        "authorization",
        "stream_key",
    )
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            normalized = str(key).lower().replace("-", "_")
            if any(marker in normalized for marker in sensitive_markers):
                continue
            cleaned[key] = _sanitize_meta(item)
        return cleaned
    if isinstance(value, list):
        return [_sanitize_meta(item) for item in value]
    return value


def _to_device_out(device, current_task_id: str | None = None) -> DeviceOut:
    point = _parse_point(device.location)
    lng, lat = point if point is not None else (None, None)

    meta = _sanitize_meta(dict(device.meta or {}))
    # ★ 机器人「当前任务」的单一真源是 t_task 里的活跃工单（与 /robots 同口径）。
    #   meta.current_task_id 只是派单那一刻写的快照 —— 任务终结后它不会自动清、
    #   多任务并存时又只记住最后一次写入，于是同一艘船在设备页与机器人接口
    #   显示两个不同的任务号。这里统一用派生值覆盖，两边永远一致。
    if device.device_type == "robot":
        if current_task_id:
            meta["current_task_id"] = current_task_id
        else:
            meta.pop("current_task_id", None)

    return DeviceOut(
        device_id=device.device_id,
        device_type=device.device_type,
        name=device.name,
        lng=lng,
        lat=lat,
        location_available=point is not None,
        status=device.status,
        last_heartbeat=device.last_heartbeat,
        stream_url=(
            _stream_url(device, "stream.flv")
            if device.device_type == "shore_camera"
            else device.stream_url
        ),
        meta=meta,
    )


@router.get("", response_model=ApiResponse[list], summary="设备列表")
async def list_devices(
    device_type: str | None = Query(None, description="shore_camera / drone / robot"),
    status: str | None = Query(None, description="online / offline / fault"),
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_authenticated),
):
    """查询设备列表（设备管理页数据源）。"""
    scope = ScopePolicy(user)
    devices = scope.filter_devices(
        await DeviceRepository(session).list_devices(
            device_type=device_type, status=status
        )
    )
    robot_ids = [d.device_id for d in devices if d.device_type == "robot"]
    current_tasks = await TaskRepository(session).latest_active_task_ids_by_robot(
        robot_ids
    )
    items = [
        _to_device_out(d, current_tasks.get(d.device_id)) for d in devices
    ]
    return ApiResponse.ok([i.model_dump() for i in items])


@router.get("/{device_id}", response_model=ApiResponse[DeviceOut], summary="设备详情")
async def get_device(
    device_id: str,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_authenticated),
):
    device = await DeviceRepository(session).get_by_device_id(device_id)
    if device is None:
        raise NotFoundError(f"设备 {device_id} 不存在", code=2001)
    ScopePolicy(user).assert_device(device)
    current_tasks = await TaskRepository(session).latest_active_task_ids_by_robot(
        [device_id] if device.device_type == "robot" else []
    )
    return ApiResponse.ok(
        _to_device_out(device, current_tasks.get(device.device_id))
    )


@router.get("/{device_id}/stream", response_model=ApiResponse[dict], summary="获取视频流地址")
async def get_stream_url(
    device_id: str,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_authenticated),
):
    """获取设备视频流播放地址。

    返回 go2rtc 转发地址；前端用 mpegts.js 播放 HTTP-FLV，
    或直接用 WebRTC（延迟更低）。
    """
    device = await DeviceRepository(session).get_by_device_id(device_id)
    if device is None:
        raise NotFoundError(f"设备 {device_id} 不存在", code=2001)
    ScopePolicy(user).assert_device(device)
    if device.device_type != "shore_camera":
        raise AppException(
            code=ErrorCode.PARAM_INVALID,
            message="该设备不是岸基摄像头，无视频流地址",
            http_status=400,
        )

    return ApiResponse.ok(
        {
            "device_id": device_id,
            "flv_url": _stream_url(device, "stream.flv"),
            "webrtc_url": _stream_url(device, "webrtc"),
            "hls_url": _stream_url(device, "stream.m3u8"),
        }
    )
