#!/usr/bin/env node
/**
 * 真实人工审批链路验收（E1）。
 *
 * 只使用运行中的演示后端、真实登录、真实数据库和真实 API：
 *   operator 发起 WRITE 风险 run
 *   -> run 停在 waiting_approval
 *   -> operator 决定被真实拒绝为 403
 *   -> approver 通过并完成派单
 *   -> admin 拒绝另一条 run，验证 approval_rejected
 *   -> 验证决定不可重复、审批记录已落库、审计可回溯
 *
 * 本脚本会创建真实审批记录和一条演示工单。演示库可用
 * scripts/demo-reset.ps1 重置。
 */

import assert from 'node:assert/strict'
import { mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const OUT_DIR = path.join(ROOT, 'artifacts', 'approval-workflow')
const BASE = process.env.SEASIGHT_FRONTEND_URL || 'http://127.0.0.1:8088'
const STAMP = new Date().toISOString().replaceAll(':', '-').replace(/\.\d+Z$/, 'Z')

const ACCOUNTS = {
  operator: {
    username: process.env.SEASIGHT_OPERATOR_USER || 'operator',
    password: process.env.SEASIGHT_OPERATOR_PASSWORD || 'operator123456',
  },
  approver: {
    username: process.env.SEASIGHT_APPROVER_USER || 'approver',
    password: process.env.SEASIGHT_APPROVER_PASSWORD || 'approver123456',
  },
  admin: {
    username: process.env.SEASIGHT_ADMIN_USER || 'admin',
    password: process.env.SEASIGHT_ADMIN_PASSWORD || 'admin123456',
  },
}

const report = {
  generated_at: new Date().toISOString(),
  evidence_level: 'E1',
  evidence_type: 'real API approval workflow',
  mocked: false,
  base_url: BASE,
  scope_note:
    '真实登录、真实数据库和真实 API；不代表真实设备动作、现场审批制度或外部用户试点。',
  checks: [],
  evidence: {
    runtime: null,
    approved: null,
    rejected: null,
    audit: null,
  },
  result: 'running',
  failure: null,
}

const logLines = []

function log(message) {
  const line = `[${new Date().toISOString()}] ${message}`
  console.log(line)
  logLines.push(line)
}

function record(name, details = {}) {
  report.checks.push({
    name,
    passed: true,
    at: new Date().toISOString(),
    ...details,
  })
  log(`PASS ${name}`)
}

async function request(endpoint, { method = 'GET', token, body } = {}) {
  const response = await fetch(`${BASE}${endpoint}`, {
    method,
    headers: {
      Accept: 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    signal: AbortSignal.timeout(30000),
  })
  const text = await response.text()
  let json = null
  try {
    json = text ? JSON.parse(text) : null
  } catch {
    throw new Error(`${method} ${endpoint} 返回非 JSON：${text.slice(0, 200)}`)
  }
  return { response, json }
}

function assertHttp(result, expected, label) {
  assert.equal(
    result.response.status,
    expected,
    `${label} 应为 HTTP ${expected}，实际 ${result.response.status}: ${JSON.stringify(result.json)}`,
  )
}

function assertBusinessOk(result, label) {
  assertHttp(result, 200, label)
  assert.equal(result.json?.code, 0, `${label} 业务失败: ${result.json?.message}`)
  return result.json.data
}

async function login(role) {
  const account = ACCOUNTS[role]
  const result = await request('/api/v1/auth/login', {
    method: 'POST',
    body: account,
  })
  assertHttp(result, 200, `${role} 登录`)
  assert.equal(result.json?.code, 0, `${role} 登录失败: ${result.json?.message}`)
  const data = result.json.data
  assert.ok(data?.access_token, `${role} 登录未返回 access_token`)
  assert.equal(data.role, role, `${role} 登录角色不一致`)
  record(`${role} 真实登录`, {
    username: account.username,
    role: data.role,
    township_scope: data.township_scope ?? null,
  })
  return data.access_token
}

async function listNewEvents(token) {
  const result = await request(
    '/api/v1/events?status=new&hours=720&page=1&page_size=200',
    { token },
  )
  const data = assertBusinessOk(result, '读取待处理事件')
  return (data.items || []).filter(
    (event) =>
      event.location_available &&
      Number.isFinite(event.lng) &&
      Number.isFinite(event.lat),
  )
}

async function startWaitingRun({
  primaryToken,
  fallbackToken,
  primaryEvents,
  fallbackEvents,
  suffix,
}) {
  const attempted = []
  const queue = [
    ...primaryEvents
      .slice(0, 30)
      .map((event) => ({ event, token: primaryToken, role: 'operator' })),
    ...fallbackEvents
      .filter(
        (event) =>
          !primaryEvents
            .slice(0, 30)
            .some((candidate) => candidate.event_id === event.event_id),
      )
      .slice(0, 30)
      .map((event) => ({ event, token: fallbackToken, role: 'admin' })),
  ]
  for (const { event, token, role } of queue) {
    const result = await request('/api/v1/agents/runs', {
      method: 'POST',
      token,
      body: {
        event_id: event.event_id,
        idempotency_key: `approval-acceptance-${STAMP}-${suffix}-${event.event_id}`,
      },
    })
    assertHttp(result, 200, `发起 run (${event.event_id})`)
    if (result.json?.code === 0) {
      const run = result.json.data
      attempted.push({
        event_id: event.event_id,
        run_id: run.run_id,
        status: run.status,
      })
      if (run.status === 'waiting_approval') {
        assert.ok(
          run.pending_approval_ids?.length > 0,
          `run ${run.run_id} 处于 waiting_approval 但没有审批项`,
        )
        return { event, run, attempted, startRole: role }
      }
      if (!['succeeded', 'failed'].includes(run.status)) {
        throw new Error(
          `run ${run.run_id} 未进入预期审批态，实际 ${run.status}`,
        )
      }
      continue
    }
    assert.ok(
      [6006, 6007].includes(result.json?.code),
      `发起 run 失败且不是可跳过的业务冲突: code=${result.json?.code} ${result.json?.message}`,
    )
    attempted.push({
      event_id: event.event_id,
      code: result.json.code,
      message: result.json.message,
    })
  }
  throw new Error(
    `没有事件能进入 waiting_approval；尝试记录=${JSON.stringify(attempted)}`,
  )
}

async function listApprovals(token) {
  const result = await request('/api/v1/agents/approvals', { token })
  return assertBusinessOk(result, '读取审批列表')
}

async function decide(token, approvalId, decision, reason) {
  return request(`/api/v1/agents/approvals/${approvalId}/decide`, {
    method: 'POST',
    token,
    body: { decision, reason },
  })
}

async function getRun(token, runId) {
  const result = await request(`/api/v1/agents/runs/${runId}`, { token })
  return assertBusinessOk(result, `读取 run ${runId}`)
}

async function getAudit(token, username) {
  const result = await request(
    `/api/v1/audit?username=${encodeURIComponent(username)}&page=1&page_size=200`,
    { token },
  )
  return assertBusinessOk(result, `读取 ${username} 审计`)
}

async function main() {
  await mkdir(OUT_DIR, { recursive: true })

  const health = await fetch(`${BASE}/health`, {
    signal: AbortSignal.timeout(10000),
  })
  assert.equal(health.status, 200, `后端健康检查 HTTP ${health.status}`)
  record('环境预检', { health_http: health.status })

  const operatorToken = await login('operator')
  const approverToken = await login('approver')
  const adminToken = await login('admin')

  const runtimeResult = await request('/api/v1/agents/runtime/status', {
    token: operatorToken,
  })
  const runtime = assertBusinessOk(runtimeResult, '读取 Agent 运行时状态')
  assert.equal(
    runtime.require_approval_for_write,
    true,
    '演示环境未启用 WRITE 审批，不能做真实审批回归',
  )
  report.evidence.runtime = {
    state: runtime.state,
    require_approval_for_write: runtime.require_approval_for_write,
    approval_risk_levels: runtime.approval_risk_levels,
    model_available: runtime.model_available,
    rule_mode: runtime.rule_mode,
  }
  record('运行时审批策略已生效', report.evidence.runtime)

  const operatorEvents = await listNewEvents(operatorToken)
  const events = await listNewEvents(adminToken)
  assert.ok(events.length >= 2, `全辖区待审批事件不足 2 条，实际 ${events.length}`)
  record('选取真实待处理事件', {
    available_new_events: events.length,
    operator_scope_new_events: operatorEvents.length,
    candidates: events.slice(0, 8).map((event) => event.event_id),
  })

  const approvedStart = await startWaitingRun({
    primaryToken: operatorToken,
    fallbackToken: adminToken,
    primaryEvents: operatorEvents,
    fallbackEvents: events,
    suffix: 'approved',
  })
  const approvedApprovalId = approvedStart.run.pending_approval_ids[0]
  record('有写权限账号发起 run 并停在 waiting_approval', {
    event_id: approvedStart.event.event_id,
    run_id: approvedStart.run.run_id,
    approval_id: approvedApprovalId,
    start_role: approvedStart.startRole,
    attempted: approvedStart.attempted,
  })

  const approverApprovals = await listApprovals(approverToken)
  const approverApproval = approverApprovals.find(
    (item) => item.approval_id === approvedApprovalId,
  )
  assert.ok(approverApproval, 'approver 审批列表未看到待决定审批项')
  assert.equal(approverApproval.run_id, approvedStart.run.run_id)
  assert.equal(approverApproval.decision, null)
  record('approver 审批队列可见', {
    approval_id: approvedApprovalId,
    requested_action: approverApproval.requested_action,
    risk_level: approverApproval.risk_level,
    requested_by: approverApproval.requested_by,
  })

  const denied = await decide(
    operatorToken,
    approvedApprovalId,
    'approved',
    'operator 不应有审批权限',
  )
  assertHttp(denied, 403, 'operator 审批决定')
  assert.equal(denied.json?.code, 1004, 'operator 审批拒绝错误码应为 1004')
  record('operator 决定被真实拒绝', {
    http_status: denied.response.status,
    code: denied.json.code,
    message: denied.json.message,
  })

  const approved = await decide(
    approverToken,
    approvedApprovalId,
    'approved',
    '真实审批回归：同意派单',
  )
  const approvedRun = assertBusinessOk(approved, 'approver 通过审批')
  report.evidence.approved = {
    event_id: approvedStart.event.event_id,
    run_id: approvedRun.run_id,
    approval_id: approvedApprovalId,
    task_id: approvedRun.task_id,
    status: approvedRun.status,
    error_code: approvedRun.error_code,
    termination_reason: approvedRun.termination_reason,
    terminal_step: (approvedRun.steps || []).find(
      (step) => step.step_type === 'terminal',
    ) || null,
    decision: 'approved',
    decided_by: 'approver',
    started_by_role: approvedStart.startRole,
  }
  assert.equal(approvedRun.status, 'succeeded')
  assert.ok(approvedRun.task_id, '审批通过后未创建工单')
  assert.deepEqual(approvedRun.pending_approval_ids, [])
  const approvedRunReloaded = await getRun(operatorToken, approvedRun.run_id)
  assert.equal(approvedRunReloaded.status, 'succeeded')
  record('approver 通过后 run 恢复并完成派单', report.evidence.approved)

  const duplicate = await decide(
    adminToken,
    approvedApprovalId,
    'rejected',
    '重复决定应被拒绝',
  )
  assertHttp(duplicate, 200, '重复审批决定')
  assert.equal(duplicate.json?.code, 6003, '重复审批应返回 6003')
  record('审批项不可重复决定', {
    http_status: duplicate.response.status,
    code: duplicate.json.code,
    message: duplicate.json.message,
  })

  const approvedRecords = await listApprovals(adminToken)
  const approvedRecord = approvedRecords.find(
    (item) => item.approval_id === approvedApprovalId,
  )
  assert.ok(approvedRecord, '管理员审批列表缺少已通过记录')
  assert.equal(approvedRecord.decision, 'approved')
  assert.equal(approvedRecord.decided_by, ACCOUNTS.approver.username)
  assert.ok(approvedRecord.decided_at, '审批记录缺少 decided_at')

  const remainingEvents = events.filter(
    (event) => event.event_id !== approvedStart.event.event_id,
  )
  const rejectedStart = await startWaitingRun({
    primaryToken: operatorToken,
    fallbackToken: adminToken,
    primaryEvents: operatorEvents.filter(
      (event) => event.event_id !== approvedStart.event.event_id,
    ),
    fallbackEvents: remainingEvents,
    suffix: 'rejected',
  })
  const rejectedApprovalId = rejectedStart.run.pending_approval_ids[0]
  record('另一条 run 进入等待审批', {
    event_id: rejectedStart.event.event_id,
    run_id: rejectedStart.run.run_id,
    approval_id: rejectedApprovalId,
    start_role: rejectedStart.startRole,
  })

  const rejected = await decide(
    adminToken,
    rejectedApprovalId,
    'rejected',
    '真实审批回归：本次不派单',
  )
  const rejectedRun = assertBusinessOk(rejected, 'admin 拒绝审批')
  assert.equal(rejectedRun.status, 'failed')
  assert.equal(rejectedRun.error_code, 'approval_rejected')
  assert.equal(rejectedRun.task_id, null)
  report.evidence.rejected = {
    event_id: rejectedStart.event.event_id,
    run_id: rejectedRun.run_id,
    approval_id: rejectedApprovalId,
    status: rejectedRun.status,
    error_code: rejectedRun.error_code,
    decision: 'rejected',
    decided_by: 'admin',
    task_id: rejectedRun.task_id,
  }
  record('admin 拒绝后安全终止且不派单', report.evidence.rejected)

  const auditUsernames = new Set([
    ACCOUNTS.operator.username,
    ACCOUNTS.approver.username,
    ACCOUNTS.admin.username,
  ])
  const auditEntries = await Promise.all(
    [...auditUsernames].map(async (username) => [
      username,
      await getAudit(adminToken, username),
    ]),
  )
  const auditByUsername = Object.fromEntries(auditEntries)
  const startUsername =
    approvedStart.startRole === 'operator'
      ? ACCOUNTS.operator.username
      : ACCOUNTS.admin.username
  const operatorAudit = auditByUsername[startUsername]
  const approverAudit = auditByUsername[ACCOUNTS.approver.username]
  const adminAudit = auditByUsername[ACCOUNTS.admin.username]
  const operatorStartAudit = operatorAudit.items.find(
    (item) =>
      item.action === 'agent_run_start' &&
      item.target_id === approvedRun.run_id,
  )
  const approverDecisionAudit = approverAudit.items.find(
    (item) =>
      item.action === 'agent_approval_decide' &&
      item.target_id === approvedApprovalId,
  )
  const adminDecisionAudit = adminAudit.items.find(
    (item) =>
      item.action === 'agent_approval_decide' &&
      item.target_id === rejectedApprovalId,
  )
  assert.ok(operatorStartAudit, '缺少 operator 发起 run 审计')
  assert.ok(approverDecisionAudit, '缺少 approver 审批通过审计')
  assert.ok(adminDecisionAudit, '缺少 admin 审批拒绝审计')
  report.evidence.audit = {
    operator_start: {
      id: operatorStartAudit.id,
      action: operatorStartAudit.action,
      target_id: operatorStartAudit.target_id,
    },
    approver_decision: {
      id: approverDecisionAudit.id,
      action: approverDecisionAudit.action,
      target_id: approverDecisionAudit.target_id,
    },
    admin_decision: {
      id: adminDecisionAudit.id,
      action: adminDecisionAudit.action,
      target_id: adminDecisionAudit.target_id,
    },
  }
  record('审批决定与发起动作可审计', report.evidence.audit)

  report.result = 'passed'
}

async function persist() {
  await mkdir(OUT_DIR, { recursive: true })
  await writeFile(
    path.join(OUT_DIR, 'latest.json'),
    `${JSON.stringify(report, null, 2)}\n`,
    'utf8',
  )
  await writeFile(
    path.join(OUT_DIR, `run-${STAMP}.log`),
    `${logLines.join('\n')}\n`,
    'utf8',
  )
}

try {
  await main()
  await persist()
  log(`Approval workflow: ${report.checks.length}/${report.checks.length} passed`)
  log(`Report: ${path.join(OUT_DIR, 'latest.json')}`)
} catch (error) {
  report.result = 'failed'
  report.failure = {
    message: error instanceof Error ? error.message : String(error),
    stack: error instanceof Error ? error.stack : null,
    at: new Date().toISOString(),
  }
  log(`FAIL ${report.failure.message}`)
  await persist()
  process.exitCode = 1
}
