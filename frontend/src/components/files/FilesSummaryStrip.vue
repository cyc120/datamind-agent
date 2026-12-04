<script setup lang="ts">
import { computed } from 'vue'

import type { UploadWorkerStatus } from '../../api/types'
import type { FilesRowVM } from './uploadHonesty'

/**
 * 「我的文件」页顶部的概览条（纯展示）。
 *
 * WHY 单独一个组件而不是散在页面里：这一条把本屏最容易混为一谈的四件事**并排**摆出来，
 * 让用户一眼看到「有多少条、多少条等着我复核、多少条真的能被检索、处理器在不在跑」。
 * 四个数字来自同一份 `FilesRowVM`，页面只负责把 rows 递进来，不再自己算第二套口径。
 *
 * 三条不许越界的口径：
 *   1. **全部计数都只针对当前这一页**。接口没有翻页、也不返回总数，所以任何「共 N 份」
 *      的说法都是编的；卡片下方固定写清这一点，页面头部也保留 `files-count` 原文。
 *   2. 「待复核」只统计服务端状态已到终态、且尚未复核的行；它**不是**「已解析」的同义词。
 *   3. 处理器卡片只回答「在不在跑」，并且把探测失败（心跳读不出来）与真的未运行分开说；
 *      两者混成一句会让用户去重启一个其实正常的进程。
 */
const props = defineProps<{
  rows: FilesRowVM[]
  worker: UploadWorkerStatus | null
  /** 服务端返回的本页条数；缺失时退回 rows.length，并如实标注「至少」。 */
  pageCount: number | null
  loading: boolean
}>()

/** 解析已到终态、但尚未复核的行。索引是否仍在建立不影响「它还没被复核」这个事实。 */
const pendingRows = computed(() =>
  props.rows.filter(
    (row) => (row.status === 'succeeded' || row.status === 'partial_failure') && !row.approved,
  ),
)
const reviewable = computed(() => pendingRows.value.length)

const searchable = computed(() => props.rows.filter((row) => row.searchable === true).length)

const indexPending = computed(() => pendingRows.value.filter((row) => row.indexPending).length)

const totalText = computed(() => {
  if (props.pageCount != null) return String(props.pageCount)
  return props.loading ? '…' : `≥${props.rows.length}`
})

const workerAlive = computed(() => props.worker?.alive === true)
const workerUnreadable = computed(
  () => props.worker?.error === 'UPLOAD_WORKER_HEARTBEAT_UNREADABLE',
)

const workerText = computed(() => {
  if (!props.worker) return '未知'
  if (workerUnreadable.value) return '读不到'
  return workerAlive.value ? '运行中' : '未运行'
})

const workerTone = computed(() => {
  if (!props.worker) return 'muted'
  if (workerUnreadable.value) return 'warn'
  return workerAlive.value ? 'ok' : 'bad'
})
</script>

<template>
  <section class="fss-strip" data-testid="files-summary" aria-label="本页概览">
    <div class="fss-card" data-testid="files-stat-total">
      <span class="fss-label">本页记录</span>
      <span class="fss-num">{{ totalText }}</span>
    </div>

    <div class="fss-card" data-testid="files-stat-reviewable">
      <span class="fss-label">待复核</span>
      <span class="fss-num" :class="{ 'is-idle': !reviewable }">{{ reviewable }}</span>
    </div>

    <div class="fss-card" data-testid="files-stat-searchable">
      <span class="fss-label">可检索</span>
      <span class="fss-num" :class="{ 'is-idle': !searchable }">{{ searchable }}</span>
    </div>

    <div class="fss-card" :class="`tone-${workerTone}`" data-testid="files-stat-worker">
      <span class="fss-label">后台处理器</span>
      <span class="fss-num fss-num-sm">
        <span class="fss-dot" aria-hidden="true"></span>{{ workerText }}
      </span>
    </div>

    <!-- 口径只写一次，不再每张卡挂一行小字：「仅当前这一页」是这几个数字唯一的前提。 -->
    <p class="fss-foot">
      以上计数只针对当前这一页，通过复核前不进可检索集合；接口不返回总数。
      <template v-if="indexPending">其中 {{ indexPending }} 份的问答索引仍在建立。</template>
      <template v-if="workerUnreadable">本次没能读到处理器心跳，这不等于它未运行。</template>
    </p>
  </section>
</template>

<style scoped>
/* 类名统一 fss- 前缀：Tailwind v4 会生成同名工具类，撞上会导致「只声明了部分属性」。 */
.fss-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}
@media (max-width: 760px) {
  .fss-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
.fss-card {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 13px 16px;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-panel);
  box-shadow: var(--shadow-card);
  min-width: 0;
}
.fss-label {
  font-size: 13.5px;
  letter-spacing: 0.02em;
  color: var(--color-muted);
}
.fss-num {
  font-family: var(--font-mono);
  font-size: 24px;
  font-weight: 600;
  line-height: 1.25;
  color: var(--color-text);
  font-variant-numeric: tabular-nums;
}
.fss-num.is-idle {
  color: var(--color-muted);
  font-weight: 500;
}
.fss-num-sm {
  font-family: var(--font-sans);
  font-size: 16px;
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 3px 0 2px;
}
/* 口径只写一次，横跨整条概览带；不再每张卡挂一行小字。 */
.fss-foot {
  grid-column: 1 / -1;
  margin: 0;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--color-muted);
}
/* 处理器状态用一颗小圆点承载语义，数字区不再堆颜色：整卡只在异常时加色。 */
.fss-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
  background: var(--color-muted);
}
.fss-card.tone-ok .fss-dot {
  background: var(--color-ok);
}
.fss-card.tone-warn .fss-dot {
  background: var(--color-warn);
}
.fss-card.tone-bad .fss-dot {
  background: var(--color-danger);
}
.fss-card.tone-ok .fss-num-sm {
  color: var(--color-ok);
}
.fss-card.tone-warn .fss-num-sm {
  color: var(--color-warn);
}
.fss-card.tone-bad .fss-num-sm {
  color: var(--color-danger);
}
</style>
