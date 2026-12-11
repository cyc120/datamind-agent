<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import SideNav from '../components/SideNav.vue'
import ChatPanel from '../components/chat/ChatPanel.vue'
import ConstellationGraph from '../components/stargraph/ConstellationGraph.vue'
import NodeDetail from '../components/stargraph/NodeDetail.vue'
import AppIcon from '../components/ui/AppIcon.vue'
import AsyncPaneFallback from '../components/ui/AsyncPaneFallback.vue'
import { defineResilientAsyncComponent } from '../utils/asyncChunk'
import { ChatAbortedError, streamChat, getEvidence, getEvents } from '../api/client'
import { useModelAccess } from '../composables/useModelAccess'
import { useSessions } from '../composables/useSessions'
import { editSource, regenerateSource } from '../components/chat/regenerate'
import { modelNotice } from '../components/chat/modelNotice'
import { evidenceNotice, type EvidenceLoad } from '../components/chat/evidenceState'
import { runNotStartedText } from '../components/chat/runErrors'
import { canLoadTrace, traceErrorText } from '../components/chat/traceRestore'
import { clarificationFrom } from '../components/chat/clarification'
import { appendDraft, deltaText } from '../components/chat/answerDraft'
import { questionTooLongText, withinQuestionBudget } from '../components/chat/inputBudget'
import { buildHistory, historyNotice } from '../components/chat/history'
import { needsSessionNavigation, sessionRoute, stateQuery } from '../components/chat/sessionUrl'
import { errorTextFrom } from '../components/files/uploadHonesty'
import type {
  ChatMessage,
  ChatPayload,
  Citation,
  DocumentRef,
  EvidenceGraph,
  EvidenceNode,
  FinalResult,
  SessionMessage,
  SessionRunResult,
} from '../api/types'

const route = useRoute()
const wikiActive = computed(() => route.query.panel === 'wiki')
const WikiPage = defineResilientAsyncComponent(() => import('./WikiPage.vue'), {
  label: '知识库',
  backTo: '/app',
})
const wikiPaneError = ref('')
watch(
  () => route.fullPath,
  () => {
    wikiPaneError.value = ''
  },
)
onErrorCaptured((err) => {
  if (!wikiActive.value) return true
  wikiPaneError.value = err instanceof Error ? err.message : String(err || '视图渲染异常')
  return false
})
const router = useRouter()

const messages = ref<ChatMessage[]>([])
const running = ref(false)
/** 当前这次流式提问的中断器：没有它就等于用户无法停止生成。 */
let chatController: AbortController | null = null
const graph = reactive<EvidenceGraph>({ nodes: [], edges: [], claims: [] })
const selectedNode = ref<EvidenceNode | null>(null)

/** 证据图的加载状态：把「没有证据」与「没读出来」分开（见 components/chat/evidenceState.ts）。
 *  此前 `getEvidence()` 失败被静默吞掉，证据区只剩一张 0 节点的空图，用户分不清两件事。 */
const evidenceStatus = reactive<{ state: EvidenceLoad; nodeCount: number; reason?: string }>({
  state: 'idle',
  nodeCount: 0,
})
const evidenceNoticeState = computed(() => evidenceNotice(evidenceStatus))
/** 失败后重试用：记住要重读哪一次运行的证据。 */
const evidenceRunId = ref<string | null>(null)

/** 唯一的证据读取实现：本次运行与历史会话回放共用（否则两处的失败处理必然漂移）。 */
async function loadEvidence(runId: string, options: { forSession?: string } = {}): Promise<void> {
  if (!runId) return
  evidenceRunId.value = runId
  evidenceStatus.state = 'loading'
  evidenceStatus.reason = undefined
  try {
    const evidence = await getEvidence(runId)
    // 回放期间用户可能已经切走或又发起了新运行：旧结果不许写进当前视图。
    if (options.forSession && (sessionId.value !== options.forSession || running.value)) return
    graph.nodes = evidence.nodes ?? []
    graph.edges = evidence.edges ?? []
    graph.claims = evidence.claims ?? []
    evidenceStatus.state = 'loaded'
    evidenceStatus.nodeCount = graph.nodes.length
    if (graph.nodes.length) evidenceHint.value = true
  } catch (e) {
    if (options.forSession && (sessionId.value !== options.forSession || running.value)) return
    graph.nodes = []
    graph.edges = []
    graph.claims = []
    evidenceStatus.state = 'failed'
    evidenceStatus.nodeCount = 0
    // 如实带出原因（含服务端错误码），绝不吞成「没有证据」。
    evidenceStatus.reason = errorTextFrom(e, '证据图读取失败')
  }
}

/** 证据图加载失败后的重试入口。 */
function reloadEvidence(): void {
  if (evidenceRunId.value) void loadEvidence(evidenceRunId.value)
}
/** 服务健康来自 /health，与「模型可用」是两件事（见 useModelAccess） */
const {
  serviceState: healthState,
  serviceHint,
  refresh: refreshService,
  configState: modelConfigState,
  config: modelConfigView,
  bootstrap: bootstrapModelAccess,
} = useModelAccess()

/** 每次**真正发起**一次运行时给消息盖本机时间：服务端最终结果里没有时间字段。
 *  重新生成/编辑重跑时旧的 `startedAt` 必须清掉（那是上一次运行的时间，留着就是错的）。 */
function stampRun(message: ChatMessage): void {
  message.localAt = Date.now()
  message.startedAt = undefined
}

/** 本次请求实际带上的上文（含被裁剪的情况）：界面据此如实说明上下文不完整。 */
const historyNoticeText = ref('')

/** 重新生成/编辑时「参数是兜底的」的说明（历史会话没有记录模式与限定文件）；空串=不显示。 */
const rerunNotice = ref('')

/** 深链 `?mode=` 带来的范围：交给 ChatPanel 落到控件上（界面显示必须与实际一致）。 */
const deepLinkMode = ref('')

/** 点击服务状态灯 = 重新检测（离线时不必刷新整页）。 */
function recheckService(): void {
  void refreshService()
}

/** 「模型没配密钥」必须在提问**之前**说（此前只读服务健康，用户要失败一次才知道）。
 *  判定与文案的唯一来源是 components/chat/modelNotice.ts：只在确实缺密钥时提示，
 *  密钥存在时什么都不说（密钥存在≠模型可用，连通性另有检测）。 */
const modelNoticeState = computed(() =>
  modelNotice(modelConfigState.value, modelConfigView.value?.has_key),
)

/**
 * 主区两个视图：对话 / 证据轨迹。
 *
 * 布局是「侧边栏 + 主区」两栏，主区顶部切换，选中者占满整个主区宽度
 * （1440 视口下约 1200px，1600 下约 1360px），不再是原来那个 490px 的常驻右栏。
 *
 * 两个视图都用 v-show 而不是 v-if：ConstellationGraph / NodeDetail / ChatPanel
 * 都只有一份实例，DOM 与组件状态都不重建。切走再切回来，正在跑的运行、
 * 已产出的证据图、选中的节点、滚动位置全都还在（v-if 会卸载聊天面板，
 * 正在流式写入的消息会跟着一起没）。
 */
