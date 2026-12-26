import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { applyThemeTokens } from '@/lib/plugins'

export type ToastTone = 'info' | 'success' | 'error'
export type ThemeName = 'dark' | 'light'

export interface Toast {
  id: number
  message: string
  tone: ToastTone
}

const THEME_KEY = 'solune.theme'
const MAX_TOASTS = 5

export const useUiStore = defineStore('ui', () => {
  const toasts = ref<Toast[]>([])
  const paletteOpen = ref(false)
  const theme = ref<ThemeName>('dark')
  let seq = 0

  function toast(message: string, tone: ToastTone = 'info', duration = 3000) {
    const id = ++seq
    toasts.value.push({ id, message, tone })
    if (toasts.value.length > MAX_TOASTS) {
      toasts.value.splice(0, toasts.value.length - MAX_TOASTS)
    }
    window.setTimeout(() => dismiss(id), duration)
  }

  function dismiss(id: number) {
    toasts.value = toasts.value.filter((item) => item.id !== id)
  }

  function openPalette() {
    paletteOpen.value = true
  }

  function closePalette() {
    paletteOpen.value = false
  }

  /** Apply a theme to the document root and remember it locally for instant boot. */
  function applyTheme(value: ThemeName) {
    theme.value = value === 'light' ? 'light' : 'dark'
    try {
      localStorage.setItem(THEME_KEY, theme.value)
    } catch {
      /* ignore */
    }
    if (typeof document !== 'undefined') {
      document.documentElement.dataset.theme = theme.value
      applyThemeTokens()
    }
  }

  function initTheme() {
    let saved: string | null = null
    try {
      saved = localStorage.getItem(THEME_KEY)
    } catch {
      /* ignore */
    }
    applyTheme(saved === 'light' ? 'light' : 'dark')
  }

  function setTheme(value: ThemeName) {
    applyTheme(value)
  }

  /** Merge server-side user preferences (e.g. theme) into the UI state. */
  function syncPreferences(preferences?: Record<string, any> | null) {
    if (!preferences) return
    if (preferences.theme === 'light' || preferences.theme === 'dark') applyTheme(preferences.theme)
  }

  return { toasts, paletteOpen, theme, toast, dismiss, openPalette, closePalette, applyTheme, initTheme, setTheme, syncPreferences }
})

export type UiStore = ReturnType<typeof useUiStore>
