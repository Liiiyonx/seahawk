<template>
  <div
    class="sandbox-map"
    :class="{ 'sandbox-map--pseudo': cssFullscreen }"
    :data-quality="quality.tier"
  >
    <!-- 3D Canvas（重试时换 key 重建，避免复用已丢失的 WebGL 上下文） -->
    <canvas :key="canvasEpoch" ref="canvasRef" class="sandbox-map__canvas"></canvas>
    
    <!-- 加载态（构建是异步分片的：转圈动画能真正转起来，并显示进度） -->
    <div v-if="loading" class="sandbox-map__loading">
      <div class="sandbox-map__spinner"></div>
      <span>正在构建3D场景…{{ loadingProgress > 0 ? ` ${loadingProgress}%` : '' }}</span>
      <button v-if="slowLoad" class="sandbox-map__switch-2d" @click="requestFallback('3D 场景加载较慢，已切换到 2D')">
        加载较慢？切换到 2D 地图
      </button>
    </div>
    
    <!-- 错误态：始终保留 2D 逃生通道 -->
    <div v-else-if="error" class="sandbox-map__error">
      <span>3D 场景不可用</span>
      <small>{{ error }}</small>
      <div class="sandbox-map__error-actions">
        <button @click="retry">重试</button>
        <button class="is-ghost" @click="requestFallback('已手动切换到 2D 地图')">使用 2D 地图</button>
      </div>
    </div>
    
    <!-- 工具栏 -->
    <div class="sandbox-map__tools">
      <button
        v-for="mode in viewModes"
        :key="mode.key"
        :class="{ 'is-active': viewMode === mode.key }"
        @click="setViewMode(mode.key)"
      >
        {{ mode.label }}
      </button>
      <button class="sandbox-map__reset" @click="resetView" title="回到默认视角">
        <span>⊙</span>
      </button>
      <!-- 全屏查看：浏览器原生 Fullscreen API（Esc 退出由浏览器负责，状态自动同步） -->
      <button
        class="sandbox-map__icon-btn"
        :class="{ 'is-active': isFullscreen }"
        :title="isFullscreen ? '退出全屏' : '全屏查看'"
        :aria-pressed="isFullscreen"
        @click="toggleFullscreen"
      >
        <span>{{ isFullscreen ? '⤡' : '⛶' }}</span>
      </button>
    </div>

    <!-- 罗盘（随相机方位旋转的方位指示，参照 Mapbox NavigationControl 惯例） -->
    <div class="sandbox-map__compass" aria-hidden="true">
      <div class="sandbox-map__compass-ring" :style="{ transform: `rotate(${compassDeg}deg)` }">
        <span class="sandbox-map__compass-n">N</span>
        <i class="sandbox-map__compass-needle sandbox-map__compass-needle--up"></i>
        <i class="sandbox-map__compass-needle sandbox-map__compass-needle--down"></i>
      </div>
    </div>

    <!-- 比例尺（按相机距离实时换算，Mapbox ScaleControl 的同类实现） -->
    <div class="sandbox-map__scale" aria-hidden="true">
      <div class="sandbox-map__scale-bar" :style="{ width: `${scaleBar.px}px` }"></div>
      <span>{{ scaleBar.label }}</span>
    </div>

    <!-- 缩放拉杆（右侧垂直，对数刻度：顶部=最近） -->
    <div class="sandbox-map__zoom">
      <button class="sandbox-map__zoom-btn" @click="zoomStep(1)" title="放大">+</button>
      <input
        v-model.number="zoomPct"
        type="range"
        min="0"
        max="100"
        step="0.5"
        class="sandbox-map__zoom-slider"
        aria-label="缩放"
        @input="applyZoom"
      />
      <button class="sandbox-map__zoom-btn" @click="zoomStep(-1)" title="缩小">−</button>
    </div>
    
    <!-- 悬停信息卡 -->
    <div
      v-if="hoverInfo"
      class="sandbox-map__tooltip"
      :style="tooltipStyle"
    >
      <template v-if="hoverInfo.type === 'vessel'">
        <strong>{{ hoverInfo.data.name || hoverInfo.data.robot_id }}</strong>
        <span>状态：{{ statusLabel(hoverInfo.data.status) }}</span>
        <!-- 类型定义：船体=打捞机器人，履带底盘=滩涂清除车，岸基作业端=机械臂作业端 -->
        <span>类型：{{ hoverInfo.data.chassis === 'tracked' ? '滩涂清除车' : hoverInfo.data.chassis === 'arm' ? '机械臂作业端' : '打捞机器人' }}</span>
        <span v-if="hoverInfo.data.battery">电量：{{ hoverInfo.data.battery }}%</span>
        <span class="sandbox-map__tooltip-hint">点击弹出操作</span>
      </template>
      <template v-else-if="hoverInfo.type === 'event'">
        <strong>{{ classLabel(hoverInfo.data.main_class) }}</strong>
        <span>{{ hoverInfo.data.det_count || 1 }} 个目标</span>
        <span class="sandbox-map__tooltip-hint">点击弹出操作</span>
      </template>
      <template v-else-if="hoverInfo.type === 'routeTarget'">
        <strong>作业目标点</strong>
        <span>关联工单：{{ hoverInfo.data.taskId }}</span>
        <span class="sandbox-map__tooltip-hint">点击弹出操作</span>
      </template>
      <template v-else-if="hoverInfo.type === 'debris'">
        <strong>{{ hoverInfo.data.kind === 'beach' ? '沙滩垃圾' : '海浮垃圾' }} · {{ hoverInfo.data.label }}</strong>
        <span>点击弹出操作</span>
      </template>
    </div>

    <!-- 选中操作卡：点击物体先选中，确认后才跳转（避免一点就走） -->
    <div
      v-if="selectedInfo"
      class="sandbox-map__action"
      :style="{
        left: `${selectedPos.x}px`,
        top: `${selectedPos.y + 18}px`,
      }"
    >
      <button
        class="sandbox-map__action-close"
        title="取消选中"
        aria-label="取消选中"
        @click="dismissSelection"
      >×</button>
      <template v-if="selectedInfo.type === 'vessel'">
        <strong>{{ selectedInfo.data.name || selectedInfo.data.robot_id }}</strong>
        <span>状态：{{ statusLabel(selectedInfo.data.status) }}<template v-if="selectedInfo.data.battery"> · 电量 {{ selectedInfo.data.battery }}%</template></span>
        <span>类型：{{ selectedInfo.data.chassis === 'tracked' ? '滩涂清除车' : selectedInfo.data.chassis === 'arm' ? '机械臂作业端' : '打捞机器人' }}</span>
        <span v-if="selectedInfo.data.current_task_id || selectedInfo.data.active_task_id" class="sandbox-map__action-task">
          对应工单：{{ selectedInfo.data.current_task_id || selectedInfo.data.active_task_id }}
        </span>
        <button class="sandbox-map__action-btn" @click="confirmSelection">
          {{ (selectedInfo.data.current_task_id || selectedInfo.data.active_task_id) ? '查看对应工单' : '查看相关工单' }}
        </button>
      </template>
      <template v-else-if="selectedInfo.type === 'event'">
        <strong>{{ classLabel(selectedInfo.data.main_class) }} · 事件点</strong>
        <span>{{ selectedInfo.data.det_count || 1 }} 个识别目标</span>
        <button class="sandbox-map__action-btn" @click="confirmSelection">查看事件详情</button>
      </template>
      <template v-else-if="selectedInfo.type === 'routeTarget'">
        <strong>作业目标点</strong>
        <span>关联工单：{{ selectedInfo.data.taskId }}</span>
        <button class="sandbox-map__action-btn" @click="confirmSelection">进入工单仿真</button>
      </template>
      <template v-else-if="selectedInfo.type === 'debris'">
        <strong>{{ selectedInfo.data.kind === 'beach' ? '沙滩垃圾' : '海浮垃圾' }} · {{ selectedInfo.data.label }}</strong>
        <span>按类别筛选事件中心</span>
        <button class="sandbox-map__action-btn" @click="confirmSelection">查看相关事件</button>
      </template>
    </div>
    
    <!-- 图例 -->
    <div class="sandbox-map__legend">
      <span v-for="item in legendItems" :key="item.key" class="sandbox-map__legend-item">
        <i :style="{ background: item.color }"></i>
        {{ item.label }}
      </span>
    </div>
  </div>
</template>

<script setup>
/**
 * 3D沙盒地图组件
 * 
 * 替代原 Leaflet 2D 地图，提供：
 * - 连江县3D地形（程序化生成）
 * - 实时船体位置与状态可视化
 * - 事件点3D标记
 * - 点击交互（跳转工单/事件）
 */

