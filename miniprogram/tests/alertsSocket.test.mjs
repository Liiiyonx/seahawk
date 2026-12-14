import assert from 'node:assert/strict'
import { test } from 'node:test'

import { authApi } from '../src/api/index.js'
import { wsUrl } from '../src/api/http.js'
import {
  applyAlertMessage,
  createAlertMessageState,
  createAlertsSocket,
} from '../src/api/alertsSocket.js'

const LONG_JWT = 'header.long-lived-access-token.signature'
const TOKEN_KEY = 'seasight_token'

function installUni(overrides = {}) {
  const previous = globalThis.uni
  globalThis.uni = {
    getStorageSync: (key) => (key === TOKEN_KEY ? LONG_JWT : ''),
    setStorageSync() {},
    removeStorageSync() {},
    reLaunch() {},
    vibrateShort() {},
    ...overrides,
  }
  return () => {
    if (previous === undefined) delete globalThis.uni
    else globalThis.uni = previous
  }
}

function fakeSocket() {
  const callbacks = {}
  return {
    sent: [],
    closed: false,
    onOpen(callback) { callbacks.open = callback },
    onMessage(callback) { callbacks.message = callback },
    onClose(callback) { callbacks.close = callback },
    onError(callback) { callbacks.error = callback },
    send(options) { this.sent.push(options.data) },
    close() { this.closed = true },
    emitOpen() { callbacks.open?.() },
    emitMessage(data) { callbacks.message?.({ data }) },
    emitClose(code = 1006) { callbacks.close?.({ code }) },
  }
}

test('wsUrl accepts only a one-time ticket and never reads the long-lived JWT', () => {
  const restore = installUni({
    getStorageSync() {
      throw new Error('wsUrl must not read stored credentials')
    },
  })
  try {
    const url = wsUrl('one time+/=')
    assert.equal(
      url,
      'ws://localhost:8000/api/v1/ws/alerts?ticket=one%20time%2B%2F%3D',
    )
    assert.equal(new URL(url).searchParams.has('token'), false)
    assert.throws(() => wsUrl(), /票据缺失/)
    assert.throws(() => wsUrl(''), /票据缺失/)
  } finally {
    restore()
  }
})

test('maps new_event, task_update and robot_status without accepting the old event type', () => {
  const state = createAlertMessageState()
  const newEvent = applyAlertMessage(state, JSON.stringify({
    type: 'new_event',
    data: {
      event_id: 'evt_1',
      device_id: 'CAM-1',
      main_class: 'foam',
      confidence: 0.91,
      event_time: '2026-11-22T10:00:00Z',
    },
  }))
  assert.deepEqual(newEvent, { type: 'new_event', changed: true, isNew: true })
  assert.equal(state.events[0].max_confidence, 0.91)

  const duplicate = applyAlertMessage(state, {
    type: 'new_event',
    data: { event_id: 'evt_1', confidence: 0.92 },
  })
  assert.equal(duplicate.isNew, false)
  assert.equal(state.events.length, 1)
  assert.equal(state.events[0].max_confidence, 0.92)

  assert.equal(applyAlertMessage(state, {
    type: 'task_update',
    data: { task_id: 'task_1', event_id: 'evt_1', robot_id: 'RBT-1', status: 'collecting' },
  }).type, 'task_update')
  assert.equal(state.taskUpdates[0].status, 'collecting')

  assert.equal(applyAlertMessage(state, {
    type: 'robot_status',
    data: { robot_id: 'RBT-1', battery: null, status: 'idle' },
  }).type, 'robot_status')
  assert.equal(state.robotStatuses[0].battery, null)

  assert.equal(applyAlertMessage(state, {
    type: 'event',
    data: { event_id: 'legacy' },
  }).changed, false)
  assert.equal(applyAlertMessage(state, '{bad json').changed, false)
  assert.equal(applyAlertMessage(state, { type: 'pong' }).changed, false)
})

