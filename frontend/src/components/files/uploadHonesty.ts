import type { UploadDetail, UploadProvenance, UploadWorkerStatus } from '../../api/types'

/**
 * 我的文件（/v1/uploads）的**唯一**诚实文案与本地预检实现。
 *
 * WHY 单独一个 .ts，而不是散在各个 .vue 里：
 *   「待复核 / 已解析但尚未建立问答索引 / 后台处理器未运行 / 轮询已达上限 / 复核通过」
 *   这些句子是本屏的诚实契约 —— 列表行、本批上传行、详情块必须说**同一句话**。
 *   一旦它们分散在三个模板里，迟早会漂移成「一处说已建立索引、另一处说暂不可问答」，
 *   那正是本仓库反复强调的失败模式（渲染了值，却丢掉了它的前提）。
 *
 * 服务端事实（ingestion/upload_pipeline.py、datamind/file_uploads.py）：
 *   1. 唯一上传入口是 `POST /v1/uploads?filename=&provenance=`，**raw bytes**，
 *      Content-Type: application/octet-stream，**不是** multipart；退役的
 *      `/v1/files/uploads` + `/v1/files/jobs` 两步家族不再使用；
 *   2. 解析只由独立 worker（`python -m ingestion.upload_worker --watch`）推进，
 *      没有任何 HTTP 路由会推进它，所以 `queued` + `worker.alive=false` 必须说
 *      「后台处理器未运行」，**不能**渲染成「解析中」；
 *   3. 审批只解开复核闸门。解析波次会建立切片与向量（vector_index='embedded'），但未复核
 *      内容对检索器不可见；approve 之后 `searchable` 才可能为 true。建索引失败时
 *      vector_index='failed'、index_error_code 非空，此时 approve 只会得到
 *      index_state='no_chunks' —— 那时**不能说**「复核已通过、可用于问答」。
 *   4. `vector_index='pending'`（当前代次正在建索引）时服务端 approve 一律 409
 *      `UPLOAD_INDEX_IN_PROGRESS`，所以界面**不得**提供那个必然失败的按钮；
 *      `failed` 则相反，服务端允许复核并回报 `indexed=false`。
 */

/* ── 服务端硬约束：与 datamind/file_uploads.py::UPLOAD_LIMITS 一一对应 ──────
   本地先检一遍只是为了让用户少等一个往返；服务端仍会独立按同一组上限拒绝
   （UPLOAD_TOO_LARGE / UPLOAD_EMPTY），所以这里的数字改了就必须同步。 */
export const MIB = 1024 * 1024

export const ALLOWED_SUFFIXES = ['.dxf', '.json', '.docx', '.pptx', '.xlsx', '.pdf',
  '.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp', '.webp', '.gif'] as const
export type AllowedSuffix = (typeof ALLOWED_SUFFIXES)[number]

export const SIZE_LIMITS: Record<string, number> = {
  '.dxf': 8 * MIB,
  '.json': 1 * MIB,
  '.docx': 16 * MIB,
  '.pptx': 16 * MIB,
  '.xlsx': 16 * MIB,
  '.pdf': 32 * MIB,
  // 图片：A4 300dpi 的 PNG/JPEG 扫描件在 16 MiB 内；TIFF 未压缩时常超，故与服务端一致留 32 MiB。
  '.png': 16 * MIB,
  '.jpg': 16 * MIB,
  '.jpeg': 16 * MIB,
  '.tif': 32 * MIB,
  '.tiff': 32 * MIB,
  '.bmp': 16 * MIB,
  '.webp': 16 * MIB,
  '.gif': 16 * MIB,
}

/** 每批最多 20 个文件（超出部分本地拦下，绝不悄悄丢弃）。 */
export const MAX_BATCH_FILES = 20

/** 上传并发上限：2。服务端另有 UPLOAD_SLOTS=4 的流式信号量，客户端不必更激进。 */
export const MAX_CONCURRENT_UPLOADS = 2

/** 轮询：每 1.5s 一次 `GET /v1/uploads/{id}`，最多 120 次（≈3 分钟）。 */
export const POLL_INTERVAL_MS = 1500
export const POLL_MAX_ATTEMPTS = 120

/** <input type="file"> 的 accept：只放行接口真正接受的后缀。 */
export const ACCEPT_ATTR = ALLOWED_SUFFIXES.join(',')

