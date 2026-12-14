/**
 * WebSocket 实时推送。
 *
 * 要点：
 * 1. 指数退避重连 —— 后端重启时不要疯狂重试打满连接
 * 2. 心跳保活 —— 中间有 nginx/代理时闲置连接会被静默切断
 * 3. 断线期间的状态可见 —— 大屏必须让人知道"数据不动了是因为断线"
 */
import { ref, onUnmounted } from 'vue'
import { authApi } from '@/api'

export function useRealtime(handlers = {}) {
  const connected = ref(false)
  const lastMessageAt = ref(null)
  const retries = ref(0)
  const state = ref('idle')

  let ws = null
  let heartbeatTimer = null
  let reconnectTimer = null
  let closedByUser = false
  let connectAttempt = 0
  let authRecoveryAttempts = 0

  const MAX_RETRY_DELAY = 30000

  function wsUrl(ticket) {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:'
    const basePath = import.meta.env.BASE_URL || '/'
    // 浏览器 WebSocket 不能设置 Authorization 请求头。这里只携带一次性
    // 票据，长期访问令牌不进入 URL、代理日志或浏览器历史。
    return `${proto}//${location.host}${basePath}api/v1/ws/alerts?ticket=${encodeURIComponent(ticket)}`
  }

  async function connect() {
    if (
      state.value === 'connecting' ||
      (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING))
    ) {
      return
    }

    closedByUser = false
    if (reconnectTimer) {
      clearTimeout(reconnectTimer)
      reconnectTimer = null
    }
    const attempt = ++connectAttempt
    state.value = 'connecting'

    let ticket
    try {
      const response = await authApi.createWsTicket()
      ticket = response?.ticket
      if (!ticket) throw new Error('实时票据为空')
    } catch (err) {
      if (closedByUser || attempt !== connectAttempt) return
      if (err?.status === 401 || err?.code === 1003) {
        state.value = 'auth_required'
        return
      }
      if (err?.status === 403) {
        state.value = 'forbidden'
        return
      }
      scheduleReconnect()
      return
    }

    if (closedByUser || attempt !== connectAttempt) return

    try {
      ws = new WebSocket(wsUrl(ticket))
    } catch {
      state.value = 'disconnected'
      scheduleReconnect()
      return
    }

    ws.onopen = () => {
      connected.value = true
      retries.value = 0
      authRecoveryAttempts = 0
      state.value = 'connected'
      startHeartbeat()
      handlers.onOpen?.()
    }

    ws.onmessage = (event) => {
      lastMessageAt.value = Date.now()
      let msg
      try {
        msg = JSON.parse(event.data)
      } catch {
        return
      }
      // 心跳响应不入业务
      if (msg.type === 'pong') return
      handlers.onMessage?.(msg)
    }

    ws.onclose = (event) => {
      connected.value = false
      stopHeartbeat()
      ws = null

      if (event?.code === 4401) {
        // 票据被拒绝时只允许重新签发一次；再次失败说明身份或票据存储
        // 本身有问题，继续重连只会制造无意义的请求风暴。
        authRecoveryAttempts += 1
        if (authRecoveryAttempts <= 1) {
          state.value = 'reauthenticating'
          scheduleReconnect(0)
        } else {
          state.value = 'auth_failed'
          closedByUser = true
        }
        return
      }
      if (event?.code === 4403) {
        state.value = 'forbidden'
        closedByUser = true
        return
      }
      state.value = 'disconnected'
      if (!closedByUser) {
        // 1011 代表服务端票据存储等临时故障，和其他异常一样走退避，
        // 但不进入“无效身份”死循环。
        scheduleReconnect()
      }
    }

    ws.onerror = () => {
      // onerror 后一定跟 onclose，重连逻辑统一放 onclose
      handlers.onError?.()
    }
  }

  function startHeartbeat() {
    stopHeartbeat()
    heartbeatTimer = setInterval(() => {
      if (ws?.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: 'ping', ts: Date.now() }))
      }
    }, 25000)
  }

  function stopHeartbeat() {
    if (heartbeatTimer) {
      clearInterval(heartbeatTimer)
      heartbeatTimer = null
    }
  }

  function scheduleReconnect(delay = null) {
    if (closedByUser || reconnectTimer) return
    retries.value += 1
    const retryDelay =
      delay == null
        ? Math.min(1000 * 2 ** (retries.value - 1), MAX_RETRY_DELAY)
        : delay
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null
      connect()
    }, retryDelay)
  }

  function close() {
    closedByUser = true
    connectAttempt += 1
    stopHeartbeat()
    if (reconnectTimer) {
      clearTimeout(reconnectTimer)
      reconnectTimer = null
    }
    if (ws) {
      ws.onclose = null
      ws.close()
      ws = null
    }
    connected.value = false
    state.value = 'idle'
  }

  onUnmounted(close)

  return {
    connected,
    lastMessageAt,
    retries,
    state,
    connect,
    close,
  }
}
