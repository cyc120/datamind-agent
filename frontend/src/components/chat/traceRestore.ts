/**
 * 重新加载历史会话时，那次运行的**过程**（思考步骤）怎么办。
 *
 * 事实：`thinking` 只由**实时 SSE** 填（`MainPage` 收到 `event: trace` 就 push），
 * `rebuildMessages` 从不设置它。所以**刷新页面之后，每条回答的「思考过程」都不见了**——
 * 而且是不声不响地不见（模板只写 `v-if="m.thinking && m.thinking.length"`）。
 *
 * 过程并非取不到：`GET /v1/runs/{run_id}/events` 返回同源的 `trace_events`，客户端也早就导出
 * `getEvents()`——**但全仓没有任何地方调用它**（与多轮上文那次同型：能力写了、入口忘了）。
 *
 * 这里只做取舍与措辞，不碰 DOM：
 *
 *   * **按需取**：一次会话可能有 20 轮，进来就为每轮拉一遍事件既慢又没必要；用户想看再取。
 *   * 能取的条件：已经跑完（`done`）、有 `runId`、且当前没有过程数据、也不在读取中。
 *   * 失败要**说清并给退路**（运行记录页同样能看到这次运行），不许静默什么都不显示。
 */

export interface TraceRestoreCandidate {
  status?: string
  runId?: string | null
  thinking?: unknown[] | null
  traceLoading?: boolean
  traceError?: string
}

export const TRACE_LOAD_LABEL = '查看这次运行的过程'
export const TRACE_LOADING_LABEL = '正在读取运行过程…'
/** 按需读取的按钮说明：讲清它为什么不在实时里显示，以及过程本身没有丢。 */
export const TRACE_LOAD_HINT =
  '这次运行的过程没有随会话一起回放；点一下按需读取（与服务端 trace_events 同源），也可以到「运行记录」里看。'

/** 是否该给出「按需读取过程」的入口。 */
export function canLoadTrace(message?: TraceRestoreCandidate | null): boolean {
  if (!message) return false
  if (message.status !== 'done') return false
  if (!message.runId) return false
  if (message.traceLoading) return false
  if (message.traceError) return false
  return !(Array.isArray(message.thinking) && message.thinking.length)
}

/** 读取失败时的措辞：**必须带退路**（运行记录页也看得到这次运行）。 */
export function traceErrorText(reason?: string | null): string {
  const detail = typeof reason === 'string' && reason.trim() ? reason.trim() : '服务端没有给出原因'
  return `读取运行过程失败：${detail}。这次运行仍可在「运行记录」里查看。`
}
