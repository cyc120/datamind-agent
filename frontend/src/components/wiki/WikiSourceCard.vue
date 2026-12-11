<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { pageImageUrl } from '../../api/client'
import type { WikiEvidenceRef } from '../../api/types'
import { locatorVerdict, validPageNo } from '../fields/locator'
import WikiIcon from './WikiIcon.vue'
import WikiPageLightbox from './WikiPageLightbox.vue'
import { markFor } from './wikiStatus'

const props = defineProps<{
  item: WikiEvidenceRef
  first: boolean
  standalone?: boolean
  anchorId?: string
  highlighted?: boolean
  showTechnical?: boolean
}>()
const expanded = ref(props.first)
const lightboxOpen = ref(false)
const status = computed(() => {
  const validity = props.item.source_validity
  return validity === 'unavailable' || validity === 'stale' ? markFor('source', validity) : null
})
const location = computed(() => {
  const locator = props.item.locator
  if (!locator) return ''
  const pageNo = validPageNo(locator.page_no)
  if (pageNo !== null) return `第 ${pageNo} 页`
  if (locator.locator_kind === 'sql_record') return '数据记录'
  if (locator.locator_kind === 'sql_aggregate') return '汇总结果'
  if (locator.locator_kind === 'text_span') return '文本片段'
  return ''
})
const excerpt = computed(() => {
  const item = props.item
  if (item.excerpt_withheld) return '当前权限无法查看原文。'
  if (item.source_validity === 'unavailable') return '来源原文暂不可用。'
  if (item.excerpt_available === false || !item.excerpt) return '当前来源没有可显示的摘录。'
  return item.excerpt
})
const missingFields = computed(() => {
  const fields = props.item.provenance_incomplete?.missing_fields
  return Array.isArray(fields) ? fields.join('、') : ''
})
const page = computed(() => {
  const e = props.item,
    l = e.locator,
    v = e.source_version
  if (
    !l ||
    e.excerpt_withheld ||
    e.source_validity !== 'current' ||
    (l.locator_kind !== 'pdf_region' && l.locator_kind !== 'text_span')
  )
    return null
  const pageNo = validPageNo(l.page_no)
  const doc = l.document_id ?? e.source_ref,
    sha = v?.source_sha256?.replace(/^sha256:/, '')
  if (
    pageNo === null ||
    typeof doc !== 'string' ||
    !doc.trim() ||
    !v?.document_version ||
    !sha ||
    !/^[a-f0-9]{64}$/.test(sha)
  )
    return null
  const url = pageImageUrl(doc, pageNo, { version: v.document_version, sha256: sha })
  const verdict = locatorVerdict({
    ...l,
    page_size: l.page_size ?? [l.page_width, l.page_height],
  } as Parameters<typeof locatorVerdict>[0])
  if (l.locator_kind !== 'pdf_region' || !verdict.drawable) return { url, box: null }
  const [x, y, r, b] = verdict.bbox,
    [w, h] = verdict.pageSize
  if (x < 0 || y < 0 || r > w || b > h) return { url, box: null }
  return {
    url,
    box: {
      left: (x / w) * 100 + '%',
      top: (y / h) * 100 + '%',
      width: ((r - x) / w) * 100 + '%',
      height: ((b - y) / h) * 100 + '%',
    },
  }
})
const state = ref('loading')
watch(() => page.value?.url, () => (state.value = 'loading'))
watch([() => props.first, () => props.item.evidence_ref_id], () => {
  expanded.value = props.first
  lightboxOpen.value = false
})
watch(() => props.highlighted, (isHighlighted) => {
  if (isHighlighted) expanded.value = true
})
const pageTitle = computed(() =>
  [props.item.source_ref || props.item.source_kind || '来源原页', location.value].filter(Boolean).join(' · '),
)
</script>
<template>
  <details
    :id="anchorId || undefined"
    class="source"
    :class="{ 'is-highlighted': highlighted }"
    tabindex="-1"
    :open="expanded"
    @toggle="expanded = ($event.target as HTMLDetailsElement).open"
  >
    <summary class="source-summary">
      <span class="source-head-main">
        <WikiIcon name="kind-evidence" :size="14" />
        <span>{{ standalone ? '原文摘录' : item.source_ref || item.source_kind || '来源记录' }}</span>
      </span>
      <span v-if="location" class="loc-pill tabular-mono">{{ location }}</span>
    </summary>
    <p v-if="status" class="source-status" :class="`tone-${status.tone}`">
      <WikiIcon :name="status.icon" :size="14" />{{ status.text }}
    </p>
    <p class="excerpt">{{ excerpt }}</p>
    <div v-if="expanded && page" class="source-page">
      <div class="source-page-actions">
        <button
          type="button"
          class="zoom-page-btn"
          data-testid="wiki-source-zoom"
          @click="lightboxOpen = true"
        ><WikiIcon name="zoom-in" :size="14" />放大原页</button>
        <a :href="page.url" target="_blank" rel="noopener noreferrer">新标签打开 <WikiIcon name="ext-link" :size="14" /></a>
      </div>
      <div v-if="state !== 'error'" class="paper" @click="lightboxOpen = true">
        <img
          :key="page.url"
          :src="page.url"
          alt="来源原页"
          @load="state = 'ready'"
          @error="state = 'error'"
        /><i v-if="state === 'ready' && page.box" :style="page.box" />
      </div>
      <p v-else>原页预览暂不可用。</p>
      <WikiPageLightbox
        :open="lightboxOpen"
        :image-url="page.url"
        :title="pageTitle"
        :box="page.box"
        @close="lightboxOpen = false"
      />
    </div>
    <details v-if="item.provenance_incomplete?.applies" class="provenance-gap">
      <summary>历史出处不完整</summary>
      <p v-if="missingFields">缺失字段 {{ missingFields }}</p>
      <p v-if="item.provenance_incomplete.reason_code">原因 {{ item.provenance_incomplete.reason_code }}</p>
    </details>
    <details v-if="showTechnical" class="source-tech">
      <summary>技术信息（引用 id / 来源版本 / 哈希）</summary>
      <dl class="tech-kv">
        <dt>引用 id</dt>
        <dd>{{ item.evidence_ref_id }}</dd>
        <dt>内容摘要</dt>
        <dd>{{ item.content_sha256 || '（字段缺失）' }}</dd>
        <dt>指纹</dt>
        <dd>{{ item.fingerprint || '（字段缺失）' }}</dd>
        <template v-if="item.source_version">
          <dt>来源版本</dt>
          <dd>{{ JSON.stringify(item.source_version) }}</dd>
        </template>
      </dl>
    </details>
  </details>
