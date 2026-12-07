import type { ApprovalDecision } from './documents'

/* ── 尺寸核验（datamind/cad_dimensions.py）────────────────────────────────
   任何一条记录都是「本地注册 + 复核 + 使用审批」的模拟结果，**不**是制造授权，也
   **不**是产品质量结论：evaluate 的结果里 authentication_verified /
   formal_drawing_approval / product_quality_conclusion 三个都为 false，UI 必须照实说。 */

export interface DimensionSourceEntry {
  source_path: string
  name: string
  provenance: string
  source_sha256: string
}

export interface DimensionSourceListResult {
  sources: DimensionSourceEntry[]
}

/** 列表只回 id + 当前版本；要读内容必须再取详情 */
export interface DimensionMeasurementHead {
  measurement_id: string
  current_version: number
}

export interface DimensionBindingHead {
  binding_id: string
  current_version: number
}

export interface DimensionMeasurementList {
  measurements: DimensionMeasurementHead[]
  /** true = 后端只回了前 200 条：不得当作全集 */
  truncated: boolean
}

export interface DimensionBindingList {
  bindings: DimensionBindingHead[]
  truncated: boolean
}

/** 审计包裹层：所有尺寸记录都以 {payload, sha256, actor, registered_at} 返回 */
export interface DimensionAuditRecord<T> {
  payload: T
  sha256: string
  actor: { user_id: string; label: string; roles: string[] }
  registered_at: string
}

export interface DimensionMeasurementPayload {
  measurement_id: string
  source: { source_id: string; source_sha256: string; record_version: number; provenance: string }
  part_id: string
  batch_id: string
  operation_no: string
  process_revision: string
  metric: string
  feature_role: string
  method: string
  measured_at: string
  /** 原值文本；null = 源文件里就没有值（unknown unit 等） */
  value: string | null
  unit: string
}

export interface DimensionBindingPayload {
  binding_id: string
  binding_version: number
  document_id: string
  document_version: number
  source_sha256: string
  parser_version: string
  bundle_sha256: string
  feature_id: string
  feature_sha256: string
  target_handle: string
  drawing_id: string
  drawing_revision: string
  part_id: string
  measurement_id: string
  measurement_sha256: string
  measurement_source_sha256: string
  measurement_record_version: number
  batch_id: string
  operation_no: string
  process_revision: string
  metric: string
  feature_role: string
  method: string
  review_id: string
  review_sha256: string
  valid_from: string
  valid_to: string
  registrar_user_id: string
  registrar_roles: string[]
  rationale: string
}

export interface DimensionApprovalPayload {
  approval_id: string
  binding_id: string
  binding_version: number
  review_id: string
  review_sha256: string
  measurement_sha256: string
  binding_sha256: string
  previous_approval_id: string | null
  decision: ApprovalDecision
  reason: string
  approver_user_id: string
  approver_roles: string[]
  created_at: string
}

/** evaluate() 的结论：status='blocked' 时 comparison 必为 null、reason 给出阻断码 */
export interface DimensionEvaluation {
  contract_version: string
  status: 'compared' | 'blocked' | string
  reason: string | null
  comparison: DimensionComparison | null
  evidence: Record<string, unknown>
  /** 后端恒为 false：本地会话不等于外部认证 */
  authentication_verified: boolean
  /** 后端恒为 false：本流程不做图纸正式批准 */
  formal_drawing_approval: boolean
  /** 后端恒为 false：对照结果不是产品质量判定 */
  product_quality_conclusion: boolean
  semantics?: string
  [key: string]: unknown
}

/** 原值与归一值**都要**显示：inch/mm 换算后才有可比性，但原始记录不得被替换 */
export interface DimensionComparison {
  status: 'within_annotation_range' | 'outside_annotation_range' | string
  measurement_original: { value: string | null; unit: string }
  annotation_original: { raw: string; lower: string; upper: string; unit: string }
  normalized_mm: { measurement: string; lower: string; upper: string }
  annotation_handle: string
  target_handle: string
}

export interface DimensionMeasurementResult {
  measurement: DimensionAuditRecord<DimensionMeasurementPayload>
}

export interface DimensionBindingResult {
  binding: DimensionAuditRecord<DimensionBindingPayload>
  approvals: DimensionAuditRecord<DimensionApprovalPayload>[]
  current_result: DimensionEvaluation
  authentication: { verified: boolean; scope: string }
}

/** `POST /v1/dimensions/bindings` 只回新登记的绑定，**不含**审批链与当前结论
    （那些要 GET 详情才有），所以不能复用 DimensionBindingResult。 */
export interface DimensionBindingRegistrationResult {
  binding: DimensionAuditRecord<DimensionBindingPayload>
}

export interface DimensionApprovalResult {
  approval: DimensionAuditRecord<DimensionApprovalPayload>
}

/** 一次对照的持久化记录；replay=true 表示这次是**重放**既有记录而不是新算的 */
export interface DimensionComparisonRecord extends DimensionAuditRecord<DimensionComparisonPayload> {
  record_sha256: string
  replay: boolean
}

export interface DimensionComparisonPayload {
  comparison_id: string
  evaluation: Record<string, unknown>
  result: DimensionEvaluation
  authentication: { verified: boolean; scope: string }
}

/** 对照历史的一行：只给结论与绑定版本，细节要按 comparison_id 重放 */
export interface DimensionComparisonSummary {
  comparison_id: string
  binding_version: number
  status: string
  reason: string | null
  comparison: DimensionComparison | null
  registered_at: string
  record_sha256: string
}

export interface DimensionComparisonHistory {
  comparisons: DimensionComparisonSummary[]
  /** null = 没有更多；否则作为下一次 offset */
  next_offset: number | null
}

export interface DimensionMeasurementInput {
  request_id: string
  measurement_id: string
  source_path: string
  source_sha256: string
  provenance: 'synthetic_demo' | 'authorized_external'
  previous_version: number
  /** 后端是 required-but-nullable：首次登记必须显式传 null，省略会 422 */
  previous_sha256: string | null
}

export interface DimensionBindingInput {
  request_id: string
  binding_id: string
  previous_version: number
  /** required-but-nullable：首次登记必须显式传 null */
  previous_sha256: string | null
  document_id: string
  document_version: number
  source_sha256: string
  bundle_sha256: string
  feature_id: string
  feature_sha256: string
  target_handle: string
  measurement_id: string
  measurement_record_version: number
  measurement_sha256: string
  review_id: string
  review_sha256: string
  valid_from: string
  valid_to: string
  rationale: string
}

export interface DimensionApprovalInput {
  request_id: string
  binding_version: number
  binding_sha256: string
  /** required-but-nullable：链尾为空时必须显式传 null */
  previous_approval_id: string | null
  decision: ApprovalDecision
  reason: string
}

export interface DimensionComparisonInput {
  request_id: string
  binding_version: number
  binding_sha256: string
}