import { ref, computed, onMounted, onUnmounted, watch, shallowRef, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { createTerrain, createSeaMaterial, createSkyDome, lngLatToScene, SUN_DIR } from './TerrainLayer.js'
import { resolveSandboxQuality } from './quality.js'
import { VesselManager, disposeSharedVesselTextures } from './VesselManager.js'
import { InteractionLayer, EventMarkerManager } from './InteractionLayer.js'
import { RouteManager } from './RouteManager.js'
import { DebrisLayer } from './DebrisLayer.js'
import { ReefLayer } from './ReefLayer.js'
import { AquacultureLayer } from './AquacultureLayer.js'
import { PLACE_LABELS } from './lianjiangPlaces.js'
import { PostFX } from './PostFX.js'
import { LabelLayer } from './LabelLayer.js'
import { classLabel } from '@/utils/constants'

const props = defineProps({
  robots: { type: Array, default: () => [] },
  events: { type: Array, default: () => [] },
  heatmap: { type: Array, default: () => [] },
  decision: { type: Object, default: null },
  center: { type: Object, default: () => ({ lng: 119.86, lat: 26.35 }) },
  // 航线：[{ robotId, targetLng, targetLat, taskId, phase }]，来自活跃工单
  routes: { type: Array, default: () => [] },
})

const router = useRouter()
const emit = defineEmits(['fallback'])

// 画质分档：?quality=high|medium|low 可覆盖（会写入 localStorage）
const quality = resolveSandboxQuality()

// ---------- 状态 ----------
const canvasRef = ref(null)
const canvasEpoch = ref(0) // 重试时重建 canvas，彻底丢弃旧 WebGL 上下文
const loading = ref(true)
const slowLoad = ref(false) // 加载超过阈值：显示 2D 逃生按钮
const loadingProgress = ref(0) // 地形构建进度 0..100（异步分片构建时回填）
const isFullscreen = ref(false) // 沙盘是否处于（原生或兜底）全屏
const cssFullscreen = ref(false) // 兜底全屏：内嵌 WebView 不兑现 Fullscreen API 时用 CSS 铺满视口
const error = ref('')
const hoverInfo = ref(null)
const tooltipPos = ref({ x: 0, y: 0 })
const zoomPct = ref(20) // 缩放拉杆：0=最远 100=最近（对数刻度）
const compassDeg = ref(0) // 罗盘：北向相对屏幕的旋转角
const scaleBar = ref({ label: '50 km', px: 100 }) // 比例尺

// Three.js 核心对象（shallowRef避免响应式开销）
const renderer = shallowRef(null)
const scene = shallowRef(null)
const camera = shallowRef(null)
const controls = shallowRef(null)
const vesselManager = shallowRef(null)
const eventManager = shallowRef(null)
const routeManager = shallowRef(null)
const debrisLayer = shallowRef(null)
const reefLayer = shallowRef(null)
const aquacultureLayer = shallowRef(null)
const interaction = shallowRef(null)
const postfx = shallowRef(null)
const labelLayer = shallowRef(null)

let animationId = null
let resizeObserver = null
let clock = null
let trailTimer = 0 // 轨迹记录节流
let seaMaterial = null // 海面材质引用：每帧直接更 uTime，避免 traverse 全场
let seaMesh = null // 海面网格引用：每帧跟随相机 XZ（无限海做法，隐藏平面边缘）
let skyMaterial = null // 天空材质引用：驱动云层漂移
let skyMesh = null // 天空穹顶：每帧跟随相机，避免相机飞出穹顶后看到硬边
let initRunning = false // 防止重试/挂载并发进入 init
let initToken = 0 // 每次 init 递增；异步地形返回时用于判断是否已过期
let disposed = false // 组件已卸载：异步构建结束后不再碰 DOM/GPU
let slowLoadTimer = null
let autoFallbackTimer = null
let sceneSpan = 165000 // 场景对角线尺度（米），init 时按地形 bbox 实测更新
let hoverWorldPoint = null // 悬停命中点的世界坐标（tooltip 每帧重投影，相机转动时跟随）
let hudTimer = 0 // HUD（罗盘/比例尺）刷新节流
let cameraFlight = null // 相机飞行动画状态（flyTo）
let followRobotId = null // 跟随模式锁定的船
let followLastPos = null // 上一帧船位（用于差值平移跟随）
let sunLight = null // 主光源引用（阴影取景框动态配置用）
let sunShadowFocus = null // 上次阴影烘焙时的焦点（Vector3）
let sunShadowBox = 0 // 上次阴影取景框边长（米）
let sunShadowBakedAt = 0 // 上次阴影重烤时间（节流用，performance.now）
let rootEl = null // 沙盘根容器（全屏请求对象；unmount 时 ref 已失效，需提前留存）
let userOrbited = false // 用户是否手动转过/缩放过相机（true 时屏幕比例变化不再自动重取景）
let pseudoParent = null // 兜底全屏期间被锁定高度的父容器
let pseudoParentPrevHeight = '' // 其原始内联高度（退出时还原）

// 自适应画质：目标像素比 + FPS 采样窗口（上限来自当前画质档）
const MAX_PIXEL_RATIO = Math.min(window.devicePixelRatio || 1, quality.maxPixelRatio)
let currentPixelRatio = Math.min(MAX_PIXEL_RATIO, quality.initialPixelRatio)
let perfAccum = 0
let perfFrames = 0
let lowFpsStreak = 0
let goodFpsStreak = 0
let perfWarmup = 0 // 初始化后的着色器编译/首帧抖动不计入采样

const viewMode = ref('perspective')
const viewModes = [
  { key: 'perspective', label: '自由视角' },
  { key: 'top', label: '俯视' },
  { key: 'follow', label: '跟随首船' },
]

// ---------- 图例 ----------
const legendItems = computed(() => [
  { key: 'aquaculture', label: '养殖区', color: '#ff9f43' },
  { key: 'navigating', label: '航行中', color: '#18a999' },
  { key: 'collecting', label: '作业中', color: '#ff9500' },
  { key: 'assigned', label: '已派单', color: '#7a5af8' },
  { key: 'offline', label: '离线', color: '#7a8798' },
  { key: 'event', label: '事件点', color: '#ff3b30' },
  // 垃圾按类别着色（点色与天空光柱同色，与事件标记同一套配色）
  { key: 'debris_foam', label: '泡沫垃圾', color: '#ff9500' },
  { key: 'debris_plastic', label: '塑料垃圾', color: '#007aff' },
  { key: 'debris_fishing', label: '渔具垃圾', color: '#ff3b30' },
  { key: 'debris_other', label: '其他垃圾', color: '#8e8e93' },
])

// ---------- 展示辅助 ----------
const STATUS_LABELS = {
  online: '在线',
  offline: '离线',
  idle: '待命',
  navigating: '前往中',
  collecting: '作业中',
  assigned: '已派单',
}

function statusLabel(status) {
  return STATUS_LABELS[status] || status || '未知'
}

// ----------  tooltip ----------
// tooltip 定位：悬停回调给的是 3D 世界坐标（Vector3），
// 需要用当前相机 project 成屏幕像素，否则提示框会飞到天外。
const tooltipStyle = computed(() => ({
  left: `${tooltipPos.value.x + 14}px`,
  top: `${tooltipPos.value.y + 14}px`,
}))

function worldToScreen(worldPoint) {
  if (!camera.value || !canvasRef.value) return { x: 0, y: 0 }
  const rect = canvasRef.value.getBoundingClientRect()
  const v = worldPoint.clone().project(camera.value)
  return {
    x: rect.left + ((v.x + 1) / 2) * rect.width,
    y: rect.top + ((-v.y + 1) / 2) * rect.height,
  }
}

// ---------- 加载计时 / 退出通道 ----------
const SLOW_LOAD_MS = 12000
const AUTO_FALLBACK_MS = 45000

function startLoadTimers() {
  stopLoadTimers()
  slowLoad.value = false
  slowLoadTimer = setTimeout(() => {
    if (loading.value) slowLoad.value = true
  }, SLOW_LOAD_MS)
  autoFallbackTimer = setTimeout(() => {
    if (loading.value) requestFallback('3D 场景构建超时，已自动切换到 2D')
  }, AUTO_FALLBACK_MS)
}

function stopLoadTimers() {
  if (slowLoadTimer) clearTimeout(slowLoadTimer)
  if (autoFallbackTimer) clearTimeout(autoFallbackTimer)
  slowLoadTimer = null
  autoFallbackTimer = null
}

function isWebGLAvailable() {
  try {
    const probe = document.createElement('canvas')
    const gl = probe.getContext('webgl2')
    if (!gl) return false
    gl.getExtension('WEBGL_lose_context')?.loseContext()
    return true
  } catch {
    return false
  }
}

// ---------- 资源回收 ----------
function disposeSceneResources(root) {
  const geometries = new Set()
  const materials = new Set()
  const textures = new Set()

  root.traverse((obj) => {
    if (obj.geometry) geometries.add(obj.geometry)
    const mats = Array.isArray(obj.material) ? obj.material : obj.material ? [obj.material] : []
    for (const mat of mats) {
      materials.add(mat)
      for (const key of Object.keys(mat)) {
        const value = mat[key]
        if (value?.isTexture) textures.add(value)
      }
      if (mat.uniforms) {
        for (const uniform of Object.values(mat.uniforms)) {
          const value = uniform?.value
          if (value?.isTexture) textures.add(value)
        }
      }
    }
  })

  for (const geometry of geometries) geometry.dispose()
  for (const texture of textures) texture.dispose()
  for (const material of materials) material.dispose()
}

/**
 * 完整拆卸本次初始化创建的所有 GPU/事件资源。
 * 重试、2D 回退、组件卸载共用 —— 不先拆干净就重建，会叠加动画循环、
 * 泄漏渲染目标，旧 canvas 的上下文也会一直占着显存。
 */
function teardownScene() {
  stopLoadTimers()
  if (animationId) {
    cancelAnimationFrame(animationId)
    animationId = null
  }
  resizeObserver?.disconnect()
  resizeObserver = null

  const dom = renderer.value?.domElement
  if (dom) {
    dom.removeEventListener('webglcontextlost', onContextLost)
    interaction.value?.detach(dom)
  }
  // OrbitControls 在 canvas 上挂了 pointer/wheel 监听；不 dispose 会残留
  controls.value?.dispose()

  // CSS2D 标签先拆（DOM 元素由它自己管理），再拆挂载它们的 3D 管理器
  labelLayer.value?.dispose()
  interaction.value?.dispose()
  vesselManager.value?.dispose()
  eventManager.value?.dispose()
  routeManager.value?.dispose()
  debrisLayer.value?.dispose()
  reefLayer.value?.dispose()
  aquacultureLayer.value?.dispose()
  postfx.value?.dispose()

  clock?.disconnect()
  clock = null

  if (scene.value) {
    disposeSceneResources(scene.value)
    scene.value.clear()
  }
  if (renderer.value) {
    try {
      renderer.value.forceContextLoss()
    } catch {
      /* 上下文已丢失时忽略 */
    }
    try {
      renderer.value.dispose()
    } catch {
      /* 渲染器已释放时忽略 */
    }
  }
  disposeSharedVesselTextures()

  renderer.value = null
  scene.value = null
  camera.value = null
  controls.value = null
  vesselManager.value = null
  eventManager.value = null
  routeManager.value = null
  debrisLayer.value = null
  reefLayer.value = null
  aquacultureLayer.value = null
  interaction.value = null
  postfx.value = null
  labelLayer.value = null
  seaMaterial = null
  seaMesh = null
  skyMaterial = null
  skyMesh = null
  sunLight = null
  sunShadowFocus = null
  sunShadowBox = 0
  sunShadowBakedAt = 0
  cameraFlight = null
  followRobotId = null
  followLastPos = null
  hoverWorldPoint = null
  selectedWorldPoint = null
  hoverInfo.value = null
  selectedInfo.value = null
}

function requestFallback(reason = '') {
  if (disposed) return
  initToken += 1 // 让仍在构建中的地形在下一次让出点自行中止
  initRunning = false
  loading.value = false
  slowLoad.value = false
  teardownScene()
  emit('fallback', { reason })
}

function retry() {
  if (initRunning) return
  teardownScene()
  canvasEpoch.value += 1
  nextTick(() => init())
}

function onContextLost(event) {
  event.preventDefault()
  if (disposed) return
  initToken += 1
  initRunning = false
  // 上下文已失效，场景里的标签/材质都不可再信；立即拆干净，
  // 否则 CSS2D 标签会留在"3D 场景不可用"的错误面板上方变成幽灵。
  teardownScene()
  loading.value = false
  error.value = '显卡上下文已丢失（可能由驱动重置或显存不足引起）'
}

// ---------- 初始化 ----------
async function init() {
  if (!canvasRef.value || initRunning) return
  initRunning = true
  const token = ++initToken

  // 重试前可能残留上一轮的部分资源（尤其上次失败在创建后期）
  teardownScene()

  rootEl = canvasRef.value.parentElement // 全屏对象：整个沙盘容器
  loading.value = true
  slowLoad.value = false
  loadingProgress.value = 0
  error.value = ''
  currentPixelRatio = Math.min(MAX_PIXEL_RATIO, quality.initialPixelRatio)
  perfAccum = 0
  perfFrames = 0
  lowFpsStreak = 0
  goodFpsStreak = 0
  perfWarmup = 2
  startLoadTimers()

  try {
    if (!isWebGLAvailable()) {
      requestFallback('当前环境不支持 WebGL 2')
      return
    }

    // Renderer
    renderer.value = new THREE.WebGLRenderer({
      canvas: canvasRef.value,
      // 走后期管线时 MSAA 由渲染目标承担，canvas 自身再开 AA 只是白付带宽
      antialias: quality.antialias,
      alpha: true,
      powerPreference: 'high-performance',
    })
    canvasRef.value.addEventListener('webglcontextlost', onContextLost, false)
    renderer.value.setPixelRatio(currentPixelRatio)
    // 山体自阴影：165km 尺度下阴影贴图按"焦点邻域"动态取景（updateSunShadow），
    // 静止场景不重烤阴影（autoUpdate=false + needsUpdate 按需触发）——
    // 阴影是"山体立体感"的最大来源，而按需重烤让它几乎不花帧率
    renderer.value.shadowMap.enabled = true
    // three r186 已移除 PCFSoftShadowMap（会告警并回退），直接用 PCF
    renderer.value.shadowMap.type = THREE.PCFShadowMap
    renderer.value.shadowMap.autoUpdate = false
    renderer.value.toneMapping = THREE.ACESFilmicToneMapping
    renderer.value.toneMappingExposure = 1.04

    // Scene（雾与海面着色器的距离雾参数一致，远处地形与海天自然融合）
    // 雾起 90km：默认全景视距 ~90km，雾起太近会把整个中景吞成灰白
    scene.value = new THREE.Scene()
    scene.value.fog = new THREE.Fog(0xbcd9ea, 90000, 320000)
    
    // Camera（场景跨度 ~165km：near/far 拉开到百公里级，远平面必须盖住天空穹顶）
    camera.value = new THREE.PerspectiveCamera(50, 1, 100, 900000)
    
    // Controls
    controls.value = new OrbitControls(camera.value, renderer.value.domElement)
    controls.value.enableDamping = true
    controls.value.dampingFactor = 0.075
    controls.value.rotateSpeed = 0.72
    controls.value.zoomSpeed = 0.8
    controls.value.panSpeed = 0.6
    controls.value.minDistance = 600     // 最近 600m：船体符号放大到 ~840m 后避免镜头穿模
    controls.value.maxDistance = 400000  // 最远 400km：能俯瞰全域
    controls.value.maxPolarAngle = Math.PI / 2 - 0.08
    // 用户手动拖动/滚轮 → 记录"已接管"，屏幕比例变化时不再自动重取景
    controls.value.addEventListener('start', () => {
      userOrbited = true
    })
    // 滚轮/拖拽改变相机距离时，反向同步缩放拉杆
    controls.value.addEventListener('change', syncZoomFromCamera)
    
    // 后期处理管线（HDR 泛光 + MSAA 合成）：tone mapping 统一由 OutputPass 收尾。
    // 低画质档直接前向渲染，省掉一整张全屏 HDR RT + 合成 pass。
    if (quality.bloom) {
      postfx.value = new PostFX(renderer.value, scene.value, camera.value, {
        samples: quality.msaa,
        bloom: true,
      })
      postfx.value.setPixelRatio(currentPixelRatio)
    } else {
      postfx.value = null
    }

    // 灯光
    setupLighting()
    
    // 地形（网格分辨率来自画质档：高清 2048 / 均衡 1536 / 流畅 768。
    // 重噪声跑在半分辨率、Catmull-Rom 上采样到全分辨率；异步分片构建，
    // shouldAbort 让切 2D/重试时能在下一个让出点立即停止。）
    const terrain = await createTerrain(
      {
        grid: quality.terrainGrid,
        maxHeight: 1400,
        coastTaper: 16,
        shouldAbort: () => token !== initToken || disposed,
      },
      (p) => {
        loadingProgress.value = Math.round(p * 100)
      },
    )
    if (token !== initToken || disposed || !canvasRef.value) {
      disposeSceneResources(terrain.group)
      return
    }
    scene.value.add(terrain.group)
    sceneSpan = Math.max(terrain.widthM, terrain.depthM)

    // 海面（注入海岸距离场：近岸浅水色 + 岸线浪花带 + 高度场山影）
    // 网格分段按画质档缩放：波形靠逐像素解析计算，网格只负责几何位移的平滑度
    seaMaterial = createSeaMaterial({
      coastTex: terrain.coastTex,
      coastBounds: terrain.coastBounds,
      heightTex: terrain.heightTex,
      heightBounds: terrain.heightBounds,
    })
    const seaGeo = new THREE.PlaneGeometry(
      terrain.seaSize,
      terrain.seaSize,
      quality.seaSegments,
      quality.seaSegments,
    )
    seaGeo.rotateX(-Math.PI / 2)
    const sea = new THREE.Mesh(seaGeo, seaMaterial)
    sea.receiveShadow = false
    // 海面初始与地形中心对齐；之后每帧跟随相机 XZ（波形锚定世界坐标，不会漂移）
    sea.position.set(terrain.group.children[0].position.x, 0, terrain.group.children[0].position.z)
    scene.value.add(sea)
    seaMesh = sea

    // 天空（fbm 云层，uTime 每帧驱动漂移；穹顶每帧跟随相机）
    const skyDome = createSkyDome()
    skyMaterial = skyDome.material
    skyMesh = skyDome
    scene.value.add(skyDome)
    
    // 相机就位（依赖 sceneSpan 实测值）
    resetCamera()
    syncZoomFromCamera()

    // 首帧前先烤一次阴影（autoUpdate=false，不触发就永远没有影子）
    updateSunShadow()
    
    // 船体管理器（注入地形高度采样：船体只在水域渲染，履带车与机械臂贴地）
    vesselManager.value = new VesselManager(scene.value, { sampleHeight: terrain.sampleHeight })
    
    // 事件标记管理器
    eventManager.value = new EventMarkerManager(scene.value)
    
    // 航线管理器（已走轨迹 + 剩余航线 + 目标浮标）
    routeManager.value = new RouteManager(scene.value)
    
    // 垃圾图层（海浮垃圾漂移 + 沙滩垃圾，发光点）
    debrisLayer.value = new DebrisLayer(scene.value, {
      sampleHeight: terrain.sampleHeight,
      bounds: terrain.coastBounds,
    })
    debrisLayer.value.build()
    
    // 沿岸礁石群（浅水礁石 + 露出水面带浪花环）
    reefLayer.value = new ReefLayer(scene.value, {
      sampleHeight: terrain.sampleHeight,
      bounds: terrain.coastBounds,
    })
    reefLayer.value.build()

    // 海水养殖图层（定海湾平台群 + 黄岐湾/安凯/苔菉/奇达渔排 + 官坞/下宫海带 + 马鼻滩涂）
    aquacultureLayer.value = new AquacultureLayer(scene.value, {
      sampleHeight: terrain.sampleHeight,
    })
    aquacultureLayer.value.build()
    
    // 沙滩履带机器人已改为"数据驱动的正式机器人"（chassis=tracked，
    // 由 VesselManager 统一渲染/拾取/跳转），不再用程序化巡滩图层
    
    // 交互层
    interaction.value = new InteractionLayer(camera.value, scene.value, {
      onVesselClick: handleVesselClick,
      onEventClick: handleEventClick,
      onRouteTargetClick: handleRouteTargetClick,
      onDebrisClick: handleDebrisClick,
      onEmptyClick: dismissSelection,
      onHover: handleHover,
    })
    interaction.value.attach(renderer.value.domElement)

    // CSS2D 标签层（船名/事件类别/村镇地名，DOM 覆盖层，不影响 WebGL 分辨率）
    labelLayer.value = new LabelLayer(canvasRef.value.parentElement)
    labelLayer.value.syncPlaces(PLACE_LABELS, terrain.sampleHeight, scene.value)
    
    // 初始数据同步
    syncData()
    
    // 启动动画循环（THREE.Timer：接入 Page Visibility，切后台回来不会吃到大 dt）
    clock = new THREE.Timer()
    clock.connect(document)
    animate()
    
    // 响应式
    setupResize()
    
    stopLoadTimers()
    loading.value = false
  } catch (err) {
    if (token !== initToken || disposed) return // 构建被取消（切 2D/重试/卸载）
    console.error('[3D地图] 初始化失败:', err)
    error.value = err?.message || 'WebGL 初始化失败'
    loading.value = false
    stopLoadTimers()
    teardownScene()
    if (/webgl/i.test(error.value) && /不支持|创建|context/i.test(error.value)) {
      requestFallback(error.value)
    }
  } finally {
    initRunning = false
  }
}

function setupLighting() {
  // 环境光（压低一点：环境光越高，主光的明暗对比越弱、山体越"平"）
  const ambient = new THREE.HemisphereLight(0xd6ecf8, 0x10222b, 0.8)
  scene.value.add(ambient)

  // 主光源（太阳）：方向取自 SUN_DIR（与海面高光/天空日盘同源），
  // 开阴影 —— 山体自阴影是立体感的最大来源；阴影相机取景框由
  // updateSunShadow() 每帧按相机焦点动态配置（165km 场景没法用固定框）
  const sun = new THREE.DirectionalLight(0xfff4e2, 1.8)
  sun.castShadow = true
  sun.shadow.mapSize.set(quality.shadowMapSize, quality.shadowMapSize)
  sun.shadow.camera.near = 10000
  sun.shadow.camera.far = 500000
  sun.shadow.bias = -0.0002
  scene.value.add(sun)
  scene.value.add(sun.target)
  sunLight = sun

  // 补光
  const fill = new THREE.DirectionalLight(0x9fd8ea, 0.4)
  fill.position.set(-90000, 60000, -70000)
  scene.value.add(fill)
}

/**
 * 阴影相机动态取景：以相机焦点为中心、按视距缩放取景框。
 * 全场景 165km 若用固定阴影框，贴图精度会糊成噪点；
 * 反过来说：视距 94km 时框 ~75km（18m/texel），贴近到 4km 时框 ~3km（0.7m/texel）。
 * 场景静止（地形不变、太阳不变）→ autoUpdate=false，只在取景框移动/缩放时重烤。
 */
function updateSunShadow() {
  if (!sunLight || !controls.value || !camera.value || !renderer.value) return
  const focus = controls.value.target
  const dist = camera.value.position.distanceTo(focus)
  // 取景框必须罩住整个可视区（垂直视场 50° 时地面可视跨度 ≈ 0.93×dist）——
  // 之前用 0.8×dist 比可视区小，画面远端会出现"阴影突然消失"的直边接缝
  const box = THREE.MathUtils.clamp(dist * 1.15, 4000, 320000)

  const moved = sunShadowFocus ? focus.distanceTo(sunShadowFocus) : Infinity
  const boxChanged = Math.abs(box - sunShadowBox) > sunShadowBox * 0.06
  if (!boxChanged && moved < box * 0.04) return

  // 重烤节流：800 万三角面的阴影 pass 不便宜 —— 相机连续移动（切视角/拖拽）时
  // 最多 ~4 次/秒，停止移动后的下一帧会自动补一次最终烘焙
  const now = performance.now()
  if (now - sunShadowBakedAt < 240) return
  sunShadowBakedAt = now

  if (sunShadowFocus) sunShadowFocus.copy(focus)
  else sunShadowFocus = focus.clone()
  sunShadowBox = box

  const offset = box * 1.9 + 40000 // 光源距离：保证阴影相机远近平面的信噪比
  sunLight.position.copy(focus).addScaledVector(SUN_DIR, offset)
  sunLight.target.position.copy(focus)
  sunLight.target.updateMatrixWorld()

  const cam = sunLight.shadow.camera
  cam.left = -box / 2
  cam.right = box / 2
  cam.top = box / 2
  cam.bottom = -box / 2
  cam.near = Math.max(1000, offset - box * 1.6)
  cam.far = offset + box * 1.6
  cam.updateProjectionMatrix()
  // 阴影法线偏移随手放大 —— 尺度越大越要避免自遮挡摩尔纹（acne）
  sunLight.shadow.normalBias = Math.max(4, box * 0.0016)

  renderer.value.shadowMap.needsUpdate = true
}

// ---------- 相机控制 ----------
// 所有默认距离都按 sceneSpan（场景跨度，~165km）的比例计算，
// 硬编码的公里级距离在这个尺度下会把相机怼进地形里。
//
// ---------- 屏幕适配 ----------
// 取景距离还要按"当前容器的宽高比"换算：168km 宽的群岛在 16:9 上刚好填满，
// 但在窄屏/竖屏（或全屏后比例变化）下会被裁掉两侧 —— 相机按屏比等比拉远，
// 同一片地形在任何屏幕上都能完整入画。
const REF_ASPECT = 16 / 9 // 取景参数调校时的基准屏比

// “俯视”不再取整个 168km 场景，而是对准连江沿海乡镇与养殖带：
// 在 609px 宽的卡片里，全域俯视只会让县境缩成中央一小块，村镇标签互相压死。
// 取景框按视口宽高比反算相机高度，保证这 42km × 30km 的核心带始终完整入画。
const TOP_FOCUS = { lng: 119.82, lat: 26.34, width: 42000, height: 30000 }
const TOP_FIT_PADDING = 1.16

/** 当前容器宽高比（拿不到容器时回退相机 aspect） */
function viewAspect() {
  const el = canvasRef.value?.parentElement
  if (el && el.clientHeight > 0) return el.clientWidth / el.clientHeight
  return camera.value?.aspect || REF_ASPECT
}

/** 窄屏系数：屏越窄/越竖，相机需等比拉远（宽屏保持 1） */
function narrowBoost() {
  return Math.max(1, REF_ASPECT / viewAspect())
}

/** 各视角模式的取景位姿（切视角与屏幕比例变化共用同一套算法） */
function framingFor(mode) {
  const b = narrowBoost()
  const focus = lngLatToScene(TOP_FOCUS.lng, TOP_FOCUS.lat)
  if (mode === 'top') {
    // 正俯视：按视口宽高比反算高度，把连江沿海核心带完整框入画面；
    // z 给 1m 微偏避免极轴奇异（OrbitControls 在极点是退化姿态）
    const halfFov = THREE.MathUtils.degToRad((camera.value?.fov || 45) * 0.5)
    const tanHalf = Math.tan(halfFov)
    const aspect = Math.max(0.2, viewAspect())
    const fitHeight = Math.max(
      TOP_FOCUS.height / (2 * tanHalf),
      TOP_FOCUS.width / (2 * tanHalf * aspect),
    ) * TOP_FIT_PADDING
    return {
      pos: new THREE.Vector3(focus.x, fitHeight, focus.z + 1),
      target: new THREE.Vector3(focus.x, 0, focus.z),
    }
  }
  // 自由视角：以连江沿海核心带为视点，斜俯视保留海岸纵深；
  // 视距比正俯视略远，避免镇名与养殖带被画面边缘裁切。
  return {
    pos: new THREE.Vector3(
      focus.x + sceneSpan * 0.153 * b,
      sceneSpan * 0.135 * b,
      focus.z + sceneSpan * 0.153 * b,
    ),
    target: new THREE.Vector3(focus.x, 0, focus.z),
  }
}

/** 屏幕比例变化时"瞬间"按当前模式重新取景（不用飞行动画，拉伸窗口才跟手） */
function refitForScreen() {
  if (!camera.value || !controls.value || viewMode.value === 'follow') return
  const { pos, target } = framingFor(viewMode.value)
  camera.value.position.copy(pos)
  controls.value.target.copy(target)
  camera.value.lookAt(target)
  controls.value.update()
  syncZoomFromCamera()
  updateSunShadow() // 焦点变了：阴影取景框同步（内部有节流）
}

function resetCamera() {
  const { pos, target } = framingFor('perspective')
  camera.value.position.copy(pos)
  camera.value.lookAt(target)
  controls.value?.target.copy(target)
}

/**
 * 相机平滑飞行（参考 Google Earth / Mapbox flyTo 的观感）：
 * 位置与视点同时做 easeInOutCubic 插值 —— 视角切换不再是"瞬移"，
 * 这是大屏演示时专业感的第一步。飞行期间禁用控件，避免用户输入打架。
 */
function flyTo(pos, target, duration = 1.3) {
  if (!camera.value || !controls.value) return
  cameraFlight = {
    fromPos: camera.value.position.clone(),
    toPos: pos.clone(),
    fromTarget: controls.value.target.clone(),
    toTarget: target.clone(),
    t: 0,
    dur: Math.max(0.001, duration),
  }
  controls.value.enabled = false
}

function cancelFlight() {
  if (cameraFlight) {
    cameraFlight = null
    if (controls.value) controls.value.enabled = true
  }
}

function setViewMode(mode) {
  viewMode.value = mode
  userOrbited = false // 重新取景 → 之后屏幕比例再变化仍可自动适配
  followRobotId = null
  followLastPos = null

  if (mode === 'top') {
    const f = framingFor('top')
    flyTo(f.pos, f.target)
  } else if (mode === 'follow') {
    // 跟随第一艘船：低空视角（~4.4km 视距、仰角 ~26°）——
    // 船体、尾流与海面波光入画，又不会低到只剩一片陆坡
    const firstVessel = props.robots[0]
    if (firstVessel) {
      const pos = lngLatToScene(firstVessel.lng || props.center.lng, firstVessel.lat || props.center.lat)
      followRobotId = firstVessel.robot_id || null
      followLastPos = null
      flyTo(
        new THREE.Vector3(pos.x + 2600, 1800, pos.z + 2600),
        new THREE.Vector3(pos.x, 0, pos.z),
      )
    } else {
      viewMode.value = 'perspective'
      const f = framingFor('perspective')
      flyTo(f.pos, f.target)
    }
  } else {
    const f = framingFor('perspective')
    flyTo(f.pos, f.target)
  }
}

function resetView() {
  setViewMode('perspective')
}

// ---------- 全屏 ----------
// 优先用浏览器原生 Fullscreen API 把整个沙盘容器（含 HUD/标签/工具栏）放大到全屏；
// 尺寸变化不用手动处理：容器的 ResizeObserver 会照常触发，渲染器/后期/标签
// 全部跟着重算；Esc 退出由浏览器负责，这里只监听 fullscreenchange 同步按钮状态。
//
// ★ 兜底：内嵌 WebView / 无 allowfullscreen 的 iframe 里 requestFullscreen 会
//   既不 resolve 也不 reject（挂起）——约定时间没等到事件就退化为 CSS 铺满模式，
//   保证按钮在任何环境都不是"点了没反应"。
let fsRequestTimer = null

function fsElement() {
  return document.fullscreenElement || document.webkitFullscreenElement || null
}

function enableCssFullscreen() {
  clearTimeout(fsRequestTimer)
  cssFullscreen.value = true
  isFullscreen.value = true
  // ★ 锁定父容器占位高度：fixed 定位会让地图脱离文档流，大屏栅格会因
  //   "地图列变空"重新分配行高 —— 不锁的话退出后布局回不到原样，
  //   容器宽高比漂移还会连带影响相机取景
  const parent = rootEl?.parentElement
  if (parent) {
    pseudoParent = parent
    pseudoParentPrevHeight = parent.style.height
    parent.style.height = `${parent.getBoundingClientRect().height}px`
  }
  // ★ 必须同时抬升 .layout__main 的层叠层级（见文件末尾的全局样式注释）：
  //   覆盖层自身 z-index 再高，也被 main 的层叠上下文困住，越不过顶栏 header
  document.body.classList.add('sandbox-pseudo-fs')
}

/** 还原兜底全屏期间锁定的父容器高度 */
function releasePseudoPlaceholder() {
  if (pseudoParent) {
    pseudoParent.style.height = pseudoParentPrevHeight
    pseudoParent = null
    pseudoParentPrevHeight = ''
  }
}

/**
 * 退出全屏后布局可能要一两帧才重排完（栅格/弹性布局回弹），
 * 稳定后再按"恢复后的容器比例"重取景一次 —— 用户未接管时构图一定与屏幕匹配
 */
function scheduleRefitOnSettle() {
  requestAnimationFrame(() => {
    requestAnimationFrame(() => {
      if (!userOrbited && !cssFullscreen.value && !fsElement()) refitForScreen()
    })
  })
}

function exitFullscreen() {
  clearTimeout(fsRequestTimer)
  if (cssFullscreen.value) {
    cssFullscreen.value = false
    isFullscreen.value = false
    document.body.classList.remove('sandbox-pseudo-fs')
    releasePseudoPlaceholder()
    scheduleRefitOnSettle()
    return
  }
  const exit = document.exitFullscreen || document.webkitExitFullscreen
  if (exit) exit.call(document)
  // 原生退出的状态同步由 fullscreenchange 兜底，这里先乐观置位
  if (!fsElement()) {
    isFullscreen.value = false
    scheduleRefitOnSettle()
  }
}

function toggleFullscreen() {
  if (isFullscreen.value) {
    exitFullscreen()
    return
  }
  if (!rootEl) return
  const req = rootEl.requestFullscreen || rootEl.webkitRequestFullscreen
  if (!req) {
    enableCssFullscreen()
    return
  }
  try {
    const ret = req.call(rootEl)
    if (ret && typeof ret.then === 'function') {
      ret.catch(() => enableCssFullscreen())
    }
    fsRequestTimer = setTimeout(() => {
      if (!fsElement()) enableCssFullscreen()
    }, 800)
  } catch {
    enableCssFullscreen()
  }
}

function onFullscreenChange() {
  const native = !!fsElement()
  if (native) {
    cssFullscreen.value = false // 原生全屏接管，撤掉兜底层
    isFullscreen.value = true
    document.body.classList.remove('sandbox-pseudo-fs')
    releasePseudoPlaceholder()
  } else if (!cssFullscreen.value) {
    isFullscreen.value = false
    scheduleRefitOnSettle() // 原生全屏退出：等布局稳定后按容器比例重取景
  }
}

/** 兜底模式下浏览器不会处理 Esc，自己监听 */
function onFullscreenKeydown(e) {
  if (e.key === 'Escape' && cssFullscreen.value) exitFullscreen()
}

// ---------- 缩放拉杆 ----------
// 对数刻度：600m ~ 400km 跨度近 3 个数量级，线性滑杆会全挤在一头
function zoomToDist(z) {
  const min = controls.value?.minDistance ?? 600
  const max = controls.value?.maxDistance ?? 400000
  return min * Math.pow(max / min, (100 - z) / 100)
}
function distToZoom(d) {
  const min = controls.value?.minDistance ?? 600
  const max = controls.value?.maxDistance ?? 400000
  return 100 - (Math.log(d / min) / Math.log(max / min)) * 100
}

/** 拉杆 → 相机：保持当前视线方向，沿轴向 target 推拉 */
function applyZoom() {
  if (!camera.value || !controls.value) return
  userOrbited = true // 用户主动调了缩放：屏幕比例变化时不再自动覆盖他的构图
  cancelFlight() // 用户接管缩放时立即结束飞行，输入优先
  const dist = zoomToDist(zoomPct.value)
  const dir = camera.value.position.clone().sub(controls.value.target).normalize()
  camera.value.position.copy(controls.value.target).addScaledVector(dir, dist)
}

/** 相机 → 拉杆：滚轮/拖拽/切视角后同步滑杆位置 */
function syncZoomFromCamera() {
  if (!camera.value || !controls.value) return
  zoomPct.value = distToZoom(camera.value.position.distanceTo(controls.value.target))
}

function zoomStep(dir) {
  zoomPct.value = Math.max(0, Math.min(100, zoomPct.value + dir * 8))
  applyZoom()
}

// ---------- 数据同步 ----------
function syncData() {
  if (!vesselManager.value) return
  vesselManager.value.syncVessels(props.robots, props.decision)
  eventManager.value?.syncEvents(props.events)
  routeManager.value?.syncRoutes(props.routes)

  // CSS2D 标签同步（挂点取自各管理器的 group，随实体移动）
  labelLayer.value?.syncVessels(props.robots, vesselManager.value)
  labelLayer.value?.syncEvents(props.events, eventManager.value)
  
  // 更新交互对象列表
  const interactive = [
    ...vesselManager.value.getInteractiveObjects(),
    ...eventManager.value.getInteractiveObjects(),
    ...routeManager.value?.getInteractiveObjects() || [],
    ...debrisLayer.value?.getInteractiveObjects() || [],
  ]
  interaction.value?.setInteractiveObjects(interactive)
}

// ---------- 交互处理 ----------
// 两段式交互：点击物体只"选中"并弹出操作卡，用户再点卡上的按钮才真正跳转 ——
// 沙盘物体在俯视图里彼此很近，一点就走（尤其垃圾点/事件点）太容易误触
const selectedInfo = ref(null) // { type, data } | null
const selectedPos = ref({ x: 0, y: 0 }) // 操作卡屏幕位置（每帧重投影）
let selectedWorldPoint = null

function selectTarget(type, data, point) {
  selectedInfo.value = { type, data }
  selectedWorldPoint = point?.clone ? point.clone() : null
  if (selectedWorldPoint) selectedPos.value = worldToScreen(selectedWorldPoint)
  hoverInfo.value = null // 选中后收起悬停卡，避免两张卡叠在一起
  hoverWorldPoint = null
}

function dismissSelection() {
  selectedInfo.value = null
  selectedWorldPoint = null
}

/** 操作卡上的确认按钮：到这里才真正跳转 */
function confirmSelection() {
  const sel = selectedInfo.value
  if (!sel) return
  const d = sel.data
  if (sel.type === 'vessel') {
    const taskId = d.current_task_id || d.active_task_id
    // 有对应工单 → 去工单看板并高亮那一张（抽屉会自动展开）：
    // 直接扎进仿真页会让用户失去"这是我点的那张工单"的上下文
    if (taskId) router.push({ path: '/tasks', query: { task: taskId } })
    else router.push({ path: '/tasks', query: { robot: d.robot_id } })
  } else if (sel.type === 'event') {
    router.push({ name: 'events', query: { event: d.event_id } })
  } else if (sel.type === 'routeTarget') {
    if (d.taskId) router.push({ name: 'simulation', params: { taskId: d.taskId } })
  } else if (sel.type === 'debris') {
    if (d.main_class) router.push({ path: '/events', query: { class: d.main_class } })
  }
  dismissSelection()
}

function handleVesselClick(robotData, point) {
  selectTarget('vessel', robotData, point)
}

function handleEventClick(eventData, point) {
  selectTarget('event', eventData, point)
}

function handleRouteTargetClick(payload, point) {
  selectTarget('routeTarget', payload, point)
}

/** 点击沙盘上的垃圾点 → 弹出操作卡，确认后去事件中心按类别过滤 */
function handleDebrisClick(info, point) {
  if (!info?.main_class) return
  selectTarget('debris', info, point)
}

function handleHover(hit) {
  hoverInfo.value = hit
  if (hit?.point) {
    // 存世界坐标，tooltip 位置在渲染循环里每帧重投影 —— 相机转动/缩放时提示框贴着目标走
    hoverWorldPoint = hit.point.clone()
    tooltipPos.value = worldToScreen(hoverWorldPoint)
  } else {
    hoverWorldPoint = null
  }
}

// ---------- 动画循环 ----------
function animate() {
  animationId = requestAnimationFrame(animate)

  // dt 上限 0.1s：切后台回来 getDelta 可能是好几秒，直接喂给缓动/飞行会瞬移
  clock.update()
  const dt = Math.min(clock.getDelta(), 0.1)
  const time = clock.getElapsed()

  // ---- 相机：飞行动画 / 跟随 / 控件更新 ----
  if (cameraFlight) {
    cameraFlight.t = Math.min(1, cameraFlight.t + dt / cameraFlight.dur)
    const k = cameraFlight.t
    // easeInOutCubic：起步轻、中段快、收尾稳
    const e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2
    camera.value.position.lerpVectors(cameraFlight.fromPos, cameraFlight.toPos, e)
    controls.value.target.lerpVectors(cameraFlight.fromTarget, cameraFlight.toTarget, e)
    camera.value.lookAt(controls.value.target)
    syncZoomFromCamera()
    if (k >= 1) {
      cameraFlight = null
      controls.value.enabled = true
      controls.value.update()
    }
  } else {
    controls.value?.update()
  }

  // 更新船体
  vesselManager.value?.update(dt, time, camera.value, renderer.value?.domElement?.clientHeight || 800)
  const positions = vesselManager.value?.getPositions() || null

  // 跟随模式：按船位差值平移相机与视点 —— 保留用户的旋转/缩放调整，只跟位移
  if (!cameraFlight && viewMode.value === 'follow' && followRobotId && positions) {
    const pos = positions.get(followRobotId)
    if (pos) {
      if (followLastPos) {
        const dx = pos.x - followLastPos.x
        const dz = pos.z - followLastPos.z
        if (dx !== 0 || dz !== 0) {
          camera.value.position.x += dx
          camera.value.position.z += dz
          controls.value.target.x += dx
          controls.value.target.z += dz
        }
      }
      followLastPos = { x: pos.x, z: pos.z }
    }
  }

  // 更新事件标记
  eventManager.value?.update(time)

  // 更新垃圾图层（海浮垃圾漂移 + 随浪起伏；像素比随自适应画质变化）
  debrisLayer.value?.update(dt, time, renderer.value?.getPixelRatio() || 1)
  // 礁石浪花环呼吸
  reefLayer.value?.update(time)
  // 养殖平台航空灯/海面光晕呼吸
  aquacultureLayer.value?.update(time)
  
  // 更新航线（记录轨迹 + 更新 ribbon/圆点/目标浮标）
  if (routeManager.value && positions) {
    // 轨迹记录节流：每 0.4 秒检查一次，避免每帧都 push
    trailTimer += dt
    if (trailTimer >= 0.4) {
      trailTimer = 0
      for (const [robotId, pos] of positions) {
        routeManager.value.recordTrailPoint(robotId, pos)
      }
    }
    routeManager.value.update(positions, time)
  }
  
  // 更新海面：uTime 驱动波浪 + 网格跟随相机 XZ
  // （波场在着色器里锚定世界坐标，所以挪网格不会让浪"跟着走"）
  if (seaMaterial) {
    seaMaterial.uniforms.uTime.value = time
  }
  if (seaMesh && camera.value) {
    seaMesh.position.x = camera.value.position.x
    seaMesh.position.z = camera.value.position.z
  }
  if (skyMaterial) {
    skyMaterial.uniforms.uTime.value = time
  }
  // 天空穹顶跟随相机：俯视/全屏拉远时相机不会飞出球心，海天交界始终无缝
  if (skyMesh && camera.value) {
    skyMesh.position.copy(camera.value.position)
  }

  // 交互悬停检测（pointermove 只记坐标，真正的射线检测在这里每帧最多一次）
  interaction.value?.update()

  // tooltip 每帧重投影：相机转动时提示框跟随目标点
  if (hoverInfo.value && hoverWorldPoint) {
    tooltipPos.value = worldToScreen(hoverWorldPoint)
  }
  // 选中操作卡跟着物体走（相机转动/缩放时重新投影）
  if (selectedInfo.value && selectedWorldPoint) {
    selectedPos.value = worldToScreen(selectedWorldPoint)
  }

  // CSS2D 标签（可见性分级 + DOM 定位）
  labelLayer.value?.update(camera.value, dt)
  labelLayer.value?.render(scene.value, camera.value)

  // 阴影取景框跟随相机焦点（内部有节流：不移动就不重烤）
  updateSunShadow()

  // HUD（罗盘/比例尺）节流刷新
  hudTimer += dt
  if (hudTimer >= 0.25) {
    hudTimer = 0
    updateHUD()
  }

  // 自适应画质（FPS 采样窗口）
  monitorPerformance(dt)
  
  // 渲染（走后期管线：HDR 泛光 + OutputPass 色调映射收尾）
  if (postfx.value) {
    postfx.value.render()
  } else {
    renderer.value?.render(scene.value, camera.value)
  }
}

// ---------- HUD ----------
function updateHUD() {
  if (!camera.value || !controls.value || !canvasRef.value) return

  // 罗盘：北向（-z）相对屏幕上方偏转角的负值 —— 镜头朝东时 N 指向屏幕左侧
  const dir = controls.value.target.clone().sub(camera.value.position)
  compassDeg.value = -THREE.MathUtils.radToDeg(Math.atan2(dir.x, -dir.z))

  // 比例尺：按视点平面上的"每像素世界距离"换算，取整到易读档位
  const height = canvasRef.value.clientHeight || 600
  const dist = camera.value.position.distanceTo(controls.value.target)
  const worldPerPx = (2 * dist * Math.tan(THREE.MathUtils.degToRad(camera.value.fov / 2))) / height
  const targetPx = Math.min(140, Math.max(80, (canvasRef.value.clientWidth || 800) * 0.16))
  const steps = [200, 500, 1000, 2000, 5000, 10000, 20000, 50000, 100000, 200000, 500000]
  let picked = steps[0]
  for (const s of steps) {
    if (s <= worldPerPx * targetPx) picked = s
  }
  scaleBar.value = {
    label: picked >= 1000 ? `${picked / 1000} km` : `${picked} m`,
    px: Math.round(picked / worldPerPx),
  }
}

// ---------- 自适应画质 ----------
/**
 * FPS 窗口监控（2s 一次判定，带 2s 预热）：
 *   低帧 → 先降像素比到当前画质档的地板，再关泛光；
 *   充裕 → 稳定 2 个窗口后先升像素比、必要时恢复泛光。
 * 大屏演示机千差万别，运行时自己找平衡比赌一个固定值稳；
 * 预热窗口避免着色器编译/首帧上传把采样打成"低帧"而误降画质。
 */
function monitorPerformance(dt) {
  if (perfWarmup > 0) {
    perfWarmup -= dt
    return
  }
  perfAccum += dt
  perfFrames += 1
  if (perfAccum < 2) return
  const fps = perfFrames / perfAccum
  perfAccum = 0
  perfFrames = 0

  if (fps < 42) {
    lowFpsStreak += 1
    goodFpsStreak = 0
    if (currentPixelRatio > quality.minPixelRatio + 1e-3) {
      currentPixelRatio = Math.max(quality.minPixelRatio, currentPixelRatio - 0.2)
      applyPixelRatio()
    } else if (lowFpsStreak >= 2 && postfx.value?.bloom?.enabled) {
      postfx.value.bloom.enabled = false // 保帧率优先：场景本体清晰比泛光重要
    }
  } else if (fps > 57) {
    lowFpsStreak = 0
    goodFpsStreak += 1
    if (postfx.value && !postfx.value.bloom.enabled && goodFpsStreak >= 3) {
      postfx.value.bloom.enabled = true
      goodFpsStreak = 0
    } else if (currentPixelRatio < MAX_PIXEL_RATIO && goodFpsStreak >= 2) {
      currentPixelRatio = Math.min(MAX_PIXEL_RATIO, currentPixelRatio + 0.15)
      applyPixelRatio()
      goodFpsStreak = 0
    }
  } else {
    lowFpsStreak = 0
    goodFpsStreak = 0
  }
}

function applyPixelRatio() {
  renderer.value?.setPixelRatio(currentPixelRatio)
  postfx.value?.setPixelRatio(currentPixelRatio)
}

// ---------- 响应式 ----------
function setupResize() {
  const parent = canvasRef.value?.parentElement
  if (!parent) return

  let lastAspect = 0
  const resize = () => {
    const width = parent.clientWidth
    const height = parent.clientHeight
    if (!width || !height) return
    const aspect = width / height
    camera.value.aspect = aspect
    camera.value.updateProjectionMatrix()
    renderer.value.setSize(width, height, false)
    postfx.value?.setSize(width, height)
    labelLayer.value?.setSize(width, height)

    // ★ 屏幕比例变化（窗口拉伸/旋转屏/进出全屏）：用户还没手动转过相机时，
    //   按当前视角模式重新取景 —— 默认构图在任何屏幕比例下都完整入画
    if (lastAspect && Math.abs(aspect - lastAspect) / lastAspect > 0.06 && !userOrbited) {
      refitForScreen()
    }
    lastAspect = aspect
  }
  
  resize()
  resizeObserver = new ResizeObserver(resize)
  resizeObserver.observe(parent)
}

// ---------- 生命周期 ----------
onMounted(() => {
  init()
  // 全屏状态同步（含 Esc / F11 等浏览器侧退出）+ 兜底模式的 Esc 处理
  document.addEventListener('fullscreenchange', onFullscreenChange)
  document.addEventListener('webkitfullscreenchange', onFullscreenChange)
  document.addEventListener('keydown', onFullscreenKeydown)
})

onUnmounted(() => {
  disposed = true
  initToken += 1
  clearTimeout(fsRequestTimer)
  document.body.classList.remove('sandbox-pseudo-fs')
  releasePseudoPlaceholder()
  document.removeEventListener('fullscreenchange', onFullscreenChange)
  document.removeEventListener('webkitfullscreenchange', onFullscreenChange)
  document.removeEventListener('keydown', onFullscreenKeydown)
  // 卸载时若本组件仍是全屏元素，主动退出：否则会留下一个没有内容的黑屏全屏
  if (rootEl && fsElement() === rootEl) {
    const exit = document.exitFullscreen || document.webkitExitFullscreen
    if (exit) exit.call(document)
  }
  teardownScene()
})

// ---------- 监听数据变化 ----------
watch(
  () => [props.robots, props.events, props.decision, props.routes],
  () => syncData(),
  { deep: true }
)
</script>

<style scoped>
.sandbox-map {
  position: relative;
  width: 100%;
  height: 100%;
  /* 高度下限随视口自适应：小屏笔记本不被地图撑破，大屏给足画面 */
  min-height: clamp(320px, 44vh, 560px);
  overflow: hidden;
  border-radius: inherit;
  background: linear-gradient(145deg, #0a1f2a, #061a26);
}

.sandbox-map__canvas {
  width: 100%;
  height: 100%;
  display: block;
}

.sandbox-map__loading {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  background: rgba(6, 26, 38, 0.9);
  color: #8e8e93;
  font-size: 14px;
  z-index: 10;
}

.sandbox-map__spinner {
  width: 32px;
  height: 32px;
  border: 3px solid rgba(255, 255, 255, 0.1);
  border-top-color: #18a999;
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  to { transform: rotate(360deg); }
}

.sandbox-map__error {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  background: rgba(6, 26, 38, 0.9);
  color: #ff3b30;
  font-size: 14px;
  z-index: 10;
}

.sandbox-map__error small {
  max-width: 86%;
  color: rgba(255, 255, 255, 0.62);
  font-size: 12px;
  text-align: center;
  overflow-wrap: anywhere;
}

.sandbox-map__error-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: center;
}

.sandbox-map__error button,
.sandbox-map__switch-2d {
  padding: 8px 16px;
  border: 1px solid #ff3b30;
  border-radius: 8px;
  background: transparent;
  color: #ff3b30;
  cursor: pointer;
}

.sandbox-map__error button.is-ghost {
  border-color: rgba(255, 255, 255, 0.35);
  color: rgba(255, 255, 255, 0.82);
}

.sandbox-map__switch-2d {
  border-color: rgba(24, 169, 153, 0.7);
  color: #65d9c8;
}

.sandbox-map__tools {
  position: absolute;
  top: 12px;
  right: 12px;
  display: flex;
  gap: 6px;
  z-index: 5;
}

.sandbox-map__tools button {
  padding: 6px 12px;
  border: 1px solid rgba(255, 255, 255, 0.2);
  border-radius: 8px;
  background: rgba(0, 0, 0, 0.4);
  color: rgba(255, 255, 255, 0.8);
  font-size: 12px;
  cursor: pointer;
  backdrop-filter: blur(8px);
  transition: all 0.2s;
}

.sandbox-map__tools button:hover,
.sandbox-map__tools button.is-active {
  background: rgba(24, 169, 153, 0.3);
  border-color: #18a999;
  color: #18a999;
}

/* 全屏时按钮背景直接压在亮色海面上，半透明青底会让激活态文字几乎消失 */
.sandbox-map:fullscreen .sandbox-map__tools button:hover,
.sandbox-map:fullscreen .sandbox-map__tools button.is-active,
.sandbox-map--pseudo .sandbox-map__tools button:hover,
.sandbox-map--pseudo .sandbox-map__tools button.is-active {
  background: rgba(7, 52, 47, 0.9);
  color: #8ff7e7;
}

.sandbox-map__reset,
.sandbox-map__icon-btn {
  width: 36px;
  padding: 0 !important;
  font-size: 16px !important;
}

/* ---------- 全屏 ---------- */
/* 全屏元素由浏览器拉伸到屏幕：显式补上尺寸与去圆角，
   Safari 旧版只认 -webkit- 前缀伪类 */
.sandbox-map:fullscreen,
.sandbox-map:-webkit-full-screen {
  width: 100vw;
  height: 100vh;
  border-radius: 0;
}

/* 兜底全屏（内嵌 WebView 不兑现 Fullscreen API 时）：
   CSS 铺满视口并盖过顶栏(300)/抽屉(900)，行为与真全屏一致 */
.sandbox-map--pseudo {
  position: fixed;
  inset: 0;
  z-index: 1200;
  width: 100vw;
  height: 100vh;
  border-radius: 0;
}

/* ---------- 罗盘 ---------- */
.sandbox-map__compass {
  position: absolute;
  top: 12px;
  left: 12px;
  width: 54px;
  height: 54px;
  border-radius: 50%;
  background: rgba(0, 0, 0, 0.4);
  border: 1px solid rgba(255, 255, 255, 0.14);
  backdrop-filter: blur(8px);
  z-index: 5;
}

.sandbox-map__compass-ring {
  position: relative;
  width: 100%;
  height: 100%;
  transition: transform 0.18s linear;
}

.sandbox-map__compass-n {
  position: absolute;
  top: 3px;
  left: 50%;
  transform: translateX(-50%);
  font-size: 10px;
  font-weight: 600;
  color: #ff6b5e;
  line-height: 1;
}

.sandbox-map__compass-needle {
  position: absolute;
  left: 50%;
  width: 0;
  height: 0;
  border-left: 4px solid transparent;
  border-right: 4px solid transparent;
  transform: translateX(-50%);
}

.sandbox-map__compass-needle--up {
  top: 15px;
  border-bottom: 11px solid #ff5d52;
}

.sandbox-map__compass-needle--down {
  bottom: 15px;
  border-top: 11px solid rgba(255, 255, 255, 0.85);
}

/* ---------- 比例尺 ---------- */
.sandbox-map__scale {
  position: absolute;
  right: 12px;
  bottom: 12px;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 4px;
  z-index: 5;
  color: rgba(255, 255, 255, 0.88);
  font-size: 11px;
  text-shadow: 0 1px 3px rgba(0, 0, 0, 0.6);
  pointer-events: none;
}

.sandbox-map__scale-bar {
  height: 7px;
  min-width: 24px;
  border: 1px solid rgba(255, 255, 255, 0.8);
  border-top: none;
  background: linear-gradient(
    90deg,
    rgba(255, 255, 255, 0.6) 0 50%,
    rgba(255, 255, 255, 0.1) 50% 100%
  );
}

/* ---------- 缩放拉杆 ---------- */
.sandbox-map__zoom {
  position: absolute;
  right: 12px;
  top: 50%;
  transform: translateY(-50%);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 10px 8px;
  background: rgba(0, 0, 0, 0.4);
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 12px;
  backdrop-filter: blur(8px);
  z-index: 5;
}

.sandbox-map__zoom-btn {
  width: 26px;
  height: 26px;
  border: 1px solid rgba(255, 255, 255, 0.2);
  border-radius: 8px;
  background: rgba(0, 0, 0, 0.4);
  color: rgba(255, 255, 255, 0.85);
  font-size: 15px;
  line-height: 1;
  cursor: pointer;
  transition: all 0.2s;
}

.sandbox-map__zoom-btn:hover {
  background: rgba(24, 169, 153, 0.3);
  border-color: #18a999;
  color: #18a999;
}

/* 垂直滑杆：原生 input 保持 24px 触摸宽度，轨道单独绘制为细线；
   writing-mode + direction 保留 max 在顶端，原生拖动/键盘行为不变。 */
.sandbox-map__zoom-slider {
  -webkit-appearance: none;
  appearance: none;
  writing-mode: vertical-lr;
  direction: rtl;
  width: 24px;
  height: 150px;
  margin: 0;
  background: transparent;
  cursor: pointer;
}

.sandbox-map__zoom-slider::-webkit-slider-runnable-track {
  width: 4px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.55);
}

