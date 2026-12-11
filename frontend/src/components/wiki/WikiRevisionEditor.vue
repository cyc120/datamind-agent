<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { createWikiRevision } from '../../api/client'
import type {
  WikiCreateRevisionResult,
  WikiEvidenceRef,
  WikiGraphRelation,
  WikiRevision,
} from '../../api/types'
import { renderMarkdown } from './markdown'
import {
  WIKI_REVISION_LIMITS,
  buildRevisionPayload,
  editableAssertionsFrom,
  utf8ByteLength,
  type EditableAssertionDraft,
} from './wikiMutationPayload'
import WikiIcon from './WikiIcon.vue'

const props = defineProps<{
  entryId: string
  baseRevision: WikiRevision | null
  initialTitle: string
  relations: WikiGraphRelation[]
  evidenceRefs: WikiEvidenceRef[]
}>()

const emit = defineEmits<{
  cancel: []
  created: [result: WikiCreateRevisionResult]
  'reload-baseline': []
}>()

const title = ref('')
const bodyMarkdown = ref('')
const changeNote = ref('')
const citations = ref<Array<{ marker: string; evidence_ref_id: string }>>([])
const assertions = ref<EditableAssertionDraft[]>([])
const viewMode = ref<'edit' | 'preview' | 'split'>('split')
const textareaRef = ref<HTMLTextAreaElement | null>(null)
const submitting = ref(false)
const submitError = ref('')
const versionConflict = ref(false)

function resetFromProps(): void {
  title.value = props.baseRevision?.title || props.initialTitle || ''
  bodyMarkdown.value = props.baseRevision?.body_markdown || ''
  changeNote.value = ''
  citations.value = (props.baseRevision?.citations ?? []).map((item) => ({
    marker: String(item.marker),
    evidence_ref_id: String(item.evidence_ref_id),
  }))
  assertions.value = editableAssertionsFrom(props.baseRevision?.assertions)
  submitError.value = ''
  versionConflict.value = false
}

watch(() => props.baseRevision?.revision_id, resetFromProps, { immediate: true })

const previewHtml = computed(() => renderMarkdown(bodyMarkdown.value))
const bodyBytes = computed(() => utf8ByteLength(bodyMarkdown.value))
const bodyOverLimit = computed(() => bodyBytes.value > WIKI_REVISION_LIMITS.bodyMaxBytes)

const availableEvidence = computed(() => {
  const seen = new Set<string>()
  const out: Array<{ id: string; label: string }> = []
  for (const ev of props.evidenceRefs) {
    if (!ev.evidence_ref_id || seen.has(ev.evidence_ref_id)) continue
    seen.add(ev.evidence_ref_id)
    out.push({ id: ev.evidence_ref_id, label: ev.source_ref || ev.source_kind || ev.evidence_ref_id })
  }
  for (const c of citations.value) {
    if (!c.evidence_ref_id || seen.has(c.evidence_ref_id)) continue
    seen.add(c.evidence_ref_id)
    out.push({ id: c.evidence_ref_id, label: c.evidence_ref_id })
  }
  return out
})

function nextMarkerFor(evidenceRefId: string): string {
  const existing = citations.value.find((c) => c.evidence_ref_id === evidenceRefId)
  if (existing) return existing.marker
  let maxNum = 0
  for (const c of citations.value) {
    const m = /^\[(\d+)\]$/.exec(c.marker.trim())
    if (m) maxNum = Math.max(maxNum, Number(m[1]))
  }
  const marker = `[${maxNum + 1}]`
  citations.value = [...citations.value, { marker, evidence_ref_id: evidenceRefId }]
  return marker
}

function insertCitation(evidenceRefId: string): void {
  const marker = nextMarkerFor(evidenceRefId)
  const el = textareaRef.value
  if (!el) {
    bodyMarkdown.value = `${bodyMarkdown.value} ${marker}`
    return
  }
  const start = el.selectionStart ?? bodyMarkdown.value.length
  const end = el.selectionEnd ?? start
  const before = bodyMarkdown.value.slice(0, start)
  const after = bodyMarkdown.value.slice(end)
  bodyMarkdown.value = `${before}${marker}${after}`
  requestAnimationFrame(() => {
    el.focus()
    const cursor = start + marker.length
    el.setSelectionRange(cursor, cursor)
  })
}

