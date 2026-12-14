<template>
  <Teleport to="body">
    <div class="toast-container" aria-live="polite" aria-label="通知">
      <TransitionGroup name="toast">
        <div
          v-for="t in toastList"
          :key="t.id"
          class="toast"
          :class="[`toast--${t.type}`, { 'toast--hidden': !t.visible }]"
          role="alert"
        >
          <span class="toast__icon" aria-hidden="true">
            <CheckCircle2 v-if="t.type === 'success'" :size="19" />
            <XCircle v-else-if="t.type === 'error'" :size="19" />
            <AlertTriangle v-else-if="t.type === 'warning'" :size="19" />
            <LoaderCircle v-else-if="t.type === 'loading'" class="toast__spinner" :size="19" />
            <Info v-else :size="19" />
          </span>
          
          <!-- 内容 -->
          <div class="toast__body">
            <div class="toast__message">{{ t.message }}</div>
            
            <!-- 操作按钮 -->
            <div v-if="t.actions?.length" class="toast__actions">
              <button
                v-for="(action, i) in t.actions"
                :key="i"
                class="toast__action"
                @click="handleAction(t, action)"
              >
                {{ action.label }}
              </button>
            </div>
          </div>
          
          <button
            v-if="t.type !== 'loading'"
            class="toast__close"
            aria-label="关闭通知"
            @click="removeToast(t.id)"
          >
            <X :size="15" aria-hidden="true" />
          </button>
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>

<script setup>
import { AlertTriangle, CheckCircle2, Info, LoaderCircle, X, XCircle } from 'lucide-vue-next'
import { toastList, removeToast } from '@/utils/toast'

function handleAction(toast, action) {
  action.onClick?.()
  removeToast(toast.id)
}
</script>

<style scoped>
.toast-container {
  position: fixed;
  top: calc(76px + env(safe-area-inset-top, 0px));
  right: max(20px, env(safe-area-inset-right, 0px));
  z-index: 9999;
  display: flex;
  flex-direction: column;
  gap: 10px;
  pointer-events: none;
  width: min(380px, calc(100vw - 40px));
}

.toast {
  display: flex;
  align-items: flex-start;
  gap: 11px;
  padding: 13px 13px 13px 15px;
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-lg);
  background: linear-gradient(145deg, var(--glass-sheen), transparent 48%), var(--glass-bg);
  box-shadow: var(--shadow-floating), inset 0 1px 0 var(--glass-highlight);
  backdrop-filter: blur(28px) saturate(1.6);
  -webkit-backdrop-filter: blur(28px) saturate(1.6);
  pointer-events: auto;
  min-width: 0;
  max-width: 100%;
  transition: opacity 0.22s var(--ease), transform 0.38s var(--ease);
}

.toast--hidden {
  opacity: 0;
  transform: translate3d(18px, 0, 0) scale(0.97);
}

.toast__icon {
  flex-shrink: 0;
  width: 30px;
  height: 30px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 10px;
}

.toast--success .toast__icon {
  color: var(--c-success);
  background: color-mix(in srgb, var(--c-success) 13%, transparent);
}

.toast--error .toast__icon {
  color: var(--c-danger);
  background: color-mix(in srgb, var(--c-danger) 13%, transparent);
}

.toast--warning .toast__icon {
  color: var(--c-warn);
  background: color-mix(in srgb, var(--c-warn) 13%, transparent);
}

.toast--info .toast__icon,
.toast--loading .toast__icon {
  color: var(--c-primary);
  background: color-mix(in srgb, var(--c-primary) 13%, transparent);
}

.toast__spinner {
  animation: toast-spin 0.9s linear infinite;
}

@keyframes toast-spin {
  to { transform: rotate(360deg); }
}

.toast__body {
  flex: 1;
  min-width: 0;
  padding-top: 3px;
}

.toast__message {
  color: var(--text-main);
  font-size: 14px;
  font-weight: 500;
  line-height: 1.45;
  letter-spacing: -0.01em;
  overflow-wrap: anywhere;
}

.toast__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 11px;
}

.toast__action {
  min-height: 34px;
  padding: 7px 13px;
  border: 0;
  border-radius: var(--radius-pill);
  background: color-mix(in srgb, var(--c-primary) 12%, transparent);
  color: var(--c-primary);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: transform 0.18s var(--ease-spring), background var(--dur-fast) var(--ease);
}

.toast__action:hover {
  background: color-mix(in srgb, var(--c-primary) 18%, transparent);
}

.toast__action:active {
  transform: scale(var(--press-scale));
}

.toast__close {
  flex-shrink: 0;
  width: 32px;
  height: 32px;
  display: flex;
  align-items: center;
  justify-content: center;
  margin: -2px -3px 0 0;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: var(--text-dim);
  cursor: pointer;
  transition: transform 0.18s var(--ease-spring), color var(--dur-fast) var(--ease),
    background var(--dur-fast) var(--ease);
}

.toast__close:hover {
  background: var(--bg-fill);
  color: var(--text-main);
}

.toast__close:active {
  transform: scale(0.9);
}

.toast-enter-active,
.toast-leave-active {
  transition: opacity 0.22s var(--ease), transform 0.38s var(--ease);
}

.toast-enter-from,
.toast-leave-to {
  opacity: 0;
  transform: translate3d(24px, 0, 0) scale(0.96);
}

.toast-move {
  transition: transform 0.38s var(--ease);
}

@media (max-width: 640px), (pointer: coarse) {
  .toast-container {
    top: auto;
    right: max(12px, env(safe-area-inset-right, 0px));
    bottom: calc(108px + env(safe-area-inset-bottom, 0px));
    left: max(12px, env(safe-area-inset-left, 0px));
    width: auto;
  }

  .toast {
    width: 100%;
    border-radius: 20px;
  }

  .toast__action,
  .toast__close {
    min-height: var(--touch-target);
  }

  .toast__close {
    width: var(--touch-target);
    height: var(--touch-target);
  }

  .toast-enter-from,
  .toast-leave-to {
    transform: translate3d(0, 16px, 0) scale(0.97);
  }
}

@media (prefers-reduced-transparency: reduce) {
  .toast {
    background: var(--bg-panel);
    backdrop-filter: none;
    -webkit-backdrop-filter: none;
  }
}
</style>
