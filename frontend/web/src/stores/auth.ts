import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api, refreshSession, tokenStore } from '@/lib/api'
import { applyLocalePreference } from '@/lib/i18n'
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

  function syncPreferences(preferences?: Record<string, any> | null) {
    ui.syncPreferences(preferences)
    if (!preferences) return
    applyLocalePreference(preferences.language)
    if (typeof preferences.tvMode === 'boolean') applyTvPreference(preferences.tvMode)
  }

  function apply(payload: { accessToken: string; user: User }) {
    tokenStore.set(payload.accessToken)
    user.value = payload.user
    syncPreferences(payload.user?.preferences)
  }

  function bootstrap(): Promise<void> {
    if (ready.value) return Promise.resolve()
    if (bootstrapping) return bootstrapping
    bootstrapping = (async () => {
      try {
        if (tokenStore.get()) {
          try {
            const me = await api('/auth/me')
            user.value = me.user
          } catch {
            tokenStore.clear()
          }
        }
        if (!user.value) {
          const data = await refreshSession()
          if (data?.user) user.value = data.user
          else if (data?.accessToken || tokenStore.get()) {
            try {
              const me = await api('/auth/me')
              user.value = me.user
            } catch {
              tokenStore.clear()
            }
          }
        }
        syncPreferences(user.value?.preferences)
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
      body: { username, password, deviceName: 'Web' },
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

  async function updateProfile(payload: { displayName?: string; preferences?: Record<string, any> }) {
    const data = await api('/auth/me', { method: 'PATCH', body: payload })
    user.value = data.user
    syncPreferences(data.user?.preferences)
    return data.user as User
  }

  function clearSession() {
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

  return { user, ready, isAdmin, bootstrap, login, setup, updateProfile, logout, clearSession }
})
