import { WIKI_ICONS, type WikiIconGroup, type WikiIconName } from './wikiIcons'

/**
 * Wiki 三套状态维度 → 图标与文字：**唯一来源**。
 *
 * 关系脉络（`WikiRelationMap.vue`）、词条目录、概览与全文页四处都从这里取，
 * 不允许任何一处再自己拼短语或符号。
 *
 * 契约纪律（`docs/WIKI_DOMAIN.md` §5，冻结）：
 *   1. **三套维度不得合并**成一个"总状态"：本模块的函数返回**逐条**标记，
 *      每条都带 `field`（assertion / publication / source），没有任何聚合字段。
 *   2. **不得互相推导**：`published` 不蕴含 `verified`，`verified` 不蕴含 `current`，
 *      `current` 不蕴含 `verified`，`conflicted` 不蕴含"未发布"，`stale` 不蕴含"结论作废"。
 *      因此标记是并列的，不存在"优先级更高的那条代表整体"。
 *   3. **不能只靠颜色辨认**（`WIKI_API.md` §9.2）：每条标记都有独立形状的图标 + 中文文字；
 *      `tone` 只用于强化，删掉颜色信息依然可读。
 *   4. `statusUnknowns()` 把字段缺失与未知取值分别列出来，供详情展示。
 */

export type WikiMarkField = 'assertion' | 'publication' | 'source'
export type WikiMarkTone = 'ok' | 'info' | 'warn' | 'danger' | 'muted'

/** 与 `WikiEntry['status']` 结构兼容的最小输入（只读这三个字段）。 */
export interface WikiStatusInput {
  assertion?: string | null
  publication?: string | null
  source_validity?: string | null
}

/** 与 `WikiGraphNode` 结构兼容的最小输入：只有 `node_kind` + 可选 `entry.status`。 */
export interface WikiMarkSubject {
  node_kind?: string | null
  entry?: { status?: WikiStatusInput | null } | null
}

export interface WikiStatusMark {
  icon: WikiIconName
  /** 中文短语（图上、目录、详情、图例共用同一句） */
  text: string
  group: WikiIconGroup
  field: WikiMarkField
  /** 服务端取值原样带回，便于核对 */
  value: string
  tone: WikiMarkTone
}

/** 三个维度的取值 → 标记定义。键是服务端枚举值（契约 §5.1–§5.3）。 */
type MarkDefinition = Pick<WikiStatusMark, 'icon' | 'tone'>

const ASSERTION: Record<string, MarkDefinition> = {
  conflicted: { icon: 'assertion-conflicted', tone: 'danger' },
  insufficient: { icon: 'assertion-insufficient', tone: 'warn' },
  unverified: { icon: 'assertion-unverified', tone: 'muted' },
  verified: { icon: 'assertion-verified', tone: 'ok' },
}

const PUBLICATION: Record<string, MarkDefinition> = {
  draft: { icon: 'publication-draft', tone: 'info' },
  in_review: { icon: 'publication-in-review', tone: 'info' },
  archived: { icon: 'publication-archived', tone: 'muted' },
  published: { icon: 'publication-published', tone: 'ok' },
}

const SOURCE: Record<string, MarkDefinition> = {
  stale: { icon: 'source-stale', tone: 'warn' },
  unavailable: { icon: 'source-unavailable', tone: 'danger' },
  current: { icon: 'source-current', tone: 'ok' },
}

const DIMENSIONS: { field: WikiMarkField; table: Record<string, MarkDefinition> }[] = [
  { field: 'assertion', table: ASSERTION },
  { field: 'publication', table: PUBLICATION },
  { field: 'source', table: SOURCE },
]

function dimensionValue(status: WikiStatusInput | null | undefined, field: WikiMarkField): unknown {
  if (!status) return null
  if (field === 'assertion') return status.assertion
  if (field === 'publication') return status.publication
  return status.source_validity
}

