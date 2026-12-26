import { afterEach, describe, expect, it, vi } from 'vitest'

describe('runtime base path helpers', () => {
  afterEach(() => {
    delete window.__SOLUNE_CONFIG__
    vi.resetModules()
  })

  it('normalizes base paths and prefixes application URLs', async () => {
    window.__SOLUNE_CONFIG__ = { basePath: '/solune/' }
    vi.resetModules()
    const runtime = await import('@/lib/runtime')
    expect(runtime.BASE_PATH).toBe('/solune')
    expect(runtime.ADMIN_PATH).toBe('/solune/admin/')
    expect(runtime.withBase('/api/v1')).toBe('/solune/api/v1')
    expect(runtime.withBase('/solune/api/v1/plugins/x/ui/entry.js')).toBe(
      '/solune/api/v1/plugins/x/ui/entry.js',
    )
    expect(runtime.withBase('/solune')).toBe('/solune')
    expect(runtime.withBase('play/1')).toBe('/solune/play/1')
    expect(runtime.withBase('https://example.test/x')).toBe('https://example.test/x')
    expect(runtime.withBase('//cdn.example.test/x')).toBe('//cdn.example.test/x')
    expect(runtime.withBase('data:image/png;base64,abc')).toBe('data:image/png;base64,abc')
    expect(runtime.withBase('#hash')).toBe('#hash')
    expect(runtime.withBase('')).toBe('')

    const apiModule = await import('@/lib/api')
    expect(apiModule.API_BASE).toBe('/solune/api/v1')
  })

  it('supports sub-path root and missing config', async () => {
    expect((await import('@/lib/runtime')).normalizeBasePath('')).toBe('')
    const runtime = await import('@/lib/runtime')
    expect(runtime.normalizeBasePath('/')).toBe('')
    expect(runtime.normalizeBasePath('media')).toBe('/media')
    expect(runtime.normalizeBasePath('/media///')).toBe('/media')
    expect(runtime.BASE_PATH).toBe('')
    expect(runtime.withBase('/api/v1')).toBe('/api/v1')
  })

  it('honours a custom adminPath and version from runtime config', async () => {
    window.__SOLUNE_CONFIG__ = { basePath: '/solune', adminPath: 'console/admin', version: '8.8.8' }
    vi.resetModules()
    const runtime = await import('@/lib/runtime')
    expect(runtime.BASE_PATH).toBe('/solune')
    expect(runtime.ADMIN_PATH).toBe('/console/admin/')
    expect(runtime.APP_VERSION).toBe('8.8.8')
  })

  it('falls back to the bundled app version when version is not injected', async () => {
    vi.resetModules()
    const runtime = await import('@/lib/runtime')
    expect(runtime.APP_VERSION).toBe('0.1.19')
  })
})