.sandbox-map__zoom-slider::-webkit-slider-thumb {
  -webkit-appearance: none;
  appearance: none;
  width: 16px;
  height: 16px;
  margin-left: -6px;
  border: 2px solid rgba(255, 255, 255, 0.9);
  border-radius: 50%;
  background: #18a999;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.35);
}

.sandbox-map__zoom-slider::-moz-range-track {
  width: 4px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.55);
}

.sandbox-map__zoom-slider::-moz-range-thumb {
  width: 12px;
  height: 12px;
  border: 2px solid rgba(255, 255, 255, 0.9);
  border-radius: 50%;
  background: #18a999;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.35);
}

.sandbox-map__zoom-slider:focus-visible {
  outline: 2px solid #18a999;
  outline-offset: 2px;
  border-radius: 8px;
}

.sandbox-map__tooltip {
  position: fixed;
  padding: 10px 14px;
  background: rgba(10, 31, 42, 0.95);
  border: 1px solid rgba(255, 255, 255, 0.15);
  border-radius: 10px;
  color: #fff;
  font-size: 12px;
  pointer-events: none;
  z-index: 100;
  display: flex;
  flex-direction: column;
  gap: 4px;
  backdrop-filter: blur(12px);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.4);
}

.sandbox-map__tooltip strong {
  font-size: 13px;
}

