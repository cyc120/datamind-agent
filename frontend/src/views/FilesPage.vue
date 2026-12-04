<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import SideNav from '../components/SideNav.vue'
import FilesUploadPanel from '../components/files/FilesUploadPanel.vue'
import FilesSummaryStrip from '../components/files/FilesSummaryStrip.vue'
import FilesUploadRow from '../components/files/FilesUploadRow.vue'
import { approveUpload, getUpload, listUploads, uploadFile } from '../api/client'
import type {
  UploadDetail,
  UploadListItem,
  UploadProvenance,
  UploadWorkerStatus,
} from '../api/types'
import {
  APPROVE_GATE_NOTE,
  MAX_BATCH_FILES,
  MAX_CONCURRENT_UPLOADS,
  POLL_INTERVAL_MS,
  POLL_MAX_ATTEMPTS,
  RETRY_HONESTY_TEXT,
  UPLOAD_STATUS_OPTIONS,
  WORKER_NOT_RUNNING_TEXT,
  approveResultText,
  buildFilesRow,
  errorTextFrom,
  formatWhen,
  indexWatchNotice,
  isTerminal,
  nextIndexWatch,
  precheckFile,
  statusLabel,
  type FilesApproveNotice,
  type FilesRowVM,
  type IndexWatchState,
} from '../components/files/uploadHonesty'

/**
 * 我的文件（/v1/uploads，全部接口要求 admin）。
 *
 * 这一屏存在的意义是**把三件常被混为一谈的事分开说清**：
 *   解析完成（status）≠ 人工复核（review_state）≠ 可检索（searchable）。
 * 解析波次会写 chunks 与向量（vector_index='embedded'），但未复核内容对检索器不可见；
 * 复核通过后 `searchable` 才可能为 true。建索引失败（vector_index='failed'）时，
 * 即使复核通过也只能得到 index_state='no_chunks' —— 界面必须如实说出来，而不是给一个
 * 让人以为「传完就能问」的绿灯。
 *
 * 另外两条硬事实（写在这里是因为它们决定了整个交互，而不是注释级的细节）：
 *   1. **推进任务的唯一入口是独立 worker**（`python -m ingestion.upload_worker --watch`）。
 *      create/list/detail 三个路由都不会解析任何东西 —— GET 是纯读。所以
 *      `status=queued` 且 `worker.alive=false` 时必须说「后台处理器未运行」，不能显示
 *      「解析中」；`run` 状态也只是「有人领取过」，不等于一定在跑。
 *   2. PDF 可复用已保存的页面，其他阶段仍可能重新处理；而且本界面
 *      触发不了重试/取消（上传管道没有这两个 HTTP 路由）。
 */

/* ── 列表筛选用的 media_type 选项（值与 ingestion/plugins/ 各 manifest 声明一致）── */
const MEDIA_TYPE_OPTIONS = [
  { value: 'application/pdf', label: 'PDF' },
  {
    value: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    label: 'DOCX',
  },
  {
    value: 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
    label: 'PPTX',
  },
  { value: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', label: 'XLSX' },
  { value: 'application/json', label: 'JSON' },
  { value: 'image/vnd.dxf', label: 'DXF' },
]

const router = useRouter()

/* ── 列表状态 ─────────────────────────────────────────────────────────── */
const uploads = ref<UploadListItem[]>([])
/** res.count 是**本页条数**：接口没有总数，绝不拿它当全集。 */
const pageCount = ref<number | null>(null)
const worker = ref<UploadWorkerStatus | null>(null)
const loading = ref(false)
const error = ref('')

const filters = reactive({ status: '', media_type: '', since: '', limit: 50 })
/** 已应用的筛选（点「应用筛选」才同步）：空态文案不能因为用户正在输入而变。 */
const applied = reactive({ status: '', media_type: '', since: '', limit: 50 })

/* ── 详情 / 复核（列表行与本批上传行共用同一份缓存）────────────────────── */
const details = reactive<Record<string, UploadDetail>>({})
const detailErrors = reactive<Record<string, string>>({})
const detailLoadingId = ref<string | null>(null)
const approvingId = ref<string | null>(null)
const approveNotices = reactive<Record<string, FilesApproveNotice>>({})
const openId = ref<string | null>(null)

/* ── 本批上传状态 ─────────────────────────────────────────────────────── */
type BatchPhase = 'rejected' | 'pending' | 'uploading' | 'polling' | 'settled' | 'error'

interface BatchItem {
  key: string
  filename: string
  mediaType: string | null
  /** 201 返回的签名识别结果：上传当刻就能发现内容与扩展名不符 */
  mediaTypeDetected: string | null
  recognitionState: string | null
  createdAt: string | null
  phase: BatchPhase
  rejectedReason: string
  uploadId: string | null
  /** 201 返回的当前状态或轮询得到的状态（不假设一定是 queued） */
  status: string | null
  errorText: string
  pollExhausted: boolean
}

const batchItems = ref<BatchItem[]>([])
const batchRunning = ref(false)
/** File 对象放在响应式之外：它是浏览器宿主对象，没必要（也不该）被 Vue 深度代理。 */
const batchFiles = new Map<string, File>()
/** 本批的来源快照：批量进行中用户改选择器不应改变已提交文件的服务端登记值。 */
let batchProvenance: UploadProvenance = 'synthetic_demo'

/** 组件卸载后停止轮询：离开页面不该继续打网络请求，也不该往已卸载的组件写状态。 */
let disposed = false

const provenance = ref<UploadProvenance>('synthetic_demo')

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, ms)
  })
}

