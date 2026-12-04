<script setup lang="ts">
import { useWikiRequests } from './wikiRequests'
import { computed, ref, watch } from 'vue'
import { wikiEntryExportUrl, wikiEntryProvenance } from '../../api/client'
import type {
  WikiEntryDetailData,
  WikiGraphNode,
  WikiGraphRelation,
  WikiProvenanceData,
} from '../../api/types'
import { runStatusText, runStatusTone } from '../runs/runStatus'
import { readWiki, type WikiError } from './readWiki'
import WikiIcon from './WikiIcon.vue'
import WikiSourceCard from './WikiSourceCard.vue'
import {
  exceptionMarks,
  nodeIcon,
  nodeTypeLabel,
  statusMarks,
  statusUnknowns,
  type WikiMarkField,
} from './wikiStatus'

const group = useWikiRequests()

const props = defineProps<{
  id: string | null
  node?: WikiGraphNode | null
  relation?: WikiGraphRelation | null
  relations?: WikiGraphRelation[]
  nodeAt?: (id: string) => WikiGraphNode | undefined
}>()
const emit = defineEmits<{
  open: [id: string, revision: string]
  close: []
  'pick-node': [id: string]
  'pick-relation': [relation: WikiGraphRelation]
}>()

const detail = ref<WikiEntryDetailData | null>(null)
const sources = ref<WikiProvenanceData | null>(null)
const error = ref('')
const sourceError = ref(false)
const partial = ref('')
const sourceAccessLimited = ref(false)
const retry = ref(0)
const retrySources = ref(0)
const showAllRelations = ref(false)
const RELATION_PREVIEW_LIMIT = 5
const entryId = computed(() =>
  props.relation || (props.node && props.node.node_kind !== 'entry')
    ? null
    : props.id ?? props.node?.entry?.entry_id ?? null,
)
const revisionId = computed(() => detail.value?.revision?.revision_id ?? '')

watch(
  [entryId, retry],
  async ([id], _, onCleanup) => {
    let current = true
    onCleanup(() => (current = false))
    detail.value = null
    error.value = ''
    if (!id) return
    try {
      const path = '/v1/wiki/entries/' + encodeURIComponent(id)
      const result = (await readWiki<WikiEntryDetailData>(path, group)).data
      if (current) detail.value = result
    } catch (err) {
      if (!current) return
      const status = (err as WikiError)?.status
      error.value = status === 403 || status === 404
        ? '当前无法查看此词条。'
        : '词条读取失败。'
    }
  },
  { immediate: true },
)

watch(
  [entryId, revisionId, retrySources],
  async ([id, revision], _, onCleanup) => {
    let current = true
    onCleanup(() => (current = false))
    sources.value = null
    sourceError.value = false
    partial.value = ''
    sourceAccessLimited.value = false
    if (!id || !revision) return
    try {
      const result = await wikiEntryProvenance(id, { revision_id: revision, limit: 50 }, group)
      if (!current) return
      sources.value = result.data
      sourceAccessLimited.value = result.warnings?.includes('AUTHORIZATION_FILTERED') ?? false
      if (result.paging?.truncated) partial.value = '出处结果已截断。'
      else if (result.paging?.has_more) partial.value = '阅读全文可查看更多出处。'
    } catch {
      if (current) sourceError.value = true
    }
  },
  { immediate: true },
)

