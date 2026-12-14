/** 格式化工具。 */

/** 时间：2026-09-18 01:23:45 */
export function fmtTime(value) {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return String(value)
  const p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(
    d.getMinutes(),
  )}:${p(d.getSeconds())}`
}

/** 短时间：09-18 01:23 */
export function fmtShortTime(value) {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return String(value)
  const p = (n) => String(n).padStart(2, '0')
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

/** 相对时间：3 分钟前 */
export function fmtRelative(value) {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return String(value)

  const diff = (Date.now() - d.getTime()) / 1000
  if (diff < 0) return '刚刚'
  if (diff < 60) return `${Math.floor(diff)} 秒前`
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`
  if (diff < 604800) return `${Math.floor(diff / 86400)} 天前`
  return fmtShortTime(value)
}

/**
 * 判断坐标是否真实可展示。
 * 空值、空串、(0,0)、越界值和后端显式不可用标记都不能被 Number()
 * 静默转换成 0 或 NaN 后继续投影到地图。
 */
export function hasValidCoord(lng, lat, source = null) {
  if (source && source.location_available === false) return false
  if (lng == null || lat == null) return false
  if (typeof lng === 'string' && !lng.trim()) return false
  if (typeof lat === 'string' && !lat.trim()) return false
  const x = Number(lng)
  const y = Number(lat)
  if (!Number.isFinite(x) || !Number.isFinite(y)) return false
  if (x < -180 || x > 180 || y < -90 || y > 90) return false
  return Math.abs(x) > 1e-9 || Math.abs(y) > 1e-9
}

/** 坐标：119.6531, 26.3867；不可用时明确说明未上报 */
export function fmtCoord(lng, lat, digits = 4, source = null) {
  if (!hasValidCoord(lng, lat, source)) return '坐标未上报'
  return `${Number(lng).toFixed(digits)}, ${Number(lat).toFixed(digits)}`
}

/** 数字千分位 */
export function fmtNumber(value, digits = 0) {
  if (value == null || Number.isNaN(Number(value))) return '—'
  return Number(value).toLocaleString('zh-CN', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })
}

/** 置信度：0.9123 → 91.2% */
export function fmtConfidence(value) {
  if (value == null) return '—'
  return `${(Number(value) * 100).toFixed(1)}%`
}

/** 仓容占用：0.35 → 35% */
export function fmtUsage(value) {
  if (value == null) return '—'
  return `${(Number(value) * 100).toFixed(0)}%`
}

/** 有效电量；缺失或非法值返回 null，不能把未知伪装成 0% 或 100%。 */
export function batteryPercent(value) {
  if (value == null || (typeof value === 'string' && !value.trim())) return null
  const n = Number(value)
  return Number.isFinite(n) && n >= 0 && n <= 100 ? n : null
}

/** 电量展示：未知时明确写“未知”，不附加百分号。 */
export function fmtBattery(value) {
  const pct = batteryPercent(value)
  return pct == null ? '未知' : `${pct}%`
}

/** 电量颜色（低电量告警） */
export function batteryColor(pct) {
  const n = batteryPercent(pct)
  if (n == null) return 'var(--text-dim)'
  if (n < 20) return '#ff3b30'
  if (n < 40) return '#ff9500'
  return '#34c759'
}
