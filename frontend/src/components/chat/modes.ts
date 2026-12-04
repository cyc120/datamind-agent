/**
 * 「问数范围」的取值与标签——**唯一来源**。
 *
 * 这里有一套必须说清的层次：**界面上的范围** 与 **服务端接受的 mode** 不是一回事。
 *
 *   * 服务端契约（`GET /openapi.json`，`ChatRequest.mode`）只有四个值：
 *     `auto` / `sql` / `rag` / `industrial`；
 *   * 界面给用户六个选项（多出「零售问数 / Chinook 音乐库 / 工业问数（模型）」），
 *     因为它们真正的区别在 **scope**：前两者都发给服务端 `mode: 'sql'`，
 *     只是 `database_sources` 不同（见 `views/MainPage.vue::buildPayload`）。
 *
 * 因此：**新增一个下拉选项必须同时补上 `buildPayload` 的映射**，否则用户选它、
 * 服务端收到 `auto`，界面与实际悄悄不一致（`tests/test_frontend_modes.py` 里有一条
 * 「每个界面取值都要有映射」的覆盖判据盯着这件事）。
 */

export interface ModeOption {
  value: string
  label: string
}

/** 界面上的范围选项（顺序即下拉顺序）。 */
export const MODE_OPTIONS: ModeOption[] = [
  { value: 'auto', label: '自动判断' },
  { value: 'retail', label: '零售问数' },
  { value: 'chinook', label: 'Chinook 音乐库' },
  { value: 'rag', label: '文档问答' },
  { value: 'industrial', label: '工业温度核验' },
  { value: 'industrial_sql', label: '工业问数（模型）' },
]

/** 界面取值集合（判据据此核对 `buildPayload` 是否每个都有映射）。 */
export const UI_MODES: string[] = MODE_OPTIONS.map((option) => option.value)

export function isUiMode(value?: string | null): boolean {
  return typeof value === 'string' && UI_MODES.includes(value)
}

export function modeLabel(value?: string | null): string {
  const hit = MODE_OPTIONS.find((option) => option.value === value)
  return hit ? hit.label : (typeof value === 'string' && value.trim() ? value : '自动判断')
}
