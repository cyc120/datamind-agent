<script setup lang="ts">
import { computed } from 'vue'
import FilesUploadDetail from './FilesUploadDetail.vue'
import AppIcon from '../ui/AppIcon.vue'
import { POLL_EXHAUSTED_TEXT, type FilesRowVM } from './uploadHonesty'

/**
 * 一行上传记录（列表行与本批上传行共用）。
 *
 * WHY 共用：同一份数据在「上传记录」和「本批上传」两处出现，如果用两套模板，
 * 就会出现「列表说待复核、本批说已入库」这种自相矛盾。诚实措辞只允许有一个来源
 * （uploadHonesty.ts 的 buildFilesRow），这里只负责排版。
 *
 * 这一行**必须**同时出现的东西：
 *   status / searchable / index_state / index_note 四个字段，
 *   以及 queued+worker 未运行时的「后台处理器未运行」提示——缺一个都是失败。
 *   「为什么现在不能复核」只允许来自 `row.approveBlockedText`：状态不符与
 *   「正在建索引」是两回事，共用一句话就会在其中一个场景撒谎。
 *
 * 排版分层（本轮整理的核心）：**主行只放能一眼扫完的身份与状态**（文件名、类型、
 * 时间、状态徽标、复核徽标），**证据字段压成下方一条带标签的元信息条**，
 * **警示单独成行并带语义色条**。页级的「复核闸门」说明只允许出现一次（在页面顶部），
 * 不再逐行复制——那正是上一版一屏全是同一句话的来源。
 */
const props = defineProps<{ row: FilesRowVM }>()
const emit = defineEmits<{
  (e: 'toggle', row: FilesRowVM): void
  (e: 'approve', row: FilesRowVM): void
}>()

function onToggle(): void {
  emit('toggle', props.row)
}

function onApprove(): void {
  emit('approve', props.row)
}

/** 复核状态徽标：已复核 / 待复核 / 不可复核（含非终态）。三态互斥，不重叠。 */
function reviewBadgeText(row: FilesRowVM): string {
  if (row.approved) return '已复核'
  if (row.approvable) return '待复核'
  return ''
}

type StageTone = 'ok' | 'warn' | 'bad' | 'active' | 'idle'
interface PipelineStage {
  key: string
  label: string
  tone: StageTone
  tip: string
}

/**
 * 5 态流水线微轨（上传 → 解析 → 索引 → 复核 → 可检索）：
 * 全部严格由服务端字段与既有视图模型推导，绝不把「已解析」或「已复核」伪装成「可检索」。
 */
const pipelineStages = computed<PipelineStage[]>(() => {
  const r = props.row
  const uploadTone: StageTone = r.uploadId ? 'ok' : r.phaseText ? 'active' : 'warn'
  const parseTone: StageTone =
    r.status === 'succeeded'
      ? 'ok'
      : r.status === 'partial_failure'
        ? 'warn'
        : r.status === 'failed' || r.status === 'cancelled'
          ? 'bad'
          : r.status === 'running'
            ? 'active'
            : 'idle'
  const indexTone: StageTone =
    r.indexErrorText || r.vectorIndex === 'failed'
      ? 'bad'
      : r.indexPending
        ? 'active'
        : r.vectorIndex === 'ready' || r.indexState === 'indexed'
          ? 'ok'
          : r.indexState === 'no_chunks'
            ? 'warn'
            : 'idle'
  const reviewTone: StageTone = r.approved ? 'ok' : r.approvable ? 'warn' : 'idle'
  const searchTone: StageTone =
    r.searchable === true
      ? 'ok'
      : r.approved && (r.indexErrorText || r.indexState === 'no_chunks')
        ? 'bad'
        : 'idle'

  return [
    { key: 'upload', label: '上传', tone: uploadTone, tip: r.uploadId ? '已提交上传记录' : '本地阶段' },
    { key: 'parse', label: '解析', tone: parseTone, tip: r.statusText },
    { key: 'index', label: '索引', tone: indexTone, tip: r.indexStateText },
    { key: 'review', label: '复核', tone: reviewTone, tip: r.approved ? '已复核' : r.approvable ? '待人工复核' : '暂不可复核' },
    { key: 'search', label: '可检索', tone: searchTone, tip: r.searchableText },
  ]
})
</script>