type MainView = 'chat' | 'graph'
const activeView = ref<MainView>('chat')
/** 宽屏动态分屏：用户主动开启「并排证据」或从回答里点击定位引用时，对话与证据检视台同屏并排。 */
const splitOpen = ref(false)
const centerEl = ref<HTMLElement | null>(null)
const chatPanelRef = ref<InstanceType<typeof ChatPanel> | null>(null)

function onWikiAskAbout(prompt: string): void {
  activeView.value = 'chat'
  const query = route.query.session ? { session: String(route.query.session) } : {}
  void router.push({ path: '/app', query }).then(() =>
    nextTick(() => {
      chatPanelRef.value?.prefillQuestion(prompt)
    }),
  )
}
/** 引用卡片悬停/定位时高亮的证据节点 ID 集合（纯本地高亮，不发网络请求）。 */
const highlightedNodeIds = ref<string[]>([])
/** 对话侧有新证据产出时的提示点：只提示，不强制把用户从对话里拽走 */
const evidenceHint = ref(false)

/** 当前实际是否处于并排分屏态（仅对话主视图下生效，切去全屏图谱时自动收起分屏）。 */
const splitActive = computed(() => activeView.value === 'chat' && splitOpen.value)

/** 从对话切到证据轨迹时清掉提示点；进入全屏图谱时收起分屏，避免语义重叠。 */
watch(activeView, (v) => {
  if (v === 'graph') {
    evidenceHint.value = false
    splitOpen.value = false
  }
})
watch(splitOpen, (open) => {
  if (open) evidenceHint.value = false
})

function toggleSplitStage(): void {
  if (activeView.value !== 'chat') {
    activeView.value = 'chat'
    splitOpen.value = true
    return
  }
  splitOpen.value = !splitOpen.value
}

function onViewTabKeydown(event: KeyboardEvent): void {
  if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
  event.preventDefault()
  if (activeView.value === 'chat') {
    activeView.value = 'graph'
  } else {
    activeView.value = 'chat'
    splitOpen.value = false
  }
}

function onMainKeydown(event: KeyboardEvent): void {
  if (event.key !== 'Escape' || running.value || !selectedNode.value) return
  const target = event.target as HTMLElement | null
  if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return
  if (activeView.value === 'graph' || splitActive.value) {
    selectedNode.value = null
  }
}

function canShowSplitStage(): boolean {
  const width = centerEl.value?.clientWidth ?? (typeof window !== 'undefined' ? window.innerWidth : 0)
  return width >= 1180
}

/** 按真实字段把一条引用匹配回当前证据图里的对应节点（优先 Chunk，其次 Document / DocumentFact）。 */
function matchCitationNodes(citation: Citation): EvidenceNode[] {
  const chunkId = String(citation.chunk_id || '').trim()
  const docId = String(citation.document_id || '').trim()
  const title = String(citation.title || '').trim()
  const exactChunk: EvidenceNode[] = []
  const docMatches: EvidenceNode[] = []
  for (const node of graph.nodes) {
    const refKey = String(node.ref_key || '')
    const payload = (node.payload || {}) as Record<string, any>
    if (
      chunkId &&
      (refKey === chunkId || refKey.includes(chunkId) || String(payload.chunk_id || '') === chunkId)
    ) {
      exactChunk.push(node)
      continue
    }
    if (
      (docId && (refKey === docId || String(payload.document_id || '') === docId)) ||
      (title && String(payload.title || '') === title)
    ) {
      docMatches.push(node)
    }
  }
  return exactChunk.length ? exactChunk : docMatches
}

function hoverCitation(citation: Citation | null): void {
  if (!citation) {
    highlightedNodeIds.value = []
    return
  }
  highlightedNodeIds.value = matchCitationNodes(citation).map((n) => n.evidence_id)
}

function ensureEvidenceForRun(runId?: string | null): Promise<void> {
  if (!runId || runId === evidenceRunId.value) return Promise.resolve()
  return loadEvidence(runId)
}

async function openEvidencePanel(payload: { runId?: string | null }): Promise<void> {
  await ensureEvidenceForRun(payload.runId)
  if (canShowSplitStage()) {
    activeView.value = 'chat'
    splitOpen.value = true
  } else {
    activeView.value = 'graph'
  }
}

async function inspectCitation(payload: { citation: Citation; runId?: string | null }): Promise<void> {
  await ensureEvidenceForRun(payload.runId)
  if (canShowSplitStage()) {
    activeView.value = 'chat'
    splitOpen.value = true
  } else {
    activeView.value = 'graph'
  }
  const matched = matchCitationNodes(payload.citation)
  highlightedNodeIds.value = matched.map((n) => n.evidence_id)
  if (matched.length) {
    selectedNode.value = matched[0]
  }
}

/**
 * 会话状态与侧边栏共用同一份（useSessions 是模块级单例）。
 * 这里只读 activeId：侧边栏点行、深链进入、删除活动会话，都会让 activeId 变化，
 * 于是「换会话」只有 watch(activeId) 这一条路径，不存在两套切换逻辑。
 */
const {
  activeId: sessionId,
  bootstrap: bootstrapSessions,
  refresh: refreshSessions,
  loadTranscript,
  create: createSession,
  consumePendingNewChat,
  setBusyGuard,
  revealHistory,
} = useSessions()

/** 会话 id 的严格形状：`sess-` + uuid4().hex[:24]（与后端 sessions._session_id 一致） */
const SESSION_ID_RE = /^sess-[0-9a-f]{24}$/

/** 会话归属字段由 types.ts 补（另一位同学负责），这里按可选字段传 */
type ChatPayloadWithSession = ChatPayload & { conversation_id?: string }

/**
 * 切换会话 = 换一段对话 + 换一份证据，两件事必须同时做。
 * 此前证据图只在 newChat 里被清空过；如果切会话不动它，就会出现
 * 「消息是 B 的、星图还停在 A 的」这种最容易骗人的状态。
 */
function resetEvidence() {
  graph.nodes = []
  graph.edges = []
  graph.claims = []
  selectedNode.value = null
  highlightedNodeIds.value = []
  evidenceHint.value = false
  // 新一轮提问要从「还没有」开始：上一轮失败/为空的提示不能留在屏幕上说这一轮的事。
  evidenceStatus.state = 'idle'
  evidenceStatus.nodeCount = 0
  evidenceStatus.reason = undefined
  evidenceRunId.value = null
}

