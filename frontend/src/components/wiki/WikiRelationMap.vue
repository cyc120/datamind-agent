<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { wikiEntryGraph } from '../../api/client'
import type { WikiEntry, WikiGraphData } from '../../api/types'
import WikiIcon from './WikiIcon.vue'
import {
  buildStructuredRelationMap,
  type RelationCard,
  type RelationCardEdge,
} from './wikiRelationLayout'
import { useWikiRequests } from './wikiRequests'
import { nodeIcon, nodeTypeLabel, nodeTypeTone, statusMarks } from './wikiStatus'

const group = useWikiRequests()

const props = defineProps<{
  entry: WikiEntry
  initialGraph?: WikiGraphData | null
  evidenceCount?: number
  runCount?: number
}>()

const emit = defineEmits<{
  'select-entry': [entryId: string]
  'jump-provenance': []
}>()

const depth = ref<1 | 2>(1)
const graphData = ref<WikiGraphData | null>(props.initialGraph ?? null)
const loading = ref(false)
const error = ref('')
const activeTypeKey = ref<string | null>(null)
const hoveredNodeId = ref<string | null>(null)
const inspected = ref<{ cardTitle: string; edge: RelationCardEdge } | null>(null)

const stageEl = ref<HTMLElement | null>(null)
const centerCardEl = ref<HTMLElement | null>(null)
const cardEls = new Map<string, HTMLElement>()
const stageSize = ref({ w: 0, h: 0 })

interface ConnectorLine {
  id: string
  nodeId: string
  d: string
  side: 'upstream' | 'downstream'
  emphasized: boolean
  dim: boolean
  conflict: boolean
}
const connectors = ref<ConnectorLine[]>([])

let fetchToken = 0
let observer: ResizeObserver | null = null

function setCardEl(key: string, el: unknown): void {
  if (el instanceof HTMLElement) cardEls.set(key, el)
  else cardEls.delete(key)
}

async function fetchNeighborhood(): Promise<void> {
  const token = ++fetchToken
  if (depth.value === 1 && props.initialGraph && props.initialGraph.root === props.entry.entry_id) {
    graphData.value = props.initialGraph
    loading.value = false
    error.value = ''
    void nextTick(measureConnectors)
    return
  }
  loading.value = true
  error.value = ''
  try {
    const res = await wikiEntryGraph(
      props.entry.entry_id,
      { depth: depth.value, limit: 100, layer: 'entries', direction: 'both' },
      group,
    )
    if (token !== fetchToken) return
    graphData.value = res.data
  } catch (err: any) {
    if (token !== fetchToken) return
    error.value = err?.message || '读取词条关系脉络失败'
    graphData.value = null
  } finally {
    if (token === fetchToken) {
      loading.value = false
      void nextTick(measureConnectors)
    }
  }
}

watch(
  [() => props.entry.entry_id, () => props.initialGraph],
  ([id, initial], [prevId]) => {
    if (id !== prevId) {
      depth.value = 1
      activeTypeKey.value = null
      inspected.value = null
      hoveredNodeId.value = null
    }
    if (depth.value === 1 && initial && initial.root === id) {
      graphData.value = initial
      loading.value = false
      error.value = ''
      void nextTick(measureConnectors)
    } else {
      void fetchNeighborhood()
    }
  },
  { immediate: true },
)

watch(depth, () => {
  inspected.value = null
  void fetchNeighborhood()
})

const map = computed(() =>
  buildStructuredRelationMap(
    props.entry.entry_id,
    graphData.value?.nodes,
    graphData.value?.relations,
  ),
)

const centerSubject = computed(() => ({ node_kind: 'entry', entry: props.entry }))
const centerIcon = computed(() => nodeIcon(centerSubject.value))
const centerTypeLabel = computed(() => nodeTypeLabel(centerSubject.value))
const centerTypeTone = computed(() => nodeTypeTone(centerSubject.value))
const centerStatuses = computed(() => statusMarks(centerSubject.value))

const hasAnyRelations = computed(() =>
  map.value.upstream.length > 0 ||
  map.value.downstream.length > 0 ||
  map.value.lateral.length > 0 ||
  map.value.unsupported.length > 0,
)

function cardMatchesFilter(card: RelationCard): boolean {
  if (!activeTypeKey.value) return true
  return card.edges.some((e) => e.typeKey === activeTypeKey.value)
}

function toggleTypeFilter(key: string): void {
  activeTypeKey.value = activeTypeKey.value === key ? null : key
}

function inspectEdge(card: RelationCard, edge: RelationCardEdge): void {
  if (inspected.value?.edge.relation.relation_id === edge.relation.relation_id) {
    inspected.value = null
    return
  }
  inspected.value = { cardTitle: card.title, edge }
}

