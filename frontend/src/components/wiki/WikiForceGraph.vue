<script setup lang="ts">
import { useWikiRequests } from './wikiRequests'
import { computed, nextTick, onDeactivated, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'

import { WIKI_PAGE_LIMITS, listWikiEntries, wikiEntryGraph, wikiSpaceGraph } from '../../api/client'
import type { WikiGraphNode, WikiGraphRelation } from '../../api/types'
import WikiGraphSettings from './WikiGraphSettings.vue'
import WikiIcon from './WikiIcon.vue'
import { iconLabel, iconPath, type WikiIconName } from './wikiIcons'
import {
  LINE_LEGEND,
  legendMarkItems,
  legendNodeItems,
  nodeIcon,
  nodeKindLabel,
  nodeMarks,
  nodeTypeLabel,
} from './wikiStatus'
import type { WikiStatusMark } from './wikiStatus'
import {
  DEFAULT_APPEARANCE,
  DEFAULT_COLOR_STATE,
  DEFAULT_FILTERS,
  DEFAULT_FORCE_PARAMS,
  ENTRY_TYPE_OPTIONS,
  ForceLayout,
  REDUCED_MOTION_ITERATIONS,
  clampForceParams,
} from './forceLayout'
import type {
  ForceParams,
  LayoutNode,
  WikiAppearanceState,
  WikiColorState,
  WikiFilterState,
} from './forceLayout'

/* ============================================================================
 * Wiki 力导向关系图（契约 §8.2 语义 / §8.3 交互 / §9 视觉基线与布局边界）
 *
 * 为什么是 SVG 而不是 canvas：本图的上限被冻结在 100 节点 / 300 关系（§9.3），
 * 这个量级下 SVG 足够流畅，而且「图外可聚焦的词条目录 + 图内可 Tab 的节点」这条
 * 无障碍要求（§8.3 末段）在 SVG 上是原生的（`<g tabindex="0">` 就是可聚焦元素），
 * canvas 得自己重写一套 hit-test 与焦点管理。
 *
 * 五条硬边界落在哪里（都能在本文件里指出具体代码）：
 *   1. **不阻塞交互**：布局只在 requestAnimationFrame 回调里跑 `layout.tick(4)`
 *      （一帧 4 次迭代，100 节点 / 300 关系上约 0.2ms），没有同步长循环；
 *      低运动模式才一次算完（`runToEnd()`），用的还是同一份 300 次 / 5 秒预算。
 *   2. **收敛 / 暂停 / 隐藏 / 离开就停**：`layout.tick()` 返回 0 就退出循环；
 *      `visibilitychange`、`onBeforeUnmount`、暂停开关都调用 `stopSimulation()`。
 *   3. **只在三种情形重排**：节点关系集合变化（`sync`）、布局参数变化（`setParams`）、
 *      用户点「重新排布 / 恢复布局 / 按新力度重排」（`reheat`）。缩放、平移、选中、
 *      打开详情**不碰** layout —— 视图变换是独立的 `view` 对象，布局坐标是
 *      **与画布无关的虚拟空间**（容器 resize 也不需要重排）。
 *   4. **圆点大小只由「已加载连接数」决定**（`degreesOf` 在 forceLayout 里按并集重算，
 *      原因见那里的注释），有上下限；孤立节点保底半径，仍可见、可点击。
 *   5. **语义红线**：本组件不持有任何"全库"口径的数字；标题一律用服务端下发的
 *      `scope_description`（"当前授权范围图（不是全库全图）"）。
 * ========================================================================== */

const group = useWikiRequests()

const props = withDefaults(
  defineProps<{
    /** 空间 id。留空时先请求一次目录，用响应里的 `meta.space_id` 自举
     *  （第一版 space_id 与 user_id 一一对应，前端不需要猜、也不需要自己存）。 */
    spaceId?: string
    /** 画布高度（CSS 值）；宽度由容器决定 */
    neighborhood?: string
    activeRelation?: string | null
    height?: string
  }>(),
  { spaceId: '', height: '560px' },
)

const emit = defineEmits<{
  (e: 'loaded', ids: string[]): void
  (e: 'pick-node', node: WikiGraphNode): void
  (e: 'pick-relation', relation: WikiGraphRelation): void
  (e: 'focus-search'): void
  (e: 'dismiss'): void
  /** 用户要求打开详情（**不**改变当前视野与选中状态） */
  (e: 'open-entry', entryId: string): void
}>()

/** 选中项可被父组件双向绑定（深链 `/#/wiki/:entryId` 由页面把 id 传进来）。 */
const selectedEntryId = defineModel<string | null>('selectedEntryId', { default: null })

/* 四组设置：允许父组件绑定（用于持久化）；不绑定时就是组件内的本地状态。 */
const filters = defineModel<WikiFilterState>('filters', { default: () => ({ ...DEFAULT_FILTERS }) })
const colors = defineModel<WikiColorState>('colors', { default: () => ({ ...DEFAULT_COLOR_STATE }) })
const appearance = defineModel<WikiAppearanceState>('appearance', {
  default: () => ({ ...DEFAULT_APPEARANCE }),
})
const forces = defineModel<ForceParams>('forces', { default: () => ({ ...DEFAULT_FORCE_PARAMS }) })

/* ── 服务端数据（只有"当前授权范围图"这一份口径，没有第二个数据源）────────── */
const nodes = ref<WikiGraphNode[]>([])
const relations = ref<WikiGraphRelation[]>([])
const loaded = ref({ nodes: 0, relations: 0 })
const limitReached = ref<{ nodes: number; relations: number } | null>(null)
const truncatedReason = ref<string | null>(null)
const warnings = ref<string[]>([])
const hasMore = ref(false)
const nextCursor = ref<string | null>(null)
const spaceIdResolved = ref(props.spaceId)

const loading = ref(false)
const loadingMore = ref(false)
const error = ref('')
const loadMoreError = ref('')

/* ── 布局与视图 ───────────────────────────────────────────────────────────── */
const layout = shallowRef<ForceLayout | null>(null)
/** 每帧替换的一份坐标快照：让 Vue 用扁平响应式追踪坐标，而不是把 Vue 反应式塞进 ForceLayout。 */
const frame = ref<LayoutNode[]>([])
const view = ref({ x: 0, y: 0, k: 1 })
/** 用户是否自己动过视图：动过之后自动适应就不再抢镜头。 */
const userAdjustedView = ref(false)
const canvas = ref<HTMLElement | null>(null)
const svgEl = ref<SVGSVGElement | null>(null)
const size = ref({ w: 900, h: 560 })
interface PointerStart { pointerId: number; x: number; y: number }
const dragging = ref<(PointerStart & { id: string; dx: number; dy: number }) | null>(null)
const panning = ref<(PointerStart & { ox: number; oy: number }) | null>(null)
const focusedNodeId = ref<string | null>(null)
const keyboardInGraph = ref(false)
const nodeEls = new Map<string, SVGGElement>()
let gestureMoved = false
let touchGesture = false
let edgePress: PointerStart | null = null

/* ── 悬停与聚焦───────── */
/** 悬停的节点 id；进入图谱交互时置位，离开或开始平移/拖拽时清空。 */
const hoverNodeId = ref<string | null>(null)
/** 悬停的连线 id；连线不可拖拽，只用于加粗与强制显示关系类型标签。 */
const hoverLinkId = ref<string | null>(null)
/** tooltip 的定位点（相对画布容器的 CSS 像素）。 */
const hoverPoint = ref({ x: 0, y: 0 })
/** 图例锁定：点某一枚状态图标后，只有带这枚标记的节点保持高亮；再点一次解除。
 *  纯样式（不改筛选、不发请求），与「聚焦邻域」同属"把注意力收窄"的手段。 */
const legendLock = ref<string | null>(null)
const settingsOpen = ref(false)
const legendOpen = ref(false)
const toolPanel = ref<HTMLDivElement | null>(null)
const legendPanel = ref<HTMLDivElement | null>(null)
const settingsToggle = ref<HTMLButtonElement | null>(null)
const legendToggle = ref<HTMLButtonElement | null>(null)

const systemReducedMotion = ref(false)
let rafId: number | null = null
let resizeObserver: ResizeObserver | null = null
let motionQuery: MediaQueryList | null = null
let fetchToken = 0
let debounceTimer: number | null = null
let pagesLoaded = 0

interface RangePositions {
  key: string
  pages: number
  viewport: { x: number; y: number; k: number }
  positions: Map<string, LayoutNode>
  linkKey: string
}
let rangePositions: RangePositions | undefined

const lowMotion = computed(() => appearance.value.lowMotion || systemReducedMotion.value)

/* ── 节点/关系的读取助手（`node_kind` 是判别键，三种载荷只有一个存在）──────── */

function nodeIdOf(node: WikiGraphNode | undefined | null): string {
  if (!node) return ''
  return String(node.node_id ?? node.entry?.entry_id ?? node.run?.run_id ?? node.evidence_ref?.evidence_ref_id ?? '')
}

function isEntryNode(node: WikiGraphNode | undefined | null): boolean {
  return !!node && node.node_kind === 'entry' && !!node.entry
}

/** 标题：优先词条标题；非词条图层退回该图层自己的可读字段，最后才是裸 id。 */
function nodeTitle(node: WikiGraphNode | undefined | null): string {
  if (!node) return '(未知节点)'
  if (node.entry?.title) return String(node.entry.title)
  if (node.run?.question) return String(node.run.question)
  if (node.evidence_ref?.source_ref) return String(node.evidence_ref.source_ref)
  if (node.node_kind === 'evidence_ref') return '来源证据'
  if (node.node_kind === 'run') return '运行记录'
  if (node.entry?.entry_id) return String(node.entry.entry_id)
  return String(node.node_id ?? '(无标题)')
}

const links = computed(() =>
  relations.value.map((relation) => ({
    id: String(relation.relation_id),
    source: String(relation.src),
    target: String(relation.dst),
  })),
)

const nodeIndex = computed(() => {
  const map = new Map<string, WikiGraphNode>()
  for (const node of nodes.value) map.set(nodeIdOf(node), node)
  return map
})

/** 坐标索引：每帧建一次，代替在模板里对每条线做一次 `find`。 */
const positionById = computed(() => {
  const map = new Map<string, LayoutNode>()
  for (const node of frame.value) map.set(node.id, node)
  return map
})

function nodeAt(id: string): WikiGraphNode | undefined {
  return nodeIndex.value.get(id)
}

function getRelation(id: string): WikiGraphRelation | undefined {
  return relations.value.find((relation) => String(relation.relation_id) === id)
}

function getRelations(id: string): WikiGraphRelation[] {
  return relations.value.filter((relation) => String(relation.src) === id || String(relation.dst) === id)
}

const selectedEdge = computed(() => props.activeRelation ? getRelation(props.activeRelation) : undefined)
const selectedEdgeEnds = computed(() => selectedEdge.value
  ? new Set([String(selectedEdge.value.src), String(selectedEdge.value.dst)])
  : new Set<string>())

const selectedNode = computed<WikiGraphNode | null>(() =>
  selectedEntryId.value ? (nodeAt(selectedEntryId.value) ?? null) : null,
)

/* ── 颜色（契约 §9.2：初始深浅灰；启用后按类型或分类着色，且必须有图例与文字说明）── */

/** 词条类型 → 颜色。**只为分组服务**，与置信度/权威/审核结果无关。 */
const TYPE_COLORS: Record<string, string> = {
  business_entity: '#2563eb',
  metric: '#16a34a',
  norm: '#d97706',
  conclusion: '#7c3aed',
}
/** 分类着色的调色板：按分类名排序后取模，保证同一分类在同一份数据里颜色稳定。 */
const CATEGORY_PALETTE = [
  '#2563eb',
  '#16a34a',
  '#d97706',
  '#7c3aed',
  '#0891b2',
  '#e11d48',
  '#4f46e5',
  '#0d9488',
]
const NODE_KIND_COLORS: Record<string, string> = {
  entry: '#2563eb',
  evidence_ref: '#0891b2',
  run: '#7c3aed',
}
const NO_CATEGORY_KEY = '未分类'

/** 分类名 → 颜色：按已加载集合里的分类名**排序**取模（不是按出现顺序，避免翻页后变色）。 */
const categoryColorMap = computed(() => {
  const names = new Set<string>()
  for (const node of nodes.value) {
    const category = node.entry?.category
    if (category) names.add(String(category))
  }
  const map = new Map<string, string>()
  ;[...names]
    .sort()
    .forEach((name, index) => map.set(name, CATEGORY_PALETTE[index % CATEGORY_PALETTE.length]))
  return map
})

interface LegendItem {
  key: string
  label: string
  color: string
  count: number
}

function colorForNode(node: WikiGraphNode | undefined): string {
  if (!node) return '#9ca3af'
  if (!colors.value.enabled) return '#e7e8ee'
  if (colors.value.by === 'type' && isEntryNode(node)) {
    return TYPE_COLORS[String(node.entry?.entry_type)] ?? '#9ca3af'
  }
  if (colors.value.by === 'category' && isEntryNode(node)) {
    const category = node.entry?.category ? String(node.entry.category) : NO_CATEGORY_KEY
    return category === NO_CATEGORY_KEY
      ? '#9ca3af'
      : (categoryColorMap.value.get(category) ?? '#9ca3af')
  }
  return NODE_KIND_COLORS[String(node.node_kind)] ?? '#9ca3af'
}

/** 描边：灰色模式下是"深灰描边"，启用颜色组后压暗一点，保证白底上仍有轮廓。 */
function strokeForNode(): string {
  return colors.value.enabled ? 'rgba(15,23,42,0.38)' : '#5b6472'
}

/** 图例：**只统计当前已加载集合**，并把这个口径写在每一项上。 */
const legend = computed<LegendItem[]>(() => {
  if (!colors.value.enabled) return []
  const counts = new Map<string, number>()
  const labels = new Map<string, string>()
  const colorOf = new Map<string, string>()
  for (const node of nodes.value) {
    let key: string
    let label: string
    if (colors.value.by === 'type' && isEntryNode(node)) {
      key = node.entry?.entry_type ? String(node.entry.entry_type) : '未标注类型'
      label =
        ENTRY_TYPE_OPTIONS.find((option) => option.value === key)?.label ??
        (key === '未标注类型' ? '未标注类型的词条' : key)
    } else if (colors.value.by === 'category' && isEntryNode(node)) {
      const category = node.entry?.category ? String(node.entry.category) : NO_CATEGORY_KEY
      key = category === NO_CATEGORY_KEY ? NO_CATEGORY_KEY : `category:${category}`
      label = category === NO_CATEGORY_KEY ? '未分类的词条' : `分类：${category}`
    } else {
      key = `kind:${node.node_kind}`
      label = `${nodeKindLabel(String(node.node_kind))}（非词条节点）`
    }
    counts.set(key, (counts.get(key) ?? 0) + 1)
    labels.set(key, label)
    colorOf.set(key, colorForNode(node))
  }
  return [...counts.entries()]
    .sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1))
    .map(([key, count]) => ({
      key,
      label: labels.get(key) ?? key,
      color: colorOf.get(key) ?? '#64748b',
      count,
    }))
})

