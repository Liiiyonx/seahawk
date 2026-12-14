#!/usr/bin/env node
/**
 * Mobile viewport acceptance for the Oceanus frontend.
 *
 * This is a browser viewport simulation, not physical-device acceptance.
 * It covers the three phone widths used by the competition evidence package
 * and checks page overflow, clipped controls, control overlap, table scrolling,
 * uncaught page errors, and serious console errors.
 */

import assert from 'node:assert/strict'
import { access, mkdir, readFile, writeFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const playwright = require(process.env.PLAYWRIGHT_CORE_PATH || 'playwright-core')
const { chromium } = playwright

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const FRONTEND = process.env.SEASIGHT_FRONTEND_URL || 'http://127.0.0.1:8088'
const BROWSER_PATH =
  process.env.SEASIGHT_BROWSER_PATH ||
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'
const OUT_DIR = path.join(ROOT, 'artifacts', 'mobile-viewport')
const ADMIN_STATE_PATH = path.join(
  ROOT,
  'artifacts',
  'browser-acceptance',
  'admin-storage.json',
)

const VIEWPORTS = [
  { name: 'iphone-x', width: 375, height: 812 },
  { name: 'iphone-14', width: 390, height: 844 },
  { name: 'iphone-pro-max', width: 430, height: 932 },
]

const ROUTES = [
  { path: '/login', root: '.login__card', authenticated: false },
  { path: '/dashboard', root: '.dashboard', authenticated: true },
  { path: '/events', root: '.page', authenticated: true },
  { path: '/tasks', root: '.page', authenticated: true },
  { path: '/devices', root: '.page', authenticated: true },
  { path: '/reports', root: '.page', authenticated: true },
  { path: '/agents', root: '.agents', authenticated: true },
  { path: '/knowledge', root: '.knowledge', authenticated: true },
  { path: '/assistant', root: '.chat', authenticated: true },
  { path: '/vision-compare', root: '.vcompare', authenticated: true },
]

const logLines = []

function log(message) {
  const line = `[${new Date().toISOString()}] ${message}`
  console.log(line)
  logLines.push(line)
}

function isBenignConsoleError(text) {
  return (
    /favicon/i.test(text) ||
    /Failed to load resource/i.test(text) ||
    /net::ERR_/i.test(text) ||
    /ERR_ABORTED/i.test(text)
  )
}

function safeName(value) {
  return value.replaceAll('/', '-').replace(/^-/, '')
}

async function auditLayout(page) {
  return page.evaluate(() => {
    const viewportWidth = document.documentElement.clientWidth
    const viewportHeight = window.innerHeight
    const elements = [...document.querySelectorAll('body *')]
    const interactiveSelector =
      'button, a[href], input, select, textarea, [role="button"], [role="link"], [role="tab"]'
    const clippedPanels = []
    const clippedControls = []
    const overflowText = []
    const controlRects = []
    const tableIssues = []

    function visible(style, rect) {
      return (
        style.display !== 'none' &&
        style.visibility !== 'hidden' &&
        Number(style.opacity) !== 0 &&
        rect.width > 0 &&
        rect.height > 0
      )
    }

    function describe(el) {
      const id = el.id ? `#${el.id}` : ''
      const classes = [...el.classList]
        .slice(0, 4)
        .map((name) => `.${name}`)
        .join('')
      return `${el.tagName.toLowerCase()}${id}${classes}`
    }

    function horizontalScrollerFor(el) {
      let parent = el.parentElement
      while (parent && parent !== document.body) {
        const style = getComputedStyle(parent)
        if (
          (style.overflowX === 'auto' || style.overflowX === 'scroll') &&
          parent.scrollWidth > parent.clientWidth + 1
        ) {
          return parent
        }
        parent = parent.parentElement
      }
      return null
    }

    for (const el of elements) {
      const style = getComputedStyle(el)
      const rect = el.getBoundingClientRect()
      if (!visible(style, rect)) continue

      // Leaflet tiles and markers are clipped by the map viewport by design.
      if (
        el.closest('.leaflet-container') &&
        !el.classList.contains('leaflet-container')
      ) {
        continue
      }

      const scroller = horizontalScrollerFor(el)
      if (
        (rect.left < -1 || rect.right > viewportWidth + 1) &&
        !scroller
      ) {
        clippedPanels.push({
          element: describe(el),
          left: Math.round(rect.left),
          right: Math.round(rect.right),
          width: Math.round(rect.width),
          viewport_width: viewportWidth,
        })
      }

      if (
        el.matches('button, a[href], input, select, textarea, [role="button"], [role="link"], [role="tab"]') &&
        el.type !== 'range' &&
        (el.scrollWidth > el.clientWidth + 2 ||
          el.scrollHeight > el.clientHeight + 2) &&
        style.overflowX !== 'auto' &&
        style.overflowX !== 'scroll'
      ) {
        clippedControls.push({
          element: describe(el),
          text: (el.textContent || el.getAttribute('aria-label') || '')
            .trim()
            .replace(/\s+/g, ' ')
            .slice(0, 80),
          client_width: el.clientWidth,
          scroll_width: el.scrollWidth,
          client_height: el.clientHeight,
          scroll_height: el.scrollHeight,
        })
      }

      if (
        el.children.length === 0 &&
        (el.textContent || '').trim().length > 1 &&
        el.scrollWidth > el.clientWidth + 3 &&
        style.overflowX !== 'auto' &&
        style.overflowX !== 'scroll' &&
        style.textOverflow !== 'ellipsis' &&
        !scroller
      ) {
        overflowText.push({
          element: describe(el),
          text: el.textContent.trim().slice(0, 80),
          client_width: el.clientWidth,
          scroll_width: el.scrollWidth,
        })
      }

      if (
        el.matches(interactiveSelector) &&
        !el.closest('.tabbar') &&
        !el.closest('.login__reveal')
      ) {
        controlRects.push({
          element: describe(el),
          text: (el.textContent || el.getAttribute('aria-label') || '')
            .trim()
            .replace(/\s+/g, ' ')
            .slice(0, 60),
          left: rect.left,
          top: rect.top,
          right: rect.right,
          bottom: rect.bottom,
          width: rect.width,
          height: rect.height,
        })
      }
    }

    const overlappingControls = []
    for (let i = 0; i < controlRects.length; i += 1) {
      for (let j = i + 1; j < controlRects.length; j += 1) {
        const a = controlRects[i]
        const b = controlRects[j]
        const overlapWidth = Math.min(a.right, b.right) - Math.max(a.left, b.left)
        const overlapHeight = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)
        if (overlapWidth <= 8 || overlapHeight <= 8) continue
        const area = overlapWidth * overlapHeight
        const smallerArea = Math.min(a.width * a.height, b.width * b.height)
        if (smallerArea > 0 && area / smallerArea < 0.35) continue
        overlappingControls.push({
          first: a.element,
          first_text: a.text,
          second: b.element,
          second_text: b.text,
          overlap_width: Math.round(overlapWidth),
          overlap_height: Math.round(overlapHeight),
        })
      }
    }

    for (const table of document.querySelectorAll('table')) {
      const style = getComputedStyle(table)
      const rect = table.getBoundingClientRect()
      if (!visible(style, rect)) continue
      const scroller = horizontalScrollerFor(table)
      const tableOverflowsViewport = rect.right > viewportWidth + 1
      if (tableOverflowsViewport && !scroller) {
        tableIssues.push({
          element: describe(table),
          issue: 'table exceeds viewport without a horizontal scroll container',
          left: Math.round(rect.left),
          right: Math.round(rect.right),
          width: Math.round(rect.width),
          viewport_width: viewportWidth,
        })
      }
    }

    return {
      viewport: { width: viewportWidth, height: viewportHeight },
      document_scroll_width: document.documentElement.scrollWidth,
      body_scroll_width: document.body.scrollWidth,
      clipped_panels: clippedPanels.slice(0, 30),
      clipped_controls: clippedControls.slice(0, 30),
      overlapping_controls: overlappingControls.slice(0, 30),
      overflow_text: overflowText.slice(0, 30),
      table_issues: tableIssues.slice(0, 30),
      viewport_height: viewportHeight,
    }
  })
}