</template>
<style scoped>
.source {
  border: 1px solid var(--color-line);
  border-radius: 10px;
  margin: 6px 0;
  overflow: hidden;
  background: var(--color-panel);
  box-shadow: var(--shadow-xs);
  font-size: 13.5px;
  transition: border-color 0.2s, box-shadow 0.2s;
}
.source.is-highlighted {
  border-color: var(--color-line-strong);
  box-shadow: var(--shadow-float);
}
.source-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 10px;
  padding: 9px 12px;
  background: var(--color-surface-subtle);
  font-weight: 600;
  cursor: pointer;
  overflow-wrap: anywhere;
  list-style: none;
}
.source-summary::-webkit-details-marker {
  display: none;
}
.source-head-main {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.loc-pill {
  padding: 1px 8px;
  border: 1px solid var(--color-line);
  border-radius: 999px;
  background: var(--color-panel);
  color: var(--color-muted);
  font-size: 13.5px;
  font-weight: 500;
}
.source p {
  margin: 8px 12px;
}
.excerpt {
  white-space: pre-line;
  max-height: 16em;
  overflow: auto;
  line-height: 1.65;
}
.source-status {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 8px;
  border: 0;
  font-size: 13.5px;
  font-weight: 500;
}
.source-status.tone-warn {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.source-status.tone-danger {
  background: var(--color-danger-soft);
  color: var(--color-danger);
}
.provenance-gap {
  margin: 8px 12px;
  color: var(--color-warn);
  font-size: 13.5px;
}
.provenance-gap summary {
  cursor: pointer;
}
.source-page-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin: 0 12px 8px;
}
.zoom-page-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border: 1px solid var(--color-line-strong);
  border-radius: 7px;
  background: var(--color-panel);
  color: var(--color-accent);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.zoom-page-btn:hover {
  border-color: var(--color-line-strong);
  background: var(--color-surface-subtle);
}
.source-page a {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--color-accent);
  font-size: 13.5px;
}
.paper {
  position: relative;
  cursor: zoom-in;
}
.paper img {
  display: block;
  width: 100%;
}
.paper i {
  position: absolute;
  border: 2px solid var(--color-accent);
  background: var(--color-ring);
}
.source-tech {
  margin: 8px 12px 10px;
  border-top: 1px dashed var(--color-line);
  padding-top: 8px;
  font-size: 13.5px;
  color: var(--color-muted);
}
.source-tech summary {
  cursor: pointer;
}
.tech-kv {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: 4px 10px;
  margin: 6px 0 0;
}
.tech-kv dd {
  margin: 0;
  font-family: var(--font-mono);
  word-break: break-all;
  color: var(--color-body);
}
</style>