function clampLimit(raw: unknown): number {
  const n = Math.trunc(Number(raw))
  if (!Number.isFinite(n) || n < 1) return 50
  return Math.min(200, n)
}

/* ── 列表读取 ─────────────────────────────────────────────────────────── */

async function load(): Promise<void> {
  loading.value = true
  const limit = clampLimit(applied.limit)
  applied.limit = limit
  try {
    const res = await listUploads({
      status: applied.status || undefined,
      media_type: applied.media_type || undefined,
      since: applied.since.trim() || undefined,
      limit,
    })
    uploads.value = Array.isArray(res?.uploads) ? res.uploads : []
    pageCount.value = typeof res?.count === 'number' ? res.count : uploads.value.length
    worker.value = res?.worker ?? null
    error.value = ''
    lastLoadFailed = false
  } catch (e: unknown) {
    // 读不到就清空，绝不保留上一次的列表假装这次也读到了（403/422 时尤其重要）。
    // 但「清空」只是这一次的数据事实：正在进行的索引观察由 syncIndexWatch 单独记账，
    // 一次瞬时故障不该把用户打回手动刷新。
    uploads.value = []
    pageCount.value = 0
    worker.value = null
    error.value = errorTextFrom(e, '上传记录加载失败')
    lastLoadFailed = true
  } finally {
    loading.value = false
  }
}

function applyFilters(): void {
  Object.assign(applied, filters)
  // 用户主动重载是一次新的观察：把指纹清掉，自动刷新的次数预算重新开始
  // （否则一次「已停止自动刷新」会永久粘在页面上，用户重新加载后也恢复不了）。
  indexWatchKey = ''
  indexWatchState.value = 'idle'
  void load()
}

/* ── 索引建立中的有界自动刷新 ───────────────────────────────────────────
   理由与纪律写在 uploadHonesty.ts 的 indexWatchNotice 上方；这里只负责驱动。 */

/** 本页**确实**还在建索引的行（列表项自带 vector_index；缺失/其它值都不算）。 */
const pendingIndexIds = computed(() =>
  uploads.value.filter((u) => u.vector_index === 'pending').map((u) => u.upload_id),
)

const indexWatchState = ref<IndexWatchState>('idle')
const indexWatchAttempts = ref(0)
let indexWatchRunning = false
/** 当前这组 pending 行的指纹：换了一批就重置预算，避免上一次的耗尽状态拖累新的文件。 */
let indexWatchKey = ''

const indexWatchText = computed(() =>
  indexWatchNotice(pendingIndexIds.value.length, indexWatchState.value, indexWatchAttempts.value),
)

/** 处理器**确定**没在运行才算停下的理由（心跳读不出来 ≠ 未运行，见 workerHonesty）。 */
const workerStopsIndex = computed(
  () => worker.value?.alive === false && worker.value?.error !== 'UPLOAD_WORKER_HEARTBEAT_UNREADABLE',
)

/** 上一次列表读取是否失败：失败时列表按纪律被清空，但那不等于「已经没有 pending」。 */
let lastLoadFailed = false

/** 每次列表更新后重新判断：要不要开始、继续、还是停下。决策本身是纯函数
 *  （uploadHonesty.nextIndexWatch，可被执行判据直接跑），这里只负责应用结果。 */
function syncIndexWatch(): void {
  const stale = lastLoadFailed
  const key = pendingIndexIds.value.join(',')
  const step = nextIndexWatch({
    pending: pendingIndexIds.value.length,
    key,
    lastKey: indexWatchKey,
    attempts: indexWatchAttempts.value,
    running: indexWatchRunning,
    workerDown: workerStopsIndex.value,
    staleRead: stale,
  })
  // 读失败时列表被清空，那不是「观察对象变了」：保留原指纹，别让预算被重置
  // （否则「失败一次、成功一次」交替出现就等于没有上限）。
  if (!stale) indexWatchKey = key
  indexWatchAttempts.value = step.attempts
  indexWatchState.value = step.state
  if (step.start && !indexWatchRunning && !disposed) void runIndexWatch()
}