async function auditAccessibility(page) {
  const audit = await page.evaluate(() => {
    const interactiveSelector =
      'button, a[href], input, select, textarea, [role="button"], [role="link"], [role="tab"]'
    const unnamedControls = []
    const unlabeledFields = []
    const missingImageAlt = []
    const smallTouchTargets = []
    const duplicateIds = []
    const seenIds = new Set()

    function visible(el) {
      const style = getComputedStyle(el)
      const rect = el.getBoundingClientRect()
      return (
        style.display !== 'none' &&
        style.visibility !== 'hidden' &&
        Number(style.opacity) !== 0 &&
        rect.width > 0 &&
        rect.height > 0
      )
    }

    function describe(el) {
      const id = el.id ? `#${el.id}` : ''
      const classes = [...el.classList]
        .slice(0, 4)
        .map((name) => `.${name}`)
        .join('')
      return `${el.tagName.toLowerCase()}${id}${classes}`
    }

    function accessibleName(el) {
      const ariaLabel = (el.getAttribute('aria-label') || '').trim()
      if (ariaLabel) return ariaLabel
      const labelledBy = (el.getAttribute('aria-labelledby') || '')
        .split(/\s+/)
        .filter(Boolean)
        .map((id) => document.getElementById(id)?.textContent || '')
        .join(' ')
        .trim()
      if (labelledBy) return labelledBy
      const labels = [...(el.labels || [])]
        .map((label) => label.textContent || '')
        .join(' ')
        .trim()
      if (labels) return labels
      const title = (el.getAttribute('title') || '').trim()
      if (title) return title
      const text = (el.textContent || '').trim().replace(/\s+/g, ' ')
      if (text) return text
      const image = el.querySelector('img[alt]')
      if (image) return image.getAttribute('alt').trim()
      if (el instanceof HTMLInputElement && ['submit', 'button', 'reset'].includes(el.type)) {
        return el.value.trim()
      }
      return ''
    }

    for (const el of document.querySelectorAll('[id]')) {
      if (seenIds.has(el.id)) duplicateIds.push(el.id)
      seenIds.add(el.id)
    }

    for (const el of document.querySelectorAll(interactiveSelector)) {
      if (!visible(el) || el.disabled || el.getAttribute('aria-hidden') === 'true') continue
      const name = accessibleName(el)
      if (!name) {
        unnamedControls.push({
          element: describe(el),
          placeholder: el.getAttribute('placeholder') || '',
        })
      }
      if (el.matches('input, select, textarea')) {
        const hasLabel =
          (el.labels && el.labels.length > 0) ||
          !!el.getAttribute('aria-label') ||
          !!el.getAttribute('aria-labelledby') ||
          !!el.getAttribute('title')
        if (!hasLabel) {
          unlabeledFields.push({
            element: describe(el),
            placeholder: el.getAttribute('placeholder') || '',
          })
        }
      }
      const rect = el.getBoundingClientRect()
      if (rect.width < 24 || rect.height < 24) {
        smallTouchTargets.push({
          element: describe(el),
          text: name.slice(0, 60),
          width: Math.round(rect.width * 10) / 10,
          height: Math.round(rect.height * 10) / 10,
        })
      }
    }

    for (const image of document.querySelectorAll('img')) {
      if (visible(image) && !image.hasAttribute('alt')) {
        missingImageAlt.push(describe(image))
      }
    }

    return {
      unnamed_controls: unnamedControls.slice(0, 30),
      unlabeled_fields: unlabeledFields.slice(0, 30),
      missing_image_alt: missingImageAlt.slice(0, 30),
      small_touch_targets: smallTouchTargets.slice(0, 30),
      duplicate_ids: [...new Set(duplicateIds)].slice(0, 30),
      document_language: document.documentElement.lang || '',
      document_title: document.title || '',
    }
  })

  await page.evaluate(() => document.activeElement?.blur())
  await page.keyboard.press('Tab')
  const keyboard = await page.evaluate(() => {
    const el = document.activeElement
    if (!el || el === document.body) {
      return { reached_control: false, focus_visible: false, element: '' }
    }
    const style = getComputedStyle(el)
    const rect = el.getBoundingClientRect()
    return {
      reached_control: true,
      focus_visible:
        style.outlineStyle !== 'none' ||
        parseFloat(style.outlineWidth) > 0 ||
        style.boxShadow !== 'none',
      element: `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ''}`,
      width: rect.width,
      height: rect.height,
    }
  })
  return { ...audit, keyboard }
}

