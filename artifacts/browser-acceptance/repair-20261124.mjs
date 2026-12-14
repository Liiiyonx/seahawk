import { createRequire } from 'node:module'
import { mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import assert from 'node:assert/strict'

const require = createRequire(import.meta.url)
const playwright = require('C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core')
const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe'
const BASE = 'http://127.0.0.1:5188'
const outDir = path.resolve('artifacts/browser-acceptance/repair-20261124')
const b64u = (value) => Buffer.from(JSON.stringify(value)).toString('base64url')
const token = `${b64u({ alg: 'none' })}.${b64u({ sub: 'render-check', role: 'viewer', exp: 4102444800 })}.x`

await mkdir(outDir, { recursive: true })
const browser = await playwright.chromium.launch({ headless: true, executablePath: CHROME })
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 })
const pageErrors = []
const consoleErrors = []
const requestFailures = []
const expectedMediaFailures = []
const checks = []
let failDashboard = true
let batteryScenario = 'unknown'

page.on('pageerror', (error) => pageErrors.push(error.message))
page.on('console', (message) => {
  if (message.type() === 'error') consoleErrors.push(message.text())
})
page.on('requestfailed', (request) => {
  const url = request.url()
  if (url.startsWith('ws://') || url.startsWith('wss://')) return
  if (new URL(url).port === '8090') expectedMediaFailures.push(`${request.method()} ${url}`)
  else requestFailures.push(`${request.method()} ${url}`)
})
await page.addInitScript((value) => localStorage.setItem('seasight_token', value), token)

const robots = [
  { robot_id: 'ROBOT-UNKNOWN', name: '未知电量机器人', status: 'online', battery: null, bins: {} },
  { robot_id: 'ROBOT-ZERO', name: '零电量机器人', status: 'idle', battery: 0, bins: {} },
  { robot_id: 'ROBOT-OK', name: '正常电量机器人', status: 'idle', battery: 68, bins: {} },
]
const task = {
  task_id: 'TASK-RENDER-CHECK', event_id: 'EVENT-RENDER-CHECK', robot_id: 'ROBOT-UNKNOWN',
  status: 'done', priority: 2, lng: 119.87, lat: 26.36, collected_weight: null,
  review_result: 'demo', note: '演示数据', created_at: '2026-11-24T08:00:00+08:00',
  assigned_at: '2026-11-24T08:05:00+08:00', ack_at: '2026-11-24T08:06:00+08:00',
  started_at: '2026-11-24T08:07:00+08:00', finished_at: '2026-11-24T08:15:00+08:00',
}

function batteryValue() {
  if (batteryScenario === 'unknown') return null
  if (batteryScenario === 'zero') return 0
  return 68
}

await page.route('**/api/v1/**', async (route) => {
  const request = route.request()
  const pathname = new URL(request.url()).pathname.replace('/api/v1/', '')
  const ok = (data) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ code: 0, message: 'ok', data }) })
  const fail = (message) => route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ code: 5000, message, trace_id: 'render-check' }) })
  if (pathname === 'stats/dashboard') return ok({ event_count_24h: 12, pending_tasks: 1, collecting_tasks: 2, done_tasks_24h: 3, robots_online: 2, robots_total: 3, collected_kg_total: 8.5 })
  if (pathname === 'devices') return ok([])
  if (pathname === 'robots') return ok(robots)
  if (pathname === 'events') return ok([])
  if (pathname === 'events/heatmap') return ok([])
  if (pathname === 'tasks') return ok({ items: [], total: 0 })
  if (pathname === 'agents/runs') return failDashboard ? fail('派单决策演示失败') : ok({ items: [], total: 0 })
  if (pathname === 'stats/trend') return failDashboard ? fail('趋势图演示失败') : ok([])
  if (pathname === 'stats/classes') return failDashboard ? fail('类别图演示失败') : ok([])
  if (pathname === 'auth/ws-ticket') return ok('render-check-ticket')
  if (pathname === 'tasks/TASK-RENDER-CHECK') return ok(task)
  if (pathname === 'simulations/TASK-RENDER-CHECK') return ok({
    state: 'history', phase: 'done', robot_id: 'ROBOT-UNKNOWN', event_id: 'EVENT-RENDER-CHECK',
    battery: batteryValue(), bins: { foam: 0.1, plastic: 0.2, mixed: 0 }, progress: 1,
    position: { lng: 119.87, lat: 26.36 }, route: [], remaining: [], logs: [], updated_at: '2026-11-24T08:15:00+08:00',
  })
  if (pathname === 'simulations/TASK-RENDER-CHECK/trajectory') return ok([{
    seq: 1, ts: '2026-11-24T08:15:00+08:00', lng: 119.87, lat: 26.36,
    battery: batteryValue(), status: 'done', servo_telemetry: {},
  }])
  return ok([])
})

