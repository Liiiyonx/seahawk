/**
 * PhysicsTwin —— 沙盘物理数字孪生核心
 *
 * 灵感来源：华南理工 WilhasonOceanMaster 的"物理数字孪生 + Sim2Real"思路，
 * 把沙盘从"波浪上的动画摆动"升级为"波浪上的动力学响应"：
 *
 *   1. seaWaveSlope()   波面坡度解析场（海面着色器同相位的解析梯度）
 *   2. seaCurrent()     海流场（大尺度缓变涡旋流场，驱动垃圾平流输运）
 *   3. HullDynamics     无人船三自由度姿态动力学（横摇/纵摇二阶响应，
 *                       升沉仍由 VesselManager 骑波面）
 *
 * 物理口径（诚实边界）：固有频率/阻尼比来自 parameters/usv-hydrodynamics.json
 * 的估算值，用于视觉级仿真与专利实施例，不代表实船标定值。
 * 波幅为百公里场景可读性放大过（见 TerrainLayer.SEA_WAVE），
 * 姿态取"视觉等效"增益：物理定性正确（响应与波面同相、有相位滞后与阻尼），
 * 数值经缩放。
 */

import { SEA_WAVE } from './TerrainLayer.js'

// ---------------------------------------------------------------- 波面坡度解析场

/**
 * 波面坡度（dh/dx, dh/dz）：对 SEA_WAVE 正弦叠加直接求导
 *   h = Σ sin(x·fx + z·fz + t·speed)·amp  →  ∂h/∂x = Σ cos(...)·fx·amp
 * 与海面顶点着色器严格同相，船体姿态才贴合波面。
 */
export function seaWaveSlope(x, z, time) {
  let gx = 0
  let gz = 0
  for (const w of SEA_WAVE.waves) {
    const c = Math.cos(x * w.fx + z * w.fz + time * w.t) * w.amp
    gx += c * w.fx
    gz += c * w.fz
  }
  return { gx, gz }
}

// ---------------------------------------------------------------- 海流场

/**
 * 海流场：两组大尺度缓变涡旋叠加（空间尺度 ~30 km、时间周期 ~20-30 min），
 * 幅值取场景单位/秒的视觉等效值（与波幅同样的缩放约定）。
 * 流是低频输运、波是高频起伏 —— 物理上分层，视觉上垃圾"同片海不同漂向"。
 */
const CURRENT_EDDIES = [
  { cx: -42000, cz: 31000, r: 26000, omega: 0.0042, vmax: 35 },
  { cx: 38000, cz: -18000, r: 31000, omega: -0.0031, vmax: 26 },
]

export function seaCurrent(x, z, time) {
  let u = 0
  let v = 0
  for (const e of CURRENT_EDDIES) {
    const dx = x - e.cx
    const dz = z - e.cz
    const d2 = dx * dx + dz * dz
    const fall = Math.exp(-d2 / (e.r * e.r)) // 高斯衰减：涡旋只影响自身范围内
    const phase = time * e.omega
    const cs = Math.cos(phase)
    const sn = Math.sin(phase)
    // 切向流（绕涡心旋转）+ 微弱径向分量
    u += (e.vmax * fall * (-dz * sn + dx * cs * 0.25)) / e.r
    v += (e.vmax * fall * (dx * sn + dz * cs * 0.25)) / e.r
  }
  return { u, v }
}

// ---------------------------------------------------------------- 船体动力学

/** 双浮筒 USV 默认动力学参数（估算值，与 parameters/usv-hydrodynamics.json 同源） */
export const HULL_DEFAULTS = {
  // 横摇：宽双浮筒 → 初稳性高、周期短（约 3.8 s），阻尼中等
  rollOmega: 1.65,
  rollZeta: 0.18,
  // 纵摇：船长 4.6 m → 纵摇周期约 5.5 s，阻尼偏高（瘦长浮体）
  pitchOmega: 1.15,
  pitchZeta: 0.24,
  // 跟坡度权重：船随波面倾斜但不完全贴合（<1）
  slopeCoupling: 0.55,
  // 视觉等效增益：百公里尺度波面坡度极缓（~0.3°），放大到可读姿态
  slopeGain: 8,
  // 航速纵倾：航行时船首微抬（动升力效应的视觉等效）
  speedTrim: 0.0035,
  // 作业扰动幅度（机械臂摆动反作用力矩，collecting 时叠加）
  workRollAmp: 0.028,
  workPitchAmp: 0.018,
}

/**
 * 无人船三自由度姿态动力学（升沉由外部骑波面，本类算 roll/pitch）。
 * 二阶弹簧-阻尼系统：θ'' = ωn²(θ_target − θ) − 2ζωn·θ' + M_disturb
 * 半隐式欧拉积分，dt 上限保护（防卡顿大步长爆姿态）。
 */
export class HullDynamics {
  constructor(params = {}) {
    this.p = { ...HULL_DEFAULTS, ...params }
    this.roll = 0
    this.rollRate = 0
    this.pitch = 0
    this.pitchRate = 0
  }

  /**
   * @param {number} dt 帧间隔（s）
   * @param {number} time 全局时间（s）
   * @param {object} input { slopeGx, slopeGz, heading, speed, working }
   * @returns {{roll: number, pitch: number}}
   */
  step(dt, time, { slopeGx = 0, slopeGz = 0, heading = 0, speed = 0, working = false } = {}) {
    const p = this.p
    const h = Math.min(Math.max(dt, 0.001), 0.05)

    // 波面坡度投影到船体轴向：顺船首分量 → 纵摇；横向分量 → 横摇
    const fwdX = Math.sin(heading)
    const fwdZ = Math.cos(heading)
    const slopeAlong = slopeGx * fwdX + slopeGz * fwdZ
    const slopeAcross = slopeGx * fwdZ - slopeGz * fwdX

    // 目标姿态 = 跟坡度 + 航速纵倾 + 作业扰动
    const workPhase = time * 1.5 // 与 VesselManager 机械臂摆动频率同相（wsp=1.5）
    const rollTarget =
      Math.atan(slopeAcross * p.slopeGain) * p.slopeCoupling +
      (working ? Math.sin(workPhase * 1.35) * p.workRollAmp : 0)
    const pitchTarget =
      Math.atan(slopeAlong * p.slopeGain) * p.slopeCoupling +
      speed * p.speedTrim +
      (working ? Math.sin(workPhase * 1.1 + 1.7) * p.workPitchAmp : 0)

    // 二阶弹簧-阻尼积分（半隐式欧拉）
    const rollAcc = p.rollOmega * p.rollOmega * (rollTarget - this.roll) - 2 * p.rollZeta * p.rollOmega * this.rollRate
    this.rollRate += rollAcc * h
    this.roll += this.rollRate * h

    const pitchAcc = p.pitchOmega * p.pitchOmega * (pitchTarget - this.pitch) - 2 * p.pitchZeta * p.pitchOmega * this.pitchRate
    this.pitchRate += pitchAcc * h
    this.pitch += this.pitchRate * h

    return { roll: this.roll, pitch: this.pitch }
  }
}
