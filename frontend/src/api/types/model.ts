/* ── 模型接入（GET /v1/model/config）────────────────────────────────────────
   实测 2026-10 在 127.0.0.1:8000 上的真实响应字段如下（照抄接口，不增不减）。
   注意：这份视图只回答「配了没有」——它**不含**任何连通性 / 最近检测结果，
   所以前端不能把它当成「模型可用」。 */
export interface ModelConfigView {
  id?: string | null
  name?: string | null
  protocol?: string | null
  protocol_label?: string | null
  base_url?: string | null
  model?: string | null
  /** 唯一能说明「密钥已配置」的字段；不代表密钥有效 */
  has_key: boolean
  key_masked?: string | null
  max_tokens?: number | null
  timeout_s?: number | null
  auth_style?: string | null
  headers?: Record<string, string> | null
  header_keys?: string[] | null
  has_proxy?: boolean
  /** 代理地址里是否夹带了 user:pass@ —— 为 true 时后端**只**回脱敏地址，凭据不下发 */
  proxy_has_credentials?: boolean
  proxy?: string | null
  note?: string | null
  updated_at?: string | null
  source?: string | null
  defaults?: Record<string, any> | null
  environment_fallback?: boolean
}

/** POST /v1/model/config/test 的响应（后端 providers.test_chat + api.py 补三个字段）。
    成功：{ok:true, model, elapsed_ms, protocol, reply, base_url, configured_model}
    失败：{ok:false, error_code, message, elapsed_ms, model, protocol, base_url, configured_model}
    仅 MODEL_NAME_MISSING 这一条会在 elapsed_ms 之前返回，故这些字段都可缺省。 */
export interface ModelTestResult {
  ok: boolean
  /** MODEL_NOT_FOUND / MODEL_AUTH_FAILED / MODEL_EMPTY_RESPONSE / MODEL_NAME_MISSING … */
  error_code?: string | null
  /** 后端给出的中文原因 */
  message?: string | null
  /** 成功时上游回复的前 120 字 */
  reply?: string | null
  elapsed_ms?: number | null
  model?: string | null
  protocol?: string | null
  base_url?: string | null
  /** 后端实际用于检测的模型（= 解析后的 profile.model） */
  configured_model?: string | null
}

/** SSE 里 `event: trace` 的事件（也是 trace_events 表的一行） */

/* ── 模型接入：多配置（datamind/settings_store.py + datamind/api.py::_profiles_safe）──
   注意 `/v1/model/*` 全部路由都要求 **admin**，**包括读取**：配置里带端点与密钥掩码，
   中间件把它整体归到 admin 权限，所以 GET profile 列表也可能 403 PERMISSION_DENIED，
   UI 不能假设「读得到」。 */

/** 浏览器安全视图（后端 `public_profile()`）：**永不下发凭据值**。 */
export interface ModelProfile {
  id: string
  name: string | null
  protocol: string
  protocol_label: string
  base_url: string | null
  model: string | null
  /** **只**说明密钥字段填过值；既不说明密钥有效，也不说明模型能应答 */
  has_key: boolean
  key_masked: string
  max_tokens: number | null
  timeout_s: number | null
  auth_style: string
  /** 仅非敏感请求头有键值；敏感头（authorization/api-key/cookie…）不在其中 */
  headers: Record<string, string>
  /** 敏感请求头**只回显键名**：值是凭据，读接口也不下发 */
  header_keys: string[]
  has_proxy: boolean
  /** 已配置代理里是否带 user:pass@（凭据不下发，只此布尔量） */
  proxy_has_credentials: boolean
  /** 已去掉 userinfo 的代理地址，可能为 null */
  proxy: string | null
  note: string
  updated_at: string | null
  /** ⚠ create/update 的**返回体**里这个键恒为 false（后端 public_profile 默认参数），
      不能拿它判断「刚保存的成了当前启用」；只有 getModelProfiles() 列表里的 active 可信。 */
  active: boolean
}

/** `GET /v1/model/profiles` 的 protocols：可选协议清单（id 用于回传，label 用于显示） */
export interface ModelProtocolOption {
  id: string
  label: string
}

export interface ModelProfileListResult {
  active: string | null
  items: ModelProfile[]
  protocols: ModelProtocolOption[]
}

/**
 * 新建/更新/探活共用的请求体（后端 ProfileRequest，全部字段可选）。
 *
 * `api_key` 留空（不传或空串）在**更新**时表示「保持原密钥不变」，不是「清空」；
 * 只有 PUT /v1/model/config 把 "clear"/"none"/"-" 解释为清空（见 putModelConfig）。
 * `headers`/`proxy` 留空同样按键级合并保持原值——表单里看不到真实凭据是**设计**，
 * 所以不能把「表单空的」当成「用户想删掉」。
 */
export interface ModelProfileInput {
  id?: string | null
  profile_id?: string | null
  name?: string | null
  protocol?: string | null
  base_url?: string | null
  model?: string | null
  api_key?: string | null
  max_tokens?: number | null
  timeout_s?: number | null
  auth_style?: string | null
  headers?: Record<string, string> | null
  proxy?: string | null
  note?: string | null
  /** 保存后立即激活（后端 save_profile 读 activate） */
  activate?: boolean | null
}

/** 导出项：就是 PROFILE_FIELDS + id，默认（不含密钥）已由 redact_profile 脱敏 */
export interface ModelProfileExportItem {
  id?: string
  name?: string | null
  protocol?: string | null
  base_url?: string | null
  model?: string | null
  /** **仅** include_keys=true 时出现；这是把凭据原样搬走的显式导出 */
  api_key?: string | null
  max_tokens?: number | null
  timeout_s?: number | null
  auth_style?: string | null
  headers?: Record<string, string> | null
  proxy?: string | null
  note?: string | null
}

/** `GET /v1/model/profiles/export`：include_keys 是「这份导出里是否真的带了密钥」的证明 */
export interface ModelProfileExport {
  exported_at: string
  include_keys: boolean
  active: string | null
  profiles: ModelProfileExportItem[]
}

export interface ModelImportResult extends ModelProfileListResult {
  /** 实际写入条数；同名不覆盖，一律作为新配置写入 */
  imported: number
}

/**
 * `DELETE /v1/model/config` 的**唯一**返回体：只说明「已清空」。
 * 刻意不复用 ModelConfigView——那个有 21 个键，混用会让 UI 以为还能读到端点/模型。
 */
export interface ModelConfigCleared {
  has_key: false
  key_masked: ''
  source: 'unset'
}

/** `POST /v1/model/config/models`（后端 providers.list_models + 路由补 base_url/protocol） */
export interface ModelListResult {
  ok: boolean
  /** ok=true 时的上游模型 id 列表（已排序） */
  models?: string[]
  /** 后端实际使用协议；失败响应里也可能带 */
  protocol?: string
  base_url?: string | null
  /** ok=false：MODEL_AUTH_FAILED / REQUEST_FAILED / MODEL_KEY_NOT_INHERITED … */
  error_code?: string | null
  message?: string | null
}
