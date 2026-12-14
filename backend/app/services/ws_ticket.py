"""WebSocket 短时一次性票据。

浏览器 WebSocket 无法设置 Authorization 请求头。将长期访问令牌放进 URL
会进入代理/浏览器历史日志，且连接建立后无法撤销。这里改为：登录用户先
通过 HTTP 换取 45 秒票据，服务端原子消费后立即失效。
"""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass

from redis.asyncio import Redis

from app.core.deps import CurrentUser

_ROLES = frozenset({"admin", "operator", "approver", "viewer"})
_CONSUME_SCRIPT = """
local value = redis.call('GET', KEYS[1])
if not value then
  return nil
end
redis.call('DEL', KEYS[1])
return value
"""


class WsTicketError(Exception):
    """票据存储不可用；与“票据无效”区分，便于返回 1011/4401。"""


@dataclass(frozen=True)
class IssuedWsTicket:
    ticket: str
    expires_in: int


def _ticket_key(ticket: str) -> str:
    digest = hashlib.sha256(ticket.encode("utf-8")).hexdigest()
    return f"ws:ticket:{digest}"


async def issue_ws_ticket(
    redis: Redis,
    user: CurrentUser,
    *,
    ttl_seconds: int,
) -> IssuedWsTicket:
    ticket = secrets.token_urlsafe(32)
    value = json.dumps(
        {
            "username": user.username,
            "role": user.role,
            "scope": user.township_scope,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    try:
        await redis.set(_ticket_key(ticket), value, ex=ttl_seconds)
    except Exception as exc:  # noqa: BLE001
        raise WsTicketError("WebSocket 票据存储不可用") from exc
    return IssuedWsTicket(ticket=ticket, expires_in=ttl_seconds)


async def consume_ws_ticket(redis: Redis, ticket: str | None) -> CurrentUser | None:
    if not ticket:
        return None
    try:
        raw = await redis.eval(_CONSUME_SCRIPT, 1, _ticket_key(ticket))
    except Exception as exc:  # noqa: BLE001
        raise WsTicketError("WebSocket 票据存储不可用") from exc
    if not raw:
        return None

    try:
        data = json.loads(raw)
        username = str(data["username"]).strip()
        role = str(data["role"]).strip()
        scope = data.get("scope")
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None

    if not username or role not in _ROLES:
        return None
    if scope is not None and not isinstance(scope, str):
        return None
    return CurrentUser(username=username, role=role, township_scope=scope)
