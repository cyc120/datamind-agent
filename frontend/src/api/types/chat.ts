import type { AuthorityRule } from './authority'
import type { DocumentFact } from './documents'

// 后端接口与证据图的数据结构（与 datamind/api.py、agent.py 对齐）

export type RouteMode = 'auto' | 'sql' | 'rag' | 'industrial'

export interface DocumentRef {
  document_id: string
  document_version: number
  source_sha256: string
  parser_version: string
}

export interface Scope {
  database_sources?: string[]
  document_collections?: string[]
  document_refs?: DocumentRef[]
}

export interface ChatPayload {
  question: string
  mode?: RouteMode
  scope?: Scope
  /** 会话归属：后端把它写进 runs.conversation_id（见 datamind/sessions.py）。
      仅在确有活动会话时下发——不传与传 null 在契约上都等于「不属于任何会话」。 */
  conversation_id?: string
  /** 多轮上文：**只在非空时下发**。形状与长度上限由 `sql_engine.normalize_history`
      校验（20 条 / 单条 2000 字符 / 合计 8000 字符），前端按同一套常量裁剪，
      见 components/chat/history.ts。不传与传 `[]` 在契约上等价。 */
  history?: { role: 'user' | 'assistant'; content: string }[]
}


export interface TraceEvent {
  event_id: string
  run_id: string
  event_type: string
  agent_name: string
  status: 'succeeded' | 'running' | 'warning' | 'failed'
  started_at: string
  input_summary: Record<string, any>
  output_summary: Record<string, any>
  error_code: string | null
  tool_name: string | null
}

export type RunStatus =
  | 'COMPLETED'
  | 'ABSTAINED'
  | 'FAILED_WITH_EVIDENCE'
  | 'NEEDS_CLARIFICATION'

export interface SqlResult {
  sql?: string
  columns?: string[]
  rows?: any[][]
  row_count?: number
  elapsed_ms?: number
  source_id?: string
  source_snapshot_id?: string
  validator_findings?: string[]
  [key: string]: any
  /** 语义校验：executed ≠ semantically_verified（弱契约下后者为假）。 */
  executed?: boolean
  semantically_verified?: boolean
  verification_contract?: string
  verification_reasons?: string[]
}

/** 引用的来源块（后端 source_blocks 的逐块定位） */
export interface CitationSourceBlock {
  block_id?: string
  page_no?: number
  bbox?: number[]
  ocr_confidence?: number | null
  formula_latex?: string | null
  [key: string]: any
}

export interface Citation {
  chunk_id: string
  document_id: string
  title?: string
  /** 后端真实返回的原文摘录字段（旧数据的兜底字段见 excerpt / text） */
  quote?: string
  text?: string
  excerpt?: string
  /** 后端真实返回的页码区间；page_no 是旧数据的单页兜底 */
  page_start?: number
  page_end?: number
  page_no?: number
  section_path?: string[]
  source_blocks?: CitationSourceBlock[]
  /** 这条证据是否含机器识别文字，**三态**：true=含 OCR/公式识别（未经人工核对）、
   *  false=有块级身份且无识别痕迹、null/缺失=未知（不得当成「已核对」）。
   *  服务端 `datamind/rag_engine.py::_ocr_provenance`；渲染见 `chat/citationHonesty.ts`。 */
  contains_unverified_ocr?: boolean | null
  /** 相对路径：'/v1/documents/{id}/file?...' 与 '/v1/documents/{id}/pages/{n}?...' */
  source_url?: string
  page_url?: string
  document_version?: number
  locator?: any
  [key: string]: any
}

export interface RagResult {
  citations?: Citation[]
  claims?: any[]
  retrieval?: any
  answer_coverage?: any
  [key: string]: any
}

/* ── 工业跨源核验（mode: 'industrial' → output_summary.industrial_result）──
   下面每个字段名都对着 127.0.0.1:8000 的真实响应核过一遍：
   2026-09 A102 工序 30 那次运行的 10 行 rows / 17 条 facts 都在。 */

/** rows[].issues[]：冲突双方原值都保留在这里，前端两方都要显示 */
export interface IndustrialIssue {
  /** value_conflict / version_overlap / unit_or_value / report_gap / measurement_context … */
  kind: string
  /** unresolved / needs_review / insufficient_evidence / resolved_by_authority … */
  status: string
  /** NO_REGISTERED_AUTHORITY_RULE / UNKNOWN_UNIT / REPORT_MISSING_OR_AMBIGUOUS … */
  reason?: string
  /** 冲突双方原值。有值时必须并陈，不允许只显示一侧 */
  left_value?: string | number | null
  right_value?: string | number | null
  fact_ids?: string[]
  authority_rule_ids?: string[]
  [key: string]: any
}

/** rows[].rules[]：本行实际套用的规则（rule_id 可查，版本可复现） */
export interface IndustrialRule {
  rule_id: string
  rule_version?: string
  /** inclusive_temperature_range 等判据会带结论 */
  passed?: boolean
  expression?: string
  conversion?: string
  left_value?: string | number | null
  right_value?: string | number | null
  event_id?: string
  [key: string]: any
}

