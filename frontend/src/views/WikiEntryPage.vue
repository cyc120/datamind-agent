<script setup lang="ts">
import { useWikiRequests } from '../components/wiki/wikiRequests'
/** 工作台内的词条阅读区。条目、版本及返回地址由 Wiki 工作区统一管理。 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { renderMarkdown } from '../components/wiki/markdown'
import AppIcon from '../components/ui/AppIcon.vue'
import WikiIcon from '../components/wiki/WikiIcon.vue'
import WikiRelationMap from '../components/wiki/WikiRelationMap.vue'
import WikiReviewPublishPanel from '../components/wiki/WikiReviewPublishPanel.vue'
import WikiRevisionDiff from '../components/wiki/WikiRevisionDiff.vue'
import WikiRevisionEditor from '../components/wiki/WikiRevisionEditor.vue'
import WikiSourceCard from '../components/wiki/WikiSourceCard.vue'
import { citationPreviewExcerpt, resolveMarkerCitation, type ResolvedWikiCitation } from '../components/wiki/wikiCitationMarker'
import { buildWikiFollowUpPrompt, wikiFollowUpLabel } from '../components/wiki/wikiFollowUp'
import { entryTypeTone, markFor, nodeIcon } from '../components/wiki/wikiStatus'
import { me, wikiEntryExportUrl, wikiEntryGraph, wikiEntryProvenance } from '../api/client'
import type {
  WikiAssertion,
  WikiConfirmIdentityResult,
  WikiCreateRevisionResult,
  WikiEntry,
  WikiEntryDetailData,
  WikiEvidenceRef,
  WikiGraphData,
  WikiGraphRelation,
  WikiProvenanceData,
  WikiPublishRevisionResult,
  WikiReviewEvent,
  WikiRevision,
  WikiRevisionSummary,
  WikiRunSummary,
  WikiSubmitReviewResult,
  WikiTraceEventSummary,
} from '../api/types'

const group = useWikiRequests()

const props = defineProps<{
  id: string
  fixedRevision: string
  graphHref: string
  embedded?: boolean
}>()
const emit = defineEmits<{
  back: []
  read: [id: string, revision?: string]
  version: [revision: string]
  mutated: []
  'ask-about': [prompt: string]
  'title-loaded': [payload: { id: string; title: string }]
}>()

import { readWiki, type WikiError } from '../components/wiki/readWiki'

/* ── 2) 错误与原因码的**中文解释表** ───────────────────────────────────────
   覆盖面按契约 §8.1 的七类失败场景逐条对齐（加载失败 / 无权限 / 无证据 / 引用失效 /
   定位不可用 / 整理失败 / 版本冲突），另加本页会遇到的几个 404 与框架错误。
   `retry` 只标"重试有意义"的（读失败可重试）；角色门与版本冲突**不**建议盲目重试。 */

interface ErrorCopy {
  title: string
  note: string
  retry?: boolean
}

const ERROR_TEXT: Record<string, ErrorCopy> = {
  WIKI_ENTRY_NOT_FOUND: {
    title: '词条不存在，或当前身份无权读取它（WIKI_ENTRY_NOT_FOUND）',
    note: '服务端对"不存在"与"无权限读草稿 / 属于别人"返回完全相同的 404（存在性隐藏），所以这里不猜测是哪一种。',
  },
  WIKI_REVISION_NOT_FOUND: {
    title: '该版本不存在，或不属于这个词条（WIKI_REVISION_NOT_FOUND）',
    note: '地址栏里的 revision 可能来自另一个词条。可以改用「当前发布头」再读一次。',
  },
  WIKI_SPACE_NOT_FOUND: {
    title: '空间不存在，或不属于当前身份（WIKI_SPACE_NOT_FOUND）',
    note: '空间 id 来自服务端自举，界面上没有让人手填的入口。',
  },
  WIKI_PERMISSION_DENIED: {
    title: '无权限（WIKI_PERMISSION_DENIED · 403）',
    note: '角色门未通过。重试不会改变结果 —— 需要管理员授予相应角色。',
  },
  WIKI_SOURCE_FORBIDDEN: {
    title: '来源不可访问（WIKI_SOURCE_FORBIDDEN · 403）',
    note: '角色门通过了，但其中某个来源不在本次授权范围内。',
  },
  WIKI_RUN_FORBIDDEN: {
    title: '运行不可访问（WIKI_RUN_FORBIDDEN · 403）',
    note: '目标运行不属于当前身份。',
  },
  WIKI_NO_EVIDENCE: {
    title: '没有可展示的证据（WIKI_NO_EVIDENCE · 409）',
    note: '这是"确实没有"：目标运行没有可投影的证据。它与"读取失败"是两件事，所以这里说的是没有，而不是加载不出来。',
  },
  WIKI_REFERENCE_INVALID: {
    title: '引用失效（WIKI_REFERENCE_INVALID · 422）',
    note: '被引用的证据引用不存在或已被授权过滤。界面不把它当作"没有引用"，也不替它找一个近似的来源。',
  },
  WIKI_LOCATOR_UNAVAILABLE: {
    title: '定位不可用（WIKI_LOCATOR_UNAVAILABLE · 422）',
    note: '定位记录存在但不可解析（bbox 缺失 / 页号越界 / 记录已删）。摘要仍然展示，只是不给一个猜出来的页码。',
  },
  WIKI_BUILD_FAILED: {
    title: '整理失败（WIKI_BUILD_FAILED · 409）',
    note: '整理任务的失败详情在任务对象里（error_code / error_detail），问答本身不受影响。',
  },
  WIKI_VERSION_CONFLICT: {
    title: '版本冲突（WIKI_VERSION_CONFLICT · 409）',
    note: '地址栏里的版本与服务端的基线 / 正文摘要不一致。请重新拉取最新版本后再试（不是重试同一个请求）。',
  },
  WIKI_REVIEW_REQUIRED: {
    title: '缺少复核记录（WIKI_REVIEW_REQUIRED · 409）',
    note: '目标版本至少需要一条追加式复核记录才能发布。',
  },
  WIKI_ENTRY_IDENTITY_PENDING: {
    title: '词条实体键待确认（WIKI_ENTRY_IDENTITY_PENDING · 409）',
    note: '业务键为 pending 时允许编辑和复核草稿，但需先人工确认或关联已批准别名后才可发布。',
  },
  WIKI_VERIFICATION_SCOPE_REQUIRED: {
    title: '核验依据不完整（WIKI_VERIFICATION_SCOPE_REQUIRED · 422）',
    note: '标注主张为「已核验」时必须同时提供核验范围、方法、覆盖范围与规则版本。',
  },
  WIKI_EXPORT_TOO_LARGE: {
    title: '导出超过 300 条证据引用（WIKI_EXPORT_TOO_LARGE · 422）',
    note: '导出不做"截断后声称完整"，所以直接拒绝：请按版本或范围缩小。',
  },
  WIKI_REVISION_TOO_LARGE: {
    title: '版本内容超上限（WIKI_REVISION_TOO_LARGE · 422）',
    note: '正文 / 主张 / 关系其中一项超上限，需要拆分。',
  },
  WIKI_LOAD_FAILED: {
    title: '加载失败（WIKI_LOAD_FAILED · 502）',
    note: '读取失败与"没有数据"是两件事：这里不显示空态文案。可以重试。',
    retry: true,
  },
  LOGIN_REQUIRED: {
    title: '未登录（LOGIN_REQUIRED · 401）',
    note: '/v1/wiki/* 不进匿名白名单，读取也需要身份。',
  },
  SESSION_INVALID: {
    title: '会话已失效（SESSION_INVALID · 401）',
    note: '需要重新登录后再访问。',
  },
  VALIDATION_ERROR: {
    title: '请求参数不合法（框架 422）',
    note: '这是 FastAPI 的请求校验结果，没有 WIKI_* 错误码。',
  },
}

function errorCopy(code: string): ErrorCopy {
  if (ERROR_TEXT[code]) return ERROR_TEXT[code]
  if (/^HTTP_5\d\d$/.test(code)) {
    return { title: `服务端错误（${code}）`, note: '这不是"没有数据"，是这次读取失败了。可以重试。', retry: true }
  }
  return {
    title: `读取失败（${code}）`,
    note: '服务端返回了未在契约 §8 里列出的错误码：原值保留，不翻译成更好听的说法。',
    retry: true,
  }
}

/** 提示键（`warnings`）的中文说明；未知原因码原样显示，不猜。 */
const WARNING_TEXT: Record<string, string> = {
  AUTHORIZATION_FILTERED:
    '部分对象因权限被过滤：本次考虑的对象数与实际可见数不一致。"看不到"不等于"不存在"。',
  CURSOR_RESET_ON_FILTER_CHANGE: '筛选或版本变化，服务端已忽略旧游标并重新返回第一批。',
  WIKI_GRAPH_LIMIT_REACHED: '已达到显示上限（100 节点 / 300 关系），请缩小范围。',
  WIKI_LOAD_FAILED: '轨迹部分读取失败（服务端给出 WIKI_LOAD_FAILED）——不显示为"无事件"。',
  WIKI_TRACE_EVENTS_UNAVAILABLE: '轨迹事件本轮不可用：这是读取失败，不是"确实没有事件"。',
  WIKI_NO_REVISION_FOR_PROVENANCE: '该词条还没有任何版本，所以没有可展开的来源（这是"确实没有"）。',
}

/* ── 3) 状态位的文字化（冲突与核验状态**不得只靠颜色**）────────────────── */

const STATUS_LABEL: Record<string, string> = {
  // 发布流程状态
  draft: '草稿',
  in_review: '待复核',
  published: '已发布',
  archived: '已归档',
  // 主张核验状态
  unverified: '未核验',
  verified: '已核验',
  insufficient: '证据不足',
  conflicted: '存在冲突',
  // 来源有效性
  current: '有效（current）',
  stale: '已过期（stale）',
  unavailable: '不可用（unavailable）',
  // 业务键的人工确认（`pending` 不等于"已确认"）
  pending: '待人工确认（pending）',
  confirmed: '已人工确认（confirmed）',
}

/** 四类词条（`WIKI_DOMAIN.md` §2）。与"状态"共用一张表会把类型显示成"未在词表中"，所以分开。 */
const ENTRY_TYPE_LABEL: Record<string, string> = {
  business_entity: '业务实体',
  metric: '指标',
  norm: '规范',
  conclusion: '分析结论',
}

/* 类型：只显示中文。原来会在后面补一个英文原值（分析结论（conclusion）），
   但另外两行（词条 ID、分类）都没有英文，三行放一起格式不统一，所以去掉。
   未收录的取值仍然原样露出并注明，不猜。 */
function entryTypeText(value: unknown): string {
  if (value == null || value === '') return '（字段缺失）'
  const key = String(value)
  return ENTRY_TYPE_LABEL[key] ? ENTRY_TYPE_LABEL[key] : `${key}（未在词表中：原值保留）`
}

function statusLabel(value: unknown, fallback = '（字段缺失）'): string {
  if (value == null || value === '') return fallback
  const key = String(value)
  return STATUS_LABEL[key] ? `${STATUS_LABEL[key]}` : `${key}（未在词表中：原值保留）`
}

function text(value: unknown, fallback = '（字段缺失，不猜测）'): string {
  if (value == null || value === '') return fallback
  return String(value)
}

