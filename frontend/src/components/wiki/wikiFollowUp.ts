import type { WikiAssertion, WikiEntry } from '../../api/types'

/**
 * Wiki → 对话工作台追问草稿生成 + 安全关键词切分（纯函数，无 DOM / Vue 依赖）。
 *
 * 追问草稿仅预填到对话输入框供用户审阅与修改，绝不自动发送。
 */
export interface WikiFollowUpContext {
  entry: Pick<WikiEntry, 'title' | 'status'>
  assertions?: readonly WikiAssertion[] | null
}

/** 根据词条当前异常状态返回明确的动作标签（不合并三套状态）。 */
export function wikiFollowUpLabel(entry: Pick<WikiEntry, 'status'> | null | undefined): string {
  const status = entry?.status
  if (status?.assertion === 'conflicted') return '去对话核验冲突'
  if (status?.source_validity === 'stale') return '去对话重新核验'
  if (status?.assertion === 'insufficient') return '去对话补充查证'
  return '去对话追问'
}

/** 构造面向对话工作台的结构化追问草稿。 */
export function buildWikiFollowUpPrompt(context: WikiFollowUpContext): string {
  const title = context.entry.title?.trim() || '该词条'
  const status = context.entry.status
  if (status?.assertion === 'conflicted') {
    const conflictedMetrics = (context.assertions ?? [])
      .filter((item) => item.verification?.status === 'conflicted' && item.metric)
      .map((item) => String(item.metric))
    const uniqueMetrics = [...new Set(conflictedMetrics)].slice(0, 3)
    const metricClause = uniqueMetrics.length ? `（涉及指标：${uniqueMetrics.join('、')}）` : ''
    return `请核查「${title}」中存在未裁决冲突的主张${metricClause}，对比各来源的数值、适用版本与时间范围，说明差异原因并列出关键依据。`
  }
  if (status?.source_validity === 'stale') {
    return `「${title}」引用的来源已换版（待重新核验），请基于当前最新可见文档与数据重新核查其关键数值和结论变化。`
  }
  if (status?.assertion === 'insufficient') {
    return `「${title}」目前证据不足，请结合最新可见资料补充查证其关键指标、适用范围与来源依据。`
  }
  return `请结合当前最新可见资料，进一步核查「${title}」的相关指标、约束条件与最新记录。`
}

export interface HighlightPart {
  text: string
  match: boolean
}

/** 纯文本安全关键词切分（不拼接 HTML，渲染层用 `<mark>` 文本节点防 XSS）。 */
export function highlightTextParts(text: string, query: string): HighlightPart[] {
  const source = String(text ?? '')
  const needle = query.trim()
  if (!source) return []
  if (!needle) return [{ text: source, match: false }]

  const lowerSource = source.toLowerCase()
  const lowerNeedle = needle.toLowerCase()
  const parts: HighlightPart[] = []
  let cursor = 0

  while (cursor < source.length) {
    const idx = lowerSource.indexOf(lowerNeedle, cursor)
    if (idx === -1) {
      parts.push({ text: source.slice(cursor), match: false })
      break
    }
    if (idx > cursor) {
      parts.push({ text: source.slice(cursor, idx), match: false })
    }
    parts.push({ text: source.slice(idx, idx + needle.length), match: true })
    cursor = idx + needle.length
  }
  return parts
}

/** 目录「最近更新窗口」选项 → ISO8601 时间字符串（后端 `updated_since` 参数）。 */
export type UpdatedWindow = '' | '24h' | '7d' | '30d'

export function updatedSinceIso(windowKey: UpdatedWindow, nowMs = Date.now()): string | undefined {
  const hours = windowKey === '24h' ? 24 : windowKey === '7d' ? 24 * 7 : windowKey === '30d' ? 24 * 30 : 0
  if (!hours) return undefined
  return new Date(nowMs - hours * 3600 * 1000).toISOString()
}
