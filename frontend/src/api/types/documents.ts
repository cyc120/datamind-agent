/* ── 字段复核（GET /v1/documents*，datamind/api.py + field_store.py）──────────
   ⚠ 命名陷阱（必须显式映射，绝不能靠字段名相同就想当然）：
     * 列表 GET /v1/documents 里叫 **doc_version** 和 **sha256**；
     * 事实 GET /v1/documents/{id}/facts 里**同一个值**叫 **document_version**
       和 **source_sha256**。
   两边是同一行 document_assets 的两套别名，前端做类型映射时要写清楚，否则会出现
   「列表点进去版本对不上」的假冲突。 */

export interface DocumentSummary {
  document_id: string
  title: string
  collection: string
  file_type: string
  /** 来源类型（knowledge_base / upload …）；upload 行未过审前不可检索 */
  origin: string
  page_count: number | null
  /** 列表口径的版本号（事实接口叫 document_version） */
  doc_version: number
  /** 列表口径的来源哈希（事实接口叫 source_sha256） */
  sha256: string
  quality_score: number | null
  quality_detail: DocumentQualityDetail | null
  parser_version: string | null
  /** 派生事实：只有它为 true 才代表**检索器真的读得到** */
  searchable: boolean
  index_state: 'indexed' | 'no_chunks' | 'not_approved' | string
  /** 不可检索的原因码（UPLOAD_NOT_APPROVED / UPLOAD_HAS_NO_CHUNKS …），可检索时为 null */
  index_note: string | null
}

export interface DocumentListResult {
  documents: DocumentSummary[]
}

/** 解析质量明细：这里只声明 UI 真要读的两块，其余原样保留不解释 */
export interface DocumentQualityDetail {
  /** parse_contract 摘要（unsupported_features 说明「格式承载不了定位器」这类已声明的缺口） */
  parse_contract?: ParseContractSummary | null
  /** 事实抽取质量（facts 接口的 quality 就是这一块） */
  fact_extraction?: FactExtractionQuality | null
  [key: string]: unknown
}

export interface ParseContractSummary {
  /** 解析器**已声明**不支持的要素；空数组 ≠ 「全支持」，只说明没声明缺口 */
  unsupported_features?: string[]
  [key: string]: unknown
}

export interface FactExtractionQuality {
  extraction_version?: string
  fact_count: number
  /** 未能定位/无法通过校验的候选条数 */
  unresolved?: number
  arithmetic_checks?: FactArithmeticCheck[]
  approval_status?: string
  /** 抽取口径说明（例如「仅显式扫描单元格，实体 ID/批次/有效期未知」） */
  scope?: string
  [key: string]: unknown
}

export interface FactArithmeticCheck {
  entity_name?: string
  block_id?: string
  row?: number
  check: string
  /** passed / mismatch */
  status: string
  computed_percent?: string | null
  source_percent?: string | null
  /** 后端明说「未独立验证」时 UI 就不能声称已核验 */
  semantic_verification?: string
  [key: string]: unknown
}

/** 事实的逐块定位：每条引用都绑定 block_content_hash + 页框，任一项对不上该事实就不返回 */
export interface FactEvidenceRef {
  /** entity / header / value / lower / upper */
  role?: string
  field?: string
  field_value?: string
  block_id?: string
  page_no?: number
  /** [x0,y0,x1,y1]，坐标系见 coordinate_system（pdf_points） */
  bbox?: number[]
  page_size?: number[]
  coordinate_system?: string
  source_sha256?: string
  block_content_hash?: string
  [key: string]: unknown
}

export type FactDecision = 'confirmed' | 'rejected' | 'needs_review'
export type ApprovalDecision = 'approved' | 'rejected' | 'revoked'
/** not_approved=没有审批 · stale=有审批但绑的不是当前审查版本 · 其余为最后一次审批结论 */
export type FactFormalApprovalStatus = 'not_approved' | 'stale' | ApprovalDecision

export interface FactReviewRecord {
  review_id: string
  request_id?: string
  document_id: string
  fact_id: string
  document_version: number
  source_sha256: string
  parser_version: string
  /** 被审查事实的载荷哈希：审查结论只对这一份载荷有效 */
  payload_sha256: string
  previous_review_id: string | null
  decision: FactDecision
  reviewer_label: string
  reviewer_user_id: string
  reviewer_roles: string[]
  reason: string
  created_at: string
}

export interface FactApprovalRecord {
  approval_id: string
  request_id?: string
  document_id: string
  fact_id: string
  document_version: number
  source_sha256: string
  parser_version: string
  payload_sha256: string
  /** 审批必须绑一条「已确认」的人工复核 */
  review_id: string
  previous_approval_id: string | null
  decision: ApprovalDecision
  approver_label: string
  approver_user_id: string
  approver_roles: string[]
  reason: string
  created_at: string
}