function openCounterpart(card: Pick<RelationCard, 'nodeId' | 'isEntry'>): void {
  if (card.isEntry) emit('select-entry', card.nodeId)
}

const inspectedTechnical = computed(() => {
  const rel = inspected.value?.edge.relation
  if (!rel) return []
  return Object.entries({
    relation_id: rel.relation_id,
    relation_type: rel.relation_type,
    raw_type: rel.raw_type,
    origin: rel.origin,
    rule_version: rel.rule_version,
    unsupported_reason: rel.unsupported_reason,
    ...(rel.basis ?? {}),
  }).filter(([, value]) => value !== null && value !== undefined && value !== '')
})

function measureConnectors(): void {
  const stage = stageEl.value
  const center = centerCardEl.value
  if (!stage || !center) {
    connectors.value = []
    return
  }
  const sRect = stage.getBoundingClientRect()
  stageSize.value = { w: Math.round(sRect.width), h: Math.round(sRect.height) }
  // 窄屏堆叠布局不绘制横向贝塞尔连线
  if (sRect.width < 760) {
    connectors.value = []
    return
  }
  const cRect = center.getBoundingClientRect()
  const cLeftX = cRect.left - sRect.left
  const cRightX = cRect.right - sRect.left
  const cMidY = cRect.top - sRect.top + cRect.height / 2

  const lines: ConnectorLine[] = []
  const hovered = hoveredNodeId.value

  for (const card of map.value.upstream) {
    const el = cardEls.get(`upstream:${card.nodeId}`)
    if (!el) continue
    const r = el.getBoundingClientRect()
    const x1 = r.right - sRect.left
    const y1 = r.top - sRect.top + r.height / 2
    const x2 = cLeftX
    const y2 = cMidY
    const cp = Math.max(24, (x2 - x1) * 0.5)
    const matched = cardMatchesFilter(card)
    lines.push({
      id: `up-${card.nodeId}`,
      nodeId: card.nodeId,
      side: 'upstream',
      d: `M ${x1} ${y1} C ${x1 + cp} ${y1}, ${x2 - cp} ${y2}, ${x2} ${y2}`,
      emphasized: hovered === card.nodeId || (!!activeTypeKey.value && matched),
      dim: (!!hovered && hovered !== card.nodeId) || !matched,
      conflict: card.edges.some((e) => e.isConflict),
    })
  }

  for (const card of map.value.downstream) {
    const el = cardEls.get(`downstream:${card.nodeId}`)
    if (!el) continue
    const r = el.getBoundingClientRect()
    const x1 = cRightX
    const y1 = cMidY
    const x2 = r.left - sRect.left
    const y2 = r.top - sRect.top + r.height / 2
    const cp = Math.max(24, (x2 - x1) * 0.5)
    const matched = cardMatchesFilter(card)
    lines.push({
      id: `down-${card.nodeId}`,
      nodeId: card.nodeId,
      side: 'downstream',
      d: `M ${x1} ${y1} C ${x1 + cp} ${y1}, ${x2 - cp} ${y2}, ${x2} ${y2}`,
      emphasized: hovered === card.nodeId || (!!activeTypeKey.value && matched),
      dim: (!!hovered && hovered !== card.nodeId) || !matched,
      conflict: card.edges.some((e) => e.isConflict),
    })
  }

  connectors.value = lines
}

watch([map, hoveredNodeId, activeTypeKey], () => void nextTick(measureConnectors), { flush: 'post' })

onMounted(() => {
  if (stageEl.value) {
    observer = new ResizeObserver(() => measureConnectors())
    observer.observe(stageEl.value)
  }
  void nextTick(measureConnectors)
})

onBeforeUnmount(() => {
  observer?.disconnect()
  observer = null
  fetchToken++
})
</script>

