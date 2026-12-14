<template>
  <div class="vcompare">
    <div class="vcompare__head">
      <h2 class="vcompare__title">双通道对照</h2>
      <p class="vcompare__sub">
        平台在线 OpenCV 检测与离线预计算的 YOLO-World 基准样例各自在什么条件下有效。
        <b>这是离线定性对照，不是两组在线服务的精度对决。</b>
      </p>

      <section class="vcompare__live" aria-labelledby="live-detect-title">
        <header class="vcompare__live-head">
          <div>
            <h3 id="live-detect-title">真实 ONNX 图片检测</h3>
            <p>
              上传的图片经鉴权代理进入独立推理服务；检测框坐标来自真实模型输出。
              当前公开微调模型原生类别为 <code>litter</code>，平台只按受控规则映射为
              <code>other</code>，每次映射都要求人工复核。
            </p>
          </div>
          <span class="vcompare__mode">ONNX · CPU/加速后端</span>
        </header>

        <p v-if="!canRunLive" class="vcompare__readonly">
          当前账号为只读权限。在线检测要求操作员或管理员身份，离线定性对照仍可查看。
        </p>

        <template v-else>
          <div class="vcompare__live-actions">
            <label class="vcompare__upload">
              <Upload :size="15" aria-hidden="true" />
              <span>{{ liveFile ? '更换图片' : '选择 JPEG / PNG / WebP' }}</span>
              <input
                ref="liveInput"
                type="file"
                accept="image/jpeg,image/png,image/webp"
                @change="onLiveFileChange"
              />
            </label>
            <button
              class="btn btn--primary"
              :disabled="!liveFile || liveLoading"
              @click="runLiveDetect"
            >
              <ScanLine :size="15" aria-hidden="true" />
              {{ liveLoading ? '真实推理中…' : '开始检测' }}
            </button>
            <span v-if="liveFile" class="vcompare__file-meta">
              {{ liveFile.name }} · {{ formatBytes(liveFile.size) }}
            </span>
          </div>

          <p v-if="liveError" class="vcompare__error">{{ liveError }}</p>

          <div v-if="livePreviewUrl" class="vcompare__live-result">
            <div class="vcompare__live-stage">
              <canvas ref="liveCanvas" class="vcompare__live-canvas"></canvas>
            </div>
            <div class="vcompare__live-panel">
              <div v-if="liveState === 'unavailable'" class="vcompare__live-empty">
                <ImageOff :size="22" aria-hidden="true" />
                <strong>真实模型不可用</strong>
                <span>服务不会用伪框掩盖模型缺失，请检查独立推理服务健康状态。</span>
              </div>
              <template v-else-if="liveResult">
                <div v-if="liveSimulated" class="vcompare__stub">
                  <strong>SIMULATED</strong>
                  <span>当前结果是显式调试输出，不是真实检测，不得用于效果或精度陈述。</span>
                </div>
                <dl class="vcompare__live-stats">
                  <div><dt>运行模式</dt><dd>{{ liveResult.mode || 'unknown' }}</dd></div>
                  <div><dt>检出数量</dt><dd>{{ liveResult.detections?.length || 0 }}</dd></div>
                  <div><dt>推理耗时</dt><dd>{{ formatElapsed(liveResult.elapsed_ms) }}</dd></div>
                  <div><dt>执行后端</dt><dd>{{ liveResult.backend || '—' }}</dd></div>
                  <div><dt>模型版本</dt><dd>{{ liveResult.model_version || '—' }}</dd></div>
                  <div><dt>原生类别</dt><dd>{{ liveNativeClasses || '—' }}</dd></div>
                </dl>
                <div class="vcompare__hash">
                  <span>模型 SHA-256</span>
                  <code>{{ liveResult.sha256 || '未提供' }}</code>
                </div>
                <p v-if="liveReviewRequired" class="vcompare__review-note">
                  <b>人工复核门禁：</b>
                  <code>litter → other</code> 是审核映射，不代表现场识别精度；
                  批准后仍需通过统一派单门禁。
                </p>
                <p v-else-if="liveResult && !liveSimulated" class="vcompare__live-note">
                  本次没有检出目标。空结果只代表该图在当前置信度与模型版本下的输出。
                </p>
              </template>
              <div v-else class="vcompare__live-empty">
                <span>图片已载入，尚未执行真实推理。</span>
              </div>
            </div>
          </div>
        </template>
      </section>

      <div class="vcompare__samples">
        <span>公开素材离线样例</span>
        <div class="vcompare__sample-buttons">
          <button
            v-for="sample in VISION_SAMPLES"
            :key="sample.id"
            type="button"
            :class="{ 'vcompare__sample--active': activeSampleId === sample.id }"
            @click="loadSample(sample)"
          >
            {{ sample.category }}
          </button>
        </div>
      </div>
      <p v-if="sampleError" class="vcompare__error">{{ sampleError }}</p>
    </div>

    <div class="panel vcompare__body">
      <div class="vcompare__body-inner">
        <div v-if="loadError" class="empty text-danger">{{ loadError }}</div>
        <div v-else-if="!activeSampleId" class="empty">请先在上方选择一个实测样例</div>
        <div v-else-if="!compareEntry" class="empty">该样例暂无对照数据</div>
        <template v-else>
          <p class="vcompare__lead">
            两条通道回答的是<b>不同的问题</b>：左列靠<b>帧间差异</b>（固定机位 + 连续帧），
            右列靠<b>语义</b>（单帧零样本）。两者的置信度<b>尺度不同，不可横向比较</b>。
          </p>

          <div class="vcompare__columns">
            <section v-for="col in compareColumns" :key="col.key" class="vcompare__column">
              <header class="vcompare__column-head">
                <strong>{{ col.label }}</strong>
                <span class="vcompare__column-engine">{{ col.engine }}</span>
              </header>
              <div class="vcompare__column-stage">
                <canvas :ref="(el) => setCompareCanvas(col.key, el)" class="vcompare__column-canvas"></canvas>
              </div>
              <dl class="vcompare__column-stats">
                <div><dt>本图检出</dt><dd>{{ col.count }} 条</dd></div>
                <div><dt>门限</dt><dd>{{ col.thresholdLabel }}</dd></div>
                <div><dt>单帧耗时</dt><dd>{{ col.latency }}</dd></div>
              </dl>
              <p v-if="col.count === 0" class="vcompare__column-note">
                0 条是<b>适用范围</b>问题，不是失效：该通道需要连续帧建立背景模型，
                单张照片没有背景可用。它在连续视频帧上正常工作（见下方"连续帧"一栏）。
              </p>
            </section>
          </div>

          <div class="vcompare__regime">
            <header class="vcompare__regime-head">
              <strong>连续帧（合成海面，{{ videoRegime?.frames }} 帧）</strong>
              <span class="vcompare__column-engine">程序化真值 · 口径 E1/E2 · 不得外推为真实海域</span>
            </header>
            <dl class="vcompare__regime-grid">
              <div>
                <dt>传统视觉</dt>
                <dd>
                  {{ videoRegime?.cv?.detections_total }} 条 /
                  {{ videoRegime?.cv?.frames_with_detection }} 帧有检出
                  <span v-if="videoRegime?.cv?.gt_hit_rate != null" class="text-dim">
                    · 合成真值命中 {{ videoRegime?.cv?.gt_targets_hit }}/{{ videoRegime?.cv?.gt_targets_total }}
                    （{{ (videoRegime.cv.gt_hit_rate * 100).toFixed(1) }}%）
                  </span>
                </dd>
              </div>
              <div>
                <dt>开放词汇</dt>
                <dd>
                  {{ videoRegime?.world?.detections_total }} 条 /
                  {{ videoRegime?.world?.frames_with_detection }} 帧有检出
                </dd>
              </div>
            </dl>
            <p class="vcompare__regime-note">
              合成帧是程序化绘制的纯色圆盘，缺少开放词汇模型赖以判别的外观纹理 ——
              这里的 0 条说明<b>这批合成真值不适合考察该通道</b>，
              不说明该通道无效；它的表现请看上方单张照片一栏。
            </p>
          </div>

          <ul class="vcompare__caveats">
            <li v-for="c in compareCaveats" :key="c">{{ c }}</li>
          </ul>
        </template>
      </div>
    </div>
  </div>
