/**
 * 会话与地址栏的对应关系。
 *
 * 大众 AI 应用里，当前对话**就是**地址的一部分（ChatGPT `/c/<id>`、DeepSeek 同形）：随时复制
 * 地址栏就能把这段对话发给别人。本页此前不是——深链 `#/app?session=<id>` **只被一次性消费**
 * 然后立刻 `replace('/app')` 清掉，理由是「不想让深链在刷新后劫持用户手动切走的会话」。
 * 那个担心的真正解法不是把状态从 URL 里删掉，而是**让 URL 一直等于当前会话**：
 * 会话一变就同步，于是 URL 永远不过期，刷新回到同一段对话，复制地址即可分享。
 *
 * 由此这里区分两类 query：
 *
 *   * **状态**：`session` —— 跟着当前会话走，刷新后仍然有效；
 *   * **命令**：`q` / `mode` / `panel` —— 执行一次就该消失（否则刷新会重放那次提问）。
 */

export interface SessionRoute {
  path: string
  query: Record<string, string>
}

/** 当前会话 → 路由目标。没有会话时给一个**干净**的地址（不带 `session=`）。 */
export function sessionRoute(sessionId?: string | null): SessionRoute {
  const id = typeof sessionId === 'string' ? sessionId.trim() : ''
  return { path: '/app', query: id ? { session: id } : {} }
}

/** 地址里现有的会话标识（用于「是否已经一致」的判断）；没有或形状不对时返回空串。 */
export function querySession(query: Record<string, unknown> | null | undefined): string {
  const raw = query?.session
  const value = typeof raw === 'string' ? raw.trim() : ''
  return value
}

/** 是否需要为会话做一次导航。
 *
 *  WHY 需要这个判断：`router.replace` 是**写操作**（进历史栈、触发路由守卫）。若在
 *  `sessionId` 的 watcher 里无条件 replace，会在「地址里已经是这个会话」时反复写，
 *  既浪费又可能把 `?q=` 这类正在处理的命令参数提前抹掉。
 */
export function needsSessionNavigation(
  currentQuery: Record<string, unknown> | null | undefined,
  sessionId?: string | null,
): boolean {
  const id = typeof sessionId === 'string' ? sessionId.trim() : ''
  return querySession(currentQuery) !== id
}

/** 一次性命令参数（`q` / `mode` / `panel`）处理完之后应当保留的 query：**只留会话**。 */
export function stateQuery(sessionId?: string | null): Record<string, string> {
  return sessionRoute(sessionId).query
}
