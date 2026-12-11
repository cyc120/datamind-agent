<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { WikiRevision, WikiRevisionSummary } from '../../api/types'
import { readWiki, type WikiError } from './readWiki'
import { useWikiRequests } from './wikiRequests'
import { diffAssertions, diffCitations, diffMarkdownLines } from './revisionDiff'
import WikiIcon from './WikiIcon.vue'

const group = useWikiRequests()

const props = defineProps<{
  entryId: string
  currentRevision: WikiRevision
  revisions: WikiRevisionSummary[]
}>()

const emit = defineEmits<{ close: [] }>()

const candidateRevisions = computed(() =>
  props.revisions.filter((row) => row.revision_id !== props.currentRevision.revision_id),
)

const compareId = ref('')
const compareRevision = ref<WikiRevision | null>(null)
const loading = ref(false)
const error = ref('')
const onlyChanges = ref(false)

watch(
  [() => props.currentRevision.revision_id, candidateRevisions],
  () => {
    const base = props.currentRevision.base_revision_id
    if (base && candidateRevisions.value.some((row) => row.revision_id === base)) {
      compareId.value = base
    } else {
      compareId.value = candidateRevisions.value[0]?.revision_id ?? ''
    }
  },
  { immediate: true },
)

watch(
  [() => props.entryId, compareId],
  async ([entryId, revId], _, onCleanup) => {
    let active = true
    onCleanup(() => { active = false })
    compareRevision.value = null
    error.value = ''
    if (!entryId || !revId) return
    loading.value = true
    try {
      const result = await readWiki<WikiRevision | { revision?: WikiRevision }>(
        `/v1/wiki/entries/${encodeURIComponent(entryId)}/revisions/${encodeURIComponent(revId)}`,
        group,
      )
      if (!active) return
      const payload = result.data as WikiRevision & { revision?: WikiRevision }
      compareRevision.value = payload.revision ?? payload
    } catch (err) {
      if (!active) return
      error.value = (err as WikiError)?.message || '读取对比版本失败'
    } finally {
      if (active) loading.value = false
    }
  },
  { immediate: true },
)

const sameBodyHash = computed(() =>
  Boolean(
    compareRevision.value?.body_sha256 &&
    props.currentRevision.body_sha256 &&
    compareRevision.value.body_sha256 === props.currentRevision.body_sha256,
  ),
)

const lineDiff = computed(() =>
  compareRevision.value
    ? diffMarkdownLines(compareRevision.value.body_markdown, props.currentRevision.body_markdown)
    : [],
)

const visibleLines = computed(() =>
  onlyChanges.value ? lineDiff.value.filter((line) => line.kind !== 'same') : lineDiff.value,
)

const lineCounts = computed(() => {
  let added = 0
  let removed = 0
  for (const line of lineDiff.value) {
    if (line.kind === 'add') added += 1
    else if (line.kind === 'remove') removed += 1
  }
  return { added, removed }
})

const assertionDiff = computed(() =>
  compareRevision.value
    ? diffAssertions(compareRevision.value.assertions, props.currentRevision.assertions)
    : [],
)

const citationDiff = computed(() =>
  compareRevision.value
    ? diffCitations(compareRevision.value.citations, props.currentRevision.citations)
    : { added: [], removed: [], kept: [] },
)

function shortId(id?: string | null): string {
  return id ? `${id.slice(0, 12)}…` : '—'
}

const ASSERTION_KIND_LABEL: Record<string, string> = {
  added: '新增',
  removed: '移除',
  changed: '有变更',
  unchanged: '未变化',
}
</script>

