import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { applyThemeTokens, loadUiPlugins, pluginUi, resetPluginUi } from '@/lib/plugins'

vi.mock('@/lib/api', () => ({
  api: vi.fn(),
}))

const mockedApi = vi.mocked(api)
const fixtureUrl = pathToFileURL(path.resolve(process.cwd(), 'tests/fixtures/plugin-fixture.mjs')).href

beforeEach(() => {
  mockedApi.mockReset()
  pluginUi.manifest = { plugins: [], themes: [] }
  pluginUi.slots = {}
  pluginUi.loaded = false
  delete (window as any).Solune
  document.head.querySelectorAll('link[data-solune-plugin]').forEach((node) => node.remove())
})

const demoPlugin = {
  id: 'demo',
  name: 'Demo',
  version: '1.0.0',
  entry: fixtureUrl,
  styles: ['https://cdn.example.test/demo.css', 'https://cdn.example.test/other.css'],
  slots: [],
}

describe('loadUiPlugins', () => {
  it('loads manifest, styles, executes plugin activation and sorts slots', async () => {
    mockedApi.mockResolvedValueOnce({
      plugins: [demoPlugin],
      themes: [{ id: 't1', pluginId: 'demo', label: 'Theme', description: '', tokens: { '--sol-gold': '#f00' } }],
    })
    await loadUiPlugins()
    expect(mockedApi).toHaveBeenCalledWith('/plugins/ui')
    expect(pluginUi.loaded).toBe(true)
    expect(pluginUi.manifest.themes).toHaveLength(1)
    expect((window as any).Solune.version).toBe('0.1.10')
    expect((window as any).Solune.vue).toBeTruthy()
    expect(pluginUi.manifest.themes).toHaveLength(1)
    const links = document.head.querySelectorAll('link[data-solune-plugin="demo"]')
    expect(links).toHaveLength(2)
    expect(Array.from(links).map((link) => link.getAttribute('href'))).toEqual([
      'https://cdn.example.test/demo.css',
      'https://cdn.example.test/other.css',
    ])
    expect(links[0].getAttribute('rel')).toBe('stylesheet')

    const slots = pluginUi.slots['home.sections']
    expect(slots).toHaveLength(3)
    expect(slots.map((s) => [s.id, s.order, s.pluginId])).toEqual([
      ['demo:alpha', 5, 'demo'],
      ['demo:beta', 20, 'demo'],
      ['demo:2', 50, 'demo'],
    ])
    expect((slots[0].component as any).name).toBe('CompA')

    // loaded guard: no additional API request
    await loadUiPlugins()
    expect(mockedApi).toHaveBeenCalledTimes(1)

    // force reload resets slots and removes stale plugin styles
    mockedApi.mockResolvedValueOnce({ plugins: [], themes: [] })
    await loadUiPlugins(true)
    expect(pluginUi.slots).toEqual({})
    expect(document.head.querySelectorAll('link[data-solune-plugin]').length).toBe(0)
    expect(pluginUi.manifest.plugins).toEqual([])
  })

  it('reloads modules with force and recreates entries', async () => {
    mockedApi.mockResolvedValueOnce({ plugins: [demoPlugin], themes: [] })
    await loadUiPlugins()
    expect(pluginUi.slots['home.sections']).toHaveLength(3)

    // register a custom stale slot to verify reset
    pluginUi.slots['stale'] = [{ id: 'x', order: 1, component: {} as any, pluginId: 'old' }]
    mockedApi.mockResolvedValueOnce({ plugins: [demoPlugin], themes: [] })
    await loadUiPlugins(true)
    expect(pluginUi.slots['stale']).toBeUndefined()
    expect(pluginUi.slots['home.sections']).toHaveLength(3)
  })

  it('ignores plugins that fail to import and keeps loading other plugins', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    mockedApi.mockResolvedValueOnce({
      plugins: [
        { id: 'bad', name: 'Bad', version: '1', entry: 'file:///definitely/missing/plugin.mjs', styles: [], slots: [] },
        demoPlugin,
      ],
      themes: [],
    })
    await loadUiPlugins()
    expect(warn).toHaveBeenCalledWith('[solune] UI plugin bad failed to load', expect.any(Error))
    expect(pluginUi.slots['home.sections']).toHaveLength(3)
    expect(pluginUi.loaded).toBe(true)
    warn.mockRestore()
  })

  it('ignores modules without an activate function', async () => {
    mockedApi.mockResolvedValueOnce({
      plugins: [
        { id: 'noact', name: 'No', version: '1', entry: pathToFileURL(path.resolve(process.cwd(), 'tests/fixtures/no-activate.mjs')).href, styles: [], slots: [] },
      ],
      themes: [],
    })
    await loadUiPlugins()
    expect(pluginUi.slots).toEqual({})
    expect(pluginUi.loaded).toBe(true)
  })

  it('deduplicates concurrent loads', async () => {
    let resolveApi!: (v: any) => void
    mockedApi.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveApi = resolve
        }),
    )
    const p1 = loadUiPlugins()
    const p2 = loadUiPlugins()
    resolveApi({ plugins: [], themes: [] })
    await Promise.all([p1, p2])
    expect(mockedApi).toHaveBeenCalledTimes(1)
    expect(pluginUi.loaded).toBe(true)
  })

  it('ignores stale manifest results after logout reset', async () => {
    let resolveApi!: (v: any) => void
    mockedApi.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveApi = resolve
        }),
    )
    const pending = loadUiPlugins()
    resetPluginUi()
    resolveApi({ plugins: [demoPlugin], themes: [] })
    await pending
    expect(pluginUi.loaded).toBe(false)
    expect(pluginUi.slots).toEqual({})
    expect(pluginUi.manifest.plugins).toEqual([])
  })

  it('logs a warning and keeps loaded false when manifest request fails', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    mockedApi.mockRejectedValueOnce(new Error('network'))
    await loadUiPlugins()
    expect(warn).toHaveBeenCalledWith('[solune] failed to load UI plugins', expect.any(Error))
    expect(pluginUi.loaded).toBe(false)
    warn.mockRestore()
  })

  it('handles styles already present in the head', async () => {
    const link = document.createElement('link')
    link.rel = 'stylesheet'
    link.href = 'https://cdn.example.test/existing.css'
    link.dataset.solunePlugin = 'demo'
    document.head.appendChild(link)
    mockedApi.mockResolvedValueOnce({
      plugins: [{ ...demoPlugin, styles: ['https://cdn.example.test/existing.css'] }],
      themes: [],
    })
    await loadUiPlugins()
    expect(document.head.querySelectorAll('link[data-solune-plugin="demo"]').length).toBe(1)
  })
})

