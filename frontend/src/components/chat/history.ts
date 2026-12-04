/**
 * 多轮上下文：把本次会话里**可以安全作为上文**的轮次，裁成服务端契约允许的形状。
 *
 * WHY 这个模块存在：`POST /v1/chat/stream` **早就接受** `history`
 * （`datamind/api.py::_chat_kwargs` → `sql_engine.normalize_history`，并有明确的长度契约），
 * 但前端从来不发送它——于是每个追问（「那 2024 年呢？」）都是在真空里问的，模型看不到上一轮。
 * 这是「后端能力写了、前端入口没接」的典型缺口，也是大众 AI 应用最核心的一条体验。
 *
 * 契约（与 `datamind/sql_engine.py` 的常量逐条对应，测试会跨语言比对）：
 *
 *   * 最多 20 条（`HISTORY_MAX_TURNS`）；
 *   * 单条内容最多 2000 字符（`HISTORY_MAX_ENTRY_CHARS`）；
 *   * 合计最多 8000 字符（`HISTORY_MAX_TOTAL_CHARS`）；
 *   * 每条恰好 `role` / `content` 两个键，`role ∈ {user, assistant}`，`content` 非空白。
 *
 * 超限时**由客户端裁剪**（契约如此规定，服务端对超限直接拒绝、不截断也不静默降级）。
 * 裁剪策略：**保最新**——从最近一轮往前收集，装不下就停，并把「丢了几条 / 截短了几条」
 * 如实报出来（界面上要能解释为什么这回的上下文不完整）。
 *
 * 另一条**语义**上的取舍：只带「正常结束」的回答。失败 / 用户停止 / 空正文的助手消息
 * 不进上文——它们里面是错误提示文本（「这次请求被服务端拒绝…」），当作对话历史喂给模型
 * 只会污染上下文。这是策略，不是契约要求，所以写在注释里而不是靠契约校验。
 */

export const HISTORY_MAX_TURNS = 20
export const HISTORY_MAX_ENTRY_CHARS = 2000
export const HISTORY_MAX_TOTAL_CHARS = 8000

export type HistoryRole = 'user' | 'assistant'

export interface HistoryEntry {
  role: HistoryRole
  content: string
}

/** 只需要这几个字段：界面消息对象里有更多东西，但这里只关心「能不能当上文」。 */
export interface HistorySourceMessage {
  id: string
  role: 'user' | 'assistant'
  content?: string
  /** assistant 的终态；只有 `done` 才进上文 */
  status?: string
}

export interface HistoryPlan {
  history: HistoryEntry[]
  /** 因为上限而**完全没带上**的条目数（越界的更早轮次） */
  droppedEntries: number
  /** 因为单条过长而被**截短**的条目数 */
  truncatedEntries: number
}

function hasText(value: unknown): boolean {
  return typeof value === 'string' && value.trim().length > 0
}

/**
 * 组装本次请求的 `history`。
 *
 * `excludeIds` 用来排掉「本次这一轮」：刚发出的问题（它作为 `question` 单独发送）
 * 与它的助手占位消息。不排掉的话同一个问题会既在 `question` 里又在上文里。
 */
export function buildHistory(
  messages: HistorySourceMessage[] | null | undefined,
  options: { excludeIds?: string[] } = {},
): HistoryPlan {
  const excluded = new Set(options.excludeIds ?? [])
  const list = (Array.isArray(messages) ? messages : []).filter(
    (message) => message && !excluded.has(message.id),
  )

  // 先配成**完整且正常**的问答对：只带一问一答都在的消息。
  // 这样失败/停止/空白的回答、以及没有对应问题的孤立回答都不会进上文
  // （它们的内容是错误提示或半截话，当上下文只会污染模型）。
  const pairs: { question: string; answer: string }[] = []
  for (let index = 0; index < list.length; index += 1) {
    const question = list[index]
    if (question.role !== 'user' || !hasText(question.content)) continue
    const answer = list[index + 1]
    if (!answer || answer.role !== 'assistant') continue
    if (answer.status !== 'done' || !hasText(answer.content)) continue
    pairs.push({ question: String(question.content), answer: String(answer.content) })
    index += 1 // 这一对已经收下，别把回答再当成问题看一遍
  }

  const picked: HistoryEntry[] = []
  let total = 0
  let truncated = 0
  let dropped = 0
  // 从最近一对往前收：上文的价值集中在最近几轮，装不下时先舍更早的。
  // **整对收**：宁可少带一对，也不带出「有回答没提问」的残缺上下文。
  for (let index = pairs.length - 1; index >= 0; index -= 1) {
    const question = clip(pairs[index].question)
    const answer = clip(pairs[index].answer)
    const size = question.text.length + answer.text.length
    if (picked.length + 2 > HISTORY_MAX_TURNS || total + size > HISTORY_MAX_TOTAL_CHARS) {
      // 这一对装不下：它以及更早的都没带上（每对 2 条，如实计数）
      dropped += 2 * (index + 1)
      break
    }
    total += size
    if (question.wasTruncated) truncated += 1
    if (answer.wasTruncated) truncated += 1
    picked.push({ role: 'assistant', content: answer.text }, { role: 'user', content: question.text })
  }
  picked.reverse() // 交回给服务端时必须是时间正序
  return { history: picked, droppedEntries: dropped, truncatedEntries: truncated }
}

/** 单条裁剪到契约上限（超长时保留开头：契约要求客户端自己裁剪并承担语义后果）。 */
function clip(text: string): { text: string; wasTruncated: boolean } {
  if (text.length <= HISTORY_MAX_ENTRY_CHARS) return { text, wasTruncated: false }
  return { text: text.slice(0, HISTORY_MAX_ENTRY_CHARS), wasTruncated: true }
}

/** 上文被裁剪时如实说出来的话；什么都没裁时返回空串（不制造噪音）。 */
export function historyNotice(plan: HistoryPlan | null | undefined): string {
  const dropped = plan?.droppedEntries ?? 0
  const truncated = plan?.truncatedEntries ?? 0
  const kept = plan?.history?.length ?? 0
  if (!dropped && !truncated) return ''
  const parts: string[] = [`本次只带了最近 ${kept} 条上文`]
  if (dropped) parts.push(`更早的 ${dropped} 条因长度上限没有带上（这部分内容本次回答看不到）`)
  if (truncated) parts.push(`其中 ${truncated} 条过长被截短`)
  return `${parts.join('；')}。`
}