/** 图例的状态条目：**只列当前已加载集合里实际出现的**标记（含计数）。
 *  这样"图上出现了但图例里查不到"这件事在结构上不可能发生（规范 §4）。 */
const legendMarks = computed(() => legendMarkItems(nodes.value))
const legendTypes = computed(() => legendNodeItems(nodes.value))
const legendKinds = computed(() => [...new Set(nodes.value.map((node) => node.node_kind))])
const legendLines = computed(() => LINE_LEGEND.filter(({ key }) => {
  if (key === 'directed') return relations.value.some((relation) => relation.direction === 'directed')
  return relations.value.some((relation) => key === 'unsupported' ? relation.supported === false : relation.supported !== false)
}))

const legendNote = computed(() => {
  if (!colors.value.enabled) return ''
  return colors.value.by === 'type'
    ? '按词条类型着色：颜色只区分类型，不表示重要程度、置信度或权威。未标注类型的词条与其它图层的节点统一用灰色。'
    : '按分类着色：颜色只区分目录分类，不表示重要程度、置信度或权威。没有分类的词条用灰色。'
})

/* ── 渲染模型：每帧算一次，模板不再做查找 ─────────────────────────────── */

/** 按实测文字宽度在屏幕坐标中避让。选中、键盘焦点和悬停标签先放置，再处理邻居与普通节点。 */
const LABEL_FONT_SIZE = 12
const LABEL_HEIGHT = 17
const labelTextCache = new Map<string, { text: string; width: number }>()
let labelMeasure: CanvasRenderingContext2D | null = null
const fontGeneration = ref(0)
function updateLabelFont() {
  if (canvas.value) labelFontFamily = getComputedStyle(canvas.value).fontFamily
  labelTextCache.clear()
  fontGeneration.value++
}
let labelFontFamily = 'system-ui, sans-serif'

function screenRadius(node: LayoutNode): number {
  const radius = 8 + node.radius * 1.5
  return radius * appearance.value.dotScale
}

function measureLabel(text: string, maxWidth: number, emphasized: boolean) {
  const weight = emphasized ? 600 : 500
  const key = `${fontGeneration.value}:${labelFontFamily}:${LABEL_FONT_SIZE}:${weight}:${maxWidth}:${text}`
  const cached = labelTextCache.get(key)
  if (cached) {
    labelTextCache.delete(key)
    labelTextCache.set(key, cached)
    return cached
  }
  const context = labelMeasure ??= document.createElement('canvas').getContext('2d')
  if (context) context.font = `${weight} ${LABEL_FONT_SIZE}px ${labelFontFamily}`
  const widthOf = (value: string) => context?.measureText(value).width ?? value.length * LABEL_FONT_SIZE
  let fitted = text
  if (widthOf(text) > maxWidth) {
    const chars = [...text]
    let low = 0
    let high = chars.length
    while (low < high) {
      const count = Math.ceil((low + high) / 2)
      if (widthOf(chars.slice(0, count).join('') + '…') <= maxWidth) low = count
      else high = count - 1
    }
    fitted = chars.slice(0, low).join('') + '…'
  }
  const measurement = { text: fitted, width: widthOf(fitted) }
  if (labelTextCache.size >= 1024) labelTextCache.delete(labelTextCache.keys().next().value!)
  labelTextCache.set(key, measurement)
  return measurement
}

interface LabelPlacement { text: string; x: number; y: number; emphasized: boolean; callout: boolean }
interface LabelRect { left: number; right: number; top: number; bottom: number }
interface ScreenCircle { id: string; x: number; y: number; radius: number }

function intersectsCircle(rect: LabelRect, circle: ScreenCircle): boolean {
  const closestX = Math.max(rect.left, Math.min(rect.right, circle.x))
  const closestY = Math.max(rect.top, Math.min(rect.bottom, circle.y))
  return (closestX - circle.x) ** 2 + (closestY - circle.y) ** 2 < circle.radius ** 2
}

function computeLabels(): Map<string, LabelPlacement> {
  const placed = new Map<string, LabelPlacement>()
  const boxes: LabelRect[] = []
  const selected = selectedEntryId.value
  const focused = keyboardInGraph.value ? focusedNodeId.value : null
  const edgeEnds = selectedEdgeEnds.value
  const primary = new Set([selected, focused, hoverNodeId.value, ...edgeEnds].filter((id): id is string => !!id))
  const { k, x: panX, y: panY } = view.value
  const { w, h } = size.value
  boxes.push(
    { left: w - 124, right: w, top: 0, bottom: 52 },
    { left: w - 162, right: w, top: h - 58, bottom: h },
  )
  if (hasMore.value || limitReached.value || truncatedReason.value || warnings.value.includes('AUTHORIZATION_FILTERED')) {
    boxes.push({ left: 0, right: Math.min(w - 164, 212), top: h - 48, bottom: h })
  }
  const budget = Math.max(6, Math.min(60, Math.round(60 * k)))
  const priority = new Set<string>([...primary, ...activeNeighborIds.value])
  const showUnrelated = !selectedNode.value && !selectedEdge.value
  const orderedIds = new Set([
    ...priority,
    ...(showUnrelated ? [...frame.value].sort((a, b) => b.degree - a.degree || a.id.localeCompare(b.id)).map((node) => node.id) : []),
  ])
  const circles = frame.value.map((node) => ({
    id: node.id,
    x: node.x * k + panX,
    y: node.y * k + panY,
    radius: screenRadius(node) + 2,
  }))

  for (const id of orderedIds) {
    const emphasized = primary.has(id)
    if (!appearance.value.showLabels && !emphasized) break
    if (!priority.has(id) && placed.size >= budget) break
    const node = positionById.value.get(id)
    if (!node) continue
    const radius = screenRadius(node)
    const x = node.x * k + panX
    const y = node.y * k + panY
    if (x < -radius || x > w + radius || y < -radius || y > h + radius) continue
    const title = nodeTitle(nodeAt(id))
    for (const width of emphasized ? [360, 156] : [164]) {
      const measurement = measureLabel(title, Math.min(w - 12, width), emphasized)
      const half = measurement.width / 2 + 3
      const center = Math.max(half, Math.min(w - half, x))
      const candidates = [{ x: center, top: y + radius + 5 }]
      if (emphasized) {
        candidates.push(
          { x: center, top: y - radius - LABEL_HEIGHT - 7 },
          { x: x + radius + half + 6, top: y - LABEL_HEIGHT / 2 },
          { x: x - radius - half - 6, top: y - LABEL_HEIGHT / 2 },
        )
      }
      const place = (candidate: { x: number; top: number }, callout = false): boolean => {
        const rect = { left: candidate.x - half, right: candidate.x + half, top: candidate.top, bottom: candidate.top + LABEL_HEIGHT }
        if (rect.left < 0 || rect.right > w || rect.top < 0 || rect.bottom > h) return false
        if (boxes.some((box) => rect.left < box.right && rect.right > box.left && rect.top < box.bottom && rect.bottom > box.top)) return false
        if (circles.some((circle) => (callout || circle.id !== id) && intersectsCircle(rect, circle))) return false
        boxes.push(rect)
        placed.set(id, {
          text: measurement.text,
          x: (candidate.x - panX) / k,
          y: (candidate.top + LABEL_FONT_SIZE - panY) / k,
          emphasized,
          callout,
        })
        return true
      }
      if (candidates.some((candidate) => place(candidate))) break
      if (id === selected || edgeEnds.has(id)) {
        for (let offset = radius + LABEL_HEIGHT; offset < h; offset += LABEL_HEIGHT) {
          const left = Math.max(half, center - half)
          const right = Math.min(w - half, center + half)
          if ([center, left, right].some((x) => place({ x, top: y + offset }, true) || place({ x, top: y - offset - LABEL_HEIGHT }, true))) break
        }
      }
      if (placed.has(id)) break
    }
  }
  return placed
}