describe('applyThemeTokens', () => {
  it('applies only custom-property tokens from the first theme', () => {
    pluginUi.manifest = { plugins: [], themes: [] }
    applyThemeTokens()
    expect(document.documentElement.style.getPropertyValue('--sol-test')).toBe('')

    pluginUi.manifest = {
      plugins: [],
      themes: [
        {
          id: 'theme',
          pluginId: 'p',
          label: 'T',
          description: '',
          tokens: { '--sol-gold': '#123456', color: 'red' },
        },
      ],
    }
    applyThemeTokens()
    expect(document.documentElement.style.getPropertyValue('--sol-gold')).toBe('#123456')
    expect(document.documentElement.style.getPropertyValue('color')).toBe('')

    // Removing the theme clears previously applied custom properties.
    pluginUi.manifest = {
      plugins: [],
      themes: [{ id: 'x', pluginId: 'p', label: 'X', description: '', tokens: undefined as any }],
    }
    applyThemeTokens()
    expect(document.documentElement.style.getPropertyValue('--sol-gold')).toBe('')

    // Logout/account-switch cleanup removes styles, slots and theme variables.
    const link = document.createElement('link')
    link.rel = 'stylesheet'
    link.dataset.solunePlugin = 'demo'
    document.head.appendChild(link)
    const style = document.createElement('style')
    style.dataset.solunePluginStyle = 'demo'
    document.head.appendChild(style)
    pluginUi.slots = { 'home.sections': [] }
    pluginUi.loaded = true
    resetPluginUi()
    expect(document.head.querySelectorAll('link[data-solune-plugin]').length).toBe(0)
    expect(document.head.querySelectorAll('style[data-solune-plugin-style]').length).toBe(0)
    expect(pluginUi.loaded).toBe(false)
    expect(pluginUi.manifest).toEqual({ plugins: [], themes: [] })
  })

  it('does not override the bundled light theme with dark plugin tokens', () => {
    document.documentElement.dataset.theme = 'light'
    pluginUi.manifest = {
      plugins: [],
      themes: [
        { id: 'aurora', pluginId: 'theme.aurora', label: 'Aurora', description: '', tokens: { '--sol-gold': '#F6B64B' } },
      ],
    }
    applyThemeTokens()
    expect(document.documentElement.style.getPropertyValue('--sol-gold')).toBe('')
    delete document.documentElement.dataset.theme
    applyThemeTokens()
    expect(document.documentElement.style.getPropertyValue('--sol-gold')).toBe('#F6B64B')
  })
})
