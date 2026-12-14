/**
 * 标签层：CSS2D 悬浮标签（船名/状态、事件类别）
 *
 * 参考 three.js 官方示例 css2d_label（CSS2DRenderer）：
 *   把 DOM 元素锚到 3D 坐标上 —— 标签永远清晰锐利（不受 WebGL 分辨率/透视模糊影响），
 *   这是数字孪生大屏的行业惯例（Cesium / Mapbox 的 annotation 同理）。
 *
 * 显示纪律（避免大屏被标签淹没）：
 *   - 船标签：常显（平台船只数量少），远距离降透明度
 *   - 事件标签：只显示相机 120km 内最近的一批，其余隐藏
 *
 * 注意 CSS2DRenderer 的已知坑：对象从场景移除时 DOM 不会自动清理，
 * 必须在 detach 时手动 el.remove()，否则会留下"幽灵标签"。
 */

import * as THREE from 'three'
import { CSS2DRenderer, CSS2DObject } from 'three/examples/jsm/renderers/CSS2DRenderer.js'
import { classLabel, WASTE_CLASSES } from '@/utils/constants'
import { lngLatToScene } from './TerrainLayer.js'

// 与船体状态同源的中文标签/配色（和 SandBoxMap 的图例保持一致）
const VESSEL_STATUS = {
  online: '在线',
  offline: '离线',
  idle: '待命',
  navigating: '前往中',
  collecting: '作业中',
  assigned: '已派单',
}
const VESSEL_COLORS = {
  online: '#18a999',
  navigating: '#18a999',
  collecting: '#ff9500',
  assigned: '#7a5af8',
  offline: '#7a8798',
  idle: '#3f8ee8',
}

// 默认自由视角的相机到场景中心约 12 万米，阈值必须留出余量，
// 否则一进大屏所有事件标签都会被判成"太远"而全部隐藏。
const EVENT_LABEL_RANGE = 200000
const EVENT_LABEL_MAX = 14 // 事件标签最多同屏数量（按距离取最近）
const UPDATE_INTERVAL = 0.25 // 可见性判定节流（秒）

// 船标签防重叠：投影位置接近时按层上移（center.y 以标签自身高度为单位）
const LABEL_STACK_STEP = 0.6
const LABEL_STACK_MAX = 3 // 船标签：船是主角，最多让三层
const PLACE_STACK_MAX = 4 // 地名标签：沿岸村镇密集，允许叠高避免互相盖住
const EVENT_STACK_MAX = 6 // 事件标签被船压住时可以让得更高，避免直接消失
const LABEL_OVERLAP_GAP = 3 // px
// 地名“远景简化”：总览/俯视时收起副标题，只留村镇名，避免标签过宽
const PLACE_FAR_CAM_Y = 30000
const PLACE_FAR_VIEW_Y = -0.92 // 相机视线接近垂直向下 → 也算总览，收起副标题

export class LabelLayer {
  /** @param {HTMLElement} container 沙盘根容器（canvas 的父节点） */
  constructor(container) {
    this.renderer = new CSS2DRenderer()
    this.renderer.domElement.className = 'sandbox-map__labels'
    container.appendChild(this.renderer.domElement)

    this.vesselLabels = new Map() // robotId → { el, obj, ...domRefs, _far }
    this.eventLabels = new Map() // eventId → { el, obj, _hidden, _dist }
    this.placeLabels = new Map() // 静态地名 → { el, obj, _hidden, _maxCamY, _maxDist }
    this._timer = UPDATE_INTERVAL
    this._tmp = new THREE.Vector3()
    this._proj = new THREE.Vector3()
    this._dir = new THREE.Vector3()
    this._farView = false
  }

  setSize(width, height) {
    this.renderer.setSize(width, height)
  }

  // ---------------------------------------------------------------- 船标签

  /**
   * 同步船标签（挂点取自 VesselManager 的船体 group，标签随船平滑移动）
   * @param {Array} robots
   * @param {import('./VesselManager.js').VesselManager} vesselManager
   */
  syncVessels(robots, vesselManager) {
    const seen = new Set()
    for (const robot of robots || []) {
      const id = robot.robot_id
      if (!id) continue
      const group = vesselManager?.getVesselGroup(id)
      if (!group) continue
      seen.add(id)
      let entry = this.vesselLabels.get(id)
      if (!entry) {
        const el = document.createElement('div')
        el.className = 'sb-label sb-label--vessel'
        el.innerHTML = '<i></i><span class="sb-label__name"></span><em></em>'
        const obj = new CSS2DObject(el)
        obj.position.set(0, 3.4, 0) // 船体 group scale=200 → 世界高度 ~680m，浮在桅杆上方
        obj.center.set(0.5, 1) // 标签底边贴锚点
        group.add(obj)
        entry = {
          el,
          obj,
          dotEl: el.querySelector('i'),
          nameEl: el.querySelector('.sb-label__name'),
          tagEl: el.querySelector('em'),
          _far: null,
          _stack: 0,
          _collided: false,
          _maxLevel: LABEL_STACK_MAX,
          _canCull: false,
        }
        this.vesselLabels.set(id, entry)
      }
      this.applyVessel(entry, robot)
    }
    for (const [id, entry] of this.vesselLabels) {
      if (!seen.has(id)) this.detach(entry, this.vesselLabels, id)
    }
  }

