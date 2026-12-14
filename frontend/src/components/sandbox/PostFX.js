/**
 * 后期处理管线：HDR UnrealBloom + MSAA 前向合成
 *
 * 参考 three.js 官方示例 webgl_postprocessing_unreal_bloom 的管线结构：
 *   RenderPass → UnrealBloomPass → OutputPass
 * 其中 OutputPass 是必须的：renderer 渲染到 RenderTarget 时不做色调映射，
 * 由 OutputPass 在最后统一做 ACES + sRGB 转换，否则画面会发灰/过曝。
 *
 * 泛光在沙盘里的作用 —— 让"发光语义"真正成立：
 *   - 阳光海面碎钻（>1 的镜面高光先晕开再压缩，才有波光粼粼）
 *   - 船体航行灯 / 事件光柱 / 目标浮标脉冲（辉光让远距目标一眼可辨）
 * 这是从"能看"到"高级"的关键一步。
 */

import * as THREE from 'three'
import { EffectComposer } from 'three/examples/jsm/postprocessing/EffectComposer.js'
import { RenderPass } from 'three/examples/jsm/postprocessing/RenderPass.js'
import { UnrealBloomPass } from 'three/examples/jsm/postprocessing/UnrealBloomPass.js'
import { OutputPass } from 'three/examples/jsm/postprocessing/OutputPass.js'

export class PostFX {
  /**
   * @param {THREE.WebGLRenderer} renderer
   * @param {THREE.Scene} scene
   * @param {THREE.Camera} camera
   * @param {Object} [options]
   * @param {number} [options.samples] MSAA 采样数（0 = 关；弱机 2 / 强机 4）
   * @param {boolean} [options.bloom] 是否加入泛光 pass
   */
  constructor(renderer, scene, camera, { samples = 4, bloom = true } = {}) {
    const size = renderer.getDrawingBufferSize(new THREE.Vector2())

    // HalfFloat RT 承载 HDR 亮度（泛光阈值以上的值不能被 8bit 截断）；
    // composer 会绕过 canvas 的 antialias 参数，抗锯齿必须在这里显式开
    const rtOptions = { type: THREE.HalfFloatType }
    if (samples > 0) rtOptions.samples = samples
    const rt = new THREE.WebGLRenderTarget(
      Math.max(2, size.x),
      Math.max(2, size.y),
      rtOptions,
    )

    this.composer = new EffectComposer(renderer, rt)
    this.composer.addPass(new RenderPass(scene, camera))

    // (resolution, strength, radius, threshold)
    // 阈值 0.85：只让真正的高光参与泛光（阳光/碎钻/灯光），避免整幅画面发糊
    this.bloom = new UnrealBloomPass(
      new THREE.Vector2(Math.max(2, size.x), Math.max(2, size.y)),
      0.55,
      0.5,
      0.85,
    )
    this.bloom.enabled = bloom
    this.composer.addPass(this.bloom)
    this.composer.addPass(new OutputPass())
  }

  setSize(width, height) {
    this.composer.setSize(width, height)
  }

  setPixelRatio(ratio) {
    this.composer.setPixelRatio(ratio)
  }

  render() {
    this.composer.render()
  }

  dispose() {
    for (const pass of this.composer.passes) pass.dispose?.()
    this.composer.renderTarget1?.dispose()
    this.composer.renderTarget2?.dispose()
  }
}