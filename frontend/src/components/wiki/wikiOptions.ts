import type { WikiGraphRelation } from '../../api/types'

/**
 * Wiki 领域静态选项与 21 种关系中文映射（纯模块，唯一来源）。
 * 词表严格对齐 `docs/WIKI_DOMAIN.md` §2 与 §3.2。
 */

export const ENTRY_TYPE_OPTIONS = [
  { value: 'business_entity', label: '业务实体' },
  { value: 'metric', label: '指标' },
  { value: 'norm', label: '规范' },
  { value: 'conclusion', label: '分析结论' },
] as const

export const PUBLICATION_STATUS_OPTIONS = [
  { value: 'draft', label: '草稿' },
  { value: 'in_review', label: '待复核' },
  { value: 'published', label: '已发布' },
  { value: 'archived', label: '已归档' },
] as const

/** 21 种冻结关系类型 → 中文（未收录者原样返回，不猜测）。 */
export const RELATION_TYPE_ZH: Record<string, string> = {
  restates: '同一主张',
  supersedes: '取代',
  supports: '支撑',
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

export const UNDIRECTED_RELATION_TYPES = new Set<string>([
  'entity_match',
  'unit_equivalent',
  'time_overlap',
  'conflicts',
  'contradicts',
])

export function relationTypeLabel(typeCode?: string | null): string {
  const code = typeCode ? String(typeCode) : ''
  if (!code) return ''
  return RELATION_TYPE_ZH[code] ?? code
}

/** 关系可读标签：未支持类型保留服务端说明或原值，绝不映射为相近已知类型。 */
export function relationLabelOf(relation: Pick<WikiGraphRelation, 'supported' | 'label' | 'relation_type' | 'raw_type'>): string {
  if (relation.supported === false) {
    return relation.raw_type ? `未支持：${relation.raw_type}` : relation.label || '未支持关系类型'
  }
  return relation.label || relationTypeLabel(relation.relation_type) || relation.relation_type || '关系'
}