</template>

<script setup>
/**
 * 双通道对照页（定性）。
 *
 * ★ 为什么是独立一页、而不是塞进「智能助手」对话：
 *   助手页里检测结果是以"一条消息"的形态出现的，没有地方放
 *   "同一张图两条通道并排 + 各自适用条件 + 不可横向比较"这组说明。
 *   而这组说明恰恰是本页的全部价值 —— 只摆一列，读的人会把
 *   "不适用"读成"更差"（两列都各有 0 的一栏，见下方两个 regime）。
 *
 * ★ 这里刻意不发明任何数字：检出、门限、时延全部来自
 *   scripts/export_channel_compare.py 的实测产物
 *   （demo/vision-channel-compare.json）。改了检测器请重新导出。
 *
 * ★ 离线对照部分不接告警主链路，也不影响 detector.backend 的现网默认值。
 *   在线 ONNX 检测是独立的鉴权只读推理，必须如实展示 mode/simulated/hash，
 *   不能把离线样例、stub 输出或映射规则包装成现场精度。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ImageOff, ScanLine, Upload } from 'lucide-vue-next'
import { aiApi } from '@/api'
import {
  VISION_SAMPLES,
  visionAssetUrl,
} from '@/utils/visionSamples'
import { classLabel, classColor } from '@/utils/constants'
import { canWrite } from '@/utils/auth'

const route = useRoute()

const activeSampleId = ref('')
const preview = ref('')
const sampleError = ref('')
const loadError = ref('')
const compareData = ref(null)
const compareCanvases = {}
const canRunLive = canWrite()
const liveInput = ref(null)
const liveCanvas = ref(null)
const liveFile = ref(null)
const livePreviewUrl = ref('')
const liveLoading = ref(false)
const liveState = ref('idle')
const liveResult = ref(null)
const liveError = ref('')
let liveRequestSeq = 0

const LIVE_IMAGE_LIMIT = 10 * 1024 * 1024
const LIVE_IMAGE_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp'])

// 与助手页同一套配色/译名（cv 的输出是契约四类；world 的输出是提示词原文）
const VISION_CLASSES = {
  'plastic bottle': { label: '塑料瓶', color: '#007aff' },
  shoe: { label: '鞋类', color: '#5856d6' },
  'fishing net': { label: '渔网', color: '#ff3b30' },
  'fishing gear': { label: '渔具', color: '#ff3b30' },
  'polystyrene cup': { label: '聚苯乙烯杯', color: '#ff9500' },
  'foam cup': { label: '泡沫杯', color: '#ff9500' },
}

const compareEntry = computed(() => {
  const images = compareData.value?.regimes?.still_image?.images
  if (!Array.isArray(images) || !activeSampleId.value) return null
  return images.find((item) => item.sample_id === activeSampleId.value) || null
})

const videoRegime = computed(() => compareData.value?.regimes?.video_stream || null)

const compareCaveats = computed(() => compareData.value?.caveats || [])
const liveSimulated = computed(
  () =>
    liveResult.value?.simulated === true ||
    String(liveResult.value?.mode || '').toLowerCase() === 'stub',
)
const liveReviewRequired = computed(
  () =>
    liveResult.value?.review_required === true ||
    (liveResult.value?.detections || []).some((item) => item.review_required),
)
const liveNativeClasses = computed(() =>
  [...new Set((liveResult.value?.detections || []).map((item) => item.model_class).filter(Boolean))].join(
    ', ',
  ),
)

const compareColumns = computed(() => {
  const entry = compareEntry.value
  if (!entry) return []
  const channels = compareData.value?.channels || {}
  return ['cv', 'world'].map((key) => {
    const ch = channels[key] || {}
    const block = entry[key] || {}
    return {
      key,
      label: ch.label || key,
      engine: ch.engine || '',
      detections: Array.isArray(block.detections) ? block.detections : [],
      count: block.count ?? 0,
      thresholdLabel:
        key === 'cv'
          ? `时序 ${ch.min_confidence ?? '—'}`
          : `模型 ${block.conf ?? ch.min_confidence ?? '—'}`,
      latency:
        block.latency_ms != null ? `${Number(block.latency_ms).toFixed(1)} ms` : '—',
    }
  })
})

function displayClassLabel(value) {
  return VISION_CLASSES[value]?.label || classLabel(value)
}

function displayClassColor(value) {
  return VISION_CLASSES[value]?.color || classColor(value)
}

function formatBytes(value) {
  const bytes = Number(value) || 0
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`
}

function formatElapsed(value) {
  const elapsed = Number(value)
  return Number.isFinite(elapsed) ? `${elapsed.toFixed(2)} ms` : '—'
}

async function onLiveFileChange(event) {
  const file = event.target?.files?.[0]
  if (event.target) event.target.value = ''
  if (!file) return
  liveRequestSeq += 1
  liveLoading.value = false
  liveResult.value = null
  liveState.value = 'idle'
  liveError.value = ''

  if (!LIVE_IMAGE_TYPES.has(file.type)) {
    liveFile.value = null
    if (livePreviewUrl.value) URL.revokeObjectURL(livePreviewUrl.value)
    livePreviewUrl.value = ''
    liveError.value = '仅支持 JPEG、PNG 或 WebP 图片'
    return
  }
  if (file.size > LIVE_IMAGE_LIMIT) {
    liveFile.value = null
    if (livePreviewUrl.value) URL.revokeObjectURL(livePreviewUrl.value)
    livePreviewUrl.value = ''
    liveError.value = '图片不能超过 10 MiB'
    return
  }

  liveFile.value = file
  if (livePreviewUrl.value) URL.revokeObjectURL(livePreviewUrl.value)
  livePreviewUrl.value = URL.createObjectURL(file)
  await nextTick()
  drawLiveCanvas([])
}

async function runLiveDetect() {
  if (!liveFile.value || liveLoading.value) return
  const seq = ++liveRequestSeq
  liveLoading.value = true
  liveError.value = ''
  liveResult.value = null
  liveState.value = 'loading'
  try {
    const result = await aiApi.detectImage(liveFile.value)
    if (seq !== liveRequestSeq) return
    liveResult.value = result
    liveState.value = result?.mode === 'unavailable' ? 'unavailable' : 'done'
    await nextTick()
    drawLiveCanvas(result?.detections || [])
  } catch (err) {
    if (seq !== liveRequestSeq) return
    liveResult.value = null
    liveState.value =
      err.status === 503 ||
      err.data?.mode === 'unavailable' ||
      err.code === 5001 ||
      err.code === 5002
        ? 'unavailable'
        : 'idle'
    liveError.value = err.message || '在线检测失败'
  } finally {
    if (seq === liveRequestSeq) liveLoading.value = false
  }
}

/** 在线检测框来自 ONNX 服务；坐标是上传图片的原始像素。 */
function drawLiveCanvas(detections) {
  const canvasEl = liveCanvas.value
  const src = livePreviewUrl.value
  if (!canvasEl || !src) return
  const img = new Image()
  img.onload = () => {
    canvasEl.width = img.naturalWidth
    canvasEl.height = img.naturalHeight
    const ctx = canvasEl.getContext('2d')
    ctx.drawImage(img, 0, 0)
    const scale = Math.max(1, Math.min(3, img.naturalWidth / 1200))
    for (const detection of detections || []) {
      const bbox = detection.bbox
      if (!Array.isArray(bbox) || bbox.length !== 4) continue
      const [x1, y1, x2, y2] = bbox
      const className = detection.main_class || detection.class
      const color = classColor(className)
      ctx.strokeStyle = color
      ctx.lineWidth = 3 * scale
      ctx.strokeRect(x1, y1, x2 - x1, y2 - y1)
      const confidence = Number(detection.confidence)
      const native = detection.model_class ? ` ← ${detection.model_class}` : ''
      const review = detection.review_required ? ' · 待复核' : ''
      const label = `${classLabel(className)}${native} ${(confidence * 100).toFixed(1)}%${review}`
      ctx.font = `${Math.round(13 * scale)}px sans-serif`
      const labelHeight = Math.round(23 * scale)
      const labelWidth = ctx.measureText(label).width + 10 * scale
      const labelY = Math.max(0, y1 - labelHeight)
      ctx.fillStyle = color
      ctx.fillRect(x1, labelY, labelWidth, labelHeight)
      ctx.fillStyle = '#fff'
      ctx.fillText(label, x1 + 5 * scale, labelY + labelHeight - 7 * scale)
    }
  }
  img.onerror = () => {
    liveError.value = '图片预览加载失败'
  }
  img.src = src
}

