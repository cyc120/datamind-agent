<script setup lang="ts">
import { computed } from 'vue'
import type { ImpactBlastEdge, ImpactBlastNode, ImpactSeverity } from '../../api/types'

const props = defineProps<{
  nodes: ImpactBlastNode[]
  edges: ImpactBlastEdge[]
  selectedId: string | null
}>()

const emit = defineEmits<{
  (e: 'select', node: ImpactBlastNode): void
  (e: 'clear'): void
}>()

const LAYER_TITLES = [
  '变更触发源',
  '直接翻转 / 指标',
  '受波及历史运行',
  'Wiki / 规则 / 未知',
] as const

const NODE_W = 192
const NODE_H = 60
const COL_GAP = 48
const ROW_GAP = 14
const PAD_X = 16
const PAD_TOP = 46
const PAD_BOTTOM = 20

const STATUS_ZH_TOKENS: Record<string, string> = {
  within_range: '合规',
  out_of_range: '超限',
  needs_review: '待复核',
  insufficient_evidence: '证据不足',
  current: '有效',
  stale: '已陈旧',
  unavailable: '不可用',
}

interface PositionedNode {
  node: ImpactBlastNode
  x: number
  y: number
}

const layout = computed(() => {
  const byLayer: Record<number, ImpactBlastNode[]> = { 0: [], 1: [], 2: [], 3: [] }
  for (const node of props.nodes) {
    const l = Math.max(0, Math.min(3, node.layer))
    byLayer[l].push(node)
  }
  const activeLayers = [0, 1, 2, 3].filter((l) => byLayer[l].length > 0)
  const maxRows = Math.max(1, ...[0, 1, 2, 3].map((l) => byLayer[l].length))
  const contentHeight = maxRows * NODE_H + (maxRows - 1) * ROW_GAP
  const width = PAD_X * 2 + 4 * NODE_W + 3 * COL_GAP
  const height = Math.max(220, PAD_TOP + contentHeight + PAD_BOTTOM)

  const positioned: PositionedNode[] = []
  const byId = new Map<string, PositionedNode>()

  for (let layer = 0; layer <= 3; layer++) {
    const list = byLayer[layer]
    const colX = PAD_X + layer * (NODE_W + COL_GAP)
    const groupHeight = list.length > 0 ? list.length * NODE_H + (list.length - 1) * ROW_GAP : 0
    const startY = PAD_TOP + Math.max(0, (contentHeight - groupHeight) / 2)
    list.forEach((node, idx) => {
      const p: PositionedNode = {
        node,
        x: colX,
        y: startY + idx * (NODE_H + ROW_GAP),
      }
      positioned.push(p)
      byId.set(node.id, p)
    })
  }

  return { width, height, positioned, byId, byLayer, activeLayers }
})

/**
 * 严格有向因果链追踪：仅高亮所选节点的上游祖先与下游后代，避免无向连通块误亮兄弟分支。
 */
const causalChain = computed(() => {
  const ancestors = new Set<string>()
  const descendants = new Set<string>()
  if (!props.selectedId) {
    return { nodes: new Set<string>(), ancestors, descendants }
  }

  ancestors.add(props.selectedId)
  let changed = true
  while (changed) {
    changed = false
    for (const edge of props.edges) {
      if (ancestors.has(edge.dst) && !ancestors.has(edge.src)) {
        ancestors.add(edge.src)
        changed = true
      }
    }
  }

  descendants.add(props.selectedId)
  changed = true
  while (changed) {
    changed = false
    for (const edge of props.edges) {
      if (descendants.has(edge.src) && !descendants.has(edge.dst)) {
        descendants.add(edge.dst)
        changed = true
      }
    }
  }

  const nodes = new Set<string>([...ancestors, ...descendants])
  return { nodes, ancestors, descendants }
})

