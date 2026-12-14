#!/usr/bin/env node
/**
 * 真实治理链路验收（E1）
 *
 * 只使用真实登录、真实数据库和真实 API，不使用 page.route 构造业务结果。
 *
 * 链路：
 *   operator 登录
 *   -> 选取本辖区一条真实待处理事件
 *   -> 创建关联事件的 pending 工单
 *   -> assigned -> navigating -> collecting -> done
 *   -> 录入打捞量、复核结果和备注
 *   -> 通过 /tasks?task=... 深链核验详情抽屉
 *   -> 导出并校验包含该工单的 UTF-8 BOM CSV
 *   -> operator 读取审计必须 403
 *   -> admin 按工单号回溯建单和状态流转审计
 *   -> 核验关联事件最终为 resolved
 *
 * 本脚本产生真实业务数据。演示库可用 scripts/demo-reset.ps1 重置。
 */

import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { access, mkdir, writeFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const PLAYWRIGHT_CORE_PATH = process.env.PLAYWRIGHT_CORE_PATH || 'playwright-core'
let playwright
try {
  playwright = require(PLAYWRIGHT_CORE_PATH)
} catch (error) {
  console.error(`无法加载 playwright-core: ${PLAYWRIGHT_CORE_PATH}`)
  process.exit(1)
}
const { chromium } = playwright

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const OUT_DIR = path.join(ROOT, 'artifacts', 'governance-workflow')
const FRONTEND = process.env.SEASIGHT_FRONTEND_URL || 'http://127.0.0.1:5174'
const BACKEND = process.env.SEASIGHT_BACKEND_URL || 'http://127.0.0.1:8001'
const BROWSER_PATH =
  process.env.SEASIGHT_BROWSER_PATH ||
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'

const OPERATOR = { username: 'operator', password: 'operator123456' }
const ADMIN = { username: 'admin', password: 'admin123456' }
const REMARK = `真实治理链路验收 ${new Date().toISOString().slice(0, 10)}`

const report = {
  generated_at: new Date().toISOString(),
  evidence_level: 'E1',
  mocked: false,
  frontend_url: FRONTEND,
  backend_url: BACKEND,
  scope_note:
    '真实登录、真实数据库、真实 API、真实 CSV 和页面深链；不代表真实设备下水、现场称重或外部用户试点。',
  steps: [],
  failure: null,
}

const logLines = []
let browser
let operatorContext
let adminContext

function log(message) {
  const line = `[${new Date().toISOString()}] ${message}`
  console.log(line)
  logLines.push(line)
}

function record(step, evidence) {
  report.steps.push({
    step,
    passed: true,
    at: new Date().toISOString(),
    ...evidence,
  })
  log(`PASS ${step}`)
}

function isBenignConsoleError(text) {
  return (
    /favicon/i.test(text) ||
    /Failed to load resource/i.test(text) ||
    /net::ERR_/i.test(text) ||
    /ERR_ABORTED/i.test(text)
  )
}

function assertNoRuntimeErrors(pageErrors, consoleErrors) {
  assert.deepEqual(pageErrors, [], `页面运行时错误: ${pageErrors.join(' | ')}`)
  const serious = consoleErrors.filter((text) => !isBenignConsoleError(text))
  assert.deepEqual(serious, [], `页面 console 错误: ${serious.join(' | ')}`)
}

async function loginViaUi(context, account, expectedRole) {
  const page = await context.newPage()
  const pageErrors = []
  const consoleErrors = []
  const loginResponses = []
  page.on('pageerror', (error) => pageErrors.push(error.message))
  page.on('console', (message) => {
    if (message.type() === 'error') consoleErrors.push(message.text())
  })
  page.on('response', (response) => {
    try {
      if (new URL(response.url()).pathname === '/api/v1/auth/login') {
        loginResponses.push(response)
      }
    } catch {
      // Ignore malformed third-party URLs.
    }
  })

  await page.goto(`${FRONTEND}/login`, { waitUntil: 'domcontentloaded', timeout: 30000 })
  await page.locator('#username').waitFor({ state: 'visible', timeout: 15000 })
  await page.locator('#password').waitFor({ state: 'visible' })
  await page.locator('.login__btn').waitFor({ state: 'visible' })
  await page.fill('#username', account.username)
  await page.fill('#password', account.password)
  await page.locator('.login__btn').click()
  await page.waitForURL((url) => url.pathname === '/dashboard', { timeout: 25000 })
  await page.locator('.dashboard').waitFor({ state: 'visible', timeout: 20000 })

  const response = loginResponses.at(-1)
  assert.ok(response, '未观察到 POST /api/v1/auth/login')
  assert.equal(response.status(), 200, `登录 HTTP ${response.status()}`)
  const body = await response.json()
  assert.equal(body.code, 0, `登录业务失败: ${body.message}`)
  assert.equal(body.data.role, expectedRole, `登录角色应为 ${expectedRole}`)
  assertNoRuntimeErrors(pageErrors, consoleErrors)

  const token = await page.evaluate(() => localStorage.getItem('seasight_token'))
  assert.ok(token, '登录后未保存 seasight_token')
  return {
    page,
    token,
    pageErrors,
    consoleErrors,
    evidence: {
      username: account.username,
      role: body.data.role,
      township_scope: body.data.township_scope ?? null,
      http_status: response.status(),
    },
  }
}

async function apiJson(context, token, method, endpoint, data, expectedStatus = 200) {
  const response = await context.request.fetch(`${FRONTEND}${endpoint}`, {
    method,
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: 'application/json',
    },
    ...(data === undefined ? {} : { data }),
    timeout: 30000,
  })
  assert.equal(
    response.status(),
    expectedStatus,
    `${method} ${endpoint} 应为 HTTP ${expectedStatus}，实际 ${response.status()}`,
  )
  let body
  try {
    body = await response.json()
  } catch {
    body = null
  }
  return { response, body }
}