<template>
  <section class="wrm-shell" data-testid="wiki-relation-map" aria-label="词条结构化关系脉络">
    <!-- ── 顶栏：口径说明 + 1/2 跳切换 + 快捷溯源跳转 ───────────────────────── -->
    <header class="wrm-toolbar">
      <div class="wrm-meta">
        <span class="wrm-scope">
          当前授权邻域 · 已加载 {{ map.directRelationCount }} 条直接关系
          <template v-if="depth === 2 && map.secondHopNodeCount"> · {{ map.secondHopNodeCount }} 个二级延伸节点</template>
        </span>
        <span v-if="graphData?.truncated" class="wrm-warn-pill">
          已截断{{ graphData.unreached_neighbors != null ? `（还有 ${graphData.unreached_neighbors} 个授权邻居未展开）` : '' }}
        </span>
      </div>

      <div class="wrm-controls">
        <div class="wrm-depth" role="group" aria-label="关系展开深度">
          <button
            type="button"
            class="wrm-seg"
            :aria-pressed="depth === 1"
            data-testid="relation-depth-1"
            @click="depth = 1"
          >1 跳直接关联</button>
          <button
            type="button"
            class="wrm-seg"
            :aria-pressed="depth === 2"
            data-testid="relation-depth-2"
            @click="depth = 2"
          >2 跳延伸关联</button>
        </div>
        <button
          v-if="(evidenceCount ?? 0) > 0 || (runCount ?? 0) > 0"
          type="button"
          class="wrm-link-btn"
          @click="emit('jump-provenance')"
        >
          查看来源证据 ({{ evidenceCount ?? 0 }}) 与运行 ({{ runCount ?? 0 }}) →
        </button>
      </div>
    </header>

    <!-- ── 关系类型本地高亮胶囊（只改样式，不隐藏数据）──────────────────────── -->
    <div v-if="map.availableRelationTypes.length > 1" class="wrm-filters" role="group" aria-label="按关系类型高亮">
      <span class="wrm-filter-label">高亮关系类型：</span>
      <button
        v-for="item in map.availableRelationTypes"
        :key="item.key"
        type="button"
        class="wrm-pill"
        :aria-pressed="activeTypeKey === item.key"
        @click="toggleTypeFilter(item.key)"
      >{{ item.label }} <small>{{ item.count }}</small></button>
      <button v-if="activeTypeKey" type="button" class="wrm-clear-btn" @click="activeTypeKey = null">清除高亮</button>
    </div>

    <!-- ── 状态：加载 / 失败 / 空关系 ─────────────────────────────────────── -->
    <p v-if="loading" class="wrm-state" role="status">正在读取词条关系脉络…</p>
    <div v-else-if="error" class="wrm-state is-error" role="alert">
      <p>{{ error }}（读取失败不等于没有关系）</p>
      <button type="button" class="wrm-retry" @click="fetchNeighborhood">重新加载</button>
    </div>
    <div v-else-if="!hasAnyRelations" class="wrm-empty" data-testid="wiki-relation-empty">
      <p class="wrm-empty-title">当前词条在授权范围内暂无已保存的词条级关系</p>
      <p class="wrm-empty-note">你可以在「正文与溯源」中查看该词条关联的原始证据片段与问答运行记录。</p>
      <button type="button" class="wrm-retry" @click="emit('jump-provenance')">返回正文与溯源</button>
    </div>

    <!-- ── 核心三列结构化关系画布：左（上游依据）→ 中（当前词条）→ 右（下游产出）-->
    <template v-else>
      <div ref="stageEl" class="wrm-stage">
        <svg
          v-if="connectors.length && stageSize.w >= 760"
          class="wrm-svg"
          :width="stageSize.w"
          :height="stageSize.h"
          :viewBox="`0 0 ${stageSize.w} ${stageSize.h}`"
          aria-hidden="true"
        >
          <path
            v-for="line in connectors"
            :key="line.id"
            :d="line.d"
            class="wrm-curve"
            :class="{
              'is-emphasized': line.emphasized,
              'is-dim': line.dim,
              'is-conflict': line.conflict,
            }"
          />
        </svg>

        <!-- 左列：上游依据与限定 -->
        <section class="wrm-col wrm-col-left" aria-label="上游依据与限定" data-testid="relation-col-upstream">
          <h3 class="wrm-col-head is-upstream">
            <span class="wrm-col-title">上游依据与限定 <span class="wrm-dir-cue" aria-hidden="true">→</span></span>
            <span class="wrm-col-count tabular-mono">{{ map.upstream.length }}</span>
          </h3>
          <p v-if="!map.upstream.length" class="wrm-col-empty">无上游限定或前置依据</p>
          <ul v-else class="wrm-list">
            <li
              v-for="card in map.upstream"
              :key="card.nodeId"
              :ref="(el) => setCardEl(`upstream:${card.nodeId}`, el)"
              class="wrm-node-card"
              :class="{
                'is-dim': (!!hoveredNodeId && hoveredNodeId !== card.nodeId) || !cardMatchesFilter(card),
                'is-hovered': hoveredNodeId === card.nodeId,
              }"
              @pointerenter="hoveredNodeId = card.nodeId"
              @pointerleave="hoveredNodeId = null"
            >
              <button
                type="button"
                class="wrm-card-main"
                :disabled="!card.isEntry"
                @click="openCounterpart(card)"
              >
                <span class="wrm-type-badge" :class="`type-${card.typeTone}`">
                  <WikiIcon :name="card.icon" :size="14" />{{ card.typeLabel }}
                </span>
                <span class="wrm-card-title">{{ card.title }}</span>
                <span v-if="card.exceptions.length" class="wrm-card-flags">
                  <span v-for="mark in card.exceptions" :key="mark.icon" class="wrm-flag-pill" :class="`tone-${mark.tone}`">
                    <WikiIcon :name="mark.icon" :size="14" />{{ mark.text }}
                  </span>
                </span>
              </button>
              <div class="wrm-edge-row">
                <button
                  v-for="edge in card.edges"
                  :key="edge.relation.relation_id"
                  type="button"
                  class="wrm-edge-pill"
                  :class="{ 'is-active': inspected?.edge.relation.relation_id === edge.relation.relation_id }"
                  :title="`查看关系依据（${edge.arrowText}）`"
                  @click="inspectEdge(card, edge)"
                >{{ edge.label }} <span class="wrm-edge-dir">{{ edge.arrowText }}</span></button>
              </div>
              <ul v-if="card.secondHop.length" class="wrm-second-hop">
                <li v-for="hop in card.secondHop" :key="hop.nodeId">
                  <button
                    type="button"
                    class="wrm-hop-btn"
                    :disabled="!hop.isEntry"
                    @click="openCounterpart(hop)"
                  >
                    <span class="wrm-hop-ico" :class="`type-${hop.typeTone}`" aria-hidden="true"><WikiIcon :name="hop.icon" :size="14" /></span>
                    <span>{{ hop.title }}</span>
                    <span class="wrm-hop-rel">· {{ hop.relationLabel }}</span>
                  </button>
                </li>
              </ul>
            </li>
          </ul>
        </section>

        <!-- 中列：当前焦点词条 -->
        <section class="wrm-col wrm-col-center" aria-label="当前词条" data-testid="relation-col-center">
          <div ref="centerCardEl" class="wrm-center-card">
            <div class="wrm-center-band">
              <span class="wrm-center-badge">当前焦点词条</span>
              <span class="wrm-type-badge" :class="`type-${centerTypeTone}`">
                <WikiIcon :name="centerIcon" :size="14" />{{ centerTypeLabel }}
              </span>
            </div>
            <div class="wrm-center-body">
              <h3 class="wrm-center-title">{{ entry.title }}</h3>
              <p v-if="entry.category" class="wrm-center-cat">{{ entry.category }}</p>
              <ul v-if="centerStatuses.length" class="wrm-center-statuses" aria-label="三套独立状态">
                <li v-for="mark in centerStatuses" :key="mark.field" class="wrm-status-pill" :class="`tone-${mark.tone}`">
                  <WikiIcon :name="mark.icon" :size="14" />{{ mark.text }}
                </li>
              </ul>
              <p class="wrm-center-hint">点击左右对端卡片可直接跳转并记录探索路径；点击关系胶囊查看判定依据。</p>
            </div>
          </div>
        </section>

        <!-- 右列：下游产出与影响 -->
        <section class="wrm-col wrm-col-right" aria-label="下游产出与影响" data-testid="relation-col-downstream">
          <h3 class="wrm-col-head is-downstream">
            <span class="wrm-col-title"><span class="wrm-dir-cue" aria-hidden="true">→</span> 下游产出与影响</span>
            <span class="wrm-col-count tabular-mono">{{ map.downstream.length }}</span>
          </h3>
          <p v-if="!map.downstream.length" class="wrm-col-empty">无下游结论或延伸对象</p>
          <ul v-else class="wrm-list">
            <li
              v-for="card in map.downstream"
              :key="card.nodeId"
              :ref="(el) => setCardEl(`downstream:${card.nodeId}`, el)"
              class="wrm-node-card"
              :class="{
                'is-dim': (!!hoveredNodeId && hoveredNodeId !== card.nodeId) || !cardMatchesFilter(card),
                'is-hovered': hoveredNodeId === card.nodeId,
              }"
              @pointerenter="hoveredNodeId = card.nodeId"
              @pointerleave="hoveredNodeId = null"
            >
              <button
                type="button"
                class="wrm-card-main"
                :disabled="!card.isEntry"
                @click="openCounterpart(card)"
              >
                <span class="wrm-type-badge" :class="`type-${card.typeTone}`">
                  <WikiIcon :name="card.icon" :size="14" />{{ card.typeLabel }}
                </span>
                <span class="wrm-card-title">{{ card.title }}</span>
                <span v-if="card.exceptions.length" class="wrm-card-flags">
                  <span v-for="mark in card.exceptions" :key="mark.icon" class="wrm-flag-pill" :class="`tone-${mark.tone}`">
                    <WikiIcon :name="mark.icon" :size="14" />{{ mark.text }}
                  </span>
                </span>
              </button>
              <div class="wrm-edge-row">
                <button
                  v-for="edge in card.edges"
                  :key="edge.relation.relation_id"
                  type="button"
                  class="wrm-edge-pill"
                  :class="{ 'is-active': inspected?.edge.relation.relation_id === edge.relation.relation_id }"
                  :title="`查看关系依据（${edge.arrowText}）`"
                  @click="inspectEdge(card, edge)"
                >{{ edge.label }} <span class="wrm-edge-dir">{{ edge.arrowText }}</span></button>
              </div>
              <ul v-if="card.secondHop.length" class="wrm-second-hop">
                <li v-for="hop in card.secondHop" :key="hop.nodeId">
                  <button
                    type="button"
                    class="wrm-hop-btn"
                    :disabled="!hop.isEntry"
                    @click="openCounterpart(hop)"
                  >
                    <span class="wrm-hop-ico" :class="`type-${hop.typeTone}`" aria-hidden="true"><WikiIcon :name="hop.icon" :size="14" /></span>
                    <span>{{ hop.title }}</span>
                    <span class="wrm-hop-rel">· {{ hop.relationLabel }}</span>
                  </button>
                </li>
              </ul>
            </li>
          </ul>
        </section>
      </div>

      <!-- ── 底部独立带 1：并列与冲突（无向对称关系，绝不强行左右分列）────────── -->
      <section v-if="map.lateral.length" class="wrm-band is-lateral" aria-label="并列与冲突关系" data-testid="relation-band-lateral">
        <header class="wrm-band-head">
          <span class="wrm-band-tag is-lateral">↔ 无向关系</span>
          <h3>并列与冲突</h3>
          <span class="wrm-col-count tabular-mono">{{ map.lateral.length }}</span>
        </header>
        <div class="wrm-band-grid">
          <div
            v-for="card in map.lateral"
            :key="card.nodeId"
            class="wrm-node-card"
            :class="{
              'is-conflict': card.edges.some((e) => e.isConflict),
              'is-dim': !cardMatchesFilter(card),
            }"
          >
            <button
              type="button"
              class="wrm-card-main"
              :disabled="!card.isEntry"
              @click="openCounterpart(card)"
            >
              <span class="wrm-type-badge" :class="`type-${card.typeTone}`">
                <WikiIcon :name="card.icon" :size="14" />{{ card.typeLabel }}
              </span>
              <span class="wrm-card-title">{{ card.title }}</span>
            </button>
            <div class="wrm-edge-row">
              <button
                v-for="edge in card.edges"
                :key="edge.relation.relation_id"
                type="button"
                class="wrm-edge-pill"
                :class="{
                  'is-conflict': edge.isConflict,
                  'is-active': inspected?.edge.relation.relation_id === edge.relation.relation_id,
                }"
                @click="inspectEdge(card, edge)"
              >{{ edge.label }} <span class="wrm-edge-dir">{{ edge.arrowText }}</span></button>
            </div>
          </div>
        </div>
      </section>

      <!-- ── 底部独立带 2：未支持关系类型（虚线保留原值）──────────────────────── -->
      <section v-if="map.unsupported.length" class="wrm-band is-unsupported" aria-label="未支持的关系类型" data-testid="relation-band-unsupported">
        <header class="wrm-band-head">
          <span class="wrm-band-tag is-unsupported">虚线原值保留</span>
          <h3>未支持的关系类型</h3>
          <span class="wrm-col-count tabular-mono">{{ map.unsupported.length }}</span>
        </header>
        <div class="wrm-band-grid">
          <div v-for="card in map.unsupported" :key="card.nodeId" class="wrm-node-card is-unsupported">
            <button type="button" class="wrm-card-main" :disabled="!card.isEntry" @click="openCounterpart(card)">
              <span class="wrm-type-badge" :class="`type-${card.typeTone}`">
                <WikiIcon :name="card.icon" :size="14" />{{ card.typeLabel }}
              </span>
              <span class="wrm-card-title">{{ card.title }}</span>
            </button>
            <div class="wrm-edge-row">
              <button
                v-for="edge in card.edges"
                :key="edge.relation.relation_id"
                type="button"
                class="wrm-edge-pill is-unsupported"
                @click="inspectEdge(card, edge)"
              >{{ edge.label }} <span class="wrm-edge-dir">{{ edge.arrowText }}</span></button>
            </div>
          </div>
        </div>
      </section>

      <!-- ── 关系依据检视区（点击任意关系胶囊展开）──────────────────────────── -->
      <section
        v-if="inspected"
        class="wrm-inspector"
        data-testid="wiki-relation-inspector"
        aria-label="关系依据详情"
      >
        <header class="wrm-inspector-head">
          <div class="wrm-inspector-title">
            <span class="wrm-inspector-tag">关系依据</span>
            <strong>{{ inspected.edge.label }}</strong>
            <span class="wrm-inspector-sub">
              {{ entry.title }} ↔ {{ inspected.cardTitle }}（{{ inspected.edge.arrowText }}）
            </span>
          </div>
          <button type="button" class="wrm-clear-btn" @click="inspected = null">
            <WikiIcon name="close" :size="14" />关闭依据
          </button>
        </header>
        <div class="wrm-inspector-body">
          <p v-if="inspected.edge.relation.basis_note" class="wrm-inspector-note">
            {{ inspected.edge.relation.basis_note }}
          </p>
          <p v-if="inspected.edge.relation.provenance_incomplete?.applies" class="wrm-warn-line">
            该关系的历史出处不完整（缺失字段原样呈现，不推测补全）。
          </p>
          <dl v-if="inspectedTechnical.length" class="wrm-inspector-kv">
            <template v-for="[k, v] in inspectedTechnical" :key="k">
              <dt>{{ k }}</dt>
              <dd>{{ typeof v === 'object' ? JSON.stringify(v) : String(v) }}</dd>
            </template>
          </dl>
        </div>
      </section>
    </template>
  </section>
