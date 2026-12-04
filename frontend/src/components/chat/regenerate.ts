/**
 * 「重新生成」的**唯一**判定与拒绝理由（纯函数，可被执行判据直接跑）。
 *
 * 大众 AI 应用的常规做法：只允许重新生成**最后一条**回答，而且必须用**原来那次提问的参数**
 * （模式、限定文件）重跑——否则「重新生成」会悄悄变成另一个问题。
 *
 * 本页因此把提问参数记在那条**用户消息**上（`request`）。历史会话是从 `runs` 回放的，
 * 没有这份参数：那时必须**如实拒绝**并说清原因，而不是拿当前模式选择器里的值凑一次
 * ——用户会以为在重跑同一个问题，实际问了别的。
 */

import type { DocumentRef } from '../../api/types'

export interface RegenerateRequest {
  question: string
  mode: string
  documentRefs?: DocumentRef[]
}

export interface RegenerateMessage {
  id: string
  role: 'user' | 'assistant'
  content?: string
  /** 只记在用户消息上：那次提问用的模式与限定文件 */
  request?: RegenerateRequest | null
  /** 那条回答对应的运行（服务端失败时也会有：run.failed 事件带 run_id） */
  runId?: string
  /** 那条回答的运行终态；**网络层失败**时不会有它 */
  runStatus?: string
}

/** 同一个动作在两种处境下要说不同的话：
 *  * 已经跑过一次运行（有 run_id / 终态）→ 「重新生成」；
 *  * 请求根本没跑起来（网络失败、后端未启动）→ 「重试」。
 *  把「重试」写成「重新生成」会让用户以为刚才已经有过一条回答。 */
export function regenerateLabel(message: RegenerateMessage | null | undefined): string {
  const ran = Boolean(message?.runId) || Boolean(message?.runStatus)
  return ran ? '重新生成' : '重试'
}

/** 历史回放没有记录参数时的说明（唯一来源）。 */
export const ASSUMED_PARAMETERS_NOTE =
  '这一问来自历史会话，没有记录当时的模式与限定文件：本次按「自动判断」重跑，检索范围可能与你当时选的不同。'

/** 没有记录模式时的兜底：交给路由按问题本身判断（比拿当前选择器里的值更贴近「重跑这一问」）。 */
export const ASSUMED_MODE = 'auto'

export type RegenerateCheck =
  | { ok: true; request: RegenerateRequest; assumed: boolean; note: string }
  | { ok: false; reason: string }

export const REGENERATE_RUNNING_REASON =
  '正在生成中：先「停止生成」或等它结束，再重新生成。'
export const REGENERATE_NOT_ASSISTANT_REASON = '只能对助手的回答重新生成。'
export const REGENERATE_NOT_LAST_REASON =
  '只能重新生成最后一条回答：更早的回答已经被后来的对话取代，重跑它会让这段对话前后矛盾。'
export const REGENERATE_NO_REQUEST_REASON =
  '这条回答前面没有可用的提问原文（历史记录不完整），无法重新生成。'

/** 找到某条助手消息之前、最近的一条用户消息。 */
function precedingUser(
  messages: RegenerateMessage[],
  index: number,
): RegenerateMessage | null {
  for (let i = index - 1; i >= 0; i -= 1) {
    if (messages[i]?.role === 'user') return messages[i]
  }
  return null
}

