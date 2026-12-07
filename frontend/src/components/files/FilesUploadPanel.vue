<script setup lang="ts">
import { ref } from 'vue'

import type { UploadProvenance } from '../../api/types'
import FilesUploadRow from './FilesUploadRow.vue'
import {
  ACCEPT_ATTR,
  ALLOWED_SUFFIXES,
  DWG_LOCAL_MESSAGE,
  MAX_BATCH_FILES,
  MAX_CONCURRENT_UPLOADS,
  MIB,
  PROVENANCE_OPTIONS,
  SIZE_LIMITS,
  type FilesRowVM,
} from './uploadHonesty'

/**
 * 上传面板（纯展示 + 一个文件选择输入）。
 *
 * 上传方式是本屏最容易做错的地方，所以把事实写在界面上而不是注释里：
 *   唯一入口是 `POST /v1/uploads?filename=&provenance=`，**File 本身作为请求体**、
 *   `Content-Type: application/octet-stream` —— **不是** multipart / FormData；
 *   `/v1/files/uploads` + `/v1/files/jobs` 是退役的两步家族，本页一次都不调用。
 *
 * 预检（后缀/大小/批量上限/.dwg）在页面里做，这里只展示结果行 —— 被拒的文件**必须**
 * 逐条显示原因，绝不静默丢弃。
 *
 * 排版纪律：这几条限制是**规则**而不是**状态**，所以收进可展开的说明区（默认收起），
 * 让用户第一眼看到的是「怎么传」而不是一屏数字。被拒的文件仍会逐条给出原因，
 * 规则本身不会因为收起而消失。
 */
const props = defineProps<{
  provenance: UploadProvenance
  /** 本批仍在跑（上传或轮询） */
  running: boolean
  /** 本批的展示行（含被本地预检拒绝的） */
  rows: FilesRowVM[]
  /** 本批的一句话小结（空串 = 没有本批） */
  summary: string
}>()

const emit = defineEmits<{
  (e: 'update:provenance', value: UploadProvenance): void
  (e: 'pick', files: File[]): void
  (e: 'toggle', row: FilesRowVM): void
  (e: 'approve', row: FilesRowVM): void
}>()

const inputEl = ref<HTMLInputElement | null>(null)
const dragDepth = ref(0)
const dragActive = ref(false)

function openPicker(): void {
  inputEl.value?.click()
}

function onPick(event: Event): void {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  // 立刻清空 value：否则连续选择同一个文件不会再触发 change。
  input.value = ''
  if (files.length) emit('pick', files)
}

function onDragEnter(event: DragEvent): void {
  if (props.running) return
  if (!event.dataTransfer?.types?.includes('Files')) return
  dragDepth.value += 1
  dragActive.value = true
}

function onDragOver(event: DragEvent): void {
  if (props.running) return
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy'
}

function onDragLeave(): void {
  if (dragDepth.value > 0) dragDepth.value -= 1
  if (dragDepth.value === 0) dragActive.value = false
}

function onDrop(event: DragEvent): void {
  dragDepth.value = 0
  dragActive.value = false
  if (props.running) return
  const files = Array.from(event.dataTransfer?.files ?? [])
  if (files.length) emit('pick', files)
}

function onProvenance(event: Event): void {
  emit('update:provenance', (event.target as HTMLSelectElement).value as UploadProvenance)
}
</script>

<template>
  <section
    class="fup-panel"
    :class="{ 'is-dragging': dragActive }"
    data-testid="files-upload-panel"
    @dragenter.prevent="onDragEnter"
    @dragover.prevent="onDragOver"
    @dragleave.prevent="onDragLeave"
    @drop.prevent="onDrop"
  >
    <header class="fup-head">
      <div class="fup-head-text">
        <h2 class="fup-h2">上传文件</h2>
        <p class="fup-sub">
          点击「选择文件」或将文件拖拽至此区域提交原始内容；解析由独立后台处理器推进。解析完成不等于已复核，也不等于可检索。
        </p>
      </div>
      <button
        class="fup-pick"
        type="button"
        data-testid="files-upload-pick"
        :disabled="running"
        @click="openPicker"
      >
        {{ running ? '本批处理中…' : '选择文件' }}
      </button>
      <input
        ref="inputEl"
        class="fup-input"
        type="file"
        multiple
        :accept="ACCEPT_ATTR"
        data-testid="files-upload-input"
        @change="onPick"
      />
    </header>

    <div v-if="dragActive" class="fup-drop-banner" role="status">
      松开鼠标即可提交文件至本地预检与解析队列
    </div>

    <div class="fup-controls">
      <label class="fup-label" for="files-provenance">来源类别</label>
      <select
        id="files-provenance"
        class="fup-select"
        data-testid="files-provenance"
        :value="props.provenance"
        @change="onProvenance"
      >
        <option v-for="opt in PROVENANCE_OPTIONS" :key="opt.value" :value="opt.value">
          {{ opt.label }}
        </option>
      </select>
      <span class="fup-hint">
        {{
          PROVENANCE_OPTIONS.find((o) => o.value === props.provenance)?.hint ||
          '来源由你选择，服务端按所选的值登记'
        }}
      </span>
    </div>

    <!-- 规则收进折叠区；summary 上就把可用后缀摆出来，不必展开才知道能传什么。 -->
    <details class="fup-help">
      <summary>
        上传方式与限制
        <span class="fup-suffixes">{{ ALLOWED_SUFFIXES.join(' ') }}</span>
      </summary>
      <ul class="fup-facts">
        <li data-testid="files-raw-note">
          上传的是<b>文件原始内容</b>本身，不是表单打包，也不经过任何中转格式。
        </li>
        <li data-testid="files-limits-note">
          各自的体积上限：
          <span v-for="(limit, suffix) in SIZE_LIMITS" :key="suffix" class="fup-limit">
            {{ suffix }} {{ limit / MIB }} MiB
          </span>
        </li>
        <li>
          每批最多 {{ MAX_BATCH_FILES }} 个文件，同时最多上传 {{ MAX_CONCURRENT_UPLOADS }} 个；
          超出部分与不合规文件会在下面逐条说明。
        </li>
        <li data-testid="files-dwg-note">
          <code>.dwg</code> {{ DWG_LOCAL_MESSAGE }}：本页直接拒绝，服务端同样会以 415 拒绝。
        </li>
      </ul>
    </details>

    <p v-if="summary" class="fup-summary" data-testid="files-batch-summary">{{ summary }}</p>

    <ul v-if="rows.length" class="fup-rows" data-testid="files-batch">
      <FilesUploadRow
        v-for="row in rows"
        :key="row.key"
        :row="row"
        @toggle="emit('toggle', $event)"
        @approve="emit('approve', $event)"
      />
    </ul>
  </section>
