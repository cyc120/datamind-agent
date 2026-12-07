import type { FactDecision } from './documents'

/* ── 图纸与实体（datamind/cad_store.py / cad_reviews.py）───────────────────
   这里的一切只证明「本地解析与人工关联复核」，**不**构成图纸正式批准、生产绑定或
   质量结论；assessment 字段（inspection_gate / review_gate）与 semantics 必须一起渲染。 */

export interface DrawingSourceSnapshot {
  document_id: string
  document_version: number
  source_sha256: string
  format: 'dxf'
  parser_version: string
  provenance: 'synthetic_demo' | 'authorized_external' | string
  /** DXF 原始单位设置（0/1/4），单位由它推出而**不是**从几何或文件名猜的 */
  insunits: number
  unit: 'mm' | 'in' | 'unknown' | string
  coordinate_system: string
  layout: string
}

export interface CadPoint {
  x: number
  y: number
}

export interface CadBox {
  xmin: number
  ymin: number
  xmax: number
  ymax: number
}

/** 图元是多态联合：用 entity_type 判别后再读各自的几何字段 */
export interface CadEntity {
  handle: string
  layer: string
  view_id: string
  /** LINE / CIRCLE / TEXT */
  entity_type: string
  // LINE
  start?: CadPoint
  end?: CadPoint
  // CIRCLE
  center?: CadPoint
  radius?: number
  // TEXT
  text?: string
  insertion?: CadPoint
  bbox?: CadBox
  [key: string]: unknown
}

export interface CadView {
  view_id: string
  bbox: CadBox
}

/** 标注在图纸里的定位器：源哈希 + 图层 + 视图三者必须与图元一致，否则是过期定位 */
export interface CadLocator {
  locator_kind: string
  source_sha256: string
  handle: string
  layer: string
  view_id: string
  coordinate_system: string
  layout: string
}

export interface CadTitleField {
  value: string
  locator: CadLocator
}

/** 图纸业务身份（图号/版次/零件号）。图纸版次 **不等于** 工艺版次，不做隐式映射 */
export interface CadBusinessIdentity {
  drawing_id: CadTitleField
  drawing_revision: CadTitleField
  part_id: CadTitleField
  [key: string]: unknown
}

export interface CadAssociationEvidence {
  method: 'native_reference' | 'human_label' | string
  reference_id: string
  source_sha256: string
  annotation_handle: string
  target_handle: string
  rationale: string
}

/**
 * 一条尺寸要素。association_status 是**必须显示**的诚实字段：
 * confirmed 才代表「标注 ↔ 圆」的关联被人确认过；unresolved/ambiguous 都还没有。
 */
export interface DrawingFeature {
  feature_id: string
  feature_type: 'diameter' | string
  annotation_raw: string
  locator: CadLocator
  nominal_value: string | null
  tolerance_lower: string | null
  tolerance_upper: string | null
  unit: string
  association_status: 'confirmed' | 'ambiguous' | 'unresolved' | string
  target_candidates: string[]
  selected_target: string | null
  association_evidence: CadAssociationEvidence | null
  [key: string]: unknown
}

/** GET /v1/drawings 的一项 / 各 version 字段（public_version） */
export interface DrawingVersion {
  document_id: string
  document_version: number
  source_sha256: string
  parser_version: string
  title: string
  bundle_sha256: string
  registrar_label: string
  created_at: string
  provenance: string
}

export interface DrawingListResult {
  drawings: DrawingVersion[]
}

/** 可用于登记的图纸源文件（只列白名单暂存目录里的 .dxf） */
export interface DrawingSourceEntry {
  source_path: string
  name: string
  source_sha256: string
  provenance: string
}

export interface DrawingSourceListResult {
  sources: DrawingSourceEntry[]
}

export interface DrawingVersionList {
  current_version: number
  versions: DrawingVersion[]
}

export interface DrawingDetail {
  version: DrawingVersion
  source: DrawingSourceSnapshot
  identity: CadBusinessIdentity
  metadata: Record<string, unknown>
}

export interface DrawingEntitiesResult {
  version: DrawingVersion
  entities: CadEntity[]
  views: CadView[]
}

/** 可用要素（annotation 与几何一致且已确认关联）；上下界是标注偏差，不是几何公差 */
export interface CadEligibleFeature {
  feature_id: string
  nominal_value?: string
  lower?: string
  upper?: string
  unit?: string
  annotation_handle?: string
  target_handle?: string
}

export interface CadExcludedFeature {
  feature_id: string
  /** CAD_ASSOCIATION_UNCERTAIN / CAD_VALUE_OR_UNIT_UNKNOWN / CAD_GEOMETRY_ANNOTATION_CONFLICT … */
  reason: string
}

/** 使用门槛：status != 'ready' 时 features 里的条目才可以被下游引用 */
export interface CadFeatureGate {
  status: 'ready' | 'needs_review' | string
  reason?: string
  features: CadEligibleFeature[]
  excluded: CadExcludedFeature[]
}

export interface CadAssociationState {
  feature_id: string
  feature_sha256: string
  latest_review: DrawingFeatureReview | null
  history_count: number
}

export interface DrawingFeaturesResult {
  version: DrawingVersion
  features: DrawingFeature[]
  /** 原样抽取/对象一致性门槛 */
  inspection_gate: CadFeatureGate
  association_reviews: CadAssociationState[]
  /** 叠加人工关联复核后的使用门槛 */
  review_gate: CadFeatureGate
  review_semantics: string
  semantics: string
}

/** 关联复核记录（public(row)：去掉 feature_snapshot/request_payload） */
export interface DrawingFeatureReview {
  review_id: string
  request_id?: string
  document_id: string
  document_version: number
  feature_id: string
  source_sha256: string
  parser_version: string
  bundle_sha256: string
  feature_sha256: string
  previous_review_id: string | null
  decision: FactDecision
  selected_target: string | null
  reason: string
  reviewer_user_id: string
  reviewer_label: string
  reviewer_roles: string[]
  created_at: string
}

export interface FeatureReviewHistory {
  document_version: number
  feature_id: string
  reviews: DrawingFeatureReview[]
  latest_review: DrawingFeatureReview | null
}

export interface DrawingFeatureReviewInput {
  request_id: string
  document_version: number
  source_sha256: string
  parser_version: string
  bundle_sha256: string
  feature_sha256: string
  previous_review_id?: string | null
  decision: FactDecision
  /** confirmed 必填且必须属于 target_candidates；其它决策必须省略 */
  selected_target?: string | null
  reason: string
}

export interface DrawingRegistrationInput {
  request_id: string
  document_id: string
  title: string
  source_path: string
  source_sha256: string
  provenance: 'synthetic_demo' | 'authorized_external'
  previous_version: number
  /** required-but-nullable：首次登记必须显式传 null */
  previous_source_sha256: string | null
}

export interface DrawingRegistrationResult {
  version: DrawingVersion
  semantics: string
}
