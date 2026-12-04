/**
 * 思考步骤左边的状态标记：**只有真的成功才画 ✓**。
 *
 * 服务端（`datamind/agent.py`）只会给四种状态：`succeeded` / `failed` / `warning` / `running`。
 * 此前模板写的是 `failed ? '✕' : warning ? '!' : '✓'` —— 于是**兜底就是 ✓**：
 *
 *   * `running`（例如 `tool.started` 那条：工具开始调用了，但没有任何事件说它结束）被画成 ✓，
 *     而且运行结束后**永久**留在那里，看起来像「这一步成功完成」；
 *   * 未来新增/拼错的状态同样会静默变成 ✓。
 *
 * 「还不知道」不等于「成功」。所以这里把四种状态逐个写明，未知状态一律画 `?` 并说明——
 * 宁可显示一个待确认的标记，也不把未知渲染成通过。
 */

export interface TraceMark {
  /** 圆圈里的字形 */
  glyph: string
  /** 附加到 `.mark` 上的类名（`.mark` 本身已在模板上） */
  cls: string
  /** 供 title 使用的一句话（无障碍与悬停都读得到） */
  label: string
}

const MARKS: Record<string, TraceMark> = {
  succeeded: { glyph: '✓', cls: 'succeeded', label: '成功' },
  failed: { glyph: '✕', cls: 'failed', label: '失败' },
  warning: { glyph: '!', cls: 'warning', label: '有告警' },
  // 还在进行：不能画 ✓（这条事件可能永远不会再有一条「结束」事件）
  running: { glyph: '…', cls: 'running', label: '进行中（未收到结束事件）' },
}

export const UNKNOWN_TRACE_MARK: TraceMark = {
  glyph: '?',
  cls: 'unknown',
  label: '状态未知（服务端没有给出可识别的状态）',
}

export function traceMark(status?: string | null): TraceMark {
  const key = typeof status === 'string' ? status.trim().toLowerCase() : ''
  return MARKS[key] ?? UNKNOWN_TRACE_MARK
}
