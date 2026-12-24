import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api, refreshSession, tokenStore } from '@/lib/api'
import { applyLocalePreference } from '@/lib/i18n'

export interface AdminUser {
  id: string
  username: string
  displayName: string
  role: string
  preferences?: Record<string, any>
}

export const useAuthStore = defineStore('auth', () => {
  const user = ref<AdminUser | null>(null)
  const ready = ref(false)
  const isAdmin = computed(() => user.value?.role === 'admin')
  let bootstrapping: Promise<void> | null = null

  function apply(payload: { accessToken: string; user: AdminUser }) {
    tokenStore.set(payload.accessToken)
    user.value = payload.user
    applyLocalePreference(payload.user?.preferences?.language)
  }

  function clearSession() {
    tokenStore.clear()
    user.value = null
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
        }
        applyLocalePreference(user.value?.preferences?.language)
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
    const data = await api('/auth/me', { method: 'PATCH', body: payload })
    user.value = data.user
    return data.user as AdminUser
  }

  return { user, ready, isAdmin, bootstrap, login, setup, updateProfile, logout, clearSession }
})
