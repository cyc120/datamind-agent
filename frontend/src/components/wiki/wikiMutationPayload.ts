import type {
  WikiAssertion,
  WikiCreateRevisionAssertionInput,
  WikiCreateRevisionInput,
  WikiCreateRevisionRelationInput,
  WikiEntry,
  WikiGraphRelation,
  WikiReviewEvent,
  WikiRevision,
  WikiSubmitReviewInput,
} from '../../api/types'

/**
 * Wiki 写接口载荷构造与客户端前置校验（纯函数，无 DOM / Vue 依赖）。
 *
 * 与后端 `datamind/wiki.py` 冻结边界一一对齐：
 * - 正文 ≤ 256 KiB、主张 ≤ 200、关系 ≤ 100、引用 ≤ 300、request_id ≤ 64；
 * - 新建版本时**刻意剥离旧 assertion_id**（后端会重算 comparison_key，未变动项自动继承核验状态，
 *   变动项重置为 unverified，传旧 assertion_id 会触发 422 assertion_id already exists）；
 * - `wiki_derived` 关系不得带 `raw_type`，未支持关系类型不得回传给人工修订接口。
 */

export const WIKI_REVISION_LIMITS = {
  bodyMaxBytes: 262144,
  assertionsMax: 200,
  relationsMax: 100,
  citationsMax: 300,
  requestIdMax: 64,
} as const

export const SUPPORTED_RELATION_TYPES = new Set<string>([
  'entity_match',
  'version_scope',
  'unit_equivalent',
  'time_overlap',
  'supports',
  'conflicts',
  'derived_from',
  'retrieved_from',
  'maps_to',
  'contradicts',
  'verified_by',
  'repaired_from',
  'resolved_by',
  'measures',
  'applies_to',
  'scoped_by',
  'threshold_of',
  'about',
  'justified_by',
  'supersedes',
  'restates',
])

export const DERIVED_RELATION_TYPES = new Set<string>([
  'measures',
  'applies_to',
  'scoped_by',
  'threshold_of',
  'about',
  'justified_by',
  'supersedes',
  'restates',
])

export function utf8ByteLength(text: string): number {
  if (typeof TextEncoder !== 'undefined') return new TextEncoder().encode(text).length
  return unescape(encodeURIComponent(text)).length
}

export function makeRequestId(prefix: 'rev' | 'review' | 'pub' | 'id'): string {
  const stamp = Date.now().toString(36)
  const rand = Math.random().toString(36).slice(2, 10)
  return `${prefix}-${stamp}-${rand}`.slice(0, WIKI_REVISION_LIMITS.requestIdMax)
}

export interface EditableAssertionDraft {
  metric: string
  entity_key: Record<string, unknown>
  raw_value: string
  raw_unit: string
  normalized_value: string
  normalized_unit: string
  time_scope: Record<string, unknown> | null
  applicability: Record<string, unknown> | null
  record_scope: Record<string, unknown> | null
  statistic: string | null
  evidence_refs: string[]
}

export function editableAssertionsFrom(assertions: readonly WikiAssertion[] | null | undefined): EditableAssertionDraft[] {
  return (assertions ?? []).map((item) => ({
    metric: String(item.metric ?? ''),
    entity_key: (item.entity_key && typeof item.entity_key === 'object' ? { ...item.entity_key } : {}),
    raw_value: item.raw_value == null ? '' : String(item.raw_value),
    raw_unit: item.raw_unit == null ? '' : String(item.raw_unit),
    normalized_value: item.normalized_value == null ? '' : String(item.normalized_value),
    normalized_unit: item.normalized_unit == null ? '' : String(item.normalized_unit),
    time_scope: item.time_scope ?? null,
    applicability: item.applicability ?? null,
    record_scope: item.record_scope ?? null,
    statistic: item.statistic ?? null,
    evidence_refs: Array.isArray(item.evidence_refs) ? [...item.evidence_refs] : [],
  }))
}