test('fetches a ticket before every connection, maps messages, heartbeats and reconnects', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout', 'setInterval'] })
  const requests = []
  const sockets = []
  const restore = installUni({
    request(options) {
      requests.push(options)
      const ticket = `one-time-ticket-${requests.length}`
      options.success({
        statusCode: 200,
        data: { code: 0, data: { ticket, expires_in: 45 } },
      })
    },
    connectSocket({ url }) {
      const task = fakeSocket()
      task.url = url
      sockets.push(task)
      return task
    },
  })

  const state = createAlertMessageState()
  const connections = []
  const messages = []
  let visible = true
  const channel = createAlertsSocket({
    state,
    isVisible: () => visible,
    onConnectionChange: (value) => connections.push(value),
    onMessage: (value) => messages.push(value),
  })

  try {
    await channel.connect()
    assert.equal(requests.length, 1)
    assert.equal(requests[0].url, 'http://localhost:8000/api/v1/auth/ws-ticket')
    assert.equal(requests[0].method, 'POST')
    assert.equal(requests[0].header.Authorization, `Bearer ${LONG_JWT}`)
    assert.equal(sockets.length, 1)
    assert.equal(
      sockets[0].url,
      'ws://localhost:8000/api/v1/ws/alerts?ticket=one-time-ticket-1',
    )
    assert.equal(sockets[0].url.includes(LONG_JWT), false)
    assert.equal(new URL(sockets[0].url).searchParams.has('token'), false)

    sockets[0].emitOpen()
    assert.equal(connections.at(-1), true)
    t.mock.timers.tick(25000)
    assert.deepEqual(sockets[0].sent, [JSON.stringify({ type: 'ping' })])

    sockets[0].emitMessage(JSON.stringify({
      type: 'new_event',
      data: { event_id: 'evt_ws', confidence: 0.88 },
    }))
    sockets[0].emitMessage(JSON.stringify({
      type: 'task_update',
      data: { task_id: 'task_ws', status: 'navigating' },
    }))
    sockets[0].emitMessage(JSON.stringify({
      type: 'robot_status',
      data: { robot_id: 'RBT-ws', battery: 76, status: 'navigating' },
    }))
    assert.equal(state.events[0].event_id, 'evt_ws')
    assert.equal(state.events[0].max_confidence, 0.88)
    assert.equal(state.taskUpdates[0].task_id, 'task_ws')
    assert.equal(state.robotStatuses[0].robot_id, 'RBT-ws')
    assert.deepEqual(messages.map((item) => item.type), [
      'new_event', 'task_update', 'robot_status',
    ])

    sockets[0].emitClose(1006)
    assert.equal(connections.at(-1), false)
    t.mock.timers.tick(4999)
    assert.equal(requests.length, 1)
    t.mock.timers.tick(1)
    await new Promise(setImmediate)
    assert.equal(requests.length, 2)
    assert.equal(sockets.length, 2)
    assert.equal(
      sockets[1].url,
      'ws://localhost:8000/api/v1/ws/alerts?ticket=one-time-ticket-2',
    )
    assert.equal(sockets[1].url.includes(LONG_JWT), false)

    channel.close()
    visible = false
    assert.equal(sockets[1].closed, true)
    sockets[1].emitClose(1006) // 用户关闭后的旧回调不得重连。
    t.mock.timers.tick(60000)
    assert.equal(requests.length, 2)
    assert.equal(sockets.length, 2)
  } finally {
    channel.close()
    restore()
    t.mock.timers.reset()
  }
})

test('close invalidates an in-flight ticket request before any socket is opened', async () => {
  let pendingRequest
  let connectCount = 0
  const restore = installUni({
    request(options) { pendingRequest = options },
    connectSocket() {
      connectCount += 1
      return fakeSocket()
    },
  })
  const channel = createAlertsSocket({
    isVisible: () => true,
    onConnectionChange() {},
    onMessage() {},
  })
  try {
    const pendingConnect = channel.connect()
    channel.close()
    pendingRequest.success({
      statusCode: 200,
      data: { code: 0, data: { ticket: 'stale-ticket' } },
    })
    await pendingConnect
    assert.equal(connectCount, 0)
  } finally {
    channel.close()
    restore()
  }
})

test('authApi exposes the backend ws-ticket endpoint', () => {
  assert.equal(typeof authApi.createWsTicket, 'function')
})
