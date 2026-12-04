import type { WikiGetGroup } from '../../api/client'
export type WikiError = Error & { errorCode?: string; status?: number }

/** 拆信封：#3/#4 返回裸对象，#7 返回 `{data, meta, paging, warnings}`，两种都认。 */
interface WikiRead<T> {
  data: T
  meta: Record<string, any> | null
  paging: Record<string, any> | null
  warnings: string[]
}

function unwrap<T>(body: any): WikiRead<T> {
  const enveloped =
    body && typeof body === 'object' && 'data' in body &&
    ('meta' in body || 'paging' in body || 'warnings' in body)
  if (!enveloped) {
    return { data: body as T, meta: null, paging: null, warnings: [] }
  }
  return {
    data: body.data as T,
    meta: body.meta ?? null,
    paging: body.paging ?? null,
    warnings: Array.isArray(body.warnings) ? body.warnings.map(String) : [],
  }
}

/** 与 client.ts 的 `apiError` 同形：错误码优先取 `detail.error_code`，框架 422 折成一行。 */
async function toWikiError(res: Response, name: string): Promise<WikiError> {
  let message = ''
  let code = ''
  try {
    const body = await res.json()
    const detail = body?.detail
    if (typeof detail === 'string') {
      message = detail
    } else if (Array.isArray(detail)) {
      code = 'VALIDATION_ERROR'
      message = detail
        .map((item: any) => {
          const loc = Array.isArray(item?.loc) ? item.loc.filter((k: any) => k !== 'body').join('.') : ''
          const msg = typeof item?.msg === 'string' ? item.msg : JSON.stringify(item)
          return loc ? `${loc}: ${msg}` : msg
        })
        .join('; ')
    } else if (detail && typeof detail === 'object') {
      code = typeof detail.error_code === 'string' ? detail.error_code : ''
      const hint = typeof detail.hint === 'string' && detail.hint ? ` ${detail.hint}` : ''
      const extra = detail.details != null ? ` ${JSON.stringify(detail.details)}` : ''
      message = `${code || (typeof detail.message === 'string' ? detail.message : JSON.stringify(detail))}${hint}${extra}`
    }
  } catch {
    /* 空体 / 非 JSON：message 留空，下面回落到状态码 */
  }
  const err = new Error(message || `${name} HTTP ${res.status}`) as WikiError
  err.errorCode = code || `HTTP_${res.status}`
  err.status = res.status
  return err
}

async function loadWiki<T>(path: string): Promise<WikiRead<T>> {
  const res = await fetch(path, { headers: { Accept: 'application/json' } })
  if (!res.ok) throw await toWikiError(res, path)
  return unwrap<T>(await res.json())
}

export function readWiki<T>(path: string, group?: WikiGetGroup): Promise<WikiRead<T>> {
  return group ? group(path, () => loadWiki<T>(path)) : loadWiki<T>(path)
}
