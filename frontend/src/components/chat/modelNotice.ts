/**
 * 问数页顶部的「模型配置」提示：**在提问之前**告诉用户会失败的那件事。
 *
 * 此前问数页只读「服务健康」（`/health`），从不读「模型配置」（`/v1/model/config`）：
 * 没填密钥的用户要**先问一次、拿一个失败的回答**，才知道要去「模型接入」填写。
 * 大众 AI 应用的常规做法是把这件事前置。
 *
 * 三条不许含糊的界线（`useModelAccess` 的模块注释已说明这三个事实互不蕴含）：
 *
 *  1. `has_key === true` **不等于**模型可用——密钥存在只说明「配了」，
 *     连通性要另做检测（`POST /v1/model/config/test`）。所以这里**只在缺密钥时提示**，
 *     密钥存在时**什么都不说**：说「模型已就绪」是伪造证据。
 *  2. `configState === 'checking'` 时**什么都不说**：还不知道，不能先报一个假警。
 *  3. `configState === 'error'`（配置读不出来）时**不说「没配密钥」**（那是猜），
 *     只说「读不到配置、因此无法确认」——未知不等于没有。
 */

export type ModelConfigState = 'checking' | 'ok' | 'error'

export interface ModelNotice {
  /** 是否显示 */
  show: boolean
  /** 提示正文（show=false 时为空串） */
  text: string
  /** 动作链接的文案 */
  linkText: string
  /** 站内目标（模型接入页） */
  to: string
  /** 语气：warn=确实缺密钥（照做就好）；unknown=读不到配置（无法确认） */
  tone: 'warn' | 'unknown' | 'none'
}

export const MODEL_MISSING_TEXT =
  '还没有配置模型密钥：现在提问会以「模型未配置」失败。请到「模型接入」填写并保存密钥，然后再回来提问。'

export const MODEL_CONFIG_UNKNOWN_TEXT =
  '读不到模型配置，因此无法确认密钥是否已填写。问答可能失败；可以到「模型接入」查看当前配置。'

const HIDDEN: ModelNotice = { show: false, text: '', linkText: '', to: '/model', tone: 'none' }

/** 唯一判定入口。`hasKey` 只接受严格的 `false` 才算「确实没配」。 */
export function modelNotice(
  configState: ModelConfigState | null | undefined,
  hasKey: boolean | null | undefined,
): ModelNotice {
  if (configState === 'checking' || configState == null) return HIDDEN
  if (configState === 'error') {
    return {
      show: true,
      text: MODEL_CONFIG_UNKNOWN_TEXT,
      linkText: '去「模型接入」查看',
      to: '/model',
      tone: 'unknown',
    }
  }
  // 只有「读到了配置、且明确没有密钥」才报缺密钥。
  if (hasKey === false) {
    return {
      show: true,
      text: MODEL_MISSING_TEXT,
      linkText: '去「模型接入」填写',
      to: '/model',
      tone: 'warn',
    }
  }
  // 密钥存在（或字段未知）：**不提示**，更不说「可用」。
  return HIDDEN
}