/** 把「一个 run 一条」的服务端投影摊平成「用户气泡 + 助手气泡」，顺序即 started_at 顺序 */
function rebuildMessages(rows: SessionMessage[], rich: SessionRunResult[] = []) {
  // 富内容按 run_id 建索引：响应是**最近优先**（与 rows 相反），所以只能按 id 对齐，
  // 不能按下标 zip —— 那是这套接口最容易写错、又最难在页面上看出来的一处。
  const payloads = new Map<string, FinalResult>()
  for (const item of Array.isArray(rich) ? rich : []) {
    if (item && typeof item.run_id === 'string' && item.result) payloads.set(item.run_id, item.result)
  }
  const next: ChatMessage[] = []
  for (const row of Array.isArray(rows) ? rows : []) {
    const runId = String(row?.run_id ?? '')
    const answer = typeof row?.answer === 'string' ? row.answer : ''
    const status = String(row?.status ?? '').toUpperCase()
    // 历史里可能有「还没产出 answer」的 run：仍在跑的渲染成进行中，已结束的按失败呈现，
    // 不能因为 answer 为空就把它显示成一条正常答案。
    const pending = status === 'RUNNING' || status === 'PENDING' || status === 'QUEUED'
    const final = runId ? payloads.get(runId) : undefined
    next.push({
      id: `hist-${runId}-u`,
      role: 'user',
      content: typeof row?.question === 'string' ? row.question : '',
    })
    next.push({
      id: `hist-${runId}-a`,
      role: 'assistant',
      // 正文以 `runs.answer` 为准（它与富内容里的 answer 同源；取 run 行能让「有正文但
      // 没有终态事件」的老 run 照常显示），富内容只补它拿不到的那几块。
      content: answer,
      status: pending ? 'running' : answer ? 'done' : 'error',
      // 服务端记录的时间：**权威**，回放时优先用它（实时结果里没有时间字段）
      startedAt: typeof row?.started_at === 'string' ? row.started_at : undefined,
      runId: runId || undefined,
      runStatus: (row?.status as ChatMessage['runStatus']) ?? undefined,
      confidence: typeof row?.confidence_level === 'string' ? row.confidence_level : undefined,
      // 历史富内容：SQL 结果表 / 引用 / 工业核验表。这是「打开历史会话只剩纯文本」
      // 的修复点——流式路径在 send() 里做同样三件事（见下面的 final.* 赋值）。
      sqlResult: final?.sql_result,
      citations: final?.rag_result?.citations,
      industrialResult: final?.industrial_result,
      // 这两项**回放里也有**（实测 `/v1/sessions/{id}/results` 带 `turns_used` 与
      // `rag_result.elapsed_ms`），所以历史回答也要能显示「使用上文 N 轮 / 回答耗时」——
      // 只在实时路径记录会让刷新后的事实凭空消失（R41/R42 的真实缺陷）。
      turnsUsed: typeof final?.turns_used === 'number' ? final.turns_used : undefined,
      ragElapsedMs: typeof final?.rag_result?.elapsed_ms === 'number'
        ? final.rag_result.elapsed_ms
        : undefined,
      clarification: clarificationFrom(final as unknown as Record<string, any>) ?? undefined,
      error: final?.error_code ?? undefined,
    })
  }
  messages.value = next
}

/**
 * 历史会话的证据星图：只点亮**最近一个走到终态的 run**。
 *
 * 为什么是「最近一个」而不是全部：星图一次只画一张（与流式路径一致——每次提问都会
 * resetEvidence 再画当前这一轮）。窗口外的更早轮次不再单独取证据，否则打开一个长会话
 * 会变成几十次请求。取不到（该 run 没有证据/接口失败）就保持空图，不猜。
 *
 * 竞态：请求回来的那一刻会话可能已经切走了（`id` 不再是 activeId，或用户已经开始新一轮
 * 流式回答）。这时**必须不写**——否则会出现「消息是 B 的、星图停在 A 的」这种最容易骗人的
 * 状态；调用方也不能在事后补一次 resetEvidence 兜底，那会把 B 刚点亮的证据一起清掉。
 */
async function showEvidenceForHistory(id: string, rows: SessionMessage[], rich: SessionRunResult[]) {
  // 先归零：否则切到一个「没有任何走到终态的 run」的会话时，上一段的
  // 「证据没读出来 / 没有证据」提示会**留在屏幕上**，说的却是另一个会话的事。
  evidenceStatus.state = 'idle'
  evidenceStatus.nodeCount = 0
  evidenceStatus.reason = undefined
  evidenceRunId.value = null
  const withResult = new Set(
    (Array.isArray(rich) ? rich : [])
      .filter((item) => item && item.result)
      .map((item) => item.run_id),
  )
  for (let index = rows.length - 1; index >= 0; index -= 1) {
    const runId = String(rows[index]?.run_id ?? '')
    if (!runId || !withResult.has(runId)) continue
    await loadEvidence(runId, { forSession: id })
    return
  }
}

/**
 * 读某个会话的 transcript 并铺进消息区。
 * loadTranscript 内部按会话 id 合并并发请求，watch 与 onMounted 同时调用也只发一次。
 */
async function showTranscript(id: string) {
  const history = await loadTranscript(id)
  // 期间又切走了、或正在流式写答案：绝不覆盖本地 messages
  // （取舍理由见 setBusyGuard 的注释）。
  if (sessionId.value !== id || running.value) return
  rebuildMessages(history.messages, history.results)
  await showEvidenceForHistory(id, history.messages, history.results)
}

/**
 * 运行中禁止切换/删除会话 —— 守卫注册进 useSessions，侧边栏的行点击也要过这一关。
 * 取舍：**阻塞切换**而不是「快照后丢弃」。流式回答期间 assistant 那一条还在被
 * SSE 回调持续写入，中途重建 messages 会让已产出的内容凭空消失；阻塞只多一句提示。
 */
setBusyGuard(() => running.value)
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onMainKeydown)
  setBusyGuard(null)
  chatController?.abort()
  chatController = null
})

// activeId 是唯一的切换信号：侧边栏选中、深链启动、删除活动会话都会走到这里
watch(
  sessionId,
  (id) => {
    resetEvidence()
    if (!id) {
      messages.value = []
      return
    }
    void showTranscript(id)
  },
  { immediate: true },
)

/**
 * 当前会话同步进地址栏（大众 AI 应用的常规：复制地址即可分享这段对话）。
 * 只在**确实不一致**时导航：`replace` 是写操作，无条件写会反复进历史栈、
 * 还可能把正在处理的 `?q=` 命令参数提前抹掉。
 *
 * ⚠️ 位置有硬约束：`sessionId` 来自上面的 `useSessions()` 解构，而 `watch(sessionId, …)`
 * 会**立即读取**这个标识符。第 20 轮曾把它写在解构之前，于是 setup 阶段直接
 * `ReferenceError: Cannot access 'sessionId' before initialization`——整页白屏。
 * （`.vue` 的脚本没有类型检查，`tsc`/`build` 都不会报；是浏览器冒烟判据抓到的。）
 */
watch(
  sessionId,
  (id) => {
    if (wikiActive.value || !needsSessionNavigation(route.query, id)) return
    void router.replace(sessionRoute(id))
  },
  { flush: 'post' },
)

function buildPayload(question: string, mode: string, documentRefs?: DocumentRef[]): ChatPayload {
  // 指定文件 = 只看这几份文档：服务端只在文档问答路由接受 document_refs
  // （其它路由会以 DOCUMENT_SELECTION_MODE_INVALID 失败，客户端不制造这次失败）。
  if (documentRefs && documentRefs.length) {
    return { question, mode: 'rag', scope: { document_refs: documentRefs } }
  }
  switch (mode) {
    case 'retail':
      return { question, mode: 'sql', scope: { database_sources: ['demo_retail'] } }
    case 'chinook':
      return { question, mode: 'sql', scope: { database_sources: ['chinook'] } }
    case 'industrial_sql':
      return { question, mode: 'sql', scope: { database_sources: ['demo_industrial'] } }
    case 'rag':
      return { question, mode: 'rag', scope: { document_collections: ['demo_kb'] } }
    case 'industrial':
      return {
        question,
        mode: 'industrial',
        scope: { database_sources: ['demo_industrial'], document_collections: ['industrial_demo'] },
      }
    case 'auto':
    default:
      return { question, mode: 'auto' }
  }
}