/** 对照页只需要图：检出来自实测产物，不再去请求检测服务 */
function loadSample(sample) {
  sampleError.value = ''
  activeSampleId.value = sample.id
  preview.value = visionAssetUrl(sample.image)
}

async function ensureCompareData() {
  try {
    const res = await fetch(visionAssetUrl('demo/vision-channel-compare.json'), {
      cache: 'no-store',
    })
    if (!res.ok) throw new Error(`对照数据加载失败（HTTP ${res.status}）`)
    compareData.value = await res.json()
  } catch (err) {
    loadError.value = err.message || '对照数据加载失败'
  }
}

function setCompareCanvas(key, el) {
  compareCanvases[key] = el
  if (el) void drawCompareColumn(key)
}

/** 把指定通道的检测框画到对照列的画布上 */
function drawCompareColumn(key) {
  const col = compareColumns.value.find((item) => item.key === key)
  const el = compareCanvases[key]
  if (!col || !el || !preview.value) return
  drawDetections(el, preview.value, col.detections)
}

/** 把一张图 + 一组检测框画到指定画布 */
function drawDetections(canvasEl, src, detections) {
  if (!canvasEl || !src) return
  const img = new Image()
  img.onload = () => {
    canvasEl.width = img.naturalWidth
    canvasEl.height = img.naturalHeight
    const ctx = canvasEl.getContext('2d')
    ctx.drawImage(img, 0, 0)
    const scale = Math.max(1, Math.min(3, img.naturalWidth / 1200))
    for (const d of detections || []) {
      const [x1, y1, x2, y2] = d.bbox
      const color = displayClassColor(d.class)
      ctx.strokeStyle = color
      ctx.lineWidth = 2 * scale
      ctx.strokeRect(x1, y1, x2 - x1, y2 - y1)
      ctx.fillStyle = color
      ctx.font = `${Math.round(13 * scale)}px sans-serif`
      const label = `${displayClassLabel(d.class)} ${(d.confidence * 100).toFixed(1)}%`
      const tw = ctx.measureText(label).width
      const labelHeight = Math.round(22 * scale)
      ctx.fillRect(x1, Math.max(0, y1 - labelHeight), tw + 8 * scale, labelHeight)
      ctx.fillStyle = '#fff'
      ctx.fillText(label, x1 + 4 * scale, Math.max(labelHeight - 6 * scale, y1 - 6 * scale))
    }
  }
  img.onerror = () => {
    sampleError.value = '样例图加载失败'
  }
  img.src = src
}