/** 后端给的是带时区的 ISO 串，交给浏览器按本机时区渲染（与 RunsPage.whenText 同形）。 */
function whenText(iso?: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function shortHash(value?: string | null): string {
  if (!value) return ''
  const bare = String(value).replace(/^sha256:/, '')
  return bare.length > 16 ? `${bare.slice(0, 16)}…` : bare
}

function countKeys(value: unknown): number {
  return value && typeof value === 'object' ? Object.keys(value as object).length : 0
}

function prettyJson(value: unknown): string {
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

/* ── 4) 路由参数与版本 ───────────────────────────────────────────────────── */

const entryId = computed(() => props.id)
const requestedRevisionId = computed(() => props.fixedRevision)


/* ── 5) 数据 ─────────────────────────────────────────────────────────────── */

interface RevisionListData {
  entry_id?: string
  revisions?: WikiRevisionSummary[]
  limit?: number
  has_more?: boolean
  next_cursor?: string | null
  truncated?: boolean
}

const detail = ref<WikiEntryDetailData | null>(null)
const revisions = ref<WikiRevisionSummary[]>([])
const revisionPaging = ref<{ has_more: boolean; truncated: boolean } | null>(null)
const provenance = ref<WikiProvenanceData | null>(null)
const provenanceMeta = ref<{ warnings: string[]; truncated: boolean; hasMore: boolean } | null>(null)
const neighborhood = ref<WikiGraphData | null>(null)

const loading = ref(false)
const pageError = ref<{ code: string; message: string } | null>(null)
const partErrors = ref<{ revisions: WikiError | null; provenance: WikiError | null; neighborhood: WikiError | null }>({
  revisions: null,
  provenance: null,
  neighborhood: null,
})
/** 引用 [n] → 证据锚点的定位反馈（"定位不可用"必须说出来，不能默默什么都不发生） */
const locateNotice = ref('')
const highlightedEvidenceId = ref('')
const evidenceExpanded = ref(false)
const INITIAL_EVIDENCE_VISIBLE = 6
const bodyContainer = ref<HTMLElement | null>(null)
const bodyScrollEl = ref<HTMLElement | null>(null)
const activeSection = ref('body-card')
const activeTab = ref<'article' | 'relations'>('article')
let sectionObserver: IntersectionObserver | null = null
const showDiff = ref(false)
const editing = ref(false)
const revalidationNotice = ref('')
const userRoles = ref<string[]>([])
const canEditRole = computed(() =>
  userRoles.value.includes('admin') || userRoles.value.includes('reviewer'),
)
const hoveredCitation = ref<{
  resolved: ResolvedWikiCitation
  excerpt: string
  x: number
  y: number
} | null>(null)
let highlightTimer: number | null = null

let loadToken = 0

const entry = computed<WikiEntry | null>(() => detail.value?.entry ?? null)
const revision = computed<WikiRevision | null>(() => detail.value?.revision ?? null)
/* 正文：`body_markdown` 是**服务端模板生成的 Markdown**，不是 HTML。
   以前这里直接把它塞进 <pre>，于是 `#` / `>` / 反引号 / 表格的 `|---|` 全裸着，
   还带着等宽字体——看着像代码而不是文档。现在交给 `components/wiki/markdown.ts`
   渲染：那个模块先把源文本**全部转义**再补标签，所以 `v-html` 拿到的是本仓库自己
   写出来的标签（为什么不用 marked 见该文件头部的 WHY）。 */
const bodyHtml = computed(() => renderMarkdown(revision.value?.body_markdown))
const headRevisionId = computed(() => entry.value?.head_revision_id ?? '')
/** 读的是不是历史版本：只看"请求的版本 vs 词条头"，**不**把当前状态贴到历史版本上（§5.5）。
 *  词条还没有发布头时（`head_revision_id` 为空）不能叫"历史版本" —— 那时只是"指定版本"，否则
 *  一个刚生成的草稿会被界面说成历史。 */
const readingHistory = computed(
  () =>
    !!requestedRevisionId.value &&
    !!headRevisionId.value &&
    requestedRevisionId.value !== headRevisionId.value,
)
/* 曾经有一个 readingPinnedRevision（"指定了版本但还没有发布头"）专门驱动「指定版本」标签。
   那个标签按用户要求已移除，这个 computed 随之没有使用者，一并删掉，避免留死代码。 */

async function load(): Promise<void> {
  const token = ++loadToken
  const id = entryId.value
  const rev = requestedRevisionId.value
  loading.value = true
  pageError.value = null
  partErrors.value = { revisions: null, provenance: null, neighborhood: null }
  provenanceMeta.value = null
  locateNotice.value = ''
  evidenceExpanded.value = false
  hoveredCitation.value = null
  showDiff.value = false
  editing.value = false

  if (!id) {
    pageError.value = { code: 'WIKI_ENTRY_NOT_FOUND', message: '地址里没有词条 id。' }
    loading.value = false
    return
  }

  const detailPath =
    `/v1/wiki/entries/${encodeURIComponent(id)}` +
    (rev ? `?revision_id=${encodeURIComponent(rev)}` : '')

  // 四个请求各自独立：正文（必需）之外的三个失败**不影响**正文渲染，
  // 但它们各自必须显式报错 —— 把"读不到证据"显示成"没有证据"就是伪造结论。
  const detailRead = readWiki<WikiEntryDetailData>(detailPath, group)
  const [detailResult, revisionsResult, provenanceResult, neighborhoodResult] = await Promise.allSettled([
    detailRead,
    readWiki<RevisionListData>(`/v1/wiki/entries/${encodeURIComponent(id)}/revisions?limit=50`, group),
    detailRead.then(result => result.data.revision ? wikiEntryProvenance(id, { revision_id: result.data.revision.revision_id, limit: 200 }, group) : null),
    wikiEntryGraph(id, { depth: 1, limit: 50 }, group),
  ])

  if (token !== loadToken) return // 期间又导航了：丢弃这次结果

  if (detailResult.status === 'rejected') {
    const err = detailResult.reason as WikiError
    detail.value = null
    pageError.value = { code: String(err?.errorCode || 'HTTP_ERROR'), message: String(err?.message || err) }
  } else {
    detail.value = detailResult.value.data
    if (detailResult.value.data?.entry?.title) {
      emit('title-loaded', { id, title: detailResult.value.data.entry.title })
    }
    if (detailResult.value.warnings.length) {
      provenanceMeta.value = {
        warnings: detailResult.value.warnings,
        truncated: false,
        hasMore: false,
      }
    }
  }

  if (revisionsResult.status === 'rejected') {
    revisions.value = []
    revisionPaging.value = null
    partErrors.value.revisions = revisionsResult.reason as WikiError
  } else {
    const list = revisionsResult.value.data
    revisions.value = Array.isArray(list?.revisions) ? list.revisions : []
    revisionPaging.value = {
      has_more: !!list?.has_more,
      truncated: !!list?.truncated,
    }
  }

  if (provenanceResult.status === 'rejected') {
    provenance.value = null
    partErrors.value.provenance = provenanceResult.reason as WikiError
  } else if (!provenanceResult.value) {
    provenance.value = null
  } else {
    provenance.value = provenanceResult.value.data
    provenanceMeta.value = {
      warnings: provenanceResult.value.warnings,
      truncated: !!provenanceResult.value.paging?.truncated,
      hasMore: !!provenanceResult.value.paging?.has_more,
    }
  }

  if (neighborhoodResult.status === 'rejected') {
    neighborhood.value = null
    partErrors.value.neighborhood = neighborhoodResult.reason as WikiError
  } else {
    neighborhood.value = neighborhoodResult.value.data
  }

  loading.value = false
}

watch(entryId, () => {
  activeTab.value = 'article'
})

watch([entryId, requestedRevisionId], () => void load(), { immediate: true })

const backLink = ref<HTMLAnchorElement | null>(null)
onMounted(() => {
  backLink.value?.focus({ preventScroll: true })
  void me()
    .then((auth) => {
      userRoles.value = Array.isArray(auth?.user?.roles) ? auth.user.roles.map(String) : []
    })
    .catch(() => {
      userRoles.value = []
    })
})
onBeforeUnmount(() => {
  loadToken++
  sectionObserver?.disconnect()
  sectionObserver = null
  if (highlightTimer != null) window.clearTimeout(highlightTimer)
})

function onRevisionCreated(result: WikiCreateRevisionResult): void {
  editing.value = false
  if (result.revalidation_required) {
    const changed = (result.revalidation?.changed?.length ?? 0) + (result.revalidation?.new?.length ?? 0)
    revalidationNotice.value = `新版本 ${result.revision.revision_id.slice(0, 12)}… 已创建；其中 ${changed || '部分'} 条主张内容相对基线有变动，核验状态已按规则重置为「未核验」，请在右侧复核面板重新核验。`
  } else {
    revalidationNotice.value = `新版本 ${result.revision.revision_id.slice(0, 12)}… 已创建。`
  }
  emit('mutated')
  selectRevision(result.revision.revision_id)
}

function onReviewSubmitted(_result: WikiSubmitReviewResult): void {
  revalidationNotice.value = ''
  emit('mutated')
  void load()
}

function onRevisionPublished(_result: WikiPublishRevisionResult): void {
  revalidationNotice.value = ''
  emit('mutated')
  void load()
}

function onIdentityConfirmed(_result: WikiConfirmIdentityResult): void {
  emit('mutated')
  void load()
}

function backToGraph(): void {
  emit('back')
}
function openEntry(id: string): void {
  if (id) emit('read', id)
}
const followUpLabel = computed(() => wikiFollowUpLabel(entry.value))
function askFollowUp(): void {
  if (!entry.value) return
  emit('ask-about', buildWikiFollowUpPrompt({
    entry: entry.value,
    assertions: revision.value?.assertions,
  }))
}
function selectRevision(revision: string): void {
  emit('version', revision)
}

function onRevisionChange(event: Event): void {
  selectRevision(String((event.target as HTMLSelectElement).value || ''))
}

function reload(): void {
  void load()
}

/** 「引用 [n] → 证据」的定位：**不用** `<a href="#…">`（hash 路由下会跳到不存在的路由，
   实测会白屏），改用 scrollIntoView + focus + 展开并短暂高亮对应证据卡片。 */
async function focusEvidence(refId: string): Promise<void> {
  if (!refId) return
  const idx = evidenceList.value.findIndex((item) => item.evidence_ref_id === refId)
  if (idx >= INITIAL_EVIDENCE_VISIBLE && !evidenceExpanded.value) {
    evidenceExpanded.value = true
    await nextTick()
  }
  const el = document.getElementById(`wk-evidence-${refId}`)
  if (!el) {
    locateNotice.value = `引用 ${refId} 不在本次已加载的证据清单里（证据可能因上限被截断，或该引用已失效）。`
    return
  }
  locateNotice.value = ''
  highlightedEvidenceId.value = refId
  if (highlightTimer != null) window.clearTimeout(highlightTimer)
  highlightTimer = window.setTimeout(() => {
    highlightedEvidenceId.value = ''
    highlightTimer = null
  }, 1800)
  await nextTick()
  el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  ;(el as HTMLElement).focus({ preventScroll: true })
}

function decorateBodyMarkers(): void {
  const root = bodyContainer.value
  if (!root) return
  const markers = root.querySelectorAll<HTMLElement>('.wkm-marker')
  for (const el of markers) {
    const resolved = resolveMarkerCitation(el.textContent, revision.value?.citations, evidenceList.value)
    el.setAttribute('tabindex', '0')
    el.setAttribute('role', 'button')
    el.classList.add('is-interactive')
    el.setAttribute(
      'title',
      resolved
        ? `点击定位引用 ${resolved.marker}（${resolved.evidence?.source_ref || resolved.evidenceRefId}）`
        : `未找到 ${el.textContent?.trim() || '该引用'} 对应的引用记录`,
    )
  }
}

function activateBodyMarker(markerEl: HTMLElement): void {
  const rawText = markerEl.textContent?.trim() || ''
  const resolved = resolveMarkerCitation(rawText, revision.value?.citations, evidenceList.value)
  hoveredCitation.value = null
  if (!resolved) {
    locateNotice.value = `正文中的引用标记 ${rawText} 未在当前版本的引用清单中找到匹配记录。`
    return
  }
  focusEvidence(resolved.evidenceRefId)
}

function onBodyClick(event: MouseEvent): void {
  const target = event.target as HTMLElement | null
  const marker = target?.closest?.('.wkm-marker') as HTMLElement | null
  if (!marker) return
  activateBodyMarker(marker)
}

function onBodyKeydown(event: KeyboardEvent): void {
  if (event.key !== 'Enter' && event.key !== ' ') return
  const target = event.target as HTMLElement | null
  const marker = target?.closest?.('.wkm-marker') as HTMLElement | null
  if (!marker) return
  event.preventDefault()
  activateBodyMarker(marker)
}

function onBodyPointerOver(event: PointerEvent): void {
  if (event.pointerType === 'touch') return
  const target = event.target as HTMLElement | null
  const marker = target?.closest?.('.wkm-marker') as HTMLElement | null
  if (!marker) return
  const resolved = resolveMarkerCitation(marker.textContent, revision.value?.citations, evidenceList.value)
  if (!resolved) {
    hoveredCitation.value = null
    return
  }
  const rect = marker.getBoundingClientRect()
  const vw = typeof window !== 'undefined' ? window.innerWidth : 1200
  const vh = typeof window !== 'undefined' ? window.innerHeight : 800
  const popW = 320
  const x = Math.min(Math.max(12, rect.left), Math.max(12, vw - popW - 12))
  const y = rect.bottom + 180 > vh ? Math.max(12, rect.top - 150) : rect.bottom + 8
  hoveredCitation.value = {
    resolved,
    excerpt: citationPreviewExcerpt(resolved, 180),
    x,
    y,
  }
}

function onBodyPointerOut(event: PointerEvent): void {
  const target = event.target as HTMLElement | null
  if (target?.closest?.('.wkm-marker')) hoveredCitation.value = null
}

const exportHref = computed(() => wikiEntryExportUrl(entryId.value, requestedRevisionId.value || null))

/* ── 8) 证据与轨迹的读取助手（三套状态、三种 error_summary 形状，都不合并）── */

/** `summary.events_unavailable` 不在冻结的摘要类型里（服务层额外加的降级说明），这里显式取它。 */
const eventsUnavailable = computed(
  () => (provenance.value?.summary as Record<string, unknown> | undefined)?.events_unavailable === true,
)

const evidenceList = computed<WikiEvidenceRef[]>(() => provenance.value?.evidence_refs ?? [])
const visibleEvidenceList = computed<WikiEvidenceRef[]>(() =>
  evidenceExpanded.value ? evidenceList.value : evidenceList.value.slice(0, INITIAL_EVIDENCE_VISIBLE),
)
const hiddenEvidenceCount = computed(() =>
  Math.max(0, evidenceList.value.length - visibleEvidenceList.value.length),
)

watch([bodyHtml, evidenceList], () => void nextTick(decorateBodyMarkers), { flush: 'post' })

const provenanceSummary = computed(() => provenance.value?.summary ?? detail.value?.provenance_summary ?? null)

/** `error_summary` 的三种形状（§5.7 约束 2）不得合并成一句"无错误" */
function errorSummaryOf(run: WikiRunSummary): { kind: 'error' | 'none' | 'unavailable' | 'missing'; text: string } {
  const value = run.error_summary
  if (value == null) {
    return { kind: 'missing', text: '错误摘要字段缺失（服务端未给出；不显示为"无错误"）' }
  }
  if ((value as any).unavailable) {
    return { kind: 'unavailable', text: '错误摘要不可用（读取失败）—— 不得显示为"无错误"' }
  }
  if ((value as any).none === true && !(value as any).error_code) {
    return { kind: 'none', text: '本次运行无错误事件（服务端显式声明 none: true）' }
  }
  const bits = [
    (value as any).error_code,
    (value as any).event_type,
    (value as any).agent_name,
    (value as any).at,
    (value as any).detail,
  ]
    .filter((x: any) => x != null && x !== '')
    .map((x: any) => String(x))
  return { kind: 'error', text: bits.length ? bits.join(' · ') : prettyJson(value) }
}

function eventIsError(event: WikiTraceEventSummary): boolean {
  return event.status === 'failed' || !!event.error_code
}

/** 版本下拉里显示的一行：id 前缀 + 状态 + 时间（都是文字，不靠颜色） */
function revisionOptionText(row: WikiRevisionSummary): string {
  const when = whenText(row.created_at)
  return `${String(row.revision_id).slice(0, 12)}… · ${statusLabel(row.status)}${when ? ` · ${when}` : ''}`
}

/** 地址栏里的版本是否出现在可见版本历史里（不在时要说明白，而不是静默把下拉跳到第一项） */
const requestedRevisionInList = computed(
  () => !requestedRevisionId.value || revisions.value.some((row) => row.revision_id === requestedRevisionId.value),
)

const relationOtherEnd = (relation: WikiGraphRelation): string => {
  if (relation.src === entryId.value) return relation.dst
  if (relation.dst === entryId.value) return relation.src
  return `${relation.src} → ${relation.dst}`
}

const neighborTitleMap = computed(() => {
  const map = new Map<string, string>()
  for (const node of neighborhood.value?.nodes ?? []) {
    if (node.node_kind === 'entry' && node.entry?.title) {
      map.set(node.node_id, node.entry.title)
    }
  }
  return map
})

const relationOtherTitle = (relation: WikiGraphRelation): string => {
  const other = relationOtherEnd(relation)
  return neighborTitleMap.value.get(other) || other
}

const directRelationCount = computed(() =>
  Math.max(relations.value.length, neighborhood.value?.relations?.length ?? 0),
)

const neighborEntries = computed(() => {
  const root = neighborhood.value?.root ?? entryId.value
  return (neighborhood.value?.nodes ?? [])
    .filter((node) => node.node_kind === 'entry' && node.node_id !== root && node.entry)
    .map((node) => ({ id: node.node_id, title: node.entry?.title || node.node_id }))
})

const neighborhoodLine = computed(() => {
  const data = neighborhood.value
  if (!data) return ''
  const loaded = data.loaded ?? { nodes: 0, relations: 0 }
  const limits = data.limits ?? { nodes: 0, relations: 0 }
  const paging = `已加载 ${loaded.nodes} / 上限 ${limits.nodes} 个节点、${loaded.relations} / 上限 ${limits.relations} 条关系（口径：当前授权 + 当前图层 + 已加载）`
  const truncation = data.truncated
    ? `已截断${data.truncated_reason ? `（原因码 ${data.truncated_reason}）` : ''}${data.unreached_neighbors != null ? `，当前授权范围内还有 ${data.unreached_neighbors} 个邻居未返回` : ''}`
    : '本次没有因上限而截断'
  return `${paging}；${truncation}`
})

function assertionValueText(assertion: WikiAssertion): string {
  const raw = assertion.raw_value == null ? '' : String(assertion.raw_value)
  const rawUnit = assertion.raw_unit ? ` ${assertion.raw_unit}` : ''
  const norm = assertion.normalized_value == null ? '' : String(assertion.normalized_value)
  const normUnit = assertion.normalized_unit ? ` ${assertion.normalized_unit}` : ''
  if (!raw && !norm) return '（数值字段缺失）'
  const head = raw ? `${raw}${rawUnit}` : '（原始值缺失）'
  const tail = norm ? `（归一 ${norm}${normUnit}）` : '（归一值缺失）'
  return `${head} ${tail}`
}

const reviewEvents = computed<WikiReviewEvent[]>(() => detail.value?.review_events ?? [])
const relations = computed<WikiGraphRelation[]>(() => detail.value?.relations ?? [])
const runs = computed<WikiRunSummary[]>(() => provenance.value?.runs ?? [])
const events = computed<WikiTraceEventSummary[]>(() => provenance.value?.events ?? [])

const entryIcon = computed(() =>
  entry.value ? nodeIcon({ node_kind: 'entry', entry: entry.value }) : 'kind-entry',
)
const entryTone = computed(() => entryTypeTone(entry.value?.entry_type))

/** 三套独立状态行（分别映射、绝不合并，未知/缺失值原样呈现）。 */
const statusDimensions = computed(() => [
  {
    key: 'publication',
    testid: 'status-publication',
    title: '发布流程状态（词条当前值）',
    mark: markFor('publication', entry.value?.status?.publication),
    fallback: statusLabel(entry.value?.status?.publication),
  },
  {
    key: 'assertion',
    testid: 'status-assertion',
    title: '主张核验状态（词条当前值）',
    mark: markFor('assertion', entry.value?.status?.assertion),
    fallback: statusLabel(entry.value?.status?.assertion),
  },
  {
    key: 'source',
    testid: 'status-validity',
    title: '来源有效性（词条当前值）',
    mark: markFor('source', entry.value?.status?.source_validity),
    fallback: statusLabel(entry.value?.status?.source_validity),
  },
])

function assertionMark(value?: string | null) {
  return markFor('assertion', value)
}

const REVIEW_ACTION_LABEL: Record<string, string> = {
  submit_review: '提交复核',
  approve_facts: '通过事实复核',
  request_changes: '退回修改',
  reject_facts: '驳回主张',
  confirm_identity: '确认业务键',
  publish: '发布版本',
}

function reviewActionText(action?: string | null): string {
  if (!action) return '（字段缺失）'
  return REVIEW_ACTION_LABEL[action] ? `${REVIEW_ACTION_LABEL[action]}（${action}）` : String(action)
}

function reviewActionTone(action?: string | null): 'ok' | 'info' | 'warn' | 'danger' | 'muted' {
  if (action === 'approve_facts' || action === 'publish' || action === 'confirm_identity') return 'ok'
  if (action === 'submit_review') return 'info'
  if (action === 'request_changes') return 'warn'
  if (action === 'reject_facts') return 'danger'
  return 'muted'
}

const sectionNavItems = computed(() => [
  { id: 'body-card', label: '正文', tier: 'reading', count: null as number | null },
  { id: 'assertions-card', label: '主张核验', tier: 'reading', count: revision.value?.assertions?.length ?? 0 },
  { id: 'relations-card', label: '关系', tier: 'reading', count: directRelationCount.value },
  ...(entry.value && revision.value
    ? [{ id: 'wiki-review-publish-panel', label: '复核与发布', tier: 'action', count: null as number | null }]
    : []),
  { id: 'status-card', label: '三套状态', tier: 'archive', count: null as number | null },
  { id: 'evidence-card', label: '来源证据', tier: 'archive', count: evidenceList.value.length },
  { id: 'runs-card', label: '运行轨迹', tier: 'archive', count: runs.value.length },
  { id: 'reviews-card', label: '复核记录', tier: 'archive', count: reviewEvents.value.length },
  { id: 'notice-card', label: '声明提示', tier: 'boundary', count: null as number | null },
])

function scrollToSection(testid: string): void {
  const root = bodyScrollEl.value
  const target = root?.querySelector<HTMLElement>(`[data-testid="${testid}"]`)
  if (!target) return
  activeSection.value = testid
  target.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function bindSectionObserver(): void {
  sectionObserver?.disconnect()
  sectionObserver = null
  if (activeTab.value !== 'article' || !bodyScrollEl.value || typeof IntersectionObserver === 'undefined') return
  const root = bodyScrollEl.value
  const ids = sectionNavItems.value.map((item) => item.id)
  const nodes = ids
    .map((id) => root.querySelector<HTMLElement>(`[data-testid="${id}"]`))
    .filter((el): el is HTMLElement => Boolean(el))
  if (!nodes.length) return
  sectionObserver = new IntersectionObserver(
    (entries) => {
      const visible = entries
        .filter((e) => e.isIntersecting)
        .sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)
      if (visible[0]) {
        const hit = visible[0].target.getAttribute('data-testid')
        if (hit) activeSection.value = hit
      }
    },
    { root, rootMargin: '-10% 0px -68% 0px', threshold: [0, 0.2] },
  )
  for (const node of nodes) sectionObserver.observe(node)
}

watch(
  [activeTab, () => entry.value?.entry_id, () => revision.value?.revision_id],
  () => {
    activeSection.value = 'body-card'
    void nextTick(bindSectionObserver)
  },
  { flush: 'post', immediate: true },
)
</script>

<template>
  <div class="wk-shell" data-testid="wiki-entry-page">


    <div class="wk-center">

      <!-- ── 顶栏：返回关系图（保留选中）+ 词条身份 + 版本 + 导出 ───────────── -->
      <header class="wk-head">
        <div class="wk-head-top">
          <!-- 返回入口用 <a> + @click.prevent：中键/新标签页可用，左键不整页刷新（见 backToGraph） -->
          <a ref="backLink" class="wk-btn wk-btn-ghost" :href="graphHref" data-testid="back-to-graph"
             title="返回知识库概览" @click.prevent="backToGraph">
            ← {{ embedded ? '知识库概览' : '返回知识库' }}
          </a>
          <span v-if="entry" class="wk-type-badge" :class="`type-${entryTone}`">
            <WikiIcon :name="entryIcon" :size="14" />{{ entryTypeText(entry.entry_type) }}
          </span>
          <h1 class="wk-title" data-testid="wiki-entry-title">
            {{ entry?.title || (loading ? '词条读取中…' : '词条')
            }}<span v-if="entry?.demo_data" class="wk-title-note" data-testid="demo-badge">（数据合成）</span>
          </h1>
          <span v-if="entry?.category" class="wk-cat-badge">{{ entry.category }}</span>
          <span v-if="readingHistory" class="wk-tag" data-testid="history-badge">历史版本</span>
        </div>

        <p class="wk-sub" data-testid="wiki-entry-id">
          <span class="wk-sub-item">
            <span class="wk-sub-key">词条</span>
            <span class="wk-sub-val wk-mono">{{ entryId }}</span>
          </span>
          <template v-if="entry">
            <span class="wk-sub-item">
              <span class="wk-sub-key">类型</span>
              <span class="wk-sub-val">{{ entryTypeText(entry.entry_type) }}</span>
            </span>
            <span class="wk-sub-item">
              <span class="wk-sub-key">分类</span>
              <span class="wk-sub-val">{{ text(entry.category, '未分类') }}</span>
            </span>
          </template>
        </p>

        <div class="wk-toolbar">
          <div v-if="entry" class="wk-view-tabs" role="tablist" aria-label="词条视图切换">
            <button
              type="button"
              role="tab"
              class="wk-view-tab"
              :aria-selected="activeTab === 'article'"
              data-testid="tab-entry-article"
              @click="activeTab = 'article'"
            ><WikiIcon name="pane-preview" :size="14" />正文与溯源</button>
            <button
              type="button"
              role="tab"
              class="wk-view-tab"
              :aria-selected="activeTab === 'relations'"
              data-testid="tab-entry-relations"
              @click="activeTab = 'relations'"
            ><WikiIcon name="pane-graph" :size="14" />关系脉络<span v-if="directRelationCount" class="wk-tab-count tabular-mono">{{ directRelationCount }}</span></button>
          </div>
          <div class="wk-tool-group">
            <button
              v-if="entry && canEditRole"
              class="wk-btn"
              type="button"
              :aria-expanded="editing"
              data-testid="toggle-revision-editor"
              @click="activeTab = 'article'; editing = !editing"
            >
              <WikiIcon name="edit-doc" :size="14" />{{ editing ? '取消修订' : '修订正文' }}
            </button>
            <button
              v-if="revision && revisions.length > 1"
              class="wk-btn wk-btn-ghost"
              type="button"
              :aria-expanded="showDiff"
              data-testid="toggle-revision-diff"
              @click="activeTab = 'article'; showDiff = !showDiff"
            >
              <WikiIcon name="diff" :size="14" />{{ showDiff ? '收起对比' : '版本对比' }}
            </button>
            <button
              v-if="entry"
              class="wk-btn wk-btn-ghost"
              type="button"
              data-testid="reader-ask-followup"
              @click="askFollowUp"
            >
              <WikiIcon name="ask" :size="14" />{{ followUpLabel }}
            </button>
          </div>
          <div class="wk-tool-group wk-tool-right">
            <a class="wk-btn wk-btn-ghost" :href="exportHref" data-testid="export-link"
               title="按当前版本导出 Markdown（导出与页面走同一个授权投影）">导出 Markdown</a>
            <button class="wk-btn wk-btn-ghost" type="button" data-testid="reload-entry" :disabled="loading" @click="reload">
              {{ loading ? '读取中…' : '重新读取' }}
            </button>
          </div>
        </div>

        <p class="wk-hint-inline">刷新页面仍停在这一词条与这一版本</p>

        <p v-if="requestedRevisionId && !requestedRevisionInList && !partErrors.revisions" class="wk-warn" data-testid="revision-not-in-list">
          地址栏里的版本 <code class="wk-code">{{ requestedRevisionId }}</code> 不在可见版本历史里：
          它可能已被授权过滤（例如别人的草稿行），或不属于这个词条。下面显示的仍是服务端对该版本的实际返回。
        </p>
      </header>

      <!-- 页内模块快速定位条（使用 scrollIntoView，严禁 # 锚点破坏 hash 路由） -->
      <nav
        v-if="!pageError && entry && activeTab === 'article'"
        class="wk-sec-nav"
        aria-label="词条页模块快速定位"
        data-testid="entry-section-nav"
      >
        <span class="wk-sec-nav-label">页面模块</span>
        <div class="wk-sec-nav-list">
          <button
            v-for="item in sectionNavItems"
            :key="item.id"
            type="button"
            class="wk-sec-pill"
            :class="[`is-tier-${item.tier}`, { 'is-active': activeSection === item.id }]"
            :aria-current="activeSection === item.id ? 'location' : undefined"
            @click="scrollToSection(item.id)"
          >
            <span>{{ item.label }}</span>
            <span v-if="item.count !== null" class="wk-sec-count tabular-mono">{{ item.count }}</span>
          </button>
        </div>
      </nav>

      <div ref="bodyScrollEl" class="wk-body">
        <!-- ── 整页失败：明确说明，且**不**显示空态文案 ─────────────────── -->
        <section v-if="pageError" class="wk-card wk-card-error" role="alert" data-testid="entry-error">
          <h2 class="wk-card-title">{{ errorCopy(pageError.code).title }}</h2>
          <p class="wk-error-msg">{{ pageError.message }}</p>
          <p class="wk-note">{{ errorCopy(pageError.code).note }}</p>
          <p class="wk-note">
            这不是「这个知识库是空的」：读取失败与空集合是两件事，所以这里不显示空态文案。
          </p>
          <div class="wk-actions">
            <button v-if="errorCopy(pageError.code).retry" class="wk-btn" type="button" @click="reload">重试</button>
            <a class="wk-btn wk-btn-ghost" :href="graphHref" @click.prevent="backToGraph">返回关系图</a>
            <button
              v-if="pageError.code === 'WIKI_REVISION_NOT_FOUND' || pageError.code === 'WIKI_VERSION_CONFLICT'"
              class="wk-btn"
              type="button"
              data-testid="switch-to-head"
              @click="selectRevision('')"
            >
              改为读取当前发布头
            </button>
          </div>
        </section>

        <p v-else-if="loading && !entry" class="wk-loading">正在读取词条与来源…</p>

        <template v-else>
          <div v-if="activeTab === 'relations' && entry" class="wk-relations-stage">
            <WikiRelationMap
              :entry="entry"
              :initial-graph="neighborhood"
              :evidence-count="evidenceList.length"
              :run-count="runs.length"
              @select-entry="openEntry"
              @jump-provenance="activeTab = 'article'"
            />
          </div>
          <div v-else class="wk-cols">
            <section class="wk-col" data-testid="detail-column">
              <!-- 三套状态：分别显示、不合并（契约 §7.1 / §5.4 的逐条禁令） -->
              <article class="reader-primary">
              <p v-if="revalidationNotice" class="wk-warn" role="status" data-testid="revalidation-notice">
                {{ revalidationNotice }}
              </p>
              <WikiRevisionEditor
                v-if="editing && entry"
                :entry-id="entryId"
                :base-revision="revision"
                :initial-title="entry.title"
                :relations="relations"
                :evidence-refs="evidenceList"
                @cancel="editing = false"
                @created="onRevisionCreated"
                @reload-baseline="reload"
              />
              <WikiRevisionDiff
                v-if="showDiff && revision"
                :entry-id="entryId"
                :current-revision="revision"
                :revisions="revisions"
                @close="showDiff = false"
              />
              <section class="wk-card wk-tier-reading" data-testid="body-card">
                <header class="wk-card-band">
                  <div class="wk-band-left">
                    <span class="wk-mod-ico is-reading" aria-hidden="true"><WikiIcon name="kind-entry" :size="16" /></span>
                    <div class="wk-band-copy">
                      <h2 class="wk-card-title">
                        <span>词条正文</span>
                        <span class="wk-role-pill is-reading">正文</span>
                      </h2>
                      <span class="wk-card-note">与版本一一对应；同一 revision_id 的任何请求逐字节一致</span>
                    </div>
                  </div>
                </header>
                <div class="wk-card-inner">
                  <p v-if="!revision" class="wk-note" data-testid="no-revision">
                    这个词条<strong>还没有任何版本</strong>：服务端返回 <code class="wk-code">revision: null</code>。
                    这是"确实没有正文"，不是读取失败 —— 正文的生成走整理任务（问答页的「整理为知识词条」）。
                  </p>

                  <template v-else>
                    <div
                      v-if="bodyHtml"
                      ref="bodyContainer"
                      class="wk-md"
                      data-testid="body-markdown"
                      v-html="bodyHtml"
                      @click="onBodyClick"
                      @keydown="onBodyKeydown"
                      @pointerover="onBodyPointerOver"
                      @pointerout="onBodyPointerOut"
                    ></div>
                    <p v-else class="wk-note" data-testid="body-markdown">
                      （本版本正文为空字符串）
                    </p>
                    <div
                      v-if="hoveredCitation"
                      class="wk-cite-pop"
                      role="tooltip"
                      data-testid="wiki-citation-popover"
                      :style="{ left: `${hoveredCitation.x}px`, top: `${hoveredCitation.y}px` }"
                    >
                      <p class="wk-cite-pop-head">
                        <strong>{{ hoveredCitation.resolved.marker }}</strong>
                        <span>{{ hoveredCitation.resolved.evidence?.source_ref || hoveredCitation.resolved.evidenceRefId }}</span>
                      </p>
                      <p class="wk-cite-pop-body">{{ hoveredCitation.excerpt }}</p>
                      <p class="wk-cite-pop-foot">点击跳转并展开完整证据</p>
                    </div>

                    <div class="wk-meta-foot">
                      <div class="wk-meta-strip">
                        <span><strong class="wk-meta-k">版本</strong> <code class="wk-code" data-testid="revision-id">{{ revision.revision_id }}</code></span>
                        <span><strong class="wk-meta-k">作者</strong> {{ text(revision.author?.display_name || revision.author?.user_id) }}</span>
                        <span><strong class="wk-meta-k">创建</strong> <span class="tabular-mono">{{ whenText(revision.created_at) || '（字段缺失）' }}</span></span>
                      </div>
                      <details class="wk-folds wk-meta-fold">
                        <summary>版本技术元数据（基线 / SHA-256 / 生成方式）</summary>
                        <dl class="wk-kv">
                          <dt>base_revision_id</dt>
                          <dd class="wk-mono">{{ revision.base_revision_id || 'null（首版）' }}</dd>
                          <dt>正文摘要 body_sha256</dt><dd class="wk-mono">{{ shortHash(revision.body_sha256) || '（字段缺失）' }}</dd>
                          <dt>生成方式</dt>
                          <dd>
                            {{ text(revision.generation?.method) }}
                            <template v-if="revision.generation?.template_version">
                              · 模板 {{ revision.generation.template_version }}
                            </template>
                            <template v-if="revision.generation?.model_id">
                              · 模型 {{ revision.generation.model_id }}
                            </template>
                          </dd>
                        </dl>
                      </details>
                    </div>

                    <template v-if="revision.citations?.length">
                      <h3 class="wk-sub-title">
                        引用标记（{{ revision.citations.length }} 条，可定位到下方证据清单）
                      </h3>
                      <p class="wk-note">
                        点标记会滚动并聚焦到对应证据；<strong>不用</strong> <code class="wk-code">#锚点</code> 跳转 ——
                        hash 路由下那会跳到不存在的路由（本项目实测过白屏）。
                      </p>
                      <ul class="wk-cite-list">
                        <li v-for="cite in revision.citations" :key="cite.marker + cite.evidence_ref_id">
                          <button class="wk-cite-btn" type="button" @click="focusEvidence(cite.evidence_ref_id)">
                            {{ cite.marker || '引用' }}
                          </button>
                          <span class="wk-mono">{{ cite.evidence_ref_id }}</span>
                        </li>
                      </ul>
                    </template>
                    <p v-else class="wk-note">本版本没有引用标记（<code class="wk-code">citations: []</code>）。</p>

                    <p v-if="locateNotice" class="wk-warn" data-testid="locate-notice">{{ locateNotice }}</p>
                  </template>
                </div>
              </section>

              <!-- 主张与核验记账 -->
              <section class="wk-card wk-tier-reading" data-testid="assertions-card">
                <header class="wk-card-band">
                  <div class="wk-band-left">
                    <span class="wk-mod-ico is-ok" aria-hidden="true"><WikiIcon name="assertion-verified" :size="16" /></span>
                    <div class="wk-band-copy">
                      <h2 class="wk-card-title">
                        <span>主张与核验</span>
                        <span class="wk-role-pill is-reading">核验记账</span>
                        <span class="wk-count-pill tabular-mono">{{ revision?.assertions?.length ?? 0 }}</span>
                      </h2>
                      <span class="wk-card-note">核验状态是<strong>记账结果</strong>，不证明指标语义</span>
                    </div>
                  </div>
                </header>
                <div class="wk-card-inner">
                  <p v-if="!revision?.assertions?.length" class="wk-note">
                    本版本没有主张（<code class="wk-code">assertions: []</code>）。
                  </p>
                  <ol v-else class="wk-assertions">
                    <li v-for="assertion in revision.assertions" :key="assertion.assertion_id" class="wk-assertion">
                      <div class="wk-assertion-head">
                        <div class="wk-assertion-title-row">
                          <span class="wk-assertion-metric">{{ text(assertion.metric, '（未标注指标）') }}</span>
                          <span
                            v-if="assertionMark(assertion.verification?.status)"
                            class="wk-status-pill"
                            :class="`tone-${assertionMark(assertion.verification?.status)!.tone}`"
                          >
                            <WikiIcon :name="assertionMark(assertion.verification?.status)!.icon" :size="14" />
                            {{ assertionMark(assertion.verification?.status)!.text }}
                          </span>
                          <span v-else class="wk-status-pill tone-muted">{{ statusLabel(assertion.verification?.status) }}</span>
                        </div>
                        <span class="wk-assertion-value tabular-mono">{{ assertionValueText(assertion) }}</span>
                      </div>
                      <dl class="wk-kv">
                        <dt>核验状态</dt><dd>{{ statusLabel(assertion.verification?.status) }}</dd>
                        <dt>统计口径 statistic</dt><dd>{{ text(assertion.statistic) }}</dd>
                        <dt>时间范围 time_scope</dt><dd class="wk-mono">{{ prettyJson(assertion.time_scope) }}</dd>
                        <dt>适用范围 applicability</dt><dd class="wk-mono">{{ prettyJson(assertion.applicability) }}</dd>
                        <dt>记录范围 record_scope</dt><dd class="wk-mono">{{ prettyJson(assertion.record_scope) }}</dd>
                        <dt>实体键 entity_key</dt><dd class="wk-mono">{{ prettyJson(assertion.entity_key) }}</dd>
                        <dt>比较身份 comparison_key</dt><dd class="wk-mono">{{ shortHash(assertion.comparison_key) || '（字段缺失）' }}</dd>
                        <dt>核验时间 / 人</dt>
                        <dd>
                          {{ whenText(assertion.verification?.checked_at) || '（字段缺失）' }} ·
                          {{ text(assertion.verification?.checked_by?.method) }}
                        </dd>
                        <dt>规则版本</dt><dd>{{ text(assertion.verification?.rule_version) }}</dd>
                        <dt>证据引用</dt>
                        <dd>
                          <template v-if="assertion.evidence_refs?.length">
                            <button
                              v-for="refId in assertion.evidence_refs"
                              :key="refId"
                              class="wk-cite-btn"
                              type="button"
                              @click="focusEvidence(refId)"
                            >{{ refId }}</button>
                          </template>
                          <template v-else>（没有证据引用：该主张的核验状态最多到 insufficient）</template>
                        </dd>
                      </dl>

                      <h4 class="wk-sub-title">核验记账（逐项显示，缺项就写缺项）</h4>
                      <p v-if="!countKeys(assertion.verification?.accounting)" class="wk-note">
                        服务端没有给出记账字段（<code class="wk-code">accounting</code> 缺失）——
                        界面<strong>不会</strong>因此显示"已核验"。
                      </p>
                      <dl v-else class="wk-kv">
                        <template v-for="(value, key) in assertion.verification?.accounting" :key="String(key)">
                          <dt>{{ key }}</dt>
                          <dd class="wk-mono">{{ typeof value === 'object' ? prettyJson(value) : String(value) }}</dd>
                        </template>
                      </dl>
                      <p v-if="assertion.verification?.coverage" class="wk-note">
                        覆盖范围 coverage：<span class="wk-mono">{{ prettyJson(assertion.verification.coverage) }}</span>
                      </p>
                    </li>
                  </ol>
                </div>
              </section>

              <!-- 关系：本版本的关系 + 该词条的授权邻域统计（两个口径分开说） -->
              <section class="wk-card wk-tier-reading" data-testid="relations-card">
                <header class="wk-card-band">
                  <div class="wk-band-left">
                    <span class="wk-mod-ico is-reading" aria-hidden="true"><WikiIcon name="pane-graph" :size="16" /></span>
                    <div class="wk-band-copy">
                      <h2 class="wk-card-title">
                        <span>关系</span>
                        <span class="wk-role-pill is-reading">知识关联</span>
                        <span class="wk-count-pill tabular-mono">{{ directRelationCount }}</span>
                      </h2>
                      <span class="wk-card-note">本版本的关系 + 该词条的授权关系邻域</span>
                    </div>
                  </div>
                  <button
                    type="button"
                    class="wk-btn wk-btn-ghost"
                    data-testid="open-relation-map"
                    @click="activeTab = 'relations'"
                  ><WikiIcon name="pane-graph" :size="14" />在三列关系脉络中查看 →</button>
                </header>
                <div class="wk-card-inner">
                  <h3 class="wk-sub-title">本版本记录的关系（{{ relations.length }} 条）</h3>
                  <ul v-if="relations.length" class="wk-list">
                    <li v-for="relation in relations" :key="relation.relation_id" class="wk-list-item">
                      <p class="wk-list-head">
                        <span class="wk-rel-pill">{{ text(relation.label || relation.relation_type) }}</span>
                        <span class="wk-list-sub">
                          {{ relation.direction === 'undirected' ? '无向' : '有向' }} ·
                          {{ relation.supported ? '已支持的关系类型' : '未支持的关系类型（原值保留）' }}
                        </span>
                      </p>
                      <p class="wk-note">
                        另一端：<button class="wk-linkbtn" type="button" @click="openEntry(relationOtherEnd(relation))">
                          {{ relationOtherTitle(relation) }}
                        </button>
                         · 原始类型 <span class="wk-mono">{{ text(relation.raw_type) }}</span>
                         <template v-if="relation.rule_version"> · 规则 {{ relation.rule_version }}</template>
                      </p>
                      <p v-if="relation.basis" class="wk-note">
                        依据：<span class="wk-mono">{{ prettyJson(relation.basis) }}</span>
                      </p>
                      <p v-if="relation.unsupported_reason" class="wk-note">
                        未支持原因码：<span class="wk-mono">{{ relation.unsupported_reason }}</span>
                      </p>
                      <p v-if="relation.provenance_incomplete?.applies" class="wk-warn wk-warn-tight">
                        该关系的溯源不完整（provenance_incomplete.applies=true）：缺失字段原样呈现，不推测补全。
                      </p>
                    </li>
                  </ul>
                  <p v-else class="wk-note">本版本没有关系记录（<code class="wk-code">relations: []</code>）。</p>

                  <div class="wk-sub-block">
                    <h3 class="wk-sub-title">授权关系邻域（这一项是单独一次统计）</h3>
                    <p v-if="partErrors.neighborhood" class="wk-error-note" data-testid="neighborhood-error">
                      邻域读取失败（错误码 {{ partErrors.neighborhood.errorCode || 'HTTP_ERROR' }}）：
                      {{ partErrors.neighborhood.message }}。这是读取失败，不是「没有邻居」。
                    </p>
                    <template v-else-if="neighborhood">
                      <p class="wk-note" data-testid="neighborhood-line">{{ neighborhoodLine }}</p>
                      <details class="wk-folds">
                        <summary>邻域与空间图的口径区别</summary>
                        <p class="wk-note">
                          邻域与空间图是两个不同的口径：这里算的是<strong>这一个词条</strong>在授权范围内的邻居
                          （只取一层，每批 50 个）；空间图是<strong>整个授权范围</strong>的一页。
                          两者都只统计当前授权、当前图层、已加载的对象。
                        </p>
                      </details>
                      <ul v-if="neighborEntries.length" class="wk-chips">
                        <li v-for="item in neighborEntries" :key="item.id">
                          <button class="wk-chip" type="button" @click="openEntry(item.id)">{{ item.title }}</button>
                        </li>
                      </ul>
                      <p v-else class="wk-note">本次邻域返回里没有其它词条节点（孤立词条，或邻居尚未加载）。</p>
                    </template>
                  </div>
                </div>
              </section>

              <!-- 右侧治理与溯源栏 -->
              </article><aside class="reader-aside" aria-label="版本与出处">
              <section class="wk-card wk-tier-action wk-version-bar">
                <header class="wk-card-band is-action is-compact">
                  <div class="wk-band-left">
                    <span class="wk-mod-ico is-action" aria-hidden="true"><AppIcon name="clock" :size="15" /></span>
                    <span class="wk-card-title">版本控制</span>
                  </div>
                  <span class="wk-role-pill" :class="readingHistory ? 'is-warn' : 'is-action'">
                    {{ readingHistory ? '历史版本' : '当前头' }}
                  </span>
                </header>
                <div class="wk-card-inner is-compact">
                  <label class="wk-field">
                    <span class="wk-field-label">版本</span>
                    <!-- 版本写在 query 上：刷新与分享都停在同一词条与同一版本（契约 §8.1） -->
                    <select class="wk-select" data-testid="revision-select"
                            :value="requestedRevisionId"
                            @change="onRevisionChange">
                      <option value="">当前发布头（不指定版本）</option>
                      <option v-for="row in revisions" :key="row.revision_id" :value="row.revision_id">
                        {{ revisionOptionText(row) }}
                      </option>
                    </select>
                  </label>
                </div>
              </section>
              <WikiReviewPublishPanel
                v-if="entry && revision"
                :entry="entry"
                :revision="revision"
                :review-events="reviewEvents"
                :user-roles="userRoles"
                @reviewed="onReviewSubmitted"
                @published="onRevisionPublished"
                @identity-confirmed="onIdentityConfirmed"
                @reload-entry="reload"
              />
              <section class="wk-card wk-tier-archive" data-testid="status-card">
                <header class="wk-card-band is-archive">
                  <div class="wk-band-left">
                    <span class="wk-mod-ico is-archive" aria-hidden="true"><AppIcon name="check" :size="16" /></span>
                    <div class="wk-band-copy">
                      <h2 class="wk-card-title">
                        <span>三套状态</span>
                        <span class="wk-role-pill is-archive">独立维度</span>
                      </h2>
                      <span class="wk-card-note">分别来自三个独立字段，不合并成一个"总状态"</span>
                    </div>
                  </div>
                </header>
                <div class="wk-card-inner">
                  <ul class="wk-dim-list" aria-label="三套独立状态维度">
                    <li v-for="dim in statusDimensions" :key="dim.key" class="wk-dim-row">
                      <span class="wk-dim-label">{{ dim.title }}</span>
                      <span
                        v-if="dim.mark"
                        class="wk-status-pill"
                        :class="`tone-${dim.mark.tone}`"
                        :data-testid="dim.testid"
                      >
                        <WikiIcon :name="dim.mark.icon" :size="14" />{{ dim.mark.text }}
                      </span>
                      <span v-else class="wk-status-pill tone-muted" :data-testid="dim.testid">{{ dim.fallback }}</span>
                    </li>
                  </ul>

                  <dl class="wk-kv wk-kv-extra">
                    <dt>本版本记录的状态快照</dt>
                    <dd data-testid="status-revision">
                      {{ revision ? statusLabel(revision.publication_status) : '（没有版本对象）' }}
                      <span class="wk-note-inline">
                        历史版本只带它自己记录的状态。把当前状态贴到历史版本上，等于用新事实改写历史的读取结果。
                      </span>
                    </dd>
                    <dt>业务键人工确认</dt>
                    <dd>{{ statusLabel(entry?.confirmation) }}</dd>
                  </dl>

                  <details v-if="entry?.business_key" class="wk-folds">
                    <summary>业务键原值（不做归一展示）</summary>
                    <dl class="wk-kv">
                      <dt>space_id</dt><dd>{{ entry.business_key.space_id }}</dd>
                      <dt>namespace</dt><dd>{{ entry.business_key.namespace }}</dd>
                      <dt>entry_type</dt><dd>{{ entry.business_key.entry_type }}</dd>
                      <dt>key_part</dt><dd class="wk-mono">{{ prettyJson(entry.business_key.key_part) }}</dd>
                      <dt>confirmation</dt><dd>{{ statusLabel(entry.business_key.confirmation) }}</dd>
                    </dl>
                  </details>
                </div>
              </section>

              <!-- 来源证据 -->
              <section class="wk-card wk-tier-archive" data-testid="evidence-card">
                <header class="wk-card-band is-archive">
                  <div class="wk-band-left">
                    <span class="wk-mod-ico is-archive" aria-hidden="true"><WikiIcon name="kind-evidence" :size="16" /></span>
                    <div class="wk-band-copy">
                      <h2 class="wk-card-title">
                        <span>来源证据</span>
                        <span class="wk-role-pill is-archive">原文溯源</span>
                        <span class="wk-count-pill tabular-mono">{{ evidenceList.length }}</span>
                      </h2>
                      <span class="wk-card-note">定位逐项给出；不可解析时写"定位不可用"</span>
                    </div>
                  </div>
                </header>
                <div class="wk-card-inner">
                  <p v-if="partErrors.provenance" class="wk-error-note" data-testid="provenance-error">
                    证据与轨迹读取失败（错误码 {{ partErrors.provenance.errorCode || 'HTTP_ERROR' }}）：
                    {{ partErrors.provenance.message }}。读取失败<strong>不等于</strong>「没有证据」。
                    <template v-if="detail?.provenance_summary">
                      下面是词条详情接口顺带返回的摘要，口径相同但覆盖面更小。
                    </template>
                  </p>

                  <template v-if="provenanceSummary">
                    <div class="wk-summary-grid">
                      <div class="wk-summary-cell">
                        <span class="wk-summary-k">证据引用</span>
                        <strong class="wk-summary-v tabular-mono">{{ provenanceSummary.evidence_ref_count }}</strong>
                      </div>
                      <div class="wk-summary-cell">
                        <span class="wk-summary-k">来源运行</span>
                        <strong class="wk-summary-v tabular-mono">{{ provenanceSummary.run_count }}</strong>
                      </div>
                      <div class="wk-summary-cell">
                        <span class="wk-summary-k">事件 / 错误</span>
                        <strong class="wk-summary-v tabular-mono">{{ provenanceSummary.event_count }} / {{ provenanceSummary.error_count }}</strong>
                      </div>
                      <div class="wk-summary-cell">
                        <span class="wk-summary-k">溯源完整性</span>
                        <strong class="wk-summary-v">{{ provenanceSummary.provenance_complete ? '完整' : '不完整' }}</strong>
                      </div>
                    </div>
                    <dl class="wk-kv">
                      <dt>来源有效性分布</dt>
                      <dd class="wk-mono">{{ prettyJson(provenanceSummary.source_validity) }}</dd>
                    </dl>
                  </template>

                  <p v-if="provenanceMeta?.truncated" class="wk-warn wk-warn-tight" data-testid="evidence-truncated">
                    证据引用<strong>已截断</strong>（超过单次可返回的条数上限）：这不是「只有这些」，
                    请按版本或范围缩小后再查。
                  </p>
                  <p v-else-if="provenanceMeta?.hasMore" class="wk-warn wk-warn-tight">
                    事件<strong>还有后续</strong>（本页只是前一批，可以继续翻页）。这与「已截断」不是同一件事。
                  </p>

                  <p v-if="!evidenceList.length && !partErrors.provenance" class="wk-note" data-testid="evidence-empty">
                    这次返回的证据清单是空的。它和「读取失败」是两件事：上面没有失败提示，所以这里确实是「没有」。
                  </p>

                  <div v-else class="wk-evidence-cards">
                    <WikiSourceCard
                      v-for="(item, index) in visibleEvidenceList"
                      :key="item.evidence_ref_id"
                      :item="item"
                      :first="index === 0"
                      :anchor-id="`wk-evidence-${item.evidence_ref_id}`"
                      :highlighted="highlightedEvidenceId === item.evidence_ref_id"
                      show-technical
                    />
                    <button
                      v-if="hiddenEvidenceCount > 0 || (evidenceExpanded && evidenceList.length > INITIAL_EVIDENCE_VISIBLE)"
                      type="button"
                      class="wk-btn wk-btn-ghost wk-evidence-toggle"
                      data-testid="toggle-all-evidence"
                      @click="evidenceExpanded = !evidenceExpanded"
                    >
                      {{ evidenceExpanded ? `收起至前 ${INITIAL_EVIDENCE_VISIBLE} 条证据` : `展开其余 ${hiddenEvidenceCount} 条来源证据（共 ${evidenceList.length} 条）` }}
                    </button>
                  </div>
                </div>
              </section>

              <!-- 运行轨迹 -->
              <section class="wk-card wk-tier-archive" data-testid="runs-card">
                <header class="wk-card-band is-archive">
                  <div class="wk-band-left">
                    <span class="wk-mod-ico is-archive" aria-hidden="true"><WikiIcon name="kind-run" :size="16" /></span>
                    <div class="wk-band-copy">
                      <h2 class="wk-card-title">
                        <span>运行轨迹</span>
                        <span class="wk-role-pill is-archive">执行轨迹</span>
                        <span class="wk-count-pill tabular-mono">{{ runs.length }}</span>
                      </h2>
                      <span class="wk-card-note">错误摘要必须能直接读到，不藏在展开里</span>
                    </div>
                  </div>
                </header>
                <div class="wk-card-inner">
                  <p v-if="eventsUnavailable" class="wk-warn" data-testid="events-unavailable">
                    轨迹事件<strong>读取失败</strong>：这里<strong>不</strong>显示成「没有事件」，
                    因为「读不到」与「确实没有」是两件事。
                  </p>

                  <h3 class="wk-sub-title">相关运行（{{ runs.length }} 条）</h3>
                  <p v-if="!runs.length && !partErrors.provenance" class="wk-note">
                    本次返回的运行列表为空（确实没有关联运行，而不是读不到）。
                  </p>
                  <ul v-else class="wk-list">
                    <li v-for="run in runs" :key="run.run_id" class="wk-list-item">
                      <p class="wk-list-head">
                        <span class="wk-mono">{{ run.run_id }}</span>
                        <span class="wk-run-meta-pill tabular-mono">
                          {{ text(run.route) }} · {{ text(run.status) }}
                          <template v-if="run.elapsed_ms != null"> · {{ Math.round(run.elapsed_ms) }} ms</template>
                        </span>
                      </p>
                      <p class="wk-note">问题：{{ text(run.question) }}</p>
                      <p class="wk-note">
                        开始 {{ whenText(run.started_at) || '（字段缺失）' }} ·
                        结束 {{ whenText(run.ended_at) || '（字段缺失）' }} ·
                        事件 {{ run.event_count ?? '（字段缺失）' }} 条
                      </p>
                      <!-- 错误摘要三种形状分开显示；有错误时权重不低（加粗 + 文字标记） -->
                      <p
                        class="wk-errline"
                        :class="{
                          'is-error': errorSummaryOf(run).kind === 'error',
                          'is-none': errorSummaryOf(run).kind === 'none',
                          'is-missing': errorSummaryOf(run).kind === 'unavailable' || errorSummaryOf(run).kind === 'missing',
                        }"
                        data-testid="run-error-summary"
                      >
                        错误摘要（{{ errorSummaryOf(run).kind }}）：{{ errorSummaryOf(run).text }}
                      </p>
                      <p v-if="run.event_types?.length" class="wk-note wk-mono">
                        事件类型：{{ run.event_types.join(' → ') }}
                      </p>
                    </li>
                  </ul>

                  <h3 class="wk-sub-title">事件时间线（{{ events.length }} 条，按真实时间顺序）</h3>
                  <p v-if="!events.length" class="wk-note">
                    {{ eventsUnavailable ? '事件列表为空是因为读取失败（见上方提示）。' : '没有可见事件（visibility != visible 的事件按契约不返回）。' }}
                  </p>
                  <ol v-else class="wk-timeline">
                    <li
                      v-for="event in events"
                      :key="event.event_id"
                      class="wk-event"
                      :class="{ 'is-error': eventIsError(event) }"
                    >
                      <span class="wk-event-mark" aria-hidden="true">{{ eventIsError(event) ? '!' : '·' }}</span>
                      <span class="wk-event-body">
                        <span class="wk-event-type">{{ event.event_type }}</span>
                        <span class="wk-event-meta">
                          {{ text(event.status) }} · {{ text(event.agent_name) }}
                          <template v-if="event.tool_name"> · 工具 {{ event.tool_name }}</template>
                          · {{ whenText(event.started_at) || '（无时间）' }}
                          <template v-if="event.duration_ms != null"> · {{ Math.round(event.duration_ms) }} ms</template>
                        </span>
                        <span v-if="event.error_code" class="wk-event-error">错误码 {{ event.error_code }}</span>
                      </span>
                    </li>
                  </ol>
                </div>
              </section>

              <!-- 复核记录 -->
              <section class="wk-card wk-tier-archive" data-testid="reviews-card">
                <header class="wk-card-band is-archive">
                  <div class="wk-band-left">
                    <span class="wk-mod-ico is-archive" aria-hidden="true"><WikiIcon name="publication-in-review" :size="16" /></span>
                    <div class="wk-band-copy">
                      <h2 class="wk-card-title">
                        <span>复核记录</span>
                        <span class="wk-role-pill is-archive">追加审计</span>
                        <span class="wk-count-pill tabular-mono">{{ reviewEvents.length }}</span>
                      </h2>
                      <span class="wk-card-note">只追加、不改删</span>
                    </div>
                  </div>
                </header>
                <div class="wk-card-inner">
                  <p v-if="!reviewEvents.length" class="wk-note">
                    本版本没有复核记录（<code class="wk-code">review_events: []</code>）。
                    没有任何复核记录的版本不能发布（服务端会以 WIKI_REVIEW_REQUIRED 拒绝）。
                  </p>
                  <ul v-else class="wk-list">
                    <li v-for="event in reviewEvents" :key="event.review_event_id" class="wk-list-item">
                      <p class="wk-list-head">
                        <span class="wk-status-pill" :class="`tone-${reviewActionTone(event.action)}`">
                          {{ reviewActionText(event.action) }}
                        </span>
                        <span class="wk-list-sub tabular-mono">
                          {{ text(event.actor?.user_id) }} · {{ whenText(event.at) || '（无时间）' }}
                        </span>
                      </p>
                      <p v-if="event.verdict?.assertion" class="wk-note">
                        裁决：{{ statusLabel(event.verdict.assertion) }}
                      </p>
                      <p v-if="event.note" class="wk-note">备注：{{ event.note }}</p>
                      <p v-if="event.conflicted_assertions?.length" class="wk-note">
                        冲突主张：<span class="wk-mono">{{ event.conflicted_assertions.join('、') }}</span>
                      </p>
                    </li>
                  </ul>
                </div>
              </section>

              <!-- 声明与提示：provenance_incomplete / warnings / 授权与演示属性 -->
              <section class="wk-card wk-tier-boundary" data-testid="notice-card">
                <header class="wk-card-band is-boundary">
                  <div class="wk-band-left">
                    <span class="wk-mod-ico is-boundary" aria-hidden="true"><AppIcon name="alert" :size="16" /></span>
                    <div class="wk-band-copy">
                      <h2 class="wk-card-title">
                        <span>声明与提示</span>
                        <span class="wk-role-pill is-boundary">边界声明</span>
                      </h2>
                      <span class="wk-card-note">缺失要可见</span>
                    </div>
                  </div>
                </header>
                <div class="wk-card-inner">
                  <template v-if="provenanceSummary?.provenance_incomplete">
                    <p
                      class="wk-warn"
                      :class="{ 'wk-warn-tight': !provenanceSummary.provenance_incomplete.applies }"
                      data-testid="provenance-incomplete"
                    >
                      溯源完整性：{{ provenanceSummary.provenance_incomplete.applies ? '不完整' : '本次投影不适用' }}<template
                        v-if="provenanceSummary.provenance_incomplete.applies"
                      >。缺失字段 <span class="wk-mono">{{ (provenanceSummary.provenance_incomplete.missing_fields || []).join('、') || '（未列出）' }}</span>
                        · 理由码 <span class="wk-mono">{{ text(provenanceSummary.provenance_incomplete.reason_code) }}</span>
                        · 检出时间 {{ whenText(provenanceSummary.provenance_incomplete.detected_at) || '（字段缺失）' }}
                      </template>
                      <template v-else>。缺失的字段不会被推测补全。</template>
                    </p>
                  </template>
                  <p v-else class="wk-note">
                    服务端没有给出溯源完整性这一段，所以本页不判断它是「完整」还是「缺失」。
                  </p>

                  <ul v-if="provenanceMeta?.warnings?.length" class="wk-warn-list">
                    <li v-for="code in provenanceMeta.warnings" :key="code">
                      {{ WARNING_TEXT[code] || `服务端提示：${code}` }}
                    </li>
                  </ul>

                  <p class="wk-note">
                    权限口径：本页所有读取都走同一份授权投影，「看不到」不等于「不存在」。
                    <template v-if="provenanceMeta?.truncated">证据引用已因上限截断，上方已标明。</template>
                    <template v-else>分页、邻域、轨迹的「还有后续」与「已截断」分别标注在各自区块里。</template>
                  </p>
                  <p v-if="entry?.demo_data" class="wk-warn" data-testid="demo-notice">
                    本库数据是<strong>合成演示数据</strong>，不代表真实工厂数据、真实审批或独立准确率结论。
                  </p>
                  <p class="wk-note">
                    词条自报的可见关系数：{{ entry?.relation_counts?.visible ?? '（字段缺失）' }}
                    （统计口径 {{ entry?.relation_counts?.scope ?? '（缺失）' }}；
                    该词条层面是否被截断：{{ entry?.relation_counts?.truncated == null ? '（字段缺失）' : entry.relation_counts.truncated ? '是' : '否' }}）。
                    它和本页上面「邻域已加载数」不是同一个口径。
                  </p>
                  <p class="wk-note">
                    版本数 {{ entry?.revision_count ?? '（字段缺失）' }} ·
                    证据引用数 {{ entry?.evidence_ref_count ?? '（字段缺失）' }} ·
                    最后更新 {{ whenText(entry?.updated_at) || '（字段缺失）' }}
                  </p>
                </div>
              </section>
              </aside>
            </section>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 类名统一 wk- 前缀（见文件头注释）。 */

.wk-shell {
  display: flex;
  height: 100%;
  width: 100%;
  container-type: inline-size;
  overflow: hidden;
  background: var(--color-void);
}

.wk-center {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  height: 100%;
}

/* ── 顶栏 ── */
/* 头部留白放大：原来 14/10，三行内容挤在一起。 */
.wk-head {
  flex-shrink: 0;
  padding: 20px 28px 16px;
  border-bottom: 1px solid var(--color-line);
  background: rgba(255, 255, 255, 0.94);
  backdrop-filter: blur(12px);
}

.wk-head-top {
  display: flex;
  align-items: center;
  gap: 10px 12px;
  flex-wrap: wrap;
}

.wk-type-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 10px;
  border: 0;
  border-radius: 6px;
  font-size: 13.5px;
  font-weight: 600;
  line-height: 1.45;
  white-space: nowrap;
}
.wk-type-badge.type-info {
  background: var(--color-info-soft);
  color: var(--color-info);
}
.wk-type-badge.type-ok {
  background: var(--color-ok-soft);
  color: var(--color-ok);
}
.wk-type-badge.type-warn {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.wk-type-badge.type-conflict {
  background: var(--color-conflict-soft);
  color: var(--color-conflict);
}
.wk-type-badge.type-muted {
  background: var(--color-surface-sunken);
  color: var(--color-body);
}
.wk-cat-badge {
  padding: 2px 9px;
  border: 1px solid var(--color-line);
  border-radius: 6px;
  background: var(--color-surface-subtle);
  color: var(--color-muted);
  font-size: 13.5px;
  line-height: 1.45;
}

.wk-title {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  color: var(--color-text);
  letter-spacing: -0.015em;
}
/* 标题后的「（数据合成）」括注：只在本词条 demo_data 为真时出现，颜色跟标题同色但降一档字重与字号，不抢标题。 */
.wk-title-note {
  font-size: 13.5px;
  font-weight: 400;
  color: var(--color-muted);
}

/* 状态标签：原来紧贴标题，现在单独一行。 */
.wk-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}
/* 顶栏紧凑横向元信息行：节省首屏纵向空间。 */
.wk-sub {
  display: flex;
  flex-direction: row;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 18px;
  margin: 8px 0 0 0;
  font-size: 13.5px;
  color: var(--color-text);
}
.wk-sub-item {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  min-width: 0;
}
.wk-sub-key {
  flex: 0 0 auto;
  font-size: 13.5px;
  font-weight: 500;
  color: var(--color-muted);
}
/* 三行取值统一成同一种样式：都是正文字体、黑色、可换行。 */
.wk-sub-val {
  min-width: 0;
  word-break: break-all;
  font-variant-numeric: tabular-nums;
}

