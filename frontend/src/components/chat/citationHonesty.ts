/**
 * 引用卡片里「这段证据是不是机器识别文字」的**唯一**判定与措辞。
 *
 * WHY 单独一个 .ts：后端把这件事作为**三态**交给前端
 * （`datamind/rag_engine.py::_ocr_provenance` → 引用载荷 `contains_unverified_ocr`）：
 *   * `true`  —— 该切片含 OCR / 公式识别文字。切片可以混排原生文字与识别文字，而引用
 *                文本不标识它覆盖了哪些块，所以整条按「未核验」处理；
 *   * `false` —— 有块级身份（`block_ids` 是 `source_blocks` 的子集）且没有任何识别痕迹；
 *   * `null`  —— **未知**（拿不到 `block_ids`，或它与 `source_blocks` 对不上）。
 *
 * 界面原先自己从 `source_blocks` 重新推一个布尔值，于是有两处必然的错误：
 *   ① 服务端说「未知」时界面什么都不说 —— 把未知渲染成「已核对」，正是本仓库反复
 *      拒绝的失败模式（未知 ≠ 没问题）；
 *   ② 缺 `source_blocks` 的历史载荷会**静默丢掉**提醒，而服务端明明标了未核验。
 * 所以判定**以服务端字段为准**；本地识别痕迹只用来把「未知/否」提升为确证 OCR，
 * 永远不用来把「未核验」降级成「没问题」。
 */

export type CitationOcrState = 'verified' | 'ocr' | 'unknown'

/** 只描述本模块真正读的字段：判定不必依赖（也不该改写）共享的 api/types.ts。 */
export interface CitationOcrInput {
  /** 服务端三态标记；字段缺失或 `null` 都表示**未知**，都不是「没问题」 */
  contains_unverified_ocr?: boolean | null
  source_blocks?: Array<{ ocr_confidence?: number | null; formula_latex?: string | null }> | null
}

export const CITATION_OCR_TEXT =
  '此片段含未经核对的机器识别文字：公式和数值请对照原页核验。'

export const CITATION_OCR_UNKNOWN_TEXT =
  '无法确认此片段是否含机器识别文字（服务端未给出该标记）：公式和数值请对照原页核验。'

/** 本地可见的识别痕迹：OCR 置信度（0 也算）或公式识别结果。 */
function hasLocalOcrTraces(citation?: CitationOcrInput | null): boolean {
  const blocks = citation?.source_blocks
  if (!Array.isArray(blocks)) return false
  return blocks.some(
    (block) => typeof block?.ocr_confidence === 'number' || !!block?.formula_latex,
  )
}

export function citationOcrState(citation?: CitationOcrInput | null): CitationOcrState {
  if (citation?.contains_unverified_ocr === true) return 'ocr'
  // 本地看到识别痕迹本身就是确证：即使服务端字段缺失（或与之矛盾），也不能说「没问题」。
  if (hasLocalOcrTraces(citation)) return 'ocr'
  if (citation?.contains_unverified_ocr === false) return 'verified'
  return 'unknown'
}

/** 未核验或未知时给出**唯一**措辞；确认是原生文字时返回 null（不渲染任何提示）。 */
export function citationOcrText(citation?: CitationOcrInput | null): string | null {
  const state = citationOcrState(citation)
  if (state === 'ocr') return CITATION_OCR_TEXT
  if (state === 'unknown') return CITATION_OCR_UNKNOWN_TEXT
  return null
}
