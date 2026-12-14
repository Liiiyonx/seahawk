"""WebSocket 接口：大屏实时推送。"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from loguru import logger

from app.core.deps import get_redis
from app.services.ws_ticket import WsTicketError, consume_ws_ticket
from app.ws.manager import ws_manager

router = APIRouter()


@router.websocket("/ws/alerts")
async def ws_alerts(websocket: WebSocket) -> None:
    """实时告警推送通道。

    消息契约的真源是 `app/ws/manager.py` 的 `WS_MESSAGE_CONTRACT`，
    字段清单见 docs/api.md §服务端推送消息。

    服务端会发的全部 6 种消息：

    - connected     ：连接建立后立即发送（本函数直接发，走 ws 而非广播）
    - new_event     ：新识别事件（大屏标红告警）
    - task_update   ：任务状态变更（工单看板刷新）
    - robot_status  ：机器人遥测（地图标记刷新）
    - pong          ：对客户端 {"type":"ping"} 的应答
    - heartbeat     ：60 秒无消息时主动探测存活

    心跳：客户端每 25 秒发 {"type":"ping"}，服务端回 pong；
    服务端 60 秒收不到任何消息则主动发 heartbeat 探测。
    """
    ticket = websocket.query_params.get("ticket")
    try:
        user = await consume_ws_ticket(await get_redis(), ticket)
    except WsTicketError as exc:
        logger.error(f"[WS] 票据存储不可用，拒绝连接：{exc}")
        await websocket.close(code=1011, reason="ticket store unavailable")
        return
    except Exception as exc:  # noqa: BLE001
        logger.error(f"[WS] 票据校验异常，拒绝连接：{exc}")
        await websocket.close(code=1011, reason="ticket store unavailable")
        return

    if user is None:
        logger.warning(
            f"[WS] 拒绝无效票据 client={websocket.client.host if websocket.client else '-'}"
        )
        await websocket.close(code=4401, reason="authentication required")
        return
    if user.role == "operator" and not (user.township_scope or "").strip():
        logger.warning("[WS] operator 未绑定辖区，拒绝连接")
        await websocket.close(code=4403, reason="operator scope required")
        return

    await ws_manager.connect(websocket, user)
    try:
        # 先发一条欢迎消息，确认通道可用
        await websocket.send_json(
            {
                "type": "connected",
                "data": {"message": "实时告警通道已建立"},
            }
        )

        while True:
            try:
                # 等待客户端消息（含心跳），超时 60 秒
                message = await asyncio.wait_for(websocket.receive_json(), timeout=60)
                if isinstance(message, dict) and message.get("type") == "ping":
                    await websocket.send_json({"type": "pong"})
            except asyncio.TimeoutError:
                # 超时发服务端心跳，探测连接是否存活
                await websocket.send_json({"type": "heartbeat"})
    except WebSocketDisconnect:
        pass
    except Exception as exc:   # noqa: BLE001
        logger.warning(f"[WS] 连接异常：{exc}")
    finally:
        await ws_manager.disconnect(websocket)
