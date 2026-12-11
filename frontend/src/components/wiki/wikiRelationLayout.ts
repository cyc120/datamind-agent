import type { WikiEntry, WikiGraphNode, WikiGraphRelation } from '../../api/types'
import type { WikiIconName } from './wikiIcons'
import { UNDIRECTED_RELATION_TYPES, relationLabelOf } from './wikiOptions'
import {
  exceptionMarks,
  nodeIcon,
  nodeTypeLabel,
  nodeTypeTone,
  type WikiEntryTypeTone,
  type WikiStatusMark,
} from './wikiStatus'

/**
 * 词条级「三列结构化关系视图」纯逻辑分类与聚合器（无 DOM / Vue 依赖）。
 *
 * 将以 `centerId` 为中心的 1–2 跳关系图整理为人类 1 秒可读的四区布局：
 *   - 左列 `upstream`：上游依据与限定（规范、前提实体、前序版本、支撑来源）
 *   - 中列 `center`：当前词条
 *   - 右列 `downstream`：下游产出与影响（派生结论、度量指标、适用对象、后续新版本）
 *   - 底部 `lateral`：并列与冲突（无向对称关系，不伪造左右方向）
 *   - 底部 `unsupported`：未支持关系类型（原值保留，虚线标识）
 *
 * 纪律：
 * 1. 每条关系都如实携带相对中心词条的真实方向文本（`本词条 → 对端` / `对端 → 本词条` / `无向 —`），
 *    布局分列只用于降低阅读负担，绝不篡改原始方向；
 * 2. 同一对端若同时存在 `applies_to` 与 `scoped_by` 等互补关系，合并到同一对端卡片下展示全部标签，
 *    避免左右列出现重复节点；
 * 3. `depth=2` 时二级节点挂载到对应一级卡片的 `secondHop` 子列表，不破坏三列清晰结构。
 */

export type RelationBucket = 'upstream' | 'downstream' | 'lateral' | 'unsupported'

export interface RelationCardEdge {
  relation: WikiGraphRelation
  typeKey: string
  label: string
  /** 忠实表达服务端存储方向，不因左右分列而反转。 */
  arrowText: string
  isConflict: boolean
  unsupported: boolean
}

export interface RelationSecondHop {
  nodeId: string
  nodeKind: string
  title: string
  typeLabel: string
  typeTone: WikiEntryTypeTone
  icon: WikiIconName
  relationLabel: string
  isEntry: boolean
}

export interface RelationCard {
  nodeId: string
  nodeKind: string
  isEntry: boolean
  entry: WikiEntry | null
  title: string
  typeLabel: string
  typeTone: WikiEntryTypeTone
  icon: WikiIconName
  exceptions: WikiStatusMark[]
  edges: RelationCardEdge[]
  secondHop: RelationSecondHop[]
}

export interface StructuredRelationMap {
  upstream: RelationCard[]
  downstream: RelationCard[]
  lateral: RelationCard[]
  unsupported: RelationCard[]
  availableRelationTypes: Array<{ key: string; label: string; count: number }>
  directRelationCount: number
  secondHopNodeCount: number
}

/**
 * `center --type--> other` 时，`other` 是中心词条的前置依据/限定/前序版本。
 * 对应 `datamind/wiki_projection/derive.py` 与 `docs/WIKI_DOMAIN.md` §3.2 的真实方向。
 */
const UPSTREAM_WHEN_OUTGOING = new Set<string>([
  'justified_by',
  'derived_from',
  'retrieved_from',
  'repaired_from',
  'verified_by',
  'resolved_by',
  'scoped_by',
  'version_scope',
  'about',
  'supersedes',
])

/**
 * `other --type--> center` 时，`other` 是中心词条的上游来源/规范/所属实体。
 */
const UPSTREAM_WHEN_INCOMING = new Set<string>([
  'supports',
  'applies_to',
  'threshold_of',
  'measures',
  'maps_to',
  'restates',
])

function nodeTitleOf(node: WikiGraphNode | undefined, fallbackId: string): string {
  if (!node) return fallbackId
  if (node.entry?.title) return String(node.entry.title)
  if (node.run?.question) return String(node.run.question)
  if (node.evidence_ref?.source_ref) return String(node.evidence_ref.source_ref)
  return nodeTypeLabel(node) || fallbackId
}