/** `.dwg` 由**服务端内容/后缀检测**以 415 CAD_DWG_CONVERTER_UNAVAILABLE 拒绝；
 *  这里先在本地拦下，省一次往返，但错误码映射里同样保留该码（检测在服务端）。 */
export const DWG_LOCAL_MESSAGE = 'DWG 需要外部转换器，暂不支持'

export const PROVENANCE_OPTIONS: { value: UploadProvenance; label: string; hint: string }[] = [
  {
    value: 'synthetic_demo',
    label: '合成演示来源（synthetic_demo）',
    hint: '仓库自带的合成/演示数据',
  },
  {
    value: 'authorized_external',
    label: '授权外部来源（authorized_external）',
    hint: '确认已有外部授权才可选；服务端按所选值登记，不会替你判断',
  },
]

/* ── 状态枚举（队列语义）────────────────────────────────────────────────────
   文案是冻结的：queued 排队中 / running 解析中 / succeeded 已入库（待复核）/
   failed 失败 / partial_failure 部分失败 / cancelled 已取消。未知取值原样带出，
   绝不吞成空白。 */
export const UPLOAD_STATUS_LABELS: Record<string, string> = {
  queued: '排队中',
  running: '解析中',
  succeeded: '已入库（待复核）',
  failed: '失败',
  partial_failure: '部分失败',
  cancelled: '已取消',
}

export const UPLOAD_STATUS_OPTIONS: { value: string; label: string }[] = Object.entries(
  UPLOAD_STATUS_LABELS,
).map(([value, label]) => ({ value, label }))

/** 终态：只有这四个可以让轮询停下来；其余一律「仍在处理中」。 */
export const TERMINAL_STATUSES = ['succeeded', 'failed', 'partial_failure', 'cancelled']

export function isTerminal(status?: string | null): boolean {
  return typeof status === 'string' && TERMINAL_STATUSES.includes(status)
}

export function statusLabel(status?: string | null): string {
  if (!status) return '未知状态'
  return UPLOAD_STATUS_LABELS[status] ?? `未知状态：${status}`
}

export type RowTone = 'ok' | 'warn' | 'bad' | 'muted'

export function statusTone(status?: string | null): RowTone {
  if (status === 'succeeded') return 'ok'
  if (status === 'partial_failure') return 'warn'
  if (status === 'failed') return 'bad'
  if (status === 'cancelled') return 'muted'
  // queued / running 都**不是**成功：running 只说明有人领取了，queued 只是排队。
  return 'muted'
}

/* ── 文件识别：声明类型 vs 实际识别 ─────────────────────────────────────────
   一个文件类型有**两个**答案，界面必须分开说，不能合成一句「文件类型」：
   `media_type` 是**声明**（启用插件按后缀声明，准入由它回答），
   `media_type_detected` 是**实际识别**（按文件签名读出来的字节结论）。
   服务端在入队时读一次 1 KiB 头并把两者与关系一起存下
   （ingestion/upload_pipeline.py::_recognition → datamind/parse_contract.py::classify_recognition），
   所以列表、详情与解析分析读到的是同一份事实。 */
export const RECOGNITION_LABELS: Record<string, string> = {
  matched: '与声明类型一致',
  mismatch: '与声明类型不一致：文件内容与扩展名不符',
  no_signature: '该格式没有可识别的签名（按扩展名路由，属预期）',
  unreadable: '未能读取文件签名',
}

/** 未知取值必须原样带出，**绝不**吞成「一致」：把没见过的状态静默说成没问题，
 *  正是本屏其余诚实文案反复拒绝的失败模式。历史记录没有该字段时是「未知」，
 *  不是「一致」。 */
export function recognitionText(state?: string | null): string {
  if (state == null || String(state).trim() === '') {
    return '识别结果：未知（该响应没有 recognition_state 字段）'
  }
  return RECOGNITION_LABELS[state] ?? `识别结果：${state}`
}

/** 内容与扩展名不符时界面要给出警示语气；其余状态不报警。 */
export function recognitionMismatch(state?: string | null): boolean {
  return state === 'mismatch'
}