.wk-tag {
  display: inline-block;
  padding: 1px 9px;
  border: 0;
  border-radius: 999px;
  background: var(--color-info-soft);
  color: var(--color-info);
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1.6;
  white-space: nowrap;
}

.wk-toolbar {
  display: flex;
  align-items: center;
  gap: 8px 12px;
  flex-wrap: wrap;
  margin-top: 14px;
}

.wk-tool-group {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.wk-tool-right {
  margin-left: auto;
}

/* ── 页内模块快速定位条 ── */
.wk-sec-nav {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
  padding: 8px 24px;
  border-bottom: 1px solid var(--color-line);
  background: rgba(248, 250, 252, 0.96);
  overflow-x: auto;
  scrollbar-width: thin;
}

.wk-sec-nav-label {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-muted);
  white-space: nowrap;
  flex-shrink: 0;
}

.wk-sec-nav-list {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-wrap: nowrap;
}

.wk-sec-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 10px;
  border: 1px solid var(--color-line);
  border-radius: 999px;
  background: var(--color-panel);
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
  transition: border-color 0.14s, background 0.14s, color 0.14s;
}

.wk-sec-pill:hover {
  border-color: var(--color-line-strong);
  color: var(--color-accent);
  background: var(--color-panel);
}

.wk-sec-pill.is-tier-action {
  border-color: var(--color-line);
  background: var(--color-info-soft);
  color: var(--color-info);
}