interface RenderNode {
  id: string
  x: number
  y: number
  radius: number
  label?: LabelPlacement
  icon: WikiIconName
  kind: string
  fill: string
  stroke: string
  /** 图上只显示最高优先级的异常标记。 */
  marks: WikiStatusMark[]
  /** 标记的**屏幕恒定**尺寸与偏移（缩放时不糊、也不随图缩放） */
  markScale: number
  focused: boolean
  selected: boolean
  hovered: boolean
  neighbor: boolean
  dim: boolean
  aria: string
}

/** 选中操作优先于悬停预览。 */
const activeFocusId = computed(() => selectedEdge.value ? null : selectedEntryId.value ?? hoverNodeId.value)

/** 焦点的一跳邻居（悬停与选中共用同一套算法，避免两种高亮口径不一致）。 */
const activeNeighborIds = computed(() => {
  const set = new Set<string>()
  const focus = activeFocusId.value
  if (!focus) return set
  for (const relation of relations.value) {
    if (relation.src === focus && relation.dst) set.add(String(relation.dst))
    if (relation.dst === focus && relation.src) set.add(String(relation.src))
  }
  set.delete(focus)
  return set
})

const legendLockedIds = computed(() => {
  if (!legendLock.value) return null
  const set = new Set<string>()
  for (const node of nodes.value) {
    if (nodeMarks(node).some((mark) => mark.icon === legendLock.value)) set.add(nodeIdOf(node))
  }
  return set
})

function toggleLegendLock(icon: string): void {
  legendLock.value = legendLock.value === icon ? null : icon
}

const renderNodes = computed<RenderNode[]>(() => {
  const labels = computeLabels()
  const focus = activeFocusId.value
  const neighbors = activeNeighborIds.value
  const hoveredId = hoverNodeId.value
  const locked = legendLockedIds.value
  // 圆点半径在**屏幕空间**恒定：`r = node.radius / k`。理由是这个半径承载的是
  // "已加载连接数"这一个语义（契约 §9.2），它不该随着用户缩放而变成另一种读数；
  // 而且屏幕恒定才能保证缩到很小的时候孤立节点仍然看得见、点得中。
  const inverseScale = 1 / Math.max(MIN_SCALE, view.value.k)
  return frame.value.map((node) => {
    const data = nodeAt(node.id)
    const marks = nodeMarks(data)
    const title = nodeTitle(data)
    const radius = screenRadius(node) * inverseScale
    const selected = node.id === selectedEntryId.value || selectedEdgeEnds.value.has(node.id)
    const focused = keyboardInGraph.value && node.id === focusedNodeId.value
    return {
      id: node.id,
      x: node.x,
      y: node.y,
      radius,
      label: labels.get(node.id),
      icon: nodeIcon(data),
      kind: data?.node_kind ?? '',
      fill: colorForNode(data),
      stroke: strokeForNode(),
      marks,
      markScale: inverseScale,
      selected,
      focused,
      hovered: node.id === hoveredId,
      neighbor: neighbors.has(node.id),
      // 图例筛选和一跳焦点共同决定哪些节点淡化。
      dim:
        (!!locked && !locked.has(node.id)) ||
        (!selected && !focused && node.id !== hoveredId &&
          (selectedEdgeEnds.value.size > 0 || (!!focus && !neighbors.has(node.id)))),

      aria: `${title}，${nodeTypeLabel(data)}，已加载连接 ${node.degree} 条${marks.length ? `，${marks[0].text}` : ''}`,
    }
  })
})

/** 关系类型 -> 中文。键与 wiki 词表（WIKI_DOMAIN.md 3.2 的 21 种）一一对应；未收录的类型一律显示原样代码，不猜。 */
const RELATION_TYPE_ZH: Record<string, string> = {
  restates: '同一主张',
  supersedes: '取代',
  supports: '支持',
  conflicts: '冲突',
  contradicts: '冲突',
  derived_from: '由…推导',
  retrieved_from: '取自',
  verified_by: '经…核验',
  repaired_from: '修复自',
  resolved_by: '经…裁决',
  entity_match: '同一实体',
  version_scope: '版本范围',
  unit_equivalent: '单位等价',
  time_overlap: '时间重叠',
  maps_to: '映射到',
  measures: '度量',
  applies_to: '适用于',
  scoped_by: '范围由…限定',
  threshold_of: '阈值属于',
  about: '关于',
  justified_by: '依据',
}

function relationTypeLabel(relation: WikiGraphRelation): string {
  const code = relation.relation_type ? String(relation.relation_type) : ''
  if (!code) return ''
  return RELATION_TYPE_ZH[code] ?? code
}

interface RenderLink {
  id: string
  x1: number
  y1: number
  x2: number
  y2: number
  unsupported: boolean
  /** 与当前焦点（悬停优先）相连，或被鼠标悬停：加粗 + 强制显示类型标签 */
  emphasized: boolean
  dim: boolean
  arrow: boolean
  hovered: boolean
  /** 连线中点的关系类型中文名；空串表示这条边不标。 */
  label: string
  /** 悬停这条边时给 <title> 用的完整说明（类型 / 方向 / 支持与否） */
  aria: string
}

const renderLinks = computed<RenderLink[]>(() => {
  const positions = positionById.value
  const focus = activeFocusId.value
  const active = props.activeRelation
  const hoveredLink = hoverLinkId.value
  const out: RenderLink[] = []
  for (const relation of relations.value) {
    const src = positions.get(String(relation.src))
    const dst = positions.get(String(relation.dst))
    if (!src || !dst) continue
    const id = String(relation.relation_id)
    const incident = !!focus && (String(relation.src) === focus || String(relation.dst) === focus)
    const selected = active === id
    const isHovered = hoveredLink === id
    const label = relation.supported === false ? relationLabel(relation) : relation.label || relationTypeLabel(relation)
    const dx = dst.x - src.x
    const dy = dst.y - src.y
    const distance = Math.hypot(dx, dy)
    const gap = Math.min(distance * 0.28, (screenRadius(dst) + 1) / view.value.k)
    const trimmed = distance > 0 ? gap / distance : 0
    out.push({
      id,
      x1: src.x,
      y1: src.y,
      x2: dst.x - dx * trimmed,
      y2: dst.y - dy * trimmed,
      unsupported: relation.supported === false,
      emphasized: incident || isHovered || selected,
      dim: !selected && !isHovered && (!!active || (!!focus && !incident)),
      arrow: relation.direction === 'directed',
      hovered: isHovered || selected,
      label: selected ? label : '',
      aria: `${label} · ${relation.direction === 'directed' ? '有向' : relation.direction === 'undirected' ? '无向' : '方向未标注'}`,
    })
  }
  return out
})

/* ── 拉数（永远只取「当前授权范围图」这一份口径）──────────────────────────── */

function resetGraphState(): void {
  stopSimulation()
  pagesLoaded = 0
  nodes.value = []
  relations.value = []
  loaded.value = { nodes: 0, relations: 0 }
  limitReached.value = null
  truncatedReason.value = null
  hasMore.value = false
  nextCursor.value = null
  warnings.value = []
  loadMoreError.value = ''

  focusedNodeId.value = null
  clearHover()
  userAdjustedView.value = false
  layout.value = null
  frame.value = []

}

function requestGraphPage(cursor: string | null, restore_pages?: number) {
  const { layer, q, type, category, status } = filters.value
  if (props.neighborhood) return wikiEntryGraph(props.neighborhood, { layer, depth: 1, limit: 100 }, group)
  return wikiSpaceGraph(spaceIdResolved.value, { layer, q, type, category, status, limit: WIKI_PAGE_LIMITS.graph.default, cursor, restore_pages }, group)
}

function mergeGraphPage(response: Awaited<ReturnType<typeof requestGraphPage>>): void {
  const data = response.data

  loaded.value = {
    nodes: Number(data.loaded?.nodes ?? 0),
    relations: Number(data.loaded?.relations ?? 0),
  }
  limitReached.value = data.limit_reached ?? null
  truncatedReason.value = data.truncated_reason ?? null
  hasMore.value = !!response.paging?.has_more
  nextCursor.value = response.paging?.next_cursor ?? null
  warnings.value = Array.isArray(response.warnings) ? [...response.warnings] : []

  spaceIdResolved.value = String(response.meta?.space_id ?? spaceIdResolved.value)

  const reset = warnings.value.includes('CURSOR_RESET_ON_FILTER_CHANGE')
  const nodeMap = new Map(reset ? [] : nodes.value.map((node) => [nodeIdOf(node), node]))
  for (const node of data.nodes ?? []) nodeMap.set(nodeIdOf(node), node)
  nodes.value = [...nodeMap.values()]
  const relationMap = new Map(reset ? [] : relations.value.map((relation) => [String(relation.relation_id), relation]))
  for (const relation of data.relations ?? []) relationMap.set(String(relation.relation_id), relation)
  relations.value = [...relationMap.values()]
  pagesLoaded = reset ? 1 : pagesLoaded + 1
}

async function fetchGraph(cursor: string | null, restore?: RangePositions): Promise<void> {
  if (!spaceIdResolved.value) return
  const token = ++fetchToken
  loadingMore.value = cursor != null
  loadMoreError.value = ''
  try {
    const response = await requestGraphPage(cursor, restore?.pages)
    if (token !== fetchToken) return
    mergeGraphPage(response)
    if (restore) pagesLoaded = Math.max(1, Math.ceil(nodes.value.length / WIKI_PAGE_LIMITS.graph.default))
  } catch (err) {
    if (token !== fetchToken) return
    const message = err instanceof Error ? err.message : String(err)
    if (cursor != null) loadMoreError.value = message
    else error.value = message
  } finally {
    if (token === fetchToken) {
      loading.value = false
      loadingMore.value = false
    }
  }
  if (token !== fetchToken || error.value) return
  if (loadMoreError.value && cursor != null) return
  syncLayout(restore)
  emit('loaded', [...nodeIndex.value.keys()])
}

/** 自举 space_id：第一版 space_id 与 user_id 一一对应，目录接口的 meta 会告诉我们。 */
let spaceRequest: Promise<string> | undefined

let retryRestore: RangePositions | undefined

async function reload(restore?: RangePositions): Promise<void> {
  retryRestore = restore
  const token = ++fetchToken
  loading.value = true
  loadingMore.value = false
  error.value = ''
  resetGraphState()
  try {
    if (!spaceIdResolved.value) {
      spaceRequest ??= listWikiEntries({ limit: 1 }, group)
        .then((response) => String(response.meta?.space_id ?? ''))
        .finally(() => { spaceRequest = undefined })
      const id = await spaceRequest
      if (token !== fetchToken) return
      if (!id) throw new Error('无法读取 Wiki 空间')
      spaceIdResolved.value = id
    }
    await fetchGraph(null, restore)
  } catch (err: any) {
    if (token !== fetchToken) return
    loading.value = false
    error.value = String(err?.message ?? err)
  }
}

async function loadMore(): Promise<void> {
  if (!hasMore.value || !nextCursor.value || limitReached.value || loading.value || loadingMore.value) return
  await fetchGraph(nextCursor.value)
}

/* ── 布局驱动（唯一允许重排的三个入口都在这里）────────────────────────── */

function layoutLinkKey(): string {
  return JSON.stringify(links.value.map(({ id, source, target }) => [id, source, target]).sort((a, b) => a[0].localeCompare(b[0])))
}

