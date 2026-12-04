/**
 * 代码块的「复制」按钮：在每个渲染出来的围栏代码块上挂一个按钮。
 *
 * 大众 AI 应用里，回答里的代码/命令块右上角都有一个复制按钮——用户要的往往就是那段 SQL/命令，
 * 而不是整条回答（消息级「复制」已经有了，但它会把整段说明文字一起复制走）。
 *
 * WHY 用字符串装饰而不是改渲染器：`components/wiki/markdown.ts` 是词条页与聊天页**共用**的
 * 安全渲染器，往它的输出里塞聊天专用的按钮会把界面关切渗进那个模块（而且词条正文不需要这个按钮）。
 * 这里只在**渲染完成之后**、对渲染器写出来的固定形状做一次插入：
 *
 *   `<pre class="md-pre" …><code>…</code></pre>` → `<pre class="md-pre" …><button …>复制代码</button><code>…</code></pre>`
 *
 * 安全性：插入的是**常量**字符串；代码正文一个字节都不动（它已经被渲染器转义过了）。
 * 因此这个函数是纯的、可被判据直接跑的：断言按钮出现、且正文完全不变。
 */

/** 按钮的类名与文案（组件与样式都按它来，避免三处各写一份）。 */
export const CODE_COPY_CLASS = 'md-copy'
export const CODE_COPY_LABEL = '复制代码'

/** 渲染器写出的围栏块开标签（只匹配这一种形状，不猜别的）。 */
const PRE_OPEN = /<pre class="md-pre"([^>]*)>/g

/**
 * 给每个围栏代码块插入复制按钮。
 *
 * 只做「在开标签之后插一个按钮」，不做任何解析/改写：`[^>]*` 不会跨过 `>`，
 * 因此不可能插进代码正文里（正文在 `<code>` 内部，且其中的 `<` 早已是 `&lt;`）。
 */
export function decorateCodeBlocks(html?: string | null): string {
  const source = typeof html === 'string' ? html : ''
  if (!source.includes('<pre class="md-pre"')) return source
  return source.replace(
    PRE_OPEN,
    (_whole, attrs: string) =>
      `<pre class="md-pre"${attrs}><button type="button" class="${CODE_COPY_CLASS}" data-code-copy>${CODE_COPY_LABEL}</button>`,
  )
}