.sandbox-map__tooltip-hint {
  color: #18a999;
  font-size: 11px;
  margin-top: 4px;
}

/* ---------- 选中操作卡（两段式交互的第二段） ---------- */
.sandbox-map__action {
  position: fixed;
  transform: translateX(-50%);
  min-width: 190px;
  max-width: 240px;
  padding: 12px 14px 12px;
  background: rgba(10, 31, 42, 0.97);
  border: 1px solid rgba(24, 169, 153, 0.45);
  border-radius: 12px;
  color: #fff;
  font-size: 12px;
  z-index: 120;
  display: flex;
  flex-direction: column;
  gap: 5px;
  backdrop-filter: blur(12px);
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.5);
  animation: sandbox-map-action-in 0.16s ease-out;
}

@keyframes sandbox-map-action-in {
  from {
    opacity: 0;
    transform: translateX(-50%) translateY(-6px) scale(0.96);
  }
  to {
    opacity: 1;
    transform: translateX(-50%) translateY(0) scale(1);
  }
}

.sandbox-map__action strong {
  font-size: 13px;
  padding-right: 16px;
}

.sandbox-map__action span {
  color: rgba(255, 255, 255, 0.72);
}

.sandbox-map__action-task {
  color: #18a999 !important;
  font-size: 11px;
}