.wk-sec-pill.is-tier-boundary {
  border-style: dashed;
  background: var(--color-surface-sunken);
  color: var(--color-muted);
}

.wk-sec-pill.is-active {
  border-color: var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-accent);
  font-weight: 650;
  box-shadow: var(--shadow-xs);
}

.wk-sec-count {
  padding: 0 6px;
  border-radius: 999px;
  background: rgba(15, 23, 42, 0.06);
  color: inherit;
  font-size: 13.5px;
}

.wk-field {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-width: 0;
}

.wk-field-label {
  font-size: 13.5px;
  color: var(--color-muted);
  white-space: nowrap;
  flex-shrink: 0;
}

.wk-select {
  flex: 1;
  min-width: 0;
  width: 100%;
  max-width: 100%;
  padding: 5px 10px;
  border: 1px solid var(--color-line-strong);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-text);
  box-shadow: var(--shadow-xs);
  font-family: inherit;
  font-size: 13.5px;
  transition: border-color 0.15s, box-shadow 0.15s;
}

.wk-select:focus-visible {
  outline: none;
  border-color: var(--color-line-strong);
  box-shadow: var(--shadow-card);
}

.wk-btn {
  padding: 5px 14px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: var(--color-accent);
  color: #ffffff;
  box-shadow: var(--shadow-xs);
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 600;
  text-decoration: none;
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.15s, border-color 0.15s, color 0.15s;
}

