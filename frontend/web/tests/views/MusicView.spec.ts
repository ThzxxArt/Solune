import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import MusicView from '@/views/MusicView.vue'
import { api } from '@/lib/api'
import { useLibraryStore } from '@/stores/library'
import { usePlayerStore } from '@/stores/player'
import { useUiStore } from '@/stores/ui'
import type { Item, KindInfo, Library } from '@/lib/types'
import { freshPinia, makeTestRouter } from '../helpers'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn() }
})

const mockedApi = vi.mocked(api)
let pinia: ReturnType<typeof freshPinia>

const musicKind: KindInfo = {
  kind: 'music',
  libraryKind: 'music',
  label: '音乐',
  icon: 'music',
  structure: 'album',
  extensions: [],
  accent: '#f00',
  description: '',
}
const musicLib: Library = {
  id: 'mu',
  name: '音乐库',
  kind: 'music',
  kindInfo: musicKind,
  itemCount: 2,
  paths: [{ id: 'p1', storageId: 's1', rootPath: '/mnt/music', exclude: [] }],
}
const albums: Item[] = [
  {
    id: 'al1',
    kind: 'music',
    title: '专辑一',
    poster: 'cover1',
    extra: { trackCount: 3, artist: '专辑歌手' },
  },
  {
    id: 'al2',
    kind: 'music',
    title: '专辑二',
    extra: { trackCount: 2 },
  },
]

const albumDetail: Item = {
  id: 'al1',
  kind: 'music',
  title: '专辑一',
  poster: 'cover1',
  extra: { artist: '专辑歌手' },
  children: [
    { id: 'tr1', kind: 'music.track', title: '曲目一', durationMs: 180000, extra: { artist: '歌手一' } },
    { id: 'tr2', kind: 'music.track', title: '曲目二', durationMs: 200000, extra: {} },
  ],
}

beforeEach(() => {
  pinia = freshPinia()
  mockedApi.mockReset()
})

function defaultApi(overrides: Record<string, (options?: any) => any> = {}) {
  return async (path: string, options?: any) => {
    if (overrides[path]) return overrides[path](options)
    if (path === '/libraries') {
      return { items: [musicLib], kinds: [musicKind] }
    }
    if (path === '/libraries/mu/items') return { items: albums }
    if (path === '/items/al1') return { item: albumDetail }
    if (path === '/items/al2') return { item: { ...albumDetail, id: 'al2', children: [] } }
    return {}
  }
}

async function mountView(apiImpl = defaultApi()) {
  const router = await makeTestRouter('/music')
  mockedApi.mockImplementation(apiImpl)
  const wrapper = mount(MusicView, { global: { plugins: [pinia, router] } })
  return { wrapper, router }
}

