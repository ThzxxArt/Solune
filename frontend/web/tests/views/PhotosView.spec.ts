import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import PhotosView from '@/views/PhotosView.vue'
import { api } from '@/lib/api'
import { useLibraryStore } from '@/stores/library'
import type { Item, KindInfo, Library } from '@/lib/types'
import { freshPinia, makeTestRouter } from '../helpers'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn() }
})

const mockedApi = vi.mocked(api)
let pinia: ReturnType<typeof freshPinia>

const photoKind: KindInfo = {
  kind: 'photo',
  libraryKind: 'photo',
  label: '图片',
  icon: 'image',
  structure: 'photo_album',
  extensions: [],
  accent: '#0f0',
  description: '',
}
const photoLib: Library = {
  id: 'ph',
  name: '图片库',
  kind: 'photo',
  kindInfo: photoKind,
  itemCount: 2,
  paths: [{ id: 'p1', storageId: 's1', rootPath: '/photos', exclude: [] }],
}
const albums: Item[] = [
  { id: 'al1', kind: 'photo', title: '旅行相册', poster: 'cover1', extra: { photoCount: 12 } },
  { id: 'al2', kind: 'photo', title: '日常相册', poster: null },
]

beforeEach(() => {
  pinia = freshPinia()
  mockedApi.mockReset()
})

function defaultApi(overrides: Record<string, () => any> = {}) {
  return async (path: string) => {
    if (overrides[path]) return overrides[path]()
    if (path === '/libraries') return { items: [photoLib], kinds: [photoKind] }
    if (path === '/libraries/ph/items') return { items: albums }
    return {}
  }
}

async function mountView(apiImpl = defaultApi()) {
  const router = await makeTestRouter('/photos')
  mockedApi.mockImplementation(apiImpl)
  const wrapper = mount(PhotosView, { global: { plugins: [pinia, router] } })
  return { wrapper, router }
}