.wk-btn:hover:not(:disabled) {
  background: var(--color-accent-hover);
  color: #ffffff;
}

.wk-btn:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}

/* 禁用态只降透明度、不改文字色（蓝底压灰字对比度极差），与 .mp-btn:disabled 一致 */
.wk-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* 返回关系图是**次级**操作：中性白底描边按钮，不与主操作抢同一个饱和蓝。 */
.wk-btn-ghost {
  background: var(--color-panel);
  color: var(--color-body);
  border-color: var(--color-line-strong);
  font-weight: 500;
}
.wk-btn-ghost:hover:not(:disabled) {
  border-color: var(--color-line-strong);
  background: var(--color-surface-subtle);
  color: var(--color-accent);
}

.wk-hint-inline {
  margin: 10px 0 0;
  font-size: 13.5px;
  color: var(--color-muted);
}

.wk-code {
  padding: 1px 6px;
  border: 1px solid var(--color-line);
  border-radius: 5px;
  background: var(--color-surface-subtle);
  color: var(--color-body);
  font-family: var(--font-mono);
  font-size: 13.5px;
  word-break: break-all;
}

.wk-mono {
  font-family: var(--font-mono);
  font-size: 13.5px;
  word-break: break-all;
}

/* ── 内容区 ── */
.wk-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 14px 28px 28px;
}