  applyVessel(entry, robot) {
    const status = robot.status || 'offline'
    const name = robot.name || robot.robot_id || ''
    if (entry.nameEl.textContent !== name) entry.nameEl.textContent = name
    const tag = VESSEL_STATUS[status] || status
    if (entry.tagEl.textContent !== tag) entry.tagEl.textContent = tag
    const color = VESSEL_COLORS[status] || VESSEL_COLORS.offline
    if (entry._color !== color) {
      entry.dotEl.style.background = color
      entry._color = color
    }
    entry.el.classList.toggle('is-selected', robot.decision_role === 'selected')
    entry.el.classList.toggle('is-candidate', robot.decision_role === 'candidate')
  }

  // ---------------------------------------------------------------- 事件标签

  /**
   * 同步事件标签（挂点取自 EventMarkerManager 的标记 group）
   * @param {Array} events
   * @param {import('./InteractionLayer.js').EventMarkerManager} eventManager
   */
  syncEvents(events, eventManager) {
    const seen = new Set()
    for (const event of events || []) {
      const id = event.event_id
      if (!id) continue
      seen.add(id)
      let entry = this.eventLabels.get(id)
      if (!entry) {
        const group = eventManager?.getMarkerGroup(id)
        if (!group) continue
        const el = document.createElement('div')
        el.className = 'sb-label sb-label--event is-hidden'
        el.innerHTML = '<i></i><span></span>'
        const obj = new CSS2DObject(el)
        obj.position.set(0, 900, 0) // 光柱顶端（警示灯 780m）之上
        obj.center.set(0.5, 1)
        group.add(obj)
        entry = {
          el,
          obj,
          dotEl: el.querySelector('i'),
          nameEl: el.querySelector('span'),
          _hidden: true,
          _dist: Infinity,
          _stack: 0,
          _collided: false,
          _maxLevel: EVENT_STACK_MAX,
          _canCull: true,
          _label: '',
          _cluster: 1,
        }
        this.eventLabels.set(id, entry)
      }
      const cls = event.main_class || 'other'
      const color = WASTE_CLASSES[cls]?.color || '#8e8e93'
      if (entry._color !== color) {
        entry.dotEl.style.background = color
        entry._color = color
      }
      const label = classLabel(cls)
      if (entry._label !== label) {
        entry._label = label
        this._applyEventText(entry)
      }
      entry.el.classList.toggle('is-new', !!event._isNew)
    }
    for (const [id, entry] of this.eventLabels) {
      if (!seen.has(id)) this.detach(entry, this.eventLabels, id)
    }
  }

  // ---------------------------------------------------------------- 地名标签

  /**
   * 新建静态地名标签（村镇 / 养殖区）。
   * 标签挂在场景根节点，不随任何业务实体移动；位置由经纬度换算到场景坐标，
   * 陆地点抬高到地形之上，海上点抬到浪面之上。
   *
   * @param {Array} places 见 lianjiangPlaces.js PLACE_LABELS
   * @param {Function} sampleHeight 世界 (x,z) → 地形高度
   * @param {THREE.Scene} scene
   */
  syncPlaces(places, sampleHeight, scene) {
    if (!scene) return
    const seen = new Set()
    for (const place of places || []) {
      const id = place.id
      if (!id) continue
      seen.add(id)
      let entry = this.placeLabels.get(id)
      if (!entry) {
        const el = document.createElement('div')
        el.className = `sb-label sb-label--place sb-label--${place.kind} is-hidden`
        el.innerHTML = '<i></i><span class="sb-label__name"></span><span class="sb-label__sub"></span>'
        const obj = new CSS2DObject(el)
        obj.center.set(0.5, 1)
        scene.add(obj)
        entry = {
          el,
          obj,
          nameEl: el.querySelector('.sb-label__name'),
          subEl: el.querySelector('.sb-label__sub'),
          _hidden: true,
          _stack: 0,
          _collided: false,
          _far: null,
          _priority: place.kind === 'town' ? 0.5 : place.major ? 1.2 : 1.8,
          _maxLevel: place.kind === 'town' ? 10 : PLACE_STACK_MAX,
          _canCull: place.kind !== 'town',
          _maxCamY: place.maxCamY ?? Infinity,
          _maxDist: place.maxDist ?? Infinity,
        }
        this.placeLabels.set(id, entry)
      }
      if (entry.nameEl.textContent !== place.name) entry.nameEl.textContent = place.name
      const sub = place.sub || ''
      if (entry.subEl.textContent !== sub) entry.subEl.textContent = sub
      entry._maxCamY = place.maxCamY ?? Infinity
      entry._maxDist = place.maxDist ?? Infinity

      const { x, z } = lngLatToScene(place.lng, place.lat)
      const ground = place.kind === 'zone' ? 0 : Math.max(0, sampleHeight?.(x, z) || 0)
      entry.obj.position.set(x, ground + (place.kind === 'zone' ? 46 : 260), z)
    }
    for (const [id, entry] of this.placeLabels) {
      if (!seen.has(id)) this.detach(entry, this.placeLabels, id)
    }
  }

