/**
 * 限定文件选择器里的筛选。
 *
 * 为什么需要：真实数据下有 **29 份**可检索文档（含 14 条 OHR-Bench 长标题），此前是一个**平铺
 * 列表、没有搜索**——要在一屏里找到「04_售后服务与退款管理制度」得自己数。
 *
 * 为什么这里的筛选是**诚实**的：`GET /v1/documents` **一次返回全部**（不像运行记录是分页的），
 * 所以「筛完没有结果」确实等于「没有匹配的文档」，不会出现「其实还有没加载出来的」那种谎。
 * （正因为这一点，运行记录页我至今没加本地筛选：那里是分页的，本地筛选必须额外声明范围。）
 *
 * 匹配面：标题、document_id、origin。全部大小写不敏感、去首尾空白；空查询＝不过滤。
 */

export interface FilterableDocument {
  document_id?: string
  title?: string
  origin?: string
}

export const NO_MATCH_TEXT = '没有匹配的文件。'
export const FILTER_PLACEHOLDER = '筛选文件…'

/** 筛选（纯函数，不改动入参）。 */
export function filterDocuments<T extends FilterableDocument>(
  documents: T[] | null | undefined,
  query?: string | null,
): T[] {
  const list = Array.isArray(documents) ? documents : []
  const needle = typeof query === 'string' ? query.trim().toLowerCase() : ''
  if (!needle) return list
  return list.filter((doc) => {
    if (!doc) return false
    const haystack = [doc.title, doc.document_id, doc.origin]
      .map((value) => (typeof value === 'string' ? value.toLowerCase() : ''))
      .join('\u0000')
    return haystack.includes(needle)
  })
}

/** 选中但被筛掉的文件数：让用户知道「筛选只影响显示，不影响已选」。 */
export function hiddenSelectedCount<T extends FilterableDocument>(
  documents: T[] | null | undefined,
  query: string | null | undefined,
  isSelected: (doc: T) => boolean,
): number {
  const list = Array.isArray(documents) ? documents : []
  const visible = new Set(filterDocuments(list, query))
  return list.filter((doc) => isSelected(doc) && !visible.has(doc)).length
}