.wk-loading {
  margin: 0;
  font-size: 13.5px;
  color: var(--color-text);
}

/* 窄屏分步切换：页面级切换栏（不是卡片里的小控件） */
.wk-cols {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.wk-col {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

.wk-card {
  display: flex;
  flex-direction: column;
  padding: 0;
  background: var(--color-panel);
  border: 1px solid var(--color-line);
  border-radius: 14px;
  box-shadow: var(--shadow-card);
  scroll-margin-top: 12px;
}

.wk-card-error {
  gap: 10px;
  padding: 16px 18px;
  border-color: var(--color-line);
}

/* 四档功能表面：全部保持纯白/中性细线，无彩色外框 */
.wk-tier-reading {
  background: var(--color-panel);
  border-color: var(--color-line);
  box-shadow: var(--shadow-card);
}

.wk-tier-action {
  background: var(--color-panel);
  border: 1px solid var(--color-line);
  box-shadow: var(--shadow-card);
}

.wk-tier-archive {
  background: var(--color-panel);
  border-color: var(--color-line);
  box-shadow: var(--shadow-xs);
}

.wk-tier-boundary {
  background: var(--color-surface-sunken);
  border: 1px dashed var(--color-line-strong);
  box-shadow: none;
}

.wk-card-band {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
  padding: 12px 18px;
  border-bottom: 1px solid var(--color-line);
  border-radius: 13px 13px 0 0;
  background: var(--color-panel);
}

.wk-card-band.is-action {
  background: var(--color-panel);
  border-bottom-color: var(--color-line);
}

.wk-card-band.is-archive {
  background: var(--color-surface-subtle);
}

.wk-card-band.is-boundary {
  background: rgba(15, 23, 42, 0.04);
  border-bottom-style: dashed;
}

.wk-card-band.is-compact {
  padding: 9px 14px;
}

.wk-band-left {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  min-width: 0;
}

.wk-band-copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.wk-mod-ico {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  border: 0;
  flex-shrink: 0;
  margin-top: 1px;
}

.wk-mod-ico.is-reading {
  background: var(--color-info-soft);
  color: var(--color-info);
}

.wk-mod-ico.is-ok {
  background: var(--color-ok-soft);
  color: var(--color-ok);
}

.wk-mod-ico.is-action {
  background: var(--color-info-soft);
  color: var(--color-accent);
}

.wk-mod-ico.is-archive {
  background: var(--color-panel);
  border: 1px solid var(--color-line);
  color: var(--color-body);
}

.wk-mod-ico.is-boundary {
  background: var(--color-panel);
  border: 1px solid var(--color-line);
  color: var(--color-muted);
}

.wk-card-inner {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px 18px;
}

.wk-card-inner.is-compact {
  padding: 11px 14px;
}

.wk-card-title {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin: 0;
  font-size: 15px;
  font-weight: 650;
  color: var(--color-text);
  letter-spacing: -0.01em;
}

.wk-role-pill {
  padding: 1px 8px;
  border-radius: 6px;
  border: 0;
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1.4;
}

.wk-role-pill.is-reading {
  background: var(--color-surface-subtle);
  color: var(--color-body);
}

.wk-role-pill.is-action {
  background: var(--color-info-soft);
  color: var(--color-info);
}

.wk-role-pill.is-warn {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}

.wk-role-pill.is-archive {
  background: var(--color-panel);
  color: var(--color-muted);
}

.wk-role-pill.is-boundary {
  background: var(--color-panel);
  color: var(--color-muted);
}

.wk-count-pill {
  padding: 0 8px;
  border-radius: 999px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  color: var(--color-body);
  font-size: 13.5px;
  font-weight: 600;
}

.wk-card-note {
  font-size: 13.5px;
  font-weight: 400;
  color: var(--color-muted);
  line-height: 1.5;
}

.wk-meta-foot {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 11px 14px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
}

.wk-meta-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 16px;
  font-size: 13.5px;
  color: var(--color-body);
}

.wk-meta-k {
  font-weight: 600;
  color: var(--color-muted);
  margin-right: 4px;
}

.wk-meta-fold {
  margin-top: 2px;
  background: var(--color-panel);
}

.wk-status-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 10px;
  border-radius: 999px;
  border: 0;
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1.45;
  white-space: nowrap;
}

