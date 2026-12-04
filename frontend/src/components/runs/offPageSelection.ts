/**
 * 深链指向的运行**不在当前加载的那一页**时怎么办。
 *
 * 事实（第 4 轮的契约是「运行记录页必须按 query 直接打开详情」，聊天里的失败链接也指向它）：
 * 详情面板是**渲染在列表行内部**的（`v-if="selectedId === r.run_id"`）。于是当 `selectedId`
 * 不等于任何**已加载**行的 id 时——运行不存在，或它在第一页之外（一个 3 小时前的旧运行就是
 * 这样）——页面上**什么都不显示**：没有详情、没有错误、没有任何说明。
 *
 * 修法：给列表补一条**合成行**（只在「选中项不在已加载行里」时出现），详情照旧渲染在它下面，
 * 于是两种情形都变得可见：
 *
 *   * 运行**存在但不在当前页** → 正常显示详情，并标明它不在当前加载的一页里；
 *   * 运行**不存在** → 显示那句已经写好的诚实错误（「该运行记录不存在」）。
 *
 * 这里只管「该显示哪些行、哪一行是合成行」，不碰 DOM。
 */

export interface RowLike {
  run_id: string
  question?: string
  status?: string | null
  conversation_id?: string | null
  started_at?: string | null
}

export interface DisplayRow extends RowLike {
  /** 合成行：不在已加载的那一页里（界面据此标注，别让它冒充正常一行）。 */
  __offPage?: boolean
}

export const OFF_PAGE_QUESTION = '（这条运行不在当前加载的一页里）'
export const OFF_PAGE_NOTE = '这条运行不在当前加载的一页里：下面直接显示它的详情。'

/** 选中的运行是否不在已加载的行里（＝需要合成行）。 */
export function needsOffPageRow(
  rows: RowLike[] | null | undefined,
  selectedId?: string | null,
): boolean {
  const id = typeof selectedId === 'string' ? selectedId.trim() : ''
  if (!id) return false
  const list = Array.isArray(rows) ? rows : []
  return !list.some((row) => row?.run_id === id)
}

/**
 * 列表要渲染的行：原样返回已加载行；选中项不在其中时**追加**一条合成行。
 * 合成行的内容优先取已加载到的详情（`detail`），拿不到就退回一句说明——不编问题文本。
 */
export function displayRowsFor(
  rows: RowLike[] | null | undefined,
  selectedId?: string | null,
  detail?: RowLike | null,
): DisplayRow[] {
  const list: DisplayRow[] = (Array.isArray(rows) ? rows : []).slice()
  if (!needsOffPageRow(list, selectedId)) return list
  const id = String(selectedId).trim()
  const question = typeof detail?.question === 'string' && detail.question.trim()
    ? detail.question
    : OFF_PAGE_QUESTION
  list.push({
    run_id: id,
    question,
    status: detail?.status ?? '',
    conversation_id: detail?.conversation_id ?? null,
    started_at: detail?.started_at ?? null,
    __offPage: true,
  })
  return list
}
