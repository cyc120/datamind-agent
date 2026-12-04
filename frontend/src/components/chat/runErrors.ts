import { errorTextForCode } from '../files/uploadHonesty'
import { fieldErrorTextForCode } from '../fields/messages'

/**
 * 失败运行的**唯一**措辞来源。
 *
 * 服务端在一次失败的运行里给两样东西：可读的 `answer`（由 `datamind/agent.py` 的
 * `MODEL_ERROR_MESSAGES` 与各分支决定「是什么、怎么办」）和机器可读的 `error_code`。
 * 界面此前只渲染 `answer`，`error_code` 一路被吞掉——`MainPage` 把它存进
 * `ChatMessage.error`，但没有任何模板读过这个字段，`TraceEvent.error_code` 同样没被渲染。
 * 后果不是「少了点信息」：模型侧超时、检索侧校验失败、文件选择过期这三种失败在界面上
 * 长得一模一样（一个「运行失败」），用户既无法判断该改配置还是该重选文件，也无法把码
 * 交给运维。
 *
 * 纪律：
 *   * 码**永远原样带出**，包括不在已知清单里的码——未知不得被吞成「不知道原因」；
 *   * 这里**不复述**服务端已经写好的说明与建议（那是 `answer` 的职责；两处必然漂移）；
 *   * 没有码时返回 `null`：本地网络/流中断这类失败没有服务端码，就**不编**一个。
 */

function codeOf(code?: string | null): string {
  return typeof code === 'string' ? code.trim() : ''
}

/** 失败消息下方的一行：把服务端错误码原样交给用户，并指出去哪里看这次运行。 */
export function runErrorLine(code?: string | null): string | null {
  const value = codeOf(code)
  if (!value) return null
  return `本次运行以失败结束，服务端错误码：${value}。上方说明来自服务端；如需排查，请把该错误码与对应的运行记录一并提供。`
}

/** 思考过程里失败/警告步骤的一行：码必须出现在那一步旁边，而不是只留在数据库里。 */
export function traceErrorLine(code?: string | null): string | null {
  const value = codeOf(code)
  if (!value) return null
  return `错误码：${value}`
}

/** 运行记录的站内深链（`/#/runs?run=<id>`）；没有 run_id 时返回 null，不造一个空链接。 */
export function runRecordLink(runId?: string | null): { path: string; query: { run: string } } | null {
  const value = codeOf(runId)
  if (!value) return null
  return { path: '/runs', query: { run: value } }
}

/** 用户主动「停止生成」后的唯一措辞。
 *
 *  WHY 不能复用失败文案：停止是**主动中断本页的接收**，不是服务端失败——
 *  说成「运行失败」会把用户的动作说成系统的故障，还会让他去找一个并不存在的错误码。
 *  同时必须说清一条容易被误解的事实：中断的只是这次页面读取，**服务端那次运行可能仍在继续**
 *  （运行记录里仍会有它），所以能给出 run_id 时一并给出入口。 */
export function runStoppedNotice(runId?: string | null): string {
  const link = runRecordLink(runId)
  return link
    ? '已停止生成：这条回答没有生成完，因此不能当作最终答案。中断的是本页的接收，服务端那次运行可能仍在继续（运行记录里仍会有它）。'
    : '已停止生成：这条回答没有生成完，因此不能当作最终答案。中断的是本页的接收，服务端那次运行可能仍在继续，可在「运行记录」里查看。'
}

/** 这次提问**根本没有开始运行**时的正文（`streamChat` 在非 2xx 时抛错的那条路径）。
 *
 *  与「运行失败」是两件事：那种情况有 run_id、运行记录里查得到；这里服务端在开始运行前就
 *  拒了（或请求压根没发出去），运行记录里**不会有**它。所以必须分开说，也不能给一个空的
 *  运行记录链接。
 *
 *  已知错误码走 `uploadHonesty` 那张唯一的措辞表（与上传/权限那些界面同一份解释）；
 *  未知码则如实说出「没有开始运行」并原样带出码或原始消息。
 */
export function runNotStartedText(e: unknown): string {
  const code = codeOf((e as any)?.errorCode)
  // 码可能来自上传/权限面，也可能来自字段/文档选择面（聊天页自己就能触发
  // DOCUMENT_SELECTION_CHANGED）。两张表各自持有措辞，这里只查询、不重写解释。
  const known = errorTextForCode(code) || fieldErrorTextForCode(code)
  if (known) return known
  const raw = codeOf((e as any)?.message)
  if (code) {
    return `这次请求被服务端拒绝，**没有开始运行**（因此运行记录里也不会有它）：${code}`
  }
  // 没有错误码 = 请求没到服务端（网络/服务未启动），与「服务端拒绝」是两种不同的事实。
  return `请求没有发出去或没有收到回应（服务端可能未启动）：${raw || '未给出原因'}`
}