onMounted(() => {
  void ensureCompareData()
  const sampleId = typeof route.query.sample === 'string' ? route.query.sample : ''
  const sample = VISION_SAMPLES.find((item) => item.id === sampleId)
  if (sample) loadSample(sample)
})

onBeforeUnmount(() => {
  liveRequestSeq += 1
  if (livePreviewUrl.value) URL.revokeObjectURL(livePreviewUrl.value)
  livePreviewUrl.value = ''
})

// 样例切换后重画两列
watch([compareEntry, preview], () => {
  for (const key of ['cv', 'world']) void drawCompareColumn(key)
})

// ?sample= 直达变化（同一路由内再点另一张样本图，组件不会重新挂载）。
// 与 ChatView 同一个坑：只在 onMounted 里读 query，第二次换样例就不会生效。
watch(
  () => route.query.sample,
  (sampleId) => {
    if (typeof sampleId !== 'string' || !sampleId || sampleId === activeSampleId.value) return
    const sample = VISION_SAMPLES.find((item) => item.id === sampleId)
    if (sample) loadSample(sample)
  },
)
</script>

<style scoped>
.vcompare {
  display: flex;
  flex-direction: column;
  gap: 14px;
  height: 100%;
  min-height: 0;
}

.vcompare__head {
  flex-shrink: 0;
}