/**
 * 新对话：真在服务端建一个新会话并切过去（不再是只清空本地数组），
 * 于是新会话立刻出现在侧边栏且处于选中态。运行中不建（同 setBusyGuard 的理由）。
 */
async function newChat() {
  if (running.value) return
  const previous = sessionId.value
  messages.value = []
  resetEvidence()
  // 建会话失败（接口未就绪/网络）时**不能把「空聊天」留在屏幕上**：activeId 仍是旧会话，
  // 用户的下一个问题会悄悄落进旧会话，而且第 19 轮起请求还会带上那段旧对话作为上文——
  // 用户以为在开新话题，实际接着旧话题问。所以失败要**回到原来的会话并如实说明**。
  const created = await createSession()
  if (created) {
    rerunNotice.value = ''
    if (wikiActive.value) {
      await router.push(sessionRoute(created.session_id))
    }
    return
  }
  if (previous) {
    sessionId.value = previous
    await showTranscript(previous)
  }
  rerunNotice.value = '新建会话失败：已经回到原来的会话（否则你的下一个问题会悄悄落到上一段对话里）。'
}

/**
 * 澄清补充：把「原问题 + 用户选的补充值」作为**一条新提问**发出去。
 * 范围沿用那次澄清运行的模式（同一条提问上记着 `request.mode`）；历史回放里拿不到契约，
 * 所以这条路径只会在实时澄清上出现，正常情况下一定取得到模式。
 */
async function clarify(payload: { messageId: string; question: string }): Promise<void> {
  if (running.value) return
  const question = payload.question.trim()
  if (!question) return
  const index = messages.value.findIndex((message) => message.id === payload.messageId)
  const user = index > 0 ? messages.value[index - 1] : null
  const mode = typeof user?.request?.mode === 'string' ? user.request.mode : 'auto'
  await send({ question, mode })
}

/** 历史会话里按需读取「这次运行的过程」。
 *
 *  WHY 按需：一次会话最多回放 20 轮，进来就为每轮拉一遍事件既慢也没必要。
 *  `getEvents()` 自第 1 轮起就导出着、却**没有任何地方调用**（本轮才接上）；
 *  过程一直存在服务端 `trace_events` 里，所以这不是「补数据」而是「补入口」。
 */
async function loadTrace(payload: { messageId: string; runId: string }): Promise<void> {
  const assistant = messages.value.find((message) => message.id === payload.messageId)
  if (!assistant || !canLoadTrace(assistant)) return
  assistant.traceLoading = true
  assistant.traceError = ''
  try {
    const data = await getEvents(payload.runId)
    if (!messages.value.includes(assistant)) return // 期间切走了会话：不写回
    const events = Array.isArray(data?.events) ? data.events : []
    if (!events.length) {
      assistant.traceError = traceErrorText('服务端没有返回任何过程事件')
      return
    }
    assistant.thinking = events
  } catch (e) {
    if (!messages.value.includes(assistant)) return
    assistant.traceError = traceErrorText(errorTextFrom(e, ''))
  } finally {
    assistant.traceLoading = false
  }
}

function selectNode(node: EvidenceNode | null) {
  selectedNode.value = node
}

async function send(payload: { question: string; mode: string; documentRefs?: DocumentRef[] }) {
  if (running.value || !payload.question.trim()) return
  const question = payload.question.trim()
  // 输入框那条路径由 ChatPanel 实时拦（还能给出「还能输入 N 字」），这里兜住**其它入口**：
  // 推荐问题与深链 `#/app?q=…` 都会走到这里——超限就别发，直接说清服务端上限。
  if (!withinQuestionBudget(question)) {
    rerunNotice.value = questionTooLongText(question.length)
    return
  }

  // 会话归属：没有活动会话就先建一个 —— 每个 run 都必须挂在某个会话下，
  // 否则这段问答在侧边栏里永远看不到（runs.conversation_id 为空）。
  let conversationId = sessionId.value
  if (!conversationId) {
    const created = await createSession()
    conversationId = created?.session_id ?? null
  }

  // 提问参数记在**用户消息**上：重新生成时必须用当时那套参数重跑，
  // 而不是拿当前模式选择器里的值凑一次（那会变成另一个问题）。
  messages.value.push({
    id: uid(),
    role: 'user',
    content: question,
    request: { question, mode: payload.mode, documentRefs: payload.documentRefs },
  })
  const assistant = reactive<ChatMessage>({
    id: uid(),
    role: 'assistant',
    content: '',
    status: 'running',
    thinking: [],
  })
  messages.value.push(assistant)
  stampRun(assistant)
  // 新提问：上一次「参数是兜底的」说明不再适用（放在这里而不是 runInto 里——
  // runInto 同时服务重新生成/编辑，清在那里会把它们刚设好的说明立刻抹掉）。
  rerunNotice.value = ''
  await runInto(assistant, { question, mode: payload.mode, documentRefs: payload.documentRefs },
                conversationId)
}

/** 「重新生成」：用那条回答**当时**的提问参数，在**原位**重跑一次。
 *
 *  为什么与原位同一份实现：停止、错误码、证据图、置信度这些处理必须只有一处，
 *  否则重新生成会长成第二份 handler，两处的行为必然漂移。
 *  旧回答被替换，但那次**运行**仍留在运行记录里（这里不删任何服务端数据）。 */
async function regenerate(payload: { messageId: string }): Promise<void> {
  // ⚠️ 参数是**事件负载对象**，不是裸 id：模板写 `@regenerate="regenerate"` 时，Vue 把
  // `emit('regenerate', { messageId })` 的负载整体传进来。第 9 轮这里写成了 `messageId: string`
  // 并直接当成 id 用——`regenerateSource` 永远匹配不到消息，于是「重新生成」是个**静默空操作**：
  // 静态判据只看「有没有调用」，只有真的用浏览器点一下才暴露（点完什么都不发生）。
  const messageId = payload?.messageId
  const decision = regenerateSource(messages.value, messageId, running.value)
  if (!decision.ok) return
  const assistant = messages.value.find((message) => message.id === messageId)
  if (!assistant) return
  resetAnswer(assistant)
  stampRun(assistant)
  // 参数是兜底的时候（历史会话没有记录）必须**看得见**，不能只写在按钮 title 里。
  rerunNotice.value = decision.assumed ? decision.note : ''
  await runInto(assistant, decision.request, sessionId.value)
}

/** 「编辑已发问题」：改写最后一条提问，并在**原位**用当时的参数重跑。
 *
 *  与重新生成共用 `resetAnswer` 与 `runInto`：差别只在「问题文本从哪来」。
 *  更早的提问不允许改（后面的对话依赖它）——判定与拒绝理由在 chat/regenerate.ts。 */
