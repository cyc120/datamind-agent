/**
 * 答案正文里的引用角标 `[1]`：**点了要能到那条来源**。
 *
 * 这是本应用最核心的一条诚实性表达——句子后面那个 `[n]` 说明「这句话有据可查」。
 * 但此前它只是个 `<span>`：点上去什么也不会发生，用户只能自己在下面的「引用来源」里数序号。
 * 大众 AI 应用里角标是可点的（跳到/高亮那条来源）。
 *
 * 渲染器（`wiki/markdown.ts`，词条页与聊天页共用）只把 `[n]` 包成 `<span class="wkm-marker">`，
 * 不认识「来源」这件事——所以**点击后的行为归聊天页**：本模块只负责把角标文本解析成序号，
 * 以及「找不到对应来源」时该说什么（宁可说清，也不要静默无效）。
 */

/** 角标文本 → 序号。不是 `[n]` 形状时返回 null（渲染器只会产出这一种形状，其余都属于异常）。 */
export function citationNumber(text?: string | null): number | null {
  if (typeof text !== 'string') return null
  const matched = /^\s*\[(\d{1,3})\]\s*$/.exec(text)
  if (!matched) return null
  const value = Number(matched[1])
  return Number.isSafeInteger(value) && value > 0 ? value : null
}

/** 角标指向的来源不在下面列出的来源里时，写在角标 title 上的话。 */
export const MARKER_MISSING_HINT = '这条引用不在下方「引用来源」列表里（回答与来源不一致），请对照原页核对。'

/** 点中一条来源时给的提示（成功路径）。 */
export function markerFoundHint(number: number): string {
  return `跳到下方第 ${number} 条引用来源`
}

/** 高亮持续时间（毫秒）：够看清，又不会一直闪。 */
export const MARKER_FLASH_MS = 1200