</template>

<style scoped>
.wrm-shell {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.wrm-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 14px;
  padding: 11px 16px;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-panel);
  box-shadow: var(--shadow-xs);
}
.wrm-meta,
.wrm-controls {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
}
.wrm-scope {
  font-size: 13.5px;
  color: var(--color-body);
}
.wrm-warn-pill {
  padding: 2px 10px;
  border-radius: 999px;
  border: 0;
  background: var(--color-warn-soft);
  color: var(--color-warn);
  font-size: 13.5px;
  font-weight: 500;
}
.wrm-depth {
  display: inline-flex;
  gap: 3px;
  padding: 2px;
  border: 1px solid var(--color-line);
  border-radius: 9px;
  background: var(--color-surface-subtle);
}
.wrm-seg {
  padding: 4px 11px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.wrm-seg[aria-pressed='true'] {
  background: var(--color-panel);
  border-color: var(--color-line-strong);
  color: var(--color-accent);
  font-weight: 600;
  box-shadow: var(--shadow-xs);
}
.wrm-link-btn,
.wrm-clear-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  color: var(--color-accent);
  font: inherit;
  font-size: 13.5px;
  font-weight: 500;
  cursor: pointer;
}
.wrm-link-btn:hover,
.wrm-clear-btn:hover {
  border-color: var(--color-line);
  background: var(--color-surface-subtle);
}
.wrm-filters {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: 9px 14px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-panel);
  font-size: 13.5px;
}
.wrm-filter-label {
  color: var(--color-muted);
  font-weight: 500;
}
.wrm-pill {
  padding: 3px 11px;
  border: 1px solid var(--color-line);
  border-radius: 999px;
  background: var(--color-surface-subtle);
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.wrm-pill[aria-pressed='true'] {
  border-color: var(--color-line-strong);
  background: var(--color-info-soft);
  color: var(--color-accent);
  font-weight: 600;
}
.wrm-pill small {
  color: var(--color-muted);
  font-size: 13.5px;
  margin-left: 3px;
}
.wrm-state,
.wrm-empty {
  padding: 26px 18px;
  border: 1px solid var(--color-line);
  border-radius: 14px;
  background: var(--color-panel);
  text-align: center;
  font-size: 13.5px;
  color: var(--color-muted);
}
.wrm-state.is-error {
  color: var(--color-danger);
}
.wrm-empty-title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-text);
}
.wrm-empty-note {
  margin: 6px 0 12px;
}
.wrm-retry {
  padding: 6px 14px;
  border: 1px solid var(--color-line-strong);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-accent);
  font: inherit;
  font-size: 13.5px;
  font-weight: 500;
  cursor: pointer;
}
.wrm-stage {
  position: relative;
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(250px, 290px) minmax(0, 1fr);
  gap: 16px 46px;
  align-items: start;
  padding: 18px 16px;
  border: 1px solid var(--color-line);
  border-radius: 14px;
  background: var(--color-panel);
  box-shadow: var(--shadow-card);
}
.wrm-svg {
  position: absolute;
  inset: 0;
  pointer-events: none;
  z-index: 1;
}
.wrm-curve {
  fill: none;
  stroke: #94a3b8;
  stroke-width: 1.5;
  stroke-opacity: 0.55;
  transition: stroke 0.15s, stroke-width 0.15s, stroke-opacity 0.15s;
}
.wrm-curve.is-emphasized {
  stroke: var(--color-accent);
  stroke-width: 2.3;
  stroke-opacity: 0.95;
}
.wrm-curve.is-conflict {
  stroke: var(--color-danger);
}
.wrm-curve.is-dim {
  stroke-opacity: 0.14;
}
.wrm-col {
  position: relative;
  z-index: 2;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}