export function serializeRelationsForRevision(
  relations: readonly WikiGraphRelation[] | null | undefined,
): { kept: WikiCreateRevisionRelationInput[]; skippedUnsupported: number } {
  const kept: WikiCreateRevisionRelationInput[] = []
  let skippedUnsupported = 0
  for (const rel of relations ?? []) {
    const relType = typeof rel.relation_type === 'string' ? rel.relation_type : ''
    if (rel.supported === false || !SUPPORTED_RELATION_TYPES.has(relType) || !rel.src || !rel.dst || rel.src === rel.dst) {
      skippedUnsupported += 1
      continue
    }
    const isDerived = DERIVED_RELATION_TYPES.has(relType)
    const entry: WikiCreateRevisionRelationInput = {
      src: String(rel.src),
      dst: String(rel.dst),
      relation_type: relType,
      origin: isDerived ? 'wiki_derived' : 'projected',
      basis_note: rel.basis_note ?? null,
      basis: rel.basis ?? null,
      provenance_incomplete: rel.provenance_incomplete ?? null,
    }
    if (isDerived) {
      entry.rule_version = rel.rule_version || 'wiki-derive-v1'
    } else {
      entry.raw_type = rel.raw_type || relType
    }
    kept.push(entry)
  }
  return { kept, skippedUnsupported }
}

export interface BuildRevisionResult {
  payload: WikiCreateRevisionInput | null
  errors: string[]
  skippedUnsupportedRelations: number
}

export function buildRevisionPayload(input: {
  requestId?: string
  baseRevisionId: string | null
  title: string
  bodyMarkdown: string
  changeNote?: string
  citations: ReadonlyArray<{ marker: string; evidence_ref_id: string }>
  assertions: readonly EditableAssertionDraft[]
  relations: readonly WikiGraphRelation[]
}): BuildRevisionResult {
  const errors: string[] = []
  const title = input.title.trim()
  if (!title) errors.push('标题不能为空。')

  const bodyBytes = utf8ByteLength(input.bodyMarkdown)
  if (bodyBytes > WIKI_REVISION_LIMITS.bodyMaxBytes) {
    errors.push(`正文大小超过 256 KiB 上限（当前 ${Math.ceil(bodyBytes / 1024)} KiB）。`)
  }
  if (input.assertions.length > WIKI_REVISION_LIMITS.assertionsMax) {
    errors.push(`主张数量超过 ${WIKI_REVISION_LIMITS.assertionsMax} 条上限。`)
  }
  if (input.citations.length > WIKI_REVISION_LIMITS.citationsMax) {
    errors.push(`引用数量超过 ${WIKI_REVISION_LIMITS.citationsMax} 条上限。`)
  }

  const assertions: WikiCreateRevisionAssertionInput[] = []
  for (const item of input.assertions) {
    const rawVal = item.raw_value.trim() || null
    const rawUnit = item.raw_unit.trim() || null
    const normVal = item.normalized_value.trim() || null
    const normUnit = item.normalized_unit.trim() || null
    if (rawUnit && !rawVal) {
      errors.push(`主张「${item.metric || '未命名'}」填写了原始单位但原始值为空。`)
    }
    if (normUnit && !normVal) {
      errors.push(`主张「${item.metric || '未命名'}」填写了归一单位但归一值为空。`)
    }
    assertions.push({
      metric: item.metric,
      entity_key: item.entity_key,
      raw_value: rawVal,
      raw_unit: rawUnit,
      normalized_value: normVal,
      normalized_unit: normUnit,
      time_scope: item.time_scope,
      applicability: item.applicability,
      record_scope: item.record_scope,
      statistic: item.statistic,
      evidence_refs: item.evidence_refs,
    })
  }

  const { kept: relations, skippedUnsupported } = serializeRelationsForRevision(input.relations)
  if (relations.length > WIKI_REVISION_LIMITS.relationsMax) {
    errors.push(`关系数量超过 ${WIKI_REVISION_LIMITS.relationsMax} 条上限。`)
  }

  if (errors.length) {
    return { payload: null, errors, skippedUnsupportedRelations: skippedUnsupported }
  }

  return {
    payload: {
      request_id: (input.requestId || makeRequestId('rev')).slice(0, WIKI_REVISION_LIMITS.requestIdMax),
      base_revision_id: input.baseRevisionId ?? null,
      title,
      body_markdown: input.bodyMarkdown,
      generation_method: 'human',
      citations: input.citations.map((c) => ({ marker: c.marker, evidence_ref_id: c.evidence_ref_id })),
      assertions,
      relations,
      change_note: input.changeNote?.trim() || null,
    },
    errors: [],
    skippedUnsupportedRelations: skippedUnsupported,
  }
}