.vcompare__title {
  font-size: 18px;
  font-weight: 600;
  color: var(--text-main);
}

.vcompare__sub {
  margin-top: 4px;
  font-size: 13px;
  color: var(--text-sub);
  line-height: 1.6;
}

.vcompare__sub b {
  color: var(--text-main);
}

.vcompare__live {
  margin-top: 12px;
  padding: 12px;
  border: 1px solid var(--panel-border);
  border-radius: 8px;
  background: var(--bg-panel-2);
}

.vcompare__live-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.vcompare__live-head h3 {
  margin: 0;
  color: var(--text-main);
  font-size: 13.5px;
  font-weight: 600;
}

.vcompare__live-head p {
  max-width: 820px;
  margin: 4px 0 0;
  color: var(--text-sub);
  font-size: 11.5px;
  line-height: 1.65;
}

.vcompare__live-head code,
.vcompare__review-note code {
  color: var(--c-primary);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.vcompare__mode {
  flex-shrink: 0;
  padding: 3px 7px;
  border: 1px solid rgba(24, 169, 153, 0.35);
  border-radius: 10px;
  color: var(--c-primary);
  font-size: 10.5px;
  white-space: nowrap;
}

.vcompare__readonly {
  margin: 9px 0 0;
  padding: 7px 9px;
  border-left: 2px solid var(--c-warn);
  background: rgba(255, 149, 0, 0.08);
  color: var(--text-sub);
  font-size: 11.5px;
  line-height: 1.6;
}

.vcompare__live-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}