.sandbox-map__action-close {
  position: absolute;
  top: 6px;
  right: 8px;
  width: 18px;
  height: 18px;
  padding: 0;
  border: none;
  border-radius: 50%;
  background: transparent;
  color: rgba(255, 255, 255, 0.55);
  font-size: 14px;
  line-height: 1;
  cursor: pointer;
}

.sandbox-map__action-close:hover {
  background: rgba(255, 255, 255, 0.12);
  color: #fff;
}

.sandbox-map__action-btn {
  margin-top: 6px;
  padding: 7px 10px;
  border: none;
  border-radius: 8px;
  background: #18a999;
  color: #041e1a;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: filter 0.15s ease;
}

.sandbox-map__action-btn:hover {
  filter: brightness(1.12);
}

.sandbox-map__action-btn:active {
  filter: brightness(0.94);
}

.sandbox-map__legend {
  position: absolute;
  bottom: 12px;
  left: 12px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
  padding: 8px 12px;
  background: rgba(0, 0, 0, 0.4);
  border-radius: 10px;
  backdrop-filter: blur(8px);
  z-index: 5;
}

.sandbox-map__legend-item {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: rgba(255, 255, 255, 0.8);
}

.sandbox-map__legend-item i {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  display: inline-block;
}
</style>

<!-- 标签层样式必须非 scoped：DOM 由 CSS2DRenderer 动态创建，拿不到 scoped 属性 -->
<style>
/* 兜底全屏时把主内容层抬到顶栏之上：
   App.vue 里 .layout__main 的 z-index:1 会形成层叠上下文，
   覆盖层自身的 z-index 再高也越不过兄弟节点 header 的 300 ——
   不抬这一层，全屏后的工具栏/退出按钮会被顶栏盖住（点不到）。 */