const renderedEdges = computed(() => {
  const out: Array<{
    edge: ImpactBlastEdge
    d: string
    highlighted: boolean
    dimmed: boolean
  }> = []
  const hasSelection = !!props.selectedId
  const { ancestors, descendants } = causalChain.value
  for (const edge of props.edges) {
    const src = layout.value.byId.get(edge.src)
    const dst = layout.value.byId.get(edge.dst)
    if (!src || !dst) continue
    const x1 = src.x + NODE_W
    const y1 = src.y + NODE_H / 2
    const x2 = dst.x
    const y2 = dst.y + NODE_H / 2
    const dx = Math.max(24, (x2 - x1) * 0.45)
    const d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`
    const onUpstream = ancestors.has(edge.src) && ancestors.has(edge.dst)
    const onDownstream = descendants.has(edge.src) && descendants.has(edge.dst)
    const highlighted = hasSelection && (onUpstream || onDownstream)
    out.push({
      edge,
      d,
      highlighted,
      dimmed: hasSelection && !highlighted,
    })
  }
  return out
})

const SEVERITY_COLORS: Record<ImpactSeverity, { bg: string; border: string; dot: string; text: string }> = {
  critical: { bg: '#fef2f2', border: '#ef4444', dot: '#dc2626', text: '#991b1b' },
  warning: { bg: '#fffbeb', border: '#f59e0b', dot: '#d97706', text: '#92400e' },
  improved: { bg: '#ecfdf5', border: '#10b981', dot: '#059669', text: '#065f46' },
  info: { bg: '#eff6ff', border: '#3b82f6', dot: '#2563eb', text: '#1e40af' },
  unknown: { bg: '#f8fafc', border: '#94a3b8', dot: '#64748b', text: '#334155' },
}

const LEGEND_ITEMS: Array<{ severity: ImpactSeverity; label: string }> = [
  { severity: 'info', label: '变更源' },
  { severity: 'critical', label: '恶化 / 超限' },
  { severity: 'warning', label: '受波及 / 待复核' },
  { severity: 'improved', label: '改善' },
  { severity: 'unknown', label: '无法判定' },
]

function colorsFor(severity: ImpactSeverity) {
  return SEVERITY_COLORS[severity] || SEVERITY_COLORS.info
}

function formatSubtitle(raw: string): string {
  if (!raw) return ''
  let out = raw
  for (const [k, v] of Object.entries(STATUS_ZH_TOKENS)) {
    if (out.includes(k)) {
      out = out.split(k).join(v)
    }
  }
  return out
}

function trimLabel(text: string, maxLen: number): string {
  const s = (text || '').trim()
  return s.length <= maxLen ? s : `${s.slice(0, maxLen - 1)}…`
}
</script>

<template>
  <div class="imp-graph-wrap" data-testid="impact-radar-graph">
    <div v-if="!nodes.length" class="imp-graph-empty">
      暂无可绘制的影响传播节点。
    </div>
    <template v-else>
      <div class="imp-graph-toolbar">
        <div class="imp-legend" aria-label="图例">
          <span v-for="item in LEGEND_ITEMS" :key="item.severity" class="imp-legend-item">
            <span class="imp-legend-dot" :style="{ background: colorsFor(item.severity).dot }" />
            <span>{{ item.label }}</span>
          </span>
        </div>
        <button
          v-if="selectedId"
          type="button"
          class="imp-clear-btn"
          data-testid="impact-clear-selection"
          @click="emit('clear')"
        >
          清除高亮
        </button>
      </div>

      <div class="imp-svg-scroll">
        <svg
          class="imp-graph-svg"
          :viewBox="`0 0 ${layout.width} ${layout.height}`"
          role="img"
          aria-label="变更爆炸半径传播图"
          @click.self="emit('clear')"
        >
          <defs>
            <marker
              id="imp-arrow"
              viewBox="0 0 10 10"
              refX="8"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#94a3b8" />
            </marker>
            <marker
              id="imp-arrow-active"
              viewBox="0 0 10 10"
              refX="8"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#1d4ed8" />
            </marker>
          </defs>

          <!-- 4 层列标题与浅底泳道 -->
          <g v-for="(title, colIdx) in LAYER_TITLES" :key="title" @click="emit('clear')">
            <rect
              :x="PAD_X + colIdx * (NODE_W + COL_GAP) - 7"
              y="8"
              :width="NODE_W + 14"
              :height="layout.height - 16"
              rx="11"
              fill="#f8fafc"
              stroke="#e2e8f0"
              stroke-width="1"
            />
            <text
              :x="PAD_X + colIdx * (NODE_W + COL_GAP) + NODE_W / 2"
              y="28"
              text-anchor="middle"
              class="imp-col-title"
            >
              {{ title }} ({{ layout.byLayer[colIdx].length }})
            </text>
          </g>

          <!-- 传播连线 -->
          <g>
            <path
              v-for="item in renderedEdges"
              :key="item.edge.id"
              :d="item.d"
              fill="none"
              :stroke="item.highlighted ? '#1d4ed8' : '#94a3b8'"
              :stroke-width="item.highlighted ? 2.2 : 1.35"
              :stroke-opacity="item.dimmed ? 0.2 : 0.85"
              :stroke-dasharray="item.edge.relation === 'unknown_lineage' ? '5 4' : undefined"
              :marker-end="item.highlighted ? 'url(#imp-arrow-active)' : 'url(#imp-arrow)'"
            />
          </g>

          <!-- 分层节点 -->
          <g
            v-for="item in layout.positioned"
            :key="item.node.id"
            class="imp-node-group"
            :class="{
              'is-selected': item.node.id === selectedId,
              'is-dimmed': !!selectedId && !causalChain.nodes.has(item.node.id),
            }"
            :transform="`translate(${item.x}, ${item.y})`"
            role="button"
            tabindex="0"
            :data-testid="`impact-node-${item.node.kind}`"
            @click.stop="emit('select', item.node)"
            @keydown.enter.prevent="emit('select', item.node)"
            @keydown.space.prevent="emit('select', item.node)"
          >
            <title>{{ item.node.label }} — {{ formatSubtitle(item.node.subtitle) }}</title>
            <rect
              x="0"
              y="0"
              :width="NODE_W"
              :height="NODE_H"
              rx="10"
              :fill="colorsFor(item.node.severity).bg"
              :stroke="item.node.id === selectedId ? '#1d4ed8' : colorsFor(item.node.severity).border"
              :stroke-width="item.node.id === selectedId ? 2.4 : 1.3"
            />
            <circle
              cx="14"
              cy="22"
              r="4.5"
              :fill="colorsFor(item.node.severity).dot"
            />
            <text
              x="25"
              y="26"
              class="imp-node-title"
              :fill="colorsFor(item.node.severity).text"
            >
              {{ trimLabel(item.node.label, 17) }}
            </text>
            <text x="13" y="46" class="imp-node-sub">
              {{ trimLabel(formatSubtitle(item.node.subtitle), 22) }}
            </text>
          </g>
        </svg>
      </div>
    </template>
  </div>
</template>

<style scoped>
.imp-graph-wrap {
  width: 100%;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-panel);
  padding: 10px 12px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.imp-graph-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.imp-legend {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 11.5px;
  color: var(--color-muted);
}
.imp-legend-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.imp-legend-dot {
  width: 8px;
  height: 8px;
  border-radius: 999px;
  display: inline-block;
}
.imp-clear-btn {
  padding: 3px 9px;
  border: 1px solid var(--color-line);
  border-radius: 6px;
  background: var(--color-surface-subtle);
  color: var(--color-body);
  font-size: 11.5px;
  cursor: pointer;
}
.imp-clear-btn:hover {
  border-color: var(--color-accent);
  color: var(--color-accent);
}
.imp-svg-scroll {
  width: 100%;
  max-height: 460px;
  overflow: auto;
}
.imp-graph-empty {
  padding: 40px 16px;
  text-align: center;
  font-size: 13.5px;
  color: var(--color-muted);
}
.imp-graph-svg {
  display: block;
  width: 100%;
  min-width: 620px;
  height: auto;
}
.imp-col-title {
  font-size: 11.5px;
  font-weight: 600;
  fill: #475569;
}
.imp-node-group {
  cursor: pointer;
  transition: opacity 0.16s ease;
}
.imp-node-group.is-dimmed {
  opacity: 0.28;
}
.imp-node-group:hover rect {
  filter: drop-shadow(0 3px 8px rgba(15, 23, 42, 0.12));
}
.imp-node-group.is-selected rect {
  filter: drop-shadow(0 4px 10px rgba(29, 78, 216, 0.18));
}
.imp-node-title {
  font-size: 12.5px;
  font-weight: 600;
}
.imp-node-sub {
  font-size: 11px;
  fill: #475569;
}
</style>
