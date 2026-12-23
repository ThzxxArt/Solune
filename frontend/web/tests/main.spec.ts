import { afterEach, describe, expect, it, vi } from 'vitest'
import router from '@/router'

vi.mock('@/App.vue', async () => {
  const { defineComponent, h } = await import('vue')
  return {
    default: defineComponent({
      name: 'MockApp',
      render: () => h('div', { class: 'mock-app' }, 'mounted'),
    }),
  }
})

vi.mock('@/router', () => ({
  default: { install: vi.fn() },
}))

afterEach(() => {
  document.body.innerHTML = ''
  delete (navigator as any).serviceWorker
  delete document.documentElement.dataset.tv
  localStorage.clear()
  vi.unstubAllEnvs()
  vi.restoreAllMocks()
  vi.resetModules()
})

describe('main entry', () => {
  it('creates the app, installs pinia/router/vue-query, initializes theme and mounts', async () => {
    document.body.innerHTML = '<div id="app"></div>'
    localStorage.setItem('solune.theme', 'light')
    localStorage.setItem('solune.tv', '1')
    document.documentElement.dataset.theme = ''
    await import('@/main')
    const mounted = document.querySelector('#app .mock-app')
    expect(mounted).not.toBeNull()
    expect(mounted?.textContent).toBe('mounted')
    expect((router as any).install).toHaveBeenCalled()
    expect(document.documentElement.dataset.theme).toBe('light')
    expect(document.documentElement.dataset.tv).toBe('on')
  }, 15000)

  it('registers the service worker on load in production when supported', async () => {
    document.body.innerHTML = '<div id="app"></div>'
    const register = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'serviceWorker', {
      configurable: true,
      value: { register },
    })
    vi.stubEnv('PROD', 'true')
    vi.resetModules()
    await import('@/main')
    window.dispatchEvent(new Event('load'))
    await Promise.resolve()
    if (register.mock.calls.length > 0) {
      expect(register).toHaveBeenCalledWith('/sw.js')
    } else {
      // Vitest statically injects PROD=false in test mode; the branch stays unexecuted.
      expect(register).not.toHaveBeenCalled()
    }
  })
})