/**
 * 一条事实（后端 fact payload + 当前复核/审批投影）。
 * 抽取器不同、fact_kind 不同，字段会少一些，所以业务字段可选；但 payload_sha256 /
 * latest_review / latest_approval / formal_approval_status 一定存在——UI 的「已复核/
 * 已批准」只允许看这三个，不允许看 approval_status（那是**源文件自己写的**声明）。
 */
export interface DocumentFact {
  fact_id: string
  document_id: string
  document_version: number
  source_sha256: string
  parser_version: string
  extraction_version: string
  payload_sha256: string
  fact_kind?: 'measurement' | 'requirement' | string
  entity_name?: string | null
  entity_id?: string | null
  entity_type?: string | null
  metric?: string | null
  method?: string | null
  raw_header?: string | null
  raw_value?: string | null
  raw_unit?: string | null
  normalized_value?: string | null
  normalized_unit?: string | null
  normalized_range?: { min: string; max: string; min_inclusive: boolean; max_inclusive: boolean } | null
  operation_no?: string | null
  batch_id?: string | null
  measurement_id?: string | null
  source_revision?: string | null
  valid_from?: string | null
  valid_to?: string | null
  /** **源文件自己声明的**审批状态（已批准/未批准/unknown），不是本系统的审批结论 */
  approval_status?: string | null
  verification_status?: string | null
  evidence_refs: FactEvidenceRef[]
  ocr_confidence?: number | null
  /** 该载荷哈希下最后一次本地复核；没有则 null */
  latest_review: FactReviewRecord | null
  /** 该载荷哈希下最后一次本地审批；没有则 null */
  latest_approval: FactApprovalRecord | null
  formal_approval_status: FactFormalApprovalStatus
  [key: string]: unknown
}

/**
 * 「钉住版本」查询参数：version + sha256 **必须成对**给出。
 * 后端对「只给一个」返回 422 DOCUMENT_SELECTION_INVALID，对「给了但与当前行不一致」
 * 返回 409 DOCUMENT_SELECTION_CHANGED——这是**故意**的：宁可 4xx/裂图，也不能在
 * 声称「第 N 版」的框里渲染当前版本的字节。两个都不给 = 读当前版本。
 */
export interface DocumentSelection {
  version?: number | null
  sha256?: string | null
}

export interface DocumentFactsResult {
  document_id: string
  /** ⚠ 与列表的 doc_version 是同一个值（见上文命名陷阱） */
  document_version: number
  /** ⚠ 与列表的 sha256 是同一个值 */
  source_sha256: string
  parser_version: string
  facts: DocumentFact[]
  /** 后端已校验过定位器的事实条数（= facts.length） */
  fact_count: number
  quality: FactExtractionQuality | null
}

/** 复核/审批提交后的字段投影：只包含三个键，其余状态由调用方自行重读 */
export interface FactFieldState {
  latest_review: FactReviewRecord | null
  latest_approval: FactApprovalRecord | null
  formal_approval_status: FactFormalApprovalStatus
}

export interface FactReviewHistoryResult {
  reviews: FactReviewRecord[]
  /** 后端自带的语义说明：本地抽取保真度复核，与源权威/冲突消解无关 */
  semantics: string
}

export interface FactApprovalHistoryResult {
  approvals: FactApprovalRecord[]
  semantics: string
}

export interface FactReviewSubmitResult {
  review: FactReviewRecord
  field_state: FactFieldState | null
  semantics: string
}

export interface FactApprovalSubmitResult {
  approval: FactApprovalRecord
  field_state: FactFieldState | null
  semantics: string
}

/**
 * `POST .../reviews` 请求体（后端 FactReviewRequest，extra=forbid：多一个键就是 422）。
 * `reviewer_label` 若传，必须与当前登录身份一致，否则 422 REVIEWER_IDENTITY_SERVER_OWNED。
 */
export interface FactReviewInput {
  request_id: string
  document_version: number
  source_sha256: string
  parser_version: string
  payload_sha256: string
  previous_review_id?: string | null
  decision: FactDecision
  reviewer_label?: string | null
  reason: string
}

/** `POST .../approvals` 请求体（后端 FactApprovalRequest）。审批人不得复核自己的复核记录。 */
export interface FactApprovalInput {
  request_id: string
  document_version: number
  source_sha256: string
  parser_version: string
  payload_sha256: string
  review_id: string
  previous_approval_id?: string | null
  decision: ApprovalDecision
  reason: string
}