describe('PhotosView', () => {
  it('shows loading skeleton then renders album links with counts', async () => {
    let resolveLibs!: (v: any) => void
    let resolveAlbums!: (v: any) => void
    const apiImpl = async (path: string) => {
      if (path === '/libraries') return new Promise((r) => (resolveLibs = r))
      if (path === '/libraries/ph/items') return new Promise((r) => (resolveAlbums = r))
      return {}
    }
    const { wrapper } = await mountView(apiImpl)
    expect(wrapper.findAll('.album-skeleton')).toHaveLength(6)
    resolveLibs({ items: [photoLib], kinds: [photoKind] })
    await flushPromises()
    resolveAlbums({ items: albums })
    await flushPromises()
    expect(wrapper.find('.photos-head h1').text()).toContain('装进相册')
    expect(wrapper.find('.photos-head__desc').text()).toContain('共 2 个相册')
    const cards = wrapper.findAll('.album-card')
    expect(cards).toHaveLength(2)
    expect(cards[0].attributes('href')).toBe('/item/al1')
    expect(cards[0].find('.album-card__count').text()).toBe('12 张')
    expect(cards[0].find('strong').text()).toBe('旅行相册')
    expect(cards[0].find('img').attributes('src')).toContain('cover1')
    expect(cards[1].find('.album-card__count').exists()).toBe(false)
    expect(cards[1].find('img').exists()).toBe(false)
  })

  it('loads additional photo albums in pages', async () => {
    const extra: Item = { id: 'al3', kind: 'photo', title: '第三册', poster: null }
    const { wrapper } = await mountView(async (path: string, options?: any) => {
      if (path === '/libraries') return { items: [photoLib], kinds: [photoKind] }
      if (path === '/libraries/ph/items') {
        if (options?.query?.page === 2) return { items: [extra], total: 3 }
        return { items: albums, total: 3 }
      }
      return {}
    })
    await flushPromises()
    expect(wrapper.findAll('.album-card')).toHaveLength(2)
    expect(wrapper.find('.photos-head__desc').text()).toContain('已加载 2 / 3 个相册。')
    await wrapper.find('.grid-more button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.album-card')).toHaveLength(3)
    expect(wrapper.find('.photos-head__desc').text()).toContain('共 3 个相册。')
    expect(mockedApi).toHaveBeenCalledWith('/libraries/ph/items', {
      query: { sort: 'recent', page: 2, page_size: 100 },
    })
  })

  it('shows empty states for missing library and empty library', async () => {
    const noLib = await mountView(async () => ({ items: [], kinds: [] }))
    await flushPromises()
    expect(noLib.wrapper.find('.photos-empty h3').text()).toBe('还没有创建图片库')
    expect(noLib.wrapper.find('.photos-empty a').attributes('href')).toBe('/admin/')
    expect(noLib.wrapper.find('.photos-head__desc').text()).not.toContain('个相册')

    pinia = freshPinia()
    const emptyLib = await mountView(defaultApi({ '/libraries/ph/items': () => ({ items: [] }) }))
    await flushPromises()
    expect(emptyLib.wrapper.find('.photos-empty h3').text()).toBe('还没有照片')
    expect(emptyLib.wrapper.find('.photos-empty a').exists()).toBe(false)
  })

  it('shows error state and retries', async () => {
    let fail = true
    const { wrapper } = await mountView(async (path: string) => {
      if (path === '/libraries') return { items: [photoLib], kinds: [photoKind] }
      if (path === '/libraries/ph/items') {
        if (fail) {
          fail = false
          throw new Error('图库失败')
        }
        return { items: albums }
      }
      return {}
    })
    await flushPromises()
    expect(wrapper.find('.photos-empty h3').text()).toBe('加载失败')
    expect(wrapper.text()).toContain('图库失败')
    await wrapper.find('.photos-empty button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.album-card')).toHaveLength(2)
  })

  it('reloads when library store becomes loaded with empty albums', async () => {
    const libraryStore = useLibraryStore(pinia)
    const router = await makeTestRouter('/photos')
    const itemsMock = vi
      .fn()
      .mockResolvedValueOnce({ items: [] })
      .mockResolvedValueOnce({ items: albums })
    mockedApi.mockImplementation(async (path: string) => {
      if (path === '/libraries') return { items: [photoLib], kinds: [photoKind] }
      if (path === '/libraries/ph/items') return itemsMock()
      return {}
    })
    libraryStore.libraries = [photoLib]
    libraryStore.kinds = [photoKind]
    libraryStore.loaded = true
    const wrapper = mount(PhotosView, { global: { plugins: [pinia, router] } })
    await flushPromises()
    expect(wrapper.findAll('.album-card')).toHaveLength(0)
    libraryStore.loaded = false
    await flushPromises()
    libraryStore.loaded = true
    await flushPromises()
    await flushPromises()
    expect(itemsMock).toHaveBeenCalledTimes(2)
    expect(wrapper.findAll('.album-card')).toHaveLength(2)
  })

  it('does not reload on loaded change when albums already exist', async () => {
    const libraryStore = useLibraryStore(pinia)
    const router = await makeTestRouter('/photos')
    const itemsMock = vi.fn().mockResolvedValue({ items: albums })
    mockedApi.mockImplementation(async (path: string) => {
      if (path === '/libraries') return { items: [photoLib], kinds: [photoKind] }
      if (path === '/libraries/ph/items') return itemsMock()
      return {}
    })
    const wrapper = mount(PhotosView, { global: { plugins: [pinia, router] } })
    await flushPromises()
    expect(wrapper.findAll('.album-card')).toHaveLength(2)
    libraryStore.loaded = true
    await flushPromises()
    expect(itemsMock).toHaveBeenCalledTimes(1)
  })

  it('ignores stale reload responses from an earlier request', async () => {
    let call = 0
    let resolveOld!: (v: any) => void
    let resolveNew!: (v: any) => void
    const { wrapper } = await mountView(async (path: string) => {
      if (path === '/libraries') return { items: [photoLib], kinds: [photoKind] }
      if (path === '/libraries/ph/items') {
        call += 1
        if (call === 1) return { items: albums, total: 2 }
        if (call === 2) return new Promise((r) => (resolveOld = r))
        return new Promise((r) => (resolveNew = r))
      }
      return {}
    })
    await flushPromises()
    const state = (wrapper.vm as any).$.setupState
    const oldRequest = state.load()
    const newRequest = state.load()
    resolveNew({ items: [{ id: 'new', kind: 'photo', title: '新相册' }], total: 1 })
    await flushPromises()
    resolveOld({ items: [{ id: 'old', kind: 'photo', title: '旧相册' }], total: 1 })
    await flushPromises()
    await Promise.all([oldRequest, newRequest])
    expect(wrapper.findAll('.album-card')).toHaveLength(1)
    expect(wrapper.text()).toContain('新相册')
    expect(wrapper.text()).not.toContain('旧相册')
  })
})