/** 对齐后端 `wiki.verification_gaps()`：verdict='verified' 时核验对象/方法/覆盖范围/规则版本四项必填。 */
export function validateReviewPayload(payload: WikiSubmitReviewInput): string[] {
  const errors: string[] = []
  if (!payload.revision_id) errors.push('缺少目标版本 ID。')
  if (!payload.scope.full_revision && !payload.scope.assertion_ids.length) {
    errors.push('请至少选择「整版范围」或勾选一条主张。')
  }
  if (payload.verdict?.assertion === 'verified') {
    if (!payload.basis?.method || !['human_review', 'rule_engine'].includes(payload.basis.method)) {
      errors.push('裁决为「已核验」时必须选择核验方法。')
    }
    if (!payload.basis?.coverage?.trim()) {
      errors.push('裁决为「已核验」时必须填写核验覆盖范围（coverage）。')
    }
    if (!payload.basis?.rule_version?.trim()) {
      errors.push('裁决为「已核验」时必须填写核验规则版本（rule_version）。')
    }
  }
  return errors
}

export interface PublicationChecklist {
  canPublish: boolean
  isAlreadyHead: boolean
  hasReviewEvent: boolean
  identityConfirmed: boolean
  hasConflictedAssertions: boolean
  conflictedCount: number
  blockers: string[]
}

/** 发布前置检查清单（严格仅看发布流程维度，不把主张核验或来源有效性当发布阻断）。 */
export function publicationChecklist(
  entry: WikiEntry | null | undefined,
  revision: WikiRevision | null | undefined,
  reviewEvents: readonly WikiReviewEvent[] | null | undefined,
): PublicationChecklist {
  if (!entry || !revision) {
    return {
      canPublish: false,
      isAlreadyHead: false,
      hasReviewEvent: false,
      identityConfirmed: false,
      hasConflictedAssertions: false,
      conflictedCount: 0,
      blockers: ['当前没有可发布的版本。'],
    }
  }
  const isAlreadyHead = Boolean(entry.head_revision_id && entry.head_revision_id === revision.revision_id)
  const hasReviewEvent = (reviewEvents?.length ?? 0) > 0
  const identityConfirmed = entry.confirmation !== 'pending'
  const conflictedCount = (revision.assertions ?? []).filter(
    (item) => item.verification?.status === 'conflicted',
  ).length
  const blockers: string[] = []
  if (entry.status?.publication === 'archived') blockers.push('该词条已归档，不可直接发布。')
  if (!identityConfirmed) blockers.push('词条实体键仍为待人工确认（pending），请先确认业务键。')
  if (!hasReviewEvent) blockers.push('当前版本尚无复核记录（WIKI_REVIEW_REQUIRED），请先追加至少一条复核。')
  return {
    canPublish: !isAlreadyHead && blockers.length === 0,
    isAlreadyHead,
    hasReviewEvent,
    identityConfirmed,
    hasConflictedAssertions: conflictedCount > 0,
    conflictedCount,
    blockers,
  }
}
