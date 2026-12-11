import type { WikiAssertion } from '../../api/types'

/**
 * Wiki 版本差异计算模块（纯逻辑，无 DOM / Vue / 外部依赖）。
 *
 * 纪律：
 * - 差异结果同时携带结构化类型与文本前缀语义（`+` / `-` / ` `），前端展示不得只靠颜色；
 * - 主张比对优先使用服务端 `comparison_key`，缺失时回退到 `metric + raw_value` 组合键，不猜测同一性。
 */
export interface DiffLine {
  kind: 'same' | 'add' | 'remove'
  text: string
  oldNo: number | null
  newNo: number | null
}

export interface AssertionDiffItem {
  key: string
  metric: string
  kind: 'added' | 'removed' | 'changed' | 'unchanged'
  before: WikiAssertion | null
  after: WikiAssertion | null
  changedFields: string[]
}

export interface CitationDiffResult {
  added: string[]
  removed: string[]
  kept: string[]
}

/** 按行做 LCS 差异比较；超长文本（> 800 行）自动降级为顺序块比对以保证浏览器不卡顿。 */
export function diffMarkdownLines(beforeText: string | null | undefined, afterText: string | null | undefined): DiffLine[] {
  const a = (beforeText ?? '').replace(/\r\n/g, '\n').split('\n')
  const b = (afterText ?? '').replace(/\r\n/g, '\n').split('\n')
  if (a.length === 1 && a[0] === '' && b.length === 1 && b[0] === '') return []

  const MAX_LCS_LINES = 600
  if (a.length * b.length > MAX_LCS_LINES * MAX_LCS_LINES) {
    return fallbackLineDiff(a, b)
  }

  const m = a.length
  const n = b.length
  const dp = new Int32Array((m + 1) * (n + 1))
  const stride = n + 1

  for (let i = m - 1; i >= 0; i -= 1) {
    for (let j = n - 1; j >= 0; j -= 1) {
      if (a[i] === b[j]) {
        dp[i * stride + j] = dp[(i + 1) * stride + (j + 1)] + 1
      } else {
        const down = dp[(i + 1) * stride + j]
        const right = dp[i * stride + (j + 1)]
        dp[i * stride + j] = down >= right ? down : right
      }
    }
  }

  const out: DiffLine[] = []
  let i = 0
  let j = 0
  while (i < m && j < n) {
    if (a[i] === b[j]) {
      out.push({ kind: 'same', text: a[i], oldNo: i + 1, newNo: j + 1 })
      i += 1
      j += 1
    } else if (dp[(i + 1) * stride + j] >= dp[i * stride + (j + 1)]) {
      out.push({ kind: 'remove', text: a[i], oldNo: i + 1, newNo: null })
      i += 1
    } else {
      out.push({ kind: 'add', text: b[j], oldNo: null, newNo: j + 1 })
      j += 1
    }
  }
  while (i < m) {
    out.push({ kind: 'remove', text: a[i], oldNo: i + 1, newNo: null })
    i += 1
  }
  while (j < n) {
    out.push({ kind: 'add', text: b[j], oldNo: null, newNo: j + 1 })
    j += 1
  }
  return out
}

function fallbackLineDiff(a: string[], b: string[]): DiffLine[] {
  const out: DiffLine[] = []
  let prefix = 0
  while (prefix < a.length && prefix < b.length && a[prefix] === b[prefix]) {
    out.push({ kind: 'same', text: a[prefix], oldNo: prefix + 1, newNo: prefix + 1 })
    prefix += 1
  }
  let suffix = 0
  while (
    suffix < a.length - prefix &&
    suffix < b.length - prefix &&
    a[a.length - 1 - suffix] === b[b.length - 1 - suffix]
  ) {
    suffix += 1
  }
  for (let i = prefix; i < a.length - suffix; i += 1) {
    out.push({ kind: 'remove', text: a[i], oldNo: i + 1, newNo: null })
  }
  for (let j = prefix; j < b.length - suffix; j += 1) {
    out.push({ kind: 'add', text: b[j], oldNo: null, newNo: j + 1 })
  }
  for (let k = suffix - 1; k >= 0; k -= 1) {
    const oldIdx = a.length - 1 - k
    const newIdx = b.length - 1 - k
    out.push({ kind: 'same', text: a[oldIdx], oldNo: oldIdx + 1, newNo: newIdx + 1 })
  }
  return out
}