async function submit(): Promise<void> {
  submitError.value = ''
  versionConflict.value = false
  const built = buildRevisionPayload({
    baseRevisionId: props.baseRevision?.revision_id ?? null,
    title: title.value,
    bodyMarkdown: bodyMarkdown.value,
    changeNote: changeNote.value,
    citations: citations.value,
    assertions: assertions.value,
    relations: props.relations,
  })
  if (!built.payload) {
    submitError.value = built.errors.join(' ')
    return
  }
  submitting.value = true
  try {
    const result = await createWikiRevision(props.entryId, built.payload)
    emit('created', result)
  } catch (err: any) {
    const code = String(err?.errorCode || '')
    if (code === 'WIKI_VERSION_CONFLICT') {
      versionConflict.value = true
      submitError.value = '基线版本已过时（WIKI_VERSION_CONFLICT）：该词条已有更新的分支或版本。你的编辑内容仍保留在下方，可刷新基线后再合并提交。'
    } else if (code === 'WIKI_PERMISSION_DENIED') {
      submitError.value = '无编辑权限（WIKI_PERMISSION_DENIED）：创建新版本需要 reviewer 或 admin 角色。'
    } else if (code === 'WIKI_REFERENCE_INVALID') {
      submitError.value = `引用或主张校验未通过（WIKI_REFERENCE_INVALID）：${err?.message || ''}`
    } else {
      submitError.value = err?.message || '提交新版本失败，请稍后重试。'
    }
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <section class="wre-card" data-testid="wiki-revision-editor" aria-label="修订词条并创建新版本">
    <header class="wre-head">
      <div class="wre-title-row">
        <span class="wre-head-ico" aria-hidden="true"><WikiIcon name="edit-doc" :size="16" /></span>
        <h2>修订词条（生成不可变新版本）</h2>
        <span class="wre-role-pill">草稿修订</span>
        <span class="wre-base">基线：<code class="tabular-mono">{{ baseRevision?.revision_id ? `${baseRevision.revision_id.slice(0, 12)}…` : '首版 (null)' }}</code></span>
      </div>
      <div class="wre-modes" role="group" aria-label="编辑视图模式">
        <button type="button" class="wre-mode-btn" :aria-pressed="viewMode === 'edit'" @click="viewMode = 'edit'">编辑</button>
        <button type="button" class="wre-mode-btn" :aria-pressed="viewMode === 'split'" @click="viewMode = 'split'">分栏</button>
        <button type="button" class="wre-mode-btn" :aria-pressed="viewMode === 'preview'" @click="viewMode = 'preview'">预览</button>
      </div>
    </header>

    <div class="wre-content">
    <label class="wre-field">
      <span>词条标题</span>
      <input v-model="title" type="text" class="wre-input" maxlength="200" data-testid="editor-title" />
    </label>

    <div v-if="availableEvidence.length" class="wre-cite-bar">
      <span class="wre-cite-label">插入已有证据引用：</span>
      <button
        v-for="ev in availableEvidence.slice(0, 10)"
        :key="ev.id"
        type="button"
        class="wre-cite-chip"
        :title="`插入 ${ev.id}`"
        @click="insertCitation(ev.id)"
      >+ {{ ev.label }}</button>
    </div>

    <div class="wre-pane" :class="`is-${viewMode}`">
      <label v-show="viewMode !== 'preview'" class="wre-editor-col">
        <span class="wre-col-head">
          <span>正文 Markdown</span>
          <small :class="{ 'is-over': bodyOverLimit }">{{ Math.ceil(bodyBytes / 1024) }} / 256 KiB</small>
        </span>
        <textarea
          ref="textareaRef"
          v-model="bodyMarkdown"
          class="wre-textarea"
          rows="14"
          data-testid="editor-body"
          placeholder="输入词条正文 Markdown（支持标题、列表、表格、引用与 [1] 证据编号）"
        />
      </label>

      <div v-show="viewMode !== 'edit'" class="wre-preview-col" aria-label="实时预览">
        <span class="wre-col-head"><span>实时预览</span></span>
        <div v-if="previewHtml" class="wre-md" v-html="previewHtml" />
        <p v-else class="wre-muted">（正文为空）</p>
      </div>
    </div>

    <details v-if="assertions.length" class="wre-assertions-fold">
      <summary>调整结构化主张数值（共 {{ assertions.length }} 条；修改数值后后端将重置对应项为「未核验」）</summary>
      <ul class="wre-assertion-list">
        <li v-for="(item, idx) in assertions" :key="`${item.metric}-${idx}`" class="wre-assertion-row">
          <span class="wre-assertion-metric">{{ item.metric || `主张 #${idx + 1}` }}</span>
          <label>
            <span>原始值</span>
            <input v-model="item.raw_value" type="text" class="wre-mini-input" />
          </label>
          <label>
            <span>原始单位</span>
            <input v-model="item.raw_unit" type="text" class="wre-mini-input" />
          </label>
          <label>
            <span>归一值</span>
            <input v-model="item.normalized_value" type="text" class="wre-mini-input" />
          </label>
          <label>
            <span>归一单位</span>
            <input v-model="item.normalized_unit" type="text" class="wre-mini-input" />
          </label>
        </li>
      </ul>
    </details>

    <label class="wre-field">
      <span>变更说明（可选）</span>
      <input
        v-model="changeNote"
        type="text"
        class="wre-input"
        maxlength="240"
        data-testid="editor-change-note"
        placeholder="例如：按最新批次质检报告修正温度范围说明"
      />
    </label>

    <p v-if="submitError" class="wre-error" role="alert" data-testid="editor-error">
      {{ submitError }}
      <button
        v-if="versionConflict"
        type="button"
        class="wre-inline-btn"
        @click="emit('reload-baseline')"
      >读取最新词条</button>
    </p>

    <footer class="wre-actions">
      <button
        type="button"
        class="wre-submit"
        :disabled="submitting || bodyOverLimit"
        data-testid="editor-submit"
        @click="submit"
      >{{ submitting ? '提交中…' : '保存为新版本' }}</button>
      <button type="button" class="wre-cancel" :disabled="submitting" @click="emit('cancel')">取消</button>
      <span class="wre-hint">已保存的历史版本不可覆盖；提交将基于当前基线生成新草稿版本。</span>
    </footer>
    </div>
  </section>
</template>

<style scoped>
.wre-card {
  border: 1px solid var(--color-line);
  border-radius: 14px;
  background: var(--color-panel);
  display: flex;
  flex-direction: column;
  box-shadow: var(--shadow-card);
}
.wre-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
  padding: 12px 18px;
  border-bottom: 1px solid var(--color-line);
  border-radius: 13px 13px 0 0;
  background: var(--color-panel);
}
.wre-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.wre-head-ico {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  border: 0;
  background: var(--color-info-soft);
  color: var(--color-accent);
  flex-shrink: 0;
}
.wre-title-row h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 650;
  color: var(--color-text);
}
.wre-role-pill {
  padding: 1px 8px;
  border-radius: 6px;
  border: 0;
  background: var(--color-info-soft);
  color: var(--color-info);
  font-size: 13.5px;
  font-weight: 500;
}
.wre-base {
  font-size: 13.5px;
  color: var(--color-muted);
}
.wre-content {
  padding: 15px 18px 17px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.wre-modes {
  display: inline-flex;
  gap: 3px;
  padding: 2px;
  border: 1px solid var(--color-line);
  border-radius: 8px;
  background: var(--color-panel);
}
.wre-mode-btn {
  padding: 3px 10px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.wre-mode-btn[aria-pressed='true'] {
  background: var(--color-panel);
  border-color: var(--color-line);
  color: var(--color-accent);
  font-weight: 600;
  box-shadow: var(--shadow-xs);
}
.wre-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 13.5px;
  color: var(--color-body);
}
.wre-input {
  width: 100%;
  box-sizing: border-box;
  padding: 7px 10px;
  border: 1px solid var(--color-line-strong);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-text);
  font: inherit;
  font-size: 13.5px;
}
.wre-input:focus {
  outline: none;
  border-color: var(--color-line-strong);
  box-shadow: var(--shadow-card);
}
.wre-cite-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 13.5px;
}
.wre-cite-label {
  color: var(--color-muted);
}
.wre-cite-chip {
  padding: 2px 9px;
  border: 1px solid var(--color-line);
  border-radius: 999px;
  background: var(--color-surface-subtle);
  color: var(--color-accent);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.wre-cite-chip:hover {
  border-color: var(--color-line-strong);
  background: var(--color-info-soft);
}
.wre-pane {
  display: grid;
  gap: 12px;
}
.wre-pane.is-split {
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
}
.wre-editor-col,
.wre-preview-col {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}
.wre-col-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 13.5px;
  color: var(--color-muted);
}
.wre-col-head .is-over {
  color: var(--color-danger);
  font-weight: 600;
}
.wre-textarea {
  width: 100%;
  box-sizing: border-box;
  min-height: 240px;
  padding: 10px 12px;
  border: 1px solid var(--color-line-strong);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-text);
  font-family: var(--font-mono);
  font-size: 13.5px;
  line-height: 1.65;
  resize: vertical;
}
.wre-textarea:focus {
  outline: none;
  border-color: var(--color-line-strong);
  box-shadow: var(--shadow-card);
}
.wre-preview-col {
  border: 1px solid var(--color-line);
  border-radius: 8px;
  padding: 10px 12px;
  background: var(--color-surface-subtle);
  max-height: 360px;
  overflow: auto;
}
.wre-md {
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-text);
}
.wre-md :deep(table) {
  border-collapse: collapse;
  width: 100%;
  font-size: 13.5px;
}
.wre-md :deep(th),
.wre-md :deep(td) {
  border: 1px solid var(--color-line);
  padding: 5px 8px;
}
.wre-muted {
  margin: 0;
  color: var(--color-muted);
  font-size: 13.5px;
}
.wre-assertions-fold {
  border: 1px solid var(--color-line);
  border-radius: 8px;
  padding: 9px 12px;
  background: var(--color-surface-subtle);
  font-size: 13.5px;
}
.wre-assertions-fold summary {
  cursor: pointer;
  font-weight: 600;
  color: var(--color-body);
}
.wre-assertion-list {
  list-style: none;
  margin: 10px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.wre-assertion-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
  padding-top: 8px;
  border-top: 1px solid var(--color-line);
}
.wre-assertion-metric {
  font-weight: 600;
  min-width: 120px;
}
.wre-assertion-row label {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 13.5px;
  color: var(--color-muted);
}
.wre-mini-input {
  width: 96px;
  padding: 4px 7px;
  border: 1px solid var(--color-line-strong);
  border-radius: 6px;
  background: var(--color-panel);
  color: var(--color-text);
  font: inherit;
  font-size: 13.5px;
}
.wre-error {
  margin: 0;
  padding: 8px 11px;
  border-radius: 8px;
  background: var(--color-danger-soft);
  color: var(--color-danger);
  font-size: 13.5px;
}
.wre-inline-btn {
  margin-left: 8px;
  padding: 2px 9px;
  border: 1px solid var(--color-line-strong);
  border-radius: 6px;
  background: var(--color-panel);
  color: var(--color-danger);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.wre-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
}
.wre-submit {
  padding: 7px 16px;
  min-height: 36px;
  border: 0;
  border-radius: 8px;
  background: var(--color-accent);
  color: #ffffff;
  font: inherit;
  font-size: 13.5px;
  font-weight: 600;
  cursor: pointer;
}
.wre-submit:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.wre-cancel {
  padding: 7px 14px;
  min-height: 36px;
  border: 1px solid var(--color-line-strong);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.wre-hint {
  font-size: 13.5px;
  color: var(--color-muted);
}
</style>
