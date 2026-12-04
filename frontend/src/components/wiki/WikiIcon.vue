<script setup lang="ts">
import { computed } from 'vue'

import { iconLabel, iconPath, type WikiIconName } from './wikiIcons'

/**
 * 单个 Wiki 图标（纯展示）。
 *
 * 三条约定：
 *   1. **图标自带 `aria-hidden`**：语义由旁边的文字承担（规范 §2 硬规则 2）。
 *      需要独立表达时由调用方在容器上给 `aria-label`，例如视图工具条的按钮。
 *   2. **`currentColor` + 纯描边**：颜色一律由使用处的语义令牌决定，本组件不引入任何色值
 *      （契约 §9.1「不引入新色板」）。
 *   3. 尺寸只有 `14 | 16 | 20` 三档（正文字号 13.5px 时 14/16 与文字基线最协调；20 用于视图工具条）。
 */
const props = withDefaults(
  defineProps<{
    name: WikiIconName
    /** 边长（px），只允许 14 / 16 / 20 */
    size?: 14 | 16 | 20
  }>(),
  { size: 16 },
)

const d = computed(() => iconPath(props.name))
/** 有标签的图标把标签放进 `<title>`：鼠标悬停能看到，测试也能断言它存在。 */
const label = computed(() => iconLabel(props.name))
</script>

<template>
  <svg
    class="wik-icon"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.6"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
  >
    <title v-if="label">{{ label }}</title>
    <path :d="d" />
  </svg>
</template>

<style scoped>
.wik-icon {
  display: inline-block;
  flex-shrink: 0;
  vertical-align: -0.16em;
}
</style>
