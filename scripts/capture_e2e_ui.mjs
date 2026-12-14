#!/usr/bin/env node
/** 截取本轮真实闭环的平台 UI 证据（真实登录、真实 API 数据）。 */

import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const { chromium } = require(
  process.env.PLAYWRIGHT_CORE_PATH ||
    path.join(ROOT, '_work', 'pw', 'node_modules', 'playwright-core'),
)
const FRONTEND = process.env.SEASIGHT_FRONTEND_URL || 'http://127.0.0.1:5173'
const BROWSER =
  process.env.SEASIGHT_BROWSER_PATH ||
  'C:\\Users\\Liii\\AppData\\Local\\ms-playwright\\chromium-1255\\chrome-win64\\chrome.exe'
const A_TASK = 'tsk_20261206_516f04'
const A_EVENT = 'evt_e2e_20261206155845_7bc02190'
const B_TASK = 'tsk_20261206_eb56a3'

async function main() {
  await mkdir(path.join(ROOT, 'artifacts', 'detection-to-archive'), { recursive: true })
  await mkdir(path.join(ROOT, 'artifacts', 'approval-workflow'), { recursive: true })
  const browser = await chromium.launch({ executablePath: BROWSER, headless: true })
  const context = await browser.newContext({ viewport: { width: 1600, height: 1000 } })
  const page = await context.newPage()
  const pageErrors = []
  const consoleErrors = []
  page.on('pageerror', (error) => pageErrors.push(error.message))
  page.on('console', (message) => {
    if (message.type() === 'error') consoleErrors.push(message.text())
  })

  await page.goto(`${FRONTEND}/login`, { waitUntil: 'domcontentloaded', timeout: 30000 })
  await page.locator('.login-demo__item', { hasText: 'admin' }).click()
  await page.waitForFunction(
    () => {
      const username = document.querySelector('#username')
      const password = document.querySelector('#password')
      return username?.value === 'admin' && password?.value?.length > 0
    },
    { timeout: 10000 },
  )
  await page.locator('.login__btn').click()
  await page.waitForURL((url) => url.pathname === '/dashboard', { timeout: 25000 })
  await page.locator('.dashboard').waitFor({ state: 'visible', timeout: 20000 })

  const shots = []
  async function capture(route, visibleNeedles, bodyNeedles, file) {
    await page.goto(`${FRONTEND}${route}`, {
      waitUntil: 'domcontentloaded',
      timeout: 30000,
    })
    for (const needle of visibleNeedles) {
      await page.getByText(needle, { exact: false }).first().waitFor({ timeout: 20000 })
    }
    await page.waitForTimeout(1200)
    const body = await page.locator('body').innerText()
    for (const needle of bodyNeedles) assert.ok(body.includes(needle), `页面缺少「${needle}」`)
    const target = path.join(ROOT, file)
    await page.screenshot({ path: target, fullPage: true })
    shots.push({ route, file, bytes: (await import('node:fs')).statSync(target).size })
  }

  await capture(
    `/tasks?task=${A_TASK}`,
    [A_TASK],
    [A_TASK, '已完成', '12.5', '确认清理'],
    'artifacts/detection-to-archive/task-ui.png',
  )
  await capture(
    `/events?event=${A_EVENT}`,
    [A_EVENT],
    [A_EVENT, '已清理'],
    'artifacts/detection-to-archive/event-ui.png',
  )
  await capture(
    `/tasks?task=${B_TASK}`,
    [B_TASK],
    [B_TASK, '已派单', 'RBT-001'],
    'artifacts/approval-workflow/task-ui.png',
  )

  assert.deepEqual(pageErrors, [], `pageerror: ${pageErrors.join(' | ')}`)
  assert.deepEqual(consoleErrors, [], `console error: ${consoleErrors.join(' | ')}`)
  console.log(JSON.stringify({ ok: true, shots, pageErrors, consoleErrors }, null, 2))
  await browser.close()
}

main().catch(async (error) => {
  console.error(error)
  process.exit(1)
})