/** 核验表的一行 = 一条 measurement 的跨源核验结论 */
export interface IndustrialRow {
  batch_id: string
  part_id: string
  produced_at: string
  recorded_revision: string | null
  applicable_revision: string | null
  measurement_id: string
  operation_no: string
  metric: string
  /** 数据库实测值与其原始单位 */
  value: string | number
  unit: string
  /** 归一值可能为 null（UNKNOWN_UNIT 那类未消解的情况） */
  normalized_value: string | number | null
  normalized_unit: string | null
  measured_at: string
  method: string
  quality_id: string | null
  report_id: string | null
  quality_method: string | null
  /** 质检报告侧的原值，用来和 value 对照 */
  report_value?: string | number | null
  report_unit?: string | null
  report_fact_id?: string | null
  requirement_fact_id?: string | null
  compliance: string
  agreement: string
  issues: IndustrialIssue[]
  rules: IndustrialRule[]
  [key: string]: any
}

export interface IndustrialSummary {
  batch_count: number
  measurement_count: number
  /** 超限 measurement_id */
  out_of_range: string[]
  /** 存在来源冲突（agreement === 'unresolved'）的 measurement_id */
  conflicts: string[]
  /** 已被已登记权威规则裁决的 measurement_id */
  authority_resolved: string[]
  /** 需人工复核的 measurement_id */
  needs_review: string[]
}

export interface IndustrialResult {
  kind: string
  status: string
  answer: string
  /** { part_id, operation_no, start, end, month, metric } */
  scope?: Record<string, any>
  rule_version?: string
  authority_version?: string
  /** { dataset_version, seed_sha256, pdf_sha256, provenance } */
  dataset?: Record<string, any>
  summary?: IndustrialSummary
  rows?: IndustrialRow[]
  facts?: any[]
  sql_rows?: any[]
  sql?: string
  bound_params?: any[]
  sql_hash?: string
  source_snapshot_id?: string
  elapsed_ms?: number
  model_used?: boolean
  partial?: boolean
  [key: string]: any
}

export interface FinalResult {
  run_id: string
  status: RunStatus
  answer: string
  confidence_level: string
  error_code?: string | null
  sql_result?: SqlResult
  rag_result?: RagResult
  industrial_result?: IndustrialResult
  /** 跨源核验结果。流式接口与历史接口都会原样带上；当前只做透传，页面尚未渲染。 */
  cross_source_result?: Record<string, any>
  /** 服务端**实际**交给模型的历史上文轮数（0 = 这次没走向量生成的路径，不等于「用户没问过」）。 */
  turns_used?: number
  /** 「需要澄清」的结构化缺项（仅**实时**响应带；回放的结果里没有这四个键）。 */
  clarification_contract_version?: string
  clarification_missing_slots?: string[]
  clarification_candidates?: Record<string, string[]>
  clarification_slot_questions?: Record<string, string>
}

export type NodeType =
  | 'SQLQuery'
  | 'SQLRow'
  | 'Claim'
  | 'Document'
  | 'Chunk'
  | 'DocumentFact'
  | 'VerificationCheck'
  | 'ConflictRecord'
  | 'AuthorityRule'

export interface EvidenceNode {
  evidence_id: string
  run_id: string
  node_type: NodeType
  ref_key: string
  payload: any
  created_at?: string
}

export type EdgeType = 'derived_from' | 'supports' | 'retrieved_from' | 'resolved_by'

export interface EvidenceEdge {
  edge_id?: string
  run_id: string
  src_evidence_id: string
  dst_evidence_id: string
  edge_type: EdgeType
}

export interface Claim {
  claim_id: string
  run_id: string
  text: string
  status: string
  evidence_ids: string[]
  confidence_level: string
  verification: any
}

export interface EvidenceGraph {
  nodes: EvidenceNode[]
  edges: EvidenceEdge[]
  claims: Claim[]
}