.vcompare__upload {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 34px;
  box-sizing: border-box;
  padding: 0 11px;
  border: 1px solid var(--panel-border);
  border-radius: 6px;
  background: var(--bg-panel);
  color: var(--text-main);
  font-size: 12px;
  cursor: pointer;
}

.vcompare__upload:hover {
  border-color: var(--c-primary);
  color: var(--c-primary);
}

.vcompare__upload input {
  display: none;
}

.vcompare__live-actions .btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 34px;
}

.vcompare__file-meta {
  max-width: 360px;
  overflow: hidden;
  color: var(--text-dim);
  font-size: 10.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.vcompare__live-result {
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(250px, 0.65fr);
  gap: 12px;
  margin-top: 10px;
}

.vcompare__live-stage {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 220px;
  max-height: 440px;
  overflow: hidden;
  padding: 8px;
  border: 1px solid var(--separator);
  border-radius: 7px;
  background: #11161d;
}

.vcompare__live-canvas {
  display: block;
  max-width: 100%;
  max-height: 420px;
}

.vcompare__live-panel {
  min-width: 0;
}

.vcompare__live-empty {
  display: flex;
  min-height: 160px;
  box-sizing: border-box;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 7px;
  padding: 18px 12px;
  border: 1px dashed var(--separator);
  border-radius: 7px;
  color: var(--text-dim);
  font-size: 11.5px;
  line-height: 1.6;
  text-align: center;
}

.vcompare__live-empty strong {
  color: var(--text-sub);
  font-size: 12.5px;
}

.vcompare__stub {
  display: grid;
  gap: 4px;
  margin-bottom: 9px;
  padding: 8px 9px;
  border: 1px solid rgba(242, 86, 76, 0.55);
  border-radius: 6px;
  background: rgba(242, 86, 76, 0.12);
  color: var(--text-sub);
  font-size: 11px;
  line-height: 1.55;
}

.vcompare__stub strong {
  color: var(--c-danger);
  letter-spacing: 0.08em;
}

.vcompare__live-stats {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  margin: 0;
  border: 1px solid var(--separator);
  border-radius: 6px;
  overflow: hidden;
}

.vcompare__live-stats > div {
  min-width: 0;
  padding: 8px 9px;
  border-right: 1px solid var(--separator);
  border-bottom: 1px solid var(--separator);
}

.vcompare__live-stats > div:nth-child(2n) {
  border-right: 0;
}

.vcompare__live-stats > div:nth-last-child(-n + 2) {
  border-bottom: 0;
}

.vcompare__live-stats dt {
  color: var(--text-dim);
  font-size: 10px;
}

.vcompare__live-stats dd {
  margin: 3px 0 0;
  overflow: hidden;
  color: var(--text-main);
  font-size: 11.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.vcompare__hash {
  display: grid;
  gap: 4px;
  margin-top: 9px;
  color: var(--text-dim);
  font-size: 10.5px;
}

.vcompare__hash code {
  overflow-wrap: anywhere;
  color: var(--text-sub);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10px;
  line-height: 1.45;
}

.vcompare__review-note,
.vcompare__live-note {
  margin: 9px 0 0;
  padding: 8px 9px;
  border-left: 2px solid var(--c-warn);
  background: rgba(255, 149, 0, 0.08);
  color: var(--text-sub);
  font-size: 11px;
  line-height: 1.6;
}

.vcompare__live-note {
  border-left-color: var(--separator-strong, var(--text-dim));
  background: var(--bg-panel);
}

.vcompare__samples {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 10px;
}

.vcompare__samples > span {
  flex-shrink: 0;
  color: var(--text-dim);
  font-size: 11.5px;
}

.vcompare__sample-buttons {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.vcompare__sample-buttons button {
  min-height: 29px;
  padding: 4px 10px;
  border: 1px solid var(--panel-border);
  border-radius: 8px;
  background: var(--bg-panel);
  color: var(--text-sub);
  font-size: 11.5px;
  cursor: pointer;
}

.vcompare__sample-buttons button:hover {
  border-color: var(--c-primary-dim);
  color: var(--c-primary);
}

.vcompare__sample-buttons button.vcompare__sample--active {
  border-color: rgba(0, 122, 255, 0.3);
  background: var(--bg-active);
  color: var(--c-primary);
  font-weight: 600;
}

.vcompare__error {
  margin-top: 6px;
  color: var(--c-danger);
  font-size: 12px;
}

.vcompare__body {
  display: flex;
  flex-direction: column;
  min-height: 0;
  flex: 1;
}

.vcompare__body-inner {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 14px 16px;
}

.vcompare__lead {
  margin: 0 0 12px;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--bg-panel-2);
  color: var(--text-sub);
  font-size: 12px;
  line-height: 1.65;
}

.vcompare__lead b {
  color: var(--text-main);
}

.vcompare__columns {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.vcompare__column {
  display: flex;
  flex-direction: column;
  min-width: 0;
  border: 1px solid var(--panel-border);
  border-radius: 10px;
  overflow: hidden;
}

.vcompare__column-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 10px;
  border-bottom: 1px solid var(--separator);
  font-size: 12.5px;
  color: var(--text-main);
}

.vcompare__column-engine {
  color: var(--text-dim);
  font-size: 10.5px;
  text-align: right;
}

.vcompare__column-stage {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 180px;
  padding: 10px;
  background: var(--bg-panel-2);
}

.vcompare__column-canvas {
  max-width: 100%;
  max-height: 340px;
  border-radius: 8px;
}

.vcompare__column-stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  margin: 0;
  border-bottom: 1px solid var(--separator);
}

.vcompare__column-stats > div {
  padding: 7px 10px;
  border-right: 1px solid var(--separator);
}

.vcompare__column-stats > div:last-child {
  border-right: 0;
}

.vcompare__column-stats dt {
  color: var(--text-dim);
  font-size: 10.5px;
}

.vcompare__column-stats dd {
  margin: 2px 0 0;
  color: var(--text-main);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.vcompare__column-note {
  margin: 0;
  padding: 9px 10px;
  color: var(--text-sub);
  font-size: 11.5px;
  line-height: 1.6;
}

.vcompare__column-note b {
  color: var(--text-main);
}

.vcompare__regime {
  margin-top: 14px;
  border: 1px solid var(--panel-border);
  border-radius: 10px;
  overflow: hidden;
}

.vcompare__regime-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  padding: 8px 10px;
  border-bottom: 1px solid var(--separator);
  font-size: 12.5px;
  color: var(--text-main);
}

.vcompare__regime-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  margin: 0;
  border-bottom: 1px solid var(--separator);
}

