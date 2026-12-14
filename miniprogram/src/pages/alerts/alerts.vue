<template>
  <view class="alerts">
    <!-- 连接状态条 -->
    <view class="alerts__conn" :class="wsConnected ? 'alerts__conn--on' : 'alerts__conn--off'">
      <view class="alerts__conn-dot" />
      <text>{{ wsConnected ? '实时推送已连接' : '实时已断开 · 30 秒轮询兜底' }}</text>
    </view>

    <!-- 任务与机器人推送：保留最新一条，避免三类业务消息被静默丢弃 -->
    <view v-if="latestTask || latestRobot" class="card alerts__live">
      <view class="alerts__live-title">实时任务 / 机器人</view>
      <view v-if="latestTask" class="alerts__live-row">
        <text>工单 {{ latestTask.task_id }}</text>
        <text>{{ TASK_STATUS[latestTask.status] || latestTask.status || '状态未知' }} · {{ latestTask.robot_id || '未分配' }}</text>
      </view>
      <view v-if="latestRobot" class="alerts__live-row">
        <text>{{ latestRobot.robot_id }}</text>
        <text>{{ ROBOT_STATUS_LABEL[latestRobot.status] || latestRobot.status || '状态未知' }} · 电量 {{ batteryText(latestRobot.battery) }}</text>
      </view>
    </view>

    <!-- 告警流 -->
    <view v-if="events.length" class="alerts__list">
      <view v-for="(evt, i) in events" :key="evt.event_id" class="card alerts__item">
        <view class="alerts__head">
          <text class="alerts__class">{{ classLabel(evt.main_class) }}</text>
          <text class="alerts__time">{{ fmtRelative(evt.event_time) }}</text>
        </view>
        <view class="alerts__meta">
          <text>{{ evt.device_id || '未知设备' }}</text>
          <text>{{ evt.det_count || 1 }} 个目标</text>
          <text class="alerts__conf">
            {{ evt.max_confidence != null ? `${Math.round(evt.max_confidence * 100)}%` : '—' }}
          </text>
        </view>
        <view v-if="i === 0 && evt._isNew" class="alerts__new-tag">NEW</view>
      </view>
    </view>

    <view v-else class="empty">
      {{ loading ? '加载中…' : '暂无告警事件' }}
    </view>
  </view>
</template>

<script setup>
/**
 * 告警页：WebSocket 实时推送（docs/api.md 第十节）+ 30s 轮询兜底。
 * 每次建连先通过 HTTP Authorization 换取一次性 ticket，WS URL 不携带长期 JWT。
 * 收到新事件震动一下 —— 现场场景里手机多在口袋里，视觉提醒不可靠。
 */
import { ref, reactive, computed, onUnmounted } from 'vue'
import { onShow, onHide, onPullDownRefresh } from '@dcloudio/uni-app'
import { statsApi } from '@/api'
import { createAlertsSocket, createAlertMessageState } from '@/api/alertsSocket'
import { isLoggedIn } from '@/stores/auth'
import { classLabel, TASK_STATUS } from '@/utils/constants'

const messageState = reactive(createAlertMessageState())
const events = messageState.events
const loading = ref(false)
const wsConnected = ref(false)
const latestTask = computed(() => messageState.taskUpdates[0] || null)
const latestRobot = computed(() => messageState.robotStatuses[0] || null)

const ROBOT_STATUS_LABEL = {
  online: '在线',
  offline: '离线',
  idle: '待命',
  navigating: '前往中',
  collecting: '作业中',
  returning: '返航中',
  done: '已完成',
  error: '异常',
}

let pollTimer = null
let visible = false

const alertSocket = createAlertsSocket({
  state: messageState,
  isVisible: () => visible,
  onConnectionChange: (connected) => {
    wsConnected.value = connected
  },
  onMessage: (result) => {
    if (result.type === 'new_event' && result.isNew) {
      // 新告警：短震动（App/微信真机支持，工具内静默失败）
      uni.vibrateShort({ type: 'light', fail: () => {} })
    }
  },
})