async function screenshot(page, route, viewport) {
  const file = path.join(
    OUT_DIR,
    `${viewport.width}x${viewport.height}-${safeName(route)}.png`,
  )
  await page.screenshot({ path: file, fullPage: true })
  return file
}

async function auditScenario(browser, route, viewport, storageState) {
  const context = await browser.newContext({
    viewport: { width: viewport.width, height: viewport.height },
    ...(route.authenticated ? { storageState } : {}),
  })
  const page = await context.newPage()
  const pageErrors = []
  const consoleErrors = []
  page.on('pageerror', (error) => pageErrors.push(error.message))
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text())
  })

  const result = {
    route: route.path,
    viewport,
    generated_at: new Date().toISOString(),
    simulation: true,
    passed: false,
    checks: {},
    page_errors: pageErrors,
    console_errors: consoleErrors,
    screenshot: null,
  }

  try {
    await page.goto(`${FRONTEND}${route.path}`, {
      waitUntil: 'domcontentloaded',
      timeout: 30000,
    })
    await page.locator(route.root).first().waitFor({
      state: 'visible',
      timeout: 20000,
    })
    await page.waitForTimeout(1200)

    const layout = await auditLayout(page)
    const accessibility = await auditAccessibility(page)
    result.layout = layout
    result.accessibility = accessibility
    result.screenshot = await screenshot(page, route.path, viewport)

    const seriousConsoleErrors = consoleErrors.filter(
      (text) => !isBenignConsoleError(text),
    )
    result.checks = {
      document_width: layout.document_scroll_width <= layout.viewport.width + 1,
      body_width: layout.body_scroll_width <= layout.viewport.width + 1,
      no_clipped_panels: layout.clipped_panels.length === 0,
      no_clipped_controls: layout.clipped_controls.length === 0,
      no_overlapping_controls: layout.overlapping_controls.length === 0,
      no_table_overflow_without_scroller: layout.table_issues.length === 0,
      no_unnamed_controls: accessibility.unnamed_controls.length === 0,
      no_unlabeled_fields: accessibility.unlabeled_fields.length === 0,
      no_missing_image_alt: accessibility.missing_image_alt.length === 0,
      no_small_touch_targets: accessibility.small_touch_targets.length === 0,
      no_duplicate_ids: accessibility.duplicate_ids.length === 0,
      keyboard_reaches_control: accessibility.keyboard.reached_control,
      keyboard_focus_visible: accessibility.keyboard.focus_visible,
      no_page_errors: pageErrors.length === 0,
      no_serious_console_errors: seriousConsoleErrors.length === 0,
    }
    result.serious_console_errors = seriousConsoleErrors
    result.passed = Object.values(result.checks).every(Boolean)
  } catch (error) {
    result.failure = error instanceof Error ? error.message : String(error)
    try {
      result.screenshot = await screenshot(page, route.path, viewport)
    } catch {
      // The page may not have reached a renderable state.
    }
  } finally {
    await context.close()
  }

  return result
}

