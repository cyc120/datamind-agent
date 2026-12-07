import type { ApprovalDecision } from './documents'

/* ── 来源权威规则（datamind/authority.py）──────────────────────────────────
   权威**只来自显式登记**：绝不能因为来源叫「质检报告」就默认它更权威。规则一经激活
   即不可改（只追加事件），所以 UI 展示的每条规则都必须带 payload_valid 一起显示——
   payload_valid=false 表示登记内容与哈希对不上，整份注册表都要按无效处理。 */

export interface AuthorityScope {
  part_id: string
  operation_no: string
  batch_id: string
  measurement_id: string
  metric: string
  method: string
}

export interface AuthorityDatasetRef {
  dataset_version: string
  seed_sha256: string
  pdf_sha256: string
}

/** 报告侧依据：把一条已复核+已批准的事实绑定成权威裁决的依据 */
export interface AuthorityReportBinding {
  document_id: string
  document_version: number
  source_sha256: string
  parser_version: string
  fact_id: string
  payload_sha256: string
  review_id: string | null
  approval_id: string | null
}

export interface AuthorityContext {
  dataset: AuthorityDatasetRef
  scope: AuthorityScope
  production_row_sha256: string
  report: AuthorityReportBinding
}

export interface AuthorityBasis {
  document_id: string
  document_version: number
  source_sha256: string
  page_no: number
}

export interface AuthorityRulePayload {
  version: string
  context: AuthorityContext
  /** 裁决成「以哪一侧为准」；两侧原值都必须并陈，不允许只显示胜方 */
  selected_source: 'production' | 'report'
  valid_from: string
  valid_to: string
  basis: AuthorityBasis
  rationale: string
}

export interface AuthorityRule {
  rule_id: string
  request_id: string
  creator_user_id: string
  creator_label: string
  creator_roles: string[]
  payload: AuthorityRulePayload
  payload_sha256: string
  created_at: string
  request_payload?: Record<string, unknown>
  /** 下列字段只有 GET /v1/authority/rules（LEFT JOIN 最新事件）才带 */
  event_id?: string | null
  decision?: ApprovalDecision | null
  actor_user_id?: string | null
  actor_label?: string | null
  /** 最新激活事件里的理由（列名是 activation_reason，不是 reason） */
  activation_reason?: string | null
  /** false = 登记载荷与哈希不一致：本条不可作为权威依据 */
  payload_valid?: boolean
}

export interface AuthorityEvent {
  event_id: string
  request_id: string
  rule_id: string
  previous_event_id: string | null
  decision: ApprovalDecision
  actor_user_id: string
  actor_label: string
  actor_roles: string[]
  reason: string
  request_payload: Record<string, unknown>
  created_at: string
}

/** GET /v1/authority/candidates 的候选项：只列**未消解**的冲突，原值两侧都给 */
export interface AuthorityCandidate {
  context: AuthorityContext
  /** 提交时必须原样回传；服务端会重算并在不一致时 409 AUTHORITY_CONTEXT_CHANGED */
  candidate_sha256: string
  production_value: string | number
  production_unit: string
  report_value: string | number | null
  report_unit: string | null
  produced_at: string
  basis_suggestion: AuthorityBasis
  valid_from: string
  valid_to: string
  /** false = 报告侧事实尚未通过正式审批：此时**不能**登记规则（409 APPROVED_FIELD_REQUIRED） */
  eligible: boolean
}

export interface AuthorityRuleInput {
  request_id: string
  question: string
  measurement_id: string
  candidate_sha256: string
  selected_source: 'production' | 'report'
  valid_from: string
  valid_to: string
  basis: AuthorityBasis
  rationale: string
}

export interface AuthorityEventInput {
  request_id: string
  previous_event_id?: string | null
  decision: ApprovalDecision
  reason: string
}
