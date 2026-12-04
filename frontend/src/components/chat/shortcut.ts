/**
 * 快捷键提示要按平台说话。
 *
 * 事实：`Ctrl/⌘+K` 的处理器**两个修饰键都收**（SideNav 里是 `e.ctrlKey || e.metaKey`），
 * 但提示一直写死成「Ctrl K」。在 macOS 上用户看到的就是一个不该按的键——大众应用在这点上
 * 都是按平台显示的（macOS 显示 ⌘K，Windows/Linux 显示 Ctrl K）。
 *
 * 三条纪律：
 *
 * 1. **探测要全面**：`navigator.userAgentData.platform`（新）、`navigator.platform`（旧）、
 *    `navigator.userAgent`（兜底）都看一眼——只看其中一个会在某些浏览器上判断错。
 * 2. **判不出来就当非 Mac**：默认显示 `Ctrl K`。宁可让 Mac 用户多看到一个 Ctrl（他按 ⌘ 也照样
 *    生效，因为处理器两个都收），也不要在 Windows 上显示一个根本按不出来的 ⌘。
 * 3. 提示文案的唯一来源在这里，组件不要再写死字符串。
 */

export const NEW_CHAT_SHORTCUT_MAC = '⌘K'
export const NEW_CHAT_SHORTCUT_OTHER = 'Ctrl K'
export const EDIT_SUBMIT_SHORTCUT_MAC = '⌘+Enter'
export const EDIT_SUBMIT_SHORTCUT_OTHER = 'Ctrl+Enter'
export const TOGGLE_SIDEBAR_SHORTCUT_MAC = '⌘\\'
export const TOGGLE_SIDEBAR_SHORTCUT_OTHER = 'Ctrl \\'

/** 是否 macOS / iOS 这类用 ⌘ 的平台。判不出来 → false（见纪律 2）。 */
export function isMacLike(platform?: string | null): boolean {
  const value = typeof platform === 'string' ? platform : ''
  return /mac|iphone|ipad|ipod|darwin/i.test(value)
}

/** 新对话的快捷键提示。 */
export function newChatShortcutLabel(platform?: string | null): string {
  return isMacLike(platform) ? NEW_CHAT_SHORTCUT_MAC : NEW_CHAT_SHORTCUT_OTHER
}

/** 编辑框提交（重新提问）的快捷键提示。 */
export function editSubmitShortcutLabel(platform?: string | null): string {
  return isMacLike(platform) ? EDIT_SUBMIT_SHORTCUT_MAC : EDIT_SUBMIT_SHORTCUT_OTHER
}

/** 展开/收起侧边栏的快捷键提示。 */
export function toggleSidebarShortcutLabel(platform?: string | null): string {
  return isMacLike(platform) ? TOGGLE_SIDEBAR_SHORTCUT_MAC : TOGGLE_SIDEBAR_SHORTCUT_OTHER
}

/**
 * 当前环境的平台线索（拼成一段字符串给上面两个函数判断）。
 * 在无 `navigator` 的环境（测试/SSR）返回空串 → 判定为非 Mac。
 */
export function currentPlatformBlob(): string {
  const nav = (globalThis as { navigator?: { userAgentData?: { platform?: string }; platform?: string; userAgent?: string } }).navigator
  if (!nav) return ''
  const parts = [nav.userAgentData?.platform, nav.platform, nav.userAgent]
    .map((value) => (typeof value === 'string' ? value : ''))
    .filter((value) => value !== '')
  return parts.join(' | ')
}
