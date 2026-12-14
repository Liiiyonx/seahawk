/**
 * 告警页实时通道：一次性 ticket 鉴权、消息映射、心跳与重连。
 *
 * 长期 JWT 只由 http 客户端放入 Authorization 头；这里只把一次性 ticket
 * 放进 WebSocket query。连接地址和 ticket 不写日志，避免凭据泄漏。
 */
import { authApi } from './index.js'
import { getToken, wsUrl } from './http.js'

const MAX_EVENTS = 100
const MAX_TASKS = 30
const MAX_ROBOTS = 30
const RECONNECT_BASE_MS = 5000
const RECONNECT_MAX_MS = 30000
const HEARTBEAT_MS = 25000

export function createAlertMessageState() {
  return { events: [], taskUpdates: [], robotStatuses: [] }
}

function upsert(list, item, idField, limit, isNewFlag = false) {
  if (!item || !item[idField]) return { changed: false, isNew: false }
  const index = list.findIndex((entry) => entry[idField] === item[idField])
  const next = isNewFlag ? { ...item, _isNew: index < 0 } : { ...item }
  if (index >= 0) {
    list.splice(index, 1, next)
  } else {
    list.unshift(next)
    list.splice(limit)
  }
  return { changed: true, isNew: index < 0 }
}

/** 解析后端契约并更新告警页状态；未知帧与坏 JSON 安全忽略。 */
export function applyAlertMessage(state, raw) {
  let message
  try {
    message = typeof raw === 'string' ? JSON.parse(raw) : raw
  } catch {
    return { type: null, changed: false, isNew: false }
  }
  if (!message || typeof message !== 'object' || !message.data) {
    return { type: null, changed: false, isNew: false }
  }

  if (message.type === 'new_event') {
    // 后端 WS 契约字段叫 confidence，告警卡片统一使用 max_confidence。
    const data = {
      ...message.data,
      max_confidence: message.data.max_confidence ?? message.data.confidence,
    }
    const result = upsert(state.events, data, 'event_id', MAX_EVENTS, true)
    return { type: 'new_event', ...result }
  }
  if (message.type === 'task_update') {
    const result = upsert(state.taskUpdates, message.data, 'task_id', MAX_TASKS)
    return { type: 'task_update', ...result }
  }
  if (message.type === 'robot_status') {
    const result = upsert(state.robotStatuses, message.data, 'robot_id', MAX_ROBOTS)
    return { type: 'robot_status', ...result }
  }
  // connected / pong / heartbeat 是连接控制帧，不是业务消息。
  return { type: null, changed: false, isNew: false }
}

/**
 * 创建可关闭的实时通道。close() 会使尚未完成的 ticket 请求和旧 socket
 * 回调失效，避免页面隐藏后重连或旧连接覆盖新连接状态。
 */
export function createAlertsSocket({
  state = createAlertMessageState(),
  isVisible,
  onConnectionChange,
  onMessage,
}) {
  let socket = null
  let connecting = false
  let reconnectTimer = null
  let heartbeatTimer = null
  let closedByUser = true
  let attempt = 0
  let retries = 0
  let authRecoveryAttempts = 0

  function clearReconnect() {
    if (reconnectTimer) clearTimeout(reconnectTimer)
    reconnectTimer = null
  }

  function stopHeartbeat() {
    if (heartbeatTimer) clearInterval(heartbeatTimer)
    heartbeatTimer = null
  }

  function scheduleReconnect(delay = null) {
    if (closedByUser || !isVisible() || reconnectTimer) return
    retries += 1
    const wait = delay ?? Math.min(
      RECONNECT_BASE_MS * 2 ** (retries - 1),
      RECONNECT_MAX_MS,
    )
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null
      connect()
    }, wait)
  }

  function startHeartbeat(task) {
    stopHeartbeat()
    heartbeatTimer = setInterval(() => {
      if (socket !== task) return
      try {
        task.send({ data: JSON.stringify({ type: 'ping' }) })
      } catch {
        // 发送失败会由 socket 的 close/error 路径统一处理。
      }
    }, HEARTBEAT_MS)
  }

  async function connect() {
    if (!isVisible() || connecting || socket) return
    closedByUser = false
    if (!getToken()) return

    connecting = true
    clearReconnect()
    const currentAttempt = ++attempt
    onConnectionChange(false)

    let ticket
    try {
      const response = await authApi.createWsTicket()
      ticket = response?.ticket
      if (!ticket) throw new Error('实时连接票据为空')
    } catch {
      if (!closedByUser && currentAttempt === attempt) scheduleReconnect()
      return
    } finally {
      if (currentAttempt === attempt) connecting = false
    }

    if (closedByUser || currentAttempt !== attempt || !isVisible()) return

    let task
    try {
      task = uni.connectSocket({ url: wsUrl(ticket) })
    } catch {
      scheduleReconnect()
      return
    }
    socket = task

    task.onOpen(() => {
      if (closedByUser || currentAttempt !== attempt || socket !== task) return
      retries = 0
      authRecoveryAttempts = 0
      onConnectionChange(true)
      startHeartbeat(task)
    })
    task.onMessage((event) => {
      if (closedByUser || currentAttempt !== attempt || socket !== task) return
      const result = applyAlertMessage(state, event.data)
      if (result.changed) onMessage(result)
    })
    task.onClose((event) => {
      if (currentAttempt !== attempt || socket !== task) return
      socket = null
      stopHeartbeat()
      onConnectionChange(false)
      if (closedByUser || !isVisible()) return
      if (event?.code === 4403) return // 操作员未绑定辖区，重连也无法恢复。
      if (event?.code === 4401 && authRecoveryAttempts >= 1) return
      if (event?.code === 4401) authRecoveryAttempts += 1
      scheduleReconnect(event?.code === 4401 ? 0 : null)
    })
    task.onError(() => {
      if (currentAttempt === attempt && socket === task) onConnectionChange(false)
      // 重连统一由 onClose 处理，避免 error/close 双触发。
    })
  }

  function close() {
    closedByUser = true
    attempt += 1
    connecting = false
    clearReconnect()
    stopHeartbeat()
    const task = socket
    socket = null
    if (task) {
      try {
        task.close()
      } catch {
        // 已关闭。
      }
    }
    onConnectionChange(false)
  }

  // 页面只持有这一个响应式状态，业务回调不需要拼接 URL 或读取凭据。
  return { state, connect, close }
}