async function runIndexWatch(): Promise<void> {
  if (indexWatchRunning) return
  indexWatchRunning = true
  try {
    // 每一圈都重新决策一次：决策说「不是 watching」就停（耗尽/处理器不在/已无 pending）。
    while (!disposed && indexWatchState.value === 'watching') {
      await sleep(POLL_INTERVAL_MS)
      if (disposed) return
      indexWatchAttempts.value += 1
      await load()
      if (disposed) return
      syncIndexWatch()
      // 展开的行也要跟着更新：详情里的索引事实同样是会变的。
      if (openId.value) await refreshOpenDetail()
    }
  } finally {
    indexWatchRunning = false
  }
}

/** 静默重读当前展开行；失败只写详情错误位，不覆盖列表错误。 */
async function refreshOpenDetail(): Promise<void> {
  const id = openId.value
  if (!id) return
  try {
    const detail = await getUpload(id)
    details[id] = detail
    syncListRow(id, detail)
  } catch (e: unknown) {
    detailErrors[id] = errorTextFrom(e, '读取上传详情失败')
  }
}

/** 列表被替换（筛选/复核后回填）时都重新判断一次；只在 pending 存在时才会真的走起来。 */
watch(pendingIndexIds, () => syncIndexWatch())

/* ── 详情读取 ─────────────────────────────────────────────────────────── */

/** 详情是派生字段（searchable/index_state/index_note）的最新口径，读到就同步回列表行。 */
function syncListRow(
  uploadId: string,
  src: Pick<
    UploadListItem,
    | 'status'
    | 'review_state'
    | 'review_required'
    | 'searchable'
    | 'index_state'
    | 'index_note'
    | 'vector_index'
    | 'index_error_code'
    | 'block_count'
    | 'locator_count'
  >,
): void {
  const hit = uploads.value.find((u) => u.upload_id === uploadId)
  if (!hit) return
  hit.status = src.status
  hit.review_state = src.review_state
  hit.review_required = src.review_required
  hit.searchable = src.searchable
  hit.index_state = src.index_state
  hit.index_note = src.index_note
  // 索引事实同样回填：它决定「复核通过」是否可用，读过详情后列表行必须跟上。
  hit.vector_index = src.vector_index
  hit.index_error_code = src.index_error_code
  hit.block_count = src.block_count
  hit.locator_count = src.locator_count
}

async function ensureDetail(uploadId: string): Promise<void> {
  detailLoadingId.value = uploadId
  detailErrors[uploadId] = ''
  try {
    const detail = await getUpload(uploadId)
    details[uploadId] = detail
    syncListRow(uploadId, detail)
  } catch (e: unknown) {
    detailErrors[uploadId] = errorTextFrom(e, '读取上传详情失败')
  } finally {
    if (detailLoadingId.value === uploadId) detailLoadingId.value = null
  }
}

function toggleRow(row: FilesRowVM): void {
  const id = row.uploadId
  if (!id) return // 本地预检被拒的文件从未上传，也就没有服务端详情
  if (openId.value === id) {
    openId.value = null
    return
  }
  openId.value = id
  if (!details[id]) void ensureDetail(id)
}

/* ── 复核闸门 ─────────────────────────────────────────────────────────── */

async function approveRow(row: FilesRowVM): Promise<void> {
  const id = row.uploadId
  if (!id || approvingId.value) return
  approvingId.value = id
  delete approveNotices[id]
  try {
    const res = await approveUpload(id)
    // approve 响应就是 detail + indexed（契约保证 indexed === searchable）。
    // worker 字段 approve 响应不给，保留上一次读到的值，绝不编一个。
    const prevWorker = details[id]?.worker
    details[id] = { ...res, ...(prevWorker ? { worker: prevWorker } : {}) }
    // indexed === true 才允许说「复核已通过」；false 时必须说「尚未建立问答索引」。
    approveNotices[id] = approveResultText(res.indexed === true)
    syncListRow(id, res)
    const bit = batchItems.value.find((i) => i.uploadId === id)
    if (bit) {
      bit.status = res.status
      bit.errorText = ''
    }
  } catch (e: unknown) {
    approveNotices[id] = { text: errorTextFrom(e, '复核失败'), tone: 'bad' }
    // 服务端以「索引还在建立」拒绝时，本行手上的 vector_index 是旧的（或列表行原本没有）。
    // 立刻把详情读回来，界面才能从「可点」切到「正在建索引」，而不是留一个按一次红一次的
    // 按钮；这一句判断用的是服务端错误码，不是本地猜测。
    if (errorCodeOf(e) === 'UPLOAD_INDEX_IN_PROGRESS') void refreshAfterRejectedApprove(id)
  } finally {
    approvingId.value = null
  }
}