function syncLayout(restore?: RangePositions): void {
  const ids = nodes.value.map(nodeIdOf)
  if (layout.value && layout.value.nodes.length) {
    layout.value.sync(ids, links.value)
  } else {
    layout.value = new ForceLayout(
      ids,
      links.value,
      forces.value,
      lowMotion.value ? { maxIterations: REDUCED_MOTION_ITERATIONS } : {},
    )
  }
  const current = layout.value
  const sameTopology = restore && ids.length === restore.positions.size &&
    ids.every((id) => restore.positions.has(id)) && layoutLinkKey() === restore.linkKey
  if (restore) {
    for (const node of current.nodes) {
      const saved = restore.positions.get(node.id)
      if (!saved) continue
      current.moveNode(node.id, saved.x, saved.y)
      current.setFixed(node.id, saved.fixed)
    }
    view.value = { ...restore.viewport }
    userAdjustedView.value = true
    if (sameTopology) current.stop()
  }

  frame.value = current.nodes.map((node) => ({ ...node }))
  maybeAutoFit()
  if (!sameTopology) startSimulation()
}

function startSimulation(): void {
  const current = layout.value
  if (!current) return
  if (appearance.value.paused) {
    current.stop()

    return
  }
  if (lowMotion.value) {
    // 低运动：一次算完并静态呈现（仍然受 300 次 / 5 秒上限约束），不做逐帧动画。
    stopLoop()
    current.runToEnd()
    frame.value = current.nodes.map((node) => ({ ...node }))

    maybeAutoFit()
    return
  }
  startLoop()
}

function startLoop(): void {
  if (rafId != null) return
  const step = () => {
    rafId = null
    const current = layout.value
    if (!current) return
    if (current.stopped) {

      return
    }
    // 每帧最多 4 次迭代：100 节点 / 300 关系上一次迭代约 0.05ms，所以一帧约 0.2ms，
    // 选择、拖拽、详情交互都不会被挡住（契约 §9.3 第 5 条）。
    const done = current.tick(4)

    frame.value = current.nodes.map((node) => ({ ...node }))
    maybeAutoFit()
    if (done === 0 || current.stopped) {

      maybeAutoFit()
      return
    }
    rafId = requestAnimationFrame(step)
  }
  rafId = requestAnimationFrame(step)
}

function stopLoop(): void {
  if (rafId != null) {
    cancelAnimationFrame(rafId)
    rafId = null
  }
}

/** 停止模拟：收敛后自然退出、暂停、页面隐藏、离开视图、组件卸载都走它。 */
function stopSimulation(): void {
  stopLoop()
  const current = layout.value
  if (current && !current.stopped) {
    current.stop()

  }
}

/* ── 视图变换（缩放 / 平移；**不**触发任何重算）────────────────────────── */

const MIN_SCALE = 0.15
const MAX_SCALE = 4

function clampScale(value: number): number {
  return Math.min(MAX_SCALE, Math.max(MIN_SCALE, value))
}

/**
 * 「恢复视图」：把当前布局重新装进画布。只改视图变换，**不**重排。
 *
 * 内边距是**不对称**的：右上角常驻设置面板，如果按整块画布居中，图会有一部分被面板压住。
 * 所以把可用矩形扣掉面板宽度再居中。窄画布下按比例收窄，避免可用宽度变成 0。
 */
const VIEW_PADDING = { left: 56, top: 56, bottom: 56, right: 45 }

function availableRect(): { x: number; y: number; w: number; h: number } {
  const right = Math.min(VIEW_PADDING.right, Math.round(size.value.w * 0.34))
  return {
    x: VIEW_PADDING.left,
    y: VIEW_PADDING.top,
    w: Math.max(80, size.value.w - VIEW_PADDING.left - right),
    h: Math.max(80, size.value.h - VIEW_PADDING.top - VIEW_PADDING.bottom),
  }
}

function viewCenter(): { x: number; y: number } {
  const rect = availableRect()
  return { x: rect.x + rect.w / 2, y: rect.y + rect.h / 2 }
}

function fitView(): void {
  const current = layout.value
  const rect = availableRect()
  if (!current || !current.nodes.length) {
    const center = viewCenter()
    view.value = { x: center.x, y: center.y, k: 1 }
    userAdjustedView.value = false
    return
  }
  const box = current.bounds()
  const width = Math.max(1, box.maxX - box.minX)
  const height = Math.max(1, box.maxY - box.minY)
  const k = clampScale(Math.min(1.6, rect.w / width, rect.h / height))
  const centerX = (box.minX + box.maxX) / 2
  const centerY = (box.minY + box.maxY) / 2
  view.value = { x: rect.x + rect.w / 2 - centerX * k, y: rect.y + rect.h / 2 - centerY * k, k }
  userAdjustedView.value = false
}

/** 自动适应只在用户没自己动过视图时发生（否则就是抢镜头）。 */
function maybeAutoFit(): void {
  if (!userAdjustedView.value) fitView()
}

function zoomBy(factor: number): void {
  const k = clampScale(view.value.k * factor)
  const center = viewCenter()
  view.value = {
    x: center.x - (center.x - view.value.x) * (k / view.value.k),
    y: center.y - (center.y - view.value.y) * (k / view.value.k),
    k,
  }
  userAdjustedView.value = true
}

/** 恢复视图 + 明确要求重新排布（按钮上写明两件事都做，避免用户以为只是回到中心）。 */
function resetAndRelayout(): void {
  const current = layout.value
  if (!current) return
  current.clearFixed()
  current.setParams(clampForceParams(forces.value))
  current.reheat()
  startSimulation()
}

function onWheel(event: WheelEvent): void {
  // 缩放**不**重排：只改 view 的 k 与偏移。
  event.preventDefault()
  hoverNodeId.value = null
  hoverLinkId.value = null
  const element = svgEl.value
  if (!element) return
  const rect = element.getBoundingClientRect()
  const factor = Math.exp(-event.deltaY * 0.0015)
  const next = clampScale(view.value.k * factor)
  const px = event.clientX - rect.left
  const py = event.clientY - rect.top
  view.value = {
    x: px - (px - view.value.x) * (next / view.value.k),
    y: py - (py - view.value.y) * (next / view.value.k),
    k: next,
  }
  userAdjustedView.value = true
}

function toLayoutPoint(clientX: number, clientY: number): { x: number; y: number } {
  const rect = svgEl.value?.getBoundingClientRect()
  const px = rect ? clientX - rect.left : clientX
  const py = rect ? clientY - rect.top : clientY
  return { x: (px - view.value.x) / view.value.k, y: (py - view.value.y) / view.value.k }
}

function beginPointer(event: PointerEvent): boolean {
  if (event.button !== 0) return false
  if (!pinchPointers.size) {
    gestureMoved = false
    touchGesture = event.pointerType === 'touch'
  }
  hoverNodeId.value = null
  hoverLinkId.value = null
  trackPointerDown(event)
  const target = event.currentTarget as Element | null
  target?.setPointerCapture?.(event.pointerId)
  return pinchPointers.size === 1
}

function onBackgroundPointerDown(event: PointerEvent): void {
  if (!beginPointer(event)) return
  panning.value = {
    pointerId: event.pointerId,
    x: event.clientX,
    y: event.clientY,
    ox: view.value.x,
    oy: view.value.y,
  }
}

function onLinkPointerDown(event: PointerEvent): void {
  if (!beginPointer(event)) return
  edgePress = { pointerId: event.pointerId, x: event.clientX, y: event.clientY }
}

function onPointerMove(event: PointerEvent): void {
  trackPointerMove(event)
  if (pinchState) return
  const drag = dragging.value
  const pan = panning.value
  const gesture = drag ?? pan ?? edgePress
  if (!gesture || gesture.pointerId !== event.pointerId) return
  const dx = event.clientX - gesture.x
  const dy = event.clientY - gesture.y
  if (!gestureMoved && Math.hypot(dx, dy) < 5) return
  gestureMoved = true
  userAdjustedView.value = true
  if (drag) {
    const point = toLayoutPoint(event.clientX, event.clientY)
    layout.value?.moveNode(drag.id, point.x - drag.dx, point.y - drag.dy)
    frame.value = layout.value ? layout.value.nodes.map((node) => ({ ...node })) : []
  } else if (pan) {
    view.value = { ...view.value, x: pan.ox + dx, y: pan.oy + dy }
  }
}

function onPointerUp(event: PointerEvent): void {
  trackPointerUp(event)
  const drag = dragging.value
  if (drag?.pointerId === event.pointerId) {
    if (gestureMoved) layout.value?.setFixed(drag.id, true)
    dragging.value = null
  }
  if (panning.value?.pointerId === event.pointerId) panning.value = null
  if (edgePress?.pointerId === event.pointerId) edgePress = null
}

function onNodePointerDown(id: string, event: PointerEvent): void {
  event.stopPropagation()
  if (!beginPointer(event)) return
  const point = toLayoutPoint(event.clientX, event.clientY)
  const position = layout.value?.nodeById(id)
  dragging.value = {
    id,
    pointerId: event.pointerId,
    x: event.clientX,
    y: event.clientY,
    dx: position ? point.x - position.x : 0,
    dy: position ? point.y - position.y : 0,
  }
}

/* ── 悬停 / 边点击 / 双击 / 键盘遍历 / 双指缩放 ──────────────────────────────
   悬停与键盘遍历在当前已加载的图数据上计算。 */

/** tooltip 跟随鼠标；坐标相对画布容器。 */
function updateHoverPoint(event: PointerEvent | MouseEvent): void {
  const rect = svgEl.value?.getBoundingClientRect()
  if (!rect) return
  hoverPoint.value = { x: event.clientX - rect.left, y: event.clientY - rect.top }
}

function onNodePointerEnter(id: string, event: PointerEvent): void {
  // 拖拽或平移过程中不切换悬停：否则划一圈会把焦点抖得到处都是，
  // 而且拖拽时节点在动，tooltip 追着一个移动目标没有意义。
  if (event.pointerType === 'touch' || pinchPointers.size > 0) return
  hoverNodeId.value = id
  updateHoverPoint(event)
}

function onNodePointerLeave(id: string): void {
  if (hoverNodeId.value === id) hoverNodeId.value = null
}

function onLinkPointerEnter(id: string): void {
  if (pinchPointers.size > 0) return
  hoverLinkId.value = id
}

function onLinkPointerLeave(id: string): void {
  if (hoverLinkId.value === id) hoverLinkId.value = null
}

/** 双击节点 = 按「打开详情」（**不**改变当前视野与选中状态）。 */
function onNodeDoubleClick(id: string): void {
  if (gestureMoved || touchGesture) return
  const data = nodeAt(id)
  if (!data || !isEntryNode(data)) return
  emit('open-entry', String(data.entry?.entry_id ?? id))
}

/** 选中连线后由工作台显示关系及其依据。 */
function onLinkClick(id: string): void {
  if (gestureMoved) return
  const relation = getRelation(id)
  if (!relation) return
  userAdjustedView.value = true
  emit('pick-relation', relation)
}

function hideHover(): void {
  hoverNodeId.value = null
  hoverLinkId.value = null
}

function clearHover(): void {
  hideHover()
  legendLock.value = null
}

/** tooltip 内容：标题 + 种类/类型 + **三套状态全量**（不合并、未知取值照实说）+ 连接数口径。 */
const hoverCard = computed(() => {
  const id = hoverNodeId.value
  if (!id) return null
  const data = nodeAt(id)
  if (!data) return null
  return {
    title: nodeTitle(data),
    typeLabel: nodeTypeLabel(data),
    icon: nodeIcon(data),
    marks: nodeMarks(data),
  }
})

