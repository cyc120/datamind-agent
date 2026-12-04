/**
 * 「限定文件」的两条纯规则：**身份校验**（与服务端镜像）与**刷新时的选择处理**。
 *
 * ## 一、身份校验必须是服务端 `document_selection` 的镜像
 *
 * 提交的是一组四元组 `document_id / document_version / source_sha256 / parser_version`，
 * 服务端逐字段校验（`datamind/knowledge.py::document_selection`）：id 要匹配
 * `[A-Za-z0-9][A-Za-z0-9_.-]{0,63}`、`document_version` 必须是 **int** 且 ≥1
 * （bool 与 float 都会被拒）、`source_sha256` 必须是 64 位**小写**十六进制、
 * `parser_version` 长度 1..64。
 *
 * 界面此前的 `selectable()` 只检查了 `parser_version` 非空，却写着「四元组必须齐全」——
 * 于是 `doc_version` 为 null、`sha256` 少一位之类的行**可以勾选**，提交后被服务端以 422
 * `DOCUMENT_SELECTION_INVALID` 拒绝：用户按界面提示「选好了、可以问」，却得到一个
 * 他无从理解的 422。这里把规则逐条镜像出来，让「能不能选」与「服务端会不会收」同一件事。
 *
 * ## 二、刷新时不许悄悄换掉用户选中的那份文件
 *
 * 列表是缓存读取（打开菜单时读一次），而刷新入口（`loadDocuments(force)` 的 `force`）
 * 此前没有任何调用点——刚复核通过的文件在本页永远选不到。刷新时又只按 `document_id`
 * 判断「还在不在」：一次上传会让同一个 id 变成新版本（三个字段全变），选择会被悄悄换掉，
 * 用户以为在问 v1、提交的却是 v2 的身份。所以刷新要**取消并说明**：
 * 消失的、换了版本的、当前缺少完整身份的，分别如实说清。
 */

export interface SelectableDocument {
  document_id?: string | null
  doc_version?: number | null
  sha256?: string | null
  parser_version?: string | null
}

export interface SelectionIdentity {
  doc_version?: number | null
  sha256?: string | null
  parser_version?: string | null
}

export const DOCUMENT_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/
export const SHA256_RE = /^[a-f0-9]{64}$/
export const MAX_PARSER_VERSION_CHARS = 64

/** 与服务端同一条判据：返回空串表示这一份可以作为显式来源提交。
 *  每条原因都点名服务端会返回的码（`DOCUMENT_SELECTION_INVALID`），便于对照日志。 */
export function selectionProblem(document: SelectableDocument | null | undefined): string {
  const id = document?.document_id
  if (typeof id !== 'string' || !DOCUMENT_ID_RE.test(id)) {
    return '文档编号不是服务端接受的形状（服务端会以 422 DOCUMENT_SELECTION_INVALID 拒绝），不能作为显式来源提交'
  }
  const version = document?.doc_version
  if (typeof version !== 'number' || !Number.isInteger(version) || version < 1) {
    return '缺少有效的文档版本（document_version 必须是 ≥1 的整数；服务端会以 422 DOCUMENT_SELECTION_INVALID 拒绝），不能作为显式来源提交'
  }
  const sha = document?.sha256
  if (typeof sha !== 'string' || !SHA256_RE.test(sha)) {
    return '缺少有效的源文件哈希（source_sha256 必须是 64 位小写十六进制；服务端会以 422 DOCUMENT_SELECTION_INVALID 拒绝），不能作为显式来源提交'
  }
  const parser = document?.parser_version
  if (typeof parser !== 'string' || parser.length < 1 || parser.length > MAX_PARSER_VERSION_CHARS) {
    return `解析器版本缺失或超过 ${MAX_PARSER_VERSION_CHARS} 字符（服务端会以 422 DOCUMENT_SELECTION_INVALID 拒绝），不能作为显式来源提交`
  }
  return ''
}

export interface PruneResult {
  /** 继续保留的选择（顺序不变） */
  keep: string[]
  /** 已从可检索列表里消失的 id */
  vanished: string[]
  /** 还在列表里、但身份（版本/源哈希/解析器）与选择时不同的 id */
  changed: string[]
  /** 当前缺少完整身份（服务端会以 422 拒绝）的 id */
  unusable: string[]
}

/** 把 undefined / null 统一成「未知」，这样 undefined 与 null 不会被误判成两种状态。 */
function norm(value: string | number | null | undefined): string | number | null {
  return value === undefined || value === null ? null : value
}

export function identityOf(document: SelectableDocument): SelectionIdentity {
  return {
    doc_version: norm(document?.doc_version) as number | null,
    sha256: norm(document?.sha256) as string | null,
    parser_version: norm(document?.parser_version) as string | null,
  }
}

/** 选择时**知道**的身份，现在不同了（包括变成未知）——只有「当时知道」才谈得上「变了」。 */
function identityChanged(before: SelectionIdentity | undefined, after: SelectionIdentity): boolean {
  if (!before) return false // 没有快照就无从判断：保留，由服务端在提交时裁决
  const fields: (keyof SelectionIdentity)[] = ['doc_version', 'sha256', 'parser_version']
  return fields.some((field) => {
    const was = norm(before[field])
    if (was === null) return false
    return was !== norm(after[field])
  })
}

export function pruneSelection(
  selectedIds: string[],
  documents: SelectableDocument[],
  snapshot: Record<string, SelectionIdentity | undefined> = {},
): PruneResult {
  const byId = new Map((documents || []).map((doc) => [doc.document_id as string, doc]))
  const keep: string[] = []
  const vanished: string[] = []
  const changed: string[] = []
  const unusable: string[] = []
  for (const id of selectedIds || []) {
    const doc = byId.get(id)
    if (!doc) {
      vanished.push(id)
      continue
    }
    if (selectionProblem(doc)) {
      // 现在缺字段：连「是哪一版」都说不清，比「换了版本」更该直说。
      unusable.push(id)
      continue
    }
    if (identityChanged(snapshot?.[id], identityOf(doc))) {
      changed.push(id)
      continue
    }
    keep.push(id)
  }
  return { keep, vanished, changed, unusable }
}

export const SELECTION_CHANGED_TEXT =
  '有已选文件在选中之后换了版本（或重新解析过）：已自动取消对这些文件的选择，请重新确认版本后再提问。'

export const SELECTION_VANISHED_TEXT =
  '有已选文件已从可检索列表里消失（可能被撤回或改为不可检索）：已取消对这些文件的选择。'

export const SELECTION_UNUSABLE_TEXT =
  '有已选文件当前缺少完整身份（版本 / 源文件哈希 / 解析器版本），服务端会以 422 拒绝：已取消对这些文件的选择。'

/** 刷新后要如实说出来的话；什么都没变时返回 null（不制造噪音）。 */
export function selectionPruneNotice(result: PruneResult | null | undefined): string | null {
  if (!result) return null
  const parts: string[] = []
  if (result.changed.length) parts.push(`${SELECTION_CHANGED_TEXT}（${result.changed.length} 个）`)
  if (result.vanished.length) parts.push(`${SELECTION_VANISHED_TEXT}（${result.vanished.length} 个）`)
  if (result.unusable.length) parts.push(`${SELECTION_UNUSABLE_TEXT}（${result.unusable.length} 个）`)
  return parts.length ? parts.join('　') : null
}
