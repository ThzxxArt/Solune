import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { ApiError, api, refreshSessionWithStatus, tokenStore } from '@/lib/api'
import { applyLocalePreference } from '@/lib/i18n'
import { nativePlatform } from '@/lib/native'
import { resetPluginUi } from '@/lib/plugins'
import { applyTvPreference } from '@/lib/tv'
import type { User } from '@/lib/types'
import { useUiStore } from './ui'

export const useAuthStore = defineStore('auth', () => {
  const user = ref<User | null>(null)
  const ready = ref(false)
  const isAdmin = computed(() => user.value?.role === 'admin')
  const ui = useUiStore()
  let bootstrapping: Promise<void> | null = null
  let onlineRetryHandler: (() => void) | null = null
  let profileWrite: Promise<void> = Promise.resolve()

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
      if (user.value) window.dispatchEvent(new Event('solune:session-restored'))
    }
    onlineRetryHandler = retry
    window.addEventListener('online', retry)
  }

  function syncPreferences(preferences?: Record<string, any> | null) {
    ui.syncPreferences(preferences)
    if (!preferences) return
    applyLocalePreference(preferences.language)
    if (typeof preferences.tvMode === 'boolean') applyTvPreference(preferences.tvMode)
  }

  function apply(payload: { accessToken: string; user: User }) {
    detachOnlineRetry()
    tokenStore.set(payload.accessToken)
    user.value = payload.user
    syncPreferences(payload.user?.preferences)
  }

  function isAuthFailure(error: unknown): boolean {
    return error instanceof ApiError && (error.status === 401 || error.status === 403) && !error.transient
  }

  function deviceName(): string {
    const platform = nativePlatform()
    if (platform === 'android') return 'Android'
    if (platform === 'ios') return 'iOS'
    if (platform === 'tauri') return 'Desktop'
    return 'Web'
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
            if (isAuthFailure(error)) {
              tokenStore.clear()
              user.value = null
            } else {
              // Mobile networks drop frequently; keep the token so online recovery can retry.
              transientFailure = true
              attachOnlineRetry()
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
              if (isAuthFailure(error)) {
                tokenStore.clear()
                user.value = null
              } else {
                attachOnlineRetry()
              }
            }
          } else if (outcome.transient) {
            attachOnlineRetry()
          }
        }
        syncPreferences(user.value?.preferences)
        if (user.value) detachOnlineRetry()
      } finally {
        ready.value = true
        bootstrapping = null
      }
    })()
    return bootstrapping
  }

  async function login(username: string, password: string) {
    const data = await api('/auth/login', {
      method: 'POST',
      body: { username, password, deviceName: deviceName() },
      auth: false,
    })
    apply(data)
    return data.user as User
  }

  async function setup(username: string, password: string, displayName?: string) {
    const data = await api('/auth/setup', {
      method: 'POST',
      body: { username, password, displayName },
      auth: false,
    })
    apply(data)
    return data.user as User
  }

  async function register(username: string, password: string, displayName?: string) {
    const data = await api('/auth/register', {
      method: 'POST',
      body: { username, password, displayName },
      auth: false,
    })
    apply(data)
    return data.user as User
  }

  async function updateProfile(payload: { displayName?: string; preferences?: Record<string, any> }) {
    // Serialize profile writes so concurrent preference toggles cannot apply responses out of
    // order and overwrite newer local preferences with an older snapshot.
    const run = async () => {
      const data = await api('/auth/me', { method: 'PATCH', body: payload })
      user.value = data.user
      syncPreferences(data.user?.preferences)
      return data.user as User
    }
    const result = profileWrite.then(run, run)
    profileWrite = result.then(
      () => undefined,
      () => undefined,
    )
    return result
  }

  function clearSession() {
    detachOnlineRetry()
    tokenStore.clear()
    user.value = null
    resetPluginUi()
  }

  async function logout() {
    try {
      await api('/auth/logout', { method: 'POST', body: {} })
    } catch {
      /* ignore */
    }
    clearSession()
  }

  return {
    user,
    ready,
    isAdmin,
    bootstrap,
    login,
    setup,
    register,
    updateProfile,
    logout,
    clearSession,
  }
})