/** 读取一个小工具，避免把 `as any` 散在流程里。 */
function errorCodeOf(e: unknown): string | null {
  const code = (e as { errorCode?: unknown } | null)?.errorCode
  return typeof code === 'string' && code ? code : null
}

/** 复核被拒后同步真实详情；本轮界面已可能过期，所以这一读是交互的一部分，不是可选优化。 */
async function refreshAfterRejectedApprove(uploadId: string): Promise<void> {
  try {
    const detail = await getUpload(uploadId)
    details[uploadId] = detail
    syncListRow(uploadId, detail)
    const bit = batchItems.value.find((i) => i.uploadId === uploadId)
    if (bit) bit.status = detail.status
  } catch (e: unknown) {
    // 读不回来也不能把「复核被拒」换成「读取失败」：两者都写出来，各有各的位置。
    detailErrors[uploadId] = errorTextFrom(e, '读取上传详情失败')
  }
}

/* ── 本批上传：本地预检 → 并发 2 的原始字节上传 → 轮询到终态 ───────────── */

function onPick(files: File[]): void {
  if (batchRunning.value) return
  batchProvenance = provenance.value
  batchFiles.clear()

  const items: BatchItem[] = []
  const accepted: BatchItem[] = []
  const stamp = new Date().toISOString()
  files.forEach((file, index) => {
    const key = `batch-${Date.now().toString(36)}-${index}`
    const base: BatchItem = {
      key,
      filename: file.name,
      mediaType: null,
      mediaTypeDetected: null,
      recognitionState: null,
      createdAt: stamp,
      phase: 'pending',
      rejectedReason: '',
      uploadId: null,
      status: null,
      errorText: '',
      pollExhausted: false,
    }
    const check = precheckFile(file.name, file.size)
    if (!check.ok) {
      // 本地预检不通过：逐条说明原因，绝不静默丢弃。
      items.push({ ...base, phase: 'rejected', rejectedReason: check.reason })
      return
    }
    if (accepted.length >= MAX_BATCH_FILES) {
      items.push({
        ...base,
        phase: 'rejected',
        rejectedReason: `本批超出上限：每批最多 ${MAX_BATCH_FILES} 个文件，本文件未上传`,
      })
      return
    }
    items.push(base)
    accepted.push(base)
    batchFiles.set(key, file)
  })

  batchItems.value = items
  if (accepted.length) void runBatch(accepted)
}

/** 2-at-a-time 工作池：上传与轮询共用同一个槽位，保证任何时刻并发 ≤ 2。 */
async function runBatch(accepted: BatchItem[]): Promise<void> {
  batchRunning.value = true
  let cursor = 0
  const runner = async (): Promise<void> => {
    while (!disposed) {
      const index = cursor++
      if (index >= accepted.length) return
      await uploadAndPoll(accepted[index])
    }
  }
  const size = Math.min(MAX_CONCURRENT_UPLOADS, accepted.length)
  await Promise.all(Array.from({ length: size }, () => runner()))
  batchRunning.value = false
  if (!disposed) void load() // 本批结束后刷新列表（列表才是服务端口径）
}

async function uploadAndPoll(item: BatchItem): Promise<void> {
  const file = batchFiles.get(item.key)
  if (!file) {
    item.phase = 'error'
    item.errorText = '原始 File 对象已丢失，未上传。'
    return
  }
  item.phase = 'uploading'
  try {
    // 原始字节上传：File 直接作为 body（application/octet-stream + 查询参数），
    // 不是 FormData/multipart；也用不到退役的 /v1/files/uploads 两步家族。
    const created = await uploadFile(file, item.filename, batchProvenance)
    item.uploadId = created.upload_id
    item.mediaType = created.media_type
    // 识别结果随 201 一起返回：内容与扩展名不符在上传当刻就能提示，不必等解析失败。
    item.mediaTypeDetected = created.media_type_detected ?? null
    item.recognitionState = created.recognition_state ?? null
    // 201 的 status 是任务**当前**状态，不一定是 queued（重传相同字节是幂等的）。
    // 一律按响应原样渲染，不替服务端假设。
    item.status = created.status
    item.phase = 'polling'
    await pollUntilTerminal(item)
  } catch (e: unknown) {
    item.phase = 'error'
    item.errorText = errorTextFrom(e, '上传失败')
  }
}

