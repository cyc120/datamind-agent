/**
 * 逐字生成的**草稿**：先给用户看到字在出来，**最终答案一到就整个替换掉**。
 *
 * 为什么要有「草稿」这个状态：服务端的回答在生成后还要过校验/改写，所以**流出来的文字不是最终答案**。
 * 大众应用的做法也是这样：边生成边显示，最后可能被更正式的版本替换。这里把它显式建模成
 * `draft`（草稿）而不是"答案"，并且在界面上**标明未校验**，避免用户把草稿当定论。
 *
 * 事件契约（本模块只认这一种形状，别的**一律忽略**）：
 *
 * ```json
 * {"event_type":"answer.delta","run_id":"run-…","output_summary":{"text_delta":"…"}}
 * ```
 *
 * 三条纪律：
 *
 * 1. **没有 delta 就什么都不发生**：服务端现在还不发这个事件，前端必须保持原样
 *    （这是本模块最要紧的性质——加了它不能改变今天的任何行为）。
 * 2. **草稿永远不是答案**：终态事件（`answer.completed` / `abstained` / `clarification` / `run.failed`）
 *    一到，草稿必须被清掉，正文以终态为准。
 * 3. **有上限且如实说**：草稿超过 `MAX_DRAFT_CHARS` 就只留开头并标记 `truncated`，
 *    不静默无限增长（也不假装截断后的就是全部）。
 */

export interface DeltaEventLike {
  event_type?: string
  output_summary?: { text_delta?: unknown } | null
}

/** 草稿上限：超过就只留开头（最终答案不受影响）。 */
export const MAX_DRAFT_CHARS = 20000

export const DRAFT_LABEL = '生成中（未校验）'
export const DRAFT_NOTE = '这是模型正在生成的草稿：最终答案还要经过校验，可能与这里略有出入。'
export const DRAFT_TRUNCATED_NOTE = '草稿过长，这里只显示开头部分；最终答案不受影响。'

export interface DraftState {
  text: string
  truncated: boolean
}

/** 这次事件带来的增量文本；不是 `answer.delta` 或没有非空增量就返回空串（调用方据此跳过）。 */
export function deltaText(event?: DeltaEventLike | null): string {
  if (!event || event.event_type !== 'answer.delta') return ''
  const delta = event.output_summary?.text_delta
  return typeof delta === 'string' && delta.length > 0 ? delta : ''
}

/** 累加一段增量（纯函数）。超过上限只保留开头，并标记 truncated。 */
export function appendDraft(current: string | null | undefined, delta?: string | null): DraftState {
  const base = typeof current === 'string' ? current : ''
  const piece = typeof delta === 'string' ? delta : ''
  if (!piece) return { text: base, truncated: base.length > MAX_DRAFT_CHARS }
  const combined = base + piece
  if (combined.length <= MAX_DRAFT_CHARS) return { text: combined, truncated: false }
  return { text: combined.slice(0, MAX_DRAFT_CHARS), truncated: true }
}