<template>
  <section class="wrd-panel" data-testid="wiki-revision-diff" aria-label="版本差异对比">
    <header class="wrd-head">
      <div class="wrd-title">
        <span class="wrd-head-ico" aria-hidden="true"><WikiIcon name="diff" :size="16" /></span>
        <h3>版本对比</h3>
        <span class="wrd-role-pill">差异对比</span>
      </div>
      <label class="wrd-picker">
        <span>基准版本</span>
        <select v-model="compareId" class="wrd-select" data-testid="diff-compare-select">
          <option v-if="!candidateRevisions.length" value="">没有其它可见版本</option>
          <option v-for="row in candidateRevisions" :key="row.revision_id" :value="row.revision_id">
            {{ shortId(row.revision_id) }} · {{ row.status }}
          </option>
        </select>
      </label>
      <label class="wrd-toggle">
        <input v-model="onlyChanges" type="checkbox" />
        <span>仅看变更行</span>
      </label>
      <button type="button" class="wrd-close" @click="emit('close')">
        <WikiIcon name="close" :size="14" />收起对比
      </button>
    </header>

    <div class="wrd-content">
    <p v-if="!candidateRevisions.length" class="wrd-note">该词条目前只有一个可见版本，无法进行版本对比。</p>
    <p v-else-if="loading" class="wrd-note" role="status">正在读取对比版本…</p>
    <p v-else-if="error" class="wrd-error" role="alert">{{ error }}</p>
    <template v-else-if="compareRevision">
      <div class="wrd-summary">
        <span>对比方向：<code>{{ shortId(compareRevision.revision_id) }}</code> → 当前 <code>{{ shortId(currentRevision.revision_id) }}</code></span>
        <span v-if="sameBodyHash" class="wrd-badge">正文逐字节一致</span>
        <span v-else class="wrd-badge">新增 +{{ lineCounts.added }} 行 · 删除 -{{ lineCounts.removed }} 行</span>
        <span class="wrd-badge">
          引用：+{{ citationDiff.added.length }} / -{{ citationDiff.removed.length }} / 保留 {{ citationDiff.kept.length }}
        </span>
      </div>

      <div v-if="!sameBodyHash" class="wrd-block">
        <h4>正文变更</h4>
        <ol v-if="visibleLines.length" class="wrd-lines">
          <li
            v-for="(line, idx) in visibleLines"
            :key="idx"
            class="wrd-line"
            :class="`is-${line.kind}`"
          >
            <span class="wrd-ln">{{ line.oldNo ?? '' }}</span>
            <span class="wrd-ln">{{ line.newNo ?? '' }}</span>
            <span class="wrd-prefix" aria-hidden="true">{{ line.kind === 'add' ? '+' : line.kind === 'remove' ? '-' : ' ' }}</span>
            <span class="wrd-text">{{ line.text || ' ' }}</span>
          </li>
        </ol>
        <p v-else class="wrd-note">无正文行级差异。</p>
      </div>

      <div v-if="assertionDiff.length" class="wrd-block">
        <h4>主张变更（{{ assertionDiff.filter((item) => item.kind !== 'unchanged').length }} 项变化 / 共 {{ assertionDiff.length }} 项）</h4>
        <ul class="wrd-assertions">
          <li v-for="item in assertionDiff" :key="item.key" class="wrd-assertion" :class="`is-${item.kind}`">
            <span class="wrd-tag">{{ ASSERTION_KIND_LABEL[item.kind] }}</span>
            <strong>{{ item.metric }}</strong>
            <span v-if="item.changedFields.length" class="wrd-fields">变更字段：{{ item.changedFields.join('、') }}</span>
            <div v-if="item.kind !== 'unchanged'" class="wrd-vals">
              <span v-if="item.before">原值：{{ item.before.raw_value ?? '—' }} {{ item.before.raw_unit ?? '' }}（{{ item.before.verification?.status ?? '—' }}）</span>
              <span v-if="item.after">现值：{{ item.after.raw_value ?? '—' }} {{ item.after.raw_unit ?? '' }}（{{ item.after.verification?.status ?? '—' }}）</span>
            </div>
          </li>
        </ul>
      </div>
    </template>
    </div>
  </section>
</template>

