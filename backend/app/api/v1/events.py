"""事件相关接口。"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import CurrentUser, get_redis_dep, require_authenticated, require_operator
from app.core.scope import ScopePolicy
from app.db.session import get_session
from app.core.exceptions import (
    ApiResponse,
    AppException,
    ConflictError,
    ErrorCode,
    NotFoundError,
)
from app.models.event import EventStatus, WasteClass
from app.repositories import EventRepository
from app.schemas import (
    EventIngest,
    EventIngestResult,
    EventOut,
    EventReviewRequest,
    EventReviewResult,
    EventStatusUpdate,
)
from app.services.audit import record_audit
from app.services.event import EventService
from app.services.device_auth import (
    DeviceAuthError,
    parse_device_keys,
    reserve_device_request,
    verify_device_request,
)
from app.services.dispatch import _parse_point
from app.services.evidence import (
    EvidenceNotFound,
    EvidenceTooLarge,
    EvidenceUnavailable,
    read_evidence,
)

router = APIRouter()


def _to_out(event) -> EventOut:
    """ORM → 响应体（补充中文标签）。"""
    point = _parse_point(event.location)
    lng, lat = point if point is not None else (None, None)
    return EventOut(
        event_id=event.event_id,
        device_id=event.device_id,
        event_time=event.event_time,
        lng=lng,
        lat=lat,
        location_available=point is not None,
        main_class=event.main_class,
        main_class_label=WasteClass.LABELS.get(event.main_class),
        det_count=event.det_count,
        max_confidence=event.max_confidence,
        has_evidence=event.has_evidence,
        model_class=event.model_class,
        class_mapping_rule=event.class_mapping_rule,
        class_mapping_version=event.class_mapping_version,
        review_required=event.review_required,
        reviewed_by=event.reviewed_by,
        reviewed_at=event.reviewed_at,
        review_note=event.review_note,
        review_decision=event.review_decision,
        model_version=event.model_version,
        status=event.status,
        status_label={
            "new": "待处理",
            "dispatched": "已派单",
            "resolved": "已清理",
            "ignored": "已忽略",
        }.get(event.status),
        created_at=event.created_at,
    )


@router.post("", response_model=ApiResponse[EventIngestResult], summary="事件上报（HTTP 备用通道）")
async def ingest_event(
    request: Request,
    session: AsyncSession = Depends(get_session),
    redis=Depends(get_redis_dep),
):
    """边缘设备上报识别事件。

    主通道是 MQTT；本接口为备用 HTTP 通道。请求必须携带
    ``X-Device-Id`` / ``X-Device-Timestamp`` / ``X-Device-Signature``，
    签名覆盖方法、路径、设备号、时间戳、事件号和原始请求体摘要。
    未配置设备密钥、验签失败、超出时间窗或 Redis 防重放不可用时均拒绝。
    """
    raw_body = await request.body()
    try:
        payload = EventIngest.model_validate_json(raw_body)
    except ValidationError as exc:
        raise AppException(
            code=ErrorCode.PARAM_INVALID,
            message="事件报文格式无效",
            http_status=400,
            detail={"errors": exc.errors(include_url=False)},
        ) from exc

    try:
        keys = parse_device_keys(settings.device_http_hmac_keys)
        if not keys:
            raise DeviceAuthError(
                "设备 HTTP 上报密钥未配置，备用入口已关闭",
                http_status=503,
            )
        verified = verify_device_request(
            keys,
            device_id=request.headers.get("X-Device-Id"),
            timestamp=request.headers.get("X-Device-Timestamp"),
            signature=request.headers.get("X-Device-Signature"),
            method=request.method,
            path=request.url.path,
            event_id=payload.event_id,
            body=raw_body,
            skew_seconds=settings.device_http_signature_skew_seconds,
        )
        if verified.device_id != payload.device_id:
            raise DeviceAuthError("签名设备号与报文 device_id 不一致")
        await reserve_device_request(redis, verified)
    except DeviceAuthError as exc:
        raise AppException(
            code=(
                ErrorCode.SERVICE_UNAVAILABLE
                if exc.http_status >= 500
                else ErrorCode.UNAUTHORIZED
            ),
            message=exc.reason,
            http_status=exc.http_status,
        ) from exc

    service = EventService(session, redis)
    # 本入口会在下方同步派单，不能再让 ingest 投 Redis Stream ——
    # 否则 dispatch_consumer 会把同一条事件再派一次，撞 uq_task_active_event。
    result = await service.ingest(payload, enqueue_dispatch=False)

    # _try_dispatch 会另开一个会话读事件；若这里不先提交，
    # 新会话读不到本请求刚 flush 但尚未提交的行，同步派单恒为空转。
    await session.commit()

    # 派单只信数据库写入后的类别与复核门禁，不再信客户端聚合字段。
    if (
        not result.duplicate
        and not result.review_required
        and result.main_class in WasteClass.HIGH_PRIORITY
    ):
        from app.mqtt.handlers import _try_dispatch

        # ★ task_id 必须取 _try_dispatch 的返回值。
        #   这里曾写成「查全库最新一条任务」：
        #       tasks = await TaskRepository(session).list_tasks(limit=1)
        #       if tasks[0]: ...  tasks[0][0].task_id
        #   而 list_tasks 返回 tuple[list[Task], int] —— 既没有解包元组，
        #   又拿全库最新任务冒充本次派单结果。后果有两层：
        #     1. 只要库里存在任意一条历史任务，task_created 就恒为 True，
        #        哪怕本次事件根本没派出去（无可用机器人时也报派单成功）；
        #     2. 并发上报时 task_id 指向的是**别人的**任务，前端拿着它去
        #        轮询 /tasks/{task_id} 会看到与本次事件无关的状态。
        task = await _try_dispatch(result.event_id)
        if task is not None:
            result.task_created = True
            result.task_id = task.task_id

    return ApiResponse.ok(result, message="事件已受理")


@router.get("", response_model=ApiResponse[dict], summary="事件列表")
async def list_events(
    hours: int = Query(24, ge=1, le=720, description="时间窗口（小时）"),
    main_class: str | None = Query(None, description="类别筛选"),
    status: str | None = Query(None, description="状态筛选"),
    device_id: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_authenticated),
):
    """分页查询事件列表（支持时间/类别/状态/设备筛选）。

    operator 角色只看自己辖区（township_scope）的数据，admin/viewer 看全部。
    """
    repo = EventRepository(session)
    scope = ScopePolicy(user)
    township = scope.township
    events, total = await repo.list_events(
        hours=hours,
        main_class=main_class,
        status=status,
        device_id=device_id,
        township=township,
        limit=page_size,
        offset=(page - 1) * page_size,
    )

    items = [_to_out(event) for event in events]

    return ApiResponse.ok(
        {
            "items": [i.model_dump() for i in items],
            "meta": {"total": total, "page": page, "page_size": page_size},
        }
    )


@router.get("/heatmap", response_model=ApiResponse[list], summary="热力图聚合数据")
async def heatmap(
    hours: int = Query(24, ge=1, le=720),
    grid_size: int = Query(500, ge=100, le=5000, description="网格边长（米）"),
    main_class: str | None = Query(None),
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_authenticated),
):
    """按网格聚合事件密度。

    注意：返回的是单位面积密度（个/m²），不是总数——
    否则大网格天然比小网格热，图会失真。
    """
    service = EventService(session)
    cells = await service.heatmap(
        hours=hours,
        grid_size=grid_size,
        main_class=main_class,
        township=ScopePolicy(user).township,
    )
    return ApiResponse.ok(cells)


@router.get("/{event_id}", response_model=ApiResponse[EventOut], summary="事件详情")
async def get_event(
    event_id: str,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_authenticated),
):
    """查询单条事件详情（证据仅以 has_evidence 标识）。"""
    event = await EventRepository(session).get_by_event_id(event_id)
    if event is None:
        raise NotFoundError(f"事件 {event_id} 不存在", code=3001)
    ScopePolicy(user).assert_event(event)

    return ApiResponse.ok(_to_out(event))


@router.get(
    "/{event_id}/evidence",
    summary="读取事件证据图片（私有代理）",
    response_class=Response,
)
async def get_event_evidence(
    event_id: str,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_authenticated),
) -> Response:
    """鉴权读取事件证据，不泄露对象键或对象存储地址。"""
    event = await EventRepository(session).get_by_event_id(event_id)
    if event is None:
        raise NotFoundError(f"事件 {event_id} 不存在", code=ErrorCode.EVENT_NOT_FOUND)
    ScopePolicy(user).assert_event(event)
    if not event.has_evidence:
        raise NotFoundError("该事件没有可用证据", code=ErrorCode.EVENT_NOT_FOUND)

    try:
        evidence = await read_evidence(event.evidence_key)
    except EvidenceNotFound as exc:
        raise NotFoundError("证据不存在", code=ErrorCode.EVENT_NOT_FOUND) from exc
    except EvidenceTooLarge as exc:
        raise AppException(
            code=ErrorCode.PARAM_INVALID,
            message=str(exc),
            http_status=413,
        ) from exc
    except EvidenceUnavailable as exc:
        raise AppException(
            code=ErrorCode.SERVICE_UNAVAILABLE,
            message=str(exc),
            http_status=503,
        ) from exc

    return Response(
        content=evidence.content,
        media_type=evidence.media_type,
        headers={
            "Cache-Control": "private, no-store, max-age=0",
            "Content-Disposition": f'inline; filename="event.{evidence.extension}"',
            "Content-Security-Policy": "default-src 'none'",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post(
    "/{event_id}/review",
    response_model=ApiResponse[EventReviewResult],
    summary="人工复核模型类别映射",
)
async def review_event(
    event_id: str,
    payload: EventReviewRequest,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_operator),
) -> ApiResponse[EventReviewResult]:
    """批准或拒绝低置信/需复核映射。

    行锁保证并发复核只有一个最终决定；同方向重复请求幂等，相反决定
    返回 409。拒绝会直接忽略事件，批准后只有通过统一派单门禁才会派单。
    """
    repo = EventRepository(session)
    event = await repo.get_by_event_id_for_update(event_id)
    if event is None:
        raise NotFoundError(f"事件 {event_id} 不存在", code=ErrorCode.EVENT_NOT_FOUND)
    ScopePolicy(user).assert_event(event)

    if not event.review_required:
        if event.review_decision == payload.decision:
            return ApiResponse.ok(
                EventReviewResult(
                    event_id=event.event_id,
                    decision=payload.decision,
                    review_required=False,
                    review_decision=payload.decision,
                    status=event.status,
                    reviewed_by=event.reviewed_by,
                    reviewed_at=event.reviewed_at,
                    review_note=event.review_note,
                ),
                message="该复核决定已生效（重复请求）",
            )
        if event.review_decision is not None:
            raise ConflictError(
                f"事件已完成相反方向复核：{event.review_decision}"
            )
        raise ConflictError("该事件不需要人工复核")

    event.review_required = False
    event.review_decision = payload.decision
    event.reviewed_by = user.username
    event.reviewed_at = datetime.now(timezone.utc)
    event.review_note = payload.note
    if payload.decision == "rejected":
        event.status = EventStatus.IGNORED

    await session.flush()
    await record_audit(
        session,
        username=user.username,
        role=user.role,
        action="event_review",
        target_type="event",
        target_id=event_id,
        detail=(
            f"decision={payload.decision}; model_class={event.model_class}; "
            f"main_class={event.main_class}; rule={event.class_mapping_rule}; "
            f"version={event.class_mapping_version}"
        ),
    )
    await session.commit()

    task_id = None
    if payload.decision == "approved" and event.status == EventStatus.NEW:
        # 重新走统一派单入口；低优先级事件即使批准也不会自动派单。
        from app.mqtt.handlers import _try_dispatch

        task = await _try_dispatch(event_id)
        if task is not None:
            task_id = task.task_id

    return ApiResponse.ok(
        EventReviewResult(
            event_id=event.event_id,
            decision=payload.decision,
            review_required=event.review_required,
            review_decision=payload.decision,
            status=event.status,
            reviewed_by=event.reviewed_by,
            reviewed_at=event.reviewed_at,
            review_note=event.review_note,
            task_id=task_id,
        ),
        message="事件复核已生效",
    )


@router.patch("/{event_id}", response_model=ApiResponse[EventOut], summary="人工更新事件状态（忽略/确认）")
async def update_event_status(
    event_id: str,
    payload: EventStatusUpdate,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_operator),
):
    """人工纠误报：把待处理事件标记为 ignored（识别误报，不再派单）
    或 resolved（人工确认已清理，无需机器人）。

    仅允许 new → ignored/resolved。已派单（dispatched）的事件不能直接改，
    否则关联任务会变成孤儿 —— 这类情况须先走工单流程（取消/完成工单）。
    """
    event = await EventRepository(session).get_by_event_id(event_id)
    if event is None:
        raise NotFoundError(f"事件 {event_id} 不存在", code=3001)
    ScopePolicy(user).assert_event(event)

    if event.status != EventStatus.NEW:
        raise AppException(
            code=1001,
            message=f"仅「待处理」事件可人工更新（当前为 {event.status}），已派单事件请走工单流程",
            http_status=409,
        )
    if event.review_required:
        raise ConflictError("事件尚待人工复核，不能直接变更状态")

    event.status = payload.status
    await session.flush()

    await record_audit(
        session,
        username=user.username,
        role=user.role,
        action="event_status_update",
        target_type="event",
        target_id=event_id,
        detail=f"状态 → {payload.status}",
    )

    return ApiResponse.ok(_to_out(event), message="事件状态已更新")