/** 聊天界面里的一条消息（用户或助手） */
export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  /** stopped = 用户主动停止生成（**不是**失败）；error = 运行失败 */
  status?: 'running' | 'done' | 'error' | 'stopped'
  thinking?: TraceEvent[]
  /** 服务端记录的本次运行开始时间（历史回放有，实时结果没有）。 */
  startedAt?: string
  /** 本机记录的提问时间（仅当服务端没给时间时用；显示时会标出来源）。 */
  localAt?: number
  /**
   * 逐字生成的**草稿**（仅在服务端发 `answer.delta` 时有值）。
   * 终态事件一到就清掉、以正文为准——草稿不是答案，见 `chat/answerDraft.ts`。
   */
  draft?: string
  /** 草稿是否因为过长被截断（截断了要在界面上说出来）。 */
  draftTruncated?: boolean
  /** 本次请求实际带上的上文消息条数（客户端自己的记录，配合服务端的 turns_used 一起看）。 */
  historySent?: number
  /** 服务端这次实际交给模型的上文轮数（`turns_used`）。 */
  turnsUsed?: number
  /** RAG 路线：检索+生成耗时（SQL 的耗时在 sqlResult.elapsed_ms 里）。 */
  ragElapsedMs?: number
  /** 这次回答要求补充信息（只在实时响应里拿得到，见 chat/clarification.ts）。 */
  clarification?: import('../../components/chat/clarification').ClarificationContract
  /** 历史会话里按需读取运行过程：读取中 / 读取失败的原因（见 chat/traceRestore.ts） */
  traceLoading?: boolean
  traceError?: string
  sqlResult?: SqlResult
  citations?: Citation[]
  /** 工业核验结果：核验表的数据源，渲染在答案正文下方 */
  industrialResult?: IndustrialResult
  runStatus?: RunStatus
  confidence?: string
  error?: string
  runId?: string
  /** status==='stopped' 时为 true：用户主动停止生成（模板据此渲染「已停止」说明） */
  stopped?: boolean
  /** 只记在用户消息上：那次提问用的模式与限定文件（「重新生成」必须用它重跑） */
  request?: { question: string; mode: string; documentRefs?: DocumentRef[] } | null
}

/* ── 会话（服务端实现见 datamind/sessions.py）──────────────────────────────
   后端**没有** messages 表：一次问答就是 runs 里的一行（question / answer /
   status / started_at），runs.conversation_id 把它挂到会话上。所以下面
   SessionMessage 是「一个 run 一条」，前端渲染时摊平成用户气泡 + 助手气泡。 */

/** GET /v1/sessions 列表项 */
export interface SessionSummary {
  session_id: string
  title: string
  created_at: string
  updated_at: string
  /** 该会话下的 run 数（后端子查询得出） */
  run_count?: number
  /** 最近一次提问，用于列表副标题/悬停提示 */
  last_question?: string | null
}

/** 会话详情里的转写单元：一个 run 一条，不是一条聊天消息 */
export interface SessionMessage {
  run_id: string
  question: string
  answer?: string | null
  status?: string | null
  confidence_level?: string | null
  started_at?: string | null
}

export interface SessionListResult {
  sessions: SessionSummary[]
  limit: number
  offset: number
  has_more: boolean
}

export interface SessionDetail {
  session: SessionSummary
  messages: SessionMessage[]
}

/** 历史会话的富内容单元：一个 run 一条，`result` 就是流式接口最后那份 `final`。
    `result` 为 null = 该 run 没走到终态事件（仍在跑，或早于事件落库），不是错误。 */
export interface SessionRunResult {
  run_id: string
  result: FinalResult | null
}

/** GET /v1/sessions/{id}/results：按 run 分页、**最近优先**（与 detail.messages 相反） */
export interface SessionResultsPage {
  session_id: string
  results: SessionRunResult[]
  limit: number
  offset: number
  has_more: boolean
}

/* ── 运行记录（GET /v1/runs，后端 datamind/api.py::list_runs）────────────────
   历史 run 在会话功能之前就存在，那时 conversation_id 从未被写入过，因此
   `conversation_id` 为 null 是**正常且必须如实呈现**的状态（UI 显示「未归属会话」），
   不能把它当成错误、也不能替它猜一个会话。 */

export interface RunSummary {
  run_id: string
  /** null = 该 run 早于会话功能，从未归属任何会话 */
  conversation_id?: string | null
  question: string
  status: RunStatus | string
  confidence_level?: string | null
  started_at: string
  ended_at?: string | null
}

export interface RunListResult {
  runs: RunSummary[]
  limit: number
  offset: number
  has_more: boolean
}

/** GET /v1/runs/{run_id}：后端 `SELECT *`，故除下列已知列外还可能有 plan/versions 等。 */
export interface RunDetail extends RunSummary {
  answer?: string | null
  plan?: any
  versions?: any
}

/* ══════════════════════════════════════════════════════════════════════════
   以下六个视图的接口契约（模型接入 / 字段复核 / 来源权威规则 / 图纸与实体 /
   尺寸核验 / 我的文件）。

   约定：字段名**照抄后端 JSON**，不重命名、不脑补默认值。后端视图里没有的键这里
   就不声明；声明成可空（`| null`）的键必须由 UI 显示为「未知/缺失」，而不是回落到
   一个看起来正常的值——那正是本仓库反复强调的「不要把没证明的事说成证明了」。
   ══════════════════════════════════════════════════════════════════════════ */


/* ── 身份（GET /v1/auth/me；仅 CSRF 缓存用，其余界面不依赖登录）────────────
   `user` 为 null = 匿名（此时 csrf_token 也是 null）。角色：viewer|reviewer|approver|admin，
   admin 通过一切角色闸门；默认拒绝的中间件对未列入公开清单的路由一律要求身份。 */
export type UserRole = 'viewer' | 'reviewer' | 'approver' | 'admin'

export interface AuthUser {
  user_id: string
  username?: string | null
  display_name: string
  roles: UserRole[] | string[]
  [key: string]: unknown
}

export interface AuthMe {
  user: AuthUser | null
  csrf_token: string | null
}