/** tooltip 定位：贴鼠标右下 14px，并夹在画布内，避免贴边时被裁掉。 */
const hoverCardStyle = computed(() => {
  const width = Math.min(300, size.value.w - 16)
  const point = hoverPoint.value
  const left = Math.min(Math.max(8, point.x + 14), Math.max(8, size.value.w - width - 8))
  const top = Math.min(Math.max(8, point.y + 14), Math.max(8, size.value.h - 150))
  return { left: `${left}px`, top: `${top}px`, width: `${width}px` }
})

/** 视图中心对应的**布局坐标**：方向键在"还没有锚点"时从最靠近视野中心的节点开始走。 */
function nearestToViewCenter(): string | null {
  const center = viewCenter()
  const target = { x: (center.x - view.value.x) / view.value.k, y: (center.y - view.value.y) / view.value.k }
  let best: string | null = null
  let bestDistance = Infinity
  for (const node of frame.value) {
    const distance = Math.hypot(node.x - target.x, node.y - target.y)
    if (distance < bestDistance) {
      bestDistance = distance
      best = node.id
    }
  }
  return best
}

/**
 * 方向键遍历：在锚点节点**该方向的锥形范围**里选最对齐的一个（其次选最近的）。
 *
 * WHY 用锥形而不是"最近的节点"：图上节点是散开的，单纯取最近会让"按右方向键却跳到左上方"。
 * 锥形（投影 > 0.2，约 ±78°）保证方向与按键一致；找不到就不动，绝不硬跳一个反向节点。
 */
function nearestInDirection(anchorId: string | null, dx: number, dy: number): string | null {
  const positions = positionById.value
  const anchor = (anchorId ? positions.get(anchorId) : null) ?? null
  const from = anchor ?? (() => {
    const id = nearestToViewCenter()
    return id ? positions.get(id) ?? null : null
  })()
  if (!from) return null
  const pool = frame.value.filter((node) => node.id !== anchorId)
  let best: string | null = null
  let bestScore = -Infinity
  for (const point of pool) {
    const vx = point.x - from.x
    const vy = point.y - from.y
    const distance = Math.hypot(vx, vy)
    if (distance < 1e-6) continue
    const projection = (vx * dx + vy * dy) / distance
    if (projection <= 0.2) continue
    // 更对齐优先；同样对齐时更近的优先（分母上的距离项把"近"变成加分）
    const score = projection + 1 / (1 + distance / 200)
    if (score > bestScore) {
      bestScore = score
      best = point.id
    }
  }
  return best
}

const DIRECTION_KEYS: Record<string, [number, number]> = {
  ArrowRight: [1, 0],
  ArrowLeft: [-1, 0],
  ArrowDown: [0, 1],
  ArrowUp: [0, -1],
}

/** 图上键盘操作（规范 §3 的键盘表）；在 SVG 上监听，不干扰图外表单。 */
function onGraphKeydown(event: KeyboardEvent): void {
  if (event.isComposing || event.metaKey || event.ctrlKey || event.altKey) return
  const direction = DIRECTION_KEYS[event.key]
  if (direction) {
    event.preventDefault()
    const anchor = focusedNodeId.value ?? selectedEntryId.value
    const next = anchor ? nearestInDirection(anchor, direction[0], direction[1]) : nearestToViewCenter()
    if (next) {
      hoverNodeId.value = null
      focusNode(next)
      panNodeIntoView(next)
    }
    return
  }
  if (event.key === 'Escape') {
    event.stopPropagation()
    event.preventDefault()
    if (closeGraphToolPanel()) return
    clearHover()
    emit('dismiss')
    return
  }
  if (event.key === '/') {
    event.preventDefault()
    emit('focus-search')
    return
  }
  if (event.key === '+' || event.key === '=') {
    event.preventDefault()
    zoomBy(1.25)
    return
  }
  if (event.key === '-' || event.key === '_') {
    event.preventDefault()
    zoomBy(0.8)
    return
  }
  if (event.key === '0') {
    event.preventDefault()
    fitView()
    return
  }
  if (event.key === 'p' || event.key === 'P') {
    event.preventDefault()
    appearance.value = { ...appearance.value, paused: !appearance.value.paused }
  }
}

/* ── 双指缩放（触屏）────────────────────────────────────────────────────────
   单指在节点上仍是拖拽节点、在背景仍是平移；两指进入捏合，并**立即取消**单指动作，
   否则捏合过程中节点会被第一根手指拖着跑。所有指针在 up/cancel 时从表里移除。 */

const pinchPointers = new Map<number, { x: number; y: number }>()
let pinchState: { distance: number; layoutX: number; layoutY: number; k: number } | null = null

function pinchGeometry() {
  const [a, b] = pinchPointers.values()
  if (!a || !b) return null
  return { distance: Math.hypot(a.x - b.x, a.y - b.y), x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }
}

function beginPinch(): void {
  gestureMoved = true
  dragging.value = null
  panning.value = null
  edgePress = null
  const geometry = pinchGeometry()
  if (!geometry || geometry.distance < 1) return
  const center = toLayoutPoint(geometry.x, geometry.y)
  pinchState = { distance: geometry.distance, k: view.value.k, layoutX: center.x, layoutY: center.y }
}

function updatePinch(): void {
  if (!pinchState) return
  const geometry = pinchGeometry()
  const rect = svgEl.value?.getBoundingClientRect()
  if (!geometry || !rect) return
  const next = clampScale(pinchState.k * geometry.distance / pinchState.distance)
  view.value = {
    x: geometry.x - rect.left - pinchState.layoutX * next,
    y: geometry.y - rect.top - pinchState.layoutY * next,
    k: next,
  }
  userAdjustedView.value = true
}

function trackPointerDown(event: PointerEvent): void {
  pinchPointers.set(event.pointerId, { x: event.clientX, y: event.clientY })
  if (pinchPointers.size === 2) beginPinch()
}

function trackPointerMove(event: PointerEvent): void {
  if (!pinchPointers.has(event.pointerId)) return
  pinchPointers.set(event.pointerId, { x: event.clientX, y: event.clientY })
  updatePinch()
}

function trackPointerUp(event: PointerEvent): void {
  pinchPointers.delete(event.pointerId)
  if (pinchPointers.size < 2) pinchState = null
}

function setNodeEl(id: string, element: unknown): void {
  if (element instanceof SVGElement) nodeEls.set(id, element as SVGGElement)
  else nodeEls.delete(id)
}

const tabNodeId = computed(() => {
  const current = focusedNodeId.value ?? selectedEntryId.value
  if (current && positionById.value.has(current)) return current
  return nearestToViewCenter()
})

function focusNode(id?: string | null): void {
  const target = (id ? nodeEls.get(id) : undefined) ?? svgEl.value
  target?.focus({ preventScroll: true })
}

function onNodeFocus(id: string): void {
  focusedNodeId.value = id
  keyboardInGraph.value = true
}

function onFocusOut(event: FocusEvent): void {
  if (!(event.relatedTarget instanceof Node) || !svgEl.value?.contains(event.relatedTarget)) keyboardInGraph.value = false
}

function selectById(id: string): void {
  const node = nodeAt(id)
  if (!node) return
  userAdjustedView.value = true
  legendLock.value = null
  emit('pick-node', node)
}

function onNodeClick(id: string, event: MouseEvent): void {
  if (!gestureMoved || event.detail === 0) selectById(id)
}

function toggleGraphTool(tool: 'settings' | 'legend'): void {
  const state = tool === 'settings' ? settingsOpen : legendOpen
  const other = tool === 'settings' ? legendOpen : settingsOpen
  state.value = !state.value
  other.value = false
}

function closeGraphToolPanel(): boolean {
  const toggle = settingsOpen.value ? settingsToggle : legendOpen.value ? legendToggle : null
  if (!toggle) return false
  settingsOpen.value = false
  legendOpen.value = false
  toggle.value?.focus()
  return true
}

function onToolEscape(event: KeyboardEvent): void {
  if (!closeGraphToolPanel()) return
  event.preventDefault()
  event.stopPropagation()
}

function onOutsidePointerDown(event: PointerEvent): void {
  if (event.target instanceof Node && !toolPanel.value?.contains(event.target) && !legendPanel.value?.contains(event.target)) {
    settingsOpen.value = false
    legendOpen.value = false
  }
}

/* ── 关系文案（类型 / 方向 / 依据）────────────────────────────────────── */

function relationLabel(relation: WikiGraphRelation): string {
  // 服务端 `label` 对未支持类型给的是"未支持关系类型"——**不要**改写成最近的已知类型。
  return String(relation.label || relation.relation_type || '（无类型字段）')
}

/* ── 生命周期与监听 ───────────────────────────────────────────────────────── */

function onVisibilityChange(): void {
  if (document.hidden) {
    // 页面隐藏 → 立即停止模拟（契约 §9.3 第 1 条）。
    stopSimulation()

  }
}

function onMotionChange(event: MediaQueryListEvent | MediaQueryList): void {
  systemReducedMotion.value = event.matches
}

function measure(): void {
  const element = canvas.value
  if (!element) return
  const rect = element.getBoundingClientRect()
  if (!(rect.width > 40 && rect.height > 40)) return
  const next = { w: Math.round(rect.width), h: Math.round(rect.height) }
  const changed = next.w !== size.value.w || next.h !== size.value.h
  size.value = next
  if (changed) maybeAutoFit()
}

onMounted(async () => {
  measure()
  updateLabelFont()
  document.fonts?.addEventListener('loadingdone', updateLabelFont)
  document.addEventListener('pointerdown', onOutsidePointerDown)
  resizeObserver = new ResizeObserver(() => measure())
  if (canvas.value) resizeObserver.observe(canvas.value)

  motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
  onMotionChange(motionQuery)
  motionQuery.addEventListener?.('change', onMotionChange)

  document.addEventListener('visibilitychange', onVisibilityChange)
  await reload()
})

onDeactivated(stopSimulation)
onBeforeUnmount(() => {
  document.fonts?.removeEventListener('loadingdone', updateLabelFont)
  stopSimulation()
  resizeObserver?.disconnect()
  resizeObserver = null
  motionQuery?.removeEventListener?.('change', onMotionChange)
  document.removeEventListener('visibilitychange', onVisibilityChange)
  document.removeEventListener('pointerdown', onOutsidePointerDown)
  ++fetchToken
  if (debounceTimer != null) window.clearTimeout(debounceTimer)
})

/** 父组件换了空间 id → 重新取数。 */
watch(
  () => props.spaceId,
  (next) => {
    if (next === spaceIdResolved.value) return
    spaceIdResolved.value = next
    void reload()
  },
)

function rangeKey(): string {
  return JSON.stringify([spaceIdResolved.value, filters.value.layer, otherFiltersKey.value])
}

// Returning from a neighborhood fetches fresh pages. Only geometry survives the view change.
watch(
  [() => filters.value.layer, () => props.neighborhood],
  ([layer, neighborhood], [previousLayer, previousNeighborhood]) => {
    if (debounceTimer != null) window.clearTimeout(debounceTimer)
    debounceTimer = null
    let restore: RangePositions | undefined
    if (layer !== previousLayer) {
      rangePositions = undefined
    } else if (neighborhood && !previousNeighborhood && pagesLoaded > 0) {
      rangePositions = {
        key: rangeKey(),
        pages: pagesLoaded,
        viewport: { ...view.value },
        positions: new Map(frame.value.map((node) => [node.id, node])),
        linkKey: layoutLinkKey(),
      }
    } else if (!neighborhood && previousNeighborhood) {
      if (rangePositions?.key === rangeKey()) restore = rangePositions
      rangePositions = undefined
    }
    void reload(restore)
  },
)