async function main() {
  await access(BROWSER_PATH)
  await access(ADMIN_STATE_PATH)
  await mkdir(OUT_DIR, { recursive: true })

  const storageState = JSON.parse(await readFile(ADMIN_STATE_PATH, 'utf8'))
  const frontendOrigin = new URL(FRONTEND).origin
  storageState.origins = storageState.origins.map((state) => ({
    ...state,
    origin: frontendOrigin,
  }))

  const browser = await chromium.launch({
    headless: true,
    executablePath: BROWSER_PATH,
  })
  const results = []
  const failures = []

  try {
    for (const route of ROUTES) {
      for (const viewport of VIEWPORTS) {
        const result = await auditScenario(browser, route, viewport, storageState)
        results.push(result)
        if (result.passed) {
          log(`PASS ${route.path} @ ${viewport.width}x${viewport.height}`)
        } else {
          failures.push(result)
          log(
            `FAIL ${route.path} @ ${viewport.width}x${viewport.height}: ${JSON.stringify(result.checks)}`,
          )
        }
      }
    }
  } finally {
    await browser.close()
  }

  const report = {
    generated_at: new Date().toISOString(),
    evidence_level: 'E1',
    evidence_type: 'mobile viewport simulation',
    frontend: FRONTEND,
    scope_note:
      '这是移动视口仿真，不是真机验收；不代表触摸手势、系统浏览器、软键盘、弱网或真实设备性能通过。',
    viewports: VIEWPORTS,
    routes: ROUTES.map((route) => route.path),
    results,
    summary: {
      scenarios: results.length,
      passed: results.length - failures.length,
      failures: failures.length,
      routes: ROUTES.length,
      viewports: VIEWPORTS.length,
    },
    failures,
  }

  const stamp = new Date().toISOString().replaceAll(':', '-').replace(/\.\d+Z$/, 'Z')
  await writeFile(
    path.join(OUT_DIR, 'latest.json'),
    `${JSON.stringify(report, null, 2)}\n`,
  )
  await writeFile(path.join(OUT_DIR, `run-${stamp}.log`), `${logLines.join('\n')}\n`)

  console.log(
    `Mobile viewport simulation: ${report.summary.passed}/${report.summary.scenarios} passed`,
  )
  console.log(`Report: ${path.join(OUT_DIR, 'latest.json')}`)
  if (failures.length) process.exitCode = 1
}

await main()