async function okApi(context, token, method, endpoint, data) {
  const { response, body } = await apiJson(context, token, method, endpoint, data)
  assert.ok(body && typeof body === 'object', `${method} ${endpoint} 未返回 JSON`)
  assert.equal(body.code, 0, `${method} ${endpoint} 业务失败: ${body.message}`)
  return { response, body }
}

async function preflight() {
  const context = await browser.newContext()
  try {
    const frontend = await context.request.get(`${FRONTEND}/`, { timeout: 15000 })
    const backend = await context.request.get(`${BACKEND}/health`, { timeout: 15000 })
    assert.ok(frontend.ok(), `前端不可达: HTTP ${frontend.status()}`)
    assert.ok(backend.ok(), `后端健康检查不可达: HTTP ${backend.status()}`)
    const health = await backend.json()
    record('环境预检', {
      frontend_http: frontend.status(),
      backend_health_http: backend.status(),
      backend_status: health.status ?? null,
    })
  } finally {
    await context.close()
  }
}

async function main() {
  await access(BROWSER_PATH)
  await mkdir(OUT_DIR, { recursive: true })
  browser = await chromium.launch({ headless: true, executablePath: BROWSER_PATH })

  await preflight()

  operatorContext = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
  })
  const operatorLogin = await loginViaUi(operatorContext, OPERATOR, 'operator')
  record('operator 真实登录', operatorLogin.evidence)
  const operatorToken = operatorLogin.token

  const eventsResult = await okApi(
    operatorContext,
    operatorToken,
    'GET',
    '/api/v1/events?status=new&hours=720&page=1&page_size=200',
  )
  const candidates = (eventsResult.body.data?.items || []).filter(
    (event) => event.location_available && Number.isFinite(event.lng) && Number.isFinite(event.lat),
  )
  assert.ok(candidates.length > 0, '本辖区没有可用的真实待处理事件')
  const event = candidates[0]
  record('选取真实待处理事件', {
    event_id: event.event_id,
    status_before: event.status,
    lng: event.lng,
    lat: event.lat,
    main_class: event.main_class,
    available_new_events: candidates.length,
  })

  const robotsResult = await okApi(
    operatorContext,
    operatorToken,
    'GET',
    '/api/v1/robots',
  )
  const robots = robotsResult.body.data || []
  const robot =
    robots.find((item) => item.status === 'online' && !item.current_task_id) ||
    robots.find((item) => item.status === 'online')
  assert.ok(robot, '没有在线机器人可执行治理链路')
  record('选择在线机器人', {
    robot_id: robot.robot_id,
    name: robot.name,
    status: robot.status,
    current_task_id_before: robot.current_task_id ?? null,
  })

  const createResult = await okApi(
    operatorContext,
    operatorToken,
    'POST',
    '/api/v1/tasks',
    {
      event_id: event.event_id,
      target: { lng: event.lng, lat: event.lat },
      priority: 5,
    },
  )
  const task = createResult.body.data
  assert.ok(task?.task_id, '创建工单未返回 task_id')
  assert.equal(task.status, 'pending')
  assert.equal(task.event_id, event.event_id)
  report.task_id = task.task_id
  record('创建关联事件的 pending 工单', {
    task_id: task.task_id,
    event_id: task.event_id,
    robot_id: task.robot_id,
    status: task.status,
  })

  const transitions = []
  for (const status of ['assigned', 'navigating', 'collecting']) {
    const payload = { status }
    if (status === 'assigned') payload.robot_id = robot.robot_id
    const result = await okApi(
      operatorContext,
      operatorToken,
      'PATCH',
      `/api/v1/tasks/${task.task_id}`,
      payload,
    )
    assert.equal(result.body.data.status, status)
    transitions.push({
      status: result.body.data.status,
      assigned_at: result.body.data.assigned_at,
      ack_at: result.body.data.ack_at,
      started_at: result.body.data.started_at,
    })
  }
  record('工单状态推进 pending -> assigned -> navigating -> collecting', {
    transitions,
  })

  const completion = await okApi(
    operatorContext,
    operatorToken,
    'PATCH',
    `/api/v1/tasks/${task.task_id}`,
    {
      status: 'done',
      collected_weight: 12.5,
      review_result: 'confirmed',
      remark: REMARK,
    },
  )
  const completed = completion.body.data
  assert.equal(completed.status, 'done')
  assert.equal(Number(completed.collected_weight), 12.5)
  assert.equal(completed.review_result, 'confirmed')
  assert.equal(completed.remark, REMARK)
  assert.ok(completed.finished_at, '完成工单缺少 finished_at')
  record('结案并录入打捞量、复核结果和备注', {
    status: completed.status,
    collected_weight: Number(completed.collected_weight),
    review_result: completed.review_result,
    remark: completed.remark,
    finished_at: completed.finished_at,
  })

  const taskPage = operatorLogin.page
  const taskPageErrors = operatorLogin.pageErrors
  const taskConsoleErrors = operatorLogin.consoleErrors
  const responsePromise = taskPage.waitForResponse(
    (response) => {
      try {
        return new URL(response.url()).pathname === '/api/v1/tasks'
      } catch {
        return false
      }
    },
    { timeout: 25000 },
  )
  await taskPage.goto(
    `${FRONTEND}/tasks?task=${encodeURIComponent(task.task_id)}`,
    { waitUntil: 'domcontentloaded', timeout: 30000 },
  )
  assert.equal((await responsePromise).status(), 200, '工单列表 API 未返回 200')
  const drawer = taskPage.locator('.drawer__panel')
  await drawer.waitFor({ state: 'visible', timeout: 20000 })
  await taskPage.getByText(`工单详情 · ${task.task_id}`, { exact: true }).waitFor({
    state: 'visible',
    timeout: 15000,
  })
  const kv = await drawer.locator('.kv').evaluateAll((rows) => {
    const result = {}
    for (const row of rows) {
      const key = row.querySelector('.kv__k')?.textContent?.trim()
      const value = row.querySelector('.kv__v')?.textContent?.trim()
      if (key) result[key] = value || ''
    }
    return result
  })
  assert.equal(kv['事件编号'], event.event_id)
  assert.equal(kv['执行机器人'], robot.robot_id)
  assert.equal(kv['状态'], '已完成')
  assert.equal(kv['打捞重量'], '12.50 kg')
  assert.equal(kv['复核结果'], '确认清理')
  assert.equal(kv['备注'], REMARK)

  const screenshotPath = path.join(OUT_DIR, `task-${task.task_id}-detail.png`)
  await taskPage.screenshot({ path: screenshotPath, fullPage: true })
  assertNoRuntimeErrors(taskPageErrors, taskConsoleErrors)
  record('页面深链展开真实工单详情', {
    route: `/tasks?task=${task.task_id}`,
    drawer_visible: true,
    fields: kv,
    screenshot: screenshotPath,
  })

  const operatorAudit = await apiJson(
    operatorContext,
    operatorToken,
    'GET',
    '/api/v1/audit?page_size=20',
    undefined,
    403,
  )
  assert.notEqual(operatorAudit.body?.code, 0, 'operator 读取审计日志不应成功')
  record('operator 读取审计被真实拒绝', {
    endpoint: '/api/v1/audit?page_size=20',
    http_status: operatorAudit.response.status(),
    code: operatorAudit.body?.code ?? null,
    message: operatorAudit.body?.message ?? null,
  })

  const csvResponse = await operatorContext.request.get(`${FRONTEND}/api/v1/tasks/export`, {
    headers: { Authorization: `Bearer ${operatorToken}` },
    timeout: 30000,
  })
  assert.equal(csvResponse.status(), 200, `CSV HTTP ${csvResponse.status()}`)
  const contentType = (csvResponse.headers()['content-type'] || '').toLowerCase()
  assert.match(contentType, /text\/csv/, `CSV Content-Type 异常: ${contentType}`)
  const csvBuffer = await csvResponse.body()
  assert.ok(csvBuffer.length > 0, 'CSV 为空')
  assert.deepEqual([...csvBuffer.subarray(0, 3)], [0xef, 0xbb, 0xbf], 'CSV 缺少 UTF-8 BOM')
  const csvText = csvBuffer.toString('utf8')
  assert.ok(csvText.includes('任务编号'), 'CSV 缺少任务编号表头')
  assert.ok(csvText.includes(task.task_id), 'CSV 未包含新完成任务')
  assert.ok(csvText.includes('12.50'), 'CSV 未包含真实打捞量')
  assert.ok(csvText.includes('确认清理'), 'CSV 未包含复核结果')
  const csvPath = path.join(OUT_DIR, `tasks-${task.task_id}.csv`)
  await writeFile(csvPath, csvBuffer)
  record('真实 CSV 导出包含本工单', {
    endpoint: '/api/v1/tasks/export',
    http_status: csvResponse.status(),
    content_type: contentType,
    bytes: csvBuffer.length,
    utf8_bom: true,
    contains_task_id: true,
    contains_weight: '12.50',
    contains_review: '确认清理',
    sha256: createHash('sha256').update(csvBuffer).digest('hex'),
    saved_as: csvPath,
  })

  const eventAfter = await okApi(
    operatorContext,
    operatorToken,
    'GET',
    `/api/v1/events/${event.event_id}`,
  )
  assert.equal(eventAfter.body.data.status, 'resolved', '工单完成后关联事件应为 resolved')
  record('完成工单同步关闭关联事件', {
    event_id: event.event_id,
    status_before: event.status,
    status_after: eventAfter.body.data.status,
  })

  adminContext = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
  })
  const adminLogin = await loginViaUi(adminContext, ADMIN, 'admin')
  record('admin 真实登录', adminLogin.evidence)

  const createAudit = await okApi(
    adminContext,
    adminLogin.token,
    'GET',
    '/api/v1/audit?action=task_create&page_size=200',
  )
  const createRows = (createAudit.body.data?.items || []).filter(
    (item) => item.target_type === 'task' && item.target_id === task.task_id,
  )
  assert.ok(createRows.length > 0, '审计日志未记录 task_create')
  assert.equal(createRows[0].username, 'operator')

  const updateAudit = await okApi(
    adminContext,
    adminLogin.token,
    'GET',
    '/api/v1/audit?action=task_status_update&page_size=200',
  )
  const updateRows = (updateAudit.body.data?.items || []).filter(
    (item) => item.target_type === 'task' && item.target_id === task.task_id,
  )
  assert.ok(updateRows.length >= 4, `审计中状态更新少于 4 条，实际 ${updateRows.length}`)
  const details = updateRows.map((item) => item.detail)
  for (const status of ['assigned', 'navigating', 'collecting', 'done']) {
    assert.ok(
      details.some((detail) => String(detail).includes(status)),
      `审计日志未记录状态 ${status}`,
    )
  }
  record('admin 按工单号回溯完整审计链', {
    task_create_records: createRows.length,
    task_status_update_records: updateRows.length,
    usernames: [...new Set([...createRows, ...updateRows].map((item) => item.username))],
    statuses: ['assigned', 'navigating', 'collecting', 'done'],
    create_audit_id: createRows[0].id,
  })

  assertNoRuntimeErrors(adminLogin.pageErrors, adminLogin.consoleErrors)
  report.summary = {
    passed: report.steps.length,
    failed: 0,
    mocked: 0,
  }
}

async function writeArtifacts() {
  report.generated_at = new Date().toISOString()
  await mkdir(OUT_DIR, { recursive: true })
  const stamp = report.generated_at.replaceAll(':', '-').replace(/\.\d{3}Z$/, 'Z')
  const reportPath = path.join(OUT_DIR, 'latest.json')
  const logPath = path.join(OUT_DIR, `run-${stamp}.log`)
  await writeFile(reportPath, `${JSON.stringify(report, null, 2)}\n`, 'utf8')
  await writeFile(logPath, `${logLines.join('\n')}\n`, 'utf8')
  log(`报告已写入: ${reportPath}`)
  console.log(`证据日志: ${logPath}`)
}

try {
  await main()
} catch (error) {
  report.failure = {
    message: error.message,
    stack: error.stack || String(error),
  }
  report.summary = {
    passed: report.steps.length,
    failed: 1,
    mocked: 0,
  }
  log(`FAIL ${error.stack || error}`)
  process.exitCode = 1
} finally {
  if (operatorContext) await operatorContext.close()
  if (adminContext) await adminContext.close()
  if (browser) await browser.close()
  await writeArtifacts()
  if (!process.exitCode) {
    console.log(`真实治理链路验收通过 ${report.steps.length} 步`)
  }
}