  // ---------------------------------------------------------------- 逐帧

  /**
   * 可见性/透明度分级（0.25s 节流，避免每帧碰 DOM）
   * @param {THREE.Camera} camera
   * @param {number} dt
   */
  update(camera, dt) {
    this._timer += dt
    if (this._timer < UPDATE_INTERVAL) return
    this._timer = 0
    const camPos = camera.position
    const camY = camera.position.y
    camera.getWorldDirection(this._dir)
    const farView = camY > PLACE_FAR_CAM_Y || this._dir.y < PLACE_FAR_VIEW_Y
    this._farView = farView

    // 地名标签：按相机高度/距离分级显示（总览只留乡镇与主要养殖区）
    for (const entry of this.placeLabels.values()) {
      entry.obj.getWorldPosition(this._tmp)
      const dist = this._tmp.distanceTo(camPos)
      const shown = camY <= entry._maxCamY && dist <= entry._maxDist
      this.setHidden(entry, !shown)
      if (entry._far !== farView) {
        entry._far = farView
        entry.el.classList.toggle('is-far', farView)
      }
    }

    // 船标签：远距离降透明（不隐藏 —— 船是态势主角）；总览/俯视时收起状态词，
// 保留船名，避免和村镇标签抢横向空间（状态仍由左侧圆点颜色表达）。
    for (const entry of this.vesselLabels.values()) {
      entry._canCull = farView
      entry.obj.getWorldPosition(this._tmp)
      const far = this._tmp.distanceTo(camPos) > 150000
      if (far !== entry._far) {
        entry.el.style.opacity = far ? '0.66' : ''
        entry._far = far
      }
      if (farView !== entry._compact) {
        entry._compact = farView
        entry.el.classList.toggle('is-compact', farView)
      }
    }

    // 事件标签：范围内按距离取最近 N 个；屏幕上重合的事件聚成一条并标 ×N
    const visible = []
    for (const entry of this.eventLabels.values()) {
      entry.obj.getWorldPosition(this._tmp)
      entry._dist = this._tmp.distanceTo(camPos)
      if (entry._dist < EVENT_LABEL_RANGE) visible.push(entry)
    }
    visible.sort((a, b) => a._dist - b._dist)
    const shown = visible.slice(0, EVENT_LABEL_MAX)
    const shownSet = new Set(shown)

    const el = this.renderer.domElement
    const w = el.clientWidth || 1
    const h = el.clientHeight || 1
    const groups = []
    for (const entry of shown) {
      entry.obj.getWorldPosition(this._tmp)
      this._proj.copy(this._tmp).project(camera)
      const sx = (this._proj.x * 0.5 + 0.5) * w
      const sy = (-this._proj.y * 0.5 + 0.5) * h
      let group = groups.find(
        (g) => Math.abs(g.sx - sx) < 30 && Math.abs(g.sy - sy) < 14,
      )
      if (!group) {
        group = { sx, sy, items: [] }
        groups.push(group)
      }
      group.items.push(entry)
    }

    for (const entry of this.eventLabels.values()) {
      if (shownSet.has(entry)) continue
      entry._cluster = 1
      this._applyEventText(entry)
      this.setHidden(entry, true)
    }
    for (const group of groups) {
      // items 按距离升序：第一条当代表，其余隐藏
      const [rep, ...rest] = group.items
      rep._cluster = group.items.length
      this._applyEventText(rep)
      this.setHidden(rep, false)
      for (const entry of rest) {
        entry._cluster = 1
        this._applyEventText(entry)
        this.setHidden(entry, true)
      }
    }

    this._layoutLabels()
  }

