/**
 * 证据图的**加载状态**与措辞：把「这次运行没有证据」和「证据没读出来」分开。
 *
 * 此前的真实问题：`getEvidence()` 失败被 `catch { /* 证据图不可用不阻断对话 *\/ }` **静默吞掉**
 * （两处：本次运行与历史会话回放）。证据区于是显示「0 节点」的空图，用户**分不清**
 * 下面两件完全不同的事：
 *
 *   * 这次运行确实没有产生证据（例如被澄清、证据不足而拒绝作答）；
 *   * 证据**读取失败**了（网络/服务端问题），本来可能有证据。
 *
 * 前者是结论，后者是缺口。把缺口显示成结论就是伪造事实，所以这里给失败态单独一条措辞
 * （带原始原因）与一个**重试**入口；而 0 节点只在**确实加载成功**时才说「没有产生证据」。
 */

export type EvidenceLoad = 'idle' | 'loading' | 'loaded' | 'failed'

export interface EvidenceStatus {
  state: EvidenceLoad
  /** 已加载到的节点数（只有 state==='loaded' 时有意义） */
  nodeCount: number
  /** state==='failed' 时的原因文本（由调用方用统一的错误措辞生成） */
  reason?: string
}

export type EvidenceNoticeTone = 'none' | 'loading' | 'empty' | 'error'

export interface EvidenceNotice {
  tone: EvidenceNoticeTone
  /** 要显示的话（tone==='none' 时为空串） */
  text: string
  /** 是否给出重试入口（只有失败态需要） */
  canRetry: boolean
}

export const EVIDENCE_LOADING_TEXT = '正在加载证据图…'

export const EVIDENCE_EMPTY_TEXT =
  '这次运行没有产生证据节点（例如被澄清、或证据不足而拒绝作答）。没有节点不等于没有回答，回答正文在上面。'

const TONE_NONE: EvidenceNotice = { tone: 'none', text: '', canRetry: false }

export function evidenceNotice(status: EvidenceStatus | null | undefined): EvidenceNotice {
  const state = status?.state ?? 'idle'
  if (state === 'idle') return TONE_NONE
  if (state === 'loading') {
    // 节点已经到了一些就先照常显示图，别用一句「正在加载」把它盖住。
    if ((status?.nodeCount ?? 0) > 0) return TONE_NONE
    return { tone: 'loading', text: EVIDENCE_LOADING_TEXT, canRetry: false }
  }
  if (state === 'failed') {
    const reason = typeof status?.reason === 'string' && status.reason.trim()
      ? status.reason.trim()
      : '未给出原因'
    return {
      tone: 'error',
      // 显式说明「无法确认有没有证据」：这是缺口，不是「没有证据」这个结论。
      text: `证据图没有加载出来：${reason}。因此无法确认这次运行有没有证据；可以重试，或到「运行记录」查看这次运行。`,
      canRetry: true,
    }
  }
  // loaded：真的读到了。0 节点才是「没有产生证据」这个结论。
  if ((status?.nodeCount ?? 0) === 0) {
    return { tone: 'empty', text: EVIDENCE_EMPTY_TEXT, canRetry: false }
  }
  return TONE_NONE
}
