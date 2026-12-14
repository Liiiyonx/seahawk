"""机器人相关接口（实时状态监控）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, require_authenticated
from app.core.exceptions import ApiResponse, NotFoundError
from app.core.scope import ScopePolicy
from app.db.session import get_session
from app.repositories import DeviceRepository, TaskRepository
from app.schemas import RobotOut
from app.services.dispatch import _parse_point

router = APIRouter()


def _to_robot_out(device, current_task_id: str | None) -> RobotOut:
    point = _parse_point(device.location)
    lng, lat = point if point is not None else (None, None)
    meta = device.meta or {}
    bins = {}
    for key, value in (meta.get("bins") or {}).items():
        try:
            bins[str(key)] = float(value)
        except (TypeError, ValueError):
            continue

    raw_battery = meta.get("battery")
    try:
        battery = (
            int(raw_battery)
            if raw_battery is not None and raw_battery != ""
            else None
        )
    except (TypeError, ValueError, OverflowError):
        battery = None
    if battery is not None and not 0 <= battery <= 100:
        battery = None

    return RobotOut(
        robot_id=device.device_id,
        name=device.name,
        lng=lng,
        lat=lat,
        location_available=point is not None,
        status=device.status,
        battery=battery,
        bins=bins,
        current_task_id=current_task_id,
        last_heartbeat=device.last_heartbeat,
        chassis=str(meta.get("chassis") or "boat"),
    )


@router.get("", response_model=ApiResponse[list], summary="机器人列表与实时状态")
async def list_robots(
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_authenticated),
):
    """查询全部机器人状态（含电量、三仓占用、当前任务）。

    bins 是「打捞即粗分三仓」设计的软件侧落点——
    没有仓容数据，三仓设计在平台上就是空的。
    """
    devices = ScopePolicy(user).filter_devices(
        await DeviceRepository(session).list_robots()
    )
    current_tasks = await TaskRepository(session).latest_active_task_ids_by_robot(
        [device.device_id for device in devices]
    )
    items = [
        _to_robot_out(device, current_tasks.get(device.device_id))
        for device in devices
    ]

    return ApiResponse.ok([i.model_dump() for i in items])


@router.get("/{robot_id}", response_model=ApiResponse[RobotOut], summary="机器人详情")
async def get_robot(
    robot_id: str,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_authenticated),
):
    device = await DeviceRepository(session).get_robot_by_id(robot_id)
    if device is None:
        raise NotFoundError(f"机器人 {robot_id} 不存在", code=2001)
    ScopePolicy(user).assert_device(device)
    current_tasks = await TaskRepository(session).latest_active_task_ids_by_robot(
        [robot_id]
    )
    return ApiResponse.ok(
        _to_robot_out(device, current_tasks.get(robot_id))
    )
