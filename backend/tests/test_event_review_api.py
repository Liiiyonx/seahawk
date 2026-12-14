"""Event detail, private evidence, and human-review API contracts.

These tests use an in-memory repository fixture instead of PostgreSQL/MinIO so
the security and state-machine contracts remain runnable on every developer
machine. The assertions cover the API boundary rather than repository SQL.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import events as events_api
from app.core.deps import CurrentUser, get_current_user
from app.db.session import get_session
from app.middleware.response import register_exception_handlers
from app.models.event import Event, EventStatus
from app.repositories import EventRepository
from app.services.evidence import EvidencePayload


def make_event(**overrides: Any) -> Event:
    fields: dict[str, Any] = {
        "event_id": "evt_review_001",
        "device_id": "shore-cam-01",
        "event_time": datetime(2026, 11, 22, 8, 0, tzinfo=timezone.utc),
        "location": "SRID=4326;POINT(120.12 26.35)",
        "main_class": "foam",
        "det_count": 1,
        "max_confidence": Decimal("0.91"),
        "evidence_key": "events/2026/11/22/evt_review_001.webp",
        "model_version": "onnx640-seed0-20261121",
        "model_class": "litter",
        "class_mapping_rule": "litter_to_other_review_required",
        "class_mapping_version": "2026-11-22.1",
        "review_required": True,
        "reviewed_by": None,
        "reviewed_at": None,
        "review_note": None,
        "review_decision": None,
        "seq": 7,
        "status": EventStatus.NEW,
        "township": "马鼻镇",
        "created_at": datetime(2026, 11, 22, 8, 0, 1, tzinfo=timezone.utc),
    }
    fields.update(overrides)
    return Event(**fields)


class FakeSession:
    def __init__(self, event: Event) -> None:
        self.event = event
        self.added: list[Any] = []
        self.commits = 0
        self.flushes = 0

    def add(self, value: Any) -> None:
        self.added.append(value)

    async def flush(self) -> None:
        self.flushes += 1

    async def commit(self) -> None:
        self.commits += 1


@pytest.fixture
def review_client(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[TestClient, dict[str, Any], Event, FakeSession]:
    event = make_event()
    session = FakeSession(event)
    state: dict[str, Any] = {
        "user": CurrentUser("admin", "admin", None),
        "list_calls": [],
    }

    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(events_api.router, prefix="/events")

    async def override_session():
        yield session

    async def override_user() -> CurrentUser:
        return state["user"]

    async def get_event(_self: EventRepository, _event_id: str) -> Event:
        return state["event"]

    async def get_event_for_update(
        _self: EventRepository, _event_id: str
    ) -> Event:
        return state["event"]

    async def list_events(_self: EventRepository, **kwargs: Any):
        state["list_calls"].append(kwargs)
        return [state["event"]], 1

    monkeypatch.setattr(EventRepository, "get_by_event_id", get_event)
    monkeypatch.setattr(
        EventRepository, "get_by_event_id_for_update", get_event_for_update
    )
    monkeypatch.setattr(EventRepository, "list_events", list_events)
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_current_user] = override_user

    state["event"] = event
    with TestClient(app) as client:
        yield client, state, event, session


def set_user(
    state: dict[str, Any],
    *,
    role: str,
    username: str | None = None,
    township_scope: str | None = None,
) -> None:
    state["user"] = CurrentUser(
        username or role,
        role,
        township_scope,
    )


class TestEventDetailAndPrivateEvidence:
    def test_detail_returns_review_fields_but_not_object_key(
        self,
        review_client: tuple[TestClient, dict[str, Any], Event, FakeSession],
    ) -> None:
        client, _, event, _ = review_client
        response = client.get(f"/events/{event.event_id}")

        assert response.status_code == 200
        data = response.json()["data"]
        assert data["event_id"] == event.event_id
        assert data["lng"] == pytest.approx(120.12)
        assert data["lat"] == pytest.approx(26.35)
        assert data["review_required"] is True
        assert data["model_class"] == "litter"
        assert data["class_mapping_rule"] == "litter_to_other_review_required"
        assert data["has_evidence"] is True
        assert "evidence_key" not in data
        assert "evidence_url" not in data

    def test_list_and_detail_use_the_same_review_state(
        self,
        review_client: tuple[TestClient, dict[str, Any], Event, FakeSession],
    ) -> None:
        client, state, event, _ = review_client
        event.review_required = False
        event.review_decision = "approved"
        event.reviewed_by = "operator-a"
        event.review_note = "人工确认"

        detail = client.get(f"/events/{event.event_id}").json()["data"]
        listing = client.get("/events").json()["data"]["items"][0]

        keys = (
            "review_required",
            "review_decision",
            "reviewed_by",
            "review_note",
            "status",
            "main_class",
        )
        for key in keys:
            assert listing[key] == detail[key]
        assert state["list_calls"][0]["township"] is None

    def test_evidence_has_private_cache_and_content_security_headers(
        self,
        review_client: tuple[TestClient, dict[str, Any], Event, FakeSession],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        client, _, event, _ = review_client
        content = b"RIFF\x10\x00\x00\x00WEBPvalidation"
        seen: list[str | None] = []

        async def fake_read(key: str | None) -> EvidencePayload:
            seen.append(key)
            return EvidencePayload(content, "image/webp", "webp")

        monkeypatch.setattr(events_api, "read_evidence", fake_read)
        response = client.get(f"/events/{event.event_id}/evidence")

        assert response.status_code == 200
        assert response.content == content
        assert response.headers["content-type"] == "image/webp"
        assert response.headers["cache-control"] == "private, no-store, max-age=0"
        assert response.headers["content-security-policy"] == "default-src 'none'"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["content-disposition"] == 'inline; filename="event.webp"'
        assert seen == [event.evidence_key]
        assert "events/2026" not in response.text

    def test_evidence_requires_auth_and_respects_operator_scope(
        self,
        review_client: tuple[TestClient, dict[str, Any], Event, FakeSession],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        client, state, event, _ = review_client

        async def fake_read(_key: str | None) -> EvidencePayload:
            return EvidencePayload(b"\xff\xd8\xfftest", "image/jpeg", "jpg")

        monkeypatch.setattr(events_api, "read_evidence", fake_read)
        path = f"/events/{event.event_id}/evidence"

        set_user(state, role="viewer", username="anonymous")
        assert client.get(path).status_code == 401

        set_user(
            state,
            role="operator",
            username="operator-b",
            township_scope="黄岐镇",
        )
        assert client.get(path).status_code == 403

        set_user(
            state,
            role="operator",
            username="operator-a",
            township_scope="马鼻镇",
        )
        assert client.get(path).status_code == 200

    def test_event_without_evidence_is_not_proxied(
        self,
        review_client: tuple[TestClient, dict[str, Any], Event, FakeSession],
    ) -> None:
        client, _, event, _ = review_client
        event.evidence_key = None

        response = client.get(f"/events/{event.event_id}/evidence")
        assert response.status_code == 404


class TestEventReviewAuthorization:
    @pytest.mark.parametrize("role", ["viewer", "approver"])
    def test_read_only_roles_cannot_review(
        self,
        review_client: tuple[TestClient, dict[str, Any], Event, FakeSession],
        role: str,
    ) -> None:
        client, state, event, session = review_client
        set_user(state, role=role)

        response = client.post(
            f"/events/{event.event_id}/review",
            json={"decision": "approved", "note": "不应生效"},
        )

        assert response.status_code == 403
        assert event.review_required is True
        assert session.commits == 0
        assert session.added == []

    def test_anonymous_cannot_review(
        self,
        review_client: tuple[TestClient, dict[str, Any], Event, FakeSession],
    ) -> None:
        client, state, event, _ = review_client
        set_user(state, role="viewer", username="anonymous")

        response = client.post(
            f"/events/{event.event_id}/review",
            json={"decision": "rejected"},
        )
        assert response.status_code == 401
        assert event.review_required is True

    def test_operator_cannot_review_another_township(
        self,
        review_client: tuple[TestClient, dict[str, Any], Event, FakeSession],
    ) -> None:
        client, state, event, _ = review_client
        set_user(
            state,
            role="operator",
            username="operator-b",
            township_scope="黄岐镇",
        )

        response = client.post(
            f"/events/{event.event_id}/review",
            json={"decision": "rejected"},
        )
        assert response.status_code == 403
        assert event.review_required is True
        assert event.review_decision is None

    def test_operator_can_review_own_township(
        self,
        review_client: tuple[TestClient, dict[str, Any], Event, FakeSession],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        client, state, event, _ = review_client
        set_user(
            state,
            role="operator",
            username="operator-a",
            township_scope="马鼻镇",
        )

        async def no_task(_event_id: str):
            return None

        monkeypatch.setattr("app.mqtt.handlers._try_dispatch", no_task)
        response = client.post(
            f"/events/{event.event_id}/review",
            json={"decision": "rejected", "note": "  误报  "},
        )

        assert response.status_code == 200
        data = response.json()["data"]
        assert data["reviewed_by"] == "operator-a"
        assert data["review_note"] == "误报"


class TestEventReviewStateMachine:
    def test_approval_is_idempotent_and_opposite_decision_conflicts(
        self,
        review_client: tuple[TestClient, dict[str, Any], Event, FakeSession],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        client, _, event, session = review_client
        dispatch_calls: list[str] = []

        async def dispatched(event_id: str):
            dispatch_calls.append(event_id)
            return SimpleNamespace(task_id="tsk_review_001")

        monkeypatch.setattr("app.mqtt.handlers._try_dispatch", dispatched)
        path = f"/events/{event.event_id}/review"
        payload = {"decision": "approved", "note": "模型类别可信"}

        first = client.post(path, json=payload)
        second = client.post(path, json=payload)
        conflict = client.post(path, json={"decision": "rejected"})

        assert first.status_code == 200
        assert first.json()["data"]["task_id"] == "tsk_review_001"
        assert second.status_code == 200
        assert second.json()["data"]["decision"] == "approved"
        assert conflict.status_code == 409
        assert event.review_required is False
        assert event.review_decision == "approved"
        assert event.status == EventStatus.NEW
        assert dispatch_calls == [event.event_id]
        assert session.commits == 1

        actions = [row.action for row in session.added if hasattr(row, "action")]
        assert actions == ["event_review"]

    def test_rejection_ignores_event_without_dispatch(
        self,
        review_client: tuple[TestClient, dict[str, Any], Event, FakeSession],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        client, _, event, session = review_client

        async def must_not_dispatch(_event_id: str):
            raise AssertionError("rejected event must not be dispatched")

        monkeypatch.setattr("app.mqtt.handlers._try_dispatch", must_not_dispatch)
        response = client.post(
            f"/events/{event.event_id}/review",
            json={"decision": "rejected", "note": "聚合类别错误"},
        )

        assert response.status_code == 200
        assert response.json()["data"]["status"] == EventStatus.IGNORED
        assert response.json()["data"]["task_id"] is None
        assert event.status == EventStatus.IGNORED
        assert event.review_required is False
        assert event.review_decision == "rejected"
        assert session.commits == 1

    def test_approval_still_obeys_unified_dispatch_gate(
        self,
        review_client: tuple[TestClient, dict[str, Any], Event, FakeSession],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        client, _, event, _ = review_client
        event.main_class = "other"
        calls: list[str] = []

        async def gated_dispatch(event_id: str):
            calls.append(event_id)
            return None

        monkeypatch.setattr("app.mqtt.handlers._try_dispatch", gated_dispatch)
        response = client.post(
            f"/events/{event.event_id}/review",
            json={"decision": "approved"},
        )

        assert response.status_code == 200
        assert response.json()["data"]["task_id"] is None
        assert event.status == EventStatus.NEW
        assert calls == [event.event_id]

    def test_review_required_event_cannot_bypass_review_via_status_patch(
        self,
        review_client: tuple[TestClient, dict[str, Any], Event, FakeSession],
    ) -> None:
        client, _, event, session = review_client

        response = client.patch(
            f"/events/{event.event_id}",
            json={"status": "ignored"},
        )

        assert response.status_code == 409
        assert "人工复核" in response.json()["message"]
        assert event.status == EventStatus.NEW
        assert event.review_required is True
        assert session.commits == 0

    def test_normal_status_update_records_audit(
        self,
        review_client: tuple[TestClient, dict[str, Any], Event, FakeSession],
    ) -> None:
        client, _, event, session = review_client
        event.review_required = False

        response = client.patch(
            f"/events/{event.event_id}",
            json={"status": "ignored"},
        )

        assert response.status_code == 200
        assert event.status == EventStatus.IGNORED
        actions = [row.action for row in session.added if hasattr(row, "action")]
        assert actions == ["event_status_update"]