function stableJson(value: unknown): string {
  if (value === null || value === undefined) return ''
  if (typeof value !== 'object') return String(value)
  if (Array.isArray(value)) return `[${value.map(stableJson).join(',')}]`
  const entries = Object.entries(value as Record<string, unknown>).sort(([k1], [k2]) =>
    k1 < k2 ? -1 : k1 > k2 ? 1 : 0,
  )
  return `{${entries.map(([k, v]) => `${JSON.stringify(k)}:${stableJson(v)}`).join(',')}}`
}

function assertionGroupKey(assertion: WikiAssertion, index: number): string {
  if (assertion.comparison_key) return String(assertion.comparison_key)
  return `metric:${assertion.metric || 'unknown'}#${index}`
}

const ASSERTION_DIFF_FIELDS: Array<{ field: string; read: (a: WikiAssertion) => string }> = [
  { field: '原始值', read: (a) => `${a.raw_value ?? ''} ${a.raw_unit ?? ''}`.trim() },
  { field: '归一值', read: (a) => `${a.normalized_value ?? ''} ${a.normalized_unit ?? ''}`.trim() },
  { field: '统计口径', read: (a) => String(a.statistic ?? '') },
  { field: '时间范围', read: (a) => stableJson(a.time_scope) },
  { field: '适用范围', read: (a) => stableJson(a.applicability) },
  { field: '记录范围', read: (a) => stableJson(a.record_scope) },
  { field: '证据引用', read: (a) => [...(a.evidence_refs ?? [])].sort().join(',') },
  { field: '核验状态', read: (a) => String(a.verification?.status ?? '') },
]

/** 对比两个版本的主张列表，逐字段识别新增、移除、变动与不变项。 */
export function diffAssertions(
  beforeList: readonly WikiAssertion[] | null | undefined,
  afterList: readonly WikiAssertion[] | null | undefined,
): AssertionDiffItem[] {
  const beforeMap = new Map<string, WikiAssertion>()
  const afterMap = new Map<string, WikiAssertion>()
  ;(beforeList ?? []).forEach((item, idx) => beforeMap.set(assertionGroupKey(item, idx), item))
  ;(afterList ?? []).forEach((item, idx) => afterMap.set(assertionGroupKey(item, idx), item))

  const keys = new Set<string>([...beforeMap.keys(), ...afterMap.keys()])
  const out: AssertionDiffItem[] = []
  for (const key of keys) {
    const before = beforeMap.get(key) ?? null
    const after = afterMap.get(key) ?? null
    const metric = String(after?.metric || before?.metric || '未标注指标')
    if (!before && after) {
      out.push({ key, metric, kind: 'added', before: null, after, changedFields: [] })
    } else if (before && !after) {
      out.push({ key, metric, kind: 'removed', before, after: null, changedFields: [] })
    } else if (before && after) {
      const changedFields = ASSERTION_DIFF_FIELDS
        .filter(({ read }) => read(before) !== read(after))
        .map(({ field }) => field)
      out.push({
        key,
        metric,
        kind: changedFields.length ? 'changed' : 'unchanged',
        before,
        after,
        changedFields,
      })
    }
  }
  const order = { changed: 0, added: 1, removed: 2, unchanged: 3 }
  return out.sort((a, b) => order[a.kind] - order[b.kind] || a.metric.localeCompare(b.metric))
}

/** 对比两个版本的引用证据 ID 集合。 */
export function diffCitations(
  beforeCitations: ReadonlyArray<{ evidence_ref_id: string }> | null | undefined,
  afterCitations: ReadonlyArray<{ evidence_ref_id: string }> | null | undefined,
): CitationDiffResult {
  const beforeSet = new Set((beforeCitations ?? []).map((item) => item.evidence_ref_id).filter(Boolean))
  const afterSet = new Set((afterCitations ?? []).map((item) => item.evidence_ref_id).filter(Boolean))
  const added = [...afterSet].filter((id) => !beforeSet.has(id)).sort()
  const removed = [...beforeSet].filter((id) => !afterSet.has(id)).sort()
  const kept = [...afterSet].filter((id) => beforeSet.has(id)).sort()
  return { added, removed, kept }
}