async function pollUntilTerminal(item: BatchItem): Promise<void> {
  for (let attempt = 1; attempt <= POLL_MAX_ATTEMPTS; attempt++) {
    if (disposed || !item.uploadId) return
    try {
      const detail = await getUpload(item.uploadId)
      details[item.uploadId] = detail
      item.status = detail.status
      item.errorText = ''
      // Parsing can be terminal while the same generation is still building its index.
      if (isTerminal(detail.status) && detail.vector_index !== 'pending') {
        item.phase = 'settled'
        return
      }
    } catch (e: unknown) {
      item.errorText = errorTextFrom(e, '读取上传详情失败')
      const code = (e as any)?.errorCode
      // 这几种错误继续轮询没有意义（记录不存在 / 没权限 / 没身份），如实停在这里。
      if (
        code === 'UPLOAD_NOT_FOUND' ||
        code === 'PERMISSION_DENIED' ||
        code === 'LOGIN_REQUIRED' ||
        code === 'SESSION_INVALID'
      ) {
        item.phase = 'error'
        return
      }
    }
    if (attempt < POLL_MAX_ATTEMPTS) await sleep(POLL_INTERVAL_MS)
  }
  // 用尽 120 次仍非终态：**不能**假装完成，也不说「解析中」以外的任何结论。
  item.phase = 'settled'
  item.pollExhausted = true
}

/* ── 视图模型 ─────────────────────────────────────────────────────────── */

function batchPhaseText(item: BatchItem): string {
  if (item.phase === 'rejected') return `本地预检未通过：${item.rejectedReason}`
  if (item.phase === 'pending') return `等待上传（同时最多 ${MAX_CONCURRENT_UPLOADS} 个）…`
  if (item.phase === 'uploading') return '正在上传文件内容…'
  if (item.phase === 'polling') {
    if (item.uploadId && details[item.uploadId]?.vector_index === 'pending') {
      return '解析已完成，正在建立当前版本的问答索引…'
    }
    if (item.status && item.status !== 'queued') {
      return `服务端受理后，当前状态是「${statusLabel(item.status)}」（重传相同内容是幂等的，不一定是排队中）；这里按响应原样显示，正在轮询详情。`
    }
    return '上传已受理，正在轮询解析状态…'
  }
  return ''
}

const batchRows = computed<FilesRowVM[]>(() =>
  batchItems.value.map((item) => {
    const detail = item.uploadId ? (details[item.uploadId] ?? null) : null
    return buildFilesRow({
      key: item.key,
      uploadId: item.uploadId,
      filename: item.filename,
      mediaType: item.mediaType,
      // 201 的识别结果优先；打开详情后详情里的同一份事实覆盖它（服务端在入队时写一次，
      // 两处本来就是同一条记录，不会出现两种结论）。
      mediaTypeDetected: detail?.media_type_detected ?? item.mediaTypeDetected,
      recognitionState: detail?.recognition_state ?? item.recognitionState,
      createdAt: item.createdAt,
      status: item.status,
      reviewState: detail?.review_state ?? null,
      searchable: detail ? detail.searchable : null,
      indexState: detail ? detail.index_state : null,
      indexNote: detail ? detail.index_note : null,
      indexErrorCode: detail ? detail.index_error_code : null,
      vectorIndex: detail ? detail.vector_index : null,
      blockCount: detail ? detail.block_count : null,
      locatorCount: detail ? detail.locator_count : null,
      worker: detail?.worker ?? null,
      phaseText: batchPhaseText(item),
      pollExhausted: item.pollExhausted,
      errorText: item.errorText,
      open: !!item.uploadId && openId.value === item.uploadId,
      detail,
      detailLoading: !!item.uploadId && detailLoadingId.value === item.uploadId,
      detailError: item.uploadId ? (detailErrors[item.uploadId] ?? '') : '',
      approveBusy: !!item.uploadId && approvingId.value === item.uploadId,
      approveNotice: item.uploadId ? (approveNotices[item.uploadId] ?? null) : null,
    })
  }),
)

const listRows = computed<FilesRowVM[]>(() =>
  uploads.value.map((u) =>
    buildFilesRow({
      key: u.upload_id,
      uploadId: u.upload_id,
      // filename 可能为 null（元数据缺失的行）：如实说「接口未给出文件名」，不填占位假名。
      filename: u.filename || '（接口未给出文件名）',
      mediaType: u.media_type,
      // 列表项与详情共用同一投影（服务端 _item）：两处读到的是同一条记录。
      mediaTypeDetected: u.media_type_detected ?? null,
      recognitionState: u.recognition_state ?? null,
      createdAt: u.created_at,
      status: u.status,
      reviewState: u.review_state,
      searchable: u.searchable,
      indexState: u.index_state,
      indexNote: u.index_note,
      indexErrorCode: u.index_error_code,
      // 列表项也带索引事实（服务端 _item），否则刷新列表后就分不清
      // 「正在建索引」与「建索引失败」，只能提供一个必然被 409 拒绝的按钮。
      vectorIndex: u.vector_index,
      blockCount: u.block_count,
      locatorCount: u.locator_count,
      // 列表行只有接口顶层的 worker（逐行没有自己的心跳）。
      worker: worker.value,
      phaseText: '',
      pollExhausted: false,
      errorText: '',
      open: openId.value === u.upload_id,
      detail: details[u.upload_id] ?? null,
      detailLoading: detailLoadingId.value === u.upload_id,
      detailError: detailErrors[u.upload_id] ?? '',
      approveBusy: approvingId.value === u.upload_id,
      approveNotice: approveNotices[u.upload_id] ?? null,
    }),
  ),
)

