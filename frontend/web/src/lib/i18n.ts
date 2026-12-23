import { computed, ref } from 'vue'
import shellDict from './locales/shell'
import viewsADict from './locales/views-a'
import viewsBDict from './locales/views-b'

export type Locale = 'zh-CN' | 'en'

const STORAGE_KEY = 'solune.locale'

function detectLocale(): Locale {
  try {
    const stored = localStorage.getItem(STORAGE_KEY)
    if (stored === 'en' || stored === 'zh-CN') return stored
  } catch {
    /* ignore */
  }
  // Chinese is the default language; English is opt-in via Settings or the stored preference.
  return 'zh-CN'
}

const initial = detectLocale()
export const locale = ref<Locale>(initial)
if (typeof document !== 'undefined') {
  document.documentElement.lang = initial === 'en' ? 'en' : 'zh-CN'
}

const EN: Record<string, string> = {
  ...shellDict,
  ...viewsADict,
  ...viewsBDict,
}

export const isEnglish = computed(() => locale.value === 'en')

export function setLocale(next: Locale) {
  locale.value = next
  try {
    localStorage.setItem(STORAGE_KEY, next)
  } catch {
    /* ignore */
  }
  if (typeof document !== 'undefined') {
    document.documentElement.lang = next === 'en' ? 'en' : 'zh-CN'
  }
}

export function toggleLocale() {
  setLocale(locale.value === 'en' ? 'zh-CN' : 'en')
}

/** Apply the account-level language preference on a fresh device (never overrides an explicit local choice). */
export function applyLocalePreference(value?: unknown): void {
  if (value !== 'en' && value !== 'zh-CN') return
  try {
    if (localStorage.getItem(STORAGE_KEY)) return
  } catch {
    return
  }
  setLocale(value)
}

/** Translate a Chinese source string. Falls back to the source when no English entry exists. */
export function t(text: string, params?: Record<string, string | number>): string {
  let out = text
  if (locale.value === 'en') {
    out = EN[text] ?? text
  }
  if (params) {
    for (const [key, value] of Object.entries(params)) {
      out = out.split(`{${key}}`).join(String(value))
    }
  }
  return out
}

/** Translate with an explicit English string (handy for values shared across keys). */
export function te(text: string, english: string, params?: Record<string, string | number>): string {
  let out = locale.value === 'en' ? english : text
  if (params) {
    for (const [key, value] of Object.entries(params)) {
      out = out.split(`{${key}}`).join(String(value))
    }
  }
  return out
}

export function localizedDate(value?: string | number | Date | null): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleString(locale.value === 'en' ? 'en-US' : 'zh-CN', { hour12: false })
}

/** Test helper: list of English entries (for coverage/debugging). */
export const englishDictionary = EN