describe('MusicView', () => {
  it('shows loading skeleton then renders albums with totals', async () => {
    let resolveAlbums!: (v: any) => void
    let resolveLibs!: (v: any) => void
    const apiImpl = async (path: string, options?: any) => {
      if (path === '/libraries') return new Promise((r) => (resolveLibs = r))
      if (path === '/libraries/mu/items') return new Promise((r) => (resolveAlbums = r))
      return {}
    }
    const { wrapper } = await mountView(apiImpl)
    expect(wrapper.findAll('.music-skeleton')).toHaveLength(8)
    resolveLibs({ items: [musicLib], kinds: [musicKind] })
    await flushPromises()
    resolveAlbums({ items: albums })
    await flushPromises()
    expect(wrapper.find('.music-head h1').text()).toContain('用旋律')
    expect(wrapper.find('.music-head__desc').text()).toContain('共 2 张专辑')
    expect(wrapper.find('.music-head__desc').text()).toContain('5 首曲目')
    expect(wrapper.findAll('.music-grid .pcard')).toHaveLength(2)
    expect(wrapper.find('.music-grid .pcard').classes()).toContain('pcard--square')
    expect(wrapper.find('.section-sub').text()).toBe('2 张')
  })

  it('loads additional albums in pages', async () => {
    const extra: Item = { id: 'al3', kind: 'music', title: '专辑三' }
    const { wrapper } = await mountView(
      defaultApi({
        '/libraries/mu/items': (options) => {
          if (options?.query?.page === 2) return { items: [extra], total: 3 }
          return { items: albums, total: 3 }
        },
      }),
    )
    await flushPromises()
    expect(wrapper.findAll('.music-grid .pcard')).toHaveLength(2)
    expect(wrapper.find('.music-head__desc').text()).toContain('已加载 2 / 3 张专辑，共 5 首曲目。')
    expect(wrapper.find('.grid-more button').text()).toContain('2 / 3')
    await wrapper.find('.grid-more button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.music-grid .pcard')).toHaveLength(3)
    expect(wrapper.find('.music-head__desc').text()).toContain('共 3 张专辑')
    expect(mockedApi).toHaveBeenCalledWith('/libraries/mu/items', {
      query: { sort: 'recent', page: 2, page_size: 100 },
    })
  })

  it('shows empty state when no music library exists', async () => {
    const { wrapper } = await mountView(async (path: string) => {
      if (path === '/libraries') return { items: [], kinds: [] }
      return {}
    })
    await flushPromises()
    expect(wrapper.find('.music-empty h3').text()).toBe('还没有创建音乐库')
    expect(wrapper.find('.music-empty a').attributes('href')).toBe('/admin/')
    expect(wrapper.find('.music-head__actions button').attributes('disabled')).toBeDefined()
    expect(wrapper.find('.music-head__desc').text()).not.toContain('张专辑')
  })

  it('shows empty albums state with root path and fallback path', async () => {
    const { wrapper } = await mountView(
      defaultApi({ '/libraries/mu/items': () => ({ items: [] }) }),
    )
    await flushPromises()
    expect(wrapper.find('.music-empty h3').text()).toBe('音乐库还是空的')
    expect(wrapper.find('.music-empty p').text()).toContain('/mnt/music')
    expect(wrapper.find('.section-head').exists()).toBe(false)

    // fallback path text when library has no paths
    pinia = freshPinia()
    const libNoPath = { ...musicLib, paths: [] }
    const second = await mountView(
      defaultApi({
        '/libraries': () => ({ items: [libNoPath], kinds: [musicKind] }),
        '/libraries/mu/items': () => ({ items: [] }),
      }),
    )
    await flushPromises()
    expect(second.wrapper.find('.music-empty p').text()).toContain('音乐库目录')
  })

  it('shows error state and retries', async () => {
    let fail = true
    const { wrapper } = await mountView(async (path: string) => {
      if (path === '/libraries') return { items: [musicLib], kinds: [musicKind] }
      if (path === '/libraries/mu/items') {
        if (fail) {
          fail = false
          throw new Error('曲库失败')
        }
        return { items: albums }
      }
      return {}
    })
    await flushPromises()
    expect(wrapper.find('.music-empty h3').text()).toBe('加载失败')
    expect(wrapper.text()).toContain('曲库失败')
    await wrapper.find('.music-empty button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.music-grid .pcard')).toHaveLength(2)
  })

  it('plays an album queue with mapped track metadata', async () => {
    const player = usePlayerStore(pinia)
    const playSpy = vi.spyOn(player, 'playQueue').mockResolvedValue(undefined)
    const { wrapper } = await mountView()
    await flushPromises()
    vi.spyOn(Math, 'random').mockReturnValue(0)
    await wrapper.find('.music-head__actions button').trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/items/al1')
    expect(playSpy).toHaveBeenCalledWith(
      [
        {
          id: 'tr1',
          title: '曲目一',
          artist: '歌手一',
          album: '专辑一',
          durationMs: 180000,
          cover: 'cover1',
        },
        {
          id: 'tr2',
          title: '曲目二',
          artist: '专辑歌手',
          album: '专辑一',
          durationMs: 200000,
          cover: 'cover1',
        },
      ],
      0,
    )
    expect(wrapper.find('.music-head__actions button').attributes('disabled')).toBeUndefined()
  })

  it('toasts when an album has no tracks and on play failure', async () => {
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const player = usePlayerStore(pinia)
    const playSpy = vi.spyOn(player, 'playQueue').mockResolvedValue(undefined)
    const { wrapper } = await mountView(
      defaultApi({
        '/items/al1': () => ({ item: albumDetail }),
        '/items/al2': () => ({ item: { ...albumDetail, id: 'al2', children: [] } }),
      }),
    )
    await flushPromises()
    vi.spyOn(Math, 'random').mockReturnValue(0.99)
    await wrapper.find('.music-head__actions button').trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('这张专辑还没有曲目', 'info')
    expect(playSpy).not.toHaveBeenCalled()

    mockedApi.mockRejectedValueOnce(new Error('详情失败'))
    vi.spyOn(Math, 'random').mockReturnValue(0)
    await wrapper.find('.music-head__actions button').trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('详情失败', 'error')
  })

  it('reloads when the library store becomes loaded after mount', async () => {
    const libraryStore = useLibraryStore(pinia)
    let callCount = 0
    const apiImpl = async (path: string, options?: any) => {
      if (path === '/libraries') {
        callCount++
        return { items: [musicLib], kinds: [musicKind] }
      }
      if (path === '/libraries/mu/items') return { items: albums }
      return {}
    }
    // start with library store already populated, loading false; watch triggers reload when loaded flips
    const router = await makeTestRouter('/music')
    mockedApi.mockImplementation(apiImpl)
    libraryStore.libraries = [musicLib]
    libraryStore.kinds = [musicKind]
    libraryStore.loaded = true
    const wrapper = mount(MusicView, { global: { plugins: [pinia, router] } })
    await flushPromises()
    expect(wrapper.findAll('.pcard')).toHaveLength(2)

    // simulate store reset + loaded flip when albums are empty
    pinia = freshPinia()
    const router2 = await makeTestRouter('/music')
    const store2 = useLibraryStore(pinia)
    const emptyFirst = vi
      .fn()
      .mockResolvedValueOnce({ items: [] })
      .mockResolvedValueOnce({ items: albums })
    mockedApi.mockImplementation(async (path: string) => {
      if (path === '/libraries') return { items: [musicLib], kinds: [musicKind] }
      if (path === '/libraries/mu/items') return emptyFirst()
      return {}
    })
    store2.libraries = [musicLib]
    store2.kinds = [musicKind]
    store2.loaded = true
    const w2 = mount(MusicView, { global: { plugins: [pinia, router2] } })
    await flushPromises()
    expect(w2.findAll('.pcard')).toHaveLength(0)
    store2.loaded = false
    await flushPromises()
    store2.loaded = true
    await flushPromises()
    await flushPromises()
    expect(emptyFirst).toHaveBeenCalledTimes(2)
    expect(w2.findAll('.pcard')).toHaveLength(2)
  })

  it('discards a stale load-more response after a full reload', async () => {
    let call = 0
    let resolveReload!: (v: any) => void
    let resolveMore!: (v: any) => void
    const { wrapper } = await mountView(async (path: string, options?: any) => {
      if (path === '/libraries') return { items: [musicLib], kinds: [musicKind] }
      if (path === '/libraries/mu/items') {
        call += 1
        if (call === 1) return { items: albums, total: 3 }
        if (options?.query?.page === 2) return new Promise((r) => (resolveMore = r))
        return new Promise((r) => (resolveReload = r))
      }
      return {}
    })
    await flushPromises()
    await wrapper.find('.grid-more button').trigger('click')
    const state = (wrapper.vm as any).$.setupState
    const reload = state.load()
    resolveReload({ items: [{ id: 'al9', kind: 'music', title: '新专辑' }], total: 1 })
    await flushPromises()
    resolveMore({ items: [{ id: 'al3', kind: 'music', title: '旧分页' }], total: 3 })
    await flushPromises()
    await reload
    expect(wrapper.findAll('.music-grid .pcard')).toHaveLength(1)
    expect(wrapper.text()).toContain('新专辑')
    expect(wrapper.text()).not.toContain('旧分页')
    expect(wrapper.find('.grid-more').exists()).toBe(false)
  })
})