const batchSummary = computed(() => {
  if (!batchItems.value.length) return ''
  const total = batchItems.value.length
  const rejected = batchItems.value.filter((i) => i.phase === 'rejected').length
  const settled = batchItems.value.filter((i) => i.phase === 'settled').length
  const failed = batchItems.value.filter((i) => i.phase === 'error').length
  const pending = total - rejected - settled - failed
  const parts = [
    `本批 ${total} 个文件`,
    `本地拒绝 ${rejected} 个`,
    `已到终态 ${settled} 个`,
  ]
  if (failed) parts.push(`出错 ${failed} 个`)
  if (pending > 0) parts.push(`仍在处理 ${pending} 个`)
  if (batchRunning.value) parts.push('（正在处理，完成后自动刷新列表）')
  return parts.join('，')
})

const hasFilter = computed(() => !!(applied.status || applied.media_type || applied.since))

const countText = computed(() => {
  const n = pageCount.value
  if (n == null) return '本页读取数量未知'
  return `本页读取 ${n} 份`
})

const emptyText = computed(() =>
  hasFilter.value
    ? '当前筛选下本页没有记录。接口不返回总数，不能据此判断「一条上传都没有」。'
    : '还没有任何上传记录。选择文件上传后，这里会显示解析与复核状态。',
)

/** 心跳横幅：alive=false 时说「未运行」；探测失败说「读不出来」，两者不能混。 */
const workerBanner = computed(() => {
  if (!worker.value) return '后台处理器状态未知：本次列表响应里没有 worker 字段。'
  if (worker.value.error === 'UPLOAD_WORKER_HEARTBEAT_UNREADABLE') {
    return '后台处理器心跳读不出来（UPLOAD_WORKER_HEARTBEAT_UNREADABLE）：这不等于「未运行」，只是这次探测失败。'
  }
  if (worker.value.alive) {
    const last = formatWhen(worker.value.last_seen_at) || '未给出'
    return `后台处理器运行中：最后心跳 ${last}（判定阈值 ${worker.value.alive_seconds}s）。`
  }
  return WORKER_NOT_RUNNING_TEXT
})

const workerTone = computed(() => (worker.value && worker.value.alive ? 'is-ok' : 'is-warn'))

function backToChat(): void {
  void router.push('/app')
}

onMounted(() => {
  void load()
})

onBeforeUnmount(() => {
  disposed = true
})
</script>

