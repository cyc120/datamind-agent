<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import VerificationTable from '../industrial/VerificationTable.vue'
import AppIcon from '../ui/AppIcon.vue'
import BrandMark from '../ui/BrandMark.vue'
import type { AppIconName } from '../ui/appIcons'
import { csrf, listDocuments } from '../../api/client'
import type { ChatMessage, Citation, DocumentRef, DocumentSummary, TraceEvent } from '../../api/types'
import { errorTextFrom, indexNoteText } from '../files/uploadHonesty'
import { citationOcrState, citationOcrText } from './citationHonesty'
import {
  identityOf,
  pruneSelection,
  selectionPruneNotice,
  selectionProblem,
  type SelectionIdentity,
} from './documentSelection'
import { runErrorLine, runRecordLink, runStoppedNotice, traceErrorLine } from './runErrors'
import { hasOverflow, isAtBottom, type ScrollMetrics } from './scrollFollow'
import { copyPlainText } from './clipboard'
import { editSource, regenerateLabel, regenerateSource } from './regenerate'
import { renderMarkdown } from '../wiki/markdown'
import { CODE_COPY_CLASS, CODE_COPY_LABEL, decorateCodeBlocks } from './codeBlocks'
import { traceMark } from './traceMark'
import { isComposingKey } from './ime'
import { questionBudget } from './inputBudget'
import { messageTime } from './messageTime'
import { isUiMode, MODE_OPTIONS, modeLabel } from './modes'
import { runStatusText } from '../runs/runStatus'
import { DRAFT_LABEL, DRAFT_NOTE, DRAFT_TRUNCATED_NOTE } from './answerDraft'
import { contextFact, elapsedFact, snapshotFact, verificationFact } from './answerFacts'
import {
  CLARIFY_LEAD,
  CLARIFY_NEED_ONE,
  CLARIFY_SEND_LABEL,
  clarificationSlots,
  composeFollowUp,
  hasAnyPick,
} from './clarification'
import { filterDocuments, FILTER_PLACEHOLDER, hiddenSelectedCount, NO_MATCH_TEXT } from './documentFilter'
import { currentPlatformBlob, editSubmitShortcutLabel, newChatShortcutLabel } from './shortcut'
import { citationNumber, MARKER_MISSING_HINT, MARKER_FLASH_MS, markerFoundHint } from './citationMarker'
import {
  canLoadTrace,
  TRACE_LOAD_HINT,
  TRACE_LOAD_LABEL,
  TRACE_LOADING_LABEL,
} from './traceRestore'
import { clearDraft, readDraft, writeDraft } from './draft'

const props = defineProps<{
  messages: ChatMessage[]
  running: boolean
  /** 当前会话标识（没有活动会话时传空）：草稿按它隔离存放，切走再回来字还在。 */
  sessionKey?: string
  /** 上一问实际带上的上文被裁剪时的说明（空串 = 没有裁剪，不显示）。 */
  historyNotice?: string
  /** 重新生成/编辑时参数是兜底的说明（空串 = 不显示）。 */
  rerunNotice?: string
  /** 深链带来的「问数范围」：**必须显示在控件上**，否则界面写「自动判断」而那次提问其实按别的范围问的。 */
  requestedMode?: string
  /** 当前证据检视台已加载的 runId 与节点数，用于回答卡片上准确表达「当前正在对照」。 */
  evidenceRunId?: string | null
  evidenceNodeCount?: number
  splitActive?: boolean
}>()

const emit = defineEmits<{
  (e: 'clarify', payload: { messageId: string; question: string }): void
  (e: 'loadTrace', payload: { messageId: string; runId: string }): void
  (e: 'send', payload: { question: string; mode: string; documentRefs?: DocumentRef[] }): void
  /** 「停止生成」：中断本页这次的流式接收（服务端那次运行可能仍在继续）。 */
  (e: 'stop'): void
  /** 「重新生成」：用那条回答当时的提问参数原位重跑（判定见 chat/regenerate.ts）。 */
  (e: 'regenerate', payload: { messageId: string }): void
  /** 「编辑已发问题」：改写最后一条提问并在原位重跑（同一判定模块）。 */
  (e: 'edit', payload: { messageId: string; question: string }): void
  /** 打开该次运行的证据星链（宽屏并排展开，窄屏切入证据轨迹视图）。 */
  (e: 'openEvidence', payload: { runId?: string | null }): void
  /** 悬停引用卡片时高亮对应星链节点（纯本地高亮）。 */
  (e: 'hoverCitation', citation: Citation | null): void
  /** 点击定位某条引用在星链中的对应节点并展开详情。 */
  (e: 'inspectCitation', payload: { citation: Citation; runId?: string | null }): void
  /**
   * 「整理为知识词条」的生命周期事件。
   *
   * WHY 要 emit 而不是纯内部状态：整理任务是一个**跨页面的对象**（提交后落在
   * `/#/wiki/:entryId` 的草稿上，状态还要靠轮询 `GET /v1/wiki/builds/{id}`），
   * 外壳（例如侧栏的「知识图谱」入口）可能需要据此提示或刷新。
   * 本组件**自己**完成请求、状态与轮询 —— 父组件 MainPage 不在本次改动范围内，
   * 也没有必要让父组件替每条消息记住整理状态；emit 只作通知，没有监听者时
   * 什么也不会发生（Vue 对无人监听的 emit 是静默的）。
   */
  (e: 'organize', payload: { messageId: string; runId: string; phase: BuildPhase; buildId: string }): void
}>()

/** 路由实例：整理成功后「查看草稿」要跳到 `/#/wiki/:entryId?revision=…` 的深链。 */
const router = useRouter()

/** 跳到这次运行在「运行记录」里的详情。没有 run_id 时按钮本身不渲染（不造空链接）。 */
function openRun(runId?: string | null): void {
  const link = runRecordLink(runId)
  if (!link) return
  void router.push(link)
}

const input = ref('')
const mode = ref('auto')
const textarea = ref<HTMLTextAreaElement | null>(null)
const scrollBox = ref<HTMLElement | null>(null)
let unmounted = false

const MODES = MODE_OPTIONS

/** 建议问题：沿用原有的示例问题，改用统一线描图标与场景标签。 */
const CHIPS: { label: string; category: string; icon: AppIconName; question: string; mode: string }[] = [
  { label: '销售额前三', category: 'SQL 问数', icon: 'sql', question: '2025年销售额最高的前三个产品是什么？', mode: 'retail' },
  { label: 'VIP 客户数', category: 'SQL 问数', icon: 'sql', question: 'VIP客户有多少人？', mode: 'retail' },
  { label: '各大区销售', category: 'SQL 问数', icon: 'sql', question: '2024年每个大区的销售额分别是多少？', mode: 'retail' },
  { label: '退款条件', category: '文档溯源', icon: 'doc', question: '七天无理由退款的条件是什么？', mode: 'rag' },
  { label: '耳机续航', category: '文档溯源', icon: 'doc', question: '无线降噪耳机Pro的续航时间是多少？', mode: 'rag' },
  {
    label: '工业温度核验',
    category: '跨源核验',
    icon: 'shield',
    question: '2026年9月A102工序30哪些批次温度超限？生产记录和质检报告是否一致？',
    mode: 'industrial',
  },
  { label: '工业批次数', category: 'SQL 问数', icon: 'sql', question: '2026年9月A102工序30有多少个已测量批次？', mode: 'industrial_sql' },
]

const EVENT_LABEL: Record<string, string> = {
  'run.started': '开始运行',
  'intent.analyzed': '意图分析与工具决策',
  'query.parsed': '理解问题',
  'plan.created': '生成执行计划',
  'tool.started': '调用工具',
  'retrieval.completed': '检索完成',
  'sql.validated': 'SQL 校验通过',
  'sql.executed': '查询执行完成',
  'verification.passed': '验证通过',
  'verification.failed': '验证未通过',
  'evidence.attached': '证据已关联',
  'answer.synthesized': '整理自然语言回答',
  'answer.completed': '生成答案',
  'answer.abstained': '证据不足，拒绝作答',
  'answer.clarification': '需要澄清',
  'run.failed': '运行失败',
}

const TOOL_LABEL: Record<string, string> = {
  nl2sql: 'SQL 生成',
  'knowledge.retrieve': '文档检索',
  'industrial.compare': '工业跨源核验',
  'evidence_graph': '跨源证据图',
  'llm.direct': '直接对话',
  postgresql: '只读数据库',
}

const ROUTE_LABEL: Record<string, string> = {
  direct: '直接对话',
  sql: 'SQL 问数',
  rag: '文档检索',
  industrial: '工业核验',
  cross_source: '跨源核验',
  clarify: '追问澄清',
}

function eventLabel(ev: TraceEvent): string {
  const base = EVENT_LABEL[ev.event_type] ?? ev.event_type
  if (ev.tool_name && TOOL_LABEL[ev.tool_name]) return `${base} · ${TOOL_LABEL[ev.tool_name]}`
  return base
}

/** 展示「意图分析与工具决策」等步骤的一句话说明，让用户直观看到为什么调或不调工具。 */
function eventNote(ev: TraceEvent): string {
  const out = ev.output_summary
  if (!out || typeof out !== 'object') return ''
  if (ev.event_type === 'intent.analyzed') {
    const route = typeof out.route === 'string' ? out.route : ''
    const needTool = out.need_tool === true
    const routeName = ROUTE_LABEL[route] ?? route
    const decision = needTool
      ? `调用工具（${routeName || '自动'}）`
      : route === 'clarify'
        ? '先澄清条件'
        : '无需调用工具'
    const reason = typeof out.reason === 'string' ? out.reason.trim() : ''
    return reason ? `${decision} · ${reason}` : decision
  }
  return ''
}

const isEmpty = computed(() => props.messages.length === 0)

/* ══════════════════════════════════════════════════════════════════════════
   「限定文件」：把 `document_refs` 的四元组从 `/v1/documents` 交给问答。

   WHY 必须有这一块：上传的文件只有在 `searchable === true` 时才可以被回答引用，
   而在此之前前端根本没有 `document_refs` 的调用方 —— 用户传了文件、也复核了，
   问答却永远只用固定集合，选择文件这件事在界面上不存在。

   四条不许含糊的规则：
   1. **只在可检索时才能勾选**：`searchable===false` 的行照常列出（并说明原因），
      但勾选框禁用 —— 不给一个「选了也不会有证据」的入口；
   2. **四元组必须齐全**：`document_id` / `document_version` / `source_sha256` /
      `parser_version` 缺一不可（服务端 `document_selection` 逐字段校验）。缺
      `parser_version` 的行同样禁用并说明原因，不拿空串去撞 422；
   3. **最多 8 个**（服务端 `MAX_SELECTED_DOCUMENTS`），超出由本地拦下；
   4. **指定文件只对文档问答有意义**：一旦选中文件，本次请求按 `rag` 提交，
      模式选择器同时禁用并说明原因（服务端对其它路由返回
      `DOCUMENT_SELECTION_MODE_INVALID`，不在客户端制造这次失败）。
   ══════════════════════════════════════════════════════════════════════════ */
const MAX_SELECTED_DOCUMENTS = 8
const documents = ref<DocumentSummary[]>([])
const documentsLoading = ref(false)
const documentsError = ref('')
const documentsLoaded = ref(false)
const fileMenuOpen = ref(false)
const docselEl = ref<HTMLElement | null>(null)
const docFilterEl = ref<HTMLInputElement | null>(null)
const selectedIds = ref<string[]>([])
/** 选择时的身份快照：刷新后靠它判断「同一个 id 是不是已经换了版本」。 */
const selectedSnapshot = reactive<Record<string, SelectionIdentity>>({})
/** 刷新后如实说明哪些选择被取消了；没有变化时为空串。 */
const selectionNotice = ref('')

const selectedDocuments = computed(() =>
  documents.value.filter((d) => selectedIds.value.includes(d.document_id)),
)

/** 只有检索器真的读得到、且四元组**逐字段**合服务端要求时才允许勾选。
 *  `selectionProblem` 是 `datamind/knowledge.py::document_selection` 的镜像——
 *  只检查 parser_version 是不够的：doc_version 为 null、sha256 少一位都会被 422 拒。 */
function selectable(d: DocumentSummary): boolean {
  return d.searchable === true && selectionProblem(d) === ''
}

function unselectableReason(d: DocumentSummary): string {
  if (d.searchable !== true) return indexNoteText(d.index_note)
  return selectionProblem(d) || '不能作为显式来源提交'
}

function isSelected(d: DocumentSummary): boolean {
  return selectedIds.value.includes(d.document_id)
}

function toggleDoc(d: DocumentSummary): void {
  if (!selectable(d)) return
  if (isSelected(d)) {
    selectedIds.value = selectedIds.value.filter((id) => id !== d.document_id)
    delete selectedSnapshot[d.document_id]
    return
  }
  if (selectedIds.value.length >= MAX_SELECTED_DOCUMENTS) return
  selectedIds.value = [...selectedIds.value, d.document_id]
  // 记下**当时**的身份：刷新后同一个 id 换了版本要能看出来。
  selectedSnapshot[d.document_id] = identityOf(d)
}

function clearDocs(): void {
  for (const id of selectedIds.value) delete selectedSnapshot[id]
  selectedIds.value = []
}

/** `/v1/documents` 的列表口径（doc_version / sha256）→ 请求口径（document_version / source_sha256）。 */
const documentRefs = computed<DocumentRef[]>(() =>
  selectedDocuments.value.map((d) => ({
    document_id: d.document_id,
    document_version: d.doc_version,
    source_sha256: d.sha256,
    parser_version: d.parser_version as string,
  })),
)

/** 重新读取文件列表（`loadDocuments(true)`）：此前 `force` 参数写了却没有调用点——
 *  于是刚复核通过的文件在本页永远选不到。 */
function reloadDocuments(): void {
  void loadDocuments(true)
}

