/**
 * 「需要澄清」的结构化补充：服务端把缺项投影成槽位，界面据此让用户**一次补充**。
 *
 * 事实链（R40 之前前端一条都没接）：
 *
 *   * `datamind/api.py::_with_clarification_contract` 在 `status == NEEDS_CLARIFICATION` 时
 *     新增四个键：`clarification_contract_version` / `clarification_missing_slots` /
 *     `clarification_candidates` / `clarification_slot_questions`，其 docstring 写明的意图就是
 *     「让前端能做『一次补充后直接完成』」；
 *   * `datamind/clarification.py` 是槽位契约的唯一实现，五个槽位各自带一句追问
 *     （time_range / metric / grain / object_alias / document_version）；
 *   * 而前端此前只把状态映射成「需要澄清」四个字——**没有候选、没有补充入口**，
 *     用户看到一句规则式话术后就走进死路。
 *
 * 两条硬约束：
 *
 * 1. **只在真的拿到结构化数据时才显示入口**：会话回放（`/v1/sessions/{id}/results`）里
 *    只有终态事件、**没有**这四个键（实测确认），所以历史里的澄清轮次只保留原文，
 *    界面不许凭答案文本猜出「缺哪个槽位」——那是编造。
 * 2. **拿不到槽位追问时用槽位名原样说明**，不编一句像模像样的问句。
 */

export interface ClarificationContract {
  version?: string
  slots: string[]
  candidates: Record<string, string[]>
  questionFor: Record<string, string>
}

export interface ClarificationSlot {
  slot: string
  /** 展示用的追问文本；服务端没给就用槽位名（见约束 2）。 */
  question: string
  /** 可点的候选值；空数组表示这一槽位只能靠用户自己写（界面不造候选）。 */
  candidates: string[]
}

export const CLARIFY_LEAD = '这次提问缺少必要信息，补充后才能完成：'
export const CLARIFY_SEND_LABEL = '补充并重新提问'
export const CLARIFY_NEED_ONE = '先选一个补充项'

function asStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value.filter((item): item is string => typeof item === 'string' && item.trim() !== '')
}

function asRecordOfStringArrays(value: unknown): Record<string, string[]> {
  if (!value || typeof value !== 'object') return {}
  const out: Record<string, string[]> = {}
  for (const [key, raw] of Object.entries(value as Record<string, unknown>)) {
    const list = asStringArray(raw)
    if (list.length) out[key] = list
  }
  return out
}

function asRecordOfStrings(value: unknown): Record<string, string> {
  if (!value || typeof value !== 'object') return {}
  const out: Record<string, string> = {}
  for (const [key, raw] of Object.entries(value as Record<string, unknown>)) {
    if (typeof raw === 'string' && raw.trim()) out[key] = raw.trim()
  }
  return out
}

/** 从一次终态结果里取出澄清契约；没有（或形状不对）时返回 null——**不猜**。 */
export function clarificationFrom(result?: Record<string, any> | null): ClarificationContract | null {
  if (!result || typeof result !== 'object') return null
  const slots = asStringArray((result as Record<string, unknown>).clarification_missing_slots)
  if (!slots.length) return null
  return {
    version: typeof (result as Record<string, unknown>).clarification_contract_version === 'string'
      ? String((result as Record<string, unknown>).clarification_contract_version)
      : undefined,
    slots,
    candidates: asRecordOfStringArrays((result as Record<string, unknown>).clarification_candidates),
    questionFor: asRecordOfStrings((result as Record<string, unknown>).clarification_slot_questions),
  }
}

/** 契约 → 可渲染的槽位列表（保持服务端给的顺序）。 */
export function clarificationSlots(contract?: ClarificationContract | null): ClarificationSlot[] {
  if (!contract || !Array.isArray(contract.slots)) return []
  return contract.slots
    .filter((slot): slot is string => typeof slot === 'string' && slot.trim() !== '')
    .map((slot) => ({
      slot,
      question: contract.questionFor?.[slot] ?? `请补充：${slot}`,
      candidates: contract.candidates?.[slot] ?? [],
    }))
}

/** 是否已经选过至少一项（决定「补充并重新提问」能不能点）。 */
export function hasAnyPick(picks?: Record<string, string> | null): boolean {
  if (!picks) return false
  return Object.values(picks).some((value) => typeof value === 'string' && value.trim() !== '')
}

/**
 * 把原始问题与用户选的补充值合成一条**新的提问**。
 *
 * 为什么拼进问题里而不是只发一个值：把上下文写进这一条本身，即使多轮上文因为长度被裁掉
 * （见 `chat/history.ts`），服务端仍然看得到「原问题 + 这次补充的是什么」。
 * 值按槽位顺序拼接，保持自然语言的读法（界面已经显示了每个值来自哪个槽位）。
 */
export function composeFollowUp(
  originalQuestion: string | null | undefined,
  slots: ClarificationSlot[] | null | undefined,
  picks: Record<string, string> | null | undefined,
): string {
  const original = typeof originalQuestion === 'string' ? originalQuestion.trim() : ''
  const values = (Array.isArray(slots) ? slots : [])
    .map((slot) => (picks?.[slot.slot] ?? '').trim())
    .filter((value) => value !== '')
  if (!values.length) return original
  const supplement = `（补充：${values.join('；')}）`
  return original ? `${original}${supplement}` : `补充：${values.join('；')}`
}