<template>
  <div class="files-page">
    <SideNav @new-chat="backToChat" />

    <div class="files-center">
      <header class="files-topbar">
        <div class="files-tb-left">
          <span class="files-tb-title">我的文件</span>
          <span class="files-tb-note">
            上传原始字节 → 独立后台处理器解析 → 人工复核闸门；解析完成 ≠ 可检索
          </span>
        </div>
        <button
          class="files-tb-action"
          type="button"
          :disabled="loading"
          data-testid="files-refresh"
          @click="load"
        >
          {{ loading ? '刷新中…' : '刷新' }}
        </button>
      </header>

      <div class="files-body">
        <FilesSummaryStrip
          :rows="listRows"
          :worker="worker"
          :page-count="pageCount"
          :loading="loading"
        />

        <div class="files-split">
        <FilesUploadPanel
          v-model:provenance="provenance"
          :running="batchRunning"
          :rows="batchRows"
          :summary="batchSummary"
          @pick="onPick"
          @toggle="toggleRow"
          @approve="approveRow"
        />

        <section class="files-list-wrap">
          <div class="files-list-head">
            <h2 class="files-h2">上传记录</h2>
            <span class="files-count" data-testid="files-count">{{ countText }}</span>
          </div>

          <!-- 状态提示区：处理器心跳 / 索引自动刷新 / 复核闸门各占一行，语义色条区分优先级 -->
          <div class="files-notices">
            <p class="files-notice" :class="workerTone" data-testid="files-worker-banner">
              {{ workerBanner }}
            </p>

            <!-- 索引建立中的有界自动刷新：措辞只有 uploadHonesty.indexWatchNotice 一处 -->
            <p
              v-if="indexWatchText"
              class="files-notice"
              :class="`tone-${indexWatchText.tone}`"
              data-testid="files-index-watch"
              :data-index-watch-state="indexWatchState"
            >
              {{ indexWatchText.text }}
            </p>

            <p class="files-notice tone-info" data-testid="files-approve-gate">
              {{ APPROVE_GATE_NOTE }}
            </p>
          </div>

          <div class="files-filters">
            <div class="files-field">
              <label class="files-fl" for="files-filter-status">状态</label>
              <select
                id="files-filter-status"
                v-model="filters.status"
                class="files-fs"
                data-testid="files-filter-status"
              >
                <option value="">全部状态</option>
                <option v-for="opt in UPLOAD_STATUS_OPTIONS" :key="opt.value" :value="opt.value">
                  {{ opt.label }}（{{ opt.value }}）
                </option>
              </select>
            </div>

            <div class="files-field">
              <label class="files-fl" for="files-filter-media">文件类型</label>
              <select
                id="files-filter-media"
                v-model="filters.media_type"
                class="files-fs"
                data-testid="files-filter-media"
              >
                <option value="">全部类型</option>
                <option v-for="opt in MEDIA_TYPE_OPTIONS" :key="opt.value" :value="opt.value">
                  {{ opt.label }}
                </option>
              </select>
            </div>

            <div class="files-field">
              <label class="files-fl" for="files-filter-since">此时间之后</label>
              <input
                id="files-filter-since"
                v-model="filters.since"
                class="files-fi"
                type="text"
                placeholder="如 2026-10-01"
                data-testid="files-filter-since"
              />
            </div>

            <div class="files-field">
              <label class="files-fl" for="files-filter-limit">最多显示</label>
              <input
                id="files-filter-limit"
                v-model.number="filters.limit"
                class="files-fi files-fi-num"
                type="number"
                min="1"
                max="200"
                data-testid="files-filter-limit"
              />
            </div>

            <div class="files-field files-field-action">
              <button
                class="files-apply"
                type="button"
                :disabled="loading"
                data-testid="files-apply"
                @click="applyFilters"
              >
                {{ loading ? '应用中…' : '应用筛选' }}
              </button>
            </div>
          </div>

          <p v-if="error" class="files-error" data-testid="files-error">{{ error }}</p>
          <p v-if="loading" class="files-hint" data-testid="files-loading">
            正在加载上传记录…
          </p>
          <p v-else-if="!listRows.length && !error" class="files-empty" data-testid="files-empty">
            {{ emptyText }}
          </p>
          <ul v-else class="files-rows" data-testid="files-list">
            <FilesUploadRow
              v-for="row in listRows"
              :key="row.key"
              :row="row"
              @toggle="toggleRow"
              @approve="approveRow"
            />
          </ul>

          <details class="files-help">
            <summary>数据说明</summary>
            <p class="files-help-body" data-testid="files-retry-note">{{ RETRY_HONESTY_TEXT }}</p>
          </details>
        </section>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 类名统一 files- 前缀：Tailwind v4 的 @layer utilities 会生成同名工具类，
   撞上就会出现「只声明了部分属性、其余被工具类接管」的怪象（仓库已出过两次事故：
   .collapse、.result-caption）。 */