  /**
   * 标签防重叠：按上一帧的屏幕矩形，把互相压住的标签逐层上移。
   * 船标签优先占低位，事件标签后到、被压时再上移；两类标签共用同一张占位表，
   * 否则事件标签会直接盖在船名上。
   * 位置用"当前矩形 + 已上移量"还原成未偏移基准，避免每次计算都叠加位移。
   *
   * 层内放不下时不再硬压：地名/事件标签按优先级让位（收起），
   * 下一轮只要空间够了会自动恢复 —— 大屏上宁缺毋滥，叠字比缺标签更难读。
   */
  _layoutLabels() {
    // 先恢复上一轮因碰撞收起的标签，拿到真实尺寸后再重新排
    for (const map of [this.vesselLabels, this.placeLabels, this.eventLabels]) {
      for (const entry of map.values()) {
        entry._collided = false
        this._refreshHidden(entry)
      }
    }

    const items = []
    const collect = (map, priority, maxLevel, canCull) => {
      for (const entry of map.values()) {
        if (entry._hidden) continue
        const rect = entry.el.getBoundingClientRect()
        if (!rect.width || !rect.height) continue
        const step = rect.height * LABEL_STACK_STEP
        items.push({
          entry,
          priority: typeof priority === 'function' ? priority(entry) : priority,
          maxLevel: entry._maxLevel ?? maxLevel,
          canCull: entry._canCull ?? canCull,
          left: rect.left,
          right: rect.right,
          baseTop: rect.top + (entry._stack || 0) * step,
          height: rect.height,
          step,
          level: 0,
        })
      }
    }
    collect(this.vesselLabels, this._farView ? 2.2 : 0, LABEL_STACK_MAX, this._farView)
    collect(this.placeLabels, (entry) => entry._priority ?? 1, PLACE_STACK_MAX, true)
    collect(this.eventLabels, 1.5, EVENT_STACK_MAX, true)
    if (items.length < 2) {
      for (const item of items) this._setStack(item.entry, 0)
      return
    }
    items.sort(
      (a, b) => a.priority - b.priority || a.baseTop - b.baseTop || a.left - b.left,
    )
    const placed = []
    const topAt = (item, level) => item.baseTop - level * item.step
    const overlaps = (a, aLevel, b, bLevel) => {
      const aTop = topAt(a, aLevel)
      const bTop = topAt(b, bLevel)
      return (
        a.left < b.right + LABEL_OVERLAP_GAP &&
        a.right > b.left - LABEL_OVERLAP_GAP &&
        aTop < bTop + b.height + LABEL_OVERLAP_GAP &&
        aTop + a.height > bTop - LABEL_OVERLAP_GAP
      )
    }
    for (const item of items) {
      let level = 0
      while (
        level < item.maxLevel &&
        placed.some((other) => overlaps(item, level, other, other.level))
      ) {
        level += 1
      }
      if (
        item.canCull &&
        placed.some((other) => overlaps(item, level, other, other.level))
      ) {
        item.entry._collided = true
        this._setStack(item.entry, 0)
        this._refreshHidden(item.entry)
        continue
      }
      item.level = level
      placed.push(item)
      this._setStack(item.entry, level)
    }
  }

  _applyEventText(entry) {
    const count = entry._cluster || 1
    const text = count > 1 ? `${entry._label} ×${count}` : entry._label
    if (entry.nameEl.textContent !== text) entry.nameEl.textContent = text
  }

  _setStack(entry, level) {
    if (entry._stack === level) return
    entry._stack = level
    entry.obj.center.set(0.5, 1 + level * LABEL_STACK_STEP)
  }

  _refreshHidden(entry) {
    entry.el.classList.toggle('is-hidden', !!(entry._hidden || entry._collided))
  }

  setHidden(entry, hidden) {
    if (entry._hidden === hidden) return
    entry._hidden = hidden
    this._refreshHidden(entry)
  }

  render(scene, camera) {
    this.renderer.render(scene, camera)
  }

  // ---------------------------------------------------------------- 清理

  detach(entry, map, id) {
    entry.obj.removeFromParent()
    entry.el.remove()
    map.delete(id)
  }

  dispose() {
    for (const [id, entry] of this.vesselLabels) this.detach(entry, this.vesselLabels, id)
    for (const [id, entry] of this.eventLabels) this.detach(entry, this.eventLabels, id)
    for (const [id, entry] of this.placeLabels) this.detach(entry, this.placeLabels, id)
    this.renderer.domElement.remove()
  }
}