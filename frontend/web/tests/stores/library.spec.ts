import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { pluginUi } from '@/lib/plugins'
import { useLibraryStore } from '@/stores/library'
import type { KindInfo, Library } from '@/lib/types'
import { freshPinia } from '../helpers'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn() }
})

const mockedApi = vi.mocked(api)
let pinia: ReturnType<typeof freshPinia>

function kind(partial: Partial<KindInfo> & { kind: string; libraryKind?: string }): KindInfo {
  return {
    kind: partial.kind,
    libraryKind: partial.libraryKind ?? partial.kind,
    label: partial.kind,
    icon: 'film',
    structure: 'single',
    extensions: [],
    accent: '#fff',
    description: '',
    ...partial,
  } as KindInfo
}

function library(id: string, kindName: string, extra: Partial<Library> = {}): Library {
  return {
    id,
    name: `${kindName} library`,
    kind: kindName,
    itemCount: 3,
    ...extra,
  }
}

beforeEach(() => {
  pinia = freshPinia()
  mockedApi.mockReset()
  pluginUi.manifest = { plugins: [], themes: [] }
  pluginUi.slots = {}
  pluginUi.loaded = false
  document.documentElement.style.removeProperty('--sol-test')
})

describe('useLibraryStore', () => {
  it('loads libraries and kinds from the API and caches them', async () => {
    const libs = [library('l1', 'movie'), library('l2', 'music')]
    const kinds = [kind({ kind: 'movie' }), kind({ kind: 'music' })]
    mockedApi.mockResolvedValueOnce({ items: libs, kinds })
    const store = useLibraryStore(pinia)
    expect(store.loaded).toBe(false)
    await store.load()
    expect(mockedApi).toHaveBeenCalledWith('/libraries')
    expect(store.libraries).toEqual(libs)
    expect(store.kinds).toEqual(kinds)
    expect(store.loaded).toBe(true)

    await store.load()
    expect(mockedApi).toHaveBeenCalledTimes(1)
    mockedApi.mockResolvedValueOnce({ items: libs, kinds })
    await store.load(true)
    expect(mockedApi).toHaveBeenCalledTimes(2)
  })

  it('deduplicates concurrent loads and ignores stale results after reset', async () => {
    let resolveFirst!: (value: any) => void
    mockedApi.mockImplementationOnce(() => new Promise((resolve) => (resolveFirst = resolve)))
    const store = useLibraryStore(pinia)
    const p1 = store.load()
    const p2 = store.load()
    expect(mockedApi).toHaveBeenCalledTimes(1)
    resolveFirst({ items: [library('l1', 'movie')], kinds: [kind({ kind: 'movie' })] })
    await Promise.all([p1, p2])
    expect(store.loaded).toBe(true)
    expect(store.libraries).toHaveLength(1)

    let resolveSecond!: (value: any) => void
    mockedApi.mockImplementationOnce(() => new Promise((resolve) => (resolveSecond = resolve)))
    const p3 = store.load(true)
    store.reset()
    resolveSecond({ items: [library('l2', 'movie')], kinds: [kind({ kind: 'movie' })] })
    await p3
    expect(store.loaded).toBe(false)
    expect(store.libraries).toEqual([])
  })

  it('reload swaps fresh libraries atomically and keeps old data on failure', async () => {
    mockedApi.mockResolvedValueOnce({ items: [library('l1', 'movie')], kinds: [kind({ kind: 'movie' })] })
    const store = useLibraryStore(pinia)
    await store.load()
    mockedApi.mockRejectedValueOnce(new Error('offline'))
    await expect(store.reload()).rejects.toThrow('offline')
    expect(store.loaded).toBe(true)
    expect(store.libraries.map((lib) => lib.id)).toEqual(['l1'])

    mockedApi.mockResolvedValueOnce({ items: [library('l2', 'music')], kinds: [kind({ kind: 'music' })] })
    await store.reload()
    expect(store.libraries.map((lib) => lib.id)).toEqual(['l2'])
    expect(store.kinds.map((entry) => entry.kind)).toEqual(['music'])
  })

  it('loads plugins, exposes themes and applies tokens', async () => {
    mockedApi.mockResolvedValueOnce({
      plugins: [],
      themes: [{ id: 't1', pluginId: 'p', label: 'Theme', description: '', tokens: { '--sol-test': '#abcdef' } }],
    })
    const store = useLibraryStore(pinia)
    await store.loadPlugins()
    expect(mockedApi).toHaveBeenCalledWith('/plugins/ui')
    expect(pluginUi.loaded).toBe(true)
    expect(store.themes).toHaveLength(1)
    expect(document.documentElement.style.getPropertyValue('--sol-test')).toBe('#abcdef')
  })

  it('exposes themes as an empty array when manifest lacks themes', async () => {
    mockedApi.mockResolvedValueOnce({ plugins: [], themes: [] })
    const store = useLibraryStore(pinia)
    await store.loadPlugins()
    expect(store.themes).toEqual([])
    expect(pluginUi.manifest.themes).toEqual([])
  })

  it('resets state', async () => {
    mockedApi.mockResolvedValueOnce({ items: [library('l1', 'movie')], kinds: [kind({ kind: 'movie' })] })
    const store = useLibraryStore(pinia)
    await store.load()
    store.reset()
    expect(store.loaded).toBe(false)
    expect(store.libraries).toEqual([])
    expect(store.kinds).toEqual([])
  })

  it('builds byKind map and navItems from kinds, deduping and matching libraries', () => {
    const store = useLibraryStore(pinia)
    const movieLib = library('l-movie', 'movie')
    const seriesLib = library('l-series', 'series')
    store.libraries = [movieLib, seriesLib]
    store.kinds = [
      kind({ kind: 'movie', libraryKind: 'movie', label: '电影' }),
      kind({ kind: 'movie', libraryKind: 'movie', label: '重复电影' }),
      kind({ kind: 'series', libraryKind: 'series', label: '剧集' }),
      kind({ kind: 'variety', libraryKind: 'variety', label: '综艺' }),
    ]
    expect(store.byKind).toEqual({ movie: movieLib, series: seriesLib })
    const nav = store.navItems
    expect(nav).toHaveLength(3)
    expect(nav[0]).toEqual({ kind: expect.objectContaining({ label: '电影' }), library: movieLib })
    expect(nav[1].library).toEqual(seriesLib)
    expect(nav[1].library?.id).toBe('l-series')
    expect(nav[2].library).toBeUndefined()
  })

  it('navItems falls back to library kindInfo and library kind matching', () => {
    const store = useLibraryStore(pinia)
    const k = kind({ kind: 'movie', libraryKind: 'film', label: '电影' })
    const lib = library('l1', 'film', { kindInfo: k })
    const libWithoutInfo = library('l2', 'music')
    store.libraries = [lib, libWithoutInfo]
    store.kinds = []
    const nav = store.navItems
    expect(nav).toHaveLength(1)
    expect(nav[0].kind).toEqual(k)
    expect(nav[0].library).toEqual(lib)
    expect(nav[0].library?.id).toBe('l1')

    // kinds entry whose kind matches library.kind but libraryKind differs
    store.kinds = [kind({ kind: 'music', libraryKind: 'other' }), kind({ kind: 'movie', libraryKind: 'film' })]
    const nav2 = store.navItems
    expect(nav2).toHaveLength(2)
    expect(nav2[0].library?.id).toBe('l2')
    expect(nav2[1].library?.id).toBe('l1')
  })

  it('finds kind info and libraries for kinds including suffixed kinds', () => {
    const store = useLibraryStore(pinia)
    const movieKind = kind({ kind: 'movie', libraryKind: 'film', label: '电影' })
    store.kinds = [movieKind]
    store.libraries = [library('l1', 'film')]

    expect(store.kindInfoFor(null)).toBeNull()
    expect(store.kindInfoFor(undefined)).toBeNull()
    expect(store.kindInfoFor('movie')).toEqual(movieKind)
    expect(store.kindInfoFor('film')).toEqual(movieKind)
    expect(store.kindInfoFor('movie.episode')).toEqual(movieKind)
    expect(store.kindInfoFor('series.season')).toBeNull()
    expect(store.kindInfoFor('unknown')).toBeNull()

    expect(store.libraryForKind(null)).toBeUndefined()
    expect(store.libraryForKind('film')).toEqual(library('l1', 'film'))
    expect(store.libraryForKind('film.season')).toEqual(library('l1', 'film'))
    expect(store.libraryForKind('music')).toBeUndefined()
  })
})