async function loadDocuments(force = false): Promise<void> {
  if (documentsLoading.value) return
  if (documentsLoaded.value && !force) return
  documentsLoading.value = true
  documentsError.value = ''
  try {
    const result = await listDocuments()
    documents.value = result.documents ?? []
    documentsLoaded.value = true
    // 消失的与被换版的都取消选择：不要继续带着一份过期的引用提交，
    // 也不要让同一个 id 悄悄换成新版本（用户以为在问的那一版已经不是它了）。
    const pruned = pruneSelection(selectedIds.value, documents.value, selectedSnapshot)
    for (const id of [...pruned.vanished, ...pruned.changed, ...pruned.unusable]) {
      delete selectedSnapshot[id]
    }
    selectedIds.value = pruned.keep
    selectionNotice.value = selectionPruneNotice(pruned) ?? ''
  } catch (e) {
    documentsError.value = errorTextFrom(e, '读取文件列表失败')
  } finally {
    documentsLoading.value = false
  }
}

function toggleFileMenu(): void {
  fileMenuOpen.value = !fileMenuOpen.value
  if (fileMenuOpen.value) {
    void loadDocuments()
    nextTick(() => docFilterEl.value?.focus())
  }
}

function onDocumentClick(event: MouseEvent): void {
  if (!fileMenuOpen.value) return
  const target = event.target as Node | null
  if (target && docselEl.value?.contains(target)) return
  fileMenuOpen.value = false
}

function submit() {
  // 超过服务端上限就**不发**：否则用户看到的是一次 422「运行失败」，而不是「你贴的内容太长了」。
  // 按钮也会置灰，但这里再判一次——不许只靠按钮状态挡。
  if (budget.value.level === 'over') return
  const q = input.value.trim()
  if (!q || props.running) return
  const refs = documentRefs.value
  // 自己发消息 = 明确要看最新内容：重新跟随底部（用户意图优先于当前位置）。
  followBottom.value = true
  // 指定了文件就按文档问答提交（服务端只在该路由接受 document_refs）。
  emit('send', { question: q, mode: refs.length ? 'rag' : mode.value, documentRefs: refs })
  // 这一问已经发出去了：输入框与草稿一起清掉（否则下次回到这个会话，输入框里又冒出已发送的问题）。
  input.value = ''
  clearDraft(props.sessionKey)
  nextTick(() => {
    if (textarea.value) textarea.value.style.height = 'auto'
  })
}

function askChip(c: { question: string; mode: string }) {
  if (props.running) return
  // 建议问题自带模式：清掉限定文件，避免「点了销售额却仍只查文件」。
  clearDocs()
  mode.value = c.mode
  followBottom.value = true
  emit('send', { question: c.question, mode: c.mode })
}

/** 这条消息该显示的时间（服务端时间优先；没有则用本机时间并**标出来源**）。 */
function messageTimeOf(m: ChatMessage) {
  return messageTime(m.startedAt, m.localAt)
}

/** 文件列表的筛选词与结果（列表是一次全量返回的，所以本地筛选不存在「还没加载出来」的谎）。 */
const docFilter = ref('')
const visibleDocuments = computed(() => filterDocuments(documents.value, docFilter.value))
/** 被筛掉、但仍然选中的文件数：只说「筛选不影响已选」，别让用户以为选择丢了。 */
const hiddenSelected = computed(
  () => hiddenSelectedCount(documents.value, docFilter.value, (d) => isSelected(d)),
)

/** 深链带来的范围落到控件上：界面显示的范围必须与实际发出去的一致。
 *
 *  ⚠️ `immediate: true` 不是可选项：现在之所以能生效，靠的是「父组件 onMounted 在子组件挂载
 *  **之后**才写 deepLinkMode」——一旦将来把深链处理挪到挂载前，prop 初值就已经是目标值，
 *  不带 immediate 的 watch **一次都不会触发**，控件停回「自动判断」而没人发现。
 */
watch(
  () => props.requestedMode,
  (value) => {
    if (isUiMode(value)) mode.value = String(value)
  },
  { immediate: true },
)

/** 答案的执行事实：语义校验（executed ≠ semantically_verified）与上文实际用量。 */
function verificationOf(m: ChatMessage) {
  return verificationFact(m.sqlResult as never)
}

function contextOf(m: ChatMessage) {
  return contextFact(m.historySent, m.turnsUsed)
}

/** 答案基于哪份数据、算了多久：按路线取（SQL 的耗时在 sql_result，RAG 的单独记）。 */
function provenanceFactsOf(m: ChatMessage) {
  const sql = m.sqlResult as { elapsed_ms?: number } | undefined
  const industrial = m.industrialResult as { elapsed_ms?: number } | undefined
  // 三个路线各自的耗时字段都不同名：SQL 的在 sql_result，RAG 的单独记，工业的在 industrial_result
  if (m.sqlResult) {
    return [snapshotFact(m.sqlResult as never), elapsedFact('sql', sql?.elapsed_ms)]
  }
  if (m.ragElapsedMs) return [elapsedFact('rag', m.ragElapsedMs)]
  if (industrial) return [elapsedFact('industrial', industrial.elapsed_ms)]
  return [{ tone: 'none', text: '', title: '' }]
}

/** 有内容才显示的事实行（都没有时这一块整个不出现）。 */
function factsOf(m: ChatMessage) {
  return [...provenanceFactsOf(m), verificationOf(m), contextOf(m)].filter((fact) => fact.text !== '')
}

/** 澄清补充：每条消息一组「槽位 → 选中的值」；点同一个值再点一次＝取消。 */
const clarifyPicks = ref<Record<string, Record<string, string>>>({})

function slotsOf(m: ChatMessage) {
  return clarificationSlots(m.clarification)
}

function picksOf(m: ChatMessage): Record<string, string> {
  return clarifyPicks.value[m.id] ?? {}
}

function pickClarification(m: ChatMessage, slot: string, value: string): void {
  const current = { ...picksOf(m) }
  if (current[slot] === value) delete current[slot]
  else current[slot] = value
  clarifyPicks.value = { ...clarifyPicks.value, [m.id]: current }
}

/** 原问题＝这条回答前面那条用户提问的原文（补充要拼在它后面）。 */
function originalQuestionOf(m: ChatMessage): string {
  const index = props.messages.findIndex((message) => message.id === m.id)
  const user = index > 0 ? props.messages[index - 1] : null
  return typeof user?.content === 'string' ? user.content : ''
}

function clarifyReady(m: ChatMessage): boolean {
  return hasAnyPick(picksOf(m))
}

function submitClarification(m: ChatMessage): void {
  if (!clarifyReady(m)) return
  const question = composeFollowUp(originalQuestionOf(m), slotsOf(m), picksOf(m))
  if (!question.trim()) return
  emit('clarify', { messageId: m.id, question })
}

const clarifyLead = CLARIFY_LEAD
const clarifyNeedOne = CLARIFY_NEED_ONE
const clarifySendLabel = CLARIFY_SEND_LABEL

/** 快捷键提示按平台显示（与 SideNav 共用同一个探测与文案来源）。 */
const newChatKey = newChatShortcutLabel(currentPlatformBlob())
const editSubmitKey = editSubmitShortcutLabel(currentPlatformBlob())

/** 提问长度预算：接近上限就提示、超了就**拒发并说明**（服务端 2000 字上限，超了是 422）。 */
const budget = computed(() => questionBudget(input.value))
/** 编辑框里的问题同样要受服务端上限约束（编辑也是一次提问）。 */
const editBudget = computed(() => questionBudget(editDraft.value))

