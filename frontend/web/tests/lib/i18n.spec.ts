import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

describe('i18n runtime', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  afterEach(() => {
    localStorage.clear()
  })

  it('defaults to Chinese and translates through the English dictionary', async () => {
    vi.resetModules()
    const i18n = await import('@/lib/i18n')
    expect(i18n.locale.value).toBe('zh-CN')
    expect(i18n.isEnglish.value).toBe(false)
    expect(i18n.t('首页')).toBe('首页')
    expect(i18n.t('{count} 张', { count: 3 })).toBe('3 张')

    i18n.setLocale('en')
    expect(i18n.locale.value).toBe('en')
    expect(i18n.isEnglish.value).toBe(true)
    expect(localStorage.getItem('solune.locale')).toBe('en')
    expect(document.documentElement.lang).toBe('en')
    expect(i18n.t('首页')).toBe('Home')
    expect(i18n.t('{count} 张', { count: 3 })).toBe('3 photos')
    // unknown keys fall back to the source text
    expect(i18n.t('不存在的占位文案')).toBe('不存在的占位文案')
    expect(i18n.te('中文', 'English')).toBe('English')
    expect(i18n.te('中文 {n}', 'English {n}', { n: 2 })).toBe('English 2')
    expect(i18n.t('中文', { n: 2 })).toBe('中文')

    expect(i18n.localizedDate(null)).toBe('')
    expect(i18n.localizedDate('not-a-date')).toBe('')
    expect(i18n.localizedDate('2026-01-02T03:04:05Z')).not.toBe('')
    expect(Object.keys(i18n.englishDictionary).length).toBeGreaterThan(500)
    expect(Object.values(i18n.englishDictionary).every((value) => typeof value === 'string')).toBe(true)

    i18n.toggleLocale()
    expect(i18n.locale.value).toBe('zh-CN')
    expect(document.documentElement.lang).toBe('zh-CN')
    expect(i18n.t('首页')).toBe('首页')
  })

  it('restores a persisted English locale on module load', async () => {
    localStorage.setItem('solune.locale', 'en')
    vi.resetModules()
    const i18n = await import('@/lib/i18n')
    expect(i18n.locale.value).toBe('en')
    expect(i18n.t('首页')).toBe('Home')
    i18n.setLocale('zh-CN')
  })

  it('tracks later account language changes after a previous sync while preserving explicit local choices', async () => {
    vi.resetModules()
    const i18n = await import('@/lib/i18n')
    i18n.applyLocalePreference('en')
    expect(i18n.locale.value).toBe('en')
    // A value previously synced from the account follows a later account change.
    i18n.applyLocalePreference('zh-CN')
    expect(i18n.locale.value).toBe('zh-CN')
    // An explicit local choice (stored without the server-sync marker) is preserved.
    i18n.setLocale('en')
    localStorage.removeItem('solune.locale.synced')
    i18n.applyLocalePreference('zh-CN')
    expect(i18n.locale.value).toBe('en')
    localStorage.clear()
    i18n.setLocale('zh-CN')
  })

  it('tolerates localStorage failures', async () => {
    const original = Storage.prototype.setItem
    Storage.prototype.setItem = vi.fn(() => {
      throw new Error('quota')
    })
    try {
      vi.resetModules()
      const i18n = await import('@/lib/i18n')
      expect(() => i18n.setLocale('en')).not.toThrow()
      expect(i18n.locale.value).toBe('en')
      i18n.setLocale('zh-CN')
    } finally {
      Storage.prototype.setItem = original
    }
  })
})