body.sandbox-pseudo-fs .layout__main {
  z-index: 400;
}

.sandbox-map__labels {
  position: absolute;
  inset: 0;
  overflow: hidden;
  pointer-events: none;
  z-index: 4;
}

.sb-label {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 3px 8px;
  border-radius: 999px;
  font-size: 11px;
  line-height: 1.35;
  font-family: inherit;
  color: #eaf6ff;
  background: rgba(6, 26, 38, 0.74);
  border: 1px solid rgba(255, 255, 255, 0.14);
  backdrop-filter: blur(6px);
  white-space: nowrap;
  pointer-events: none;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.35);
  transition: opacity 0.2s;
}

.sb-label i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex: none;
}

.sb-label em {
  font-style: normal;
  color: #8fd8cd;
}

.sb-label--vessel.is-selected {
  border-color: rgba(255, 149, 0, 0.85);
  box-shadow: 0 0 12px rgba(255, 149, 0, 0.35);
}

.sb-label--vessel.is-candidate {
  border-color: rgba(122, 90, 248, 0.75);
}

/* 总览/俯视：船标签只留船名，状态交给圆点颜色与图例 */
.sb-label--vessel.is-compact em {
  display: none;
}

.sb-label--vessel.is-compact {
  padding: 2px 6px;
}