</template>

<style scoped>
/* 类名统一 fup- 前缀，避免与 Tailwind v4 工具类重名（仓库已出过两次事故）。 */
.fup-panel {
  border: 1px solid var(--color-line);
  border-radius: 14px;
  background: var(--color-panel);
  padding: 18px 20px 20px;
  margin-bottom: 20px;
  box-shadow: var(--shadow-card);
  transition: border-color 0.16s, background 0.16s, box-shadow 0.16s;
}
.fup-panel.is-dragging {
  border-color: var(--color-accent);
  background: rgba(29, 78, 216, 0.03);
  box-shadow: 0 0 0 3px var(--color-accent-soft), var(--shadow-float);
}
.fup-drop-banner {
  margin-top: 12px;
  padding: 10px 14px;
  border-radius: 10px;
  border: 1px dashed rgba(29, 78, 216, 0.45);
  background: var(--color-accent-soft);
  color: var(--color-accent);
  font-size: 13.5px;
  font-weight: 600;
  text-align: center;
}
.fup-head {
  display: flex;
  align-items: flex-start;
  gap: 14px;
}
.fup-head-text {
  min-width: 0;
  flex: 1;
}
.fup-h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-text);
  letter-spacing: -0.01em;
}
.fup-sub {
  margin: 3px 0 0;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--color-muted);
}
.fup-pick {
  flex-shrink: 0;
  align-self: center;
  font: inherit;
  font-size: 13.5px;
  font-weight: 600;
  padding: 7px 18px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: var(--color-accent);
  color: #ffffff;
  box-shadow: var(--shadow-xs);
  cursor: pointer;
  transition: background 0.15s, box-shadow 0.15s;
}
.fup-pick:hover:not(:disabled) {
  background: var(--color-accent-hover);
}
.fup-pick:disabled {
  opacity: 0.6;
  cursor: default;
}
.fup-input {
  display: none;
}
.fup-controls {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 14px;
  padding-top: 14px;
  border-top: 1px solid var(--color-line);
}
.fup-label {
  font-size: 13.5px;
  color: var(--color-muted);
}
.fup-select {
  font: inherit;
  font-size: 13.5px;
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-text);
  max-width: 340px;
  box-shadow: var(--shadow-xs);
  transition: border-color 0.15s, box-shadow 0.15s;
}
.fup-select:focus-visible {
  outline: none;
  border-color: var(--color-accent);
  box-shadow: 0 0 0 3px var(--color-accent-soft);
}
.fup-help summary:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}
.fup-hint {
  font-size: 13.5px;
  color: var(--color-body);
}
/* 折叠说明：默认收起，展开时给一块浅底区域，和上面的操作区拉开层级。 */
.fup-help {
  margin-top: 12px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
}
.fup-help > summary {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding: 8px 12px;
  font-size: 13.5px;
  font-weight: 500;
  color: var(--color-body);
  cursor: pointer;
  list-style: none;
}
.fup-help > summary::-webkit-details-marker {
  display: none;
}
.fup-help > summary::before {
  content: '▸';
  color: var(--color-muted);
  font-size: 13.5px;
}
.fup-help[open] > summary::before {
  content: '▾';
}
.fup-suffixes {
  font-family: var(--font-mono);
  font-size: 13.5px;
  color: var(--color-muted);
}
.fup-facts {
  margin: 0;
  padding: 2px 14px 12px 26px;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 7px;
  border-top: 1px solid var(--color-line);
  padding-top: 10px;
}
.fup-facts > li {
  position: relative;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-body);
}
.fup-facts > li::before {
  content: '';
  position: absolute;
  left: -12px;
  top: 0.62em;
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background: var(--color-muted);
}
.fup-facts code {
  font-family: var(--font-mono);
  font-size: 13.5px;
  color: var(--color-text);
}
.fup-facts b {
  color: var(--color-text);
  font-weight: 600;
}
.fup-limit {
  font-family: var(--font-mono);
  font-size: 13.5px;
  white-space: nowrap;
}
.fup-limit + .fup-limit::before {
  content: ' · ';
  font-family: inherit;
  color: var(--color-muted);
}
.fup-summary {
  margin: 12px 0 0;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-text);
}
.fup-rows {
  margin: 8px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
</style>