.wk-status-pill.tone-ok {
  background: var(--color-ok-soft);
  color: var(--color-ok);
}

.wk-status-pill.tone-info {
  background: var(--color-info-soft);
  color: var(--color-info);
}

.wk-status-pill.tone-warn {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}

.wk-status-pill.tone-danger {
  background: var(--color-danger-soft);
  color: var(--color-danger);
}

.wk-status-pill.tone-muted {
  background: var(--color-surface-sunken);
  color: var(--color-body);
}

.wk-dim-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.wk-dim-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 10px;
  padding: 9px 12px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
}

.wk-dim-label {
  font-size: 13.5px;
  font-weight: 500;
  color: var(--color-body);
}

.wk-kv.wk-kv-extra {
  grid-template-columns: minmax(0, 1fr);
  gap: 2px;
  padding-top: 10px;
  border-top: 1px dashed var(--color-line);
}
.wk-kv.wk-kv-extra dt {
  margin-top: 6px;
  font-weight: 600;
}
.wk-kv.wk-kv-extra dt:first-child {
  margin-top: 0;
}
.wk-kv.wk-kv-extra dd {
  line-height: 1.65;
}

.wk-summary-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.wk-summary-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 11px;
  border: 1px solid var(--color-line);
  border-radius: 9px;
  background: var(--color-surface-subtle);
}

.wk-summary-k {
  font-size: 13.5px;
  color: var(--color-muted);
}

.wk-summary-v {
  font-size: 15px;
  font-weight: 650;
  color: var(--color-text);
}

.wk-rel-pill {
  padding: 1px 9px;
  border: 0;
  border-radius: 6px;
  background: var(--color-info-soft);
  color: var(--color-info);
  font-size: 13.5px;
  font-weight: 600;
}

.wk-sub-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 14px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
}

.wk-run-meta-pill {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  padding: 2px 8px;
  border: 1px solid var(--color-line);
  border-radius: 7px;
  background: var(--color-surface-subtle);
  color: var(--color-body);
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1.45;
}

.wk-evidence-toggle {
  align-self: stretch;
  text-align: center;
  margin-top: 4px;
}

.wk-sub-title {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 6px 0 0;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-text);
}

.wk-note {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-body);
}

.wk-note-inline {
  font-size: 13.5px;
  color: var(--color-text);
}

.wk-error-msg {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-danger);
  word-break: break-word;
}

.wk-error-note {
  margin: 0 0 12px;
  padding: 9px 12px;
  border: 0;
  border-radius: 10px;
  background: var(--color-danger-soft);
  color: var(--color-danger);
}

.wk-warn {
  margin: 0 0 12px;
  padding: 9px 12px;
  border: 0;
  border-radius: 10px;
  background: var(--color-warn-soft);
  color: var(--color-text);
}

.wk-warn-tight {
  padding: 5px 8px;
}

.wk-warn-list {
  margin: 0;
  padding-left: 18px;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-warn);
}

.wk-kv {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: 3px 10px;
  margin: 0;
  font-size: 13.5px;
  line-height: 1.7;
}

.wk-kv dt {
  color: var(--color-muted);
}

.wk-kv dd {
  margin: 0;
  color: var(--color-text);
  word-break: break-word;
}

/* 正文：渲染后的 Markdown（`components/wiki/markdown.ts` 产出的受控 HTML）。
   原来是 <pre> + 等宽字体 —— 那让 `#`、`>`、反引号、`|---|` 全裸着，看着像代码。
   现在按本站的排版走：标题蓝色加粗、正文黑色、行距 1.75、表格有边框、
   行内 code 用等宽浅底。不再用等宽字体、不再 white-space: pre-wrap，
   也不再加 max-height 内部滚动（一份文档应该有文档的样子，而不是一个代码框）。

   **所有后代选择器都要走 `:deep()`**：这个 <style> 是 scoped，而 scoped 的实现是给
   模板里的元素加 `data-v-…` 属性；`v-html` 注入的节点**不带**那个属性，于是
   `.wk-md h3` 会被编译成 `.wk-md h3[data-v-…]` 而一条都匹配不上 —— 实测第一版就是
   这样：文字换行对了，但标题不蓝、表格没边框、列表没圆点。`:deep()` 让后代不受
   scope 约束，而容器 `.wk-md` 本身仍然受（不会外溢到别处）。 */