.sb-label--event {
  font-size: 10px;
  padding: 2px 7px;
  background: rgba(6, 26, 38, 0.66);
}

.sb-label--event.is-new {
  animation: sb-label-pop 0.9s ease;
}

/* ---- 村镇/养殖区地名：地图式文字标注，不用重底色，避免压住地形 ---- */
.sb-label--place {
  position: relative;
  gap: 4px;
  padding: 2px 5px;
  border: 1px solid transparent;
  background: transparent;
  box-shadow: none;
  backdrop-filter: none;
  color: #f2fbff;
  text-shadow: 0 1px 3px rgba(0, 8, 14, 0.95), 0 0 10px rgba(0, 8, 14, 0.8);
  transition: opacity 0.2s;
}

/* 从标签底部伸一小段引线，叠高时仍能看出标注的是哪个锚点 */
.sb-label--place::after {
  content: '';
  position: absolute;
  left: 50%;
  top: 100%;
  width: 1px;
  height: 9px;
  background: linear-gradient(rgba(210, 240, 236, 0.55), rgba(210, 240, 236, 0));
  transform: translateX(-50%);
}

.sb-label--place i {
  width: 7px;
  height: 7px;
  background: #d9f3ee;
  box-shadow: 0 0 8px rgba(143, 216, 205, 0.9);
}

