/**
 * 连江海水养殖图层（3D 沙盘）
 *
 * 按真实产业分布复刻四类养殖设施：
 *   - 定海湾“百台万吨”深远海养殖平台（大型桁架平台 + 环形网箱）
 *   - 黄岐湾 / 安凯 / 苔菉 / 奇达 的传统渔排、网箱
 *   - 官坞 / 下宫 的海带浮绠（长条形平行浮线）
 *   - 马鼻 的滩涂蛏埕 / 牡蛎架（低矮条带 + 竹桩）
 *
 * 所有单体用 InstancedMesh 合批；落位前用 sampleHeight 拒绝陆地单元，
 * 避免养殖设施“长”到山上。尺寸按 165km 场景放大（真实米级设施在总览
 * 视图不足 1 像素），相对方位、类型与产业归属保持真实。
 */

import * as THREE from 'three'
import { lngLatToScene } from './TerrainLayer.js'
import { AQUACULTURE_ZONES } from './lianjiangPlaces.js'

const SURFACE_Y = 34 // 高于最大波峰（约 23m），避免浮排被浪吞没
const WATER_MAX = -8 // sampleHeight 低于该值才视为可布置水域
const PLATFORM_DECK_Y = 128
const PLATFORM_LEG_HEIGHT = 190

function makeRng(seed) {
  let s = seed >>> 0
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0
    return s / 4294967296
  }
}

/** 柔光贴图：定海湾平台群在总览视图的光晕（不遮挡海面细节） */
function makeHaloTexture() {
  const canvas = document.createElement('canvas')
  canvas.width = 256
  canvas.height = 256
  const ctx = canvas.getContext('2d')
  const g = ctx.createRadialGradient(128, 128, 8, 128, 128, 128)
  g.addColorStop(0, 'rgba(255,255,255,0.55)')
  g.addColorStop(0.3, 'rgba(255,255,255,0.26)')
  g.addColorStop(0.7, 'rgba(255,255,255,0.08)')
  g.addColorStop(1, 'rgba(255,255,255,0)')
  ctx.fillStyle = g
  ctx.fillRect(0, 0, 256, 256)
  const tex = new THREE.CanvasTexture(canvas)
  tex.colorSpace = THREE.SRGBColorSpace
  return tex
}

export class AquacultureLayer {
  /**
   * @param {THREE.Scene} scene
   * @param {Object} options
   * @param {Function} options.sampleHeight 世界 (x,z) → 地形高度（海面 -30）
   */
  constructor(scene, { sampleHeight } = {}) {
    this.scene = scene
    this.sampleHeight = sampleHeight
    this.group = new THREE.Group()
    this.group.name = 'aquaculture'
    scene.add(this.group)

    this.meshes = []
    this.geometries = []
    this.materials = []
    this.haloMat = null
    this.beaconMat = null
    this.haloTexture = null
  }