/** 只有 succeeded / partial_failure 才允许点「复核通过」（服务端同样 409 拦截）。
 *
 *  并且：**当前代次还在建索引时不得提供这个动作**。服务端 `approve` 在
 *  `vector_index === 'pending'` 时返回 409 `UPLOAD_INDEX_IN_PROGRESS`；一个明知道会被
 *  服务端拒绝、却仍然亮着的按钮不是「乐观」，而是把「等待」伪装成「失败」。
 *  `failed` **不**在这里拦：服务端允许复核一个索引失败的文件，并如实回报
 *  `indexed=false`（见 approveResultText），所以拦下它会改变既有语义。 */
export function isApprovable(
  status?: string | null,
  reviewState?: string | null,
  vectorIndex?: string | null,
): boolean {
  if (status !== 'succeeded' && status !== 'partial_failure') return false
  if (vectorIndex === 'pending') return false
  return reviewState !== 'approved'
}

/** 「为什么现在不能复核」的**唯一**措辞；可复核或已复核时为空串。
 *  模板不得再自己拼这句话：同一份数据出现在列表行与本批上传行两处，两套文案必然漂移。 */
export const APPROVE_BLOCKED_STATUS_TEXT =
  '当前状态不能复核：只有「已入库」与「部分失败」可以通过复核闸门。'

export const APPROVE_BLOCKED_INDEX_PENDING_TEXT =
  '当前版本正在建立问答索引：建立完成前不能复核（服务端会以 UPLOAD_INDEX_IN_PROGRESS 拒绝）；完成后才能复核，可展开详情查看索引状态。'

export function approveBlockedText(
  status?: string | null,
  reviewState?: string | null,
  vectorIndex?: string | null,
): string {
  if (reviewState === 'approved') return ''
  if (status !== 'succeeded' && status !== 'partial_failure') {
    return status ? APPROVE_BLOCKED_STATUS_TEXT : ''
  }
  if (vectorIndex === 'pending') return APPROVE_BLOCKED_INDEX_PENDING_TEXT
  return ''
}

/* ── 索引三态：审批 ≠ 可检索（本屏的核心）────────────────────────────────── */

export const INDEX_STATE_LABELS: Record<string, string> = {
  indexed: '已建立索引，可用于问答',
  no_chunks: '已解析，尚未建立问答索引（暂不可问答）',
  not_approved: '待复核',
}

export function indexStateText(state?: string | null): string {
  if (!state) return '索引状态：未知（该响应没有 index_state 字段）'
  return INDEX_STATE_LABELS[state] ?? `索引状态：${state}`
}

export const INDEX_NOTE_LABELS: Record<string, string> = {
  UPLOAD_NOT_APPROVED: '待复核',
  UPLOAD_HAS_NO_CHUNKS: '已复核，但尚未建立问答索引，暂不可问答',
  UPLOAD_HAS_NO_CONTRACT_BLOCKS: '解析未产出可入库的块',
  UPLOAD_STATUS_NOT_INDEXED: '暂不可问答（该文档状态不是 indexed）',
}

/** 未知原因码必须以 `索引说明：<code>` 原样呈现，**绝不吞掉** —— 静默丢弃一个
 *  服务端明确给出的原因码，等于把「不知道为什么不可检索」伪装成「没有问题」。 */
export function indexNoteText(note?: string | null): string {
  if (note == null || String(note).trim() === '') {
    // 可检索时服务端按设计给 null；此时没有原因码可展示，也不能编一个。
    return '索引说明：无（服务端未给出原因码）'
  }
  return INDEX_NOTE_LABELS[note] ?? `索引说明：${note}`
}

export function searchableText(searchable?: boolean | null): string {
  if (searchable === true) return '检索器读得到'
  if (searchable === false) return '检索器读不到'
  return '能否被检索：未知（该响应没有这个字段）'
}

/** 本管道**真的**在解析波次内建立切片与向量（ingestion/upload_index.py），且与知识库摄取
 *  共用同一发布顺序协议：向量 upsert 成功之后才写 chunks。所以这里**不再**挂
 *  「未建立向量索引」的旧说明 —— 它在本次改动后会是假话。 */
export function searchableCaveat(_searchable?: boolean | null): string {
  return ''
}

/* ── 索引事实（vector_index）与失败原因 ─────────────────────────────────────
   `index_state` 是**可检索性**（派生判断）；`vector_index` 是**索引事实**：
   pending = 当前版本正在建立索引；embedded = 已建立；failed = 建立失败；deferred = 无可索引内容。
   两者不是同一件事，界面也不能用一句话把它们混在一起。 */
