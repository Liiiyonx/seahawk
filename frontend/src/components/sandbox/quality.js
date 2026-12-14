/**
 * 沙盘画质分档。
 *
 * 3D 沙盘的首屏成本几乎全部集中在三处：地形网格、海面网格、阴影贴图。
 * 这三项必须一起缩放，单独降低某一项只会在视觉上互相打架（例如地形仍
 * 2048 但阴影 1024，山体细节被糊掉的阴影拖累）。
 *
 * 覆盖方式（演示机可强制高清，弱机可强制流畅）：
 *   - URL：      ?quality=high | medium | low
 *   - 本地存储： localStorage['oceanus.sandboxQuality']
 * 强制值会写回 localStorage，刷新后仍然生效。
 */

const TIERS = {
  // 独显/高分屏演示机：完整地形 + MSAA4 + 4096 阴影
  high: {
    tier: 'high',
    label: '高清',
    terrainGrid: 2048,
    seaSegments: 512,
    shadowMapSize: 4096,
    msaa: 4,
    bloom: true,
    antialias: false, // 后期管线的 MSAA 已经承担抗锯齿
    maxPixelRatio: 2,
    initialPixelRatio: 1.5,
    minPixelRatio: 1,
  },
  // 默认桌面档：首屏约省 60% 网格构建量，观感与高清几乎无差
  medium: {
    tier: 'medium',
    label: '均衡',
    terrainGrid: 1536,
    seaSegments: 384,
    shadowMapSize: 2048,
    msaa: 2,
    bloom: true,
    antialias: false,
    maxPixelRatio: 1.75,
    initialPixelRatio: 1.25,
    minPixelRatio: 0.9,
  },
  // 核显/移动端：不做后期泛光，直接前向渲染，优先保证 30fps+
  low: {
    tier: 'low',
    label: '流畅',
    terrainGrid: 768,
    seaSegments: 256,
    shadowMapSize: 1024,
    msaa: 0,
    bloom: false,
    antialias: true,
    maxPixelRatio: 1,
    initialPixelRatio: 1,
    minPixelRatio: 0.75,
  },
}

const STORAGE_KEY = 'oceanus.sandboxQuality'

function storedTier() {
  try {
    const value = window.localStorage.getItem(STORAGE_KEY)
    return TIERS[value] ? value : ''
  } catch {
    return ''
  }
}

function persistTier(tier) {
  try {
    window.localStorage.setItem(STORAGE_KEY, tier)
  } catch {
    /* 隐私模式禁用存储时忽略 */
  }
}

/**
 * 自动分档：只在信息明确时给高清，其余走均衡。
 * 内存/核心数拿不到（Safari、Firefox）时按"未知"处理，不冒进。
 */
function autoTier() {
  const nav = window.navigator || {}
  const dpr = window.devicePixelRatio || 1
  const mem = Number(nav.deviceMemory) || 0
  const cores = Number(nav.hardwareConcurrency) || 0
  const mobile = /Android|iPhone|iPad|iPod|Mobile/i.test(nav.userAgent || '')

  if (mobile || (mem > 0 && mem <= 4) || (cores > 0 && cores <= 4)) return 'low'

  const strong = (mem === 0 || mem >= 8) && (cores === 0 || cores >= 8)
  if (strong && dpr >= 1.5) return 'high'
  return 'medium'
}

export function resolveSandboxQuality(search = window.location.search) {
  let forced = ''
  try {
    forced = (new URLSearchParams(search).get('quality') || '').toLowerCase()
  } catch {
    forced = ''
  }
  if (TIERS[forced]) persistTier(forced)

  const key = TIERS[forced] ? forced : (storedTier() || autoTier())
  return Object.freeze({ ...TIERS[key] })
}