.files-page {
  display: flex;
  height: 100vh;
  width: 100vw;
  overflow: hidden;
  background: var(--color-void);
}
.files-center {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  height: 100%;
  /* 侧栏收缩会改变主区宽度：顶栏/卡片按内容宽度收放。 */
  container: files-page / inline-size;
}
.files-topbar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 16px;
  min-height: var(--topbar-h);
  padding: 0 var(--page-pad-x);
  border-bottom: 1px solid var(--color-line);
  background: rgba(255, 255, 255, 0.94);
  backdrop-filter: blur(12px);
}
.files-tb-left {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
/* 页面标题是深色主信息；蓝色只留给主操作与链接，不让顶栏次操作与主 CTA 争抢焦点。 */
.files-tb-title {
  font-size: 16px;
  font-weight: 600;
  color: var(--color-text);
  letter-spacing: -0.01em;
}
.files-tb-note {
  font-size: 13.5px;
  color: var(--color-muted);
}
.files-tb-action {
  margin-left: auto;
  font: inherit;
  font-size: 13.5px;
  font-weight: 500;
  padding: 6px 14px;
  border-radius: 8px;
  border: 1px solid var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-body);
  box-shadow: var(--shadow-xs);
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.files-tb-action:hover:not(:disabled) {
  border-color: var(--color-accent);
  color: var(--color-accent);
  background: var(--color-accent-soft);
}
.files-tb-action:disabled {
  opacity: 0.6;
  cursor: default;
}
.files-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 20px var(--page-pad-x) 40px;
  width: 100%;
}
/* 宽屏：上传区与记录列表并排，概览条保持全宽。 */
@container files-page (min-width: 1240px) {
  .files-split {
    display: grid;
    grid-template-columns: minmax(360px, 440px) minmax(0, 1fr);
    gap: 20px;
    align-items: start;
  }
}
.files-h2 {
  margin: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-text);
  letter-spacing: -0.01em;
}
/* 列表头：标题 + 本页条数一行放完（原来下面还有一行小字重复同一个口径）。 */
.files-list-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}
.files-count {
  font-size: 13.5px;
  color: var(--color-muted);
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}
/* 状态提示区：处理器心跳 / 索引自动刷新 / 复核闸门各占一行，统一浅底细描边卡片。 */
.files-notices {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 12px;
}
.files-notice {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.65;
  padding: 8px 12px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
  color: var(--color-body);
  word-break: break-word;
}
.files-notice.is-ok {
  border-color: rgba(21, 128, 61, 0.22);
  background: var(--color-ok-soft);
  color: var(--color-text);
}
.files-notice.is-warn,
.files-notice.tone-warn {
  border-color: rgba(180, 83, 9, 0.24);
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.files-notice.tone-info {
  border-color: rgba(29, 78, 216, 0.16);
  background: var(--color-info-soft);
  color: var(--color-text);
}
/* 筛选区做成一张浅雾卡片：标签在上、控件在下，白底控件落在浅灰面板里层级分明。 */
.files-filters {
  display: flex;
  align-items: flex-end;
  gap: 14px;
  flex-wrap: wrap;
  padding: 12px 14px;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-surface-subtle);
}
.files-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.files-field-action {
  margin-left: auto;
}
.files-fl {
  font-size: 13.5px;
  font-weight: 500;
  color: var(--color-muted);
}
.files-fs,
.files-fi {
  font: inherit;
  font-size: 13.5px;
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-text);
  box-shadow: var(--shadow-xs);
  transition: border-color 0.15s, box-shadow 0.15s;
}
.files-fs:focus-visible,
.files-fi:focus-visible {
  outline: none;
  border-color: var(--color-accent);
  box-shadow: 0 0 0 3px var(--color-accent-soft);
}
.files-fs {
  width: 180px;
  min-width: 0;
}
.files-fi {
  width: 170px;
}
.files-fi-num {
  width: 84px;
  font-family: var(--font-mono);
}
.files-apply {
  font: inherit;
  font-size: 13.5px;
  font-weight: 600;
  padding: 6px 16px;
  border-radius: 8px;
  border: 1px solid rgba(29, 78, 216, 0.34);
  background: var(--color-panel);
  color: var(--color-accent);
  box-shadow: var(--shadow-xs);
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s, color 0.15s;
}
.files-apply:hover:not(:disabled) {
  background: var(--color-accent);
  border-color: var(--color-accent);
  color: #ffffff;
}
.files-apply:disabled {
  opacity: 0.6;
  cursor: default;
}
.files-rows {
  list-style: none;
  margin: 12px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.files-hint,
.files-empty {
  font-size: 13.5px;
  color: var(--color-muted);
  line-height: 1.7;
}
.files-empty {
  margin: 12px 0 0;
  padding: 22px 0;
  text-align: center;
}
.files-error {
  font-size: 13.5px;
  color: var(--color-danger);
  padding: 10px 11px;
  border-left: 2px solid var(--color-danger);
  background: var(--color-danger-soft);
  border-radius: 6px;
  word-break: break-all;
}
/* 长说明收进折叠区：默认收起，点开才展开，避免正文被三行免责说明挤走。 */
.files-help {
  margin-top: 16px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
}
.files-help > summary {
  padding: 8px 12px;
  font-size: 13.5px;
  font-weight: 500;
  color: var(--color-muted);
  cursor: pointer;
  list-style: none;
}
.files-help > summary::-webkit-details-marker {
  display: none;
}
.files-help > summary::before {
  content: '▸ ';
  font-size: 13.5px;
}
.files-help[open] > summary::before {
  content: '▾ ';
}
.files-help-body {
  margin: 0;
  padding: 10px 12px 12px;
  border-top: 1px solid var(--color-line);
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-body);
  /* 这段文案里用 \n 分段，靠 pre-line 真的换行 */
  white-space: pre-line;
}

/* 窄宽度下顶栏说明让位给标题与刷新按钮，避免按钮被挤出可视区。 */
@container files-page (max-width: 760px) {
  .files-topbar {
    padding: 10px 16px;
    min-height: 48px;
  }
  .files-tb-note {
    display: none;
  }
}
</style>
