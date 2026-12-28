import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api, refreshSessionWithStatus, tokenStore } from '@/lib/api'
import { applyLocalePreference } from '@/lib/i18n'

export interface AdminUser {
  id: string
  username: string
  displayName: string
  role: string
  preferences?: Record<string, any>
}

function isTransientAuthError(error: unknown): boolean {
  const status = Number((error as any)?.status)
  return status === 0 || status === 429 || status >= 500 || (error as any)?.transient === true
}

export const useAuthStore = defineStore('auth', () => {
  const user = ref<AdminUser | null>(null)
  const ready = ref(false)
  const isAdmin = computed(() => user.value?.role === 'admin')
  let bootstrapping: Promise<void> | null = null
  let onlineRetryHandler: (() => void) | null = null
  let profileWrite: Promise<void> = Promise.resolve()

  function apply(payload: { accessToken: string; user: AdminUser }) {
    detachOnlineRetry()
    tokenStore.set(payload.accessToken)
    user.value = payload.user
    applyLocalePreference(payload.user?.preferences?.language)
  }

  function clearSession() {
    detachOnlineRetry()
    tokenStore.clear()
    user.value = null
  }

  function detachOnlineRetry() {
    if (onlineRetryHandler && typeof window !== 'undefined') {
      window.removeEventListener('online', onlineRetryHandler)
    }
    onlineRetryHandler = null
  }

  function attachOnlineRetry() {
    if (onlineRetryHandler || typeof window === 'undefined') return
    const retry = async () => {
      detachOnlineRetry()
      if (user.value) return
      try {
        await bootstrap(true)
      } catch {
        /* still offline: the next online event will retry again */
      }
      if (isAdmin.value) {
        window.dispatchEvent(new Event('solune:admin-session-restored'))
      }
    }
    onlineRetryHandler = retry
    window.addEventListener('online', retry)
  }

  function bootstrap(force = false): Promise<void> {
    if (ready.value && !force) return Promise.resolve()
    if (bootstrapping) return bootstrapping
    if (force) ready.value = false
    bootstrapping = (async () => {
      let transientFailure = false
      try {
        if (tokenStore.get()) {
          try {
            const me = await api('/auth/me')
            user.value = me.user
          } catch (error) {
            if (isTransientAuthError(error)) {
              // Keep the token so recovery works once the network/5xx outage passes.
              transientFailure = true
              attachOnlineRetry()
            } else {
              tokenStore.clear()
              user.value = null
            }
          }
        }
        if (!user.value && !transientFailure) {
          const outcome = await refreshSessionWithStatus()
          const data = outcome.data
          if (data?.user) user.value = data.user
          else if (data?.accessToken || tokenStore.get()) {
            try {
              const me = await api('/auth/me')
              user.value = me.user
            } catch (error) {
              if (isTransientAuthError(error)) attachOnlineRetry()
              else {
                tokenStore.clear()
                user.value = null
              }
            }
          } else if (outcome.transient) {
            attachOnlineRetry()
          }
        }
        applyLocalePreference(user.value?.preferences?.language)
        if (user.value) detachOnlineRetry()
      } finally {
        ready.value = true
        bootstrapping = null
      }
    })()
    return bootstrapping
  }

  async function login(username: string, password: string) {
    const data = await api('/auth/login', { method: 'POST', body: { username, password, deviceName: 'Admin Console' }, auth: false })
    apply(data)
    return data.user as AdminUser
  }

  async function setup(username: string, password: string, displayName?: string) {
    const data = await api('/auth/setup', { method: 'POST', body: { username, password, displayName }, auth: false })
    apply(data)
    return data.user as AdminUser
  }

  async function logout() {
    try {
      await api('/auth/logout', { method: 'POST', body: {} })
    } catch {
      /* ignore */
    }
    clearSession()
  }

  async function updateProfile(payload: { preferences?: Record<string, any> }) {
    // Serialize profile writes so rapid toggles cannot commit/apply responses out of order.
    const run = async () => {
      const data = await api('/auth/me', { method: 'PATCH', body: payload })
      user.value = data.user
      return data.user as AdminUser
    }
    const result = profileWrite.then(run, run)
    profileWrite = result.then(
      () => undefined,
      () => undefined,
    )
    return result
  }

  return { user, ready, isAdmin, bootstrap, login, setup, logout, clearSession, updateProfile }
})
