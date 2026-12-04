/**
 * 运行记录页的**重试**判定：哪些失败值得再试一次。
 *
 * 此前的真实缺口：列表首次加载失败后 `hasMore` 被置为 false，而「加载更多」按钮是
 * `v-if="hasMore && !loading"` ——于是**错误提示在、重试入口没了**，用户只能刷新整页
 * （与问数页那颗「服务离线」死状态是同一类问题）。详情读取失败也没有重试。
 *
 * 一条例外要说清：`RUN_NOT_FOUND`（`client.ts::getRun` 把 404 映射成它）**不给重试**——
 * 那条运行记录就是不存在，再读一次只会得到同样的答案，给个按钮等于假装「再试可能成功」。
 * 其它失败（网络、503、超时）都值得重试。
 */

export const RUN_NOT_FOUND_CODE = 'RUN_NOT_FOUND'

/** 详情失败后是否给出重试入口：必须先有一条被选中的运行，且失败不是「记录不存在」。 */
export function canRetryDetail(
  code: string | null | undefined,
  hasSelection: boolean,
): boolean {
  if (!hasSelection) return false
  return code !== RUN_NOT_FOUND_CODE
}

/** 列表失败后是否给出重试入口：读列表这件事本身总是可以再试一次。 */
export function canRetryList(hasError: boolean): boolean {
  return !!hasError
}