.wrm-col-left {
  padding: 12px;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-surface-subtle);
}
.wrm-col-right {
  padding: 12px;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-ink);
}
.wrm-col-center {
  align-self: center;
}
.wrm-col-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin: 0;
  padding: 6px 10px;
  border: 1px solid var(--color-line);
  border-radius: 8px;
  background: var(--color-panel);
  font-size: 14px;
  font-weight: 650;
  color: var(--color-text);
}
.wrm-col-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.wrm-dir-cue {
  color: var(--color-accent);
  font-weight: 700;
}
.wrm-col-count {
  padding: 0 8px;
  border-radius: 999px;
  border: 1px solid var(--color-line);
  background: var(--color-surface-subtle);
  color: var(--color-body);
  font-size: 13.5px;
  font-weight: 600;
}
.wrm-col-empty {
  margin: 0;
  padding: 16px 12px;
  border: 1px dashed var(--color-line-strong);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.7);
  color: var(--color-muted);
  font-size: 13.5px;
  text-align: center;
}
.wrm-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.wrm-center-card {
  border: 1px solid var(--color-line-strong);
  border-radius: 14px;
  background: var(--color-panel);
  box-shadow: var(--shadow-float);
  display: flex;
  flex-direction: column;
}
.wrm-center-band {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--color-line);
  border-radius: 13px 13px 0 0;
  background: var(--color-surface-subtle);
}
.wrm-center-badge {
  font-size: 13.5px;
  font-weight: 650;
  color: var(--color-accent);
}
.wrm-center-body {
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.wrm-center-title {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
  color: var(--color-text);
  line-height: 1.45;
}
.wrm-center-cat {
  margin: 0;
  align-self: flex-start;
  padding: 1px 8px;
  border: 1px solid var(--color-line);
  border-radius: 6px;
  background: var(--color-surface-subtle);
  font-size: 13.5px;
  color: var(--color-muted);
}
.wrm-center-statuses {
  list-style: none;
  margin: 2px 0 0;
  padding: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.wrm-center-hint {
  margin: 4px 0 0;
  font-size: 13.5px;
  line-height: 1.55;
  color: var(--color-muted);
}
.wrm-type-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 1px 8px;
  border: 0;
  border-radius: 6px;
  font-size: 13.5px;
  font-weight: 600;
  line-height: 1.45;
}
.wrm-type-badge.type-info,
.wrm-hop-ico.type-info {
  background: var(--color-info-soft);
  color: var(--color-info);
}
.wrm-type-badge.type-ok,
.wrm-hop-ico.type-ok {
  background: var(--color-ok-soft);
  color: var(--color-ok);
}
.wrm-type-badge.type-warn,
.wrm-hop-ico.type-warn {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.wrm-type-badge.type-conflict,
.wrm-hop-ico.type-conflict {
  background: var(--color-conflict-soft);
  color: var(--color-conflict);
}
.wrm-type-badge.type-muted,
.wrm-hop-ico.type-muted {
  background: var(--color-surface-sunken);
  color: var(--color-body);
}
.wrm-status-pill,
.wrm-flag-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 9px;
  border-radius: 999px;
  border: 0;
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1.45;
}
.wrm-status-pill.tone-ok,
.wrm-flag-pill.tone-ok {
  background: var(--color-ok-soft);
  color: var(--color-ok);
}
.wrm-status-pill.tone-info,
.wrm-flag-pill.tone-info {
  background: var(--color-info-soft);
  color: var(--color-info);
}
.wrm-status-pill.tone-warn,
.wrm-flag-pill.tone-warn {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.wrm-status-pill.tone-danger,
.wrm-flag-pill.tone-danger {
  background: var(--color-danger-soft);
  color: var(--color-danger);
}
.wrm-status-pill.tone-muted,
.wrm-flag-pill.tone-muted {
  background: var(--color-surface-sunken);
  color: var(--color-body);
}
.wrm-node-card {
  border: 1px solid var(--color-line);
  border-radius: 11px;
  background: var(--color-panel);
  padding: 11px 13px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  box-shadow: var(--shadow-xs);
  transition: border-color 0.15s, opacity 0.15s, box-shadow 0.15s;
}
.wrm-node-card.is-hovered {
  border-color: var(--color-line-strong);
  box-shadow: var(--shadow-float);
}
.wrm-node-card.is-dim {
  opacity: 0.42;
}
.wrm-node-card.is-conflict {
  background: var(--color-panel);
  border: 1px solid var(--color-line-strong);
}
.wrm-node-card.is-unsupported {
  border-style: dashed;
  border-color: var(--color-line-strong);
}
.wrm-card-main {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 5px;
  width: 100%;
  padding: 0;
  border: 0;
  background: transparent;
  text-align: left;
  font: inherit;
  color: var(--color-text);
  cursor: pointer;
}
.wrm-card-main:disabled {
  cursor: default;
}
.wrm-card-main:not(:disabled):hover .wrm-card-title {
  color: var(--color-accent);
  text-decoration: underline;
}
.wrm-card-title {
  font-size: 14.5px;
  font-weight: 600;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.wrm-card-flags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 6px;
}
.wrm-edge-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.wrm-edge-pill {
  padding: 2px 9px;
  border: 1px solid var(--color-line-strong);
  border-radius: 7px;
  background: var(--color-surface-subtle);
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.wrm-edge-pill:hover,
.wrm-edge-pill.is-active {
  border-color: var(--color-line-strong);
  background: var(--color-info-soft);
  color: var(--color-accent);
}
.wrm-edge-pill.is-conflict {
  background: var(--color-danger-soft);
  border-color: transparent;
  color: var(--color-danger);
  font-weight: 600;
}
.wrm-edge-pill.is-unsupported {
  border-style: dashed;
  border-color: var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-warn);
}
.wrm-edge-dir {
  color: var(--color-muted);
  margin-left: 3px;
}
.wrm-second-hop {
  list-style: none;
  margin: 2px 0 0;
  padding: 8px 0 0 8px;
  border-top: 1px dashed var(--color-line);
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.wrm-hop-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 6px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
  text-align: left;
  cursor: pointer;
}
.wrm-hop-btn:not(:disabled):hover {
  background: var(--color-info-soft);
  color: var(--color-accent);
}
.wrm-hop-ico {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 5px;
  border: 0;
  flex-shrink: 0;
}
.wrm-hop-rel {
  color: var(--color-muted);
}
.wrm-band {
  padding: 14px 16px;
  border: 1px solid var(--color-line);
  border-radius: 14px;
  background: var(--color-panel);
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.wrm-band.is-lateral {
  background: var(--color-panel);
  border-color: var(--color-line);
  box-shadow: var(--shadow-xs);
}
.wrm-band.is-unsupported {
  background: var(--color-panel);
  border: 1px dashed var(--color-line-strong);
}
.wrm-band-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.wrm-band-head h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 650;
  color: var(--color-text);
}
.wrm-band-tag {
  padding: 1px 9px;
  border-radius: 6px;
  border: 0;
  font-size: 13.5px;
  font-weight: 600;
}
.wrm-band-tag.is-lateral {
  background: var(--color-conflict-soft);
  color: var(--color-conflict);
}
.wrm-band-tag.is-unsupported {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.wrm-band-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
  gap: 10px;
}
.wrm-inspector {
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-panel);
  box-shadow: var(--shadow-card);
  display: flex;
  flex-direction: column;
}
.wrm-inspector-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--color-line);
  border-radius: 11px 11px 0 0;
  background: var(--color-surface-subtle);
  font-size: 14px;
}
.wrm-inspector-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.wrm-inspector-tag {
  padding: 1px 8px;
  border-radius: 6px;
  border: 0;
  background: var(--color-info-soft);
  color: var(--color-info);
  font-size: 13.5px;
  font-weight: 600;
}
.wrm-inspector-sub {
  font-size: 13.5px;
  color: var(--color-muted);
}
.wrm-inspector-body {
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.wrm-inspector-note {
  margin: 0;
  font-size: 13.5px;
  color: var(--color-body);
}
.wrm-warn-line {
  margin: 0;
  font-size: 13.5px;
  color: var(--color-warn);
}
.wrm-inspector-kv {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: 5px 12px;
  margin: 0;
  font-size: 13.5px;
}
.wrm-inspector-kv dt {
  color: var(--color-muted);
}
.wrm-inspector-kv dd {
  margin: 0;
  font-family: var(--font-mono);
  word-break: break-all;
  color: var(--color-body);
}

@media (max-width: 780px) {
  .wrm-stage {
    grid-template-columns: minmax(0, 1fr);
    gap: 14px;
  }
}
</style>
