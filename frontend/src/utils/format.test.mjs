import assert from 'node:assert/strict'
import { test } from 'node:test'

import { batteryColor, batteryPercent, fmtBattery } from './format.js'

test('missing or invalid battery stays unknown instead of becoming 0% or 100%', () => {
  for (const value of [null, undefined, '', '   ', 'unknown', NaN, Infinity, -Infinity, -1, 101]) {
    assert.equal(batteryPercent(value), null)
    assert.equal(fmtBattery(value), '未知')
    assert.equal(batteryColor(value), 'var(--text-dim)')
  }
})

test('zero is a real battery reading and is not treated as missing', () => {
  assert.equal(batteryPercent(0), 0)
  assert.equal(batteryPercent('0'), 0)
  assert.equal(fmtBattery(0), '0%')
  assert.equal(batteryColor(0), '#ff3b30')
})

test('valid battery values are formatted without inventing a fallback', () => {
  assert.equal(batteryPercent(88), 88)
  assert.equal(batteryPercent('87.6'), 87.6)
  assert.equal(batteryPercent(100), 100)
  assert.equal(fmtBattery(88), '88%')
  assert.equal(fmtBattery('87.6'), '87.6%')
  assert.equal(batteryColor(25), '#ff9500')
  assert.equal(batteryColor(88), '#34c759')
})