export const VECTOR_INDEX_LABELS: Record<string, string> = {
  pending: '正在建立当前版本的问答索引，完成后才能复核',
  embedded: '已建立切片与向量索引',
  failed: '建索引失败：没有可用于问答的索引',
  deferred: '没有可索引的内容（未建立索引）',
}

export function vectorIndexText(state?: string | null): string {
  if (!state) return '索引事实：未知（该响应没有 vector_index 字段）'
  return VECTOR_INDEX_LABELS[state] ?? `索引事实：${state}`
}

export const INDEX_ERROR_LABELS: Record<string, string> = {
  UPLOAD_INDEX_FAILED: '建索引失败：文件已解析入库，但没有写入检索索引，因此暂不可用于问答。重新上传同一文件会重新解析并重建索引。',
  UPLOAD_INDEX_TIMEOUT: '建立索引超时：解析结果已保存，当前版本暂不可用于问答。请重新上传同一文件以重新解析并建立索引。',
  UPLOAD_INDEX_INTERRUPTED: '建立索引时处理进程中断：解析结果已保存，当前版本暂不可用于问答。请重新上传同一文件以重新解析并建立索引。',
  UPLOAD_ASSET_MISSING: '建索引失败：找不到这份上传资产的记录。',
}

/** 未知原因码必须原样带出，绝不吞成「没问题」。 */
export function indexErrorText(code?: string | null): string {
  if (code == null || String(code).trim() === '') return ''
  return INDEX_ERROR_LABELS[code] ?? `建索引失败（错误码：${code}）`
}

/* ── worker 诚实（mandatory）────────────────────────────────────────────── */

export const WORKER_NOT_RUNNING_TEXT =
  '后台处理器未运行：任务不会自行推进。请先启动上传处理器（scripts/start_local.sh 会一并启动），再刷新本页查看。'

export const POLL_EXHAUSTED_TEXT = '轮询已达上限，仍在处理中；请稍后刷新查看。'

/** PDF 可复用已保存的页面；其他阶段或格式仍可能需要从头处理。本界面本身
 *  触发不了重试 —— 上传管道只有 create/list/detail/approve 四个 HTTP 路由，
 *  retry/cancel 只存在于进程内函数，没有对外路由。 */
export const RETRY_HONESTY_TEXT =
  'PDF 重新领取时可复用已保存且有效的页面；公式、索引和其他格式可能需要重新处理。\n「被领取次数」只表示这个文件被处理器拿起来过几次。\n本界面无法触发重试或取消：上传流程没有开放这两个动作。'

export const APPROVE_GATE_NOTE = '未复核前不会出现在可检索文档中。'

/** 审批结果的**唯一**措辞。approve 响应里 `indexed === searchable`：
 *  true 才可以说「复核已通过」；false 时服务端明确表示该文件不会进入可检索集合。 */
export interface FilesApproveNotice {
  text: string
  tone: 'ok' | 'warn' | 'bad'
}

export function approveResultText(indexed: boolean): FilesApproveNotice {
  if (indexed === true) {
    return {
      tone: 'ok',
      text: '复核已通过：该文件已进入可检索文档集合，可用于问答。',
    }
  }
  // indexed=false：**不得**出现「复核已通过」。闸门开了，但检索器仍然读不到它。
  return {
    tone: 'warn',
    text: '已复核，但尚未建立问答索引，暂不可用于问答；该文件不会作为可选问答文件。',
  }
}

/**
 * 行内 worker 诚实提示。只有 `queued` + `alive=false` 才有冻结文案；
 * `running` + `alive=false` 是「可能已中断」（行仍卡在 running，要等 worker 恢复后
 * 由后续波次重新领取），如实说出来比假装还在解析更安全。
 */
export function workerHonesty(
  status?: string | null,
  worker?: UploadWorkerStatus | null,
): string {
  if (worker && worker.error === 'UPLOAD_WORKER_HEARTBEAT_UNREADABLE') {
    // 心跳读不出来 ≠ 没有 worker：探测失败不能猜成「未运行」。
    return '这次没能读到后台处理器的心跳，但这不等于「它没在运行」，只是这次探测失败了。'
  }
  if (!worker || status == null) return ''
  if (worker.alive === false) {
    if (status === 'queued') return WORKER_NOT_RUNNING_TEXT
    if (status === 'running') {
      return '状态显示「解析中」，但后台处理器已不在运行：这次解析很可能已经中断。请恢复处理器；PDF 重新领取时可能复用已保存的页面。'
    }
  }
  return ''
}

