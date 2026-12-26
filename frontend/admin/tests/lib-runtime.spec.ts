import { afterEach, describe, expect, it, vi } from 'vitest'

describe('admin runtime helpers', () => {
  afterEach(() => {
    delete window.__SOLUNE_CONFIG__
    vi.resetModules()
  })

  it('reads the injected server version and admin sub-path', async () => {
    window.__SOLUNE_CONFIG__ = { basePath: '/solune', adminPath: '/console/admin/', version: '9.9.9' }
    vi.resetModules()
    const runtime = await import('@/lib/runtime')
    expect(runtime.APP_VERSION).toBe('9.9.9')
    expect(runtime.ADMIN_PATH).toBe('/console/admin/')
    expect(runtime.withBase('/api/v1')).toBe('/solune/api/v1')
    expect(runtime.withBase('/')).toBe('/solune/')
    expect(runtime.withBase('https://example.test/x')).toBe('https://example.test/x')
  })

  it('falls back to the bundled version when config is absent', async () => {
    delete window.__SOLUNE_CONFIG__
    vi.resetModules()
    const runtime = await import('@/lib/runtime')
    expect(runtime.APP_VERSION).toBe('0.1.16')
    expect(runtime.BASE_PATH).toBe('')
    expect(runtime.ADMIN_PATH).toBe('/admin/')
  })
})