async function editQuestion(payload: { messageId: string; question: string }): Promise<void> {
  const question = payload.question.trim()
  const decision = editSource(messages.value, payload.messageId, running.value)
  if (!decision.ok) {
    // 同样是「不许静默」：编辑器那边也会拦一次，这里兜住任何绕过它的路径，
    // 用既有的提示通道把原因显示出来，而不是什么都不发生。
    rerunNotice.value = `这次编辑没有提交：${decision.reason}`
    return
  }
  if (!question) return
  // 编辑同样会**发出一次提问**：服务端上限对两条路径一视同仁，
  // 这里不判就等于「编辑框能绕过长度预算」（第 31 轮只补了 send 那条）。
  if (!withinQuestionBudget(question)) {
    rerunNotice.value = questionTooLongText(question.length)
    return
  }
  const index = messages.value.findIndex((message) => message.id === payload.messageId)
  const user = index >= 0 ? messages.value[index] : null
  const assistant = index >= 0 ? messages.value[index + 1] : null
  if (!user || !assistant) {
    rerunNotice.value = '这次编辑没有提交：这条提问或它的回答已经不在当前会话里（可能刚被重新加载）。'
    return
  }
  // 提问文本与它记录的参数一起改：重新生成/再次编辑时要拿到的仍是这次这一问。
  user.content = question
  // 编辑之后把参数**记在这条提问上**（这是本会话内的记录）：再次编辑/重新生成就不必再兜底。
  user.request = { ...decision.request, question, mode: decision.request.mode }
  resetAnswer(assistant)
  stampRun(assistant)
  rerunNotice.value = decision.assumed ? decision.note : ''
  await runInto(assistant, { ...decision.request, question }, sessionId.value)
}

/** 清空一条回答的全部产物（正文/思考/表格/引用/核验/停止与失败标记）。
 *  重跑前必须清，否则旧内容会与新运行的结果混在一起。 */
function resetAnswer(assistant: ChatMessage): void {
  assistant.status = 'running'
  assistant.stopped = false
  assistant.error = undefined
  assistant.content = ''
  assistant.draft = undefined
  assistant.draftTruncated = false
  assistant.thinking = []
  assistant.sqlResult = undefined
  assistant.citations = undefined
  assistant.industrialResult = undefined
  assistant.clarification = undefined
  assistant.turnsUsed = undefined
  assistant.ragElapsedMs = undefined
  assistant.traceLoading = false
  assistant.traceError = undefined
  assistant.runStatus = undefined
  assistant.confidence = undefined
  assistant.runId = undefined
}

/** 把一次提问跑进一个**已存在**的助手消息（send 与 regenerate 共用的唯一实现）。 */
async function runInto(
  assistant: ChatMessage,
  payload: { question: string; mode: string; documentRefs?: DocumentRef[] },
  conversationId: string | null,
): Promise<void> {
  const question = payload.question.trim()
  if (!question) return

  // 新一问清空上一问的证据（与 resetEvidence 同一套语义，别再抄一遍）
  resetEvidence()
  running.value = true

  // 「停止生成」的唯一手段：中断这次 HTTP 读取。它只影响本页的接收——
  // 服务端那次运行可能仍在继续（运行记录里仍会有它），所以不能把停止说成失败。
  const controller = new AbortController()
  chatController = controller

  // conversation_id 只在真有会话时才写进 body：没有会话时请求体与旧版逐字节一致
  //（后端也只在收到该键时才给 run() 传 conversation_id，见 api.py::_chat_kwargs）。
  // 多轮上文：排除「本次这一轮」（问题单独作为 question 发送，助手占位消息还没有内容），
  // 否则同一个问题会既在 question 里、又出现在上文里。
  const excludeIds = [assistant.id]
  const assistantIndex = messages.value.findIndex((message) => message.id === assistant.id)
  for (let i = (assistantIndex < 0 ? messages.value.length : assistantIndex) - 1; i >= 0; i -= 1) {
    if (messages.value[i]?.role === 'user') {
      excludeIds.push(messages.value[i].id)
      break
    }
  }
  const plan = buildHistory(messages.value, { excludeIds })
  historyNoticeText.value = historyNotice(plan)

  const body: ChatPayloadWithSession = buildPayload(question, payload.mode, payload.documentRefs)
  // 只在非空时下发：不传与传 [] 在契约上等价，少一个键也让旧请求体保持逐字节一致。
  if (plan.history.length) body.history = plan.history
  assistant.historySent = plan.history.length
  if (conversationId) body.conversation_id = conversationId

  try {
    const final = await streamChat(body, (ev) => {
      // 逐字草稿：服务端发 `answer.delta` 只更新草稿，不混进执行轨迹列表。见 chat/answerDraft.ts。
      const delta = deltaText(ev as { event_type?: string; output_summary?: { text_delta?: unknown } })
      if (delta) {
        const next = appendDraft(assistant.draft, delta)
        assistant.draft = next.text
        assistant.draftTruncated = next.truncated
      } else if (ev.event_type !== 'answer.delta') {
        assistant.thinking!.push(ev)
      }
      // run_id 在**第一个**事件里就有了：停止时也要能给出运行记录入口，
      // 否则用户主动中断后就再也找不到那次运行。
      if (!assistant.runId && ev.run_id) assistant.runId = ev.run_id
    }, { signal: controller.signal })

    assistant.runId = final.run_id
    // 终态一到，草稿作废：**正文以终态为准**（草稿可能被校验/改写）
    assistant.draft = undefined
    assistant.draftTruncated = false
    assistant.content = final.answer
    assistant.runStatus = final.status
    assistant.confidence = final.confidence_level
    assistant.error = final.error_code ?? undefined
    if (final.sql_result) assistant.sqlResult = final.sql_result
    if (final.rag_result?.citations) assistant.citations = final.rag_result.citations
    // 工业核验：摘要里的「详见核验表」指的就是这个结果，必须落到消息上才会渲染
    if (final.industrial_result) assistant.industrialResult = final.industrial_result
    // 「需要澄清」的结构化缺项只在实时响应里有；存到消息上供 ChatPanel 渲染补充入口
    assistant.clarification = clarificationFrom(final as unknown as Record<string, any>) ?? undefined
    // 服务端**实际**用了多少轮上文（与客户端「带了几条」是两件事，见 chat/answerFacts.ts）
    assistant.turnsUsed = typeof final.turns_used === 'number' ? final.turns_used : 0
    // RAG 的生成耗时（SQL 的 elapsed_ms 在 sql_result 里，已在消息上）
    const ragMs = (final.rag_result as { elapsed_ms?: number } | undefined)?.elapsed_ms
    assistant.ragElapsedMs = typeof ragMs === 'number' ? ragMs : undefined
    assistant.status = final.status === 'FAILED_WITH_EVIDENCE' ? 'error' : 'done'

    // 拉取证据图，点亮证据轨迹（失败要如实说出来，不再静默吞掉）
    await loadEvidence(final.run_id)
  } catch (e: any) {
    if (e instanceof ChatAbortedError) {
      // 用户主动停止：**不是**运行失败，不编错误码、不显示「运行失败」；
      // 保留已收到的内容（通常为空）并进入 stopped 态，由模板如实说明。
      assistant.status = 'stopped'
      assistant.stopped = true
    } else {
      assistant.status = 'error'
      // 服务端给了错误码就原样带出（消息卡片据此显示「错误码：X」）——此前这里只写 message，
      // 而 streamChat 手抄的信封解码会把整段 JSON 当消息、把码丢掉。
      assistant.error = typeof e?.errorCode === 'string' ? e.errorCode : undefined
      // 「没有开始运行」与「运行失败」是两件事：前者运行记录里不会有它（见 runNotStartedText）。
      assistant.content = runNotStartedText(e)
    }
  } finally {
    chatController = null
    running.value = false
    // 让侧边栏拿到自动命名后的标题、更新后的排序与轮数；失败也不影响对话展示
    if (conversationId) void refreshSessions()
  }
}