/* ── 「索引建立中」的自动刷新（有界，且不许假装在刷新）──────────────────────
   `pending` 是一个**会自己结束**的暂时状态：服务端建完索引后，行上的「复核通过」
   才应该出现（见 approveBlockedText）。但列表本身不会自己更新——只在挂载时读一次，
   之后只有「读详情」和「复核」会回写行。于是用户看到「完成后才能复核」，
   却没有任何东西会在完成后把它变成可复核；这与本批上传行（会自动轮询到索引落定）
   行为不一致，属于同一份数据的两种说法。

   这里的纪律：**只有确实存在 pending 行时才轮询**（空闲不产生流量）、**次数有界**
   （到上限就停下来明说，绝不无限转圈）、**处理器未运行时立即停**（`alive=false`
   意味着索引不会自行推进，继续刷新就是假装在推进）。 */
export const INDEX_WATCH_MAX_ATTEMPTS = 40

export type IndexWatchState = 'idle' | 'watching' | 'exhausted' | 'worker_down'

export interface IndexWatchNotice {
  tone: 'info' | 'warn'
  text: string
}

/** 自动刷新状态的**唯一**措辞；`idle` 时返回 null（没有 pending 就不该出现任何提示）。 */
export function indexWatchNotice(
  pending: number,
  state: IndexWatchState,
  attempts = 0,
): IndexWatchNotice | null {
  if (state === 'idle' || pending <= 0) return null
  if (state === 'watching') {
    return {
      tone: 'info',
      text: `检测到 ${pending} 份文件的问答索引正在建立：本页每 ${POLL_INTERVAL_MS / 1000} 秒自动刷新一次，建立完成后这些行才会出现「复核通过」。`,
    }
  }
  if (state === 'exhausted') {
    return {
      tone: 'warn',
      text: `索引仍在建立，本页已停止自动刷新（已刷新 ${attempts} 次）：请稍后手动刷新查看结果。`,
    }
  }
  return {
    tone: 'warn',
    text: '后台处理器未运行：索引不会自行推进，本页已停止自动刷新。请先启动上传处理器，再刷新本页。',
  }
}

export interface IndexWatchInput {
  /** 本页确实在 pending 的行数 */
  pending: number
  /** 本组 pending 行的指纹（id 有序拼接）；换了一批就是新的观察 */
  key: string
  /** 上一次观察到的指纹；'' 表示首次或用户主动重载 */
  lastKey: string
  attempts: number
  /** 循环是否已经跑着（跑着就不必再 start，避免两圈并行） */
  running: boolean
  /** 处理器**确定**未在运行（心跳读不出来不算「未运行」） */
  workerDown: boolean
  /** 这一次列表**没读成功**（页面按纪律清空了列表）。清空不等于「已经没有 pending」，
   *  所以不能让一次瞬时故障把正在进行的观察停掉；但预算照旧有效。 */
  staleRead: boolean
}

export interface IndexWatchStep {
  state: IndexWatchState
  /** 应用回去的次数预算：换了一批 pending 行就重置 */
  attempts: number
  /** 是否应当启动轮询循环 */
  start: boolean
}

/** 自动刷新的**决策**（纯函数，可被判据直接执行）。
 *
 *  次序就是纪律本身：读失败要保住正在进行的观察（否则一次瞬时故障就要求用户手动刷新）→
 *  没有 pending → 什么都不做；换了一批行 → 预算重置；处理器确定不在 → 立刻停
 *  （继续刷新就是假装在推进）；预算耗尽 → 停并说明；否则观察中。
 *  把这段从组件里抽出来，是为了让「会不会无限轮询」这件事可以被真的跑一遍，
 *  而不是只在源码里找字符串。 */
