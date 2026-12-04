/**
 * 输入法（IME）合成期间的按键：**绝不能当成快捷键**。
 *
 * 这是中文用户最常踩的一类交互缺陷，而且后果都不轻：
 *
 *   * 输入框里按 **Enter 选字**（合成中）会被当成「发送」——半句话直接发出去；
 *   * 编辑框里按 **Esc 取消候选**会被当成「取消编辑」——刚写的改写没了；
 *   * 更糟的是全局的 Esc：正在生成时按 Esc 是**停止生成**，合成中的 Esc 会误停这次运行。
 *
 * 判定要看两个字段，缺一不可：
 *
 *   * `event.isComposing`：标准字段，合成期间为 true；
 *   * `event.keyCode === 229`：部分浏览器/输入法在合成期只给这个经典标记（isComposing 可能缺失）。
 *
 * 还有一条顺序纪律：**先判合成、再 preventDefault**。对「选字用的 Enter」调用 preventDefault
 * 会打断输入法本身的候选提交，反而是坏体验。所以调用方必须在 preventDefault 之前 return。
 */

export interface KeyLike {
  isComposing?: boolean
  keyCode?: number
}

/** 这次按键是否发生在输入法合成期间。 */
export function isComposingKey(event?: KeyLike | null): boolean {
  if (!event) return false
  if (event.isComposing === true) return true
  return event.keyCode === 229
}