export function regenerateSource(
  messages: RegenerateMessage[] | null | undefined,
  messageId: string,
  running: boolean,
): RegenerateCheck {
  if (running) return { ok: false, reason: REGENERATE_RUNNING_REASON }
  const list = Array.isArray(messages) ? messages : []
  const index = list.findIndex((message) => message?.id === messageId)
  const target = index >= 0 ? list[index] : null
  if (!target || target.role !== 'assistant') {
    return { ok: false, reason: REGENERATE_NOT_ASSISTANT_REASON }
  }
  // 只允许最后一条助手消息：更早的回答重跑会让后面的对话失去前提。
  const laterAssistant = list.slice(index + 1).some((message) => message?.role === 'assistant')
  if (laterAssistant) return { ok: false, reason: REGENERATE_NOT_LAST_REASON }

  const user = precedingUser(list, index)
  const request = user?.request
  if (request && typeof request.question === 'string' && request.question.trim()
      && typeof request.mode === 'string') {
    return { ok: true, request, assumed: false, note: '' }
  }
  // 历史回放：`request` 不在（`rebuildMessages` 只回放问题与回答）。此前这里一律**拒绝**，
  // 结果是「刷新/重开旧会话之后，重新生成与编辑两个按钮都不见了」——用真实浏览器打开旧会话
  // 才看出来（主流用户会直接当成 bug）。问题**原文**是可靠的，模式不是；所以用问题原文 +
  // `auto` 重跑，并**明确告诉用户参数是兜底的**（assumed=true 由界面显示 note）。
  const question = typeof user?.content === 'string' ? user.content.trim() : ''
  if (!question) return { ok: false, reason: REGENERATE_NO_REQUEST_REASON }
  return {
    ok: true,
    request: { question, mode: ASSUMED_MODE },
    assumed: true,
    note: ASSUMED_PARAMETERS_NOTE,
  }
}

/* ── 编辑已发问题 ─────────────────────────────────────────────────────
   与「重新生成」共用同一条重跑管道，纪律也一样：只允许**最后一条提问**，而且必须沿用
   当时的参数（模式、限定文件）——参数在编辑框旁边如实写出来，用户看到的是「将按什么重问」。
   更早的提问不允许改：后面的对话是建立在它之上的，原位替换会让整段历史前后矛盾；
   要改就从头新问（这是本页给出的替代做法，而不是默默截断历史）。 */

export const EDIT_RUNNING_REASON =
  '正在生成中：先「停止生成」或等它结束，再编辑这一问。'
export const EDIT_NOT_USER_REASON = '只能编辑自己发出的提问。'
export const EDIT_NOT_LAST_REASON =
  '只能编辑最后一条提问：更早的提问已经被后面的对话依赖，原位替换会让这段历史前后矛盾；请直接重新提问。'
export const EDIT_NO_REQUEST_REASON =
  '这条提问没有可编辑的原文（历史记录不完整），无法编辑重跑。'
export const EDIT_NO_ANSWER_REASON =
  '这条提问没有对应的回答，无法在原位重跑；请直接重新提问。'

export type EditCheck = RegenerateCheck

export function editSource(
  messages: RegenerateMessage[] | null | undefined,
  messageId: string,
  running: boolean,
): EditCheck {
  if (running) return { ok: false, reason: EDIT_RUNNING_REASON }
  const list = Array.isArray(messages) ? messages : []
  const index = list.findIndex((message) => message?.id === messageId)
  const target = index >= 0 ? list[index] : null
  if (!target || target.role !== 'user') {
    return { ok: false, reason: EDIT_NOT_USER_REASON }
  }
  const laterUser = list.slice(index + 1).some((message) => message?.role === 'user')
  if (laterUser) return { ok: false, reason: EDIT_NOT_LAST_REASON }

  // 编辑是「原位重跑」：必须有一条回答可以被替换，否则没有可重跑的落点。
  const answer = list[index + 1]
  if (!answer || answer.role !== 'assistant') {
    return { ok: false, reason: EDIT_NO_ANSWER_REASON }
  }
  const request = target.request
  if (request && typeof request.question === 'string' && typeof request.mode === 'string') {
    return { ok: true, request, assumed: false, note: '' }
  }
  // 与重新生成同一套兜底：问题由用户正在编辑的文本决定，模式回落到 auto 并明确说明。
  const question = typeof target.content === 'string' ? target.content.trim() : ''
  if (!question) return { ok: false, reason: EDIT_NO_REQUEST_REASON }
  return {
    ok: true,
    request: { question, mode: ASSUMED_MODE },
    assumed: true,
    note: ASSUMED_PARAMETERS_NOTE,
  }
}
