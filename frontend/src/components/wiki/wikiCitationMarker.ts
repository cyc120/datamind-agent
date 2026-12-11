import type { WikiEvidenceRef } from '../../api/types'

/**
 * 词条正文行内引用 `[n]` 的确定性映射器（纯函数，无 DOM / Vue 依赖）。
 *
 * 与聊天页 `citationMarker.ts` 的区别：
 * - 聊天页引用按顺序数组下标 `[1] -> citations[0]` 对应；
 * - Wiki 词条的 `revision.citations` 显式携带 `{ marker: "[1]", evidence_ref_id: "wev-..." }`，
 *   因此这里只做精确 marker 匹配，不猜下标、不跨版本借用证据。
 */
export interface WikiCitationEntry {
  marker: string
  evidence_ref_id: string
}

export interface ResolvedWikiCitation {
  marker: string
  evidenceRefId: string
  evidence: WikiEvidenceRef | null
}

const MARKER_RE = /^\s*(\[\d{1,3}\])\s*$/

/** 规范化角标文本：只接受单个 `[1]`..`[999]`，非法输入返回 null。 */
export function normalizeMarker(text?: string | null): string | null {
  if (typeof text !== 'string') return null
  const match = MARKER_RE.exec(text)
  if (!match) return null
  const num = Number(match[1].slice(1, -1))
  if (!Number.isSafeInteger(num) || num <= 0) return null
  return `[${num}]`
}

/** 将正文中的 `[n]` 精确映射到 `revision.citations` 与已加载的 `evidence_refs`。 */
export function resolveMarkerCitation(
  markerText: string | null | undefined,
  citations: ReadonlyArray<WikiCitationEntry> | null | undefined,
  evidenceList: ReadonlyArray<WikiEvidenceRef> | null | undefined,
): ResolvedWikiCitation | null {
  const normalized = normalizeMarker(markerText)
  if (!normalized || !Array.isArray(citations) || !citations.length) return null
  const hit = citations.find((item) => normalizeMarker(item?.marker) === normalized)
  if (!hit?.evidence_ref_id) return null
  const evidence = Array.isArray(evidenceList)
    ? evidenceList.find((row) => row.evidence_ref_id === hit.evidence_ref_id) ?? null
    : null
  return {
    marker: normalized,
    evidenceRefId: hit.evidence_ref_id,
    evidence,
  }
}

/** 构造悬停浮卡的简明摘录文案（诚实区分扣留、不可用、未加载和正文摘录）。 */
export function citationPreviewExcerpt(resolved: ResolvedWikiCitation, maxLength = 180): string {
  const ev = resolved.evidence
  if (!ev) return '该引用对应的证据详情未在本次清单中加载（可能因上限截断或权限过滤）。'
  if (ev.excerpt_withheld) return '当前权限无法查看原文摘录。'
  if (ev.source_validity === 'unavailable') return '来源原文暂不可用。'
  const raw = typeof ev.excerpt === 'string' ? ev.excerpt.trim() : ''
  if (!raw) return '当前来源没有可显示的摘录。'
  return raw.length > maxLength ? raw.slice(0, maxLength) + '…' : raw
}