export function nextIndexWatch(input: IndexWatchInput): IndexWatchStep {
  if (input.pending <= 0 && input.staleRead && input.running
      && input.attempts < INDEX_WATCH_MAX_ATTEMPTS) {
    // 此刻我们**没有看到**任何 pending 行，所以不产生提示；但也不把它当成「已经好了」。
    return { state: 'watching', attempts: input.attempts, start: false }
  }
  if (input.pending <= 0) return { state: 'idle', attempts: 0, start: false }
  const attempts = input.key === input.lastKey ? input.attempts : 0
  if (input.workerDown) return { state: 'worker_down', attempts, start: false }
  if (attempts >= INDEX_WATCH_MAX_ATTEMPTS) return { state: 'exhausted', attempts, start: false }
  return { state: 'watching', attempts, start: !input.running }
}

/* ── 错误信封 → 中文 ──────────────────────────────────────────────────────
   信封恒为 {"detail":{"error_code":"CODE"}}；FastAPI 自身的 422 是
   {"detail":[{loc,msg}]}（没有 error_code，client.ts 归一成 VALIDATION_ERROR）。
   `{ok:false,…}` 只是模型探针的响应体，这里不认它。 */
const ERROR_TEXT: Record<string, string> = {
  PERMISSION_DENIED: '权限不足：上传相关的全部接口（包括读取）都要求 admin（管理员）角色。',
  LOGIN_REQUIRED: '需要先登录：上传接口不对匿名访问开放。',
  SESSION_INVALID: '会话已失效，请重新登录。',
  CSRF_REQUIRED: '缺少安全令牌：写操作必须带上令牌，本页会自动获取，刷新页面即可重试。',
  ORIGIN_NOT_ALLOWED: '来源不被允许：上传必须从本站页面发起，不要用外部地址直接连过来。',
  VALIDATION_ERROR: '服务端校验没通过（422）：这类错误不附带错误码，下面显示的是服务端原文。',
  UPLOAD_FILTER_INVALID: '筛选条件不合法：「状态」必须是固定选项，「此时间之后」必须是标准时间或时间戳。',
  UPLOAD_NOT_FOUND: '这条上传记录不存在（编号写错，或记录已被清理）。',
  UPLOAD_NOT_REVIEWABLE: '当前状态不能复核：只有「已入库」与「部分失败」可以通过复核闸门。',
  UPLOAD_INDEX_IN_PROGRESS: '当前版本正在建立问答索引，请稍后刷新状态再复核。',
  UPLOAD_INDEX_NOT_READY: '当前版本的索引未建立完成，暂不能复核；请查看文件详情中的索引状态。',
  UPLOAD_TOO_LARGE: '文件超过该类型的大小上限（服务端返回 413）。',
  UPLOAD_EMPTY: '文件是空的，服务端拒绝接收。',
  UPLOAD_LENGTH_INVALID: '文件长度信息不合法。',
  FILE_TYPE_OR_NAME_INVALID: '文件名或后缀不合法：只接受纯文件名（不含路径分隔符与控制字符），长度不超过 200 字符，且后缀必须在允许清单里。',
  UNSUPPORTED_MEDIA_TYPE: '不支持这种文件类型（服务端返回 415）。',
  CAD_DWG_CONVERTER_UNAVAILABLE: `${DWG_LOCAL_MESSAGE}（服务端返回 415；本页也会先在本地拦一次）。`,
  UPLOAD_STAGED_SOURCE_INVALID: '暂存的源文件已不可用，无法解析。',
  UPLOAD_STAGED_SOURCE_CHANGED: '暂存源文件的内容与登记时的哈希不一致，服务端拒绝解析。',
  // 解析本身真的失败了，并且签名识别认定「字节与扩展名不符」。这只是一个更准确的**原因名**，
  // 不是「没有失败」；服务端仍在 details 里给出声明的与识别到的类型。
  UPLOAD_MEDIA_MISMATCH: '文件内容与扩展名不一致：按文件签名识别出的类型不是该扩展名声明的类型，服务端按声明类型解析失败。请确认文件真实类型后按正确扩展名重新上传。',
}

/** 已知错误码 → 文档里的措辞（含码本身）；**未知码返回空串**，由调用方决定怎么显示原始值。
 *
 *  单独抽出来是因为另一个模块需要「知道这张表里到底有没有这个码」才能决定措辞，
 *  而「拿一个哨兵 fallback 去试」是丑陋且易错的写法。 */
export function errorTextForCode(code?: string | null): string {
  const key = typeof code === 'string' ? code : ''
  if (!key || !ERROR_TEXT[key]) return ''
  return `${ERROR_TEXT[key]}（错误码：${key}）`
}