/** 判定单条与中心节点相连的关系应归入哪一个语义区。 */
export function classifyDirectRelation(
  centerId: string,
  relation: WikiGraphRelation,
): { bucket: RelationBucket; otherId: string; arrowText: string; isConflict: boolean } | null {
  const src = String(relation.src ?? '')
  const dst = String(relation.dst ?? '')
  if (!src || !dst || (src !== centerId && dst !== centerId) || src === dst) return null

  const isOutgoing = src === centerId
  const otherId = isOutgoing ? dst : src
  const relType = String(relation.relation_type ?? '')
  const isConflict = relType === 'conflicts' || relType === 'contradicts'
  const isUndirected = relation.direction === 'undirected' || UNDIRECTED_RELATION_TYPES.has(relType)

  const arrowText = isUndirected
    ? '无向 —'
    : isOutgoing
      ? '本词条 → 对端'
      : '对端 → 本词条'

  if (relation.supported === false) {
    return { bucket: 'unsupported', otherId, arrowText, isConflict: false }
  }
  if (isUndirected) {
    return { bucket: 'lateral', otherId, arrowText, isConflict }
  }
  if (UPSTREAM_WHEN_OUTGOING.has(relType)) {
    return { bucket: isOutgoing ? 'upstream' : 'downstream', otherId, arrowText, isConflict }
  }
  if (UPSTREAM_WHEN_INCOMING.has(relType)) {
    return { bucket: isOutgoing ? 'downstream' : 'upstream', otherId, arrowText, isConflict }
  }
  return { bucket: isOutgoing ? 'downstream' : 'upstream', otherId, arrowText, isConflict }
}

const TYPE_SORT_ORDER: Record<string, number> = {
  norm: 0,
  business_entity: 1,
  metric: 2,
  conclusion: 3,
}

function cardSortWeight(card: RelationCard): number {
  if (card.edges.some((e) => e.isConflict)) return -2
  if (card.exceptions.length) return -1
  const entryType = card.entry?.entry_type ?? ''
  return TYPE_SORT_ORDER[entryType] ?? 10
}

function sortCards(cards: RelationCard[]): RelationCard[] {
  return cards.sort(
    (a, b) =>
      cardSortWeight(a) - cardSortWeight(b) ||
      a.title.localeCompare(b.title, 'zh-CN') ||
      a.nodeId.localeCompare(b.nodeId),
  )
}