const entry = computed(() => entryId.value
  ? detail.value?.entry ?? props.node?.entry ?? null
  : null,
)
const selectedNode = computed(() => entry.value
  ? { node_kind: 'entry', entry: entry.value }
  : props.node,
)
const category = computed(() => {
  const value = entry.value?.category
  return value === nodeTypeLabel(selectedNode.value) ? '' : value
})
const evidence = computed(() => props.node?.node_kind === 'evidence_ref' ? props.node.evidence_ref : null)
const run = computed(() => props.node?.node_kind === 'run' ? props.node.run : null)
const summary = computed(() => {
  if (entry.value?.summary?.trim()) return entry.value.summary.trim()
  const excerpt = detail.value?.revision?.body_markdown?.replace(/^[#>* -]+/gm, '').trim()
  if (!excerpt) return ''
  return excerpt.length > 240 ? excerpt.slice(0, 240) + '…' : excerpt
})
const warningMarks = computed(() => exceptionMarks(selectedNode.value))
const statusLabels: Record<WikiMarkField, string> = {
  assertion: '核验状态',
  publication: '发布状态',
  source: '来源有效性',
}
const statusFields: WikiMarkField[] = ['assertion', 'publication', 'source']
const statuses = computed(() => {
  const marks = statusMarks(selectedNode.value)
  const unknowns = statusUnknowns(selectedNode.value)
  return statusFields.map((field) => ({
    field,
    label: statusLabels[field],
    mark: marks.find((item) => item.field === field),
    unknown: unknowns.find((item) => item.field === field)?.value,
  }))
})

function titleFor(node: WikiGraphNode | null | undefined): string {
  if (!node) return '节点详情'
  if (node.node_kind === 'entry') return node.entry?.title || '词条'
  if (node.node_kind === 'run') return node.run?.question || '运行记录'
  if (node.node_kind === 'evidence_ref') {
    return node.evidence_ref?.source_ref || node.evidence_ref?.source_kind || '来源证据'
  }
  return nodeTypeLabel(node)
}

const title = computed(() => entry.value?.title || (entryId.value
  ? '词条详情'
  : titleFor(props.node)))
const nodeKey = computed(() => props.node?.node_id ?? props.id ?? '')
const links = computed(() => props.relations ?? [])
watch([nodeKey, () => props.relation?.relation_id], () => {
  showAllRelations.value = false
})

function relationLabel(relation: WikiGraphRelation): string {
  if (relation.supported === false) return relation.label || '未支持关系类型'
  return relation.label || relation.relation_type || '关系'
}

function endTitle(id: string): string {
  const node = props.nodeAt?.(id)
  if (node) return titleFor(node)
  if (id === nodeKey.value) return title.value
  return '当前图中未加载'
}

function canPick(id: string): boolean {
  return Boolean(props.nodeAt?.(id))
}

function opposite(relation: WikiGraphRelation): string {
  return relation.src === nodeKey.value ? relation.dst : relation.src
}

function directionLabel(relation: WikiGraphRelation): string {
  if (relation.direction === 'undirected') return '无向'
  if (relation.direction !== 'directed') return relation.direction || '方向未提供'
  return relation.src === nodeKey.value ? '出向' : '入向'
}

const technicalRelationFields = computed(() => {
  const relation = props.relation
  if (!relation) return []
  return Object.entries({
    ...relation.basis,
    relation_id: relation.relation_id,
    relation_type: relation.relation_type,
    raw_type: relation.raw_type,
    unsupported_reason: relation.unsupported_reason,
    origin: relation.origin,
    rule_version: relation.rule_version,
    ...(relation.provenance_incomplete?.applies ? relation.provenance_incomplete : {}),
  }).filter(([, value]) => value !== null && value !== undefined && value !== '')
})
const provenanceGap = computed(() =>
  sources.value?.summary?.provenance_incomplete ?? detail.value?.provenance_summary?.provenance_incomplete,
)

function openCurrentEntry(): void {
  if (entryId.value) emit('open', entryId.value, revisionId.value)
}
</script>

<template>
  <section class="preview" aria-label="图谱详情">
    <header class="preview-header">
      <span><WikiIcon name="pane-preview" :size="16" />详情</span>
      <span class="preview-controls">
        <slot name="controls" />
        <button type="button" class="close-preview" @click="emit('close')">
          <WikiIcon name="close" :size="16" />关闭
        </button>
      </span>
    </header>

    <template v-if="relation">
      <section :key="relation.relation_id" class="relation-detail">
        <h2>{{ relationLabel(relation) }}</h2>
        <p v-if="relation.direction === 'undirected'" class="muted">无向关系</p>
        <p v-else-if="relation.direction !== 'directed'" class="muted">
          方向 {{ relation.direction || '未提供' }}
        </p>
        <div class="endpoints">
          <button
            type="button"
            class="endpoint"
            :disabled="!canPick(relation.src)"
            @click="emit('pick-node', relation.src)"
          >{{ endTitle(relation.src) }}</button>
          <span v-if="relation.direction === 'directed'" role="img" aria-label="指向">→</span>
          <span v-else aria-hidden="true">—</span>
          <button
            type="button"
            class="endpoint"
            :disabled="!canPick(relation.dst)"
            @click="emit('pick-node', relation.dst)"
          >{{ endTitle(relation.dst) }}</button>
        </div>
        <p v-if="relation.provenance_incomplete?.applies" class="notice">这条关系的历史出处不完整。</p>
        <details>
          <summary>关系依据</summary>
          <p v-if="relation.basis_note">{{ relation.basis_note }}</p>
          <p v-else-if="!relation.basis || !Object.keys(relation.basis).length" class="muted">
            当前没有可显示的关系依据。
          </p>
          <dl v-if="technicalRelationFields.length" class="technical-fields">
            <template v-for="[key, value] in technicalRelationFields" :key="key">
              <dt>{{ key }}</dt>
              <dd>{{ typeof value === 'object' ? JSON.stringify(value) : String(value) }}</dd>
            </template>
          </dl>
        </details>
      </section>
    </template>

    <template v-else>
      <div class="object-heading">
        <span v-if="selectedNode" class="type-label">
          <WikiIcon :name="nodeIcon(selectedNode)" :size="16" />{{ nodeTypeLabel(selectedNode) }}
        </span>
        <h2>{{ title }}</h2>
        <small v-if="category || entry?.demo_data" class="object-meta">
          <span v-if="category">{{ category }}</span>
          <span v-if="entry?.demo_data" class="demo-label">合成演示数据</span>
        </small>
      </div>
      <p v-if="summary" class="excerpt">{{ summary }}</p>
      <ul v-if="warningMarks.length" class="marks" aria-label="需要关注的状态">
        <li v-for="mark in warningMarks" :key="mark.field" :class="`tone-${mark.tone}`">
          <WikiIcon :name="mark.icon" :size="14" />{{ mark.text }}
        </li>
      </ul>
      <p v-if="entryId && error" role="alert">
        {{ error }} <button type="button" class="text-button" @click="retry++">重试</button>
      </p>
      <template v-else-if="entryId && detail">
        <div class="preview-actions">
          <button v-if="revisionId" type="button" class="open-entry" @click="openCurrentEntry">
            阅读全文
          </button>
          <a v-if="revisionId || detail.entry.head_revision_id" :href="wikiEntryExportUrl(entryId, revisionId)">
            导出 Markdown
          </a>
        </div>
        <p v-if="!revisionId" class="muted">当前没有可读取的正文版本。</p>
      </template>
      <p v-else-if="entryId" class="muted" role="status">正在读取词条…</p>
      <template v-if="run">
        <p v-if="run.run_row_present === false" class="muted">运行记录不可用。</p>
        <template v-else>
          <p v-if="run.status" :class="`tone-${runStatusTone(run.status)}`">{{ runStatusText(run.status) }}</p>
          <RouterLink v-if="run.run_id" class="run-link" :to="{ path: '/runs', query: { run: run.run_id } }">
            打开运行记录 <span aria-hidden="true">→</span>
          </RouterLink>
        </template>
      </template>
      <WikiSourceCard
        v-if="evidence"
        :key="evidence.evidence_ref_id"
        :item="evidence"
        :first="true"
        standalone
      />

      <section v-if="node || links.length" class="preview-section" aria-label="当前图中的直接关系">
        <h3>直接关系 <span class="muted">当前图中 {{ links.length }} 条</span></h3>
        <ul v-if="links.length" class="relations">
          <li v-for="item in (showAllRelations ? links : links.slice(0, RELATION_PREVIEW_LIMIT))" :key="item.relation_id">
            <button type="button" class="text-button relation-button" @click="emit('pick-relation', item)">
              {{ relationLabel(item) }} <small>{{ directionLabel(item) }}</small>
            </button>
            <button
              v-if="canPick(opposite(item))"
              type="button"
              class="text-button counterpart"
              @click="emit('pick-node', opposite(item))"
            >{{ endTitle(opposite(item)) }}</button>
            <span v-else class="muted">{{ endTitle(opposite(item)) }}</span>
          </li>
        </ul>
        <p v-else class="muted">当前图中没有已加载的直接关系。</p>
        <button
          v-if="links.length > RELATION_PREVIEW_LIMIT"
          type="button"
          class="text-button"
          :aria-expanded="showAllRelations"
          @click="showAllRelations = !showAllRelations"
        >{{ showAllRelations ? '收起关系' : `查看全部 ${links.length} 条` }}</button>
      </section>

      <section v-if="detail" class="preview-section" aria-label="来源证据">
        <h3>来源证据</h3>
        <details v-if="provenanceGap?.applies" class="notice">
          <summary>历史出处不完整</summary>
          <p v-if="provenanceGap.missing_fields?.length">缺失字段 {{ provenanceGap.missing_fields.join('、') }}</p>
          <p v-if="provenanceGap.reason_code">原因 {{ provenanceGap.reason_code }}</p>
        </details>
        <p v-if="!revisionId" class="muted">当前没有可读取的版本出处。</p>
        <p v-else-if="sourceError" role="alert">
          来源证据读取失败。 <button type="button" class="text-button" @click="retrySources++">重试</button>
        </p>
        <p v-else-if="!sources" class="muted" role="status">正在读取来源证据…</p>
        <template v-else>
          <WikiSourceCard
            v-for="(item, index) in sources.evidence_refs"
            :key="item.evidence_ref_id"
            :item="item"
            :first="index === 0"
          />
          <p v-if="!sources.evidence_refs.length" class="muted">当前版本没有可见证据。</p>
          <p v-if="sourceAccessLimited" class="muted">部分出处受当前访问权限限制。</p>
          <small v-if="partial" class="muted">{{ partial }}</small>
        </template>
      </section>

      <section v-if="sources?.runs?.length" class="preview-section" aria-label="关联运行">
        <h3>关联运行</h3>
        <ul class="runs">
          <li v-for="item in sources.runs" :key="item.run_id">
            <span v-if="item.run_row_present === false">{{ item.question || '运行记录不可用' }}</span>
            <RouterLink v-else class="run-link" :to="{ path: '/runs', query: { run: item.run_id } }">
              {{ item.question || '运行记录' }} <span aria-hidden="true">→</span>
            </RouterLink>
          </li>
        </ul>
      </section>

      <details v-if="entry" :key="entry.entry_id" class="preview-section">
        <summary>状态详情</summary>
        <dl class="status-fields">
          <template v-for="status in statuses" :key="status.field">
            <dt>{{ status.label }}</dt>
            <dd v-if="status.mark" :class="`tone-${status.mark.tone}`">
              <WikiIcon :name="status.mark.icon" :size="14" />{{ status.mark.text }}
            </dd>
            <dd v-else>{{ status.unknown || '字段缺失' }}</dd>
          </template>
        </dl>
      </details>
    </template>
  </section>
</template>

<style scoped>
.preview {
  padding: 18px 20px 24px;
  overflow-wrap: anywhere;
  font-size: 13.5px;
  line-height: 1.55;
}
.preview-header,
.preview-header span,
.close-preview,
.type-label,
.status-fields dd,
.marks li {
  display: flex;
  align-items: center;
  gap: 6px;
}
.preview-header {
  justify-content: space-between;
  color: var(--color-muted);
}
.preview-controls {
  flex-shrink: 0;
}
.close-preview,
.text-button {
  color: var(--color-accent);
  cursor: pointer;
  text-align: start;
}
.close-preview {
  padding: 5px 8px;
  min-height: 34px;
  border-radius: 6px;
  color: var(--color-body);
}
.close-preview:hover,
.endpoint:hover:enabled {
  background: var(--color-surface-subtle);
}
.text-button:hover,
.run-link:hover,
.preview-actions a:hover {
  text-decoration: underline;
}
.object-heading {
  margin-top: 16px;
}
.type-label {
  color: var(--color-muted);
}
.preview h2 {
  margin: 5px 0 8px;
  font-size: clamp(19px, 1.6vw, 24px);
  font-weight: 650;
  line-height: 1.35;
}
.relation-detail h2 {
  margin-top: 16px;
}
.object-meta,
.preview-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 14px;
}
.object-meta,
.muted {
  color: var(--color-muted);
}
.demo-label,
.notice,
.tone-warn {
  color: var(--color-warn);
}
.tone-danger,
.tone-bad { color: var(--color-danger); }
.tone-ok { color: var(--color-ok); }
.tone-muted { color: var(--color-muted); }
.tone-info { color: var(--color-info); }
.excerpt {
  margin: 10px 0;
  color: var(--color-body);
  line-height: 1.65;
  white-space: pre-line;
}
.marks,
.runs,
.relations {
  list-style: none;
  padding: 0;
  margin: 8px 0;
}
.marks {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 10px;
}
.preview-actions,
.preview-section,
.endpoints {
  margin-top: 14px;
}
.preview-actions a,
.run-link {
  color: var(--color-accent);
}
.open-entry {
  padding: 6px 14px;
  min-height: 34px;
  border-radius: 8px;
  font-weight: 600;
  cursor: pointer;
  color: #ffffff;
  background: var(--color-accent);
  box-shadow: var(--shadow-xs);
  transition: background 0.15s;
}
.open-entry:hover {
  background: var(--color-accent-hover);
}
.preview-section {
  padding-top: 12px;
  border-top: 1px solid var(--color-line);
}
.preview-section h3 {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 8px;
  margin: 0;
  font-size: 15px;
  font-weight: 650;
}
.preview-section h3 span {
  font-size: 12px;
  font-weight: normal;
}
.preview-section p,
.relation-detail p {
  margin: 6px 0;
}
.relations li {
  display: grid;
  gap: 2px;
  padding: 6px 0;
}
.relations li + li {
  border-top: 1px solid var(--color-line);
}
.relation-button small {
  margin-left: 4px;
  color: var(--color-muted);
}
.counterpart {
  color: var(--color-text);
}
.endpoints {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
  align-items: center;
  gap: 6px;
  margin-bottom: 12px;
}
.endpoint {
  padding: 6px 8px;
  min-height: 36px;
  border: 1px solid var(--color-line);
  border-radius: 6px;
  color: var(--color-accent);
  cursor: pointer;
  overflow-wrap: anywhere;
}
.endpoint:disabled {
  color: var(--color-muted);
  cursor: default;
}
.preview summary {
  cursor: pointer;
  font-weight: 600;
}
.status-fields,
.technical-fields {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: 6px 10px;
  margin: 10px 0 0;
}
.technical-fields {
  grid-template-columns: minmax(0, 2fr) minmax(0, 3fr);
}
.status-fields dt,
.technical-fields dt {
  color: var(--color-muted);
}
.status-fields dd,
.technical-fields dd {
  margin: 0;
}
.technical-fields dd {
  font-family: var(--font-mono);
  font-size: 12.5px;
}
.runs li + li {
  margin-top: 6px;
}
</style>