/**
 * 其它筛选变化 → 同样是一次新集合；关键词与分类做 320ms 去抖，避免每次按键都打服务端。
 *
 * ⚠ 依赖必须按**值**比较。筛选状态现在是**整体替换**模型对象（见 WikiGraphSettings 的
 * `patchFilters`：`filters.value = { ...filters.value, q }`），任何一项变化都会让这个
 * watcher 重新求值；而 `() => [a, b, c]` 这种数组 getter 每次都返回**新数组**，
 * `watch` 按引用比较就会一律判定"变了"，结果是换图层时上面的 watch 立刻取一次数、
 * 这里 320ms 后再取一次（同一份筛选打两次请求）。用 computed 字符串指纹把它变成
 * 按值比较：只有这四项真的变了才去抖取数。
 */
const otherFiltersKey = computed(() =>
  JSON.stringify([filters.value.type, filters.value.status, filters.value.category, filters.value.q]),
)

watch(otherFiltersKey, () => {
  if (debounceTimer != null) window.clearTimeout(debounceTimer)
  debounceTimer = window.setTimeout(() => {
    debounceTimer = null
    void reload()
  }, 320)
})

/** 力度变化 → 布局参数变了，这是契约允许重排的三种情形之一。 */
watch(
  () => ({ ...forces.value }),
  (next) => {
    const current = layout.value
    if (!current) return
    current.setParams(clampForceParams(next))
    current.reheat()
    startSimulation()
  },
  { deep: true },
)

/** 低运动开关：从"逐帧"切到"一次算完"，或反过来。 */
watch(lowMotion, (enabled) => {
  const current = layout.value
  if (!current) return
  stopSimulation()
  if (enabled) {
    current.runToEnd()
    frame.value = current.nodes.map((node) => ({ ...node }))

    maybeAutoFit()
  } else if (!appearance.value.paused) {
    startSimulation()
  }
})

/** 暂停 / 恢复。恢复 = 用户明确要求继续，所以允许续算（不是回到初值重排）。 */
watch(
  () => appearance.value.paused,
  (paused) => {
    const current = layout.value
    if (!current) return
    if (paused) {
      stopSimulation()

    } else {
      current.reheat()
      startSimulation()
    }
  },
)

function centerSelected() {
  const node = frame.value.find(item => item.id === selectedEntryId.value)
  if (!node) return
  const center = viewCenter()
  view.value = { x: center.x-node.x*view.value.k, y: center.y-node.y*view.value.k, k:view.value.k }
  userAdjustedView.value = true
}
function panNodeIntoView(id: string, rightInset = 0, bottomInset = 0): void {
  const node = positionById.value.get(id)
  if (!node) return
  const { x, y, k } = view.value
  const padding = screenRadius(node) + 10
  const px = node.x * k + x
  const py = node.y * k + y
  const maxX = Math.max(padding, size.value.w - rightInset - padding)
  const maxY = Math.max(padding, size.value.h - bottomInset - padding - LABEL_HEIGHT)
  const dx = Math.max(padding, Math.min(maxX, px)) - px
  const dy = Math.max(padding, Math.min(maxY, py)) - py
  if (dx || dy) view.value = { x: x + dx, y: y + dy, k }
  userAdjustedView.value = true
}

function ensureSelectedVisible(rightInset = 0, bottomInset = 0): void {
  // ResizeObserver runs after Vue updates the grid. Measure synchronously for callers after nextTick.
  measure()
  const id = selectedEntryId.value
  if (id) panNodeIntoView(id, rightInset, bottomInset)
}

defineExpose({
  getNode: nodeAt,
  getRelation,
  getRelations,
  getLoadedInfo: () => loaded.value,
  ensureSelectedVisible,
  focusNode,
  closeToolPanel: closeGraphToolPanel,
  getViewport: () => ({ ...view.value }),
  restoreViewport(position: { x: number; y: number; k: number }) {
    if (![position.x, position.y, position.k].every(Number.isFinite)) return
    view.value = { x: position.x, y: position.y, k: clampScale(position.k) }
    userAdjustedView.value = true
  },
  centerSelected,
  /** 供页面在"从详情回到图"时显式恢复视图（只改视图，不重排） */
  fitView,
  relayout: resetAndRelayout,
  selectedEntryId,
})
</script>