.wk-md {
  margin: 0 0 2px;
  color: var(--color-text);
  font-family: inherit;
  font-size: 13.5px;
  line-height: 1.75;
  word-break: break-word;
}

.wk-md :deep(h3),
.wk-md :deep(h4),
.wk-md :deep(h5) {
  margin: 18px 0 8px;
  color: var(--color-text);
  font-weight: 700;
  line-height: 1.5;
}

.wk-md :deep(> :first-child) {
  margin-top: 0;
}

.wk-md :deep(h3) {
  font-size: 16px;
}

.wk-md :deep(h4) {
  font-size: 15px;
}

.wk-md :deep(h5) {
  font-size: 13.5px;
}

.wk-md :deep(p) {
  margin: 0 0 10px;
  color: var(--color-text);
  line-height: 1.75;
}

.wk-md :deep(ul),
.wk-md :deep(ol) {
  margin: 0 0 10px;
  padding-left: 22px;
}

.wk-md :deep(ul) {
  list-style: disc;
}

.wk-md :deep(ol) {
  list-style: decimal;
}

.wk-md :deep(li) {
  margin: 2px 0;
  color: var(--color-text);
  line-height: 1.75;
}

/* 列表项里的嵌套块（正文把表格挂在证据项下面）。 */
.wk-md :deep(.wkm-li-child > :first-child) {
  margin-top: 6px;
}

.wk-md :deep(.wkm-li-child > :last-child) {
  margin-bottom: 0;
}

.wk-md :deep(blockquote) {
  margin: 0 0 12px;
  padding: 2px 0 2px 12px;
  border-left: 2px solid var(--color-line);
  color: var(--color-muted);
  font-size: 13.5px;
  line-height: 1.7;
}

.wk-md :deep(blockquote p) {
  margin: 0;
  color: var(--color-muted);
  font-size: 13.5px;
  line-height: 1.7;
}

.wk-md :deep(code) {
  padding: 0 5px;
  border: 1px solid var(--color-line);
  border-radius: 5px;
  background: var(--color-surface-subtle);
  color: var(--color-text);
  font-family: var(--font-mono);
  font-size: 13.5px;
}

.wk-md :deep(table) {
  margin: 4px 0 12px;
  border-collapse: collapse;
  border: 1px solid var(--color-line);
  font-size: 13.5px;
}

.wk-md :deep(th),
.wk-md :deep(td) {
  padding: 5px 12px;
  border: 1px solid var(--color-line);
  text-align: left;
  vertical-align: top;
  line-height: 1.7;
}

.wk-md :deep(thead th) {
  background: var(--color-surface-subtle);
  color: var(--color-text);
  font-weight: 700;
  white-space: nowrap;
}

.wk-md :deep(strong) {
  font-weight: 700;
}

/* 正文里的引用编号 [1]（与下方 citations 是同一套编号）：通过事件委托触发悬停摘录与点击定位，
   不使用 # 锚点（避免 hash 路由跳走）。 */
.wk-md :deep(.wkm-marker) {
  color: var(--color-accent);
  font-variant-numeric: tabular-nums;
}
.wk-md :deep(.wkm-marker.is-interactive) {
  display: inline-block;
  padding: 0 3px;
  border-radius: 4px;
  cursor: pointer;
  transition: background 0.15s;
}
.wk-md :deep(.wkm-marker.is-interactive:hover),
.wk-md :deep(.wkm-marker.is-interactive:focus-visible) {
  background: var(--color-info-soft);
  text-decoration: underline;
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}
.wk-cite-pop {
  position: fixed;
  z-index: 60;
  width: min(340px, calc(100vw - 24px));
  padding: 11px 13px;
  border: 1px solid var(--color-line-strong);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.98);
  box-shadow: var(--shadow-popover);
  pointer-events: none;
  font-size: 13.5px;
  line-height: 1.55;
}
.wk-cite-pop-head {
  margin: 0 0 4px;
  display: flex;
  align-items: baseline;
  gap: 6px;
  color: var(--color-text);
  overflow-wrap: anywhere;
}
.wk-cite-pop-head strong {
  color: var(--color-accent);
  font-family: var(--font-mono);
}
.wk-cite-pop-body {
  margin: 0;
  color: var(--color-body);
  white-space: pre-line;
}
.wk-cite-pop-foot {
  margin: 6px 0 0;
  font-size: 13.5px;
  color: var(--color-muted);
}
.wk-locate-btn {
  margin-left: 6px;
  padding: 2px 9px;
  border: 1px solid var(--color-line);
  border-radius: 6px;
  background: var(--color-panel);
  color: var(--color-accent);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.wk-locate-btn:hover {
  border-color: var(--color-line-strong);
  background: var(--color-surface-subtle);
}
.wk-evidence-cards {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.wk-view-tabs {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 3px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
}
.wk-view-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 12px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.wk-view-tab[aria-selected='true'] {
  background: var(--color-panel);
  border-color: var(--color-line-strong);
  color: var(--color-accent);
  font-weight: 600;
  box-shadow: var(--shadow-xs);
}
.wk-tab-count {
  padding: 0 7px;
  border-radius: 999px;
  background: var(--color-info-soft);
  color: var(--color-accent);
  font-size: 13.5px;
  font-variant-numeric: tabular-nums;
}
.wk-relations-stage {
  max-width: 1240px;
  margin: 0 auto;
}
.wk-card-head-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
}

.wk-cite-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 12px;
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: 13.5px;
}

.wk-cite-btn {
  margin-right: 5px;
  padding: 1px 7px;
  border: 0;
  border-radius: 6px;
  background: var(--color-accent-soft);
  color: var(--color-accent);
  font-family: var(--font-mono);
  font-size: 13.5px;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}
.wk-cite-btn:hover {
  background: var(--color-accent);
  color: #ffffff;
}

.wk-cite-btn:focus-visible {
  outline: 2px solid var(--color-accent);
  outline-offset: 1px;
}

.wk-linkbtn {
  padding: 0;
  border: 0;
  background: none;
  color: var(--color-accent);
  font-family: inherit;
  font-size: 13.5px;
  text-decoration: underline;
  cursor: pointer;
  word-break: break-all;
}

.wk-linkbtn:focus-visible {
  outline: 2px solid var(--color-accent);
  outline-offset: 1px;
}

.wk-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.wk-list-item {
  padding: 10px 12px;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-panel);
  box-shadow: var(--shadow-xs);
  outline: none;
}

/* 被 focusEvidence 定位到的证据：焦点环 + 底色，键盘用户也能看出"跳到哪一条" */
.wk-list-item:focus-visible {
  border-color: var(--color-line-strong);
  box-shadow: var(--shadow-card);
}

.wk-list-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
  margin: 0;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-text);
}

.wk-list-sub {
  font-size: 13.5px;
  font-weight: 400;
  color: var(--color-text);
}

/* 证据条目：种类标签压小、技术信息折叠区。 */
.wk-ev-kind {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-accent);
}
/* 折叠区统一语汇（与全站其它页的 <details> 一致）：浅底 + 中性灰 summary + ▸/▾ 指示。 */
.wk-ev-tech {
  margin-top: 10px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
  font-size: 13.5px;
  color: var(--color-body);
}
.wk-ev-tech > summary {
  padding: 8px 12px;
  cursor: pointer;
  color: var(--color-muted);
  font-weight: 500;
  list-style: none;
}
.wk-ev-tech > summary::-webkit-details-marker {
  display: none;
}
.wk-ev-tech > summary::before {
  content: '▸ ';
  font-size: 13.5px;
}
.wk-ev-tech[open] > summary::before {
  content: '▾ ';
}
.wk-ev-tech > summary:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}
.wk-ev-tech[open] > summary {
  border-bottom: 1px solid var(--color-line);
  margin-bottom: 10px;
}
.wk-ev-tech[open] {
  padding-bottom: 12px;
}
.wk-ev-tech > p,
.wk-ev-tech > ul,
.wk-ev-tech .wk-kv {
  padding-left: 14px;
  padding-right: 14px;
}
.wk-ev-tech .wk-kv {
  margin-top: 6px;
  word-break: break-all;
}
/* 引用原文用 Markdown 渲染后，外边距由这里接管（原来是 <blockquote> 的默认缩进）。 */
.wk-md-quote {
  margin: 6px 0 0;
  padding-left: 12px;
  border-left: 2px solid var(--color-line);
}

.wk-quote {
  margin: 6px 0 0;
  padding-left: 9px;
  border-left: 2px solid var(--color-line);
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-body);
  white-space: pre-wrap;
  word-break: break-word;
}

.wk-assertions {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.wk-assertion {
  padding: 12px 14px;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-surface-subtle);
  box-shadow: var(--shadow-xs);
}

.wk-assertion-head {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0 0 10px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--color-line);
}

.wk-assertion-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.wk-assertion-metric {
  font-size: 15px;
  font-weight: 650;
  color: var(--color-text);
}

.wk-assertion-value {
  align-self: flex-start;
  padding: 3px 10px;
  border: 1px solid var(--color-line);
  border-radius: 7px;
  background: var(--color-panel);
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-text);
}

/* 错误摘要三种形状：用柔和语义底色与字重区分，无彩色边框 */
.wk-errline {
  margin: 0;
  padding: 6px 10px;
  border: 0;
  border-radius: 8px;
  background: var(--color-surface-subtle);
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-body);
  word-break: break-word;
}

.wk-errline.is-error {
  background: var(--color-danger-soft);
  color: var(--color-danger);
  font-weight: 600;
}

.wk-errline.is-none {
  background: var(--color-ok-soft);
  color: var(--color-ok);
}

.wk-errline.is-missing {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}

.wk-timeline {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.wk-event {
  display: flex;
  gap: 8px;
  padding: 3px 0;
  font-size: 13.5px;
  line-height: 1.6;
}

.wk-event-mark {
  width: 12px;
  flex-shrink: 0;
  text-align: center;
  color: var(--color-muted);
}

/* 错误事件的视觉权重**不得低于**普通事件：它加粗、加左侧记号 */
.wk-event.is-error .wk-event-mark {
  color: var(--color-danger);
  font-weight: 700;
}

.wk-event-body {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 8px;
  min-width: 0;
}

.wk-event-type {
  color: var(--color-text);
}

.wk-event.is-error .wk-event-type {
  color: var(--color-danger);
  font-weight: 600;
}

.wk-event-meta {
  color: var(--color-text);
}

.wk-event-error {
  color: var(--color-danger);
  font-weight: 600;
}

.wk-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}

/* 可点的证据胶囊：浅底 + 同色深字（与全站徽标同一套语义色）。 */
.wk-chip {
  padding: 1px 11px;
  border: 1px solid transparent;
  border-radius: 999px;
  background: var(--color-info-soft);
  color: var(--color-info);
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  cursor: pointer;
}

.wk-chip:hover {
  background: rgba(29, 78, 216, 0.14);
}

.wk-chip:focus-visible {
  outline: 2px solid var(--color-accent);
  outline-offset: 1px;
}

.wk-folds {
  margin-top: 10px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
  font-size: 13.5px;
  color: var(--color-body);
}

.wk-folds > summary {
  padding: 8px 12px;
  cursor: pointer;
  color: var(--color-muted);
  font-weight: 500;
  list-style: none;
}
.wk-folds > summary::-webkit-details-marker {
  display: none;
}
.wk-folds > summary::before {
  content: '▸ ';
  font-size: 13.5px;
}
.wk-folds[open] > summary::before {
  content: '▾ ';
}
.wk-folds > summary:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}
.wk-folds[open] > summary {
  border-bottom: 1px solid var(--color-line);
  margin-bottom: 10px;
}
.wk-folds[open] {
  padding-bottom: 12px;
}
.wk-folds > p,
.wk-folds > ul,
.wk-folds .wk-kv {
  padding-left: 14px;
  padding-right: 14px;
}

.wk-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 2px;
}

/* 窄屏：分步切换本身就是响应式布局，正文与关系图各占一步；这里只收一下留白 */
@media (max-width: 1100px) {
  .wk-head {
    padding: 12px 16px 8px;
  }
  .wk-body {
    padding: 12px 16px 22px;
  }
  .wk-select {
    max-width: 220px;
  }
}
.reader-primary,.reader-aside{min-width:0;display:flex;flex-direction:column;gap:14px}.wk-center{background:white;min-width:0}.wk-head{padding:16px 24px}.wk-head .wk-title{font-size:clamp(18px,1.5vw,22px);line-height:1.4}.wk-hint-inline{display:none}.wk-body{min-width:0}.wk-card{overflow-wrap:anywhere}.wk-select{max-width:100%;min-width:0}.wk-field{min-width:0}
@container (min-width: 850px){[data-testid="detail-column"]{display:grid;grid-template-columns:minmax(0,1fr) minmax(300px,32%);align-items:start;gap:24px}.wk-body{background:var(--color-surface-subtle)}}
@media(max-width:899px){.wk-head{padding:10px 12px}.wk-head .wk-title{max-height:4em;overflow:auto}.wk-sub{display:none}.wk-body{padding:10px}}
</style>
