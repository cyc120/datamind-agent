/**
 * 草稿：**每个会话各存各的**，切走再回来时输入框里的字还在。
 *
 * 大众 AI 应用的常规行为。此前问数页的输入框是纯组件内状态：点一下侧边栏的另一个会话，
 * 正在写的那段问题就没了（写了一半的长问题很常见——尤其是要贴一段工序/批次描述时）。
 *
 * 三条纪律：
 *
 * 1. **按会话隔离**：草稿跟着会话走，不串味。没有活动会话时用 `new` 这一格（「新对话」的草稿）。
 * 2. **空白不落盘**：只有空白的输入等于没有草稿，此时**删除**键而不是存一个空串
 *    （否则 localStorage 会被一堆空键占着，且「有没有草稿」这件事变得不可读）。
 * 3. **落盘失败不算错**：隐私模式/存储被禁时写不进去，本次会话内的输入照旧可用——
 *    与 `useSessions`/`useModelAccess` 里对 localStorage 的处理同一套口径。
 *
 * 键名与长度上限都在这里，存储可注入，因此这些规则可以被直接跑出来。
 */

export const DRAFT_PREFIX = 'datamind.chat.draft.'
/** 「新对话」那一格：还没有会话 id 时用它，保证多个新对话共享同一份草稿。 */
export const NEW_DRAFT_SLOT = 'new'
/** 单份草稿的长度上限（后端对 question 也有上限，存更长没有意义，只会把存储塞满）。 */
export const MAX_DRAFT_CHARS = 8000

export interface DraftStore {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
  removeItem(key: string): void
}

/** 会话 id → 存储键。**净化**：只留字母数字与 `-_.`，其余折成 `_`，再截断到 64 字符。 */
export function draftKey(sessionKey?: string | null): string {
  const raw = typeof sessionKey === 'string' ? sessionKey.trim() : ''
  const safe = raw.replace(/[^A-Za-z0-9\-_.]/g, '_').slice(0, 64)
  return `${DRAFT_PREFIX}${safe || NEW_DRAFT_SLOT}`
}

function defaultStore(): DraftStore | null {
  try {
    const storage = (globalThis as { localStorage?: DraftStore }).localStorage
    return storage ?? null
  } catch {
    // 某些环境下**读取** localStorage 本身就会抛（隐私模式/沙箱）
    return null
  }
}

/** 读草稿；没有、读不出来、或存的不是字符串 → 空串（不猜内容）。 */
export function readDraft(sessionKey?: string | null, store?: DraftStore | null): string {
  const target = store === undefined ? defaultStore() : store
  if (!target) return ''
  try {
    const raw = target.getItem(draftKey(sessionKey))
    return typeof raw === 'string' ? raw : ''
  } catch {
    /* 隐私模式/存储被禁：读不出来就当没有草稿，不影响这次输入 */
    return ''
  }
}

/** 写草稿。空白 → 删除该键（见模块注释第 2 条）；超长截断；失败静默但可解释。 */
export function writeDraft(
  sessionKey: string | null | undefined,
  text: string | null | undefined,
  store?: DraftStore | null,
): void {
  const target = store === undefined ? defaultStore() : store
  if (!target) return
  const value = typeof text === 'string' ? text : ''
  const key = draftKey(sessionKey)
  try {
    if (!value.trim()) {
      target.removeItem(key)
      return
    }
    target.setItem(key, value.slice(0, MAX_DRAFT_CHARS))
  } catch {
    /* 隐私模式/存储被禁：写不进去不影响本次会话内的显示 */
  }
}

/** 明确清掉某会话的草稿（发送成功后调用）。 */
export function clearDraft(sessionKey?: string | null, store?: DraftStore | null): void {
  const target = store === undefined ? defaultStore() : store
  if (!target) return
  try {
    target.removeItem(draftKey(sessionKey))
  } catch {
    /* 同上：存储不可用不是错误 */
  }
}