<template>
  <div class="wg-shell" @keydown.esc="onToolEscape">
    <!-- ── 图区：右上角是紧凑的可折叠设置面板 ─────────────────────────────── -->
    <div ref="canvas" class="wg-canvas" :style="{ height: props.height }">
      <svg
        ref="svgEl"
        class="wg-svg"
        :viewBox="`0 0 ${size.w} ${size.h}`"
        :width="size.w"
        :height="size.h"
        role="group"
        :tabindex="tabNodeId ? -1 : 0"
        aria-label="当前授权范围图。使用方向键浏览节点，按 Enter 打开详情。"
        @wheel="onWheel"
        @pointerdown="onBackgroundPointerDown"
        @pointermove="onPointerMove"
        @pointerup="onPointerUp"
        @pointercancel="onPointerUp"
        @mouseleave="hideHover"
        @keydown="onGraphKeydown"
        @focusout="onFocusOut"
      >
        <defs>
          <marker
            id="wg-arrow"
            viewBox="0 0 10 10"
            refX="9"
            refY="5"
            markerUnits="userSpaceOnUse"
            :marker-width="6 / view.k"
            :marker-height="6 / view.k"
            orient="auto-start-reverse"
          >
            <path d="M 0 0 L 10 5 L 0 10 z" fill="#334155" />
          </marker>
        </defs>

        <g :transform="`translate(${view.x},${view.y}) scale(${view.k})`">
          <!-- 细线：只画**已保存且允许访问**的关系；未支持的类型用虚线 -->
          <line
            v-for="link in renderLinks"
            :key="link.id"
            class="wg-link"
            :class="{ 'wg-link-hovered': link.hovered }"
            :x1="link.x1"
            :y1="link.y1"
            :x2="link.x2"
            :y2="link.y2"
            vector-effect="non-scaling-stroke"
            :stroke="link.unsupported ? '#b45309' : '#64748b'"
            :stroke-dasharray="link.unsupported ? '3 3' : undefined"
            :stroke-width="link.emphasized ? 1.8 : 1"
            :opacity="link.dim ? Math.min(appearance.linkOpacity, 0.08) : link.emphasized ? Math.max(appearance.linkOpacity, 0.62) : appearance.linkOpacity"
            pointer-events="none"
            :marker-end="link.arrow ? 'url(#wg-arrow)' : undefined"
          />
          <!-- 透明热区：细线本身只有 1px，直接挂在 <line> 上几乎点不中。
               热区宽度用 1/k 保持**屏幕恒定**的 12px，缩到很小也点得中。 -->
          <line
            v-for="link in renderLinks"
            :key="`hit-${link.id}`"
            class="wg-link-hit"
            :data-relation-id="link.id"
            :x1="link.x1"
            :y1="link.y1"
            :x2="link.x2"
            :y2="link.y2"
            :stroke-width="12 / view.k"
            @pointerdown.stop="onLinkPointerDown"
            @pointerenter="onLinkPointerEnter(link.id)"
            @pointerleave="onLinkPointerLeave(link.id)"
            @click.stop="onLinkClick(link.id)"
          >
            <title>{{ link.aria }}</title>
          </line>
          <!-- 选中的关系在两端之间显示名称。 -->
          <text
            v-for="link in renderLinks.filter((l) => l.label)"
            :key="`label-${link.id}`"
            class="wg-link-label"
            :x="(link.x1 + link.x2) / 2"
            :y="(link.y1 + link.y2) / 2"
            :font-size="LABEL_FONT_SIZE / view.k"
            text-anchor="middle"
            :opacity="link.dim ? 0.25 : 1"
          >
            {{ link.label }}
          </text>

          <line
            v-for="node in renderNodes.filter((item) => item.label?.callout)"
            :key="`callout-${node.id}`"
            class="wg-label-leader"
            :x1="node.x"
            :y1="node.y"
            :x2="node.label!.x"
            :y2="node.label!.y - LABEL_FONT_SIZE / view.k / 2"
            vector-effect="non-scaling-stroke"
            aria-hidden="true"
          />

          <!-- 节点：圆点 + 标题；孤立节点（连接数 0）同样可点、可聚焦 -->
          <g
            v-for="node in renderNodes"
            :key="node.id"
            :ref="(element) => setNodeEl(node.id, element)"
            :data-node-id="node.id"
            class="wg-node"
            :class="{
              'wg-node-dim': node.dim,
              'wg-node-selected': node.selected,
              'wg-node-neighbor': node.neighbor,
              'wg-node-focused': node.focused,
            }"
            :tabindex="tabNodeId === node.id ? 0 : -1"
            role="button"
            :aria-label="node.aria"
            :aria-pressed="node.selected"
            @focus="onNodeFocus(node.id)"
            @pointerdown="onNodePointerDown(node.id, $event)"
            @pointerenter="onNodePointerEnter(node.id, $event)"
            @pointerleave="onNodePointerLeave(node.id)"
            @dblclick.stop="onNodeDoubleClick(node.id)"
            @keydown.enter.prevent="selectById(node.id)"
            @keydown.space.prevent="selectById(node.id)"
            @click="onNodeClick(node.id, $event)"
          >
            <!-- 点击热区以屏幕像素计，缩放时仍能命中。 -->
            <circle class="wg-hit" :cx="node.x" :cy="node.y" :r="Math.max(node.radius, 14 / view.k)" />
            <!-- 焦点环：选中 2px 主色、邻域 1.5px、悬停 1px。
                 三态都用**线宽 + 半径**区分，不只靠颜色（契约 §9.2）。 -->
            <circle
              v-if="node.selected || node.neighbor || node.hovered"
              class="wg-ring"
              :class="{
                'wg-ring-selected': node.selected,
                'wg-ring-hovered': node.hovered && !node.selected,
                'wg-ring-neighbor': node.neighbor && !node.selected && !node.hovered,
              }"
              :cx="node.x"
              :cy="node.y"
              :r="node.radius + (node.selected ? 4 : node.hovered ? 3.2 : 2.4) / view.k"
              vector-effect="non-scaling-stroke"
            />
            <circle
              class="wg-dot"
              :cx="node.x"
              :cy="node.y"
              :r="node.radius"
              :fill="node.fill"
              :stroke="node.stroke"
              :stroke-dasharray="node.kind === 'evidence_ref' ? '3 2' : node.kind === 'run' ? '1 2' : undefined"
              stroke-width="1"
              vector-effect="non-scaling-stroke"
            />
            <g
              class="wg-type-icon"
              :transform="`translate(${node.x},${node.y}) scale(${Math.min(node.markScale * 0.65, node.radius / 18)})`"
              aria-hidden="true"
            >
              <circle v-if="colors.enabled" r="13" />
              <path :d="iconPath(node.icon)" transform="translate(-12,-12)" />
            </g>
            <text
              v-if="node.label"
              class="wg-label"
              :class="{ 'wg-label-emphasized': node.label.emphasized }"
              :x="node.label.x"
              :y="node.label.y"
              text-anchor="middle"
              :font-size="LABEL_FONT_SIZE / view.k"
              :stroke-width="3 / view.k"
            >
              {{ node.label.text }}
            </text>
            <g
              v-for="mark in node.marks"
              :key="mark.icon"
              class="wg-mark"
              :class="`tone-${mark.tone}`"
              :transform="`translate(${node.x + node.radius * 0.76 + 3 * node.markScale}, ${node.y - node.radius * 0.76 - 3 * node.markScale}) scale(${0.56 * node.markScale}) translate(-12,-12)`"
              aria-hidden="true"
            >
              <title>{{ mark.text }}</title>
              <path class="wg-mark-halo" :d="iconPath(mark.icon)" />
              <path :d="iconPath(mark.icon)" />
            </g>
          </g>
        </g>
      </svg>

      <!-- 右上角：紧凑的可折叠设置面板（四组） -->
      <div ref="toolPanel" class="wg-settings">
        <div class="wg-tool-toggles">
          <button ref="legendToggle" type="button" class="wg-vbtn" :aria-expanded="legendOpen" @click="toggleGraphTool('legend')">
            图例
          </button>
          <button ref="settingsToggle" type="button" class="wg-vbtn" :aria-expanded="settingsOpen" @click="toggleGraphTool('settings')">
            设置
          </button>
        </div>
        <div v-show="settingsOpen" class="wg-settings-content">
        <WikiGraphSettings
          v-model:filters="filters"
          v-model:colors="colors"
          v-model:appearance="appearance"
          v-model:forces="forces"
          :limit-reached="!!limitReached"
          :busy="loading || loadingMore"
          :legend="legend"
          :legend-note="legendNote"
          :system-reduced-motion="systemReducedMotion"
          @relayout="resetAndRelayout"
          @toggle-pause="appearance = { ...appearance, paused: !appearance.paused }"
          @reset-colors="colors = { ...DEFAULT_COLOR_STATE }"
        /></div>
      </div>

      <!-- 悬停提示：标题 / 种类或类型 / **三套状态全量** / 连接数口径。
           全部本地计算：不发请求、不触发重排（规范 §6）。 -->
      <div
        v-if="hoverCard"
        class="wg-tip"
        :style="hoverCardStyle"
        data-testid="wiki-graph-tooltip"
        role="tooltip"
      >
        <p class="wg-tip-title">{{ hoverCard.title }}</p>
        <p class="wg-tip-kind"><WikiIcon :name="hoverCard.icon" :size="14" /> {{ hoverCard.typeLabel }}</p>
        <ul v-if="hoverCard.marks.length" class="wg-tip-marks">
          <li v-for="mark in hoverCard.marks" :key="mark.icon" :class="`tone-${mark.tone}`">
            <WikiIcon :name="mark.icon" :size="14" />
            <span>{{ mark.text }}</span>
          </li>
        </ul>
      </div>

      <!-- 图外（键盘可达）的视图控制：图标 + `aria-label`，不拖拽也能操作 -->
      <div class="wg-viewbar" role="group" aria-label="视图控制">
        <button
          type="button"
          class="wg-vbtn"
          :title="`${iconLabel('zoom-in')}（+）`"
          :aria-label="`${iconLabel('zoom-in')}（+）`"
          @click="zoomBy(1.25)"
        >
          <WikiIcon name="zoom-in" :size="16" />
        </button>
        <button
          type="button"
          class="wg-vbtn"
          :title="`${iconLabel('zoom-out')}（-）`"
          :aria-label="`${iconLabel('zoom-out')}（-）`"
          @click="zoomBy(0.8)"
        >
          <WikiIcon name="zoom-out" :size="16" />
        </button>
        <button
          type="button"
          class="wg-vbtn"
          :title="`${iconLabel('fit')}（0）`"
          :aria-label="`${iconLabel('fit')}（0）`"
          @click="fitView()"
        >
          <WikiIcon name="fit" :size="16" />
        </button>
      </div>

      <!-- 空态 / 加载 / 出错：三种情况分开说，绝不用"没有数据"盖住失败 -->
      <div v-if="loading" class="wg-overlay">正在加载当前授权范围图…</div>
      <div v-else-if="error" class="wg-overlay wg-overlay-error" role="alert">
        <p class="wg-overlay-title">图谱加载失败</p>
        <p class="wg-overlay-note">{{ error }}</p>
        <button type="button" class="wg-vbtn" @click="reload(retryRestore)">重新加载</button>
      </div>
      <div v-else-if="!nodes.length" class="wg-overlay">
        <p class="wg-overlay-title">当前范围内没有可显示的节点</p>
        <p class="wg-overlay-note">可以切换图层或调整筛选后再试。</p>
      </div>

      <div v-if="!loading && !error" class="wg-range-strip">
        <p v-if="limitReached" class="wg-range-note">已达图谱显示上限，可缩小筛选范围</p>
        <p v-else-if="truncatedReason" class="wg-range-note">部分关系已截断</p>
        <p v-if="warnings.includes('AUTHORIZATION_FILTERED')" class="wg-range-note">部分对象受访问权限限制</p>
        <p v-if="loadMoreError" class="wg-range-note" role="alert">加载下一批失败</p>
        <button v-if="hasMore && !limitReached" type="button" class="wg-vbtn" :disabled="loadingMore" @click="loadMore()">
          {{ loadingMore ? '加载中…' : loadMoreError ? '重试' : '加载更多' }}
        </button>
      </div>
    </div>

    <div v-show="legendOpen" ref="legendPanel" class="wg-panels">

      <section class="wg-card" aria-labelledby="wg-scope-title">
        <h3 id="wg-scope-title" class="wg-card-title">图例</h3>

        <div class="wg-legend" data-testid="wiki-graph-legend">
          <section v-if="legendTypes.length" class="wg-legend-block">
            <p class="wg-legend-label">节点类型</p>
            <ul class="wg-legend-items">
              <li v-for="item in legendTypes" :key="item.text">
                <WikiIcon :name="item.icon" :size="16" />
                <span class="wg-legend-text">{{ item.text }}</span>
                <span class="wg-legend-count">{{ item.count }}</span>
              </li>
            </ul>
          </section>
          <section v-if="legendMarks.length" class="wg-legend-block">
            <p class="wg-legend-label">异常标记</p>
            <ul v-if="legendMarks.length" class="wg-legend-items">
              <li :key="item.icon" v-for="item in legendMarks" :class="`tone-${item.tone}`">
                <button
                  type="button"
                  class="wg-legend-btn"
                  :class="{ 'is-locked': legendLock === item.icon }"
                  :aria-pressed="legendLock === item.icon"
                  :title="`只看带「${item.text}」标记的节点`"
                  :data-testid="`wiki-legend-${item.icon}`"
                  @click="toggleLegendLock(item.icon)"
                >
                  <WikiIcon :name="item.icon" :size="16" />
                  <span class="wg-legend-text">{{ item.text }}</span>
                  <span class="wg-legend-count">{{ item.count }}</span>
                </button>
              </li>
            </ul>
          </section>

          <section v-if="legendLines.length || legendKinds.length" class="wg-legend-block">
            <p class="wg-legend-label">线型与方向</p>
            <ul class="wg-legend-items">
              <li v-for="kind in legendKinds" :key="kind">
                <span class="wg-legend-dot" :class="`is-${kind}`" aria-hidden="true"></span>
                <span class="wg-legend-text">{{ nodeKindLabel(kind) }}节点</span>
              </li>
              <li v-for="line in legendLines" :key="line.key">
                <span class="wg-legend-line" :class="`is-${line.key}`" aria-hidden="true"></span>
                <span class="wg-legend-text">{{ line.label }}</span>
              </li>
            </ul>
          </section>

          <section v-if="colors.enabled && legend.length" class="wg-legend-block">
            <p class="wg-legend-label">{{ colors.by === 'type' ? '类型颜色' : '分类颜色' }}</p>
            <ul class="wg-legend-items">
              <li v-for="item in legend" :key="item.key">
                <span class="wg-legend-dot" :style="{ background: item.color }" aria-hidden="true"></span>
                <span class="wg-legend-text">{{ item.label }}</span>
              </li>
            </ul>
          </section>
        </div>
        <p v-if="legendTypes.length" class="wg-card-note">统计范围为已加载的图。圆点大小表示已加载连接数，位置用于排布。</p>
        <p v-else class="wg-card-note">当前图暂无可用图例。</p>
      </section>
    </div>
  </div>
</template>

<style scoped>
/* ⚠ 两条本仓库踩过的坑，这里都规避了：
   1. 类名全部 `wg-` 前缀（`wg-shell` / `wg-canvas` / `wg-dot` …）。Tailwind 工具类
      里没有 `wg-` 开头的，所以不会重演 `.collapse`（visibility:collapse）、
      `.table-caption`（display:table-caption）那类"工具类接管未声明属性"的事故。
   2. 不用 `.static` / `.collapse` / `.table-*` 这类与工具类同名的词。 */

.wg-shell {
  display: flex;
  flex-direction: column;
  gap: 14px;
  width: 100%;
  background: var(--color-void);
  color: var(--color-text);
}

.wg-canvas {
  position: relative;
  width: 100%;
  background: #ffffff;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  overflow: hidden;
  /* 设置面板的宽度只在这里写一次：面板自己的 width 用 var() 读它，
     空态覆盖层的右侧留白也用它 —— 两处同一个数才不会互相追着改。 */
  --wg-settings-width: 300px;
}

.wg-svg {
  display: block;
  width: 100%;
  height: 100%;
  cursor: grab;
  touch-action: none;
  background: #ffffff;
}

.wg-svg:active {
  cursor: grabbing;
}

.wg-link {
  stroke-linecap: round;
}
/* 连线上的关系类型文字：压小、灰、不挡线。 */
.wg-link-label {
  fill: #64748b;
  pointer-events: none;
  user-select: none;
}

.wg-node {
  cursor: pointer;
}

.wg-node:focus-visible {
  outline: none;
}

.wg-node:focus-visible .wg-dot {
  stroke: var(--color-accent);
  stroke-width: 2.5;
}

.wg-dot {
  transition: fill 0.15s ease, stroke 0.15s ease;
}

.wg-node-dim {
  opacity: 0.38;
}

.wg-node-selected .wg-dot {
  stroke: var(--color-accent);
  stroke-width: 2.5;
}

.wg-node-neighbor .wg-dot {
  stroke: #1e293b;
  stroke-width: 1.6;
}

.wg-hit {
  fill: transparent;
  pointer-events: all;
}

.wg-label {
  fill: var(--color-body);
  paint-order: stroke;
  stroke: #ffffff;
  stroke-linejoin: round;
  pointer-events: none;
  user-select: none;
  font-weight: 500;
}

.wg-label-emphasized {
  fill: var(--color-text);
  font-weight: 600;
}

.wg-label-leader {
  pointer-events: none;
  stroke: var(--color-accent);
  stroke-width: 1;
  stroke-opacity: 0.6;
}

/* ── 状态图标（自研图标，形状承载语义）─────────────────────────────────────
   `stroke: currentColor` 由 `.tone-*` 决定；白色 halo 描边保证落在深色圆点边缘
   或浅色背景上都看得清。图标不可交互（pointer-events: none），免得挡住节点点击。 */