/** 「停止生成」：中断本页这次的流式接收；服务端那次运行可能仍在继续。 */
function stopGeneration(): void {
  chatController?.abort()
}

/**
 * 画布尺寸现在是兜底值：ConstellationGraph 以容器实测宽度为准重算画布，
 * 这里只给出首帧容器宽度未知时的期望尺寸。旧版为 490px 侧栏调过的小画布
 * （300×272 / radiusScale 0.46）连同那个 prop 一起不再需要。
 */
const GRAPH_W = 900
const GRAPH_H = 600

const healthText = computed(() =>
  healthState.value === 'ok' ? '服务在线' : healthState.value === 'down' ? '服务离线' : '检测中',
)

let uidSeq = 0
const uid = () => `m-${Date.now()}-${uidSeq++}`

onMounted(async () => {
  window.addEventListener('keydown', onMainKeydown)
  // 服务健康 + 模型配置 + 读回上次连通性检测（三件事各自独立）
  void bootstrapModelAccess()

  // 会话深链：#/app?session=<sess-id>（运行记录里的「会话 xxx」、收藏、外部跳转都用它）。
  // 必须在 bootstrapSessions() 之前写 activeId —— 那个函数只在 activeId 为空时才读
  // localStorage，所以「先写」就等于让深链**优先于**上次记住的会话。
  // 刻意**不落盘**：深链是一次性导航，刷新后应当回到用户自己的上次会话，而不是被这个
  // 参数永久劫持（下面 replace 清掉参数，同一道理）。
  const deepLink = typeof route.query.session === 'string' ? route.query.session : ''
  if (SESSION_ID_RE.test(deepLink)) sessionId.value = deepLink

  // 先把会话状态就位（含 localStorage 里记住的活动会话）再处理深链提问，
  // 这样 ?q= 那一次运行会挂进已有会话，而不是又新建一个。
  await bootstrapSessions()
  if (consumePendingNewChat()) {
    await newChat()
    return
  }
  if (wikiActive.value) return

  // #/app?panel=history：落地页的「历史对话」按钮。展开历史区并把焦点放进搜索框
  //（revealHistory 只发信号，DOM 聚焦在 SideNav 里做）。
  let consumedQuery = false
  if (route.query.panel === 'history') {
    revealHistory()
    consumedQuery = true
  }

  // 深链提问：#/app?q=…&mode=retail —— 与旧版控制台的 hash 深链同一套用法
  const q = route.query.q
  const m = route.query.mode
  if (typeof q === 'string' && q.trim()) {
    consumedQuery = true
    const wanted = typeof m === 'string' ? m : 'auto'
    // 让**控件**也显示这次实际用的范围（否则界面写「自动判断」而那次提问按别的范围问的）。
    deepLinkMode.value = wanted
    await send({ question: q, mode: wanted })
  }
  if (!wikiActive.value && (deepLink || consumedQuery)) {
    // 只清**命令**参数（q / mode / panel）：否则刷新会重放那次提问。
    // `session` 是**状态**，保留在地址里——刷新回到同一段对话，复制地址即可分享。
    await router.replace({ path: '/app', query: stateQuery(sessionId.value) })
  }
})
</script>

