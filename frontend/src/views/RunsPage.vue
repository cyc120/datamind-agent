<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import SideNav from '../components/SideNav.vue'
import AppIcon from '../components/ui/AppIcon.vue'
import { getEvents, getRun, listRuns } from '../api/client'
import type { RunDetail, RunSummary, SqlResult } from '../api/types'
import { canRetryDetail, canRetryList, RUN_NOT_FOUND_CODE } from '../components/runs/runRetry'
import { needsRunNavigation, runRoute } from '../components/runs/runUrl'
import { displayRowsFor, OFF_PAGE_NOTE } from '../components/runs/offPageSelection'
import { runStatusText, runStatusTone } from '../components/runs/runStatus'
import { contextFact, elapsedFact, snapshotFact, verificationFact } from '../components/chat/answerFacts'
import { citationOcrState } from '../components/chat/citationHonesty'
import { copyPlainText } from '../components/chat/clipboard'

/**
 * 运行记录（历史问答）。
 *
 * WHY 独立一页：侧边栏一直有「运行记录」入口，但它从落地页改版起就指向旧版的
 * `/#runs` —— 新前端没有这条路由，点进去是**白屏**。后端 `GET /v1/runs` 其实
 * 一直都在（750+ 条真实历史），前端也早就导出了 `listRuns()`，只是没有任何组件调用它。
 *
 * 两条必须如实呈现的事实：
 *   1. `conversation_id` 为 null 是**正常历史状态**，不是错误。会话功能上线之前的
 *      run 从未写过这一列，UI 说「未归属会话」而不是替它猜一个会话；
 *   2. `GET /v1/runs` 属于公开读前缀，页面上不显示任何凭据类字段。
 */

const PAGE_SIZE = 30

const router = useRouter()
const route = useRoute()

const runs = ref<RunSummary[]>([])
const loading = ref(false)
const loadingMore = ref(false)
const hasMore = ref(false)
const error = ref('')
/** 详情失败的错误码：`RUN_NOT_FOUND` 不给重试（记录就是不存在，再读一次也是一样）。 */
const detailErrorCode = ref('')

const selectedId = ref<string | null>(null)
const detail = ref<RunDetail | null>(null)
const detailLoading = ref(false)
const detailError = ref('')
/**
 * 终态事件里的 `output_summary`（执行事实的真来源）。
 *
 * `GET /v1/runs/{id}` **不返回** `sql_result`/`turns_used`（实测只有 run_id/status/answer/
 * confidence_level/conversation_id/时间/plan/versions），所以只靠它取不到「语义校验、数据快照、
 * 耗时、上文」；这些字段在 `GET /v1/runs/{id}/events` 的终态事件里——聊天页的「刷新后取回思考过程」
 * 用的也是这个接口。
 */
const detailResult = ref<Record<string, any> | null>(null)
const detailResultError = ref('')


/** confidence_level 的中文说法：后端给的是 high / medium / insufficient 这类英文值。 */
const CONFIDENCE_TEXT: Record<string, string> = {
  high: '高',
  medium: '中',
  low: '低',
  insufficient: '证据不足',
}

function confidenceText(level?: string | null): string {
  if (!level) return '—'
  return CONFIDENCE_TEXT[level] ?? level
}


/**
 * 跳到工作台并选中这条 run 所属的会话（MainPage 的 `?session=` 深链）。
 *
 * 为什么不把行里那个「会话 xxx」徽章本身做成链接：整行是 `<button>`（点开详情），
 * `<button>` 里不能再嵌 `<a>` —— 那是非法 HTML，点链接还会连带触发整行的 open()。
 * 所以入口放在展开后的详情里，语义也更清楚：「打开这条 run 归属的那个会话」。
 */
function openSession(conversationId: string): void {
  void router.push({ path: '/app', query: { session: conversationId } })
}