function check(name, condition, detail) {
  checks.push({ name, passed: Boolean(condition), detail })
  assert.ok(condition, `${name}: ${JSON.stringify(detail)}`)
}

await page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
await page.waitForSelector('.robot-item')
await page.waitForTimeout(900)
const dashboard = await page.evaluate(() => ({
  rows: [...document.querySelectorAll('.robot-item')].map((row) => row.innerText.replace(/\s+/g, ' ').trim()),
  notices: [...document.querySelectorAll('.dashboard__notice--error')].map((row) => row.innerText.replace(/\s+/g, ' ').trim()),
  retryButtons: [...document.querySelectorAll('.dashboard__notice--error button')].map((button) => button.innerText.trim()),
}))
check('dashboard renders three battery states', dashboard.rows.length === 3, dashboard.rows)
check('unknown battery is explicit', dashboard.rows[0].includes('未知') && !dashboard.rows[0].includes('—%'), dashboard.rows[0])
check('zero battery remains zero', dashboard.rows[1].includes('0%') && !dashboard.rows[1].includes('未知'), dashboard.rows[1])
check('valid battery remains valid', dashboard.rows[2].includes('68%'), dashboard.rows[2])
check('chart failure is visible with retry', dashboard.notices.some((text) => text.includes('统计图表暂不可用')) && dashboard.retryButtons.length === 2, dashboard)
await page.screenshot({ path: path.join(outDir, 'dashboard-unknown-and-errors.png'), fullPage: true })

failDashboard = false
await page.locator('.dashboard__notice--error button').first().click()
await page.waitForFunction(() => document.querySelectorAll('.dashboard__notice--error').length === 1)
await page.locator('.dashboard__notice--error button').click()
await page.waitForFunction(() => document.querySelectorAll('.dashboard__notice--error').length === 0)
check('both dashboard retries recover', await page.locator('.dashboard__notice--error').count() === 0, dashboard.notices)

for (const scenario of ['unknown', 'zero', 'valid']) {
  batteryScenario = scenario
  await page.goto(`${BASE}/simulation/TASK-RENDER-CHECK`, { waitUntil: 'networkidle' })
  await page.waitForSelector('.sim-resource__head strong')
  await page.waitForFunction(() => !document.querySelector('.sim-map__loading'))
  const simulation = await page.evaluate(() => ({
    resource: document.querySelector('.sim-resource__head')?.innerText.replace(/\s+/g, ' ').trim(),
    telemetry: [...document.querySelectorAll('.sim-stream__row')].map((row) => row.innerText.replace(/\s+/g, ' ').trim()),
    meterWidth: document.querySelector('.sim-resource__meter i, .sim-meter i')?.style.width,
    body: document.body.innerText,
  }))
  const expected = scenario === 'unknown' ? '未知' : scenario === 'zero' ? '0%' : '68%'
  check(`simulation resource battery ${scenario}`, simulation.resource.includes(`电量 ${expected}`), simulation.resource)
  check(`simulation telemetry battery ${scenario}`, simulation.telemetry.some((text) => text.includes(`电量 ${expected}`)), simulation.telemetry)
  check(`simulation does not invent battery ${scenario}`, !simulation.body.includes('—%'), simulation.resource)
  if (scenario === 'unknown') {
    check('unknown simulation meter has zero visual width', simulation.meterWidth === '0%', simulation.meterWidth)
    await page.screenshot({ path: path.join(outDir, 'simulation-unknown-battery.png'), fullPage: true })
  }
}

check('no uncaught page errors', pageErrors.length === 0, pageErrors)
check('no unexpected failed HTTP requests', requestFailures.length === 0, requestFailures)
const report = {
  checked_on: '2026-11-24', base: BASE, mode: 'mocked-api-render', checks,
  pageErrors, requestFailures, expectedMediaFailures,
  consoleErrors: consoleErrors.filter((text) => !/WebSocket|Failed to fetch|ERR_CONNECTION/.test(text)),
}
await writeFile(path.join(outDir, 'render-check.json'), JSON.stringify(report, null, 2), 'utf-8')
console.log(JSON.stringify(report, null, 2))
await browser.close()
