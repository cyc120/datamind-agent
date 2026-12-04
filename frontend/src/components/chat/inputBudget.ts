/**
 * 提问长度预算：**别让用户撞服务端的 422**。
 *
 * 服务端契约：`datamind/api.py` 里 `ChatPayload.question = Field(min_length=1, max_length=2000)`。
 * 超过就直接 422（`HTTP_422` 验证错误）——用户看到的是一次「运行失败」，而不是「你贴的内容太长了」。
 * 而贴一段工序记录再问，恰恰是这类应用最常见的用法。
 *
 * 三条取舍：
 *
 * 1. **不做静默截断**：给输入框加 `maxlength` 会让浏览器**悄悄吃掉**粘贴内容的后半段——
 *    用户以为问题完整发出去了。这里宁可**拒发并说清楚**，把原文留在输入框里让用户自己删。
 * 2. **提前提示**：接近上限时就把「还能输入 N 字」显示出来，而不是等到撞墙。
 * 3. **常量必须与服务端一致**：`QUESTION_MAX_CHARS` 由判据跨语言比对（`ChatPayload` 的
 *    `max_length`），免得两边漂移——漂移的后果正是「前端以为能发、服务端拒收」。
 */

/** 与服务端 `ChatPayload.question` 的 `max_length` 保持一致（判据会比对）。 */
export const QUESTION_MAX_CHARS = 2000

/** 剩余多少字开始提示（不至于刷屏，但够用户反应）。 */
export const BUDGET_NOTICE_AT = 200

export type BudgetLevel = 'ok' | 'near' | 'over'

export interface QuestionBudget {
  length: number
  max: number
  remaining: number
  level: BudgetLevel
  /** 要在输入框附近显示的一行字；`ok` 且不接近上限时为空串（不制造噪音）。 */
  notice: string
}

/** 超限时的措辞（`submit` 与 `send` 两条路径共用同一份，避免两种说法）。 */
export function questionTooLongText(length: number, max: number = QUESTION_MAX_CHARS): string {
  const over = Math.max(0, length - max)
  return `问题太长了，没有发出这次请求：服务端上限 ${max} 字，当前 ${length} 字（超出 ${over} 字）。请删减后再发送。`
}

/** 算一次预算。**不改动文本**——截断是浏览器/框架最容易悄悄做的事，这里不做。 */
export function questionBudget(text?: string | null, max: number = QUESTION_MAX_CHARS): QuestionBudget {
  const value = typeof text === 'string' ? text : ''
  const length = value.length
  const remaining = max - length
  if (length > max) {
    return { length, max, remaining, level: 'over', notice: questionTooLongText(length, max) }
  }
  if (remaining <= BUDGET_NOTICE_AT) {
    return { length, max, remaining, level: 'near', notice: `还能输入 ${remaining} 字（上限 ${max} 字）。` }
  }
  return { length, max, remaining, level: 'ok', notice: '' }
}

/** 能不能发（唯一判据：不超上限；空内容由调用方另行判断）。 */
export function withinQuestionBudget(text?: string | null, max: number = QUESTION_MAX_CHARS): boolean {
  return questionBudget(text, max).level !== 'over'
}
