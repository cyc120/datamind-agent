/**
 * 运行状态的说法与配色：**唯一来源**（聊天页与运行记录页共用）。
 *
 * 为什么要有这个模块：同一个状态在两处曾用**不同的词**说——`ABSTAINED` 在运行记录页写「拒答」，
 * 在聊天页却写「证据不足」。这不是措辞偏好问题：服务端把 `ABSTAINED` 当**状态**（系统选择不作答），
 * 而「证据不足」是它**其中一个原因**（`error_code = INSUFFICIENT_EVIDENCE`）。把原因当状态说，
 * 用户在两处看到的是两件事，容易以为不是同一次运行。
 *
 * 于是：状态 → 说法只在这里定义；两处都调 `runStatusText()`。
 * 原因（error_code）另行原样显示，不揉进状态词里。
 *
 * 取值来自服务端**真实会用**的状态（`datamind/agent.py::_finish` 的 status 参数与状态映射），
 * `tests/test_frontend_run_status.py` 里有一条「服务端出现的状态必须都有说法」的判据盯着。
 */

export const RUN_STATUS_TEXT: Record<string, string> = {
  COMPLETED: '已完成',
  FAILED: '失败',
  FAILED_WITH_EVIDENCE: '失败（附证据）',
  // 系统选择不作答（置信度不足）；**原因**在 error_code 里，不并进这个词
  ABSTAINED: '拒答',
  INSUFFICIENT_EVIDENCE: '证据不足',
  RUNNING: '进行中',
  PLANNED: '已计划',
  NEEDS_CLARIFICATION: '需要澄清',
}

/** 状态 → 中文说法。未知状态**原样带出**（不吞、也不猜成某个已知结论）；空状态给空串。 */
export function runStatusText(status?: string | null): string {
  if (typeof status !== 'string' || !status.trim()) return ''
  return RUN_STATUS_TEXT[status] ?? status
}

export type StatusTone = 'ok' | 'warn' | 'bad' | 'muted'

/**
 * 状态 → 色调。`NEEDS_CLARIFICATION` 归 warn：它不是失败，但**在等用户补信息**，
 * 落到 muted 会与「已完成」看起来一样。
 */
export function runStatusTone(status?: string | null): StatusTone {
  if (status === 'COMPLETED') return 'ok'
  if (status === 'ABSTAINED' || status === 'NEEDS_CLARIFICATION'
      || status === 'INSUFFICIENT_EVIDENCE') return 'warn'
  if (typeof status === 'string' && (status.startsWith('FAILED') || status === 'RUNNING')) return 'bad'
  return 'muted'
}