<template>
  <li
    class="fur-row"
    :class="{ 'is-open': row.open }"
    data-testid="files-row"
    :data-upload-id="row.uploadId || ''"
  >
    <div class="fur-head">
      <button
        class="fur-main"
        type="button"
        data-testid="files-row-toggle"
        :title="row.open ? '收起详情' : '展开详情'"
        @click="onToggle"
      >
        <span class="fur-file-ico" aria-hidden="true"><AppIcon name="doc" :size="15" /></span>
        <span class="fur-name" :title="row.filename">{{ row.filename }}</span>
        <span class="fur-meta-line">
          <span class="fur-type tabular-mono">{{ row.mediaType || '类型未给出' }}</span>
          <span class="fur-dot" aria-hidden="true">·</span>
          <span class="fur-when tabular-mono">{{ row.createdAtText || '时间未给出' }}</span>
        </span>
        <span class="fur-badges">
          <span class="fur-badge" :class="`tone-${row.tone}`" data-testid="files-row-status">
            {{ row.statusText }}
          </span>
          <span v-if="reviewBadgeText(row) === '已复核'" class="fur-badge tone-ok" data-testid="files-approved-badge">
            已复核
          </span>
          <span v-else-if="reviewBadgeText(row) === '待复核'" class="fur-badge tone-info">
            待复核
          </span>
        </span>
        <span class="fur-caret" :class="{ 'is-open': row.open }" aria-hidden="true">
          <AppIcon name="chevron-down" :size="15" />
        </span>
      </button>

      <button
        v-if="row.approvable"
        class="fur-approve"
        type="button"
        data-testid="files-approve"
        :disabled="row.approveBusy"
        @click="onApprove"
      >
        {{ row.approveBusy ? '复核中…' : '复核通过' }}
      </button>
    </div>

    <!-- 5 态流水线微轨：一眼定位文件停在哪个闸门，形状+文字双通道 -->
    <ol class="fur-track" aria-label="文件处理阶段">
      <li
        v-for="stage in pipelineStages"
        :key="stage.key"
        class="fur-stage"
        :class="`is-${stage.tone}`"
        :title="stage.tip"
      >
        <span class="fur-stage-dot" aria-hidden="true">
          <AppIcon v-if="stage.tone === 'ok'" name="check" :size="14" />
          <AppIcon v-else-if="stage.tone === 'bad'" name="close" :size="14" />
          <span v-else class="fur-stage-pip"></span>
        </span>
        <span class="fur-stage-label">{{ stage.label }}</span>
      </li>
    </ol>

    <!-- 警示：每条单独成行 + 左侧语义色条；顺序按「用户刚做过的动作 → 事实缺口 → 进度」 -->
    <p
      v-if="row.approveNotice"
      class="fur-alert"
      :class="`tone-${row.approveNotice.tone}`"
      data-testid="files-approval-notice"
    >
      {{ row.approveNotice.text }}
    </p>

    <p v-if="row.indexErrorText" class="fur-alert tone-bad" data-testid="files-row-index-error">
      {{ row.indexErrorText }}
    </p>

    <!-- 识别不符：上传当刻（201）就知道，不必等解析波次失败。刻意写出**两个**类型，
         因为「声明」与「实际」是两件事，只说其中一个都会让人猜错要改哪一边。 -->
    <p
      v-if="row.recognitionMismatch"
      class="fur-alert tone-warn"
      data-testid="files-row-media-mismatch"
    >
      内容与扩展名不符：按文件签名实际识别为
      <code>{{ row.mediaTypeDetected || '未知类型' }}</code>，声明类型为
      <code>{{ row.mediaType || '未给出' }}</code>。按声明类型解析会失败，请确认文件真实类型后改名重传。
    </p>

    <p v-if="row.workerWarning" class="fur-alert tone-warn" data-testid="files-row-worker-warning">
      {{ row.workerWarning }}
    </p>

    <p v-if="row.pollExhausted" class="fur-alert tone-warn" data-testid="files-row-poll-exhausted">
      {{ POLL_EXHAUSTED_TEXT }}
    </p>

    <p v-if="row.errorText" class="fur-alert tone-bad" data-testid="files-row-error">
      {{ row.errorText }}
    </p>

    <p
      v-if="row.approveBlockedText"
      class="fur-alert tone-info"
      data-testid="files-not-approvable"
      :data-approve-block="row.indexPending ? 'index-pending' : 'status'"
    >
      {{ row.approveBlockedText }}
    </p>

    <!-- 本地阶段（预检被拒 / 上传中 / 轮询中）——本来就不是服务端状态，单独一行说明 -->
    <p v-if="row.phaseText" class="fur-alert tone-info" data-testid="files-row-phase">
      {{ row.phaseText }}
    </p>

    <!-- 四个诚实字段：能否被检索 / 索引状态 / 索引说明 + 规模。带标签的元信息条，可扫读。 -->
    <div class="fur-fields">
      <span class="fur-f">
        <span class="fur-fk">可检索</span>
        <span class="fur-fv" data-testid="files-row-searchable">{{ row.searchableText }}</span>
      </span>
      <span class="fur-f">
        <span class="fur-fk">索引</span>
        <span class="fur-fv" data-testid="files-row-index-state">{{ row.indexStateText }}</span>
      </span>
      <span class="fur-f">
        <span class="fur-fk">说明</span>
        <span class="fur-fv" data-testid="files-row-index-note">{{ row.indexNoteText }}</span>
      </span>
      <span v-if="row.blockCount != null" class="fur-f">
        <span class="fur-fk">规模</span>
        <span class="fur-fv">契约块 {{ row.blockCount }} · 定位记录 {{ row.locatorCount ?? 0 }}</span>
      </span>
    </div>

    <FilesUploadDetail
      v-if="row.open"
      :detail="row.detail"
      :loading="row.detailLoading"
      :error="row.detailError"
    />
  </li>