/** 某个维度取值对应的标记；取值缺失或未收录时返回 null（由 `statusUnknowns` 负责如实报出）。 */
export function markFor(field: WikiMarkField, value: unknown): WikiStatusMark | null {
  if (typeof value !== 'string' || !value) return null
  const table = DIMENSIONS.find((item) => item.field === field)?.table
  if (!table || !Object.prototype.hasOwnProperty.call(table, value)) return null
  const def = table[value]
  const { label, group } = WIKI_ICONS[def.icon]
  return { ...def, text: label, group, field, value }
}

/** 详情按维度展示所有已知状态。 */
export function statusMarks(subject: WikiMarkSubject | null | undefined): WikiStatusMark[] {
  if (subject?.node_kind && subject.node_kind !== 'entry') return []
  const status = subject?.entry?.status ?? null
  const marks: WikiStatusMark[] = []
  for (const { field } of DIMENSIONS) {
    const mark = markFor(field, dimensionValue(status, field))
    if (mark) marks.push(mark)
  }
  return marks
}

const EXCEPTION_ORDER: readonly WikiIconName[] = [
  'assertion-conflicted',
  'source-unavailable',
  'assertion-insufficient',
  'source-stale',
]

export function exceptionMarks(subject: WikiMarkSubject | null | undefined): WikiStatusMark[] {
  const marks = statusMarks(subject)
  return EXCEPTION_ORDER.flatMap((icon) => marks.filter((mark) => mark.icon === icon))
}

/** 画布仅为每个节点显示优先级最高的一项异常。 */
export function nodeMarks(subject: WikiMarkSubject | null | undefined): WikiStatusMark[] {
  return exceptionMarks(subject).slice(0, 1)
}

export interface WikiUnknownStatus {
  field: WikiMarkField
  /** 字段名，直接可读 */
  label: string
  kind: 'missing' | 'unrecognized'
  /** 取值原样（缺失时为空串） */
  value: string
}

const FIELD_LABELS: Record<WikiMarkField, string> = {
  assertion: '主张核验状态',
  publication: '发布流程状态',
  source: '来源有效性',
}

/** 区分字段缺失和新增枚举，将未识别的取值带到详情。 */
export function statusUnknowns(subject: WikiMarkSubject | null | undefined): WikiUnknownStatus[] {
  if (subject?.node_kind && subject.node_kind !== 'entry') return []
  const status = subject?.entry?.status ?? null
  const out: WikiUnknownStatus[] = []
  for (const { field } of DIMENSIONS) {
    const raw = dimensionValue(status, field)
    if (typeof raw === 'string' && raw) {
      if (!markFor(field, raw)) {
        out.push({ field, label: FIELD_LABELS[field], kind: 'unrecognized', value: raw })
      }
    } else {
      out.push({ field, label: FIELD_LABELS[field], kind: 'missing', value: '' })
    }
  }
  return out
}

export interface WikiLegendMark {
  icon: WikiIconName
  text: string
  tone: WikiMarkTone
  group: WikiIconGroup
  /** 当前**已加载集合**里出现的次数；口径必须随图例一起写明 */
  count: number
}

/** 统计已加载节点实际展示的异常标记。 */
export function legendMarkItems(subjects: readonly WikiMarkSubject[]): WikiLegendMark[] {
  const counts = new Map<WikiIconName, WikiLegendMark>()
  for (const subject of subjects) {
    for (const mark of nodeMarks(subject)) {
      const hit = counts.get(mark.icon)
      if (hit) hit.count += 1
      else {
        counts.set(mark.icon, {
          icon: mark.icon,
          text: mark.text,
          tone: mark.tone,
          group: mark.group,
          count: 1,
        })
      }
    }
  }
  return [...counts.values()].sort(
    (a, b) => b.count - a.count || (a.icon < b.icon ? -1 : a.icon > b.icon ? 1 : 0),
  )
}