/** 后端给的是带时区的 ISO 串，直接交给浏览器按本机时区渲染。 */
function whenText(iso?: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

async function load(offset = 0): Promise<void> {
  const first = offset === 0
  if (first) loading.value = true
  else loadingMore.value = true
  try {
    const res = await listRuns({ limit: PAGE_SIZE, offset })
    const rows = Array.isArray(res?.runs) ? res.runs : []
    runs.value = first ? rows : [...runs.value, ...rows]
    hasMore.value = !!res?.has_more
    error.value = ''
  } catch (e: any) {
    if (first) runs.value = []
    hasMore.value = false
    error.value = e?.message || '运行记录加载失败'
  } finally {
    loading.value = false
    loadingMore.value = false
  }
}

/** 详情读取：抽出来是因为它有两个入口——点行（open）与失败后的「重试」。
 *  `open` 有**开关**语义（再点同一行是收起），重试不能走它，否则重试会变成收起。 */
async function loadDetail(runId: string): Promise<void> {
  selectedId.value = runId
  detail.value = null
  detailError.value = ''
  detailErrorCode.value = ''
  detailResult.value = null
  detailResultError.value = ''
  detailLoading.value = true
  try {
    detail.value = await getRun(runId)
    // 执行事实单独取：**它的失败不算「这条运行读不到」**，所以另存一个错误，别污染 detailError
    try {
      const events = await getEvents(runId)
      const terminal = (events?.events ?? []).filter(
        (event: { output_summary?: Record<string, any> }) => event?.output_summary,
      ).pop()
      detailResult.value = terminal?.output_summary ?? null
    } catch (e: any) {
      detailResultError.value = e?.message || '读取运行过程失败'
    }
  } catch (e: any) {
    detailErrorCode.value = typeof e?.errorCode === 'string' ? e.errorCode : ''
    detailError.value = e?.errorCode === RUN_NOT_FOUND_CODE
      ? '该运行记录不存在'
      : (e?.message || '加载失败')
  } finally {
    detailLoading.value = false
  }
}

/** 选中状态写回地址：刷新不丢详情，也能把「这一次运行」的地址直接发给别人。 */
function syncUrl(runId: string | null): void {
  if (!needsRunNavigation(route.query, runId)) return
  void router.replace(runRoute(runId))
}

async function open(runId: string): Promise<void> {
  if (selectedId.value === runId) {
    selectedId.value = null
    detail.value = null
    detailError.value = ''
    detailErrorCode.value = ''
    syncUrl(null)
    return
  }
  await loadDetail(runId)
  syncUrl(runId)
}

/**
 * 这条运行**产出了什么**：查询语句与引用。
 *
 * 审计面此前只有元信息 + 回答正文——一个「运行记录」看不到它跑了什么查询、引了哪些材料，
 * 得跳到会话里看。数据其实已经在手上（`detailResult` 就是终态事件），所以这里直接渲染：
 * 查询（可滚动的代码块 + 行数/数据源）与引用（编号 + 标题 + 页码，OCR 未核验的沿用聊天页的标记）。
 */
const detailSql = computed(() => {
  const sql = detailResult.value?.sql_result as SqlResult | undefined
  const text = typeof sql?.sql === 'string' ? sql.sql.trim() : ''
  return text ? sql : null
})

const detailCitations = computed(() => {
  const cites = detailResult.value?.rag_result?.citations
  return Array.isArray(cites) ? cites : []
})

/** 引用条目的页码：起止相同就写一个页码，否则写区间；都没有就不写。 */
function pageText(citation: { page_start?: unknown; page_end?: unknown }): string {
  const start = Number(citation?.page_start)
  const end = Number(citation?.page_end)
  if (!Number.isFinite(start)) return ''
  if (!Number.isFinite(end) || end === start) return `第 ${start} 页`
  return `第 ${start}-${end} 页`
}

/**
 * 详情里的事实与聊天页**同一批**（同一个模块算措辞）：审计面不该比聊天面少说
 * ——「这条运行的指标口径验证过没有、基于哪份快照、算了多久」在两边必须一致。
 * 这里拿不到客户端的 `historySent`，所以 `turns_used = 0` 时不显示（与聊天页同一条纪律）。
 */
/**
 * 这次运行**自己的**错误码（「拒答/失败」的原因就在这里，别只给状态词）。
 *
 * ⚠️ 与上面的 `detailErrorCode` 是两件事，别混：那个是**读取运行记录失败**时的错误码
 * （决定要不要给重试），这个是**运行本身**的 `error_code`（决定为什么拒答/失败）。
 * 名字混过一次，是 `vite build` 抓出来的（`tsc --noEmit` 不检查 `.vue`）。
 */
const runOwnErrorCode = computed(() => {
  const code = detailResult.value?.error_code
  return typeof code === 'string' && code.trim() ? code : ''
})

const detailFacts = computed(() => {
  const d = detailResult.value
  if (!d) return []
  const sql = d.sql_result as SqlResult | undefined
  const industrial = d.industrial_result as { elapsed_ms?: number } | undefined
  const ragMs = (d.rag_result as { elapsed_ms?: number } | undefined)?.elapsed_ms
  const facts = [
    sql ? snapshotFact(sql) : { tone: 'none' as const, text: '', title: '' },
    sql ? elapsedFact('sql', sql.elapsed_ms)
      : typeof ragMs === 'number' ? elapsedFact('rag', ragMs)
        : industrial ? elapsedFact('industrial', industrial.elapsed_ms)
          : { tone: 'none' as const, text: '', title: '' },
    sql ? verificationFact(sql) : { tone: 'none' as const, text: '', title: '' },
    contextFact(undefined, d.turns_used),
  ]
  return facts.filter((fact) => fact.text !== '')
})

/** 列表要渲染的行：选中项不在已加载行里时补一条**合成行**，否则详情会「无处可渲染」。 */
const displayRows = computed(() => displayRowsFor(runs.value, selectedId.value, detail.value))
const offPageNote = OFF_PAGE_NOTE

/** 列表失败后的重试（首次加载失败时「加载更多」是隐藏的，此前没有任何重试入口）。 */
function retryList(): void {
  void load(0)
}

/** 详情失败后的重试：不做开关，直接重读当前这条。 */
function retryDetail(): void {
  if (selectedId.value) void loadDetail(selectedId.value)
}

const detailRetryable = computed(() => canRetryDetail(detailErrorCode.value, !!selectedId.value))

function backToChat(): void {
  void router.push('/app')
}

/**
 * 站内深链：`/#/runs?run=<run_id>`（聊天里失败的那条消息会指过来）。
 *
 * WHY 要处理它：失败消息上的「查看运行记录」如果只是把用户丢到这一页的顶部，
 * 用户还得在 750+ 条历史里自己找那一次运行——那等于没有入口。所以按 query 直接打开详情；
 * 详情接口按 id 取数，**不要求**那条运行已经在本页列表里（也不改列表的加载分页）。
 */
function openFromQuery(): void {
  const raw = route.query.run
  const value = Array.isArray(raw) ? raw[0] : raw
  if (typeof value !== 'string' || !value.trim()) return
  if (selectedId.value === value) return
  void open(value.trim())
}

const sqlCopyState = ref<{ ok: boolean; text: string } | null>(null)
let sqlCopyTimer: number | null = null

function clearSqlCopy(): void {
  if (sqlCopyTimer !== null) {
    window.clearTimeout(sqlCopyTimer)
    sqlCopyTimer = null
  }
  sqlCopyState.value = null
}

async function copyDetailSql(): Promise<void> {
  const sql = detailSql.value?.sql ?? ''
  if (!sql) return
  clearSqlCopy()
  const outcome = await copyPlainText(sql)
  sqlCopyState.value = outcome
  if (outcome.ok) {
    sqlCopyTimer = window.setTimeout(() => {
      sqlCopyTimer = null
      sqlCopyState.value = null
    }, 2000)
  }
}

function onRunsKeydown(event: KeyboardEvent): void {
  if (event.key !== 'Escape' || !selectedId.value) return
  const target = event.target as HTMLElement | null
  if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return
  event.preventDefault()
  void open(selectedId.value)
}

onMounted(() => {
  void load(0)
  openFromQuery()
  window.addEventListener('keydown', onRunsKeydown)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onRunsKeydown)
  clearSqlCopy()
})