.vcompare__regime-grid > div {
  padding: 7px 10px;
  border-right: 1px solid var(--separator);
}

.vcompare__regime-grid > div:last-child {
  border-right: 0;
}

.vcompare__regime-grid dt {
  color: var(--text-dim);
  font-size: 10.5px;
}

.vcompare__regime-grid dd {
  margin: 2px 0 0;
  color: var(--text-main);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.vcompare__regime-note {
  margin: 0;
  padding: 9px 10px;
  color: var(--text-sub);
  font-size: 11.5px;
  line-height: 1.6;
}

.vcompare__regime-note b {
  color: var(--text-main);
}

.vcompare__caveats {
  margin: 12px 0 0;
  padding: 10px 10px 10px 26px;
  border-radius: 8px;
  background: var(--bg-panel-2);
  color: var(--text-dim);
  font-size: 11.5px;
  line-height: 1.65;
}

@media (max-width: 900px) {
  .vcompare {
    height: auto;
    min-height: 100%;
  }

  .vcompare__columns {
    grid-template-columns: 1fr;
  }

  .vcompare__live-result {
    grid-template-columns: 1fr;
  }

  .vcompare__body {
    flex: none;
  }

  .vcompare__body-inner {
    padding: 12px 14px;
  }
}

@media (max-width: 520px) {
  .vcompare__live-head {
    flex-direction: column;
    gap: 6px;
  }

  .vcompare__live-actions {
    align-items: stretch;
    flex-direction: column;
  }

  .vcompare__upload,
  .vcompare__live-actions .btn {
    justify-content: center;
    width: 100%;
  }

  .vcompare__file-meta {
    max-width: 100%;
  }

  .vcompare__live-stats {
    grid-template-columns: 1fr;
  }

  .vcompare__live-stats > div,
  .vcompare__live-stats > div:nth-child(2n),
  .vcompare__live-stats > div:nth-last-child(-n + 2) {
    border-right: 0;
    border-bottom: 1px solid var(--separator);
  }

  .vcompare__live-stats > div:last-child {
    border-bottom: 0;
  }

  .vcompare__samples {
    align-items: flex-start;
    flex-direction: column;
    gap: 6px;
  }

  .vcompare__regime-grid {
    grid-template-columns: 1fr;
  }

  .vcompare__regime-grid > div,
  .vcompare__regime-grid > div:last-child {
    border-right: 0;
    border-bottom: 1px solid var(--separator);
  }

  .vcompare__regime-grid > div:last-child {
    border-bottom: 0;
  }

  .vcompare__column-stats {
    grid-template-columns: 1fr;
  }

  .vcompare__column-stats > div,
  .vcompare__column-stats > div:last-child {
    border-right: 0;
    border-bottom: 1px solid var(--separator);
  }

  .vcompare__column-stats > div:last-child {
    border-bottom: 0;
  }
}
</style>