<style scoped>
.wrd-panel {
  border: 1px solid var(--color-line);
  border-radius: 14px;
  background: var(--color-panel);
  box-shadow: var(--shadow-card);
  display: flex;
  flex-direction: column;
}
.wrd-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
  padding: 12px 16px;
  border-bottom: 1px solid var(--color-line);
  border-radius: 13px 13px 0 0;
  background: var(--color-panel);
}
.wrd-title {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.wrd-head-ico {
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
.wrd-title h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 650;
  color: var(--color-text);
}
.wrd-role-pill {
  padding: 1px 8px;
  border-radius: 6px;
  border: 0;
  background: var(--color-info-soft);
  color: var(--color-info);
  font-size: 13.5px;
  font-weight: 500;
}
.wrd-content {
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.wrd-picker {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13.5px;
  color: var(--color-body);
}
.wrd-select {
  padding: 4px 9px;
  border: 1px solid var(--color-line-strong);
  border-radius: 7px;
  background: var(--color-panel);
  color: var(--color-text);
  font: inherit;
  font-size: 13.5px;
}
.wrd-toggle {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 13.5px;
  color: var(--color-body);
  cursor: pointer;
}
.wrd-close {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border: 1px solid var(--color-line-strong);
  border-radius: 7px;
  background: var(--color-panel);
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.wrd-close:hover {
  border-color: var(--color-line-strong);
  color: var(--color-accent);
}
.wrd-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 12px;
  align-items: center;
  font-size: 13.5px;
  color: var(--color-body);
}
.wrd-badge {
  padding: 2px 10px;
  border-radius: 999px;
  border: 1px solid var(--color-line);
  background: var(--color-surface-subtle);
  font-size: 13.5px;
}
.wrd-note {
  margin: 0;
  font-size: 13.5px;
  color: var(--color-muted);
}
.wrd-error {
  margin: 0;
  font-size: 13.5px;
  color: var(--color-danger);
}
.wrd-block h4 {
  margin: 0 0 6px;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-text);
}
.wrd-lines {
  list-style: none;
  margin: 0;
  padding: 0;
  border: 1px solid var(--color-line);
  border-radius: 8px;
  overflow: auto;
  max-height: 360px;
  font-family: var(--font-mono);
  font-size: 13.5px;
  line-height: 1.6;
}
.wrd-line {
  display: grid;
  grid-template-columns: 38px 38px 20px minmax(0, 1fr);
  padding: 2px 8px;
  white-space: pre-wrap;
  word-break: break-word;
}
.wrd-line.is-add {
  background: var(--color-ok-soft);
}
.wrd-line.is-remove {
  background: var(--color-danger-soft);
}
.wrd-ln {
  color: var(--color-muted);
  text-align: right;
  padding-right: 6px;
  user-select: none;
}
.wrd-prefix {
  font-weight: 700;
  text-align: center;
}
.wrd-line.is-add .wrd-prefix { color: var(--color-ok); }
.wrd-line.is-remove .wrd-prefix { color: var(--color-danger); }
.wrd-assertions {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.wrd-assertion {
  padding: 9px 11px;
  border: 1px solid var(--color-line);
  border-radius: 8px;
  font-size: 13.5px;
  display: flex;
  flex-wrap: wrap;
  gap: 5px 10px;
  align-items: baseline;
}
.wrd-tag {
  padding: 1px 8px;
  border-radius: 6px;
  border: 0;
  font-size: 13.5px;
  font-weight: 600;
}
.wrd-assertion.is-changed .wrd-tag {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.wrd-assertion.is-added .wrd-tag {
  background: var(--color-ok-soft);
  color: var(--color-ok);
}
.wrd-assertion.is-removed .wrd-tag {
  background: var(--color-danger-soft);
  color: var(--color-danger);
}
.wrd-fields {
  color: var(--color-muted);
  font-size: 13.5px;
}
.wrd-vals {
  width: 100%;
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  font-size: 13.5px;
  color: var(--color-body);
}
</style>
