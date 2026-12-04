<script setup lang="ts">
/**
 * DataMind 原创品牌印记：三源互证几何棱镜（Tri-Node Evidence Mark）。
 * 三个精密顶点分别象征 SQL 业务库、企业文档与工程图纸，由细棱线交汇于核验中心。
 */
withDefaults(
  defineProps<{
    size?: number
  }>(),
  { size: 32 },
)
</script>

<template>
  <span
    class="brand-mark"
    :style="{ width: size + 'px', height: size + 'px', borderRadius: Math.round(size * 0.28) + 'px' }"
    aria-hidden="true"
  >
    <svg
      :width="Math.round(size * 0.66)"
      :height="Math.round(size * 0.66)"
      viewBox="0 0 24 24"
      fill="none"
      focusable="false"
    >
      <path
        d="M12 4.5 19 17.2H5L12 4.5Z"
        stroke="currentColor"
        stroke-width="1.75"
        stroke-linejoin="round"
        opacity="0.92"
      />
      <path
        d="M12 4.5v8.2M19 17.2l-7-4.5M5 17.2l7-4.5"
        stroke="currentColor"
        stroke-width="1.35"
        stroke-linecap="round"
        opacity="0.58"
      />
      <circle cx="12" cy="4.5" r="2" fill="currentColor" />
      <circle cx="19" cy="17.2" r="2" fill="currentColor" />
      <circle cx="5" cy="17.2" r="2" fill="currentColor" />
      <circle cx="12" cy="12.7" r="2.1" fill="#ffffff" />
    </svg>
  </span>
</template>

<style scoped>
.brand-mark {
  display: inline-grid;
  place-items: center;
  flex-shrink: 0;
  color: #ffffff;
  background: var(--color-accent);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.22),
    0 1px 2px rgba(29, 78, 216, 0.24);
}
</style>
