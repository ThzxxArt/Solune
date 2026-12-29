import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { applyLocalePreference, locale, setLocale } from '@/lib/i18n'

describe('admin i18n runtime', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  afterEach(() => {
    localStorage.clear()
    setLocale('zh-CN')
  })

  it('follows later account language changes after a previous sync while preserving explicit local choices', () => {
    applyLocalePreference('en')
    expect(locale.value).toBe('en')
    applyLocalePreference('zh-CN')
    expect(locale.value).toBe('zh-CN')
    setLocale('en')
    localStorage.removeItem('solune.locale.synced')
    applyLocalePreference('zh-CN')
    expect(locale.value).toBe('en')
  })
})