function batteryText(value) {
  if (value == null || (typeof value === 'string' && !value.trim())) return '未知'
  const battery = Number(value)
  return Number.isFinite(battery) && battery >= 0 && battery <= 100
    ? `${battery}%`
    : '未知'
}

function fmtRelative(time) {
  if (!time) return '—'
  const diff = Date.now() - new Date(time).getTime()
  if (Number.isNaN(diff)) return '—'
  const m = Math.floor(diff / 60000)
  if (m < 1) return '刚刚'
  if (m < 60) return `${m} 分钟前`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h} 小时前`
  return `${Math.floor(h / 24)} 天前`
}

async function load() {
  if (!isLoggedIn.value) {
    uni.reLaunch({ url: '/pages/login/login' })
    return
  }
  loading.value = true
  try {
    // notifications 与 WS 推送同构（event/task 两条流），作轮询兜底。
    // 后端通知时间字段是 time，告警卡片使用 event_time，这里显式对齐。
    const items = await statsApi.notifications({ hours: 24, limit: 50 })
    events.splice(0, events.length, ...(items || [])
      .filter((n) => n.type === 'event')
      .map((n) => ({
        ...n,
        event_time: n.event_time || n.time,
        max_confidence: n.max_confidence ?? n.confidence,
        _isNew: false,
      })))
  } catch {
    /* 轮询失败不打断页面：WS 推送仍在工作 */
  } finally {
    loading.value = false
  }
}

function startAll() {
  visible = true
  load()
  alertSocket.connect()
  if (pollTimer) clearInterval(pollTimer)
  pollTimer = setInterval(load, 30000)
}

function stopAll() {
  visible = false
  if (pollTimer) clearInterval(pollTimer)
  pollTimer = null
  alertSocket.close()
}

onShow(startAll)
onHide(stopAll)
onUnmounted(stopAll)
onPullDownRefresh(async () => {
  await load()
  uni.stopPullDownRefresh()
})
</script>

<style scoped>
.alerts {
  padding: 20rpx 0 calc(24rpx + env(safe-area-inset-bottom));
}

.alerts__conn {
  display: flex;
  align-items: center;
  gap: 12rpx;
  margin: 0 24rpx 20rpx;
  padding: 14rpx 24rpx;
  border-radius: 999rpx;
  font-size: 24rpx;
  background: var(--bg-panel);
}

.alerts__conn--on {
  color: var(--c-success);
}

.alerts__conn--off {
  color: var(--c-danger);
}

.alerts__conn-dot {
  width: 14rpx;
  height: 14rpx;
  border-radius: 50%;
  background: currentColor;
}

.alerts__item {
  position: relative;
  margin-bottom: 20rpx;
}

.alerts__live {
  margin: 0 24rpx 20rpx;
  padding: 18rpx 24rpx;
}

.alerts__live-title {
  margin-bottom: 10rpx;
  color: var(--text-sub);
  font-size: 22rpx;
}

.alerts__live-row {
  display: flex;
  justify-content: space-between;
  gap: 20rpx;
  color: var(--text-main);
  font-size: 24rpx;
  line-height: 1.8;
}

.alerts__live-row text:last-child {
  color: var(--text-sub);
  text-align: right;
}

.alerts__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10rpx;
}

.alerts__class {
  font-size: 28rpx;
  font-weight: 600;
  color: var(--text-main);
}

.alerts__time {
  font-size: 22rpx;
  color: var(--text-dim);
}

.alerts__meta {
  display: flex;
  gap: 28rpx;
  font-size: 24rpx;
  color: var(--text-sub);
  font-family: Menlo, Consolas, monospace;
}

.alerts__conf {
  color: var(--c-primary);
}

.alerts__new-tag {
  position: absolute;
  top: -10rpx;
  right: 20rpx;
  padding: 2rpx 14rpx;
  border-radius: 999rpx;
  background: var(--c-warn);
  color: #ffffff;
  font-size: 20rpx;
  font-weight: 700;
}
</style>
