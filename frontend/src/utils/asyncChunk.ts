import { defineAsyncComponent, h, type AsyncComponentLoader, type Component } from 'vue'
import type { Router } from 'vue-router'
import AsyncPaneFallback from '../components/ui/AsyncPaneFallback.vue'

/**
 * 异步分包失配 / 加载失败兜底：
 *
 * WHY 需要这一层：
 * `npm run deploy` 使用 `vite build --emptyOutDir`，每次重建都会删除旧的哈希分包
 * （例如 `WikiPage-xxxx.js`、`WikiEntryPage-xxxx.js`）。
 * 如果用户在旧标签页中停留，重建后点击「查看草稿 →」或任何懒加载路由，旧分包会返回 404。
 * 裸写 `defineAsyncComponent(() => import(...))` 没有任何错误界面，Vue 会静默渲染为空注释节点，
 * 导致整个主内容区白屏。
 *
 * 策略：
 * 1. 识别动态模块/CSS 预加载失败错误；
 * 2. 借助 sessionStorage 防环标记，对同一目标地址在冷却窗口内自动整页刷新一次，
 *    拉回最新 `index.html`（服务端已带 `Cache-Control: no-store`）并直接落回当前深链；
 * 3. 若刷新后仍失败（例如断网或后端未启动），不再死循环，直接渲染清晰可操作的错误恢复卡片。
 */

const RELOAD_STORAGE_KEY = 'datamind:chunk-reload-guard'
const RELOAD_COOLDOWN_MS = 15_000

const CHUNK_ERROR_PATTERNS = [
  /failed to fetch dynamically imported module/i,
  /importing a module script failed/i,
  /error loading dynamically imported module/i,
  /unable to preload css/i,
  /loading (?:css )?chunk .* failed/i,
  /chunkloaderror/i,
]

export function isChunkLoadError(error: unknown): boolean {
  if (!error) return false
  const text =
    typeof error === 'string'
      ? error
      : error instanceof Error
        ? `${error.name}: ${error.message}`
        : typeof error === 'object' && 'message' in error
          ? String((error as { message?: unknown }).message ?? '')
          : String(error)
  return CHUNK_ERROR_PATTERNS.some((pattern) => pattern.test(text))
}

interface ReloadGuard {
  href: string
  at: number
}

function readReloadGuard(): ReloadGuard | null {
  try {
    const raw = window.sessionStorage.getItem(RELOAD_STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<ReloadGuard>
    if (typeof parsed.href === 'string' && typeof parsed.at === 'number') {
      return { href: parsed.href, at: parsed.at }
    }
  } catch {
    // 隐私模式或存储受限：按无记录处理
  }
  return null
}

function writeReloadGuard(guard: ReloadGuard): void {
  try {
    window.sessionStorage.setItem(RELOAD_STORAGE_KEY, JSON.stringify(guard))
  } catch {
    // 忽略存储写入受限
  }
}

/**
 * 遇到过期分包时触发一次受保护的整页刷新。
 * 返回 `true` 表示已经触发刷新；返回 `false` 表示短时间内已为该地址刷新过，避免死循环。
 */
export function recoverFromChunkError(targetHref?: string): boolean {
  if (typeof window === 'undefined') return false
  const nextHref = targetHref || window.location.href
  const now = Date.now()
  const previous = readReloadGuard()
  if (previous && previous.href === nextHref && now - previous.at < RELOAD_COOLDOWN_MS) {
    return false
  }
  writeReloadGuard({ href: nextHref, at: now })
  // hash 路由下，仅改 location.href 的 hash 片段不会向服务器重新请求 index.html，
  // 所以若目标地址与当前地址不同，必须先对齐 URL，再显式 reload。
  if (nextHref !== window.location.href) {
    window.location.replace(nextHref)
  }
  window.location.reload()
  return true
}

export interface ResilientAsyncOptions {
  label: string
  backTo?: string
  timeout?: number
}

/** 带加载态、过期分包自动刷新自愈与非白屏兜底卡片的异步组件工厂。 */
export function defineResilientAsyncComponent<T extends Component = Component>(
  loader: AsyncComponentLoader<T>,
  options: ResilientAsyncOptions,
): Component {
  let lastDetail = ''
  return defineAsyncComponent({
    loader: () =>
      Promise.resolve()
        .then(() => loader())
        .catch((err: unknown) => {
          lastDetail = err instanceof Error ? err.message : String(err || '')
          if (isChunkLoadError(err) && recoverFromChunkError(window.location.href)) {
            // 浏览器正在整页刷新拉取新产物：保持加载态，避免闪现错误卡片
            return new Promise<T>(() => {})
          }
          throw err
        }),
    delay: 120,
    timeout: options.timeout ?? 20_000,
    loadingComponent: () =>
      h(AsyncPaneFallback, {
        kind: 'loading',
        label: options.label,
        backTo: options.backTo,
      }),
    errorComponent: () =>
      h(AsyncPaneFallback, {
        kind: 'error',
        label: options.label,
        detail: lastDetail,
        backTo: options.backTo,
      }),
  })
}

/** 安装全局 Vite 预加载错误监听与 Vue Router 懒加载路由自愈。 */
export function installChunkErrorRecovery(router: Router): void {
  if (typeof window !== 'undefined') {
    window.addEventListener('vite:preloadError', (event) => {
      if (recoverFromChunkError(window.location.href)) {
        event.preventDefault()
      }
    })
  }
  router.onError((error, to) => {
    if (!isChunkLoadError(error)) return
    const targetHref = to
      ? new URL(router.resolve(to).href, window.location.href).href
      : window.location.href
    recoverFromChunkError(targetHref)
  })
}