/** 输入框随内容长高，最多 180px，超过后内部滚动 */
function autoGrow() {
  const el = textarea.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 180)}px`
}

/** 是否跟随到底部。正常聊天页的行为：用户本来就在底部时自动跟随；一旦往上翻去读旧内容，
    就不再把他拽下去，而是给一个「回到底部」入口（此前无条件拉到底，读到一半会被打断）。 */
const followBottom = ref(true)
const scrollMetrics = ref<ScrollMetrics>({ scrollTop: 0, scrollHeight: 0, clientHeight: 0 })

/** 只有内容确实溢出、且用户已经离开底部时才显示入口（没有可滚区域时它是噪音）。 */
const showJumpToBottom = computed(
  () => !followBottom.value && hasOverflow(scrollMetrics.value),
)

function readScrollMetrics(): ScrollMetrics {
  const el = scrollBox.value
  if (!el) return { scrollTop: 0, scrollHeight: 0, clientHeight: 0 }
  return { scrollTop: el.scrollTop, scrollHeight: el.scrollHeight, clientHeight: el.clientHeight }
}

function onMessagesScroll(): void {
  scrollMetrics.value = readScrollMetrics()
  followBottom.value = isAtBottom(scrollMetrics.value)
}

/** 新消息 / 流式增量跟着滚到底——但**只在用户本来就在底部时**（`force` 见下）。 */
function scrollToEnd(force = false): void {
  const el = scrollBox.value
  if (!el) return
  if (!force && !followBottom.value) return
  el.scrollTop = el.scrollHeight
  followBottom.value = true
  scrollMetrics.value = readScrollMetrics()
}

/** 「回到底部」/ 自己发消息：明确要求跟随时用（用户意图优先于位置）。 */
function jumpToBottom(): void {
  scrollToEnd(true)
}

/* ── 输入草稿：按会话隔离（大众 AI 应用的常规行为）─────────────────────
   此前输入框是纯组件内状态：点侧边栏另一个会话，正在写的那段问题就没了。
   规则（键名、空白不落盘、长度上限、失败静默）全在 chat/draft.ts，这里只负责时机。 */

let draftTimer: number | null = null

/** 输入时防抖落盘：逐键写 localStorage 太浪费，但也不能只在失焦时才存（关掉标签页就丢了）。 */
function scheduleDraftSave(): void {
  if (draftTimer !== null) window.clearTimeout(draftTimer)
  draftTimer = window.setTimeout(() => {
    draftTimer = null
    writeDraft(props.sessionKey, input.value)
  }, 400)
}

/** 立刻落盘（切会话/卸载/发送前用，不能再等防抖）。 */
function flushDraft(): void {
  if (draftTimer !== null) {
    window.clearTimeout(draftTimer)
    draftTimer = null
  }
  writeDraft(props.sessionKey, input.value)
}

watch(
  () => props.sessionKey,
  (_next, previous) => {
    // 先按**旧**键存下刚写的内容，再读新会话的草稿。
    if (draftTimer !== null) {
      window.clearTimeout(draftTimer)
      draftTimer = null
    }
    writeDraft(previous, input.value)
    input.value = readDraft(props.sessionKey)
    cancelEdit()
    fileMenuOpen.value = false
    autoGrow()
  },
)

/* ── 消息级动作：复制 ───────────────────────────────────────────────── */

/** 每条消息上一次复制的结果（成功/失败/空），失败必须说出来，不能显示「已复制」。 */
const copyState = ref<Record<string, { ok: boolean; text: string }>>({})
const copyResetTimers = new Map<string, number>()
const codeCopyTimers = new Set<number>()

async function copyAnswer(m: ChatMessage): Promise<void> {
  const prevTimer = copyResetTimers.get(m.id)
  if (prevTimer != null) {
    window.clearTimeout(prevTimer)
    copyResetTimers.delete(m.id)
  }
  const outcome = await copyPlainText(m.content)
  copyState.value = { ...copyState.value, [m.id]: outcome }
  if (outcome.ok) {
    const timer = window.setTimeout(() => {
      copyResetTimers.delete(m.id)
      const next = { ...copyState.value }
      delete next[m.id]
      copyState.value = next
    }, 2000)
    copyResetTimers.set(m.id, timer)
  }
}

/* ── 代码块复制：委派在答案容器上 ─────────────────────────────────────
   按钮是 v-html 内容的一部分（由 chat/codeBlocks.ts 的纯函数插入），所以用**事件委派**
   而不是给每个按钮绑 handler：v-html 重新渲染时不需要重新绑定。
   复制的是**这一块**的代码（用户要的通常是那段 SQL/命令），不是整条回答。 */

function answerHtml(content: string): string {
  return decorateCodeBlocks(renderMarkdown(content))
}

function jumpToCitation(marker: HTMLElement): void {
  const number = citationNumber(marker.textContent)
  const bubble = marker.closest('.bubble')
  const cite = number && bubble ? bubble.querySelector(`.cite[data-cite-index="${number}"]`) : null
  if (!cite) {
    // 角标说有这条来源、下面却列不出来：**说出来**，不要让点击悄无声息。
    marker.title = MARKER_MISSING_HINT
    return
  }
  marker.title = markerFoundHint(number as number)
  cite.classList.add('is-flash')
  cite.scrollIntoView({ block: 'center', behavior: 'smooth' })
  const answerEl = marker.closest('.answer') as HTMLElement | null
  const messageId = answerEl?.dataset.messageId
  if (props.splitActive && messageId && number) {
    const message = props.messages.find((item) => item.id === messageId)
    const picked = message?.citations?.[number - 1]
    if (picked) emit('inspectCitation', { citation: picked, runId: message?.runId })
  }
  window.setTimeout(() => cite.classList.remove('is-flash'), MARKER_FLASH_MS)
}

async function onAnswerClick(event: MouseEvent): Promise<void> {
  const target = event.target as HTMLElement | null
  // 引用角标 `[n]`：跳到并高亮下面那条来源（这是答案里最有信息量的可点元素）。
  const marker = target?.closest?.('.wkm-marker') as HTMLElement | null
  if (marker) {
    jumpToCitation(marker)
    return
  }
  const button = target?.closest?.(`.${CODE_COPY_CLASS}`) as HTMLElement | null
  if (!button) return
  const block = button.closest('pre.md-pre')
  const text = block?.querySelector('code')?.textContent ?? ''
  const outcome = await copyPlainText(text)
  // 直接把结果写在按钮上：它属于 v-html 的内容，Vue 不会在正文没变时覆盖它；
  // 失败也要写出来（与消息级复制同一套口径，见 chat/clipboard.ts）。
  button.textContent = outcome.text
  if (!outcome.ok) {
    button.classList.add('is-failed')
  } else {
    button.classList.remove('is-failed')
    const timer = window.setTimeout(() => {
      codeCopyTimers.delete(timer)
      if (button.isConnected) button.textContent = CODE_COPY_LABEL
    }, 2000)
    codeCopyTimers.add(timer)
  }
}

/* ── 消息级动作：重新生成 ─────────────────────────────────────────────
   「能不能重新生成」与「重跑哪一问」是同一个判定，所以按钮的显示条件与外壳的动作
   都调 `regenerateSource`：只有最后一条回答、且当时记录了提问参数时才成立。 */

function canRegenerate(m: ChatMessage): boolean {
  return regenerateSource(props.messages, m.id, props.running).ok
}

/* ── 消息级动作：编辑已发问题 ─────────────────────────────────────────
   与重新生成同一套纪律（只允许最后一条提问、必须沿用当时的参数），判定同样来自
   chat/regenerate.ts::editSource —— 按钮的显示条件与外壳的动作调同一个判定。 */

const editingId = ref<string | null>(null)
const editDraft = ref('')
/** 提交被拒时留在编辑框里的原因：**绝不能把用户刚写的内容静默丢掉**。 */
const editError = ref('')

function canEdit(m: ChatMessage): boolean {
  return editSource(props.messages, m.id, props.running).ok
}

function startEdit(m: ChatMessage): void {
  if (!canEdit(m)) return
  editingId.value = m.id
  editDraft.value = m.content
  editError.value = ''
  nextTick(() => {
    const el = document.querySelector<HTMLTextAreaElement>('[data-testid="chat-edit-input"]')
    el?.focus()
  })
}

function cancelEdit(): void {
  editingId.value = null
  editDraft.value = ''
  editError.value = ''
}

function commitEdit(m: ChatMessage): void {
  const question = editDraft.value.trim()
  if (!question) return // 空内容：提交键本身就是禁用态，这里静默保持即可（没有内容会丢）
  if (editBudget.value.level === 'over') {
    // 与「被拒时不许静默丢掉内容」同一套：留在编辑器里，并让上面的预算说明说清原因
    editError.value = editBudget.value.notice
    return
  }
  const decision = editSource(props.messages, m.id, props.running)
  if (!decision.ok) {
    // ⚠️ 不能 cancelEdit() 了事：那会把用户刚写的问题**静默丢掉**（编辑器一闭、什么也没发生）。
    // 与第 24 轮「重新生成是静默空操作」同一类问题，只是路径不同。留在原地并把原因说出来。
    editError.value = decision.reason
    return
  }
  editError.value = ''
  emit('edit', { messageId: m.id, question })
  cancelEdit()
}

/** 编辑框里的键盘：Ctrl/⌘+Enter 提交（单 Enter 是换行，问题是多行的），Esc 取消。 */
function onEditKeydown(event: KeyboardEvent, m: ChatMessage): void {
  // 合成中：Esc 是「取消候选」、Enter 是「选字」——都不能当成编辑框的快捷键
  if (isComposingKey(event)) return
  if (event.key === 'Escape') {
    event.preventDefault()
    cancelEdit()
    return
  }
  if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
    event.preventDefault()
    commitEdit(m)
  }
}

/**
 * 输入框的键盘：**Enter 发送**（Shift+Enter 换行）。
 *
 * ⚠️ 顺序有硬约束：**先判输入法合成，再 preventDefault**。
 *   * 合成期间按 Enter 是「选字」，不是发送——中文用户半句话被发出去就是这么来的；
 *   * 对「选字用的 Enter」调用 preventDefault 会打断输入法自己的候选提交，反而更糟。
 * 所以这里不用 Vue 的 `@keydown.enter.exact.prevent`（`.prevent` 会先于任何判断执行）。
 */
let suppressNextSlashUntil = 0
let focusSlashTimer: number | null = null

function onComposerBeforeInput(event: InputEvent): void {
  if (suppressNextSlashUntil && performance.now() <= suppressNextSlashUntil && event.data === '/') {
    event.preventDefault()
    suppressNextSlashUntil = 0
  }
}

function onComposerKeydown(event: KeyboardEvent): void {
  suppressNextSlashUntil = 0
  if (isComposingKey(event)) return
  if (event.key !== 'Enter') return
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  submit()
}


/** 编辑框旁边如实写出「这次会按什么重问」：模式与当时选定的文件数。 */
function editHint(m: ChatMessage): string {
  const decision = editSource(props.messages, m.id, props.running)
  if (!decision.ok) return decision.reason
  const refs = decision.request.documentRefs
  const limited = Array.isArray(refs) && refs.length ? `，并仍限于当时选定的 ${refs.length} 个文件` : ''
  return `将按「${modeLabel(decision.request.mode)}」重新提问${limited}；旧回答会被替换，那次运行仍留在运行记录里。`
}

watch(
  () => [props.messages.length, props.messages[props.messages.length - 1]?.content?.length ?? 0, props.running],
  () => nextTick(() => scrollToEnd()),
)

function statusText(m: ChatMessage): string {
  if (m.status === 'running') return '正在思考…'
  if (m.status === 'stopped') return '已停止'
  if (m.status === 'error') return '运行失败'
  // 终态里"没给出可用答案"的几种要各自说清，否则会掉到下面「置信度 X」那一行，
  // 把失败/拒答显示成置信度（实测漏过 NEEDS_CLARIFICATION 与两个证据类状态）。
  // ⚠️ 说法与配色**不许**在这里另写一套：`ABSTAINED` 曾经在这里被写成「证据不足」，
  // 而运行记录页写「拒答」——同一个状态两处两个词，用户会以为是两件事（见 runs/runStatus.ts）。
  const text = runStatusText(m.runStatus)
  if (text) return text
  return m.confidence ? `置信度 ${m.confidence}` : ''
}

/* ── 引用卡片：字段名读取逻辑统一收在这两个函数里 ──
   后端 citation 真实返回 quote / page_start / page_end / section_path /
   page_url / source_url；excerpt / text / page_no 只是旧数据的兜底。 */

/** 摘录文本：quote → excerpt → text，都没有则空串 */
function citationQuote(c: Citation | any): string {
  const v = c?.quote ?? c?.excerpt ?? c?.text
  return typeof v === 'string' ? v : ''
}

/** 页码标签：优先 page_start / page_end，「第 N 页」或「第 N–M 页」，无则空串 */
function citationPage(c: Citation | any): string {
  const n = (v: any) => (typeof v === 'number' && Number.isFinite(v) ? v : null)
  const start = n(c?.page_start) ?? n(c?.page_end) ?? n(c?.page_no)
  if (start == null) return ''
  const end = n(c?.page_end) ?? start
  return end !== start ? `第 ${start}–${end} 页` : `第 ${start} 页`
}

/** 章节路径：section_path 用 › 连接 */
function citationSections(c: Citation | any): string {
  const p = c?.section_path
  if (!Array.isArray(p)) return ''
  return p.filter((s: any) => typeof s === 'string' && s.trim()).join(' › ')
}

/** 链接补全：后端给的是相对路径，同源直接可用；绝对 URL 原样保留 */
function citationUrl(c: Citation | any, key: 'page_url' | 'source_url'): string {
  const v = c?.[key]
  if (typeof v !== 'string' || !v) return ''
  return /^(https?:)?\/\//i.test(v) ? v : v.startsWith('/') ? v : `/${v}`
}

/** 摘录可能很长，超过 max-height 才给「展开」；键包含消息 id 与卡片序号，避免多轮对话互相覆盖 */
const expanded = ref<Set<string>>(new Set())
const overflowing = ref<Set<string>>(new Set())
const quoteEls = new Map<string, HTMLElement>()

function citeKey(messageId: string, ci: number): string {
  return `${messageId}:${ci}`
}

function setQuoteEl(messageId: string, ci: number, el: any) {
  const key = citeKey(messageId, ci)
  if (el) quoteEls.set(key, el as HTMLElement)
  else quoteEls.delete(key)
}

function isExpanded(messageId: string, ci: number): boolean {
  return expanded.value.has(citeKey(messageId, ci))
}

function isOverflowing(messageId: string, ci: number): boolean {
  return overflowing.value.has(citeKey(messageId, ci))
}

function toggleCite(messageId: string, ci: number) {
  const key = citeKey(messageId, ci)
  const next = new Set(expanded.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  expanded.value = next
}

/** 标记哪些摘录被截断；在引用卡片渲染后与窗口变化时重算。
    注意：必须先量「已折叠」状态 —— scrollHeight 是完整内容高度、clientHeight 是
    折叠后的高度，两者可比；若在未折叠状态下量，两者恒相等，永远测不出溢出。
    量完把元素的 class 交回模板（模板按 isOverflowing / isExpanded 决定是否折叠）。 */
function markOverflow() {
  const next = new Set<string>()
  quoteEls.forEach((el, key) => {
    const wasClamped = el.classList.contains('is-clamp')
    el.classList.add('is-clamp')
    if (el.scrollHeight > el.clientHeight + 1) next.add(key)
    if (!wasClamped) el.classList.remove('is-clamp')
  })
  overflowing.value = next
}

const citationCountKey = computed(() =>
  props.messages.map((m) => `${m.id}:${m.citations?.length ?? 0}`).join('|'),
)

watch(
  citationCountKey,
  () => nextTick(markOverflow),
  { flush: 'post' },
)
/**
 * Esc = 停止生成（大众 AI 应用的常规快捷键）。
 * 只在**正在生成**且**没有在编辑提问**时生效：编辑框自己的 Esc 是「取消编辑」，
 * 两个状态互斥（生成中不允许编辑），这里再各判一次以免将来松绑后互相抢。
 */
function onWindowKeydown(event: KeyboardEvent): void {
  // 正在用输入法选字时按 Esc 是「取消候选」，绝不能顺手把正在生成的回答停掉
  if (isComposingKey(event)) return
  // `/` 快捷聚焦输入框（未在任何输入框/编辑框内且无修饰键时生效）
  if (event.key === '/' && !event.ctrlKey && !event.metaKey && !event.altKey) {
    const el = event.target as HTMLElement | null
    const typing = !!(el && (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable))
    if (!typing && textarea.value && textarea.value.offsetParent !== null) {
      event.preventDefault()
      event.stopPropagation()
      suppressNextSlashUntil = performance.now() + 150
      if (focusSlashTimer !== null) window.clearTimeout(focusSlashTimer)
      focusSlashTimer = window.setTimeout(() => {
        focusSlashTimer = null
        if (!unmounted) textarea.value?.focus()
      }, 0)
      return
    }
  }
  if (event.key !== 'Escape') return
  if (fileMenuOpen.value) {
    event.preventDefault()
    fileMenuOpen.value = false
    return
  }
  if (!props.running || editingId.value !== null) return
  event.preventDefault()
  emit('stop')
}

onMounted(() => {
  nextTick(markOverflow)
  window.addEventListener('resize', markOverflow)
  window.addEventListener('keydown', onWindowKeydown)
  document.addEventListener('click', onDocumentClick)
  // 回到这个会话：把上次没发出去的草稿放回输入框。
  input.value = readDraft(props.sessionKey)
  autoGrow()
  // 打开对话就在这里输入：主流做法是直接聚焦输入框，省掉一次点击。
  nextTick(() => textarea.value?.focus())
})
onBeforeUnmount(() => {
  unmounted = true
  window.removeEventListener('resize', markOverflow)
  window.removeEventListener('keydown', onWindowKeydown)
  document.removeEventListener('click', onDocumentClick)
  if (focusSlashTimer !== null) window.clearTimeout(focusSlashTimer)
  focusSlashTimer = null
  copyResetTimers.forEach((timer) => window.clearTimeout(timer))
  copyResetTimers.clear()
  codeCopyTimers.forEach((timer) => window.clearTimeout(timer))
  codeCopyTimers.clear()
  // 离开页面前把输入框里的内容存下来（不能只靠防抖计时器）。
  flushDraft()
})

/* ══════════════════════════════════════════════════════════════════════════
   「整理为知识词条」——把一条**已完成的回答**（按它的 `run_id`）交给
   `POST /v1/wiki/builds` 生成候选草稿（契约 §5.9），成功后链接到草稿深链。

   五条刻意的设计（每一条都对应一个会撒谎的地方）：

   1. **挂载点**：与 `.meta` 同级、在助手气泡的最后。对所有助手回答统一可见 ——
      不只是有正文的那条，SQL / 工业核验 / 证据不足（ABSTAINED）的回答同样能看到入口。
      WHY：整理的对象是**这次运行**，不是"答案那段文字"；把入口贴在正文里会让人以为
      整理的是文案。
   2. **排队中就是排队中**：后端 `execute_build()` 目前**没有生产调用方**（整理 worker
      正在接入），提交后任务会停在 `queued`。界面如实显示"排队中（尚未开始）"，
      **不**假装完成、**不**把 queued 说成失败、也不无限轮询后编一个结论。
   3. **契约 §8.4 的七类失败逐条有话说**（`BUILD_ERROR_TEXT`）：加载失败 / 无权限 /
      无证据 / 引用失效 / 定位不可用 / 整理失败 / 版本冲突 —— 每一类都给中文解释与
      "接下来该怎么办"，而不是一句"操作失败"。
   4. **参数不足就明说**：回答没有 `run_id`（或还在生成）时按钮不可用，并写清楚为什么；
      不做一个点了没反应、或者发一个空 `run_id` 去撞 422 的入口。
   5. **幂等**：`request_id` 由 `消息 id + run_id` 派生。重复点击 = 同一次整理意图，
      服务端按 `(owner, request_id)` 幂等返回首次结果，不会生成重复版本（§5.9）。
   ══════════════════════════════════════════════════════════════════════════ */

type BuildPhase = 'idle' | 'submitting' | 'queued' | 'running' | 'succeeded' | 'failed' | 'blocked'

interface BuildObject {
  build_id?: string
  status?: string
  run_id?: string
  result_entry_id?: string | null
  result_revision_id?: string | null
  candidate_entry_id?: string | null
  error_code?: string | null
  error_detail?: string | null
  attempts?: number | null
  suggested_merges?: Array<{ entry_id?: string; reason?: string; requires_human_confirmation?: boolean }>
}

interface BuildState {
  phase: BuildPhase
  buildId: string
  /** 服务端原样返回的任务状态（queued/running/succeeded/failed），前端不改词 */
  status: string
  resultEntryId: string
  resultRevisionId: string
  errorCode: string
  /** 服务端给的说明（error_detail / 请求错误消息） */
  detail: string
  reused: boolean
  attempts: number | null
  polls: number
  suggestMerges: string[]
}

function blankState(): BuildState {
  return {
    phase: 'idle', buildId: '', status: '', resultEntryId: '', resultRevisionId: '',
    errorCode: '', detail: '', reused: false, attempts: null, polls: 0, suggestMerges: [],
  }
}

/** 服务端错误码 → 人能看懂的一句话 + 下一步。覆盖契约 §8.1 的七类场景（见文件头第 3 条）。 */
const BUILD_ERROR_TEXT: Record<string, string> = {
  WIKI_PERMISSION_DENIED: '无权限：整理需要 reviewer（复核员）或 admin（管理员）角色。重试不会改变结果。',
  WIKI_SOURCE_FORBIDDEN: '来源不可访问：这次回答引用的来源不在当前授权范围内。',
  WIKI_RUN_FORBIDDEN: '运行不可访问：这条运行不属于当前身份。',
  WIKI_RUN_NOT_FOUND: '目标运行不存在（可能已被清理）。',
  WIKI_NO_EVIDENCE: '这条运行没有可投影的证据，无法整理成词条。这是「确实没有」，重试解决不了。',
  WIKI_ENTRY_NOT_FOUND: '目标词条不存在，或当前身份无权写入它（服务端对这两种情况返回同一个结果）。',
  WIKI_REFERENCE_INVALID: '引用的证据引用已失效：需要先移除该引用再整理。',
  WIKI_LOCATOR_UNAVAILABLE: '某个来源的定位不可用（页框缺失、页号越界或记录已删）：摘要仍会保留，定位不猜。',
  WIKI_BUILD_FAILED: '整理失败：失败详情在任务里，原始问答不受影响。',
  WIKI_BUILD_NOT_RETRYABLE: '这个任务不是失败状态，不能重试；刷新一下任务状态即可。',
  WIKI_BUILD_REQUEST_INVALID: '整理请求的内容不合法（例如缺少运行标识）。',
  WIKI_IDEMPOTENCY_CONFLICT: '这次提交的标识已经描述过另一份内容，需要换一个标识再提交。',
  WIKI_VERSION_CONFLICT: '版本冲突：词条的基线已经前进了（期间有人发布了新版本）。要以最新版本为基线重新整理，重试同一个请求没用。',
  WIKI_REVIEW_REQUIRED: '发布前需要先有一条复核记录。',
  WIKI_ENTRY_IDENTITY_PENDING: '实体键还是待确认状态：发布前必须先人工确认实体键。',
  LOGIN_REQUIRED: '未登录：知识库接口不对匿名访问开放。',
  CSRF_REQUIRED: '安全令牌已失效：刷新页面重新取一次令牌后再试。',
  WIKI_LOAD_FAILED: '服务端读取失败：可以重试；界面不会把它显示成「没有数据」。',
}

function buildErrorText(code: string): string {
  if (BUILD_ERROR_TEXT[code]) return `${BUILD_ERROR_TEXT[code]}（错误码：${code}）`
  if (/^HTTP_5\d\d$/.test(code)) return `服务端出错了：这次整理请求失败（不是「没有可整理的内容」），可以重试。状态码：${code}`
  if (/^HTTP_4\d\d$/.test(code)) return `请求被拒绝：服务端返回了错误码表之外的状态码，原值保留在这里（${code}）。`
  return `这个错误码不在已知清单里，原值保留、不翻译成更好听的说法：${code}`
}

/** 与 client.ts 的 `apiError` 同形（本组件不 import 私有内核；`csrf()` 是 client.ts 的公开导出）。 */
async function buildError(res: Response, name: string): Promise<Error & { errorCode?: string }> {
  let message = ''
  let code = ''
  try {
    const body = await res.json()
    const detail = body?.detail
    if (typeof detail === 'string') {
      message = detail
    } else if (Array.isArray(detail)) {
      code = 'VALIDATION_ERROR'
      message = detail.map((item: any) => String(item?.msg ?? JSON.stringify(item))).join('; ')
    } else if (detail && typeof detail === 'object') {
      code = typeof detail.error_code === 'string' ? detail.error_code : ''
      const hint = typeof detail.hint === 'string' && detail.hint ? ` ${detail.hint}` : ''
      message = `${code || (typeof detail.message === 'string' ? detail.message : JSON.stringify(detail))}${hint}`
    }
  } catch {
    /* 空体 / 非 JSON：回落到状态码 */
  }
  const err = new Error(message || `${name} HTTP ${res.status}`) as Error & { errorCode?: string }
  err.errorCode = code || `HTTP_${res.status}`
  return err
}

/** 写内核：POST + `X-CSRF-Token`（令牌来自 client.ts 的 `csrf()`，它缓存自 GET /v1/auth/me）。 */
async function wikiPost<T>(path: string, body?: unknown): Promise<T> {
  const token = await csrf()
  const headers: Record<string, string> = { 'X-CSRF-Token': token }
  const init: RequestInit = { method: 'POST', headers }
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify(body)
  }
  const res = await fetch(path, init)
  if (!res.ok) throw await buildError(res, `POST ${path}`)
  return res.json() as Promise<T>
}

async function wikiGet<T>(path: string): Promise<T> {
  const res = await fetch(path, { headers: { Accept: 'application/json' } })
  if (!res.ok) throw await buildError(res, path)
  return res.json() as Promise<T>
}

/* ── 每条消息各自的整理状态（同一页里可以同时整理多条回答）────────────────── */
const buildStates = ref<Record<string, BuildState>>({})
const buildTimers = new Map<string, number>()

const POLL_INTERVAL_MS = 3000
/** 最多自动轮询 40 次（约 2 分钟）。到点就**停下并说出来**，而不是一直转圈。 */
const MAX_POLLS = 40

function stateOf(messageId: string): BuildState {
  return buildStates.value[messageId] ?? blankState()
}

function setState(messageId: string, patch: Partial<BuildState>): void {
  const next = { ...stateOf(messageId), ...patch }
  buildStates.value = { ...buildStates.value, [messageId]: next }
}

function clearTimer(messageId: string): void {
  const timer = buildTimers.get(messageId)
  if (timer != null) {
    window.clearTimeout(timer)
    buildTimers.delete(messageId)
  }
}

onBeforeUnmount(() => {
  buildTimers.forEach((timer) => window.clearTimeout(timer))
  buildTimers.clear()
})

/** `request_id` 幂等键：同一条消息 + 同一次运行 = 同一次整理意图。 */
function requestIdFor(m: ChatMessage): string {
  const raw = `ui-wiki-${m.id}-${m.runId ?? ''}`
  return raw.replace(/[^A-Za-z0-9._-]/g, '').slice(0, 64)
}

function organizeBlockedReason(m: ChatMessage): string {
  if (m.status === 'running') return '这次运行还在进行中：等回答结束、证据落库之后才能整理。'
  if (!m.runId) return '这条回答没有关联到一次运行，无法按运行整理。界面不提供没有依据的整理入口。'
  return ''
}

const busyPhases: BuildPhase[] = ['submitting', 'queued', 'running']

function organizeBusy(m: ChatMessage): boolean {
  return busyPhases.includes(stateOf(m.id).phase)
}

function organizeLabel(m: ChatMessage): string {
  const state = stateOf(m.id)
  if (state.phase === 'submitting') return '提交中…'
  if (state.phase === 'queued') return '排队中…'
  if (state.phase === 'running') return '整理中…'
  if (state.phase === 'succeeded') return '重新整理'
  if (state.phase === 'failed') return '再提交一次'
  return '整理为知识词条'
}

/** 状态行：每一句都是**这次**任务的实情（排队中不会被说成完成） */
function organizeStateText(m: ChatMessage): string {
  const state = stateOf(m.id)
  switch (state.phase) {
    case 'submitting':
      return '正在提交整理任务…'
    case 'queued':
      return `已提交，正在排队（整理处理器还没开始）。任务编号 ${state.buildId || '（未返回）'}。`
    case 'running':
      return `正在整理…任务编号 ${state.buildId}`
    case 'succeeded':
      return `整理完成，已生成版本 ${state.resultRevisionId || '（未返回）'}。草稿仍需复核与发布。`
    case 'failed':
      return `整理失败：${state.errorCode || '服务端没有给出错误码'}`
    case 'blocked':
      return state.detail
    default:
      return ''
  }
}

function organizeDetailText(m: ChatMessage): string {
  const state = stateOf(m.id)
  if (state.phase === 'failed') {
    const code = state.errorCode || 'HTTP_ERROR'
    return `${buildErrorText(code)}${state.detail ? `　服务端说明：${state.detail}` : ''}`
  }
  if (state.phase === 'queued' && state.polls >= MAX_POLLS) {
    return `已连续查询 ${MAX_POLLS} 次，任务仍在排队，所以停止自动刷新。它还在队列里（不是失败），点「刷新状态」可以再查一次。`
  }
  if (state.phase === 'succeeded') {
    const merges = state.suggestMerges.length
      ? `　合并建议（${state.suggestMerges.join('、')}）：只是建议，必须人工确认后才会合并。`
      : ''
    return `整理只生成候选版本：它不会自动发布，也不会改动原来的问答。如果打开正文时提示找不到，那是权限或存在性被隐藏，不是「没有这条词条」。${merges}`
  }
  if (state.reused) {
    return '这次提交命中了同一个提交标识的首次结果（幂等）：没有创建重复任务。'
  }
  return ''
}

function applyBuild(messageId: string, build: BuildObject, reused: boolean): void {
  const status = String(build.status || '')
  const phase: BuildPhase =
    status === 'succeeded' ? 'succeeded'
      : status === 'failed' ? 'failed'
        : status === 'running' ? 'running'
          : 'queued'
  const merges = (build.suggested_merges || [])
    .filter((item) => item && item.entry_id)
    .map((item) => `${item.entry_id}（${item.reason || '未给理由'}，需人工确认=${item.requires_human_confirmation ? 'true' : 'false'}）`)
  setState(messageId, {
    phase,
    status,
    buildId: String(build.build_id || ''),
    resultEntryId: String(build.result_entry_id || ''),
    resultRevisionId: String(build.result_revision_id || ''),
    errorCode: String(build.error_code || ''),
    detail: String(build.error_detail || ''),
    reused,
    attempts: build.attempts ?? null,
    suggestMerges: merges,
  })
}

/**
 * 轮询任务状态。**只在 queued / running 时**继续；到上限就停并说明。
 * 用 `setTimeout` 链而不是 `setInterval`：一次慢请求不会叠出多个并发轮询。
 */
function schedulePoll(m: ChatMessage): void {
  clearTimer(m.id)
  if (unmounted) return
  const tick = async () => {
    buildTimers.delete(m.id)
    if (unmounted) return
    let state = stateOf(m.id)
    if (!state.buildId || !busyPhases.includes(state.phase)) return
    const polls = state.polls + 1
    // 到上限：停下并**说出来**（任务仍在队列里，不是失败，也不是完成）。
    if (polls > MAX_POLLS) {
      setState(m.id, { polls: MAX_POLLS })
      return
    }
    setState(m.id, { polls })
    try {
      const body = await wikiGet<{ build?: BuildObject }>(`/v1/wiki/builds/${encodeURIComponent(state.buildId)}`)
      if (unmounted) return
      applyBuild(m.id, body?.build ?? {}, false)
    } catch (e: any) {
      if (unmounted) return
      const code = String(e?.errorCode || 'HTTP_ERROR')
      // 读取任务状态失败**不**把任务说成失败：任务本身可能还在跑。
      setState(m.id, { detail: `读取任务状态失败（${code}）：${buildErrorText(code)} 任务本身的状态没有被这次失败改变。` })
    }
    state = stateOf(m.id)
    if (!unmounted && busyPhases.includes(state.phase)) {
      buildTimers.set(m.id, window.setTimeout(tick, POLL_INTERVAL_MS))
    }
  }
  buildTimers.set(m.id, window.setTimeout(tick, POLL_INTERVAL_MS))
}

/** 提交整理（POST /v1/wiki/builds）。失败按错误码给中文解释，不吞掉服务端的话。 */
async function organize(m: ChatMessage): Promise<void> {
  const blocked = organizeBlockedReason(m)
  if (blocked) {
    setState(m.id, { phase: 'blocked', detail: blocked })
    emit('organize', { messageId: m.id, runId: '', phase: 'blocked', buildId: '' })
    return
  }
  if (organizeBusy(m)) return
  clearTimer(m.id)
  setState(m.id, { ...blankState(), phase: 'submitting' })
  emit('organize', { messageId: m.id, runId: String(m.runId), phase: 'submitting', buildId: '' })
  try {
    const body = await wikiPost<{ build?: BuildObject; reused?: boolean }>('/v1/wiki/builds', {
      request_id: requestIdFor(m),
      run_id: m.runId,
      mode: 'template',
    })
    applyBuild(m.id, body?.build ?? {}, !!body?.reused)
    const phase = stateOf(m.id).phase
    emit('organize', {
      messageId: m.id, runId: String(m.runId), phase, buildId: stateOf(m.id).buildId,
    })
    if (busyPhases.includes(phase)) schedulePoll(m)
  } catch (e: any) {
    const code = String(e?.errorCode || 'HTTP_ERROR')
    setState(m.id, {
      phase: 'failed',
      status: 'failed',
      errorCode: code,
      detail: String(e?.message || ''),
    })
    emit('organize', { messageId: m.id, runId: String(m.runId), phase: 'failed', buildId: '' })
  }
}

/** 手动刷新一次状态（排队中停留太久时的出口） */
async function refreshBuild(m: ChatMessage): Promise<void> {
  const state = stateOf(m.id)
  if (!state.buildId) return
  try {
    const body = await wikiGet<{ build?: BuildObject }>(`/v1/wiki/builds/${encodeURIComponent(state.buildId)}`)
    applyBuild(m.id, body?.build ?? {}, false)
    const after = stateOf(m.id)
    emit('organize', { messageId: m.id, runId: String(m.runId), phase: after.phase, buildId: after.buildId })
    if (busyPhases.includes(after.phase)) schedulePoll(m)
  } catch (e: any) {
    const code = String(e?.errorCode || 'HTTP_ERROR')
    setState(m.id, { detail: `刷新任务状态失败（${code}）：${buildErrorText(code)}` })
  }
}

/** 重试（POST /v1/wiki/builds/{id}/retry，仅 failed 可重试；其它状态服务端给 409） */
async function retryBuild(m: ChatMessage): Promise<void> {
  const state = stateOf(m.id)
  if (!state.buildId) return
  setState(m.id, { phase: 'submitting', detail: '' })
  try {
    const body = await wikiPost<{ build?: BuildObject }>(
      `/v1/wiki/builds/${encodeURIComponent(state.buildId)}/retry`,
      { request_id: `${requestIdFor(m)}-r${(state.attempts ?? 0) + 1}`.slice(0, 64) },
    )
    applyBuild(m.id, body?.build ?? {}, false)
    const after = stateOf(m.id)
    emit('organize', { messageId: m.id, runId: String(m.runId), phase: after.phase, buildId: after.buildId })
    if (busyPhases.includes(after.phase)) schedulePoll(m)
  } catch (e: any) {
    const code = String(e?.errorCode || 'HTTP_ERROR')
    setState(m.id, { phase: 'failed', errorCode: code, detail: String(e?.message || '') })
  }
}

/** 打开草稿：深链 + 版本 query（并保留当前会话，刷新或返回工作台都不丢上下文） */
function openDraft(m: ChatMessage): void {
  const state = stateOf(m.id)
  if (!state.resultEntryId) return
  const query: Record<string, string> = {}
  if (state.resultRevisionId) query.revision = state.resultRevisionId
  if (props.sessionKey) query.session = props.sessionKey
  void router.push({ name: 'wiki-entry', params: { entryId: state.resultEntryId }, query })
}

/** 从 Wiki 工作台带入追问草稿：仅预填并聚焦输入框，由用户审阅后主动发送。 */
function prefillQuestion(prompt: string): void {
  const next = prompt.trim()
  if (!next) return
  input.value = next
  writeDraft(props.sessionKey || '', next)
  void nextTick(() => {
    autoGrow()
    textarea.value?.focus()
  })
}

defineExpose({ prefillQuestion })
</script>

<template>
  <section class="chat">
    <div class="stage" :class="{ 'is-empty': isEmpty }">
      <!-- 空态：档案封面感品牌抬头 -->
      <div v-if="isEmpty" class="hero">
        <div class="hero-mark">
          <BrandMark :size="44" />
        </div>
        <h1 class="brand-word">Data<span class="accent">Mind</span></h1>
        <div class="hero-pillars" aria-hidden="true">
          <span class="pillar"><AppIcon name="sql" :size="14" />只读 SQL 与血缘</span>
          <span class="pillar"><AppIcon name="doc" :size="14" />原文定位与诚实拒答</span>
          <span class="pillar"><AppIcon name="shield" :size="14" />跨源冲突双值并陈</span>
        </div>
      </div>

      <!-- 消息列表 -->
      <div v-if="!isEmpty" ref="scrollBox" class="messages" @scroll.passive="onMessagesScroll">
        <div class="messages-inner">
          <template v-for="m in messages" :key="m.id">
            <!-- 用户 -->
            <div v-if="m.role === 'user'" class="row user">
              <div v-if="editingId === m.id" class="bubble user-bubble is-editing" data-testid="chat-edit-box">
                <textarea
                  v-model="editDraft"
                  class="edit-input"
                  rows="2"
                  data-testid="chat-edit-input"
                  @keydown="onEditKeydown($event, m)"
                ></textarea>
                <p class="edit-hint" data-testid="chat-edit-hint">{{ editHint(m) }}</p>
                <p v-if="editError" class="edit-error" data-testid="chat-edit-error">{{ editError }}</p>
                <p
                  v-else-if="editBudget.notice"
                  class="edit-error"
                  data-testid="chat-edit-budget"
                >{{ editBudget.notice }}</p>
                <div class="edit-actions">
                  <button type="button" class="msg-action" data-testid="chat-edit-cancel" @click="cancelEdit">
                    取消
                  </button>
                  <button
                    type="button"
                    class="msg-action is-primary"
                    data-testid="chat-edit-submit"
                    :disabled="!editDraft.trim() || editBudget.level === 'over'"
                    @click="commitEdit(m)"
                  >重新提问（{{ editSubmitKey }}）</button>
                </div>
              </div>
              <div v-else class="bubble user-bubble">{{ m.content }}</div>
              <!-- 编辑只对**最后一条**提问开放（更早的提问被后面的对话依赖，原位替换会让
                   历史前后矛盾）；判定与拒绝理由来自 chat/regenerate.ts::editSource。 -->
              <button
                v-if="editingId !== m.id && canEdit(m)"
                type="button"
                class="msg-action edit-entry"
                data-testid="chat-edit"
                title="改写这条提问并在原位重跑（沿用当时的模式与限定文件）"
                @click="startEdit(m)"
              >
                <AppIcon name="edit" :size="14" />
                <span>编辑</span>
              </button>
            </div>

            <!-- 助手：可验签的证据档案卡（Evidence Dossier Card） -->
            <div v-else class="row assistant">
              <div class="bubble dossier-card">
                <!-- 验签眉条：品牌标记 + 状态（图标+文字）+ 时间 + runId + 右侧星链入口 -->
                <div class="dossier-head">
                  <div class="dh-brand">
                    <BrandMark :size="20" />
                    <span class="dh-name">DataMind</span>
                  </div>

                  <span
                    class="st"
                    :class="m.status === 'error' ? 'err' : m.status === 'running' ? 'running' : m.status === 'stopped' ? 'warn' : 'ok'"
                  >
                    <AppIcon
                      :name="m.status === 'error' ? 'alert' : m.status === 'running' || m.status === 'stopped' ? 'clock' : 'check'"
                      :size="14"
                    />
                    <span>{{ statusText(m) }}</span>
                  </span>

                  <div class="meta">
                    <!-- 消息时间：服务端时间优先；只有本机时间时必须标出来源（两个时钟不能混着装） -->
                    <span
                      v-if="messageTimeOf(m).text"
                      class="when tabular-mono"
                      :title="messageTimeOf(m).title"
                      data-testid="chat-when"
                    >{{ messageTimeOf(m).text }}</span>
                    <span v-if="m.runId" class="runid tabular-mono" :title="`运行标识：${m.runId}`">{{ m.runId }}</span>
                  </div>

                  <button
                    v-if="m.runId && m.status !== 'running'"
                    type="button"
                    class="dh-evidence-btn"
                    :class="{ 'is-linked': splitActive && evidenceRunId === m.runId }"
                    title="打开或切换本次运行的证据星链（宽屏并排对照）"
                    @click="emit('openEvidence', { runId: m.runId })"
                  >
                    <AppIcon name="graph" :size="14" />
                    <span>{{ splitActive && evidenceRunId === m.runId ? '对照中' : '证据星链' }}</span>
                  </button>
                </div>

                <div class="dossier-body">
                  <!-- 历史会话：过程不随会话回放，按需读取（getEvents 与服务端 trace_events 同源） -->
                  <p
                    v-if="m.traceLoading"
                    class="thinking-line"
                    data-testid="chat-trace-loading"
                  >{{ TRACE_LOADING_LABEL }}</p>
                  <p
                    v-else-if="m.traceError"
                    class="thinking-line is-failed"
                    data-testid="chat-trace-error"
                  >{{ m.traceError }}</p>
                  <button
                    v-else-if="canLoadTrace(m)"
                    class="thinking-line is-action"
                    type="button"
                    data-testid="chat-trace-load"
                    :title="TRACE_LOAD_HINT"
                    @click="emit('loadTrace', { messageId: m.id, runId: String(m.runId) })"
                  >
                    <AppIcon name="clock" :size="14" />
                    <span>{{ TRACE_LOAD_LABEL }}</span>
                  </button>

                  <!-- 精密管线步进轨（可折叠） -->
                  <details v-if="m.thinking && m.thinking.length" class="thinking" :open="m.status === 'running'">
                    <summary>
                      <AppIcon name="chevron-down" :size="14" class="think-caret" />
                      <span class="think-title">{{ m.status === 'running' ? '正在执行核验管线…' : `执行轨迹 · ${m.thinking.length} 步` }}</span>
                    </summary>
                    <ol>
                      <li v-for="(ev, idx) in m.thinking" :key="ev.event_id">
                        <span class="step-idx tabular-mono">{{ String(idx + 1).padStart(2, '0') }}</span>
                        <span
                          class="mark"
                          :class="traceMark(ev.status).cls"
                          :title="traceMark(ev.status).label"
                        >{{ traceMark(ev.status).glyph }}</span>
                        <span class="label">{{ eventLabel(ev) }}</span>
                        <span class="agent tabular-mono">{{ ev.agent_name }}</span>
                        <span
                          v-if="eventNote(ev)"
                          class="step-note"
                          data-testid="trace-step-note"
                        >{{ eventNote(ev) }}</span>
                        <!-- 失败/警告步骤的错误码必须出现在那一步旁边（此前完全没渲染） -->
                        <code
                          v-if="traceErrorLine(ev.error_code)"
                          class="trace-code tabular-mono"
                          data-testid="trace-error-code"
                        >{{ traceErrorLine(ev.error_code) }}</code>
                      </li>
                    </ol>
                  </details>

                  <div v-if="m.status === 'running' && !(m.thinking && m.thinking.length)" class="thinking-line">
                    <span class="pulse-dot"></span> 正在执行核验管线…
                  </div>

                  <!-- 答案正文：走与词条正文同一个**安全**渲染器（源文本先整体转义、
                       只插自己写出的标签），所以可以交给 v-html。
                       用户气泡保持纯文本：用户敲什么就显示什么，不做任何再解释。 -->
                  <div
                    v-if="m.content"
                    class="answer md"
                    data-testid="chat-answer"
                    :data-message-id="m.id"
                    v-html="answerHtml(m.content)"
                    @click="onAnswerClick"
                  ></div>

                  <!-- 失败运行：错误码原样带出（不吞），并给出通往运行记录的站内深链。
                       说明与建议由服务端的 answer 负责，这里不复述，避免两处漂移。 -->
                  <div
                    v-if="m.status === 'error' && (runErrorLine(m.error) || runRecordLink(m.runId))"
                    class="run-error"
                    data-testid="chat-run-error"
                  >
                    <AppIcon name="alert" :size="15" />
                    <span v-if="runErrorLine(m.error)" class="run-error-code tabular-mono">{{ runErrorLine(m.error) }}</span>
                    <button
                      v-if="runRecordLink(m.runId)"
                      type="button"
                      class="run-error-link"
                      data-testid="chat-run-link"
                      @click="openRun(m.runId)"
                    >查看运行记录</button>
                  </div>

                  <!-- 用户主动停止：**不是**失败，所以不显示错误码；但必须说清「只中断了本页接收、
                       服务端那次运行可能仍在继续」，并给出运行记录入口（有 run_id 时）。 -->
                  <div
                    v-if="m.status === 'stopped'"
                    class="run-error"
                    data-testid="chat-stopped"
                  >
                    <AppIcon name="clock" :size="15" />
                    <span class="run-error-code">{{ runStoppedNotice(m.runId) }}</span>
                    <button
                      v-if="runRecordLink(m.runId)"
                      type="button"
                      class="run-error-link"
                      data-testid="chat-stopped-link"
                      @click="openRun(m.runId)"
                    >查看运行记录</button>
                  </div>

                  <!-- 工业核验表：industrial_result.rows 才是「核验表」的正源 -->
                  <VerificationTable
                    v-if="m.industrialResult && m.industrialResult.rows && m.industrialResult.rows.length"
                    :result="m.industrialResult"
                  />

                  <!-- 结果表（档案账本风格） -->
                  <div v-if="m.sqlResult && m.sqlResult.columns" class="result-table">
                    <div class="result-caption">
                      <AppIcon name="sql" :size="14" />
                      <span>查询结果 · <strong class="tabular-mono">{{ m.sqlResult.row_count ?? m.sqlResult.rows?.length ?? 0 }}</strong> 行</span>
                    </div>
                    <div class="twrap">
                      <table>
                        <thead><tr><th v-for="c in m.sqlResult.columns" :key="c">{{ c }}</th></tr></thead>
                        <tbody>
                          <tr v-for="(r, i) in m.sqlResult.rows" :key="i">
                            <td v-for="(c, j) in r" :key="j" :class="{ 'is-num': typeof c === 'number' }">{{ c }}</td>
                          </tr>
                        </tbody>
                      </table>
                    </div>
                  </div>

                  <!-- 引用来源（档案引文签，支持悬停/点击联动右侧星链） -->
                  <div v-if="m.citations && m.citations.length" class="citations">
                    <div class="cite-title">
                      <AppIcon name="doc" :size="15" />
                      <span>引用来源</span>
                      <span class="cite-count tabular-mono">{{ m.citations.length }}</span>
                    </div>
                    <div
                      v-for="(c, ci) in m.citations"
                      :key="ci"
                      class="cite"
                      :data-cite-index="ci + 1"
                      @mouseenter="emit('hoverCitation', c)"
                      @mouseleave="emit('hoverCitation', null)"
                    >
                      <span class="cite-idx tabular-mono">{{ String(ci + 1).padStart(2, '0') }}</span>
                      <div class="cite-body">
                        <div class="cite-head">
                          <span class="cite-doc">{{ c.title || c.document_id }}</span>
                          <span v-if="c.document_version != null" class="cite-ver tabular-mono">v{{ c.document_version }}</span>
                          <span v-if="citationPage(c)" class="cite-page tabular-mono">{{ citationPage(c) }}</span>
                        </div>

                        <div v-if="citationSections(c)" class="cite-path">{{ citationSections(c) }}</div>
                        <!-- 来源类型（是否含机器识别文字）**以服务端三态字段为准**：
                             true → 未核验、null/缺失 → 未知、false 且本地也无识别痕迹 → 不提示。
                             模板不得自己从 source_blocks 推一个布尔值（那会把未知渲染成「已核对」）。 -->
                        <div
                          v-if="citationOcrText(c)"
                          class="cite-path"
                          :class="`cite-ocr-${citationOcrState(c)}`"
                          data-testid="cite-ocr-notice"
                        >
                          {{ citationOcrText(c) }}
                        </div>

                        <div class="cite-quote-wrap">
                          <div
                            :ref="(el) => setQuoteEl(m.id, ci, el)"
                            class="cite-text"
                            :class="{ 'is-clamp': isOverflowing(m.id, ci) && !isExpanded(m.id, ci) }"
                          >{{ citationQuote(c) }}</div>
                          <button
                            v-if="isOverflowing(m.id, ci) || isExpanded(m.id, ci)"
                            class="cite-toggle"
                            type="button"
                            @click="toggleCite(m.id, ci)"
                          >{{ isExpanded(m.id, ci) ? '收起' : '展开原文' }}</button>
                        </div>

                        <div class="cite-links">
                          <button
                            v-if="m.runId"
                            type="button"
                            class="cite-locate"
                            title="在证据星链中定位并展开该条引用对应的证据节点"
                            @click="emit('inspectCitation', { citation: c, runId: m.runId })"
                          >
                            <AppIcon name="locate" :size="14" />
                            <span>星链定位</span>
                          </button>
                          <a
                            v-if="citationUrl(c, 'page_url')"
                            class="cite-link"
                            :href="citationUrl(c, 'page_url')"
                            target="_blank"
                            rel="noopener"
                          >查看原页 ↗</a>
                          <a
                            v-if="citationUrl(c, 'source_url')"
                            class="cite-link"
                            :href="citationUrl(c, 'source_url')"
                            target="_blank"
                            rel="noopener"
                          >原文件 ↗</a>
                        </div>
                      </div>
                    </div>
                  </div>

                  <!-- 逐字草稿：服务端发 answer.delta 才有；**标明未校验**，终态一到就被正文替换 -->
                  <div v-if="m.draft" class="draft" data-testid="chat-draft">
                    <p class="draft-head">
                      <span class="draft-label">{{ DRAFT_LABEL }}</span>
                      <span class="draft-note">{{ DRAFT_NOTE }}</span>
                    </p>
                    <p class="draft-text">{{ m.draft }}</p>
                    <p v-if="m.draftTruncated" class="draft-note" data-testid="chat-draft-truncated">
                      {{ DRAFT_TRUNCATED_NOTE }}
                    </p>
                  </div>

                  <!-- 执行事实：语义校验与上文用量（服务端发的字段，此前一个都没读） -->
                  <p
                    v-if="factsOf(m).length"
                    class="facts"
                    data-testid="chat-facts"
                  >
                    <span
                      v-for="fact in factsOf(m)"
                      :key="fact.text"
                      class="fact"
                      :class="`is-${fact.tone}`"
                      :title="fact.title"
                    >{{ fact.text }}</span>
                  </p>

                  <!-- 「需要澄清」的结构化补充：只在**实时**响应带契约时渲染（回放里没有） -->
                  <div
                    v-if="slotsOf(m).length"
                    class="clarify"
                    data-testid="chat-clarify"
                  >
                    <p class="clarify-lead">{{ clarifyLead }}</p>
                    <div
                      v-for="slot in slotsOf(m)"
                      :key="slot.slot"
                      class="clarify-slot"
                      :data-slot="slot.slot"
                    >
                      <p class="clarify-q">{{ slot.question }}</p>
                      <div v-if="slot.candidates.length" class="clarify-options">
                        <button
                          v-for="value in slot.candidates"
                          :key="value"
                          type="button"
                          class="clarify-chip"
                          :class="{ 'is-picked': picksOf(m)[slot.slot] === value }"
                          :aria-pressed="picksOf(m)[slot.slot] === value"
                          data-testid="chat-clarify-option"
                          @click="pickClarification(m, slot.slot, value)"
                        >{{ value }}</button>
                      </div>
                      <!-- 服务端没给候选就不要造：说清这一项要自己写 -->
                      <p v-else class="clarify-none">这一项服务端没有给出候选值，请直接在下面的输入框里补充。</p>
                    </div>
                    <button
                      type="button"
                      class="clarify-send"
                      data-testid="chat-clarify-send"
                      :disabled="!clarifyReady(m)"
                      :title="clarifyReady(m) ? '把原问题与所选补充合成一条新提问发出' : clarifyNeedOne"
                      @click="submitClarification(m)"
                    >{{ clarifySendLabel }}</button>
                  </div>
                </div>

                <!-- 卡片底栏：消息操作 + 「整理为知识词条」统一收纳，清爽不抢正文 -->
                <div class="dossier-foot">
                  <div v-if="m.content && m.status !== 'running'" class="msg-actions">
                    <button
                      type="button"
                      class="msg-action"
                      data-testid="chat-copy"
                      :title="copyState[m.id]?.text ?? '复制这条回答的原文'"
                      @click="copyAnswer(m)"
                    >
                      <AppIcon :name="copyState[m.id]?.ok ? 'check' : 'copy'" :size="14" />
                      <span>{{ copyState[m.id]?.text ?? '复制' }}</span>
                    </button>
                    <button
                      v-if="canRegenerate(m)"
                      type="button"
                      class="msg-action"
                      data-testid="chat-regenerate"
                      :title="regenerateLabel(m) === '重试'
                        ? '这一次请求没有跑起来，用**当时**的提问参数重试'
                        : '用**当时**的提问参数重跑这一问；旧回答会被替换，' +
                          '但那次运行仍是一次真实运行：刷新会话时它会作为一条独立记录再出现（服务端不标记“被取代”）'"
                      @click="emit('regenerate', { messageId: m.id })"
                    >
                      <AppIcon name="refresh" :size="14" />
                      <span>{{ regenerateLabel(m) }}</span>
                    </button>
                  </div>

                  <!-- 「整理为知识词条」：对所有助手回答统一可见 -->
                  <div class="org" data-testid="organize-actions">
                    <button
                      class="org-btn"
                      type="button"
                      data-testid="organize-entry"
                      :disabled="organizeBusy(m) || m.status === 'running'"
                      :title="organizeBlockedReason(m) || '按这条回答的运行生成候选知识词条（不自动发布）'"
                      @click="organize(m)"
                    >
                      <AppIcon name="wiki" :size="14" />
                      <span>{{ organizeLabel(m) }}</span>
                    </button>

                    <button
                      v-if="stateOf(m.id).phase === 'queued' || stateOf(m.id).phase === 'running'"
                      class="org-btn org-btn-ghost"
                      type="button"
                      data-testid="organize-refresh"
                      @click="refreshBuild(m)"
                    >
                      刷新状态
                    </button>

                    <button
                      v-if="stateOf(m.id).phase === 'failed' && stateOf(m.id).buildId"
                      class="org-btn"
                      type="button"
                      data-testid="organize-retry"
                      @click="retryBuild(m)"
                    >
                      重试整理
                    </button>

                    <button
                      v-if="stateOf(m.id).phase === 'succeeded' && stateOf(m.id).resultEntryId"
                      class="org-btn org-btn-primary"
                      type="button"
                      data-testid="organize-open-draft"
                      @click="openDraft(m)"
                    >
                      查看草稿 →
                    </button>

                    <span
                      v-if="organizeStateText(m)"
                      class="org-state"
                      :class="`is-${stateOf(m.id).phase}`"
                      data-testid="organize-state"
                    >{{ organizeStateText(m) }}</span>
                  </div>
                </div>
                <p
                  v-if="organizeDetailText(m)"
                  class="org-detail"
                  :class="{ 'is-error': stateOf(m.id).phase === 'failed' }"
                  data-testid="organize-detail"
                >{{ organizeDetailText(m) }}</p>
              </div>
            </div>
          </template>
        </div>
      </div>

      <!-- 精密输入台 + 场景示例卡片 -->
      <div class="composer-wrap">
        <!-- 上文被裁剪时如实说明：否则用户会以为模型「忘了」更早的内容 -->
        <p
          v-if="historyNotice"
          class="history-notice"
          data-testid="chat-history-notice"
        >{{ historyNotice }}</p>
        <!-- 长度预算：接近上限给一行、超了直接拦住（服务端 2000 字，超了是 422） -->
        <p
          v-if="budget.notice"
          class="history-notice"
          :class="{ 'is-over': budget.level === 'over' }"
          data-testid="chat-budget"
        >{{ budget.notice }}</p>
        <!-- 参数是兜底的（历史会话没记录模式/限定文件）时必须看得见，不能只写在 title 里 -->
        <p
          v-if="rerunNotice"
          class="rerun-notice"
          data-testid="chat-rerun-notice"
        >{{ rerunNotice }}</p>
        <!-- 用户往上翻读旧内容时不把他拽回底部，改为给一个入口（正常聊天页的行为） -->
        <button
          v-if="showJumpToBottom"
          class="jump-bottom"
          type="button"
          data-testid="chat-jump-bottom"
          @click="jumpToBottom"
        >
          <AppIcon name="arrow-down" :size="14" />
          <span>回到底部</span>
        </button>
        <div class="composer">
          <div class="composer-row">
            <RouterLink
              class="round plus"
              to="/files"
              title="上传并入库：在「我的文件」里上传 DXF / PDF / Office 文件"
              aria-label="上传并入库"
            >
              <AppIcon name="plus" :size="16" />
            </RouterLink>

            <textarea
              ref="textarea"
              v-model="input"
              rows="1"
              placeholder="输入问题，例如：2025 年销售额前三的产品？"
              @input="autoGrow(); scheduleDraftSave()"
              @beforeinput="onComposerBeforeInput"
              @keydown="onComposerKeydown"
            ></textarea>

            <label class="scope" title="问数范围：决定查库、查文档还是两者联合">
              <select
                v-model="mode"
                aria-label="问数范围"
                :disabled="selectedDocuments.length > 0"
                :title="selectedDocuments.length > 0 ? '已限定文件：本次按文档问答提交（document_refs 只在文档问答路由生效）' : '问数范围'"
              >
                <option v-for="m in MODES" :key="m.value" :value="m.value">{{ m.label }}</option>
              </select>
            </label>

            <button
              class="round send"
              :class="{ 'is-stop': running }"
              type="button"
              :disabled="running ? false : (!input.trim() || budget.level == 'over')"
              :title="running
                ? '停止生成（中断本页接收；服务端那次运行可能仍在继续）'
                : budget.level === 'over'
                  ? '问题超出服务端长度上限，请删减后再发送'
                  : '发送（Enter）'"
              :aria-label="running ? '停止生成' : '发送'"
              :data-testid="running ? 'chat-stop' : 'chat-send'"
              @click="running ? emit('stop') : submit()"
            >
              <AppIcon v-if="running" name="stop" :size="14" />
              <AppIcon v-else name="send" :size="16" />
            </button>
          </div>

          <!-- 限定文件：只列检索器读得到的文件；不可选的行也照常列出并说明原因 -->
          <div ref="docselEl" class="docsel">
            <div class="docsel-bar">
              <button
                class="docsel-toggle"
                type="button"
                data-testid="chat-doc-toggle"
                :aria-expanded="fileMenuOpen"
                @click="toggleFileMenu"
              >
                <AppIcon name="paperclip" :size="14" />
                <span>限定文件<span v-if="selectedDocuments.length" class="tabular-mono">（{{ selectedDocuments.length }}）</span></span>
              </button>
              <span v-if="selectedDocuments.length" class="docsel-active">
                已限定 {{ selectedDocuments.length }} 个文件 · 本次按文档问答提交
                <button class="docsel-clear" type="button" data-testid="chat-doc-clear" @click="clearDocs">清除</button>
              </span>
              <span v-else class="docsel-hint">不选则按上面的问数范围检索全部已发布文档</span>
            </div>

            <div v-if="fileMenuOpen" class="docsel-menu" data-testid="chat-doc-menu">
              <div class="docsel-menu-head">
                <span class="docsel-menu-title">可检索文件</span>
                <input
                  ref="docFilterEl"
                  class="docsel-filter"
                  type="search"
                  data-testid="chat-doc-filter"
                  :placeholder="FILTER_PLACEHOLDER"
                  :value="docFilter"
                  maxlength="100"
                  aria-label="筛选文件"
                  @input="docFilter = ($event.target as HTMLInputElement).value"
                />
                <button
                  class="docsel-refresh"
                  type="button"
                  data-testid="chat-doc-refresh"
                  :disabled="documentsLoading"
                  @click="reloadDocuments"
                >
                  {{ documentsLoading ? '读取中…' : '重新读取' }}
                </button>
              </div>
              <p v-if="documentsLoading" class="docsel-state">正在读取文件列表…</p>
              <p v-else-if="documentsError" class="docsel-state is-error">
                {{ documentsError }}
                <button class="docsel-retry" type="button" data-testid="chat-doc-retry" @click="reloadDocuments">
                  重试
                </button>
              </p>
              <p v-else-if="!documents.length" class="docsel-state">
                没有可选择的文件。上传的文件需要在「我的文件」里复核通过并建立索引后才会出现在这里；
                刚复核完请点「重新读取」——列表是打开菜单时读一次的缓存。
              </p>
              <template v-else>
                <p
                  v-if="!visibleDocuments.length && documents.length"
                  class="docsel-state"
                  data-testid="chat-doc-no-match"
                >{{ NO_MATCH_TEXT }}</p>
                <p v-if="hiddenSelected" class="docsel-state" data-testid="chat-doc-hidden-selected">
                  有 {{ hiddenSelected }} 个已选文件被筛选隐藏（选择没有取消，本次仍会带上）。
                </p>
                <label
                  v-for="d in visibleDocuments"
                  :key="d.document_id"
                  class="docsel-item"
                  :class="{ 'is-disabled': !selectable(d) }"
                >
                  <input
                    type="checkbox"
                    :checked="isSelected(d)"
                    :disabled="!selectable(d)"
                    @change="toggleDoc(d)"
                  />
                  <span class="docsel-name">{{ d.title || d.document_id }}</span>
                  <span class="docsel-meta tabular-mono">{{ d.origin }} · v{{ d.doc_version }}</span>
                  <span v-if="!selectable(d)" class="docsel-why">{{ unselectableReason(d) }}</span>
                </label>
                <p v-if="selectedIds.length >= MAX_SELECTED_DOCUMENTS" class="docsel-state">
                  最多同时选择 {{ MAX_SELECTED_DOCUMENTS }} 个文件（服务端上限）。
                </p>
              </template>
              <!-- 刷新取消了选择时必须说出来（换版/消失），不能让选择悄悄变少 -->
              <p v-if="selectionNotice" class="docsel-state is-warn" data-testid="chat-doc-selection-notice">
                {{ selectionNotice }}
              </p>
            </div>
          </div>
        </div>

        <div v-if="isEmpty" class="chips">
          <button
            v-for="c in CHIPS"
            :key="c.label"
            class="chip"
            type="button"
            :disabled="running"
            :title="`${c.category}：${c.question}`"
            @click="askChip(c)"
          >
            <span class="chip-ico" aria-hidden="true"><AppIcon :name="c.icon" :size="14" /></span>
            <span class="chip-label">{{ c.label }}</span>
            <span class="chip-cat">{{ c.category }}</span>
          </button>
        </div>

        <p v-if="isEmpty" class="tip">Enter 发送 · {{ newChatKey }} 新对话 · 点击顶栏「并排证据」或答案卡可同屏核验</p>
      </div>
    </div>
  </section>
</template>

<style scoped>
.chat {
  flex: 1;
  min-width: 0;
  height: 100%;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--color-void);
  /* 对话列宽随主区与分屏宽度变化：容器查询自适应 */
  container: chat / inline-size;
}
.stage {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding: 0 28px;
}
/* 空态：档案封面品牌抬头 + 精密输入台 + 示例卡整体居中 */
.stage.is-empty {
  justify-content: center;
  padding-bottom: 5vh;
}

/* ── 空态品牌抬头（档案封面感） ── */
.hero {
  text-align: center;
  margin-bottom: 24px;
}
.hero-mark {
  display: flex;
  justify-content: center;
  margin-bottom: 14px;
}
.brand-word {
  margin: 0;
  font-size: clamp(2.4rem, 5.2vw, 3.8rem);
  font-weight: 700;
  line-height: 1.05;
  letter-spacing: -0.04em;
  color: var(--color-text);
}
.brand-word .accent {
  color: var(--color-accent);
}
.hero-pillars {
  display: inline-flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 16px;
}
.pillar {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 11px;
  border-radius: 999px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  color: var(--color-body);
  font-size: 13.5px;
  box-shadow: var(--shadow-xs);
}
.pillar :deep(svg) {
  color: var(--color-accent);
}

/* ── 精密输入台（Composer Deck） ── */
.composer-wrap {
  width: 100%;
  max-width: clamp(680px, 76cqi, 940px);
  margin: 0 auto;
  flex-shrink: 0;
  padding: 12px 0 18px;
  background: linear-gradient(to bottom, rgba(255, 255, 255, 0) 0%, #ffffff 18px);
  position: relative;
}
.history-notice.is-over {
  color: var(--color-danger);
}
.history-notice {
  margin: 0 0 8px;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--color-muted);
}
.rerun-notice {
  margin: 0 0 8px;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--color-warn);
}
.jump-bottom {
  position: absolute;
  top: -42px;
  left: 50%;
  transform: translateX(-50%);
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font: inherit;
  font-size: 13.5px;
  padding: 5px 14px;
  border-radius: 999px;
  border: 1px solid var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-text);
  cursor: pointer;
  box-shadow: var(--shadow-float);
  transition: border-color 0.15s, color 0.15s;
}
.jump-bottom:hover {
  border-color: var(--color-accent);
  color: var(--color-accent);
}
.round.send.is-stop {
  background: #334155;
}
.round.send.is-stop:hover {
  background: var(--color-text);
}
.composer {
  position: relative;
  border: 1px solid var(--color-line-strong);
  border-radius: 16px;
  background: var(--color-panel);
  padding: 12px 14px 10px;
  box-shadow: var(--shadow-float);
  transition: border-color 0.15s, box-shadow 0.15s;
}
.composer:focus-within {
  border-color: var(--color-accent);
  box-shadow: 0 0 0 3px var(--color-accent-soft), var(--shadow-float);
}
.composer-row {
  display: flex;
  align-items: flex-end;
  gap: 8px;
}
.composer textarea {
  flex: 1;
  min-width: 0;
  border: none;
  outline: none;
  background: transparent;
  resize: none;
  color: var(--color-text);
  font-family: inherit;
  font-size: 15.5px;
  line-height: 1.6;
  min-height: 36px;
  max-height: 180px;
  padding: 6px 4px;
}
/* 未输入内容时占位符保持单行省略，分屏或窄视口下永不被竖向腰斩 */
.composer textarea:placeholder-shown {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.composer textarea::placeholder {
  color: var(--color-muted);
}
.round {
  width: 36px;
  height: 36px;
  flex-shrink: 0;
  border-radius: 11px;
  display: grid;
  place-items: center;
  font-family: inherit;
  cursor: pointer;
  text-decoration: none;
  transition: background 0.15s, border-color 0.15s, color 0.15s, transform 0.12s;
}
.plus {
  border: 1px solid var(--color-line);
  background: var(--color-surface-subtle);
  color: var(--color-body);
}
.plus:hover {
  border-color: var(--color-line-strong);
  background: var(--color-ink);
  color: var(--color-text);
}
.scope {
  flex-shrink: 0;
  display: flex;
  align-items: center;
}
.scope select {
  appearance: none;
  -webkit-appearance: none;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
  color: var(--color-body);
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  padding: 7px 12px;
  max-width: 156px;
  white-space: nowrap;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s;
}
.scope select:hover {
  color: var(--color-text);
  border-color: var(--color-line-strong);
}
.scope select:focus {
  outline: none;
  border-color: var(--color-accent);
}
.send {
  border: none;
  background: var(--color-accent);
  color: #ffffff;
  font-weight: 600;
  box-shadow: 0 1px 2px rgba(29, 78, 216, 0.25);
}
.send:hover:not(:disabled) {
  background: var(--color-accent-hover);
}
.send:disabled {
  background: var(--color-surface-sunken);
  color: var(--color-muted);
  box-shadow: none;
  cursor: default;
}

/* ── 限定文件 ── */
.docsel {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--color-line);
}
.docsel-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 13.5px;
  color: var(--color-muted);
}
.docsel-toggle {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border: 1px solid var(--color-line);
  border-radius: 8px;
  background: var(--color-surface-subtle);
  color: var(--color-body);
  font-family: inherit;
  font-size: 13.5px;
  padding: 3px 10px;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.docsel-toggle:hover {
  border-color: var(--color-line-strong);
  color: var(--color-text);
  background: var(--color-panel);
}
.docsel-active {
  color: var(--color-text);
}
.docsel-clear {
  margin-left: 6px;
  border: none;
  background: none;
  padding: 0;
  color: var(--color-accent);
  font-family: inherit;
  font-size: 13.5px;
  cursor: pointer;
  text-decoration: underline;
}
.docsel-hint {
  color: var(--color-muted);
}
.docsel-menu {
  margin-top: 8px;
  max-height: 240px;
  overflow-y: auto;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-surface-subtle);
  padding: 8px;
}
.docsel-item {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 6px 8px;
  border-radius: 8px;
  cursor: pointer;
}
.docsel-item:hover {
  background: var(--color-panel);
}
.docsel-item.is-disabled {
  cursor: default;
  opacity: 0.72;
}
.docsel-name {
  font-size: 13.5px;
  color: var(--color-text);
  word-break: break-word;
}
.docsel-meta {
  font-size: 13.5px;
  color: var(--color-muted);
}
.docsel-why {
  width: 100%;
  padding-left: 22px;
  font-size: 13.5px;
  line-height: 1.5;
  color: var(--color-warn);
}
.docsel-state {
  margin: 4px 8px;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--color-muted);
}
.docsel-state.is-error {
  color: var(--color-danger);
}
.docsel-state.is-warn {
  color: var(--color-warn);
}
.docsel-menu-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 2px 6px 6px;
}
.docsel-filter {
  flex: 1;
  min-width: 0;
  margin-left: 8px;
  padding: 4px 10px;
  font: inherit;
  font-size: 13.5px;
  border: 1px solid var(--color-line);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-text);
}
.docsel-filter:focus {
  outline: none;
  border-color: var(--color-accent);
}
.docsel-menu-title {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-text);
}
.docsel-refresh,
.docsel-retry {
  flex-shrink: 0;
  font: inherit;
  font-size: 13.5px;
  padding: 2px 10px;
  border-radius: 8px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  color: var(--color-body);
  cursor: pointer;
}
.docsel-refresh:hover:not(:disabled) {
  border-color: var(--color-line-strong);
  color: var(--color-text);
}
.docsel-refresh:disabled {
  opacity: 0.6;
  cursor: default;
}
.docsel-retry {
  margin-left: 6px;
  border-color: currentColor;
  color: inherit;
}

/* ── 空态示例问题卡（纸面轻卡片 + 场景图标，告别满屏高饱和蓝块） ── */
.chips {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 20px;
}
.chip {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 7px 12px;
  border-radius: 10px;
  white-space: nowrap;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  color: var(--color-text);
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  cursor: pointer;
  box-shadow: var(--shadow-xs);
  transition: border-color 0.15s, box-shadow 0.15s, transform 0.12s;
}
.chip-ico {
  display: inline-flex;
  align-items: center;
  color: var(--color-accent);
}
.chip-cat {
  font-size: 13.5px;
  color: var(--color-muted);
  padding-left: 6px;
  border-left: 1px solid var(--color-line);
}
.chip:hover:not(:disabled) {
  border-color: var(--color-accent);
  box-shadow: var(--shadow-card);
}
.chip:disabled {
  opacity: 0.5;
  cursor: default;
}
.tip {
  margin: 14px 0 0;
  text-align: center;
  font-size: 13.5px;
  color: var(--color-muted);
}

/* ── 消息列表 ── */
.messages {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 20px 0 28px;
}
.messages-inner {
  width: 100%;
  max-width: clamp(680px, 76cqi, 940px);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.row {
  display: flex;
  gap: 10px;
}
.row.user {
  justify-content: flex-end;
  align-items: flex-end;
}
.bubble {
  max-width: 100%;
  min-width: 0;
}
.user-bubble {
  background: var(--color-ink);
  border: 1px solid var(--color-line);
  color: var(--color-text);
  padding: 10px 16px;
  border-radius: 16px 16px 4px 16px;
  font-size: 15px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
  max-width: min(82%, 680px);
}
.is-editing {
  width: min(560px, 100%);
  max-width: 100%;
  white-space: normal;
}
.edit-input {
  width: 100%;
  box-sizing: border-box;
  font: inherit;
  font-size: 15px;
  line-height: 1.6;
  color: var(--color-text);
  background: var(--color-panel);
  border: 1px solid var(--color-line-strong);
  border-radius: 10px;
  padding: 8px 10px;
  resize: vertical;
  min-height: 60px;
}
.edit-input:focus {
  outline: none;
  border-color: var(--color-accent);
  box-shadow: 0 0 0 3px var(--color-accent-soft);
}
.edit-error {
  margin: 4px 0 0;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--color-danger);
}
.edit-hint {
  margin: 6px 0 0;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--color-muted);
}
.edit-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 8px;
}
.msg-action.is-primary {
  border-color: var(--color-accent);
  background: var(--color-accent);
  color: #ffffff;
}
.msg-action:disabled {
  opacity: 0.55;
  cursor: default;
}
.row.user .edit-entry {
  align-self: flex-end;
}

/* ── 助手回答：可验签的证据档案卡（Evidence Dossier Card） ── */
.assistant .dossier-card {
  flex: 1;
  background: var(--color-panel);
  border: 1px solid var(--color-line);
  border-radius: 16px;
  box-shadow: var(--shadow-card);
  overflow: hidden;
  font-size: 15px;
}
.dossier-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
  padding: 10px 18px;
  background: var(--color-surface-subtle);
  border-bottom: 1px solid var(--color-line);
}
.dh-brand {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}
.dh-name {
  font-size: 14px;
  font-weight: 600;
  letter-spacing: -0.01em;
  color: var(--color-text);
}
.st {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 13.5px;
  font-weight: 500;
}
.st.ok {
  background: var(--color-ok-soft);
  color: var(--color-ok);
}
.st.err {
  background: var(--color-danger-soft);
  color: var(--color-danger);
}
.st.warn {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.st.running {
  background: var(--color-accent-soft);
  color: var(--color-accent);
}
.meta {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 13.5px;
  color: var(--color-muted);
}
.meta .when {
  color: var(--color-muted);
}
.runid {
  padding: 1px 7px;
  border-radius: 6px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  font-size: 13.5px;
  color: var(--color-muted);
}
.dh-evidence-btn {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 11px;
  border-radius: 999px;
  border: 1px solid var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-body);
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.dh-evidence-btn:hover {
  border-color: var(--color-accent);
  color: var(--color-accent);
}
.dh-evidence-btn.is-linked {
  border-color: var(--color-accent);
  background: var(--color-accent-soft);
  color: var(--color-accent);
  font-weight: 600;
}

.dossier-body {
  padding: 16px 18px 14px;
}

/* ── 精密管线步进轨（执行轨迹） ── */
.thinking {
  font-size: 13.5px;
  color: var(--color-body);
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
  border-radius: 12px;
  padding: 9px 12px;
  margin-bottom: 14px;
}
.thinking summary {
  display: flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
  list-style: none;
  color: var(--color-text);
  font-weight: 500;
  user-select: none;
}
.thinking summary::-webkit-details-marker {
  display: none;
}
.think-caret {
  color: var(--color-muted);
  transition: transform 0.15s;
  transform: rotate(-90deg);
}
.thinking[open] .think-caret {
  transform: rotate(0deg);
}
.thinking ol {
  margin: 10px 0 2px;
  padding: 4px 0 2px 4px;
  list-style: none;
  border-top: 1px dashed var(--color-line);
}
.thinking li {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 5px 4px;
}
.step-idx {
  font-size: 12.5px;
  color: var(--color-muted);
  min-width: 20px;
}
.mark {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  font-size: 10px;
  flex-shrink: 0;
}
.mark.succeeded {
  background: var(--color-ok-soft);
  color: var(--color-ok);
}
.mark.failed {
  background: var(--color-danger-soft);
  color: var(--color-danger);
}
.mark.running {
  background: var(--color-surface-sunken);
  color: var(--color-body);
  animation: mark-breathe 1.4s ease-in-out infinite;
}
.mark.unknown {
  background: var(--color-surface-sunken);
  color: var(--color-muted);
}
@keyframes mark-breathe {
  0%, 100% { opacity: 0.55; }
  50% { opacity: 1; }
}
@media (prefers-reduced-motion: reduce) {
  .mark.running { animation: none; }
}
.mark.warning {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.label {
  color: var(--color-text);
}
.agent {
  margin-left: auto;
  font-size: 12.5px;
  color: var(--color-muted);
  padding: 1px 6px;
  border-radius: 5px;
  background: var(--color-panel);
  border: 1px solid var(--color-line);
}
.step-note {
  flex-basis: 100%;
  margin-left: 46px;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--color-muted);
}
.thinking-line {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  color: var(--color-accent);
  font-size: 13.5px;
  margin: 0 0 12px;
}
.thinking-line.is-action {
  padding: 5px 11px;
  border: 1px dashed var(--color-line-strong);
  border-radius: 8px;
  background: var(--color-surface-subtle);
  color: var(--color-body);
  cursor: pointer;
  font-family: inherit;
}
.thinking-line.is-action:hover {
  border-color: var(--color-accent);
  color: var(--color-accent);
}
.thinking-line.is-failed {
  color: var(--color-danger);
}
.pulse-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
  animation: pulse 1.2s ease-in-out infinite;
}
@keyframes pulse {
  0%, 100% { opacity: 0.3; transform: scale(0.8); }
  50% { opacity: 1; transform: scale(1.1); }
}

/* ── 答案正文排版 ── */
.answer {
  color: var(--color-text);
  line-height: 1.82;
  white-space: pre-wrap;
  word-break: break-word;
}
.answer.md {
  white-space: normal;
}
.answer.md :deep(p) {
  margin: 0 0 10px;
}
.answer.md :deep(p:last-child) {
  margin-bottom: 0;
}
.answer.md :deep(ul),
.answer.md :deep(ol) {
  margin: 6px 0 10px;
  padding-left: 22px;
}
.answer.md :deep(li) {
  margin: 3px 0;
}
.answer.md :deep(code) {
  font-family: var(--font-mono);
  font-size: 13px;
  padding: 1px 6px;
  border-radius: 5px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
}
.answer.md :deep(.md-copy) {
  position: absolute;
  top: 7px;
  right: 8px;
  font: inherit;
  font-size: 12.5px;
  padding: 2px 9px;
  border-radius: 999px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  color: var(--color-body);
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.15s, color 0.15s, border-color 0.15s;
}
.answer.md :deep(pre.md-pre:hover .md-copy),
.answer.md :deep(.md-copy:focus-visible) {
  opacity: 1;
}
.answer.md :deep(.md-copy:hover) {
  border-color: var(--color-accent);
  color: var(--color-accent);
}
.answer.md :deep(.md-copy.is-failed) {
  border-color: var(--color-warn);
  color: var(--color-warn);
  opacity: 1;
}
.answer.md :deep(pre.md-pre) {
  position: relative;
  margin: 10px 0 12px;
  padding: 12px 14px;
  border-radius: 10px;
  border: 1px solid var(--color-line);
  background: var(--color-surface-subtle);
  overflow-x: auto;
}
.answer.md :deep(pre.md-pre > code) {
  display: block;
  padding: 0;
  border: none;
  background: none;
  font-size: 13px;
  line-height: 1.7;
  white-space: pre;
}
.answer.md :deep(pre.md-pre[data-lang])::after {
  content: attr(data-lang);
  position: absolute;
  top: 7px;
  right: 10px;
  font-family: var(--font-mono);
  font-size: 11.5px;
  letter-spacing: 0.04em;
  color: var(--color-muted);
  text-transform: lowercase;
}
.answer.md :deep(blockquote) {
  margin: 8px 0;
  padding: 4px 0 4px 12px;
  border-left: 2px solid var(--color-line-strong);
  color: var(--color-body);
}
.answer.md :deep(table) {
  border-collapse: collapse;
  margin: 8px 0 12px;
  font-size: 13.5px;
}
.answer.md :deep(th),
.answer.md :deep(td) {
  border: 1px solid var(--color-line);
  padding: 6px 10px;
  text-align: left;
}
.answer.md :deep(th) {
  background: var(--color-surface-subtle);
  font-weight: 600;
}
.answer.md :deep(h3),
.answer.md :deep(h4),
.answer.md :deep(h5) {
  margin: 12px 0 6px;
  font-size: 15px;
}
.answer.md :deep(.wkm-marker) {
  display: inline-block;
  margin: 0 2px;
  padding: 0 5px;
  border-radius: 5px;
  background: var(--color-accent-soft);
  color: var(--color-accent);
  font-family: var(--font-mono);
  font-size: 12.5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1.5;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}
.answer.md :deep(.wkm-marker:hover) {
  background: var(--color-accent);
  color: #ffffff;
}
.cite.is-flash {
  animation: cite-flash 1.2s ease-out;
}
@keyframes cite-flash {
  0%, 100% { border-color: var(--color-line); background: var(--color-surface-subtle); }
  25% { border-color: var(--color-accent); background: var(--color-accent-soft); }
  60% { border-color: rgba(29, 78, 216, 0.35); background: rgba(29, 78, 216, 0.05); }
}
@media (prefers-reduced-motion: reduce) {
  .cite.is-flash { animation: none; border-color: var(--color-accent); background: var(--color-accent-soft); }
}

/* ── SQL 结果表（档案账本风） ── */
.result-table {
  margin-top: 14px;
}
.result-caption {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-text);
  margin-bottom: 8px;
  white-space: nowrap;
}
.result-caption :deep(svg) {
  color: var(--color-accent);
}
.twrap {
  overflow-x: auto;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-panel);
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13.5px;
}
th, td {
  padding: 8px 12px;
  text-align: left;
  border-bottom: 1px solid var(--color-line);
  white-space: nowrap;
}
th {
  color: var(--color-muted);
  font-weight: 600;
  background: var(--color-surface-subtle);
}
td {
  color: var(--color-text);
}
td.is-num {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}
tbody tr:hover td {
  background: var(--color-surface-subtle);
}
tr:last-child td {
  border-bottom: none;
}

/* ── 引用来源：档案引文签（无蓝色装饰竖线） ── */
.citations {
  margin-top: 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.cite-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-text);
}
.cite-title :deep(svg) {
  color: var(--color-accent);
}
.cite-count {
  font-size: 12.5px;
  color: var(--color-muted);
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
}
.cite {
  display: flex;
  gap: 11px;
  padding: 11px 13px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
  border-radius: 12px;
  transition: border-color 0.15s, background 0.15s;
}
.cite:hover {
  border-color: var(--color-line-strong);
  background: var(--color-panel);
}
.cite-idx {
  width: 24px;
  height: 24px;
  border-radius: 7px;
  background: var(--color-panel);
  border: 1px solid var(--color-line);
  color: var(--color-accent);
  font-size: 12.5px;
  font-weight: 600;
  display: grid;
  place-items: center;
  flex-shrink: 0;
}
.cite-body {
  flex: 1;
  min-width: 0;
}
.cite-head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px;
}
.cite-doc {
  font-size: 14px;
  color: var(--color-text);
  font-weight: 600;
}
.cite-ver {
  font-size: 13.5px;
  color: var(--color-muted);
  background: var(--color-panel);
  border: 1px solid var(--color-line);
  border-radius: 5px;
  padding: 0 6px;
  line-height: 1.5;
}
.cite-page {
  margin-left: auto;
  flex-shrink: 0;
  font-size: 13.5px;
  color: var(--color-muted);
}
.cite-path {
  font-size: 13.5px;
  color: var(--color-muted);
  margin-top: 4px;
  word-break: break-word;
}
.trace-code {
  flex-shrink: 0;
  font-size: 13.5px;
  color: var(--color-warn);
  background: var(--color-warn-soft);
  border-radius: 5px;
  padding: 1px 6px;
}
.run-error {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 10px;
  padding: 9px 12px;
  border-radius: 10px;
  border-left: 2px solid var(--color-warn);
  background: var(--color-warn-soft);
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--color-warn);
}
.run-error-link {
  flex-shrink: 0;
  font: inherit;
  font-size: 13.5px;
  padding: 2px 11px;
  border-radius: 999px;
  border: 1px solid currentColor;
  background: transparent;
  color: inherit;
  cursor: pointer;
}
.run-error-link:hover {
  background: rgba(180, 83, 9, 0.12);
}
.cite-ocr-ocr,
.cite-ocr-unknown {
  color: var(--color-warn);
}
.cite-quote-wrap {
  margin: 8px 0 0;
}
.cite-text {
  font-size: 13.5px;
  color: var(--color-body);
  line-height: 1.72;
  white-space: pre-wrap;
  word-break: break-word;
  padding: 8px 11px;
  border-radius: 8px;
  background: var(--color-panel);
  border: 1px solid var(--color-line);
}
.cite-text.is-clamp {
  display: -webkit-box;
  -webkit-line-clamp: 4;
  -webkit-box-orient: vertical;
  overflow: hidden;
  max-height: 8.2em;
}
.cite-toggle {
  margin: 5px 0 0;
  padding: 0;
  border: none;
  background: none;
  cursor: pointer;
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  color: var(--color-accent);
}
.cite-toggle:hover {
  text-decoration: underline;
}
.cite-links {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 8px;
}
.cite-locate {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 9px;
  border-radius: 7px;
  border: 1px solid var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-body);
  font-family: inherit;
  font-size: 13.5px;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s;
}
.cite-locate:hover {
  border-color: var(--color-accent);
  color: var(--color-accent);
}
.cite-link {
  font-size: 13.5px;
  color: var(--color-accent);
  text-decoration: none;
  border-bottom: 1px solid rgba(29, 78, 216, 0.35);
  padding-bottom: 1px;
  cursor: pointer;
}
.cite-link:hover {
  border-bottom-color: var(--color-accent);
}

/* ── 逐字草稿 / 执行事实 / 澄清补充 ── */
.draft {
  margin-top: 10px;
  padding: 10px 12px;
  background: var(--color-accent-soft);
  border: 1px dashed rgba(29, 78, 216, 0.28);
  border-radius: 10px;
}
.draft-head {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 0 0 4px;
  font-size: 13.5px;
}
.draft-label {
  font-weight: 600;
  color: var(--color-accent);
}
.draft-note {
  margin: 0;
  color: var(--color-muted);
  font-size: 13.5px;
}
.draft-text {
  margin: 0;
  white-space: pre-wrap;
  line-height: 1.7;
  color: var(--color-body);
}
.facts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 12px 0 0;
  font-size: 13.5px;
}
.fact {
  display: inline-flex;
  align-items: center;
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
  color: var(--color-body);
}
.fact.is-ok {
  background: var(--color-ok-soft);
  border-color: rgba(21, 128, 61, 0.22);
  color: var(--color-ok);
}
.fact.is-warn {
  background: var(--color-warn-soft);
  border-color: rgba(180, 83, 9, 0.24);
  color: var(--color-warn);
}
.fact[title] {
  cursor: help;
}
.clarify {
  margin-top: 12px;
  padding: 12px 14px;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-surface-subtle);
}
.clarify-lead {
  margin: 0 0 8px;
  font-size: 13.5px;
  color: var(--color-muted);
}
.clarify-slot + .clarify-slot {
  margin-top: 10px;
}
.clarify-q {
  margin: 0 0 6px;
  font-size: 14px;
  font-weight: 500;
  color: var(--color-text);
}
.clarify-options {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.clarify-chip {
  font: inherit;
  font-size: 13.5px;
  padding: 4px 12px;
  border-radius: 999px;
  border: 1px solid var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-text);
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.clarify-chip:hover {
  border-color: var(--color-accent);
  color: var(--color-accent);
}
.clarify-chip.is-picked {
  border-color: var(--color-accent);
  background: var(--color-accent);
  color: #ffffff;
}
.clarify-none {
  margin: 0;
  font-size: 13.5px;
  color: var(--color-muted);
}
.clarify-send {
  margin-top: 10px;
  font: inherit;
  font-size: 13.5px;
  font-weight: 600;
  padding: 6px 14px;
  border-radius: 999px;
  border: 1px solid transparent;
  background: var(--color-accent);
  color: #ffffff;
  cursor: pointer;
}
.clarify-send:hover:not(:disabled) {
  background: var(--color-accent-hover);
}
.clarify-send:disabled {
  opacity: 0.5;
  cursor: default;
}

/* ── 卡片底栏：消息操作 + 整理为知识词条统一收纳 ── */
.dossier-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
  padding: 10px 18px;
  background: var(--color-surface-subtle);
  border-top: 1px solid var(--color-line);
}
.msg-actions {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.msg-action {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font: inherit;
  font-size: 13.5px;
  padding: 4px 10px;
  border-radius: 8px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  color: var(--color-body);
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.msg-action:hover:not(:disabled) {
  border-color: var(--color-line-strong);
  color: var(--color-text);
}
.org {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-left: auto;
}
.org-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 12px;
  border: 1px solid var(--color-line-strong);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-text);
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.org-btn:hover:not(:disabled) {
  border-color: var(--color-accent);
  color: var(--color-accent);
}
.org-btn:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}
.org-btn:disabled {
  cursor: not-allowed;
  color: var(--color-muted);
  background: var(--color-surface-sunken);
  border-color: var(--color-line);
}
.org-btn-ghost {
  background: var(--color-panel);
  color: var(--color-body);
}
.org-btn-primary {
  border-color: transparent;
  background: var(--color-accent);
  color: #ffffff;
  font-weight: 600;
}
.org-btn-primary:hover:not(:disabled) {
  background: var(--color-accent-hover);
  color: #ffffff;
}
.org-state {
  font-size: 13.5px;
  line-height: 1.5;
  color: var(--color-body);
}
.org-state.is-queued,
.org-state.is-running,
.org-state.is-submitting {
  color: var(--color-warn);
}
.org-state.is-succeeded {
  color: var(--color-ok);
}
.org-state.is-failed,
.org-state.is-blocked {
  color: var(--color-danger);
}
.org-detail {
  margin: 0;
  padding: 8px 18px 12px;
  background: var(--color-surface-subtle);
  border-top: 1px dashed var(--color-line);
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--color-body);
  word-break: break-word;
}
.org-detail.is-error {
  color: var(--color-danger);
}

@container chat (max-width: 640px) {
  .stage {
    padding: 0 14px;
  }
  .dossier-head,
  .dossier-body,
  .dossier-foot {
    padding-inline: 14px;
  }
  .brand-word {
    font-size: clamp(2.1rem, 10vw, 2.8rem);
  }
  .scope select {
    max-width: 138px;
    white-space: nowrap;
  }
  .org {
    margin-left: 0;
  }
}
</style>
