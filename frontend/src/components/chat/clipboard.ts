/**
 * 「复制回答」的**唯一**实现：把结果说清，而不是复制失败也显示「已复制」。
 *
 * 为什么单独一个纯模块：`navigator.clipboard` 会因为**非安全上下文**、
 * 页面失焦或用户权限被拒而失败。这不是理论情况——本仓库的服务跑在
 * `http://127.0.0.1:8000`（localhost 属安全上下文，所以通常可用，但换到局域网 IP 打开
 * 就不是了）。失败时界面必须说「没复制成功，请手动选中」，否则用户会去粘贴到一个空剪贴板，
 * 以为是自己操作错了。
 *
 * 判定与文案都是纯的：`write` 可注入，因此行为可以被直接跑出来（见测试）。
 */

export interface CopyOutcome {
  ok: boolean
  text: string
}

export const COPY_EMPTY_TEXT = '没有可复制的内容。'
export const COPY_OK_TEXT = '已复制'
export const COPY_FAILED_TEXT =
  '复制失败（浏览器拒绝了剪贴板访问）：请手动选中文本复制。'

function defaultWrite(text: string): Promise<void> {
  // 非安全上下文下 navigator.clipboard 可能整个不存在。
  const clipboard = (globalThis as { navigator?: { clipboard?: { writeText?: (t: string) => Promise<void> } } })
    .navigator?.clipboard
  if (!clipboard?.writeText) return Promise.reject(new Error('CLIPBOARD_UNAVAILABLE'))
  return clipboard.writeText(text)
}

/** 复制纯文本。`text` 为空时不调用剪贴板（那是噪音，也会覆盖用户已有的剪贴板内容）。 */
export async function copyPlainText(
  text: string | null | undefined,
  write: (value: string) => Promise<void> = defaultWrite,
): Promise<CopyOutcome> {
  const value = typeof text === 'string' ? text : ''
  if (!value.trim()) return { ok: false, text: COPY_EMPTY_TEXT }
  try {
    await write(value)
    return { ok: true, text: COPY_OK_TEXT }
  } catch {
    return { ok: false, text: COPY_FAILED_TEXT }
  }
}
