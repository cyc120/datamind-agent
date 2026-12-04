/**
 * 运行记录页与地址栏的对应关系。
 *
 * 与 `chat/sessionUrl.ts` 同一套模型（那份是会话，这份是运行）：**状态**进 URL，
 * 于是刷新不丢详情、复制地址就能把某一次运行发给别人。此前只做了「进来能按 query 打开」
 * （第 4 轮），而**点开某一行的详情不会写回地址**——地址栏永远停在 `#/runs`，
 * 刷新一下详情就没了。
 *
 * 这里只负责「目标地址是什么」这一个判断，具体导航由页面做。
 */
export interface RunRoute {
  path: string
  query: Record<string, string>
}

/** 当前选中的运行 → 路由目标。没有选中时给一个**干净**的地址（不带 `run=`）。 */
export function runRoute(runId?: string | null): RunRoute {
  const id = typeof runId === 'string' ? runId.trim() : ''
  return { path: '/runs', query: id ? { run: id } : {} }
}

/** 地址里现有的运行标识；没有或形状不对时返回空串。 */
export function queryRun(query: Record<string, unknown> | null | undefined): string {
  const raw = query?.run
  return typeof raw === 'string' ? raw.trim() : ''
}

/** 是否需要为选中的运行做一次导航。
 *
 *  WHY：`router.replace` 是写操作；而本页有一个 `watch(route.query.run)` 在**跟随**地址，
 *  无条件写会变成「写 → 跟随 → 再写」。只在确实不一致时写，同时也避免污染历史。
 */
export function needsRunNavigation(
  currentQuery: Record<string, unknown> | null | undefined,
  runId?: string | null,
): boolean {
  const id = typeof runId === 'string' ? runId.trim() : ''
  return queryRun(currentQuery) !== id
}