.sb-label--town {
  font-size: 14px;
  font-weight: 700;
  letter-spacing: 0.1em;
  padding: 2px 4px;
}

.sb-label--town i {
  width: 8px;
  height: 8px;
  border-radius: 1px;
  background: #ffd479;
  box-shadow: 0 0 10px rgba(255, 212, 121, 0.9);
  transform: rotate(45deg);
}

.sb-label--village {
  font-size: 11px;
  padding: 1px 3px;
  color: #d9f3ee;
}

.sb-label--village i {
  width: 5px;
  height: 5px;
  background: rgba(217, 243, 238, 0.85);
  box-shadow: none;
}

.sb-label--zone {
  padding: 3px 8px;
  background: rgba(38, 24, 8, 0.72);
  border-color: rgba(255, 159, 67, 0.42);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.35);
  text-shadow: none;
}

.sb-label--zone i {
  background: #ff9f43;
  box-shadow: 0 0 9px rgba(255, 159, 67, 0.85);
}

.sb-label__sub {
  font-size: 10px;
  font-weight: 400;
  letter-spacing: 0;
  color: #a9cfd2;
}

.sb-label--zone .sb-label__sub {
  color: #ffc98a;
}

/* 总览/俯视：收起副标题、缩小字号，只保留“这是哪个镇/哪片养殖区” */
.sb-label--place.is-far .sb-label__sub {
  display: none;
}

.sb-label--place.is-far.sb-label--town {
  font-size: 12.5px;
  letter-spacing: 0.08em;
}

.sb-label.is-hidden {
  display: none;
}

/* 注意：不能动画 transform —— CSS2DRenderer 用 inline transform 定位元素，
   动画 transform 会覆盖定位导致标签飞走。用透明度 + 光晕表达"新事件" */
@keyframes sb-label-pop {
  0% { opacity: 0; }
  55% { opacity: 1; box-shadow: 0 0 16px rgba(255, 255, 255, 0.5); }
  100% { opacity: 1; box-shadow: 0 2px 8px rgba(0, 0, 0, 0.35); }
}
</style>
