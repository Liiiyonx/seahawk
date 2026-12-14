"""统一的数据辖区策略。

角色语义：
- admin / viewer / approver：登录后全局只读；
- operator：必须绑定 township_scope，只能读写本辖区；
- 匿名：业务接口由 ``require_authenticated`` 统一拒绝。

所有详情、列表、导出、写入和聚合都应经过本策略。只过滤列表并不能
阻止用户直接请求详情，因此资源级断言也是必需的第二道防线。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.sql.elements import ColumnElement

from app.core.deps import CurrentUser
from app.core.exceptions import AppException, ErrorCode
from app.core.geo import nearest_township
from app.models.device import Device
from app.models.event import Event
from app.models.misc import ReportDaily
from app.models.task import Task


class ScopePolicy:
    """把当前用户身份转换为可复用的查询条件与资源断言。"""

    GLOBAL_READ_ROLES = frozenset({"admin", "viewer", "approver"})

    def __init__(self, user: CurrentUser) -> None:
        self.user = user

    @property
    def is_operator(self) -> bool:
        return self.user.role == "operator"

    @property
    def township(self) -> str | None:
        """operator 的辖区；其他角色返回 None 表示全局。"""
        if not self.is_operator:
            return None
        value = (self.user.township_scope or "").strip()
        if not value:
            raise AppException(
                code=ErrorCode.FORBIDDEN,
                message="操作员账号未绑定辖区，禁止访问业务数据",
                http_status=403,
            )
        return value

    def event_condition(self) -> ColumnElement[bool] | None:
        township = self.township
        return Event.township == township if township else None

    def task_condition(self) -> ColumnElement[bool] | None:
        township = self.township
        return Task.township == township if township else None

    def report_condition(self) -> ColumnElement[bool] | None:
        township = self.township
        return ReportDaily.township == township if township else None

    def assert_event(self, event: Event) -> None:
        self.assert_township(event.township, resource="事件")

    def assert_task(self, task: Task) -> None:
        self.assert_township(task.township, resource="任务")

    def assert_township(self, township: str | None, *, resource: str) -> None:
        if not self.is_operator:
            return
        if not township or township != self.township:
            raise AppException(
                code=ErrorCode.FORBIDDEN,
                message=f"operator 无权访问其他辖区的{resource}",
                http_status=403,
            )

    def location_township(self, lng: float | None, lat: float | None) -> str | None:
        if lng is None or lat is None:
            return None
        return nearest_township(lng, lat)

    def assert_location(self, lng: float | None, lat: float | None) -> None:
        if not self.is_operator:
            return
        if lng is None or lat is None:
            raise AppException(
                code=ErrorCode.FORBIDDEN,
                message="目标坐标缺失，无法校验辖区",
                http_status=403,
            )
        self.assert_township(
            nearest_township(lng, lat),
            resource="坐标",
        )

    def device_township(self, device: Device) -> str | None:
        from app.services.dispatch import _parse_point

        point = _parse_point(device.location)
        return self.location_township(*point) if point is not None else None

    def allows_device(self, device: Device) -> bool:
        return not self.is_operator or self.device_township(device) == self.township

    def assert_device(self, device: Device) -> None:
        """校验设备资源；无坐标设备对 operator 同样拒绝。"""
        if not self.is_operator:
            return
        if not self.allows_device(device):
            raise AppException(
                code=ErrorCode.FORBIDDEN,
                message="operator 无权访问其他辖区的设备",
                http_status=403,
            )

    def filter_devices(self, devices: list[Device]) -> list[Device]:
        if not self.is_operator:
            return devices
        return [device for device in devices if self.allows_device(device)]

    def scope_metadata(self) -> dict[str, Any]:
        """供 API 状态栏说明当前数据可见范围。"""
        return {
            "role": self.user.role,
            "scope": self.township if self.is_operator else "global",
            "read_all": not self.is_operator,
        }
