/* ── 我的文件 / 上传管道（ingestion/upload_pipeline.py）────────────────────
   三条必须照实呈现的事实：
     1. `POST /v1/uploads` 是 **raw bytes**（application/octet-stream + 查询参数），
        不是 multipart，也没有别的上传入口；
     2. 解析由**独立 worker 进程**推进（`python -m ingestion.upload_worker`），关闭页面
        不会推进它，所以 worker.alive=false 时必须说「后台处理器未运行」，
        不能把 queued 渲染成「解析中」；
     3. 审批只解除「未复核」闸门；解析波次会建立 chunks 与向量（vector_index='embedded'），
       但未复核内容对检索器不可见。approve 之后 searchable 才可能为 true；
        建索引失败时 vector_index='failed' 且 index_error_code 非空，approve 只会得到
        index_state='no_chunks'（不会把没有索引的文档说成可检索）。
   `indexed`（approve 响应）就是 `searchable`，任一为 false 都不能说「已可检索」。 */

export type UploadJobStatus =
  | 'queued'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'partial_failure'
  | 'cancelled'

export interface UploadWorkerStatus {
  alive: boolean
  last_seen_at: string | null
  alive_seconds: number
  /** 心跳读不出来时的原因码（UPLOAD_WORKER_HEARTBEAT_UNREADABLE）；不是「未运行」的同义词 */
  error?: string
}

/** `POST /v1/uploads` 的 201 返回体（enqueue）：只是**排队成功**，不含解析结果 */
export interface UploadCreateResult {
  upload_id: string
  job_id: string
  filename: string
  media_type: string
  /** 按文件签名**实际**识别出的类型（无签名可读时为 `application/octet-stream`）。
   *  与 `media_type`（按后缀声明）一起返回，上传当刻就能发现内容与扩展名不符。 */
  media_type_detected: string | null
  /** matched / mismatch / no_signature / unreadable / unknown */
  recognition_state: string
  status: UploadJobStatus
  review_required: true
}

/** 列表/详情共有的部分（_item） */
export interface UploadListItem {
  upload_id: string
  job_id: string
  document_id: string
  filename: string | null
  /** **声明**类型：启用插件按后缀声明的那一个（准入由它回答）。 */
  media_type: string | null
  /** **实际**识别：按文件签名读出来的类型。无签名可读（JSON、纯文本）时为
   *  `application/octet-stream`；无法读取时为 null。历史记录没有这个字段 = 未知。 */
  media_type_detected?: string | null
  /** 声明与识别的关系：matched / mismatch / no_signature / unreadable / unknown。
   *  历史记录没有这个字段 = 未知，界面绝不猜成 matched。 */
  recognition_state?: string | null
  provenance: string | null
  /** **队列**状态（不是资产状态） */
  status: UploadJobStatus
  created_at: string | null
  review_state: 'approved' | 'pending_review' | string
  review_required: boolean
  /** 检索器（chunks）非空且已发布才为 true */
  searchable: boolean
  index_state: 'indexed' | 'no_chunks' | 'not_approved' | string
  index_note: string | null
  /** 建索引失败的原因码（UPLOAD_INDEX_FAILED …）；未失败/未尝试时为 null */
  index_error_code: string | null
  /** 索引**事实**：pending（当前代次正在建索引）/ embedded / failed / deferred。
   *  与 `index_state`（可检索性）不是同一件事；`approve` 在 pending 期间一律 409。 */
  vector_index: string
  index_cleanup_error_code?: string | null
  block_count: number
  locator_count: number
  unsupported_features: string[]
}

export interface UploadAnalysis {
  parse_status: string
  adapter?: string
  blocks: number
  locators_written: number
  relations: number
  block_types: Record<string, number>
  unsupported_features: string[]
  quality_findings: string[]
  image_ocr?: {
    total_regions: number
    attempted_regions: number
    recognized_regions: number
    recognized_blocks: number
    skipped_regions: number
    failed_regions: number
    regions: Array<{ page_no: number; bbox: number[]; status: string; reason: string | null; blocks: number }>
    regions_truncated?: boolean
    limits: { max_regions: number; max_regions_per_page?: number; budget_seconds: number; max_pixels: number }
  }
  [key: string]: unknown
}

/** 审批落库的审计块（quality_detail.review_approval），未审批时为 null */
export interface UploadReviewApproval {
  user_id?: string
  display_name?: string
  roles?: string[]
  approved_at?: string
  reason?: string | null
  indexed?: boolean
  block_count?: number
  chunk_count?: number
  [key: string]: unknown
}

export interface UploadDetail extends UploadListItem {
  source_sha256: string
  parser_version: string | null
  page_count: number | null
  collection: string
  analysis: UploadAnalysis
  /** 失败时的原因码 */
  error_code: string | null
  attempt: number
  /** 索引事实：embedded（切片+向量已写入）/ failed（尝试过但失败）/ deferred（无可索引内容） */
  vector_index: string
  vector_index_note: string
  /** 检索器实际读到的 chunks 行数 */
  chunk_count: number
  wave_deadline_seconds: number
  wave_timeouts: number
  /** 已保存的 PDF 页面解析进度；不表示公式或问答索引已经完成。 */
  page_checkpoint?: {
    completed_pages: number
    total_pages: number
    state: 'in_progress' | 'complete' | 'unavailable'
    reused_pages?: number
  } | null
  locator_stores: { contract_blocks: number; page_shaped: number }
  contract_url: string
  approval: UploadReviewApproval | null
  started_at: string | null
  finished_at: string | null
  /** 只有 GET /v1/uploads/{id} 带（with_worker=True） */
  worker?: UploadWorkerStatus
}

/** `POST /v1/uploads/{id}/approve`：detail + indexed（indexed === searchable） */
export interface UploadApproveResult extends Omit<UploadDetail, 'worker'> {
  indexed: boolean
}

export interface UploadListResult {
  uploads: UploadListItem[]
  count: number
  worker: UploadWorkerStatus
}

export interface UploadListParams {
  status?: UploadJobStatus | string
  media_type?: string
  /** ISO-8601 或 epoch 秒；其它格式后端 422 UPLOAD_FILTER_INVALID */
  since?: string
  limit?: number
}

export type UploadProvenance = 'synthetic_demo' | 'authorized_external'