export function errorTextFrom(e: unknown, fallback: string): string {
  const code = typeof (e as any)?.errorCode === 'string' ? ((e as any).errorCode as string) : ''
  const known = errorTextForCode(code)
  if (known) return known
  const raw = typeof (e as any)?.message === 'string' ? ((e as any).message as string) : ''
  if (raw) return code ? `${fallback}：${raw}（错误码：${code}）` : `${fallback}：${raw}`
  return code ? `${fallback}（错误码：${code}）` : fallback
}

/** 解析失败原因码的措辞，取自与错误信封**同一张** `ERROR_TEXT` 表。
 *
 *  详情的成功路径已经会显示原始错误码；这里只负责把它翻译成人话。未知码原样带出
 *  （`解析失败（错误码：X）`），绝不吞成空白——静默丢弃一个服务端明确给出的原因码，
 *  等于把「不知道为什么失败」伪装成「没有问题」。 */
export function parseErrorText(code?: string | null): string {
  if (code == null || String(code).trim() === '') return ''
  return ERROR_TEXT[code] ?? `解析失败（错误码：${code}）`
}

/* ── 本地预检（镜像服务端，给用户一个快速明确的答案）────────────────────── */

export type PrecheckResult = { ok: true } | { ok: false; reason: string }

export function suffixOf(filename: string): string {
  const idx = filename.lastIndexOf('.')
  return idx >= 0 ? filename.slice(idx).toLowerCase() : ''
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return '未知大小'
  if (bytes >= MIB) return `${(bytes / MIB).toFixed(2)} MiB`
  return `${(bytes / 1024).toFixed(1)} KiB`
}

/** 服务端**准入**用的文件名上限（`datamind/file_uploads.py::staged_name_valid` 与
 *  `ingestion/upload_pipeline.py::target` 同一条规则，两处都是 200）。 */
export const MAX_FILENAME_CHARS = 200

/** 按**码点**数长度：服务端是 Python 的 `len()`，一个 emoji 记 1；JS 的 `.length` 记 2。
 *  用 `.length` 会在一串 emoji 的文件名上比服务端更早拒绝，本地预检就不再是镜像。 */
function codePointLength(text: string): number {
  return Array.from(text).length
}

/** 文件名本身能不能被服务端受理（**不看后缀、不看大小**）。
 *
 *  WHY 要本地镜像这条规则：服务端在读到任何字节**之前**先用它拒一次
 *  （`FILE_TYPE_OR_NAME_INVALID` 422）。不镜像的话，一个名字过长的文件会先被完整上传，
 *  再以一个只有「文件名或后缀不合法」的 422 收场——用户白等一场，也不知道到底哪条规则
 *  不满足。规则与顺序都照抄服务端：空名 → 超长 → 路径分隔符 → 控制字符。
 *
 *  返回空串表示可以受理；否则返回可直接展示的原因（含服务端的码，便于对照日志）。 */
export function filenameProblem(filename: unknown): string {
  if (typeof filename !== 'string' || filename.length === 0) {
    return '文件名不能为空（服务端会以 422 FILE_TYPE_OR_NAME_INVALID 拒绝）'
  }
  if (codePointLength(filename) > MAX_FILENAME_CHARS) {
    return `文件名超过 ${MAX_FILENAME_CHARS} 字符上限（服务端会以 422 FILE_TYPE_OR_NAME_INVALID 拒绝）`
  }
  if (filename.includes('/') || filename.includes('\\')) {
    return '文件名里不能带路径分隔符（服务端只接受纯文件名，会以 422 FILE_TYPE_OR_NAME_INVALID 拒绝）'
  }
  for (const ch of filename) {
    if (ch.codePointAt(0)! < 32) {
      return '文件名里不能有控制字符（服务端会以 422 FILE_TYPE_OR_NAME_INVALID 拒绝）'
    }
  }
  return ''
}

