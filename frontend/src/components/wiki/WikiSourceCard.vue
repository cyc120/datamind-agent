<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { pageImageUrl } from '../../api/client'
import type { WikiEvidenceRef } from '../../api/types'
import { locatorVerdict, validPageNo } from '../fields/locator'
import WikiIcon from './WikiIcon.vue'
import { markFor } from './wikiStatus'

const props = defineProps<{ item: WikiEvidenceRef; first: boolean; standalone?: boolean }>()
const expanded = ref(props.first)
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
})
</script>
<template>
  <details class="source" :open="expanded" @toggle="expanded = ($event.target as HTMLDetailsElement).open">
    <summary>
      {{ standalone ? '原文摘录' : item.source_ref || item.source_kind || '来源记录' }}
      <small v-if="location">{{ location }}</small>
    </summary>
    <p v-if="status" class="source-status" :class="`tone-${status.tone}`">
      <WikiIcon :name="status.icon" :size="14" />{{ status.text }}
    </p>
    <p class="excerpt">{{ excerpt }}</p>
    <div v-if="expanded && page" class="source-page">
      <a :href="page.url" target="_blank" rel="noopener noreferrer">查看原页 <WikiIcon name="ext-link" :size="14" /></a>
      <div v-if="state !== 'error'" class="paper">
        <img
          :key="page.url"
          :src="page.url"
          alt="来源原页"
          @load="state = 'ready'"
          @error="state = 'error'"
        /><i v-if="state === 'ready' && page.box" :style="page.box" />
      </div>
      <p v-else>原页预览暂不可用。</p>
    </div>
    <details v-if="item.provenance_incomplete?.applies" class="provenance-gap">
      <summary>历史出处不完整</summary>
      <p v-if="missingFields">缺失字段 {{ missingFields }}</p>
      <p v-if="item.provenance_incomplete.reason_code">原因 {{ item.provenance_incomplete.reason_code }}</p>
    </details>
  </details>
</template>
<style scoped>
.source {
  border: 1px solid var(--color-line);
  border-radius: 10px;
  margin: 8px 0;
  overflow: hidden;
  background: var(--color-panel);
  box-shadow: var(--shadow-xs);
}
.source > summary {
  padding: 9px 12px;
  background: var(--color-surface-subtle);
  font-weight: 600;
  cursor: pointer;
  overflow-wrap: anywhere;
}
.source p {
  margin: 8px 12px;
}
.excerpt {
  white-space: pre-line;
  max-height: 16em;
  overflow: auto;
}
.source small {
  color: var(--color-muted);
  margin-inline-start: 6px;
}
.source-status {
  display: flex;
  align-items: center;
  gap: 5px;
}
.tone-warn,
.provenance-gap {
  color: var(--color-warn);
}
.tone-danger {
  color: var(--color-danger);
}
.provenance-gap {
  margin: 8px 12px;
}
.provenance-gap summary {
  cursor: pointer;
}
.source-page a {
  display: inline-block;
  color: var(--color-accent);
  margin: 0 12px 8px;
}
.paper {
  position: relative;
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
</style>