.wg-mark {
  pointer-events: none;
  user-select: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.6;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.wg-mark .wg-mark-halo {
  stroke: #ffffff;
  stroke-width: 3.6;
}
.wg-mark.tone-ok {
  color: var(--color-ok);
}
.wg-mark.tone-info {
  color: var(--color-info);
}
.wg-mark.tone-warn {
  color: var(--color-warn);
}
.wg-mark.tone-danger {
  color: var(--color-danger);
}
.wg-mark.tone-muted {
  color: var(--color-muted);
}

/* ── 焦点环：选中 2px 主色、悬停 1.6px、邻域 1px 中性。
   三态用**线宽 + 半径**区分，不只靠颜色（契约 §9.2）。 */
.wg-ring {
  fill: none;
}
.wg-ring-selected {
  stroke: var(--color-accent);
  stroke-width: 2;
}
.wg-ring-hovered {
  stroke: var(--color-accent);
  stroke-width: 1.6;
  stroke-dasharray: 3 2;
}
.wg-ring-neighbor {
  stroke: #94a3b8;
  stroke-width: 1;
}

/* 连线的透明热区：细线只有 1px，直接点几乎点不中。 */
.wg-link-hit {
  stroke: transparent;
  stroke-linecap: round;
  cursor: pointer;
}
.wg-link-hovered {
  stroke: var(--color-accent) !important;
}

/* ── 悬停提示（纯本地计算：不发请求、不重排）────────────────────────────── */
.wg-tip {
  position: absolute;
  z-index: 4;
  pointer-events: none;
  padding: 9px 11px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.98);
  box-shadow: 0 6px 18px rgba(15, 23, 42, 0.10);
}
.wg-tip-title {
  margin: 0;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-text);
  line-height: 1.5;
  word-break: break-word;
}
.wg-tip-kind {
  margin: 2px 0 0;
  font-size: 13.5px;
  color: var(--color-muted);
}
.wg-tip-marks {
  margin: 6px 0 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
}
.wg-tip-marks > li {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 13.5px;
  color: var(--color-text);
}
.wg-tip-marks > li.tone-ok {
  color: var(--color-ok);
}
.wg-tip-marks > li.tone-info {
  color: var(--color-info);
}
.wg-tip-marks > li.tone-warn {
  color: var(--color-warn);
}
.wg-tip-marks > li.tone-danger {
  color: var(--color-danger);
}
.wg-tip-marks > li.tone-muted {
  color: var(--color-muted);
}
.wg-vbtn:disabled {
  opacity: 0.45;
  cursor: default;
}
/* 图标按钮：正方形，图标居中；有文字的按钮仍按原样撑开 */
.wg-viewbar .wg-vbtn:has(.wik-icon) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-width: 28px;
  padding: 4px 8px;
}

/* ── 结构化图例：状态图标（带计数）/ 线型 / 颜色 ────────────────────────── */
.wg-legend {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 6px;
}
.wg-legend-block {
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
  padding: 9px 12px;
}
.wg-legend-label {
  margin: 0 0 6px;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-text);
}
.wg-legend-items {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.wg-legend-items > li {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13.5px;
  color: var(--color-muted);
}
.wg-legend-items > li.tone-ok {
  color: var(--color-ok);
}
.wg-legend-items > li.tone-info {
  color: var(--color-info);
}
.wg-legend-items > li.tone-warn {
  color: var(--color-warn);
}
.wg-legend-items > li.tone-danger {
  color: var(--color-danger);
}
.wg-legend-text {
  flex: 1;
  min-width: 0;
}
.wg-legend-count {
  flex-shrink: 0;
  font-variant-numeric: tabular-nums;
  color: var(--color-muted);
}
/* 图例条目本身是按钮：点一下只亮带这枚标记的节点（纯样式，不改筛选）。 */
.wg-legend-btn {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  font: inherit;
  font-size: 13.5px;
  text-align: left;
  padding: 3px 7px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: inherit;
  cursor: pointer;
}
.wg-legend-btn:hover {
  background: var(--color-panel);
  border-color: var(--color-line);
}
.wg-legend-btn.is-locked {
  border-color: var(--color-accent);
  background: var(--color-panel);
}
.wg-legend-btn:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}
/* 线型样例：与图上的细线同一套观感（低对比度、圆头） */
.wg-legend-line {
  flex-shrink: 0;
  width: 34px;
  height: 0;
  border-top: 1.6px solid #64748b;
  border-radius: 2px;
}
.wg-legend-line.is-unsupported {
  border-top-style: dashed;
  border-top-color: var(--color-warn);
}
.wg-legend-line.is-directed {
  border-top-color: #334155;
  position: relative;
}
.wg-legend-line.is-directed::after {
  content: '';
  position: absolute;
  right: -1px;
  top: -3px;
  border-left: 5px solid #334155;
  border-top: 3px solid transparent;
  border-bottom: 3px solid transparent;
}

.wg-settings {
  position: absolute;
  top: 10px;
  right: 10px;
  /* 同时给 top 与 bottom：面板的 max-height:100% 才有确定的参照高度，
     否则面板可能比画布更高、被 overflow:hidden 裁掉最后一组（力度）而无法展开。 */
  bottom: 10px;
  z-index: 3;
  display: flex;
  align-items: flex-start;
  justify-content: flex-end;
  max-width: calc(100% - 20px);
  /* 容器不挡画布：只有面板本体接收指针事件，面板下方的空白仍然可以拖拽/框选。 */
  pointer-events: none;
}

.wg-settings > * {
  pointer-events: auto;
}

.wg-viewbar {
  position: absolute;
  bottom: 10px;
  left: 10px;
  z-index: 3;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 6px;
  background: rgba(255, 255, 255, 0.92);
  border: 1px solid var(--color-line);
  border-radius: 8px;
}

/* 视图缩放按钮：与其它按钮统一成蓝底白字加粗椭圆（原来是白底细描边） */
.wg-vbtn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 4px 12px;
  border: 1px solid var(--color-line);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-body);
  font-size: 13.5px;
  font-weight: 500;
  font-family: inherit;
  text-decoration: none;
  cursor: pointer;
}

/* 图内的按钮（视图控制、打开详情、继续加载）都是**次级**操作：
   中性描边，不与真正的主操作抢同一个饱和蓝。 */
.wg-vbtn:hover:not(:disabled) {
  border-color: rgba(15, 23, 42, 0.22);
  color: var(--color-text);
}
.wg-vbtn:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}

.wg-vbtn:focus-visible {
  outline: 2px solid var(--color-accent);
  outline-offset: 1px;
}

.wg-vbtn:disabled {
  color: var(--color-muted);
  cursor: not-allowed;
}

.wg-overlay {
  position: absolute;
  inset: 0;
  z-index: 2;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 24px 32px;
  /* 空态 / 失败 / 加载文字**不许被右上角浮层盖住**：浮层是绝对定位、层级更高（z-index 3），
     它占了右侧 --wg-settings-width，所以覆盖层在右侧让出同样的宽度再居中。
     实测：改前 1280×900 下正文右边缘 1005px 压到浮层左边缘 973px 底下 32px，
     1024×900 下 40% 的上限又不够、还差 10px —— 所以上限放到 50%（面板本身要 310px，
     半屏以内都还让得出来），超过半屏才停手，那时句子已经贴着浮层左边了。 */
  padding-right: min(calc(var(--wg-settings-width, 300px) + 30px), 50%);
  text-align: center;
  background: rgba(255, 255, 255, 0.94);
}

/* 覆盖层标题与其它页统一：蓝色、15px、600（出错态由下面一条改成红字，保留判据色） */
.wg-overlay-title {  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-text);
}

.wg-overlay-note {
  margin: 0;
  max-width: 62ch;
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--color-body);
}

.wg-overlay-error .wg-overlay-title {  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--color-danger);
}

/* 单栏：三张卡片依次整宽排列。
   原来三栏（或调过权重的 1 : 0.85 : 1.35）都太窄 —— 卡片里既有大段中文说明，
   又有原始技术字段（wev-xxx / body_sha256）和 markdown 表格原文，
   窄栏里每 4~5 个字就折一次行，整页像一堵碎字墙。这些内容本来就需要宽度。
   与尺寸页同样改成单栏。 */
.wg-panels {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 22px;
  align-items: start;
}

.wg-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px 18px;
  background: var(--color-panel);
  border: 1px solid var(--color-line);
  border-radius: 12px;
}

/* 卡片标题与其它页统一：蓝色、15px、600（原来是 14.5px 灰黑，属离群值） */
.wg-card-title {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-text);
}

.wg-card-note {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.72;
  color: var(--color-text);
}

@media (prefers-reduced-motion: reduce) {
  .wg-dot {
    transition: none;
  }
}
.wg-shell {
  position: relative;
  height: 100%;
  min-height: 0;
  gap: 0;
  background: var(--color-panel);
}
.wg-shell .wg-canvas {
  flex: 1;
  min-height: 0;
  border: none;
  border-radius: 0;
}
.wg-shell .wg-viewbar {
  left: auto;
  right: 12px;
}
.wg-shell .wg-viewbar .wg-vbtn {
  min-width: 40px;
  min-height: 40px;
}
.wg-shell .wg-settings {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  justify-content: flex-start;
  gap: 6px;
  max-width: calc(100% - 20px);
}
.wg-tool-toggles {
  display: flex;
  gap: 6px;
}
.wg-tool-toggles .wg-vbtn {
  min-height: 34px;
}
.wg-tool-toggles [aria-expanded='true'] {
  background: var(--color-info-soft);
  border-color: var(--color-accent);
}
.wg-shell .wg-settings-content {
  width: min(300px, calc(100cqw - 20px));
  max-height: calc(100% - 42px);
  overflow: auto;
  border-radius: 9px;
  touch-action: pan-y;
}
.wg-shell .wg-panels {
  position: absolute;
  z-index: 4;
  inset: 52px 10px auto auto;
  display: block;
  width: min(310px, calc(100% - 20px));
  max-height: calc(100% - 114px);
  overflow: auto;
  border-radius: 9px;
  box-shadow: 0 8px 24px rgb(15 23 42 / 12%);
}
.wg-shell .wg-panels .wg-card {
  padding: 12px 14px;
  background: var(--color-panel);
}
.wg-legend-dot {
  display: inline-block;
  box-sizing: border-box;
  width: 12px;
  height: 12px;
  border: 1px solid var(--color-muted);
  border-radius: 50%;
}
.wg-legend-dot.is-evidence_ref { border-style: dashed; }
.wg-legend-dot.is-run { border-style: dotted; }
.wg-range-strip {
  position: absolute;
  z-index: 2;
  left: 12px;
  bottom: 14px;
  max-width: calc(100% - 164px);
  display: flex;
  align-items: flex-start;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
}
.wg-range-note {
  margin: 0;
  padding: 2px 6px;
  border-radius: 4px;
  color: var(--color-warn);
  background: var(--color-panel);
}
.wg-type-icon {
  pointer-events: none;
  fill: none;
  stroke: #263244;
  stroke-width: 1.8;
  stroke-linejoin: round;
  stroke-linecap: round;
}
.wg-type-icon circle { fill: #fff; stroke: none; }
.wg-node-focused .wg-dot { stroke-width: 2.5; }
.wg-link-label {
  paint-order: stroke;
  stroke: #fff;
  stroke-width: 3px;
  vector-effect: non-scaling-stroke;
  font-weight: 600;
}
.wg-shell .wg-ring-selected { stroke: var(--color-accent); }
.wg-shell .wg-node-selected .wg-dot { stroke: var(--color-accent); }
.wg-shell .wg-node-dim { opacity: 0.36; }
.wg-shell .wg-overlay { padding: 18px; text-align: center; }
</style>
