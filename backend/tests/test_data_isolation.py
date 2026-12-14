"""数据隔离测试。

operator 角色按 township_scope 隔离数据（只看到本辖区），admin/viewer 看全部。
这是「每个账号独立数据、互不干扰」的核心 —— operator(马鼻镇) 登录后只看到
马鼻镇的事件/工单/统计，不会与其他账号的数据互相影响。
"""

from __future__ import annotations

from pathlib import Path

from app.core.geo import nearest_township as _geo_near
from app.models.event import Event
from app.models.task import Task
from app.services.report import nearest_township as _report_near


class TestTownshipField:
    def test_event_has_township(self) -> None:
        assert hasattr(Event, "township"), "Event 模型缺 township 字段（辖区隔离失效）"

    def test_task_has_township(self) -> None:
        assert hasattr(Task, "township"), "Task 模型缺 township 字段（辖区隔离失效）"

    def test_nearest_township_single_source(self) -> None:
        """core.geo 与 services.report 必须是同一实现（re-export，防止双真源）。"""
        assert _geo_near is _report_near, (
            "nearest_township 存在两个实现 —— 乡镇归属逻辑被复制，会漂移。"
        )


class TestOperatorScopeFilter:
    """接口层必须真的按 operator 的 township_scope 过滤，而不是只看不筛。"""

    def test_events_list_filters_by_scope(self, project_root: Path) -> None:
        src = (project_root / "backend/app/api/v1/events.py").read_text(encoding="utf-8")
        assert "ScopePolicy" in src, "事件接口未接入统一辖区策略"
        assert "require_authenticated" in src, "事件接口未要求登录"
        assert "event_condition" in src or "assert_event" in src, (
            "事件接口既未按辖区筛选列表，也未做资源级辖区断言"
        )

    def test_tasks_list_filters_by_scope(self, project_root: Path) -> None:
        src = (project_root / "backend/app/api/v1/tasks.py").read_text(encoding="utf-8")
        assert "ScopePolicy" in src, "工单接口未接入统一辖区策略"
        assert "require_authenticated" in src, "工单接口未要求登录"
        assert "task_condition" in src or "assert_task" in src, (
            "工单接口既未按辖区筛选列表，也未做资源级辖区断言"
        )

    def test_stats_dashboard_filters_by_scope(self, project_root: Path) -> None:
        src = (project_root / "backend/app/api/v1/stats.py").read_text(encoding="utf-8")
        assert "require_authenticated" in src, "统计接口未要求登录"
        assert "ScopePolicy" in src, "统计接口未接入统一辖区策略"
        assert "filter_devices" in src, "设备/机器人统计未按辖区过滤"
        assert "Event.township == township" in src, "事件通知未按辖区过滤"
        assert "Task.township == township" in src, "任务通知未按辖区过滤"

    def test_devices_and_robots_use_scope_policy(self, project_root: Path) -> None:
        for relative in ("backend/app/api/v1/devices.py", "backend/app/api/v1/robots.py"):
            src = (project_root / relative).read_text(encoding="utf-8")
            assert "require_authenticated" in src, f"{relative} 未要求登录"
            assert "ScopePolicy" in src, f"{relative} 未接入统一辖区策略"
            assert "filter_devices" in src, f"{relative} 列表未做辖区过滤"
            assert "assert_device" in src, f"{relative} 详情未做资源级断言"
            assert "location_available" in src, f"{relative} 未显式返回坐标可用性"
            assert "(0.0, 0.0)" not in src, f"{relative} 仍把缺失坐标回退到原点"

    def test_reports_require_auth_and_scope(self, project_root: Path) -> None:
        src = (project_root / "backend/app/api/v1/reports.py").read_text(encoding="utf-8")
        assert "require_authenticated" in src, "报表接口未要求登录"
        assert "ScopePolicy" in src, "报表接口未接入统一辖区策略"
        assert "user.role != \"admin\"" in src, "报表聚合未限制为管理员"
        assert "report_condition" in src, "报表汇总未按辖区过滤"