// 已经在本页时再次点深链（同一路由只变 query）也要生效。
watch(() => route.query.run, () => openFromQuery())
watch(selectedId, clearSqlCopy)
</script>

<template>
  <div class="mainpage">
    <SideNav @new-chat="backToChat" />

    <div class="center">
      <header class="topbar">
        <div class="tb-left">
          <span class="tb-title">运行记录</span>
          <span class="tb-note">历史问答：每一次运行的问题、状态与耗时</span>
        </div>
        <button class="tb-action" type="button" :disabled="loading" @click="load(0)">
          <AppIcon name="refresh" :size="14" />
          <span>{{ loading ? '刷新中…' : '刷新' }}</span>
        </button>
      </header>

      <div class="body">
        <p v-if="error" class="run-error" data-testid="runs-error">
          {{ error }}
          <button
            v-if="canRetryList(!!error)"
            type="button"
            class="run-retry"
            data-testid="runs-retry"
            @click="retryList"
          >重试</button>
        </p>

        <p v-if="loading" class="run-hint">正在加载…</p>
        <p v-else-if="!runs.length && !error" class="run-empty" data-testid="runs-empty">
          还没有任何运行记录。回到「问数与问答」提一个问题，这里就会出现。
        </p>

        <ul v-else class="run-list" data-testid="run-list">
          <li v-for="r in displayRows" :key="r.run_id" :class="{ 'is-offpage': r.__offPage }">
            <button
              class="run-row"
              type="button"
              :class="{ 'is-open': selectedId === r.run_id }"
              data-testid="run-row"
              :title="r.question"
              @click="open(r.run_id)"
            >
              <span class="run-when tabular-mono">{{ whenText(r.started_at) }}</span>
              <span class="run-q">{{ r.question }}</span>
              <span class="run-badge" :class="`tone-${runStatusTone(r.status)}`">
                <AppIcon
                  :name="runStatusTone(r.status) === 'ok' ? 'check' : runStatusTone(r.status) === 'bad' ? 'alert' : 'clock'"
                  :size="14"
                />
                <span>{{ runStatusText(r.status) }}</span>
              </span>
              <span v-if="r.__offPage" class="run-owner is-offpage">不在当前页</span>
              <span v-else class="run-owner tabular-mono" :class="{ 'is-null': !r.conversation_id }">
                {{ r.conversation_id ? '会话 ' + r.conversation_id.slice(5, 13) : '未归属会话' }}
              </span>
            </button>
            <p v-if="r.__offPage" class="run-offpage-note" data-testid="run-offpage-note">
              {{ offPageNote }}
            </p>

            <section v-if="selectedId === r.run_id" class="run-detail">
              <p v-if="detailLoading" class="run-hint">正在读取…</p>
              <p v-else-if="detailError" class="run-error" data-testid="run-detail-error">
                {{ detailError }}
                <button
                  v-if="detailRetryable"
                  type="button"
                  class="run-retry"
                  data-testid="run-detail-retry"
                  @click="retryDetail"
                >重试</button>
              </p>
              <template v-else-if="detail">
                <div class="d-row"><span class="d-key">运行 ID</span><code class="d-val">{{ detail.run_id }}</code></div>
                <div class="d-row">
                  <span class="d-key">置信度</span>
                  <span class="d-val">{{ confidenceText(detail.confidence_level) }}</span>
                </div>
                <div v-if="detailResultError" class="d-row">
                  <span class="d-key">执行事实</span>
                  <span
                    class="d-val d-fact is-warn"
                    :title="detailResultError"
                    data-testid="run-fact-error"
                  >读取失败（{{ detailResultError }}）</span>
                </div>
                <div v-if="detailFacts.length" class="d-row">
                  <span class="d-key">执行事实</span>
                  <span class="d-val d-facts">
                    <span
                      v-for="fact in detailFacts"
                      :key="fact.text"
                      class="d-fact"
                      :class="`is-${fact.tone}`"
                      :title="fact.title"
                      data-testid="run-fact"
                    >{{ fact.text }}</span>
                  </span>
                </div>
                <div class="d-row">
                  <span class="d-key">会话归属</span>
                  <code class="d-val">{{ detail.conversation_id || '未归属会话（早于会话功能）' }}</code>
                  <!-- 会话深链入口；见 openSession() 的注释（整行是 button，不能再嵌 a） -->
                  <button
                    v-if="detail.conversation_id"
                    class="d-link"
                    type="button"
                    data-testid="open-session"
                    @click="openSession(detail.conversation_id)"
                  >
                    打开该会话 →
                  </button>
                </div>
                <div v-if="detailSql" class="d-block">
                  <div class="d-key d-key-bar">
                    <span>
                      查询
                      <span class="d-sub">
                        {{ detailSql.row_count }} 行
                        <template v-if="detailSql.source_id"> · {{ detailSql.source_id }}</template>
                      </span>
                    </span>
                    <button
                      type="button"
                      class="d-copy-btn"
                      :class="{ 'is-ok': sqlCopyState?.ok, 'is-bad': sqlCopyState && !sqlCopyState.ok }"
                      @click="copyDetailSql"
                    >
                      <AppIcon :name="sqlCopyState?.ok ? 'check' : 'copy'" :size="14" />
                      <span>{{ sqlCopyState?.text || '复制 SQL' }}</span>
                    </button>
                  </div>
                  <pre class="d-sql" data-testid="run-sql">{{ detailSql.sql }}</pre>
                </div>
                <div v-if="detailCitations.length" class="d-block">
                  <div class="d-key">引用 <span class="d-sub">{{ detailCitations.length }} 条</span></div>
                  <ul class="d-cites" data-testid="run-citations">
                    <li v-for="(c, index) in detailCitations" :key="c.chunk_id || index" class="d-cite">
                      <span class="d-cite-no">[{{ c.number ?? index + 1 }}]</span>
                      <span class="d-cite-title">{{ c.title || c.document_id }}</span>
                      <span v-if="pageText(c)" class="d-cite-page">{{ pageText(c) }}</span>
                      <!-- OCR 未核验的引用要标出来（措辞与聊天页同一处实现） -->
                      <span
                        v-if="citationOcrState(c) === 'ocr'"
                        class="d-cite-ocr"
                        title="这条引用来自未核验的 OCR 文本，可能与原件有出入"
                      >OCR 未核验</span>
                    </li>
                  </ul>
                </div>
                <div v-if="runOwnErrorCode" class="d-row">
                  <span class="d-key">错误码</span>
                  <code class="d-val" data-testid="run-error-code">{{ runOwnErrorCode }}</code>
                </div>
                <div class="d-block">
                  <div class="d-key">回答</div>
                  <p class="d-answer">{{ detail.answer || '（没有回答正文）' }}</p>
                </div>
              </template>
            </section>
          </li>
        </ul>

        <button
          v-if="hasMore && !loading"
          class="run-more"
          type="button"
          :disabled="loadingMore"
          data-testid="runs-more"
          @click="load(runs.length)"
        >
          {{ loadingMore ? '加载中…' : '加载更多' }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 类名统一 run- 前缀：Tailwind v4 的 @layer utilities 会生成同名类，撞上就会
   出现「只声明了部分属性、其余被工具类接管」的怪象（仓库里已出过两次事故）。 */
.mainpage {
  display: flex;
  height: 100vh;
  width: 100vw;
  overflow: hidden;
  background: var(--color-void);
}
.center {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  height: 100%;
  /* 侧栏收缩会改变主区宽度：顶栏/列表按内容宽度收放。 */
  container: runs-page / inline-size;
}
.topbar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 16px;
  min-height: var(--topbar-h);
  padding: 0 var(--page-pad-x);
  background: rgba(255, 255, 255, 0.94);
  border-bottom: 1px solid var(--color-line);
}
.tb-left {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  min-width: 0;
}
.tb-title {
  font-size: 16px;
  font-weight: 600;
  letter-spacing: -0.01em;
  color: var(--color-text);
}
.tb-note {
  font-size: 13.5px;
  color: var(--color-muted);
}
.tb-action {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font: inherit;
  font-size: 13.5px;
  font-weight: 500;
  padding: 6px 14px;
  border-radius: 8px;
  border: 1px solid var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-body);
  cursor: pointer;
  box-shadow: var(--shadow-xs);
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.tb-action:hover:not(:disabled) {
  border-color: var(--color-accent);
  color: var(--color-accent);
  background: var(--color-accent-soft);
}
.tb-action:disabled {
  opacity: 0.6;
  cursor: default;
}
.body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 20px var(--page-pad-x) 40px;
  width: 100%;
  max-width: var(--content-max-data);
  margin: 0 auto;
  box-sizing: border-box;
}
.run-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.run-row {
  display: grid;
  grid-template-columns: 146px minmax(0, 1fr) auto auto;
  align-items: center;
  gap: 12px;
  width: 100%;
  text-align: left;
  font: inherit;
  padding: 11px 15px;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-panel);
  color: var(--color-body);
  cursor: pointer;
  box-shadow: var(--shadow-xs);
  transition: border-color 0.15s, box-shadow 0.15s, background 0.15s;
}
.run-row:hover {
  border-color: var(--color-line-strong);
  box-shadow: var(--shadow-card);
}
.run-row.is-open {
  border-color: var(--color-accent);
  box-shadow: 0 0 0 2px var(--color-accent-soft), var(--shadow-card);
}
.run-when {
  font-size: 13.5px;
  color: var(--color-muted);
  white-space: nowrap;
}
.run-q {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--color-text);
  font-size: 15px;
  font-weight: 500;
}
/* 语义状态胶囊：浅底 + 同色深字 + 图标形状双通道，告别满屏高饱和色块 */
.run-badge {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 13.5px;
  font-weight: 500;
  padding: 2px 10px;
  border-radius: 999px;
  border: 1px solid transparent;
  background: var(--color-surface-sunken);
  color: var(--color-body);
  white-space: nowrap;
}
.run-badge.tone-ok {
  color: var(--color-ok);
  background: var(--color-ok-soft);
}
.run-badge.tone-warn {
  color: var(--color-warn);
  background: var(--color-warn-soft);
}
.run-badge.tone-bad {
  color: var(--color-danger);
  background: var(--color-danger-soft);
  font-weight: 600;
}
.run-badge.tone-muted {
  color: var(--color-muted);
  background: var(--color-surface-sunken);
}
.run-owner.is-offpage {
  color: var(--color-muted);
  font-style: italic;
}
.run-offpage-note {
  margin: 4px 0 0 12px;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--color-muted);
}
.run-owner {
  justify-self: end;
  font-size: 13.5px;
  color: var(--color-muted);
}
.run-owner.is-null {
  opacity: 0.78;
  font-style: italic;
}
.d-sub {
  font-weight: 400;
  color: var(--color-muted);
}
.d-sql {
  margin: 0;
  padding: 10px 12px;
  max-height: 200px;
  overflow: auto;
  font-family: var(--font-mono);
  font-size: 13px;
  line-height: 1.65;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
  border-radius: 10px;
  color: var(--color-text);
  white-space: pre;
}
.d-cites {
  margin: 0;
  padding-left: 0;
  list-style: none;
  font-size: 13.5px;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.d-cite {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
  padding: 6px 10px;
  border-radius: 8px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
}
.d-cite-no {
  font-family: var(--font-mono);
  color: var(--color-accent);
  font-weight: 600;
}
.d-cite-page {
  font-family: var(--font-mono);
  color: var(--color-muted);
}
.d-cite-ocr {
  color: var(--color-warn);
  font-weight: 500;
}
.d-facts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.d-fact {
  display: inline-flex;
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
  font-size: 13.5px;
}
.d-fact.is-ok {
  background: var(--color-ok-soft);
  border-color: rgba(21, 128, 61, 0.22);
  color: var(--color-ok);
}
.d-fact.is-warn {
  background: var(--color-warn-soft);
  border-color: rgba(180, 83, 9, 0.24);
  color: var(--color-warn);
}
.d-fact[title] {
  cursor: help;
}
.run-detail {
  margin: 6px 0 14px;
  padding: 16px 18px;
  border: 1px solid var(--color-line);
  border-radius: 14px;
  background: var(--color-panel);
  box-shadow: var(--shadow-card);
}
.d-row {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 8px;
}
.d-key {
  flex-shrink: 0;
  width: 76px;
  font-size: 13.5px;
  font-weight: 500;
  color: var(--color-muted);
}
.d-val {
  font-size: 14px;
  color: var(--color-text);
  word-break: break-all;
}
.d-row code.d-val {
  font-family: var(--font-mono);
  font-size: 13.5px;
}
.d-link {
  border: 1px solid rgba(29, 78, 216, 0.32);
  border-radius: 8px;
  padding: 4px 12px;
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  color: var(--color-accent);
  background: var(--color-panel);
  cursor: pointer;
  white-space: nowrap;
  transition: border-color 0.15s, background 0.15s, color 0.15s;
}
.d-link:hover {
  border-color: var(--color-accent);
  background: var(--color-accent);
  color: #ffffff;
}
.d-block {
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px dashed var(--color-line);
}
.d-block .d-key {
  width: auto;
  margin-bottom: 7px;
}
.d-key-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.d-copy-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border-radius: 7px;
  border: 1px solid var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-body);
  font-family: inherit;
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.d-copy-btn:hover {
  border-color: var(--color-accent);
  color: var(--color-accent);
}
.d-copy-btn.is-ok {
  border-color: rgba(21, 128, 61, 0.35);
  color: var(--color-ok);
  background: var(--color-ok-soft);
}
.d-copy-btn.is-bad {
  border-color: rgba(190, 18, 60, 0.35);
  color: var(--color-danger);
  background: var(--color-danger-soft);
}
.d-answer {
  margin: 0;
  font-size: 14.5px;
  line-height: 1.78;
  color: var(--color-body);
  white-space: pre-wrap;
}
.run-hint,
.run-empty {
  font-size: 13.5px;
  color: var(--color-muted);
  line-height: 1.7;
  padding: 22px 0;
}
.run-retry {
  margin-left: 8px;
  font: inherit;
  font-size: 13.5px;
  padding: 2px 10px;
  border-radius: 999px;
  border: 1px solid currentColor;
  background: transparent;
  color: inherit;
  cursor: pointer;
}
.run-error {
  font-size: 14px;
  color: var(--color-danger);
  padding: 10px 0;
}
.run-more {
  display: block;
  margin: 18px auto 0;
  font: inherit;
  font-size: 14px;
  font-weight: 500;
  padding: 7px 20px;
  border-radius: 8px;
  border: 1px solid var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-body);
  cursor: pointer;
  box-shadow: var(--shadow-xs);
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.run-more:hover:not(:disabled) {
  border-color: var(--color-accent);
  color: var(--color-accent);
  background: var(--color-accent-soft);
}
.run-more:disabled {
  opacity: 0.6;
  cursor: default;
}

/* 宽屏详情两列：元信息并排，SQL/引用跨列。 */
@container runs-page (min-width: 1000px) {
  .run-detail {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    column-gap: 24px;
    align-content: start;
  }
  .run-detail > .d-block {
    grid-column: 1 / -1;
  }
}
/* 窄宽度下顶栏说明让位给标题与刷新按钮，避免按钮被挤出可视区。 */
@container runs-page (max-width: 760px) {
  .topbar {
    padding: 10px 16px;
    min-height: 48px;
  }
  .tb-note {
    display: none;
  }
}
/* 更窄：记录行退成两行（问题一行，时间/状态/会话一行）。 */
@container runs-page (max-width: 560px) {
  .run-row {
    grid-template-columns: minmax(0, 1fr) auto auto;
    grid-template-areas:
      'q q q'
      'when badge owner';
    row-gap: 6px;
  }
  .run-when {
    grid-area: when;
  }
  .run-q {
    grid-area: q;
  }
  .run-badge {
    grid-area: badge;
  }
  .run-owner {
    grid-area: owner;
  }
}
</style>