  build() {
    if (!this.sampleHeight) return

    const rng = makeRng(20261206)
    const dummy = new THREE.Object3D()
    const matrix = (x, y, z, sx, sy, sz, rotY = 0) => {
      dummy.position.set(x, y, z)
      dummy.rotation.set(0, rotY, 0)
      dummy.scale.set(sx, sy, sz)
      dummy.updateMatrix()
      return dummy.matrix.clone()
    }

    // 各类设施实例矩阵（最后按类型一次性建 InstancedMesh）
    const raftDecks = []
    const raftFloats = []
    const raftPoles = []
    const kelpStrips = []
    const kelpFloats = []
    const tidalStrips = []
    const tidalStakes = []
    const cageRings = []
    const cageDiscs = []
    const platformDecks = []
    const platformHulls = []
    const platformCabins = []
    const platformAccents = []
    const platformLegs = []
    const platformHelipads = []
    const platformBeacons = []
    const platformHalos = []

    const isWater = (x, z) => {
      const h = this.sampleHeight(x, z)
      return Number.isFinite(h) && h <= WATER_MAX
    }

    for (const zone of AQUACULTURE_ZONES) {
      const c = lngLatToScene(zone.lng, zone.lat)
      const rot = zone.rotate || 0
      const cos = Math.cos(rot)
      const sin = Math.sin(rot)
      // 局部坐标（沿行列方向）→ 世界坐标（绕 Y 轴旋转）
      const toWorld = (lx, lz) => ({
        x: c.x + lx * cos + lz * sin,
        z: c.z - lx * sin + lz * cos,
      })

      if (zone.type === 'platforms') {
        this._buildPlatforms(zone, rot, toWorld, rng, {
          platformDecks,
          platformHulls,
          platformCabins,
          platformAccents,
          platformLegs,
          platformHelipads,
          platformBeacons,
          platformHalos,
          cageRings,
          cageDiscs,
        }, isWater, matrix)
        continue
      }

      const rows = Math.max(1, zone.rows || 1)
      const cols = Math.max(1, zone.cols || 1)
      const gapX = zone.gapX || 0
      const gapZ = zone.gapZ || 0
      const unitL = zone.unitL || 140
      const unitW = zone.unitW || 50
      const jitterX = Math.min(70, gapX * 0.14)
      const jitterZ = Math.min(70, gapZ * 0.14)

      for (let r = 0; r < rows; r += 1) {
        for (let col = 0; col < cols; col += 1) {
          const lx = (col - (cols - 1) / 2) * gapX + (rng() - 0.5) * jitterX
          const lz = (r - (rows - 1) / 2) * gapZ + (rng() - 0.5) * jitterZ
          const { x, z } = toWorld(lx, lz)
          if (!isWater(x, z)) continue
          const yaw = rot + (rng() - 0.5) * 0.05
          const scaleJitter = 0.92 + rng() * 0.16

          if (zone.type === 'kelp') {
            const length = unitL * scaleJitter
            const width = unitW * (0.9 + rng() * 0.2)
            kelpStrips.push(matrix(x, SURFACE_Y, z, length, 5, width, yaw))
            // 浮绠两侧的橘色浮球带：海带养殖在卫星图上就是一条条橙色虚线
            const side = width / 2 - 5
            for (const s of [-1, 1]) {
              const p = toWorld(lx, lz + s * side)
              kelpFloats.push(matrix(p.x, SURFACE_Y + 2, p.z, length * 0.98, 6, 7, yaw))
            }
            // 每隔一段加一根短立杆，近看是海带架，远看是浮线纹理
            for (const s of [-1, 1]) {
              const p = toWorld(lx + s * length * 0.42, lz)
              raftPoles.push(matrix(p.x, SURFACE_Y + 16, p.z, 1.7, 34, 1.7, yaw))
            }
            continue
          }

          if (zone.type === 'tidal') {
            const length = unitL * scaleJitter
            const width = unitW * (0.9 + rng() * 0.2)
            tidalStrips.push(matrix(x, SURFACE_Y - 2, z, length, 3.5, width, yaw))
            // 蛏埕/牡蛎架两端的竹桩
            for (const s of [-1, 1]) {
              const p = toWorld(lx + s * length * 0.46, lz)
              tidalStakes.push(matrix(p.x, SURFACE_Y + 11, p.z, 3.6, 26, 3.6, yaw))
            }
            continue
          }

          // rafts：传统渔排；按比例抽成圆形网箱，避免整片“木板阵列”过于机械
          if (rng() < (zone.cageRatio || 0)) {
            const radius = Math.max(72, unitL * (0.55 + rng() * 0.18))
            cageRings.push(matrix(x, SURFACE_Y, z, radius, radius, radius, rng() * Math.PI))
            cageDiscs.push(matrix(x, SURFACE_Y - 1.5, z, radius * 0.72, 1, radius * 0.72, 0))
            continue
          }

          const length = unitL * scaleJitter
          const width = unitW * (0.9 + rng() * 0.2)
          raftDecks.push(matrix(x, SURFACE_Y, z, length, 7, width, yaw))
          // 两侧橘色浮筒
          const side = width / 2 - 5
          for (const s of [-1, 1]) {
            const p = toWorld(lx, lz + s * side)
            raftFloats.push(matrix(p.x, SURFACE_Y + 3, p.z, length * 0.96, 8, 9, yaw))
          }
          // 网箱两端立杆
          for (const s of [-1, 1]) {
            const p = toWorld(lx + s * length * 0.43, lz)
            raftPoles.push(matrix(p.x, SURFACE_Y + 17, p.z, 1.8, 34, 1.8, yaw))
          }
        }
      }
    }

    // ---- 材质 ----
    const raftDeckMat = new THREE.MeshStandardMaterial({ color: 0x5a4d3d, roughness: 0.95, metalness: 0.02 })
    const floatMat = new THREE.MeshStandardMaterial({
      color: 0xff8a1e,
      roughness: 0.62,
      metalness: 0.02,
      emissive: 0x5a2400,
      emissiveIntensity: 0.45,
    })
    const poleMat = new THREE.MeshStandardMaterial({ color: 0x2f3a36, roughness: 0.9, metalness: 0.05 })
    const kelpMat = new THREE.MeshStandardMaterial({ color: 0x607442, roughness: 1, metalness: 0 })
    const tidalMat = new THREE.MeshStandardMaterial({ color: 0xa79266, roughness: 1, metalness: 0 })
    const tidalStakeMat = new THREE.MeshStandardMaterial({ color: 0xc9a46a, roughness: 0.9, metalness: 0 })
    const cageMat = new THREE.MeshStandardMaterial({ color: 0x2d535b, roughness: 0.6, metalness: 0.28 })
    const cageDiscMat = new THREE.MeshStandardMaterial({
      color: 0x1b3b42,
      roughness: 0.85,
      metalness: 0.15,
      transparent: true,
      opacity: 0.82,
    })
    const deckMat = new THREE.MeshStandardMaterial({ color: 0xdbe6e8, roughness: 0.55, metalness: 0.16 })
    const hullMat = new THREE.MeshStandardMaterial({ color: 0x24444f, roughness: 0.72, metalness: 0.26 })
    const cabinMat = new THREE.MeshStandardMaterial({ color: 0xeef4f4, roughness: 0.6, metalness: 0.08 })
    const accentMat = new THREE.MeshStandardMaterial({
      color: 0xff8b2a,
      roughness: 0.5,
      metalness: 0.05,
      emissive: 0x8a3400,
      emissiveIntensity: 0.55,
    })
    const legMat = new THREE.MeshStandardMaterial({ color: 0x3d5860, roughness: 0.55, metalness: 0.32 })
    const helipadMat = new THREE.MeshStandardMaterial({ color: 0xf3f6f5, roughness: 0.7, metalness: 0.04 })
    this.beaconMat = new THREE.MeshBasicMaterial({
      color: 0xffb347,
      transparent: true,
      opacity: 0.85,
      depthWrite: false,
    })
    this.haloTexture = makeHaloTexture()
    this.haloMat = new THREE.MeshBasicMaterial({
      map: this.haloTexture,
      color: 0xff9a45,
      transparent: true,
      opacity: 0.26,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      fog: false,
    })

    for (const m of [
      raftDeckMat, floatMat, poleMat, kelpMat, tidalMat, tidalStakeMat, cageMat, cageDiscMat,
      deckMat, hullMat, cabinMat, accentMat, legMat, helipadMat, this.beaconMat, this.haloMat,
    ]) {
      this.materials.push(m)
    }

    // ---- 几何（单位体，实例矩阵里缩放）----
    const boxGeo = new THREE.BoxGeometry(1, 1, 1)
    const cylinderGeo = new THREE.CylinderGeometry(1, 1, 1, 6)
    const sphereGeo = new THREE.SphereGeometry(1, 8, 6)
    const torusGeo = new THREE.TorusGeometry(1, 0.04, 4, 24).rotateX(-Math.PI / 2)
    const discGeo = new THREE.CircleGeometry(1, 20).rotateX(-Math.PI / 2)
    const haloGeo = new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2)
    this.geometries.push(boxGeo, cylinderGeo, sphereGeo, torusGeo, discGeo, haloGeo)