export function precheckFile(filename: string, size: number): PrecheckResult {
  // 顺序与服务端一致：先名字，再类型，再内容与大小。
  const nameProblem = filenameProblem(filename)
  if (nameProblem) return { ok: false, reason: nameProblem }
  const suffix = suffixOf(filename)
  if (suffix === '.dwg') {
    return { ok: false, reason: DWG_LOCAL_MESSAGE }
  }
  if (!(ALLOWED_SUFFIXES as readonly string[]).includes(suffix)) {
    const shown = suffix || '（无后缀）'
    return {
      ok: false,
      reason: `不支持的文件类型：${shown}（仅支持 ${ALLOWED_SUFFIXES.join(' ')}）`,
    }
  }
  const limit = SIZE_LIMITS[suffix]
  if (size <= 0) {
    return { ok: false, reason: '文件为空（服务端会以 422 UPLOAD_EMPTY 拒绝）' }
  }
  if (size > limit) {
    return {
      ok: false,
      reason: `${suffix} 最大 ${limit / MIB} MiB，本文件 ${formatBytes(size)}，超过上限`,
    }
  }
  return { ok: true }
}

/* ── 视图模型 ─────────────────────────────────────────────────────────── */

/** 后端给的是带时区的 ISO 串；解析失败时原样返回，不猜时间。 */
export function formatWhen(iso?: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

export interface FilesRowInput {
  key: string
  uploadId: string | null
  filename: string
  mediaType: string | null
  /** 按文件签名**实际**识别出的类型；历史行/响应没有该字段时为 null = 未知 */
  mediaTypeDetected?: string | null
  /** matched / mismatch / no_signature / unreadable / unknown；缺失 = 未知，不猜成一致 */
  recognitionState?: string | null
  createdAt: string | null
  status: string | null
  reviewState: string | null
  searchable: boolean | null
  indexState: string | null
  indexNote: string | null
  /** 建索引失败的原因码（列表/详情都会带）；未失败时为 null */
  indexErrorCode: string | null
  /** 索引**事实**（pending/embedded/failed/deferred）。列表项与详情都带；
   *  历史响应没有该字段时为 null = 未知，绝不猜成某个值。 */
  vectorIndex: string | null
  blockCount: number | null
  locatorCount: number | null
  /** 列表行用接口顶层的 worker；本批上传行用详情的 worker（没有就 null=未知）。 */
  worker: UploadWorkerStatus | null
  /** 本地阶段说明（预检被拒 / 正在上传 / 正在轮询…）；列表行为空串。 */
  phaseText: string
  pollExhausted: boolean
  errorText: string
  open: boolean
  detail: UploadDetail | null
  detailLoading: boolean
  detailError: string
  approveBusy: boolean
  approveNotice: FilesApproveNotice | null
}

export interface FilesRowVM extends FilesRowInput {
  statusText: string
  tone: RowTone
  createdAtText: string
  approvable: boolean
  approved: boolean
  /** 当前代次正在建索引：此时不提供「复核通过」，改为说明为什么不能复核 */
  indexPending: boolean
  /** 「为什么现在不能复核」的唯一措辞；可复核/已复核时为 '' */
  approveBlockedText: string
  searchableText: string
  searchableCaveat: string
  indexStateText: string
  indexNoteText: string
  indexErrorText: string
  vectorIndexText: string
  workerWarning: string
  /** 「声明类型 vs 实际识别」的唯一措辞（含未知/不符的区分），模板不再自己判断 */
  recognitionText: string
  /** 内容与扩展名不符时为 true：界面必须给出警示，而不是把它当成普通一行 */
  recognitionMismatch: boolean
}

/** 把接口字段摊成模板只读的视图模型：所有诚实措辞都经这里，模板里不再拼文案。 */
export function buildFilesRow(input: FilesRowInput): FilesRowVM {
  return {
    ...input,
    statusText: statusLabel(input.status),
    tone: statusTone(input.status),
    createdAtText: formatWhen(input.createdAt),
    approvable:
      input.uploadId != null && isApprovable(input.status, input.reviewState, input.vectorIndex),
    approved: input.reviewState === 'approved',
    indexPending: input.vectorIndex === 'pending',
    approveBlockedText: approveBlockedText(input.status, input.reviewState, input.vectorIndex),
    searchableText: searchableText(input.searchable),
    searchableCaveat: searchableCaveat(input.searchable),
    indexStateText: indexStateText(input.indexState),
    indexNoteText: indexNoteText(input.indexNote),
    indexErrorText: indexErrorText(input.indexErrorCode),
    vectorIndexText: vectorIndexText(input.vectorIndex),
    workerWarning: workerHonesty(input.status, input.worker),
    recognitionText: recognitionText(input.recognitionState),
    recognitionMismatch: recognitionMismatch(input.recognitionState),
  }
}
