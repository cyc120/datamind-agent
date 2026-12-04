import { inject, onBeforeUnmount, onMounted, provide, ref, type InjectionKey } from 'vue'
import { me, type WikiGetGroup } from '../../api/client'

const groupKey: InjectionKey<WikiGetGroup> = Symbol('Wiki GET requests')

export function useWikiRequests() {
  return inject(groupKey, undefined)
}

export function provideWikiRequests() {
  const epoch = ref(0)
  const pending = new Map<string, Promise<unknown>>()
  let identity: string | undefined
  let probe = 0
  let active = true
  let identityCheck: Promise<void> | undefined
  const group: WikiGetGroup = async <T>(path: string, read: () => Promise<T>) => {
    const originalEpoch = epoch.value
    while (identityCheck) await identityCheck
    if (!active || epoch.value !== originalEpoch) throw new Error('Wiki 身份已变更')
    if (identity === undefined) return read()
    const key = JSON.stringify([identity, path])
    const previous = pending.get(key)
    if (previous) return previous as Promise<T>
    const started = epoch.value
    const promise = read().then(value => {
      if (!active || started !== epoch.value) throw new Error('Wiki 身份已变更')
      return value
    }).finally(() => {
      if (pending.get(key) === promise) pending.delete(key)
    })
    pending.set(key, promise)
    return promise
  }
  async function refreshIdentity() {
    const current = ++probe
    let next: string | undefined
    try {
      const session = await me()
      next = JSON.stringify([session.user?.user_id, session.user?.roles, session.csrf_token])
    } catch { /* 身份未知期间各请求单独读取。 */ }
    if (current !== probe || !active) return
    if (identity !== undefined && identity !== next) {
      pending.clear()
      epoch.value++
    }
    identity = next
  }
  function checkIdentity() {
    const task = refreshIdentity().finally(() => {
      if (identityCheck === task) identityCheck = undefined
    })
    identityCheck = task
  }
  checkIdentity()
  provide(groupKey, group)
  onMounted(() => {
    window.addEventListener('focus', checkIdentity)
  })
  onBeforeUnmount(() => {
    active = false
    pending.clear()
    window.removeEventListener('focus', checkIdentity)
  })
  return epoch
}