/** 将 `/v1/wiki/entries/{id}/graph` 返回的节点与关系整理为三列 + 无向带 + 2 跳结构。 */
export function buildStructuredRelationMap(
  centerId: string,
  nodes: readonly WikiGraphNode[] | null | undefined,
  relations: readonly WikiGraphRelation[] | null | undefined,
): StructuredRelationMap {
  const nodeMap = new Map<string, WikiGraphNode>()
  for (const node of nodes ?? []) {
    const id = String(node.node_id ?? node.entry?.entry_id ?? node.run?.run_id ?? node.evidence_ref?.evidence_ref_id ?? '')
    if (id) nodeMap.set(id, node)
  }

  const buckets: Record<RelationBucket, Map<string, RelationCard>> = {
    upstream: new Map(),
    downstream: new Map(),
    lateral: new Map(),
    unsupported: new Map(),
  }

  const typeCounts = new Map<string, { label: string; count: number }>()
  const directIds = new Set<string>()
  const secondaryRelations: WikiGraphRelation[] = []
  let directRelationCount = 0

  function ensureCard(bucket: RelationBucket, otherId: string): RelationCard {
    const existing = buckets[bucket].get(otherId)
    if (existing) return existing
    const node = nodeMap.get(otherId)
    const card: RelationCard = {
      nodeId: otherId,
      nodeKind: node?.node_kind ?? (otherId.startsWith('wiki-') ? 'entry' : 'unknown'),
      isEntry: node ? node.node_kind === 'entry' && Boolean(node.entry) : otherId.startsWith('wiki-'),
      entry: node?.entry ?? null,
      title: nodeTitleOf(node, otherId),
      typeLabel: node ? nodeTypeLabel(node) : '词条',
      typeTone: node ? nodeTypeTone(node) : 'muted',
      icon: node ? nodeIcon(node) : 'kind-entry',
      exceptions: node ? exceptionMarks(node) : [],
      edges: [],
      secondHop: [],
    }
    buckets[bucket].set(otherId, card)
    return card
  }

  const seenRelationIds = new Set<string>()
  for (const relation of relations ?? []) {
    const relId = relation.relation_id ? String(relation.relation_id) : ''
    if (relId) {
      if (seenRelationIds.has(relId)) continue
      seenRelationIds.add(relId)
    }
    const classified = classifyDirectRelation(centerId, relation)
    if (!classified) {
      secondaryRelations.push(relation)
      continue
    }
    directRelationCount += 1
    directIds.add(classified.otherId)

    const label = relationLabelOf(relation)
    const typeKey = relation.supported === false
      ? `unsupported:${relation.raw_type || 'unknown'}`
      : String(relation.relation_type || 'unknown')
    const stat = typeCounts.get(typeKey)
    if (stat) stat.count += 1
    else typeCounts.set(typeKey, { label, count: 1 })

    // 若同一对端已出现在左/右任一有向列中，合并到已有那列避免左右重复同一张卡
    let targetBucket = classified.bucket
    if (targetBucket === 'downstream' && buckets.upstream.has(classified.otherId)) {
      targetBucket = 'upstream'
    } else if (targetBucket === 'upstream' && buckets.downstream.has(classified.otherId)) {
      // 保留先出现的上游优先性：把已有 downstream 迁到 upstream
      const moved = buckets.downstream.get(classified.otherId)!
      buckets.downstream.delete(classified.otherId)
      buckets.upstream.set(classified.otherId, moved)
      targetBucket = 'upstream'
    }

    const card = ensureCard(targetBucket, classified.otherId)
    card.edges.push({
      relation,
      typeKey,
      label,
      arrowText: classified.arrowText,
      isConflict: classified.isConflict,
      unsupported: relation.supported === false,
    })
  }

  // 挂载 2 跳延伸节点（不与 center 直接相连、但与某一级节点相连）
  const secondHopUnique = new Set<string>()
  const allDirectCards = new Map<string, RelationCard[]>()
  for (const map of Object.values(buckets)) {
    for (const [id, card] of map.entries()) {
      const list = allDirectCards.get(id) ?? []
      list.push(card)
      allDirectCards.set(id, list)
    }
  }

  for (const rel of secondaryRelations) {
    const src = String(rel.src ?? '')
    const dst = String(rel.dst ?? '')
    if (!src || !dst || src === dst) continue
    let anchorId = ''
    let hopId = ''
    if (directIds.has(src) && !directIds.has(dst) && dst !== centerId) {
      anchorId = src
      hopId = dst
    } else if (directIds.has(dst) && !directIds.has(src) && src !== centerId) {
      anchorId = dst
      hopId = src
    } else {
      continue
    }
    const hopNode = nodeMap.get(hopId)
    secondHopUnique.add(hopId)
    const hopItem: RelationSecondHop = {
      nodeId: hopId,
      nodeKind: hopNode?.node_kind ?? (hopId.startsWith('wiki-') ? 'entry' : 'unknown'),
      title: nodeTitleOf(hopNode, hopId),
      typeLabel: hopNode ? nodeTypeLabel(hopNode) : '词条',
      typeTone: hopNode ? nodeTypeTone(hopNode) : 'muted',
      icon: hopNode ? nodeIcon(hopNode) : 'kind-entry',
      relationLabel: relationLabelOf(rel),
      isEntry: hopNode ? hopNode.node_kind === 'entry' && Boolean(hopNode.entry) : hopId.startsWith('wiki-'),
    }
    for (const card of allDirectCards.get(anchorId) ?? []) {
      if (!card.secondHop.some((existing) => existing.nodeId === hopId)) {
        card.secondHop.push(hopItem)
      }
    }
  }

  const availableRelationTypes = [...typeCounts.entries()]
    .map(([key, info]) => ({ key, label: info.label, count: info.count }))
    .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label, 'zh-CN'))

  return {
    upstream: sortCards([...buckets.upstream.values()]),
    downstream: sortCards([...buckets.downstream.values()]),
    lateral: sortCards([...buckets.lateral.values()]),
    unsupported: sortCards([...buckets.unsupported.values()]),
    availableRelationTypes,
    directRelationCount,
    secondHopNodeCount: secondHopUnique.size,
  }
}