<template>
  <div class="mainpage">
    <SideNav @new-chat="newChat" />

    <AsyncPaneFallback
      v-if="wikiActive && wikiPaneError"
      kind="error"
      label="知识库"
      :detail="wikiPaneError"
      back-to="/app"
    />
    <WikiPage v-else-if="wikiActive" @ask-about="onWikiAskAbout" />
    <div v-show="!wikiActive" ref="centerEl" class="center">
      <!-- 顶栏：左侧标题，中间「对话 / 证据轨迹 + 宽屏并排分屏」切换，右侧服务状态与入口 -->
      <header class="topbar">
        <div class="tb-left">
          <span class="tb-title">问数与问答</span>
          <span class="tb-note">自然语言 → SQL / 检索 → 验证 → 带证据的答案</span>
        </div>

        <div class="tb-center">
          <div class="viewtabs" role="tablist" aria-label="主视图切换">
            <button
              class="viewtab"
              type="button"
              role="tab"
              data-testid="tab-chat"
              :aria-selected="activeView === 'chat' && !splitActive"
              :class="{ 'is-active': activeView === 'chat' && !splitActive }"
              @click="activeView = 'chat'; splitOpen = false"
              @keydown="onViewTabKeydown"
            >
              <AppIcon name="chat" :size="15" />
              <span>对话</span>
            </button>
            <button
              class="viewtab"
              type="button"
              role="tab"
              data-testid="tab-graph"
              :aria-selected="activeView === 'graph'"
              :class="{ 'is-active': activeView === 'graph' }"
              @click="activeView = 'graph'"
              @keydown="onViewTabKeydown"
            >
              <AppIcon name="graph" :size="15" />
              <span>证据轨迹</span>
              <span v-if="graph.nodes.length" class="tab-count tabular-mono">{{ graph.nodes.length }}</span>
              <span v-if="evidenceHint && activeView !== 'graph' && !splitActive" class="tab-dot" aria-label="有新证据"></span>
            </button>
          </div>

          <button
            class="split-toggle"
            type="button"
            data-testid="toggle-split"
            :class="{ 'is-active': splitActive }"
            :aria-pressed="splitActive"
            title="宽屏并排：左侧看对话，右侧实时对照证据星链"
            @click="toggleSplitStage"
          >
            <AppIcon name="split" :size="15" />
            <span>{{ splitActive ? '收起分屏' : '并排证据' }}</span>
          </button>
        </div>

        <div class="tb-right">
          <!-- 服务状态可点：重新检测（离线时不必刷新整页）。只谈服务，
               密钥是否配了/模型是否应答是另外两个事实，不在这里冒充。 -->
          <button
            class="pill is-action"
            type="button"
            :class="healthState"
            data-testid="service-recheck"
            :title="serviceHint"
            :aria-label="serviceHint"
            :disabled="healthState === 'checking'"
            @click="recheckService"
          >
            <span class="dot"></span>{{ healthText }}
          </button>
          <button class="ghost-btn" type="button" @click="router.push('/')">了解原理</button>
        </div>
      </header>

      <!-- 模型未配置：在提问之前就说，别让用户先失败一次 -->
      <p
        v-if="activeView === 'chat' && modelNoticeState.show"
        class="model-notice"
        :class="`is-${modelNoticeState.tone}`"
        data-testid="chat-model-notice"
      >
        <span class="mn-text">{{ modelNoticeState.text }}</span>
        <RouterLink class="mn-link" :to="modelNoticeState.to" data-testid="chat-model-notice-link">
          {{ modelNoticeState.linkText }}
        </RouterLink>
      </p>

      <div class="workbench-stage" :class="{ 'is-split': splitActive }">
        <!-- 对话视图：不用 v-if 卸载（卸载会丢正在流式写入的消息），只切显示。
             v-show 不够用 —— .view 上的 display:flex 会盖掉 v-show 的 inline display:none，
             两个视图会同时留在布局里（实测截图里对话被挤到证据图下面），所以显式加 .is-hidden。 -->
        <section
          class="view view-chat"
          :class="{ 'is-hidden': activeView !== 'chat' }"
          data-testid="view-chat"
        >
          <ChatPanel
            ref="chatPanelRef"
            :messages="messages"
            :running="running"
            :session-key="sessionId || ''"
            :history-notice="historyNoticeText"
            :rerun-notice="rerunNotice"
            :requested-mode="deepLinkMode"
            :evidence-run-id="evidenceRunId"
            :evidence-node-count="graph.nodes.length"
            :split-active="splitActive"
            @send="send"
            @stop="stopGeneration"
            @regenerate="regenerate"
            @load-trace="loadTrace"
            @clarify="clarify"
            @edit="editQuestion"
            @open-evidence="openEvidencePanel"
            @hover-citation="hoverCitation"
            @inspect-citation="inspectCitation"
          />
        </section>

        <!-- 证据轨迹视图：独立全屏或宽屏右侧检视台共用同一组件实例 -->
        <section
          class="view view-graph"
          :class="{ 'is-hidden': activeView !== 'graph' && !splitActive, 'is-pane': splitActive }"
          data-testid="view-graph"
        >
          <div class="graph-head">
            <div class="gh-titles">
              <span class="eyebrow tabular-mono">Evidence Graph</span>
              <h2>推理星链</h2>
            </div>
            <span class="count tabular-mono">{{ graph.nodes.length }} 节点</span>
            <span class="gh-note">点任意卡片看它的 SQL、检索片段、原始数据或推导关系</span>
            <div v-if="splitActive" class="gh-pane-actions">
              <button
                class="pane-btn"
                type="button"
                title="切换到全屏证据轨迹视图"
                @click="activeView = 'graph'"
              >全屏</button>
              <button
                class="pane-btn is-icon"
                type="button"
                aria-label="收起证据分屏"
                title="收起证据分屏"
                @click="splitOpen = false"
              >
                <AppIcon name="close" :size="15" />
              </button>
            </div>
          </div>

          <div class="graph-body" :class="{ 'has-detail': !!selectedNode, 'is-stacked': splitActive }">
            <div class="graph-wrap">
              <ConstellationGraph
                :nodes="graph.nodes"
                :edges="graph.edges"
                :width="GRAPH_W"
                :height="GRAPH_H"
                :selected-id="selectedNode?.evidence_id ?? null"
                :highlight-ids="highlightedNodeIds"
                @select="selectNode"
              />
              <div v-if="running" class="overlay">
                <span class="pulse-dot"></span> 正在生成证据…
              </div>
              <!-- 证据区自己的状态：加载中 / 确实没有证据 / 没读出来（后者给重试）。
                   三种说法必须分开，「没读出来」不许显示成「没有证据」。 -->
              <div
                v-if="!running && evidenceNoticeState.tone !== 'none'"
                class="ev-notice"
                :class="`is-${evidenceNoticeState.tone}`"
                data-testid="graph-evidence-notice"
              >
                <span class="ev-text">{{ evidenceNoticeState.text }}</span>
                <button
                  v-if="evidenceNoticeState.canRetry"
                  class="ev-retry"
                  type="button"
                  data-testid="graph-evidence-retry"
                  @click="reloadEvidence"
                >重试</button>
              </div>
              <div v-else-if="graph.nodes.length === 0" class="overlay static">
                <p>提问后，这里会点亮一张证据星图：SQL、检索片段、原始数据与答案主张。点任意卡片看细节。</p>
              </div>
            </div>

            <aside class="detail-col">
              <div class="detail-head">
                <span class="dh-title tabular-mono">节点详情</span>
                <button v-if="selectedNode" class="dh-clear" type="button" @click="selectNode(null)">收起</button>
              </div>
              <div class="detail">
                <NodeDetail :node="selectedNode" />
              </div>
            </aside>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.mainpage {
  display: flex;
  height: 100vh;
  width: 100vw;
  overflow: hidden;
  background: var(--color-void);
}

/* ── 主区：顶栏 + 视图（对话 / 证据轨迹 二选一，占满整宽） ── */
.center {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  height: 100%;
  /* 侧栏收缩会改变主区宽度：主区的重排按内容宽度判断，不跟整屏走。 */
  container: workbench / inline-size;
}
/* 模型未配置提示：顶栏下方一条，只在确实缺密钥（或读不到配置）时出现。
   两条语气分开：warn=确实没配（照做就好）；unknown=读不到配置（无法确认，不猜「没配」）。 */
.model-notice {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 10px;
  margin: 10px var(--page-pad-x) 0;
  padding: 9px 14px;
  border-radius: 10px;
  font-size: 13.5px;
  line-height: 1.6;
  border: 1px solid;
}
.model-notice.is-warn {
  border-color: rgba(180, 83, 9, 0.35);
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.model-notice.is-unknown {
  border-color: var(--color-line);
  background: var(--color-surface-subtle);
  color: var(--color-muted);
}
.mn-link {
  color: inherit;
  font-weight: 600;
  text-decoration: underline;
}
.topbar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 16px;
  min-height: var(--topbar-h);
  padding: 0 var(--page-pad-x);
  background: rgba(255, 255, 255, 0.92);
  border-bottom: 1px solid var(--color-line);
}
.tb-left {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 1px;
  min-width: 0;
  flex: 1;
}
.tb-title {
  font-size: 16px;
  font-weight: 600;
  letter-spacing: -0.01em;
  color: var(--color-text);
  white-space: nowrap;
}
.tb-note {
  max-width: 100%;
  font-size: 13.5px;
  color: var(--color-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tb-center {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.tb-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
/* 后端健康度胶囊：判据色在里面的圆点上（绿/红/橙），胶囊本身保持纸面抬升白底描边 */
.pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 13.5px;
  color: var(--color-body);
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  border-radius: 999px;
  padding: 6px 12px;
  white-space: nowrap;
  box-shadow: var(--shadow-xs);
  transition: border-color 0.15s, color 0.15s;
}
.pill .dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #a8a29e;
}
.pill.is-action {
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.pill.is-action:hover:not(:disabled) {
  border-color: var(--color-line-strong);
  color: var(--color-text);
}
.pill.is-action:disabled {
  cursor: default;
  opacity: 0.75;
}
.pill.ok .dot {
  background: var(--color-ok);
}
.pill.down .dot {
  background: var(--color-danger);
}
.pill.checking .dot {
  background: var(--color-warn);
  animation: pill-breathe 1.6s ease-in-out infinite;
}
@keyframes pill-breathe {
  0%, 100% { opacity: 0.45; }
  50% { opacity: 1; }
}
/* 「了解原理」次级入口：克制纸面描边胶囊，把高对比钴蓝留给真正的主动作 */
.ghost-btn {
  border: 1px solid var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-text);
  border-radius: 999px;
  padding: 6px 14px;
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  box-shadow: var(--shadow-xs);
  transition: background 0.15s, border-color 0.15s, color 0.15s;
}
.ghost-btn:hover {
  background: var(--color-surface-subtle);
  border-color: var(--color-text);
}

/* ── 视图切换 + 宽屏并排开关 ── */
.viewtabs {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 3px;
  border: 1px solid var(--color-line);
  border-radius: 999px;
  background: var(--color-ink);
}
.viewtab {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: none;
  background: transparent;
  color: var(--color-body);
  font-family: inherit;
  font-size: 13.5px;
  line-height: 1;
  padding: 7px 14px;
  border-radius: 999px;
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.15s, color 0.15s, box-shadow 0.15s;
}
.viewtab:hover {
  color: var(--color-text);
}
.viewtab.is-active {
  background: var(--color-panel);
  color: var(--color-text);
  font-weight: 600;
  box-shadow: var(--shadow-xs);
}
.tab-count {
  font-size: 12px;
  font-weight: 600;
  color: var(--color-accent);
  background: var(--color-accent-soft);
  border-radius: 999px;
  padding: 2px 7px;
}
.tab-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--color-accent);
}
.split-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 13px;
  border: 1px solid var(--color-line);
  border-radius: 999px;
  background: var(--color-panel);
  color: var(--color-body);
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1;
  cursor: pointer;
  white-space: nowrap;
  box-shadow: var(--shadow-xs);
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.split-toggle:hover {
  border-color: var(--color-line-strong);
  color: var(--color-text);
}
.split-toggle.is-active {
  border-color: var(--color-accent);
  background: var(--color-accent-soft);
  color: var(--color-accent);
  font-weight: 600;
}

