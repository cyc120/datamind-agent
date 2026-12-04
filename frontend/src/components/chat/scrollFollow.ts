/**
 * 聊天页的「跟随到底部」判定（纯函数，可被执行判据直接跑）。
 *
 * 正常聊天产品的行为是：**用户本来就在底部**时，新消息/流式增量自动跟着滚到底；
 * 用户一旦往上翻去读旧内容，就不再把他拽下去，而是给一个「回到底部」的入口。
 * 本页此前无条件 `scrollTop = scrollHeight`，只要消息、思考步骤或运行状态有一次变化
 * 就强制拉到底——正在读上面的答案时会被反复打断。
 *
 * 阈值存在的理由：底部附近（几十像素内）视觉上仍在读最新内容，`scrollHeight` 还会因为
 * 图片/SVG 延迟布局而变化，所以「差一点点」不该被判定成「用户已经离开底部」。
 */

/** 距底部多少像素以内仍算「在底部」。 */
export const FOLLOW_THRESHOLD_PX = 48

export interface ScrollMetrics {
  scrollTop: number
  scrollHeight: number
  clientHeight: number
}

function finiteNumber(value: number): number {
  return Number.isFinite(value) ? value : 0
}

/** 距离底部的像素数（不为负：某些浏览器的 scrollTop 会因亚像素略微超出）。 */
export function distanceFromBottom(metrics: ScrollMetrics): number {
  const remaining = finiteNumber(metrics.scrollHeight)
    - finiteNumber(metrics.scrollTop)
    - finiteNumber(metrics.clientHeight)
  return remaining > 0 ? remaining : 0
}

/** 是否仍在底部（据此决定要不要自动跟随）。 */
export function isAtBottom(
  metrics: ScrollMetrics,
  threshold: number = FOLLOW_THRESHOLD_PX,
): boolean {
  return distanceFromBottom(metrics) <= Math.max(0, finiteNumber(threshold))
}

/** 内容还没超出容器（没有可滚动区域）时，当然算在底部。 */
export function hasOverflow(metrics: ScrollMetrics): boolean {
  return finiteNumber(metrics.scrollHeight) > finiteNumber(metrics.clientHeight) + 1
}
