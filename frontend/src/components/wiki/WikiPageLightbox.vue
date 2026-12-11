<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import WikiIcon from './WikiIcon.vue'

const props = defineProps<{
  open: boolean
  imageUrl: string
  title: string
  box?: { left: string; top: string; width: string; height: string } | null
}>()

const emit = defineEmits<{ close: [] }>()

const closeButton = ref<HTMLButtonElement | null>(null)
const zoom = ref<1 | 1.5 | 2>(1)
let previousFocus: HTMLElement | null = null

function onKeydown(event: KeyboardEvent): void {
  if (!props.open) return
  if (event.key === 'Escape') {
    event.preventDefault()
    event.stopPropagation()
    emit('close')
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      zoom.value = 1
      previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
      void nextTick(() => closeButton.value?.focus({ preventScroll: true }))
    } else if (previousFocus?.isConnected) {
      previousFocus.focus({ preventScroll: true })
      previousFocus = null
    }
  },
)

onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open"
      class="wlb-backdrop"
      role="dialog"
      aria-modal="true"
      :aria-label="`原页放大预览：${title}`"
      data-testid="wiki-page-lightbox"
      @click.self="emit('close')"
    >
      <div class="wlb-dialog">
        <header class="wlb-head">
          <span class="wlb-title">{{ title }}</span>
          <div class="wlb-controls">
            <button type="button" class="wlb-btn" :aria-pressed="zoom === 1" @click="zoom = 1">适应</button>
            <button type="button" class="wlb-btn" :aria-pressed="zoom === 1.5" @click="zoom = 1.5">150%</button>
            <button type="button" class="wlb-btn" :aria-pressed="zoom === 2" @click="zoom = 2">200%</button>
            <a class="wlb-btn" :href="imageUrl" target="_blank" rel="noopener noreferrer">
              新标签打开 <WikiIcon name="ext-link" :size="14" />
            </a>
            <button ref="closeButton" type="button" class="wlb-btn wlb-close" @click="emit('close')">
              <WikiIcon name="close" :size="14" />关闭
            </button>
          </div>
        </header>
        <div class="wlb-stage">
          <div class="wlb-paper" :style="{ width: `${zoom * 100}%` }">
            <img :src="imageUrl" :alt="`${title} 原页图`" />
            <i v-if="box" class="wlb-box" :style="box" aria-hidden="true" />
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.wlb-backdrop {
  position: fixed;
  inset: 0;
  z-index: 90;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  background: rgba(15, 23, 42, 0.62);
  backdrop-filter: blur(4px);
}
.wlb-dialog {
  display: flex;
  flex-direction: column;
  width: min(1080px, 100%);
  max-height: 92vh;
  border-radius: 12px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  box-shadow: 0 20px 50px rgba(15, 23, 42, 0.3);
  overflow: hidden;
}
.wlb-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
  padding: 10px 16px;
  border-bottom: 1px solid var(--color-line);
  background: var(--color-surface-subtle);
}
.wlb-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--color-text);
  overflow-wrap: anywhere;
}
.wlb-controls {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.wlb-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 5px 10px;
  min-height: 32px;
  border: 1px solid var(--color-line);
  border-radius: 7px;
  background: var(--color-panel);
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
  text-decoration: none;
  cursor: pointer;
}
.wlb-btn:hover {
  border-color: var(--color-line-strong);
  color: var(--color-accent);
}
.wlb-btn[aria-pressed='true'] {
  background: var(--color-info-soft);
  border-color: var(--color-line-strong);
  color: var(--color-accent);
  font-weight: 600;
}
.wlb-stage {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 16px;
  background: #e2e8f0;
}
.wlb-paper {
  position: relative;
  margin: 0 auto;
  background: #ffffff;
  box-shadow: 0 4px 18px rgba(15, 23, 42, 0.16);
}
.wlb-paper img {
  display: block;
  width: 100%;
  height: auto;
}
.wlb-box {
  position: absolute;
  border: 2.5px solid var(--color-accent);
  background: var(--color-ring);
  pointer-events: none;
}
</style>