/* ── 主舞台：单视图全宽 / 宽屏动态分屏（对话 + 右侧证据检视台） ── */
.workbench-stage {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.workbench-stage.is-split {
  display: grid;
  grid-template-columns: minmax(500px, 1.08fr) minmax(420px, 0.92fr);
}
.workbench-stage.is-split .view-graph {
  border-left: 1px solid var(--color-line);
  background: var(--color-surface-subtle);
}

.view {
  flex: 1;
  min-height: 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
/* 非活动视图彻底移出布局（组件实例仍在，状态不丢）。
   !important 是刻意的：这一条必须压过 .view 的 display:flex，不能有歧义。 */
.view.is-hidden {
  display: none !important;
}

/* ── 证据轨迹视图 ── */
.ev-notice {
  position: absolute;
  left: 16px;
  right: 16px;
  bottom: 16px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 10px;
  padding: 9px 14px;
  border-radius: 10px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  box-shadow: var(--shadow-card);
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--color-muted);
}
.ev-notice.is-error {
  border-color: rgba(180, 83, 9, 0.35);
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.ev-retry {
  font: inherit;
  font-size: 13.5px;
  padding: 2px 11px;
  border-radius: 999px;
  border: 1px solid currentColor;
  background: transparent;
  color: inherit;
  cursor: pointer;
}
.graph-head {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px var(--page-pad-x) 10px;
  background: var(--color-panel);
  border-bottom: 1px solid var(--color-line);
}
.view-graph.is-pane .graph-head {
  padding: 10px 16px;
}
.gh-titles {
  min-width: 0;
  display: flex;
  align-items: baseline;
  gap: 8px;
}
/* 英文大写小标签（eyebrow）不是标题：保留小字号与字间距、保持灰字。 */
.eyebrow {
  font-size: 11.5px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--color-muted);
}
.graph-head h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-text);
  white-space: nowrap;
}
.count {
  font-size: 13px;
  color: var(--color-body);
  border: 1px solid var(--color-line);
  background: var(--color-surface-subtle);
  border-radius: 999px;
  padding: 2px 9px;
  white-space: nowrap;
}
.gh-note {
  flex: 1;
  min-width: 0;
  font-size: 13.5px;
  color: var(--color-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.view-graph.is-pane .gh-note {
  display: none;
}
.gh-pane-actions {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}
.pane-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  color: var(--color-body);
  border-radius: 8px;
  padding: 4px 10px;
  font-family: inherit;
  font-size: 13.5px;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.pane-btn.is-icon {
  width: 28px;
  height: 28px;
  padding: 0;
}
.pane-btn:hover {
  border-color: var(--color-line-strong);
  color: var(--color-text);
  background: var(--color-surface-subtle);
}

/* 证据轨迹正文：全屏时宽屏「图 + 详情」两列；分屏侧栏内改为上下排，保证星链卡片不挤扁 */
.graph-body {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  overflow: hidden;
}
.graph-body.has-detail {
  grid-template-columns: minmax(0, 1fr) 376px;
}
.graph-body.is-stacked.has-detail {
  grid-template-columns: minmax(0, 1fr);
  grid-template-rows: minmax(0, 1fr) minmax(200px, 44%);
}
.graph-body.is-stacked .detail-col {
  border-left: none;
  border-top: 1px solid var(--color-line);
}
@container workbench (max-width: 1180px) {
  .split-toggle {
    display: none;
  }
  .workbench-stage.is-split {
    display: flex;
    flex-direction: column;
  }
  .workbench-stage.is-split .view-graph {
    display: none !important;
  }
  .graph-body.has-detail {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: minmax(0, 1fr) minmax(200px, 42%);
  }
  .detail-col {
    border-left: none;
    border-top: 1px solid var(--color-line);
  }
}
.graph-wrap {
  position: relative;
  min-width: 0;
  min-height: 0;
  padding: 16px var(--page-pad-x) 20px;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.view-graph.is-pane .graph-wrap {
  padding: 12px 14px 14px;
}
.overlay {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  color: var(--color-accent);
  font-size: 14.5px;
  pointer-events: none;
}
.overlay.static p {
  max-width: 340px;
  text-align: center;
  color: var(--color-body);
  line-height: 1.7;
  margin: 0;
  padding: 16px 20px;
  border-radius: 12px;
  border: 1px dashed var(--color-line-strong);
  background: rgba(255, 255, 255, 0.88);
  font-size: 14px;
}
.pulse-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--color-accent);
  animation: pulse 1.2s ease-in-out infinite;
}
@keyframes pulse {
  0%, 100% { opacity: 0.3; transform: scale(0.8); }
  50% { opacity: 1; transform: scale(1.1); }
}
.detail-col {
  display: none;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
  border-left: 1px solid var(--color-line);
  background: var(--color-panel);
}
.graph-body.has-detail .detail-col {
  display: flex;
}
.detail-head {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 16px 10px;
  border-bottom: 1px solid var(--color-line);
}
.dh-title {
  flex: 1;
  font-size: 12.5px;
  font-weight: 600;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--color-muted);
}
.dh-clear {
  border: 1px solid var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-body);
  border-radius: 999px;
  padding: 4px 12px;
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s;
}
.dh-clear:hover {
  border-color: var(--color-text);
  color: var(--color-text);
}
.detail {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 12px 16px 16px;
}

/* ── 主区变窄（≤1100px 内容宽）：顶栏说明收起、画布留白收窄 ──
   没有抽屉、没有遮罩、没有浮动按钮：切换式在两个视图之间切，
   本身就适配窄屏，不需要第二套入口。
   （证据轨迹在图 + 详情两列的断点在上面的 1180px 处。） */
@container workbench (max-width: 1100px) {
  .topbar {
    padding: 10px 16px;
    min-height: 48px;
  }
  .tb-note {
    display: none;
  }
  .model-notice {
    margin: 8px 16px 0;
  }
  .gh-note {
    display: none;
  }
  .graph-wrap {
    padding: 12px;
  }
}
</style>
