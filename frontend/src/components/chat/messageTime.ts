/**
 * 消息时间：让人能按时间认路。
 *
 * 主流对话界面每条消息都会带一个时间（今天的只显示 `HH:MM`）。这里此前**完全没有**：
 * 回答下面只有「置信度 + run id」。
 *
 * **两个时钟必须说清来源**（这是本模块存在的理由）：
 *
 *   * **回放出来的历史消息**带服务端的 `started_at`——权威，用它的；
 *   * **本次实时跑出来的消息**服务端**没有**在最终结果里返回时间（`FinalResult` 里没有时间字段），
 *     只能用浏览器本机时钟 `Date.now()`。本机时间可能与服务端差几分钟甚至更多，
 *     所以这时候必须**标出来**（`title` 写「本机时间（服务端未返回）」），不能装作服务端时间。
 *
 * 格式化只做相对当前时刻的粗粒度（今天 / 今年 / 更早），不引入任何新依赖，也不用相对时间
 * （「3 分钟前」会随时间变化，截图与判据都不稳定）。
 */

export type TimeSource = 'server' | 'local' | 'none'

export interface MessageTime {
  text: string
  source: TimeSource
  /** 悬停说明时间的来源；`none` 时为空串。 */
  title: string
}

export const SERVER_TIME_TITLE = '服务端记录的这次运行开始时间'
export const LOCAL_TIME_TITLE = '本机记录的提问时间（服务端未返回时间，可能与服务端略有差异）'

const pad = (value: number): string => String(value).padStart(2, '0')

/** 紧凑时间：今天 `HH:MM`、今年 `MM-DD HH:MM`、更早 `YYYY-MM-DD HH:MM`（一律本机时区渲染）。 */
export function formatCompact(d: Date, now: Date = new Date()): string {
  const clock = `${pad(d.getHours())}:${pad(d.getMinutes())}`
  const sameDay =
    d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate()
  if (sameDay) return clock
  const date = `${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
  if (d.getFullYear() === now.getFullYear()) return `${date} ${clock}`
  return `${d.getFullYear()}-${date} ${clock}`
}

/**
 * 一条消息该显示什么时间。
 *
 * 优先级：**服务端时间 > 本机时间 > 不显示**。没有可用的时间时返回空文本——
 * 宁可不显示，也不编一个时间出来。
 */
export function messageTime(
  serverIso?: string | null,
  localMs?: number | null,
  now: Date = new Date(),
): MessageTime {
  const iso = typeof serverIso === 'string' ? serverIso.trim() : ''
  if (iso) {
    const parsed = new Date(iso)
    if (!Number.isNaN(parsed.getTime())) {
      return { text: formatCompact(parsed, now), source: 'server', title: SERVER_TIME_TITLE }
    }
  }
  if (typeof localMs === 'number' && Number.isFinite(localMs) && localMs > 0) {
    const parsed = new Date(localMs)
    if (!Number.isNaN(parsed.getTime())) {
      return { text: formatCompact(parsed, now), source: 'local', title: LOCAL_TIME_TITLE }
    }
  }
  return { text: '', source: 'none', title: '' }
}
