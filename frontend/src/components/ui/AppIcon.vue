<script setup lang="ts">
import { computed } from 'vue'
import { APP_ICONS, type AppIconName } from './appIcons'

/**
 * 全站统一精密线描图标（24×24、stroke-width: 1.6、currentColor）。
 * 与 `WikiIcon.vue` 视觉语汇完全一致，自带 `aria-hidden="true"`；
 * 纯图标按钮的可访问名称由外层 `<button aria-label="...">` 承担。
 */
const props = withDefaults(
  defineProps<{
    name: AppIconName
    size?: 14 | 15 | 16 | 18 | 20
    strokeWidth?: number
  }>(),
  { size: 16, strokeWidth: 1.65 },
)

const d = computed(() => APP_ICONS[props.name])
</script>

<template>
  <svg
    class="app-icon"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    :stroke-width="strokeWidth"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
  >
    <path :d="d" />
  </svg>
</template>

<style scoped>
.app-icon {
  display: inline-block;
  flex-shrink: 0;
  vertical-align: -0.15em;
}
</style>
