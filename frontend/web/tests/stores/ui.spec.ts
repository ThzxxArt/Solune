import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { freshPinia } from '../helpers'
import { useUiStore } from '@/stores/ui'

let pinia: ReturnType<typeof freshPinia>

beforeEach(() => {
  pinia = freshPinia()
  localStorage.clear()
  document.documentElement.dataset.theme = ''
  vi.useFakeTimers()
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('useUiStore', () => {
  it('adds toasts and auto-dismisses after their duration', () => {
    const ui = useUiStore(pinia)
    ui.toast('hello')
    ui.toast('saved', 'success', 1000)
    expect(ui.toasts).toHaveLength(2)
    expect(ui.toasts[0]).toMatchObject({ id: 1, message: 'hello', tone: 'info' })
    expect(ui.toasts[1]).toMatchObject({ id: 2, message: 'saved', tone: 'success' })
    vi.advanceTimersByTime(999)
    expect(ui.toasts).toHaveLength(2)
    vi.advanceTimersByTime(1)
    expect(ui.toasts).toHaveLength(1)
    expect(ui.toasts[0].id).toBe(1)
    vi.advanceTimersByTime(2000)
    expect(ui.toasts).toHaveLength(0)
  })

  it('caps stacked toasts and keeps the newest ones', () => {
    const ui = useUiStore(pinia)
    for (let i = 1; i <= 8; i += 1) ui.toast(`m${i}`)
    expect(ui.toasts).toHaveLength(5)
    expect(ui.toasts.map((item) => item.message)).toEqual(['m4', 'm5', 'm6', 'm7', 'm8'])
  })

  it('dismisses a single toast by id', () => {
    const ui = useUiStore(pinia)
    ui.toast('a')
    ui.toast('b', 'error')
    ui.dismiss(1)
    expect(ui.toasts.map((t) => t.id)).toEqual([2])
    ui.dismiss(999)
    expect(ui.toasts).toHaveLength(1)
  })

  it('runs toast actions once, dismisses the toast and ignores missing or failing actions', () => {
    const ui = useUiStore(pinia)
    const onAction = vi.fn()
    ui.toast('updated', 'info', 12000, { label: 'Reload now', onAction })
    expect(ui.toasts[0].action).toMatchObject({ label: 'Reload now' })
    ui.runAction(99)
    ui.runAction(1)
    expect(onAction).toHaveBeenCalledTimes(1)
    expect(ui.toasts).toHaveLength(0)
    ui.runAction(1)
    expect(onAction).toHaveBeenCalledTimes(1)

    // Toasts without an action and throwing actions never break the host.
    ui.toast('plain')
    ui.runAction(2)
    expect(ui.toasts).toHaveLength(1)
    ui.dismiss(2)
    ui.toast('broken', 'error', 3000, {
      label: 'Retry',
      onAction: () => {
        throw new Error('boom')
      },
    })
    expect(() => ui.runAction(3)).not.toThrow()
    expect(ui.toasts).toHaveLength(0)

    // A blank action label is not exposed as a clickable action.
    ui.toast('blank', 'info', 3000, { label: '   ', onAction })
    expect(ui.toasts[0].action).toBeUndefined()
  })

  it('opens and closes the command palette', () => {
    const ui = useUiStore(pinia)
    expect(ui.paletteOpen).toBe(false)
    ui.openPalette()
    expect(ui.paletteOpen).toBe(true)
    ui.closePalette()
    expect(ui.paletteOpen).toBe(false)
  })

  it('applies and persists themes', () => {
    const ui = useUiStore(pinia)
    ui.applyTheme('light')
    expect(ui.theme).toBe('light')
    expect(localStorage.getItem('solune.theme')).toBe('light')
    expect(document.documentElement.dataset.theme).toBe('light')

    ui.setTheme('dark')
    expect(ui.theme).toBe('dark')
    expect(localStorage.getItem('solune.theme')).toBe('dark')
    expect(document.documentElement.dataset.theme).toBe('dark')

    ui.applyTheme('invalid' as any)
    expect(ui.theme).toBe('dark')
  })

  it('initializes theme from localStorage', () => {
    localStorage.setItem('solune.theme', 'light')
    const ui = useUiStore(pinia)
    ui.initTheme()
    expect(ui.theme).toBe('light')
    expect(document.documentElement.dataset.theme).toBe('light')

    localStorage.setItem('solune.theme', 'bogus')
    ui.initTheme()
    expect(ui.theme).toBe('dark')

    localStorage.removeItem('solune.theme')
    ui.initTheme()
    expect(ui.theme).toBe('dark')
  })

  it('ignores localStorage failures', () => {
    const getSpy = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('no storage')
    })
    const setSpy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('no storage')
    })
    const ui = useUiStore(pinia)
    expect(() => ui.initTheme()).not.toThrow()
    expect(ui.theme).toBe('dark')
    expect(() => ui.applyTheme('light')).not.toThrow()
    expect(ui.theme).toBe('light')
    getSpy.mockRestore()
    setSpy.mockRestore()
  })

  it('syncs theme preferences only for valid values', () => {
    const ui = useUiStore(pinia)
    ui.syncPreferences(undefined)
    ui.syncPreferences(null)
    expect(ui.theme).toBe('dark')
    ui.syncPreferences({ theme: 'light' })
    expect(ui.theme).toBe('light')
    ui.syncPreferences({ theme: 'dark' })
    expect(ui.theme).toBe('dark')
    ui.syncPreferences({ theme: 'weird' })
    expect(ui.theme).toBe('dark')
    ui.syncPreferences({})
    expect(ui.theme).toBe('dark')
  })
})