</template>

<style scoped>
/* 类名统一 fur- 前缀，避免与 Tailwind v4 工具类重名（仓库已出过两次事故）。 */
.fur-row {
  list-style: none;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-panel);
  padding: 12px 16px 13px;
  box-shadow: var(--shadow-xs);
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.fur-row:hover {
  border-color: var(--color-line-strong);
  box-shadow: var(--shadow-card);
}
.fur-row.is-open {
  border-color: var(--color-accent);
  box-shadow: 0 0 0 1px var(--color-accent-soft), var(--shadow-card);
}
.fur-head {
  display: flex;
  align-items: center;
  gap: 10px;
}
.fur-main {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 10px;
  font: inherit;
  text-align: left;
  padding: 2px 0;
  border: none;
  background: transparent;
  color: var(--color-body);
  cursor: pointer;
}
.fur-file-ico {
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
  color: var(--color-accent);
}
.fur-main:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 2px;
  border-radius: 4px;
}
/* 文件名是主信息：造一个字重与颜色的落差，一眼能定位到记录。 */
.fur-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-text);
}
.fur-meta-line {
  flex-shrink: 0;
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
  font-size: 13.5px;
  color: var(--color-muted);
  max-width: 320px;
}
.fur-type {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 190px;
}
.fur-dot {
  color: var(--color-line);
}
.fur-when {
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.fur-badges {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
/* 状态徽标：浅底 + 同色深字（企业级状态 chip 的常规做法）。
   整块使用饱和纯色会让一屏里出现十几个高饱和蓝块，正是「杂乱」的主要来源。 */
.fur-badge {
  flex-shrink: 0;
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1.6;
  padding: 1px 9px;
  border-radius: 999px;
  border: 1px solid transparent;
  background: var(--color-surface-sunken);
  color: var(--color-body);
  white-space: nowrap;
}
.fur-badge.tone-info {
  background: var(--color-info-soft);
  color: var(--color-info);
  font-weight: 600;
}
.fur-badge.tone-ok {
  background: var(--color-ok-soft);
  color: var(--color-ok);
}
.fur-badge.tone-warn {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.fur-badge.tone-bad {
  background: var(--color-danger-soft);
  color: var(--color-danger);
}
.fur-caret {
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
  color: var(--color-muted);
  transform: rotate(-90deg);
  transition: transform 0.15s ease;
}
.fur-caret.is-open {
  transform: rotate(0deg);
}
.fur-approve {
  flex-shrink: 0;
  font: inherit;
  font-size: 13.5px;
  font-weight: 600;
  padding: 6px 14px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: var(--color-accent);
  color: #ffffff;
  cursor: pointer;
  transition: background 0.15s;
}
.fur-approve:hover:not(:disabled) {
  background: var(--color-accent-hover);
}
.fur-approve:disabled {
  opacity: 0.6;
  cursor: default;
}

/* ── 5 态流水线微轨 ── */
.fur-track {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 0;
  margin: 10px 0 0;
  padding: 7px 10px;
  list-style: none;
  border-radius: 9px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
}
.fur-stage {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13.5px;
  color: var(--color-muted);
}
.fur-stage:not(:last-child)::after {
  content: '';
  display: inline-block;
  width: 22px;
  height: 1px;
  margin: 0 8px;
  background: var(--color-line-strong);
}
.fur-stage-dot {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  display: inline-grid;
  place-items: center;
  flex-shrink: 0;
  border: 1px solid var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-muted);
}
.fur-stage-pip {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}
.fur-stage.is-ok {
  color: var(--color-ok);
  font-weight: 500;
}
.fur-stage.is-ok .fur-stage-dot {
  border-color: transparent;
  background: var(--color-ok-soft);
  color: var(--color-ok);
}
.fur-stage.is-warn {
  color: var(--color-warn);
  font-weight: 600;
}
.fur-stage.is-warn .fur-stage-dot {
  border-color: rgba(180, 83, 9, 0.35);
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.fur-stage.is-bad {
  color: var(--color-danger);
  font-weight: 600;
}
.fur-stage.is-bad .fur-stage-dot {
  border-color: transparent;
  background: var(--color-danger-soft);
  color: var(--color-danger);
}
.fur-stage.is-active {
  color: var(--color-accent);
  font-weight: 600;
}
.fur-stage.is-active .fur-stage-dot {
  border-color: var(--color-accent);
  background: var(--color-accent-soft);
  color: var(--color-accent);
}
.fur-stage.is-idle .fur-stage-pip {
  background: var(--color-line-strong);
}

/* 警示行：语义色条仅用于 warn/bad/ok/muted；info 提示遵照 §3.1 无蓝竖线 */
.fur-alert {
  margin: 8px 0 0;
  padding: 6px 10px;
  font-size: 13.5px;
  line-height: 1.65;
  border-radius: 8px;
  border-left: 2px solid var(--color-muted);
  background: var(--color-surface-subtle);
  color: var(--color-body);
  word-break: break-word;
}
.fur-alert.tone-info {
  border-left: none;
  background: var(--color-info-soft);
  color: var(--color-text);
}
.fur-alert.tone-ok {
  border-left-color: var(--color-ok);
  background: var(--color-ok-soft);
  color: var(--color-ok);
}
.fur-alert.tone-warn {
  border-left-color: var(--color-warn);
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.fur-alert.tone-bad {
  border-left-color: var(--color-danger);
  background: var(--color-danger-soft);
  color: var(--color-danger);
}
/* 元信息条：标签固定灰、值用正文色，等宽数字；一行排不下就换行，不横向滚动。 */
.fur-fields {
  display: flex;
  flex-wrap: wrap;
  gap: 3px 18px;
  margin-top: 8px;
  padding-top: 7px;
  border-top: 1px dashed var(--color-line);
}
.fur-f {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  min-width: 0;
  font-size: 13.5px;
  line-height: 1.6;
}
.fur-fk {
  flex-shrink: 0;
  color: var(--color-muted);
}
.fur-fv {
  color: var(--color-body);
  word-break: break-word;
}
</style>
