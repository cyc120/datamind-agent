<script setup lang="ts">
import { useRouter } from 'vue-router'

const props = withDefaults(
  defineProps<{
    kind: 'loading' | 'error'
    label?: string
    detail?: string
    backTo?: string
  }>(),
  {
    label: '页面模块',
    detail: '',
    backTo: '/app',
  },
)

const router = useRouter()

function reloadPage(): void {
  window.location.reload()
}

function goBack(): void {
  void router.push(props.backTo)
}
</script>

<template>
  <div
    class="apf-wrap"
    :data-testid="props.kind === 'loading' ? 'async-pane-loading' : 'async-pane-error'"
    :role="props.kind === 'error' ? 'alert' : 'status'"
  >
    <div v-if="props.kind === 'loading'" class="apf-loading">
      <span class="apf-spinner" aria-hidden="true"></span>
      <span>正在加载{{ props.label }}…</span>
    </div>

    <section v-else class="apf-card">
      <h2 class="apf-title">{{ props.label }}暂时未能加载</h2>
      <p class="apf-desc">
        前端资源可能刚完成更新，或本次网络读取中断。刷新页面即可加载最新版本并直接回到当前目标页。
      </p>
      <p v-if="props.detail" class="apf-detail">{{ props.detail }}</p>
      <div class="apf-actions">
        <button class="apf-btn apf-btn-primary" type="button" data-testid="async-pane-reload" @click="reloadPage">
          刷新页面重试
        </button>
        <button class="apf-btn apf-btn-ghost" type="button" data-testid="async-pane-back" @click="goBack">
          返回工作台
        </button>
      </div>
    </section>
  </div>
</template>

<style scoped>
.apf-wrap {
  flex: 1;
  min-width: 0;
  min-height: 0;
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 28px;
  background: var(--color-void);
  color: var(--color-text);
}

.apf-loading {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  padding: 10px 16px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-panel);
  box-shadow: var(--shadow-xs);
  font-size: 13.5px;
  color: var(--color-body);
}

.apf-spinner {
  width: 15px;
  height: 15px;
  border-radius: 50%;
  border: 2px solid var(--color-line-strong);
  border-top-color: var(--color-accent);
  animation: apf-spin 0.8s linear infinite;
}

@keyframes apf-spin {
  to {
    transform: rotate(360deg);
  }
}

.apf-card {
  width: min(480px, 100%);
  padding: 24px 26px;
  border: 1px solid var(--color-line);
  border-radius: 14px;
  background: var(--color-panel);
  box-shadow: var(--shadow-card);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.apf-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: var(--color-text);
}

.apf-desc {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--color-body);
}

.apf-detail {
  margin: 0;
  padding: 8px 10px;
  border: 1px solid var(--color-line);
  border-radius: 8px;
  background: var(--color-surface-subtle);
  font-family: var(--font-mono);
  font-size: 12.5px;
  color: var(--color-muted);
  word-break: break-word;
}

.apf-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 6px;
}

.apf-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 7px 14px;
  border-radius: 8px;
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s, color 0.15s;
}

.apf-btn-primary {
  border: 1px solid var(--color-accent);
  background: var(--color-accent);
  color: #ffffff;
}

.apf-btn-primary:hover {
  background: var(--color-accent-hover);
  border-color: var(--color-accent-hover);
}

.apf-btn-ghost {
  border: 1px solid var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-text);
}

.apf-btn-ghost:hover {
  background: var(--color-surface-subtle);
  border-color: var(--color-text);
}
</style>