    // ---- 合批 ----
    this._addInstanced(boxGeo, raftDeckMat, raftDecks, 'aq-raft-decks')
    this._addInstanced(boxGeo, floatMat, raftFloats, 'aq-raft-floats')
    this._addInstanced(cylinderGeo, poleMat, raftPoles, 'aq-poles')
    this._addInstanced(boxGeo, kelpMat, kelpStrips, 'aq-kelp')
    this._addInstanced(boxGeo, floatMat, kelpFloats, 'aq-kelp-floats')
    this._addInstanced(boxGeo, tidalMat, tidalStrips, 'aq-tidal')
    this._addInstanced(cylinderGeo, tidalStakeMat, tidalStakes, 'aq-tidal-stakes')
    this._addInstanced(torusGeo, cageMat, cageRings, 'aq-cage-rings')
    this._addInstanced(discGeo, cageDiscMat, cageDiscs, 'aq-cage-discs')
    this._addInstanced(boxGeo, deckMat, platformDecks, 'aq-platform-decks')
    this._addInstanced(boxGeo, hullMat, platformHulls, 'aq-platform-hulls')
    this._addInstanced(boxGeo, cabinMat, platformCabins, 'aq-platform-cabins')
    this._addInstanced(boxGeo, accentMat, platformAccents, 'aq-platform-accents')
    this._addInstanced(cylinderGeo, legMat, platformLegs, 'aq-platform-legs')
    this._addInstanced(cylinderGeo, helipadMat, platformHelipads, 'aq-platform-helipads')
    this._addInstanced(sphereGeo, this.beaconMat, platformBeacons, 'aq-platform-beacons')
    const haloMesh = this._addInstanced(haloGeo, this.haloMat, platformHalos, 'aq-platform-halos')
    if (haloMesh) haloMesh.renderOrder = 3
  }

  /** 定海湾：11 台桁架平台 + 周边环形网箱 */
  _buildPlatforms(zone, rot, toWorld, rng, out, isWater, matrix) {
    const rows = zone.platformRows || 2
    const cols = zone.platformCols || 6
    const gapX = zone.gapX || 1600
    const gapZ = zone.gapZ || 2000
    const L = zone.platformLength || 760
    const W = zone.platformWidth || 330
    const count = zone.platformCount || rows * cols
    const slots = rows * cols
    let placed = 0

    // 网格里遇到岛礁/岸线就跳过，并在后续空位补足真实投放台数
    for (let i = 0; i < slots && placed < count; i += 1) {
      const r = Math.floor(i / cols)
      const col = i % cols
      const lx = (col - (cols - 1) / 2) * gapX
      const lz = (r - (rows - 1) / 2) * gapZ
      const { x, z } = toWorld(lx, lz)
      if (!isWater(x, z)) continue
      placed += 1
      const yaw = rot + (rng() - 0.5) * 0.02

      // 主体：上甲板 + 深色下船体
      out.platformDecks.push(matrix(x, PLATFORM_DECK_Y, z, L, 22, W, yaw))
      out.platformHulls.push(matrix(x, PLATFORM_DECK_Y - 62, z, L * 0.82, 44, W * 0.78, yaw))
      // 生活楼靠一端，直升机坪靠另一端
      const cabin = toWorld(lx + L * 0.27, lz)
      out.platformCabins.push(matrix(cabin.x, PLATFORM_DECK_Y + 32, cabin.z, L * 0.24, 42, W * 0.58, yaw))
      const helipad = toWorld(lx - L * 0.27, lz)
      out.platformHelipads.push(matrix(helipad.x, PLATFORM_DECK_Y + 12, helipad.z, 58, 2.4, 58, 0))
      // 甲板边缘橘色识别带
      out.platformAccents.push(matrix(x, PLATFORM_DECK_Y + 12, z, L * 1.02, 3.5, W * 1.02, yaw))
      // 四角桩腿
      for (const sx of [-1, 1]) {
        for (const sz of [-1, 1]) {
          const p = toWorld(lx + sx * L * 0.33, lz + sz * W * 0.33)
          out.platformLegs.push(
            matrix(p.x, PLATFORM_DECK_Y - PLATFORM_LEG_HEIGHT / 2 + 20, p.z, 6, PLATFORM_LEG_HEIGHT, 6, 0),
          )
        }
      }
      // 顶部航空障碍灯 + 海面光晕
      out.platformBeacons.push(matrix(x, PLATFORM_DECK_Y + 78, z, 12, 12, 12, 0))
      out.platformHalos.push(matrix(x, SURFACE_Y - 2, z, L * 3.1, 1, W * 4.2, yaw))
    }

    // 平台周边环形网箱
    const cageCount = zone.cageCount || 0
    const spreadX = zone.cageSpreadX || 5000
    const spreadZ = zone.cageSpreadZ || 3600
    const radius = zone.cageRadius || 190
    for (let i = 0; i < cageCount; i += 1) {
      const lx = (rng() - 0.5) * spreadX
      const lz = (rng() - 0.5) * spreadZ
      const { x, z } = toWorld(lx, lz)
      if (!isWater(x, z)) continue
      const rr = radius * (0.82 + rng() * 0.36)
      out.cageRings.push(matrix(x, SURFACE_Y, z, rr, rr, rr, rng() * Math.PI))
      out.cageDiscs.push(matrix(x, SURFACE_Y - 1.5, z, rr, 1, rr, 0))
    }
  }

  _addInstanced(geometry, material, matrices, name) {
    if (!matrices.length) return null
    const mesh = new THREE.InstancedMesh(geometry, material, matrices.length)
    mesh.name = name
    for (let i = 0; i < matrices.length; i += 1) mesh.setMatrixAt(i, matrices[i])
    mesh.instanceMatrix.needsUpdate = true
    mesh.frustumCulled = false
    mesh.castShadow = false
    mesh.receiveShadow = false
    this.group.add(mesh)
    this.meshes.push(mesh)
    return mesh
  }

  /** 每帧：平台光晕与航空灯缓慢呼吸 */
  update(time) {
    if (this.haloMat) this.haloMat.opacity = 0.22 + 0.08 * Math.sin(time * 0.85)
    if (this.beaconMat) this.beaconMat.opacity = 0.66 + 0.28 * Math.sin(time * 2.1)
  }

  dispose() {
    for (const mesh of this.meshes) {
      this.group.remove(mesh)
      mesh.dispose()
    }
    for (const geo of this.geometries) geo.dispose()
    for (const mat of this.materials) {
      mat.map?.dispose()
      mat.dispose()
    }
    this.geometries = []
    this.materials = []
    this.meshes = []
    this.haloMat = null
    this.beaconMat = null
    this.haloTexture = null
    this.scene.remove(this.group)
  }
}