/**
 * 节点种类标签（非词条图层用）；未知种类原样带出。
 *
 * `node_kind` 的取值以服务端为准：`entry` / `evidence_ref` / `run`
 * （`api/types.ts` 的 `WikiGraphNode` 注释与 `datamind/wiki*` 的投影都用 `evidence_ref`，
 * **不是** `evidence`）。抽到本模块之前，这条映射散在图谱组件里，很容易被下一个人改错。
 */
export function nodeKindLabel(kind: string | null | undefined): string {
  const icon = nodeKindIcon(kind)
  if (icon) return WIKI_ICONS[icon].label
  return kind ? `未知节点种类：${kind}` : '节点种类缺失'
}

/** 节点种类 → 图标名；未知种类返回 null（由调用方决定显示什么，不猜一个形状）。 */
export function nodeKindIcon(kind: string | null | undefined): WikiIconName | null {
  if (kind === 'entry') return 'kind-entry'
  if (kind === 'evidence_ref') return 'kind-evidence'
  if (kind === 'run') return 'kind-run'
  return null
}

interface WikiNodeSubject {
  node_kind?: string | null
  entry?: { entry_type?: string | null } | null
}

export type WikiEntryTypeTone = 'info' | 'ok' | 'warn' | 'conflict' | 'muted'

const ENTRY_TYPE_ICONS = new Map<string, WikiIconName>([
  ['business_entity', 'type-entity'],
  ['metric', 'type-metric'],
  ['norm', 'type-norm'],
  ['conclusion', 'type-conclusion'],
])

const ENTRY_TYPE_TONES = new Map<string, WikiEntryTypeTone>([
  ['business_entity', 'info'],
  ['metric', 'ok'],
  ['norm', 'warn'],
  ['conclusion', 'conflict'],
])

/** 四类词条复用的全站语义令牌（不引入新色板，必须与图标形状和中文名共同出现）。 */
export function entryTypeTone(entryType: string | null | undefined): WikiEntryTypeTone {
  return ENTRY_TYPE_TONES.get(entryType ?? '') ?? 'muted'
}

export function nodeTypeTone(node: WikiNodeSubject | null | undefined): WikiEntryTypeTone {
  if (node?.node_kind !== 'entry') return 'muted'
  return entryTypeTone(node.entry?.entry_type)
}

export function nodeIcon(node: WikiNodeSubject | null | undefined): WikiIconName {
  if (node?.node_kind === 'entry') {
    return ENTRY_TYPE_ICONS.get(node.entry?.entry_type ?? '') ?? 'kind-entry'
  }
  return nodeKindIcon(node?.node_kind) ?? 'kind-unknown'
}

export function nodeTypeLabel(node: WikiNodeSubject | null | undefined): string {
  if (node?.node_kind !== 'entry') return nodeKindLabel(node?.node_kind)
  const icon = nodeIcon(node)
  if (icon === 'kind-entry' && node.entry?.entry_type) return node.entry.entry_type
  return WIKI_ICONS[icon].label
}

interface WikiLegendNode {
  icon: WikiIconName
  text: string
  count: number
}

export function legendNodeItems(nodes: readonly WikiNodeSubject[]): WikiLegendNode[] {
  const counts = new Map<WikiIconName, number>()
  for (const node of nodes) {
    const icon = nodeIcon(node)
    counts.set(icon, (counts.get(icon) ?? 0) + 1)
  }
  return Array.from(counts, ([icon, count]) => ({ icon, text: WIKI_ICONS[icon].label, count }))
}

/** 连线线型的三条语义（图例用）：实线=已支持、虚线=未支持的关系类型、箭头=有向。 */
export interface WikiLineLegendItem {
  key: 'supported' | 'unsupported' | 'directed'
  label: string
}

export const LINE_LEGEND: WikiLineLegendItem[] = [
  { key: 'supported', label: '实线：已保存且允许访问、关系类型已支持' },
  { key: 'unsupported', label: '虚线：关系类型未支持（原始类型原样保留）' },
  { key: 'directed', label: '箭头：这条关系有方向（无向关系不画箭头）' },
]
