import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import DetailView from '@/views/DetailView.vue'
import PhotoLightbox from '@/components/PhotoLightbox.vue'
import { api } from '@/lib/api'
import { saveBlob } from '@/lib/native'
import { useLibraryStore } from '@/stores/library'
import { usePlayerStore } from '@/stores/player'
import { useUiStore } from '@/stores/ui'
import type { Collection, Item, KindInfo } from '@/lib/types'
import { freshPinia, makeTestRouter } from '../helpers'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn() }
})

vi.mock('@/lib/native', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/native')>()
  return { ...actual, saveBlob: vi.fn() }
})

const mockedApi = vi.mocked(api)
const mockedSaveBlob = vi.mocked(saveBlob)
let pinia: ReturnType<typeof freshPinia>

function makeKind(overrides: Partial<KindInfo> & { kind: string }): KindInfo {
  return {
    libraryKind: overrides.kind,
    label: overrides.kind,
    icon: 'film',
    structure: 'single',
    extensions: [],
    accent: '#fff',
    description: '',
    ...overrides,
  }
}

const movieKind = makeKind({ kind: 'movie', label: '电影', icon: 'film' })
const seriesKind = makeKind({ kind: 'series', label: '剧集', icon: 'tv', episodeLabel: '集' })
const albumKind = makeKind({ kind: 'music', label: '音乐', icon: 'music', structure: 'album' })
const photoKind = makeKind({ kind: 'photo', label: '图片', icon: 'image', structure: 'photo_album' })

const longOverview = '这是一段非常长的剧情简介，讲述了一个关于光影与旋律的故事。'.repeat(6)

const movieItem: Item = {
  id: 'it1',
  kind: 'movie',
  title: '电影标题',
  originalTitle: 'Original Title',
  year: 2020,
  poster: 'poster1',
  backdrop: 'backdrop1',
  rating: 8.2,
  ratings: { douban: 8.4, tmdb: 7.5, nfo: 0, imdb: undefined as any, custom: 6.1 },
  genres: ['剧情', '动作'],
  tags: ['标签一', '标签二', '标签三', '标签四', '标签五'],
  overview: longOverview,
  durationMs: 7_200_000,
  airDate: '2020-01-01',
  extra: { artist: '导演', author: '作者', width: 1920, height: 1080 },
  progress: { percent: 0.5, finished: false, positionMs: 600_000, durationMs: 7_200_000, updatedAt: '2026-06-01T00:00:00Z' },
  favorite: false,
  playable: true,
  libraryId: 'lib1',
  library: { id: 'lib1', name: '电影库', kind: 'movie', kindInfo: movieKind },
  cast: [
    { id: 'c1', name: '导演甲', role: 'director', character: '' },
    { id: 'c2', name: '编剧乙', role: 'writer', character: '' },
    { id: 'c3', name: '演员丙', role: 'actor', character: '角色名' },
  ],
}

const similarItems: Item[] = [
  { id: 'sim1', kind: 'movie', title: '相似一' },
  { id: 'sim2', kind: 'movie', title: '相似二' },
]

function movieApi(overrides: Record<string, (options?: any) => any> = {}) {
  return async (path: string, options?: any) => {
    if (overrides[path]) return overrides[path](options)
    if (path === '/items/it1') return { item: movieItem }
    if (path === '/items/it1/similar') return { items: similarItems }
    return {}
  }
}

beforeEach(() => {
  pinia = freshPinia()
  mockedApi.mockReset()
  localStorage.clear()
})

afterEach(() => {
  vi.useRealTimers()
  delete (window.history as any).length
})

async function mountDetail(
  apiImpl: (path: string, options?: any) => any = movieApi(),
  path = '/item/it1',
  kinds?: KindInfo[],
) {
  const router = await makeTestRouter(path)
  const push = vi.spyOn(router, 'push').mockResolvedValue(undefined as any)
  const back = vi.spyOn(router, 'back').mockImplementation(() => {})
  mockedApi.mockImplementation(apiImpl)
  if (kinds) useLibraryStore(pinia).kinds = kinds
  const wrapper = mount(DetailView, {
    global: { plugins: [pinia, router], stubs: { teleport: true } },
  })
  await flushPromises()
  return { wrapper, router, push, back }
}

describe('DetailView', () => {
  it('shows loading skeleton then renders a full movie detail page', async () => {
    let resolveItem!: (v: any) => void
    const router = await makeTestRouter('/item/it1')
    mockedApi.mockImplementation((path: string) => {
      if (path === '/items/it1') return new Promise((r) => (resolveItem = r))
      if (path === '/items/it1/similar') return Promise.resolve({ items: similarItems })
      return Promise.resolve({})
    })
    const wrapper = mount(DetailView, {
      global: { plugins: [pinia, router], stubs: { teleport: true } },
    })
    expect(wrapper.find('.detail__loading').exists()).toBe(true)
    expect(wrapper.find('.detail__skeleton-hero').exists()).toBe(true)
    resolveItem({ item: movieItem })
    await flushPromises()

    expect(wrapper.find('.detail__title').text()).toBe('电影标题')
    expect(wrapper.find('.detail__orig').text()).toBe('Original Title')
    expect(wrapper.find('.detail__crumbs .pill').text()).toContain('电影')
    expect(wrapper.find('a.crumb-link').attributes('href')).toBe('/browse/lib1')
    const meta = wrapper.find('.detail__meta').text()
    expect(meta).toContain('2020')
    expect(meta).toContain('播出 2020-01-01')
    expect(meta).toContain('2 小时')
    expect(meta).toContain('导演')
    expect(meta).toContain('@作者')
    expect(meta).toContain('1920 × 1080')

    const ratings = wrapper.findAll('.rating-pill')
    expect(ratings).toHaveLength(3)
    expect(ratings[0].text()).toContain('豆瓣')
    expect(ratings[0].text()).toContain('8.4')
    expect(ratings[1].text()).toContain('TMDB')
    expect(ratings[2].text()).toContain('CUSTOM')
    expect(ratings[2].text()).toContain('6.1')
    expect(wrapper.findAll('.tag').length).toBeGreaterThanOrEqual(2)
    expect(wrapper.findAll('.tag--soft')).toHaveLength(4)

    // overview expand/collapse
    expect(wrapper.find('.detail__overview').classes()).not.toContain('is-open')
    await wrapper.find('.detail__more').trigger('click')
    expect(wrapper.find('.detail__overview').classes()).toContain('is-open')
    expect(wrapper.find('.detail__more').text()).toContain('收起')
    await wrapper.find('.detail__more').trigger('click')
    expect(wrapper.find('.detail__overview').classes()).not.toContain('is-open')

    // primary play uses continue-watching label
    const playBtn = wrapper.find('.detail__play')
    expect(playBtn.text()).toContain('继续观看 · 10:00')
    expect(wrapper.find('.detail__resume').text()).toContain('已观看 50%')
    expect(wrapper.find('.detail__resume').text()).toContain('看到 10:00')

    // cast cards with roles/characters
    const cast = wrapper.findAll('.cast-card')
    expect(cast).toHaveLength(3)
    expect(cast[0].text()).toContain('导演甲')
    expect(cast[0].text()).toContain('导演')
    expect(cast[1].text()).toContain('编剧')
    expect(cast[2].text()).toContain('角色名')

    // similar row
    const row = wrapper.find('.row-section')
    expect(row.exists()).toBe(true)
    expect(row.find('.section-title').text()).toContain('相似推荐')
    expect(wrapper.findAll('.row-section .pcard')).toHaveLength(2)
  })

  it('handles primary play for standalone tracks and photo images', async () => {
    const track: Item = {
      id: 'tr1',
      kind: 'music.track',
      title: '曲目一',
      durationMs: 180_000,
      playable: true,
      extra: { artist: '歌手' },
      series: { id: 'al1', kind: 'music', title: '专辑名', poster: 'album-cover' },
      library: { id: 'lib-mu', name: '音乐库', kind: 'music', kindInfo: albumKind },
    }
    const player = usePlayerStore(pinia)
    const playSingle = vi.spyOn(player, 'playSingle').mockResolvedValue(undefined)
    const trackCase = await mountDetail(
      async (path: string) => {
        if (path === '/items/tr1') return { item: track }
        return {}
      },
      '/item/tr1',
      [albumKind],
    )
    expect(trackCase.wrapper.find('.detail__title').text()).toBe('曲目一')
    expect(trackCase.wrapper.find('.detail__section').exists()).toBe(false)
    await trackCase.wrapper.find('.detail__play').trigger('click')
    expect(playSingle).toHaveBeenCalledWith({
      id: 'tr1',
      title: '曲目一',
      artist: '歌手',
      album: '专辑名',
      durationMs: 180_000,
      cover: 'album-cover',
    })

    pinia = freshPinia()
    const photoImage: Item = {
      id: 'img1',
      kind: 'photo.image',
      title: '原图',
      poster: 'file:photo-file',
      extra: { width: 800, height: 600 },
      library: { id: 'lib-p', name: '图片库', kind: 'photo', kindInfo: photoKind },
    }
    const imageCase = await mountDetail(
      async (path: string) => {
        if (path === '/items/img1') return { item: photoImage }
        return {}
      },
      '/item/img1',
      [photoKind],
    )
    expect(imageCase.wrapper.find('.detail__play').text()).toContain('查看原图')
    expect(imageCase.wrapper.find('.photo-grid').exists()).toBe(false)
    await imageCase.wrapper.find('.detail__play').trigger('click')
    expect(imageCase.wrapper.findComponent(PhotoLightbox).exists()).toBe(true)
  })

  it('loads more photo children in pages using offset', async () => {
    const album: Item = {
      id: 'palbum',
      kind: 'photo',
      title: '大相册',
      childrenTotal: 3,
      library: { id: 'lib-p', name: '图片库', kind: 'photo', kindInfo: photoKind },
      children: [
        { id: 'p1', kind: 'photo.image', title: '照片一', poster: 'file:p1' },
        { id: 'p2', kind: 'photo.image', title: '照片二', poster: 'file:p2' },
      ],
    }
    const { wrapper } = await mountDetail(
      async (path: string, options?: any) => {
        if (path === '/items/palbum') return { item: album }
        if (path === '/items/palbum/children') {
          expect(options.query).toEqual({ offset: 2, page_size: 100 })
          return {
            items: [{ id: 'p3', kind: 'photo.image', title: '照片三', poster: 'file:p3' }],
            total: 3,
          }
        }
        return {}
      },
      '/item/palbum',
      [photoKind],
    )
    expect(wrapper.findAll('.photo-cell')).toHaveLength(2)
    await wrapper.find('.detail__load-more button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.photo-cell')).toHaveLength(3)
    expect(wrapper.find('.detail__load-more').exists()).toBe(false)
  })

  it('ignores stale load-more children after navigating to another item', async () => {
    let resolveMore!: (v: any) => void
    const albumA: Item = {
      id: 'pa1',
      kind: 'photo',
      title: '相册甲',
      childrenTotal: 2,
      library: { id: 'lib-p', name: '图片库', kind: 'photo', kindInfo: photoKind },
      children: [{ id: 'p1', kind: 'photo.image', title: '甲一', poster: 'file:a1' }],
    }
    const albumB: Item = {
      id: 'pb1',
      kind: 'photo',
      title: '相册乙',
      childrenTotal: 1,
      library: { id: 'lib-p', name: '图片库', kind: 'photo', kindInfo: photoKind },
      children: [{ id: 'b1', kind: 'photo.image', title: '乙一', poster: 'file:b1' }],
    }
    const { wrapper, router, push } = await mountDetail(
      async (path: string) => {
        if (path === '/items/pa1') return { item: albumA }
        if (path === '/items/pa1/children') return new Promise((resolve) => (resolveMore = resolve))
        if (path === '/items/pb1') return { item: albumB }
        return {}
      },
      '/item/pa1',
      [photoKind],
    )
    expect(wrapper.find('.detail__title').text()).toBe('相册甲')
    await wrapper.find('.detail__load-more button').trigger('click')
    expect(wrapper.find('.detail__load-more button').attributes('disabled')).toBeDefined()
    push.mockRestore()
    await router.push('/item/pb1')
    await flushPromises()
    expect(wrapper.find('.detail__title').text()).toBe('相册乙')
    expect(wrapper.find('.detail__load-more').exists()).toBe(false)
    resolveMore({
      items: [{ id: 'p2', kind: 'photo.image', title: '甲二', poster: 'file:a2' }],
      total: 2,
    })
    await flushPromises()
    expect(wrapper.find('.detail__title').text()).toBe('相册乙')
    expect(wrapper.findAll('.photo-cell')).toHaveLength(1)
    expect(wrapper.text()).not.toContain('甲二')
  })

  it('handles primary play, favorite toggling and goBack history branches', async () => {
    const { wrapper, push, back } = await mountDetail()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const apiCalls: Array<[string, any]> = []
    mockedApi.mockImplementation((path: string, options?: any) => {
      apiCalls.push([path, options])
      if (path === '/items/it1') return Promise.resolve({ item: { ...movieItem } })
      if (path === '/items/it1/similar') return Promise.resolve({ items: [] })
      if (path === '/items/it1/favorite') return Promise.resolve({})
      return Promise.resolve({})
    })

    await wrapper.find('.detail__play').trigger('click')
    expect(push).toHaveBeenCalledWith('/play/it1')

    // favorite add
    await wrapper.find('.detail__fav[aria-label="收藏"]').trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/items/it1/favorite', { method: 'POST' })
    expect(toastSpy).toHaveBeenCalledWith('已加入收藏', 'success', 1800)
    expect(wrapper.find('.detail__fav[aria-label="取消收藏"]').classes()).toContain('is-active')

    // favorite remove
    await wrapper.find('.detail__fav[aria-label="取消收藏"]').trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/items/it1/favorite', { method: 'DELETE' })
    expect(toastSpy).toHaveBeenCalledWith('已取消收藏', 'success', 1800)

    // favorite failure
    mockedApi.mockRejectedValueOnce(new Error('收藏失败'))
    await wrapper.find('.detail__fav[aria-label="收藏"]').trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('收藏失败', 'error')

    // goBack: history length 1 falls back to home
    expect(window.history.length).toBe(1)
    await wrapper.find('.detail__back').trigger('click')
    expect(push).toHaveBeenCalledWith('/')

    // history length > 1 uses router.back()
    Object.defineProperty(window.history, 'length', { configurable: true, get: () => 2 })
    await wrapper.find('.detail__back').trigger('click')
    expect(back).toHaveBeenCalled()
    expect(apiCalls.length).toBeGreaterThanOrEqual(1)
  })

  it('manages collections modal: loading, toggle, create, errors and close', async () => {
    let resolveCollections!: (v: any) => void
    let collections = [
      { id: 'c1', name: '片单一', description: '', isPublic: false, itemCount: 2, items: [], contains: false },
      { id: 'c2', name: '片单二', description: '', isPublic: false, itemCount: 0, items: [], contains: true },
    ] as Collection[]
    const calls: Array<[string, any]> = []
    const apiImpl = async (path: string, options?: any) => {
      calls.push([path, options])
      if (path === '/items/it1') return { item: { ...movieItem, overview: '短简介' } }
      if (path === '/items/it1/similar') return { items: [] }
      if (path === '/me/collections' && !options?.method) {
        if (options?.query?.itemId === 'it1' && calls.filter(([p]) => p === '/me/collections').length === 1) {
          return new Promise((r) => (resolveCollections = r))
        }
        return { items: collections.map((c) => ({ ...c })) }
      }
      if (path === '/me/collections/c1/items' && options?.method === 'POST') return {}
      if (path === '/me/collections/c2/items/it1' && options?.method === 'DELETE') return {}
      if (path === '/me/collections' && options?.method === 'POST') {
        return { collection: { id: 'c3', name: options.body.name } }
      }
      if (path === '/me/collections/c3/items' && options?.method === 'POST') return {}
      return {}
    }
    const { wrapper } = await mountDetail(apiImpl)
    expect(wrapper.find('.detail__more').exists()).toBe(false) // short overview

    await wrapper.find('.detail__fav[aria-label="加入片单"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('.modal-card').exists()).toBe(true)
    expect(wrapper.find('.modal-card__loading').exists()).toBe(true)
    resolveCollections({ items: collections.map((c) => ({ ...c })) })
    await flushPromises()
    const options = wrapper.findAll('.collection-option')
    expect(options).toHaveLength(2)
    expect(options[0].text()).toContain('2 部作品')
    expect(options[0].text()).toContain('点击加入')
    expect(options[1].text()).toContain('已加入')
    expect(options[1].classes()).toContain('active')

    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')

    // add to collection c1
    await options[0].trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/me/collections/c1/items', {
      method: 'POST',
      body: { itemId: 'it1' },
    })
    expect(toastSpy).toHaveBeenCalledWith('已加入片单「片单一」', 'success', 1600)
    expect(wrapper.findAll('.collection-option')[0].classes()).toContain('active')
    expect(wrapper.findAll('.collection-option')[0].text()).toContain('3 部作品')

    // remove from collection c2 (itemCount 0 decrements but clamped to 0)
    await wrapper.findAll('.collection-option')[1].trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/me/collections/c2/items/it1', { method: 'DELETE' })
    expect(toastSpy).toHaveBeenCalledWith('已从「片单二」移除', 'success', 1600)
    expect(wrapper.findAll('.collection-option')[1].text()).toContain('0 部作品')

    // toggle failure
    mockedApi.mockRejectedValueOnce(new Error('切换失败'))
    await wrapper.findAll('.collection-option')[0].trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('切换失败', 'error')

    // create new collection and add
    collections = [
      { id: 'c1', name: '片单一', description: '', isPublic: false, itemCount: 3, items: [], contains: true },
      { id: 'c3', name: '新片单', description: '', isPublic: false, itemCount: 1, items: [], contains: true },
    ]
    const createBtn = wrapper.find('.collection-create button')
    expect((createBtn.element as HTMLButtonElement).disabled).toBe(true)
    await wrapper.find('.collection-create input').setValue('  新片单  ')
    await wrapper.find('.collection-create').trigger('submit')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/me/collections', { method: 'POST', body: { name: '新片单' } })
    expect(mockedApi).toHaveBeenCalledWith('/me/collections/c3/items', {
      method: 'POST',
      body: { itemId: 'it1' },
    })
    expect(toastSpy).toHaveBeenCalledWith('已创建片单「新片单」并加入', 'success')
    expect((wrapper.find('.collection-create input').element as HTMLInputElement).value).toBe('')
    expect(wrapper.findAll('.collection-option')[1].text()).toContain('新片单')

    // create validation: blank name does nothing
    await wrapper.find('.collection-create').trigger('submit')
    expect(mockedApi.mock.calls.filter(([p, o]) => p === '/me/collections' && o?.method === 'POST')).toHaveLength(1)

    // create failure
    await wrapper.find('.collection-create input').setValue('失败片单')
    mockedApi.mockRejectedValueOnce(new Error('创建片单失败'))
    await wrapper.find('.collection-create').trigger('submit')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('创建片单失败', 'error')

    // close via close button and mask
    await wrapper.find('.modal-card__close').trigger('click')
    expect(wrapper.find('.modal-card').exists()).toBe(false)
    await wrapper.find('.detail__fav[aria-label="加入片单"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('.modal-card').exists()).toBe(true)
    await wrapper.find('.modal-mask').trigger('mousedown')
    expect(wrapper.find('.modal-card').exists()).toBe(false)
  })

  it('ignores stale collection list responses after reopening the modal', async () => {
    let resolveFirst!: (v: any) => void
    let calls = 0
    const { wrapper } = await mountDetail(async (path: string, options?: any) => {
      if (path === '/items/it1') return { item: { ...movieItem, overview: '短简介' } }
      if (path === '/items/it1/similar') return { items: [] }
      if (path === '/me/collections' && !options?.method) {
        calls += 1
        if (calls === 1) return new Promise((r) => (resolveFirst = r))
        return {
          items: [
            { id: 'b1', name: '新片单', description: '', isPublic: false, itemCount: 0, items: [] },
          ],
        }
      }
      return {}
    })
    await wrapper.find('.detail__fav[aria-label="加入片单"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('.modal-card__loading').exists()).toBe(true)
    await wrapper.find('.modal-card__close').trigger('click')
    await wrapper.find('.detail__fav[aria-label="加入片单"]').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.collection-option')).toHaveLength(1)
    expect(wrapper.find('.collection-option').text()).toContain('新片单')

    resolveFirst({
      items: [{ id: 'a1', name: '旧片单', description: '', isPublic: false, itemCount: 0, items: [] }],
    })
    await flushPromises()
    expect(wrapper.findAll('.collection-option')).toHaveLength(1)
    expect(wrapper.find('.collection-option').text()).toContain('新片单')
  })

  it('shows empty collections and collection load errors', async () => {
    const { wrapper } = await mountDetail(async (path: string, options?: any) => {
      if (path === '/items/it1') return { item: { ...movieItem, overview: '' } }
      if (path === '/items/it1/similar') return { items: [] }
      if (path === '/me/collections') {
        if (options?.query?.itemId) throw new Error('片单加载失败')
        return { items: [] }
      }
      return {}
    })
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    await wrapper.find('.detail__fav[aria-label="加入片单"]').trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('片单加载失败', 'error')
    expect(wrapper.find('.modal-card__empty').text()).toContain('还没有片单')

    // empty collections list path
    mockedApi.mockImplementation(async (path: string) => {
      if (path === '/items/it1') return { item: movieItem }
      if (path === '/items/it1/similar') return { items: [] }
      if (path === '/me/collections') return { items: [] }
      return {}
    })
    pinia = freshPinia()
    const second = await mountDetail(async (path: string) => {
      if (path === '/items/it1') return { item: movieItem }
      if (path === '/items/it1/similar') return { items: [] }
      if (path === '/me/collections') return { items: [] }
      return {}
    })
    await second.wrapper.find('.detail__fav[aria-label="加入片单"]').trigger('click')
    await flushPromises()
    expect(second.wrapper.find('.modal-card__empty').exists()).toBe(true)
  })

  it('renders series seasons, switches seasons and plays episodes', async () => {
    const season1: Item = {
      id: 'sea1',
      kind: 'series.season',
      title: '第一季',
      seasonNumber: 1,
      extra: { episodeCount: 10, watchedCount: 0 },
      children: [
        { id: 'ep3', kind: 'series.episode', title: '第一季第一集', episodeNumber: 1, overview: '一', durationMs: 1800_000 },
        { id: 'ep4', kind: 'series.episode', title: '第一季第二集', episodeNumber: 2, airDate: '2024-01-02', progress: { percent: 0.5, finished: false, positionMs: 1000, durationMs: 2000 } },
      ],
    }
    const season2: Item = {
      id: 'sea2',
      kind: 'series.season',
      title: '第二季',
      seasonNumber: 2,
      extra: { episodeCount: 10, watchedCount: 5 },
      children: [
        { id: 'ep1', kind: 'series.episode', title: '第二季第一集', episodeNumber: 1, durationMs: 1800_000, progress: { percent: 1, finished: true, positionMs: 1800_000, durationMs: 1800_000 } },
        { id: 'ep2', kind: 'series.episode', title: '第二季第二集', episodeNumber: 2, progress: { percent: 0.5, finished: false, positionMs: 500, durationMs: 1000 } },
      ],
    }
    const season0: Item = {
      id: 'sea0',
      kind: 'series.season',
      title: '特别篇',
      seasonNumber: 0,
      extra: { episodeCount: 2, watchedCount: 2 },
      children: [],
    }
    const seriesItem: Item = {
      id: 'series1',
      kind: 'series',
      title: '示例剧集',
      poster: 'series-poster',
      library: { id: 'lib-s', name: '剧集库', kind: 'series', kindInfo: seriesKind },
      children: [season1, season2, season0],
      cast: [{ id: 'c1', name: '某演员', role: 'actor', character: '' }],
    }
    let resolveSeason!: (v: any) => void
    let resolveSeason1!: (v: any) => void
    const apiImpl = async (path: string) => {
      if (path === '/items/series1') return { item: seriesItem }
      if (path === '/items/series1/similar') return { items: [] }
      if (path === '/items/sea2') {
        return new Promise((r) => (resolveSeason = r))
      }
      if (path === '/items/sea1') return new Promise((r) => (resolveSeason1 = r))
      return {}
    }
    const { wrapper, push } = await mountDetail(apiImpl, '/item/series1')
    // preferred season: sea2 (partially watched); the main page renders before the season finishes
    expect(mockedApi).toHaveBeenCalledWith('/items/sea2')
    expect(wrapper.find('.detail__loading').exists()).toBe(false)
    expect(wrapper.find('.detail__title').text()).toContain('示例剧集')
    expect(wrapper.findAll('.ep-skeleton').length).toBeGreaterThan(0)
    resolveSeason({ item: season2 })
    await flushPromises()
    await flushPromises()
    expect(wrapper.find('.detail__ep-head .section-title').text()).toContain('选集')
    expect(wrapper.findAll('.season-tab')).toHaveLength(3)
    expect(wrapper.findAll('.season-tab')[0].text()).toContain('第 1 季')
    expect(wrapper.findAll('.season-tab')[0].text()).toContain('0/10')
    expect(wrapper.findAll('.season-tab')[1].classes()).toContain('active')
    expect(wrapper.findAll('.season-tab')[2].text()).toContain('特别篇')
    expect(wrapper.findAll('.ep-card')).toHaveLength(2)
    expect(wrapper.findAll('.ep-card')[0].text()).toContain('第 1 集')
    expect(wrapper.findAll('.ep-card')[0].find('.ep-card__done').exists()).toBe(true)
    expect(wrapper.findAll('.ep-card')[0].find('.ep-card__bar').exists()).toBe(false)
    expect(wrapper.findAll('.ep-card')[1].find('.ep-card__bar i').attributes('style')).toContain('width: 50%')
    expect(wrapper.findAll('.ep-card')[1].text()).toContain('第 2 集')
    expect(wrapper.find('.detail__section .detail__count').text()).toContain('2 集')

    await wrapper.find('.ep-card').trigger('click')
    expect(push).toHaveBeenCalledWith('/play/ep1')

    // selecting the active season is a no-op
    const before = mockedApi.mock.calls.filter(([p]) => p === '/items/sea2').length
    await wrapper.findAll('.season-tab')[1].trigger('click')
    expect(mockedApi.mock.calls.filter(([p]) => p === '/items/sea2').length).toBe(before)

    // switch to season 1: shows episode skeleton while loading
    await wrapper.findAll('.season-tab')[0].trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.season-tab')[0].classes()).toContain('active')
    expect(wrapper.findAll('.ep-skeleton').length).toBeGreaterThan(0)
    resolveSeason1({ item: season1 })
    await flushPromises()
    await flushPromises()
    expect(wrapper.findAll('.ep-card')).toHaveLength(2)
    expect(wrapper.findAll('.ep-card')[0].text()).toContain('第 1 集')
    expect(wrapper.findAll('.ep-card')[1].text()).toContain('2024-01-02')
    expect(wrapper.findAll('.ep-card')[1].find('.ep-card__done').exists()).toBe(false)

    // season load error shows a retryable error instead of a misleading empty state
    mockedApi.mockRejectedValueOnce(new Error('季失败'))
    await wrapper.findAll('.season-tab')[2].trigger('click')
    await flushPromises()
    await flushPromises()
    expect(wrapper.find('.detail__season-error').text()).toContain('季失败')
    expect(wrapper.find('.detail__none').exists()).toBe(false)
    mockedApi.mockResolvedValueOnce({ item: season0 })
    await wrapper.find('.detail__season-error button').trigger('click')
    await flushPromises()
    expect(wrapper.find('.detail__season-error').exists()).toBe(false)
    expect(wrapper.find('.detail__none').text()).toContain('这一季暂时没有可播放的剧集')

    // primary button for series with watched seasons
    expect(wrapper.find('.detail__play').text()).toContain('继续观看')
    await wrapper.find('.detail__play').trigger('click')
    expect(push).toHaveBeenCalledWith('/play/series1')
  })

  it('renders season item episodes directly and picks the first season when none are partially watched', async () => {
    const season: Item = {
      id: 'sea-only',
      kind: 'series.season',
      title: '第一季',
      seasonNumber: 1,
      episodeLabel: undefined as any,
      library: { id: 'lib-s', name: '剧集库', kind: 'series', kindInfo: seriesKind },
      progress: { percent: 0.5, finished: false, positionMs: 400_000, durationMs: 1000_000 },
      children: [
        { id: 'e1', kind: 'series.episode', title: '第一集', episodeNumber: 1, progress: { percent: 1, finished: true, positionMs: 1, durationMs: 1 } },
        { id: 'e2', kind: 'series.episode', title: '第二集', episodeNumber: 2 },
      ],
      extra: { episodeCount: 2, watchedCount: 1 },
    }
    const { wrapper, push } = await mountDetail(
      async (path: string) => {
        if (path === '/items/sea-only') return { item: season }
        return { items: [] }
      },
      '/item/sea-only',
    )
    expect(wrapper.find('.detail__ep-head .section-title').text()).toContain('剧集列表')
    expect(wrapper.findAll('.season-tab')).toHaveLength(0)
    expect(wrapper.findAll('.ep-card')).toHaveLength(2)
    // primaryLabel for episodes with progress > 3000ms → continue watching
    expect(wrapper.find('.detail__play').text()).toContain('继续观看 · 6:40')
    await wrapper.find('.detail__play').trigger('click')
    expect(push).toHaveBeenCalledWith('/play/sea-only')

    // episodes with no progress → from episode 1
    pinia = freshPinia()
    const noProgressSeason = { ...season, progress: undefined }
    const second = await mountDetail(
      async (path: string) => {
        if (path === '/items/sea-only') return { item: noProgressSeason }
        return { items: [] }
      },
      '/item/sea-only',
    )
    expect(second.wrapper.find('.detail__play').text()).toContain('从第 1 集开始')

    // series where no season is partially watched falls back to first child
    pinia = freshPinia()
    const s1 = { id: 'seaA', kind: 'series.season', title: 'S1', seasonNumber: 1, extra: { episodeCount: 4, watchedCount: 0 }, children: [] }
    const s2 = { id: 'seaB', kind: 'series.season', title: 'S2', seasonNumber: 2, extra: { episodeCount: 4, watchedCount: 0 }, children: [] }
    const seriesNoPartial: Item = { id: 'ser2', kind: 'series', title: '剧', children: [s1, s2] }
    const third = await mountDetail(
      async (path: string) => {
        if (path === '/items/ser2') return { item: seriesNoPartial }
        if (path === '/items/seaA') return { item: s1 }
        return { items: [] }
      },
      '/item/ser2',
    )
    expect(mockedApi).toHaveBeenCalledWith('/items/seaA')
    expect(third.wrapper.find('.detail__play').text()).toContain('从第 1 集开始')
  })

  it('renders album tracks, plays tracks and handles an empty album', async () => {
    const album: Item = {
      id: 'al1',
      kind: 'music',
      title: '专辑名',
      poster: 'album-poster',
      extra: { artist: '专辑歌手' },
      library: { id: 'lib-m', name: '音乐库', kind: 'music', kindInfo: albumKind },
      children: [
        { id: 'tr1', kind: 'music.track', title: '曲目一', durationMs: 180_000, extra: { artist: '歌手一' } },
        { id: 'tr2', kind: 'music.track', title: '曲目二', durationMs: 240_000 },
      ],
    }
    const player = usePlayerStore(pinia)
    player.queue = [{ id: 'tr1', title: '曲目一' }]
    player.index = 0
    player.playing = true
    const playQueue = vi.spyOn(player, 'playQueue').mockResolvedValue(undefined)

    const { wrapper } = await mountDetail(
      async (path: string) => {
        if (path === '/items/al1') return { item: album }
        return {}
      },
      '/item/al1',
    )
    // similar recommendations skipped for music
    expect(mockedApi.mock.calls.some(([p]) => p.includes('/similar'))).toBe(false)
    expect(wrapper.find('.detail__play').text()).toContain('播放全部')
    expect(wrapper.find('a.crumb-link').attributes('href')).toBe('/music')
    expect(wrapper.findAll('.track')).toHaveLength(2)
    expect(wrapper.findAll('.track')[0].classes()).toContain('active')
    expect(wrapper.findAll('.track')[0].find('.eq').exists()).toBe(true)
    expect(wrapper.findAll('.track')[0].find('.track__no').text()).toBe('')
    expect(wrapper.findAll('.track')[0].find('.track__title small').text()).toBe('歌手一')
    expect(wrapper.findAll('.track')[1].find('.track__no').text()).toBe('02')
    expect(wrapper.findAll('.track')[1].find('.track__title small').text()).toBe('专辑歌手')
    expect(wrapper.findAll('.track')[0].find('.track__dur').text()).toBe('3:00')

    await wrapper.findAll('.track')[1].trigger('click')
    await flushPromises()
    expect(playQueue).toHaveBeenCalledWith(
      [
        { id: 'tr1', title: '曲目一', artist: '歌手一', album: '专辑名', durationMs: 180_000, cover: 'album-poster' },
        { id: 'tr2', title: '曲目二', artist: '专辑歌手', album: '专辑名', durationMs: 240_000, cover: 'album-poster' },
      ],
      1,
    )

    await wrapper.find('.detail__play').trigger('click')
    expect(playQueue).toHaveBeenLastCalledWith(expect.any(Array), 0)
    await wrapper.find('.section-head .btn-primary').trigger('click')
    expect(playQueue).toHaveBeenLastCalledWith(expect.any(Array), 0)

    // empty album
    pinia = freshPinia()
    const emptyAlbum = { ...album, children: [] }
    const second = await mountDetail(
      async (path: string) => {
        if (path === '/items/al1') return { item: emptyAlbum }
        return {}
      },
      '/item/al1',
    )
    expect(second.wrapper.find('.detail__none').text()).toContain('这张专辑还没有曲目')
    expect(second.wrapper.find('.section-head .btn-primary').exists()).toBe(false)
    expect(second.wrapper.find('.detail__play').text()).toContain('播放全部')
    await second.wrapper.find('.detail__play').trigger('click')
  })

  it('renders photo albums with lightbox interaction and empty photo state', async () => {
    const album: Item = {
      id: 'ph1',
      kind: 'photo',
      title: '旅行相册',
      childrenTotal: 5,
      library: { id: 'lib-p', name: '图片库', kind: 'photo', kindInfo: photoKind },
      children: [
        { id: 'p1', kind: 'photo.image', title: '照片一', poster: 'file:photo1', extra: { width: 800, height: 600 } },
        { id: 'p2', kind: 'photo.image', title: '无图照片' },
        { id: 'p3', kind: 'photo.image', title: '照片二', poster: 'file:photo2' },
      ],
    }
    const { wrapper } = await mountDetail(
      async (path: string) => {
        if (path === '/items/ph1') return { item: album }
        return {}
      },
      '/item/ph1',
    )
    expect(wrapper.find('.detail__play').text()).toContain('浏览照片')
    expect(wrapper.find('a.crumb-link').attributes('href')).toBe('/photos')
    expect(wrapper.findAll('.photo-cell')).toHaveLength(2)
    expect(wrapper.findAll('.photo-cell')[0].find('.photo-cell__title').text()).toBe('照片一')
    expect(wrapper.find('.detail__section .detail__count').text()).toContain('5 张')

    // open lightbox via primary play
    await wrapper.find('.detail__play').trigger('click')
    let lightbox = wrapper.findComponent(PhotoLightbox)
    expect(lightbox.exists()).toBe(true)
    expect((lightbox.props('images') as any[])).toHaveLength(2)
    expect((lightbox.props('images') as any[])[0]).toMatchObject({
      title: '照片一',
      subtitle: '800 × 600',
    })
    expect((lightbox.props('images') as any[])[1].subtitle).toBe('')
    expect(lightbox.props('index')).toBe(0)

    // navigate and close via emitted events
    lightbox.vm.$emit('update:index', 1)
    await flushPromises()
    expect(wrapper.findComponent(PhotoLightbox).props('index')).toBe(1)
    lightbox.vm.$emit('close')
    await flushPromises()
    expect(wrapper.findComponent(PhotoLightbox).exists()).toBe(false)

    // click a photo cell opens at that index
    await wrapper.findAll('.photo-cell')[1].trigger('click')
    await flushPromises()
    expect(wrapper.findComponent(PhotoLightbox).props('index')).toBe(1)

    // empty photo album
    pinia = freshPinia()
    const emptyAlbum = { ...album, children: [], childrenTotal: 0 }
    const second = await mountDetail(
      async (path: string) => {
        if (path === '/items/ph1') return { item: emptyAlbum }
        return {}
      },
      '/item/ph1',
    )
    expect(second.wrapper.find('.detail__none').text()).toContain('这个相册还没有照片')
    expect(second.wrapper.find('.detail__count').exists()).toBe(false)
    await second.wrapper.find('.detail__play').trigger('click')
    expect(second.wrapper.findComponent(PhotoLightbox).exists()).toBe(false)
  })

  it('covers alternate primary labels, fallback kinds, short overview and skipped similar', async () => {
    // finished progress playable → 再次播放; no progress → 立即播放
    const finished = {
      ...movieItem,
      id: 'fin',
      progress: { percent: 1, finished: true, positionMs: 7_200_000, durationMs: 7_200_000 },
      library: undefined,
      cast: undefined,
      overview: '短',
      originalTitle: '电影标题',
      year: undefined,
      airDate: undefined,
      durationMs: undefined,
      extra: undefined,
      genres: undefined,
      ratings: undefined,
    } as Item
    const first = await mountDetail(
      async (path: string) => {
        if (path === '/items/fin') return { item: finished }
        if (path === '/items/fin/similar') return { items: [] }
        return {}
      },
      '/item/fin',
      [movieKind],
    )
    expect(first.wrapper.find('.detail__play').text()).toContain('再次播放')
    expect(first.wrapper.find('.detail__resume').exists()).toBe(false)
    expect(first.wrapper.find('a.crumb-link').exists()).toBe(false)
    expect(first.wrapper.find('.detail__more').exists()).toBe(false)
    expect(first.wrapper.find('.detail__meta').exists()).toBe(true)

    // playable with no progress
    pinia = freshPinia()
    const freshItem = { ...finished, id: 'fresh', progress: undefined }
    const second = await mountDetail(
      async (path: string) => {
        if (path === '/items/fresh') return { item: freshItem }
        return { items: [] }
      },
      '/item/fresh',
    )
    expect(second.wrapper.find('.detail__play').text()).toContain('立即播放')

    // non-playable unknown kind with no kind info and children that are not seasons
    pinia = freshPinia()
    const unknown: Item = {
      id: 'unk',
      kind: 'mystery',
      title: '神秘作品',
      overview: '',
      children: [{ id: 'k1', kind: 'movie.episode', title: '不是季' }],
    }
    const third = await mountDetail(
      async (path: string) => {
        if (path === '/items/unk') return { item: unknown }
        if (path === '/items/unk/similar') return { items: [] }
        return {}
      },
      '/item/unk',
    )
    expect(third.wrapper.find('.detail__play').exists()).toBe(false)
    expect(third.wrapper.find('.detail__section').exists()).toBe(false)
    expect(third.wrapper.find('.detail__crumbs .pill').text().trim()).toBe('')
    expect(third.wrapper.find('.detail__overview').exists()).toBe(false)

    // short_video library link + primary with episodes branch (non-playable with seasonChips none)
    pinia = freshPinia()
    const shortItem: Item = {
      id: 'sv',
      kind: 'short_video',
      title: '短视频',
      library: { id: 'lib-sv', name: '短视频库', kind: 'short_video', kindInfo: makeKind({ kind: 'short_video', label: '短视频', icon: 'clapperboard' }) },
    }
    const fourth = await mountDetail(
      async (path: string) => {
        if (path === '/items/sv') return { item: shortItem }
        return { items: [] }
      },
      '/item/sv',
    )
    expect(fourth.wrapper.find('a.crumb-link').attributes('href')).toBe('/shorts')
    expect(fourth.wrapper.find('.detail__play').exists()).toBe(false)

    // custom episodeLabel from library kind info
    pinia = freshPinia()
    const customSeasonKind = makeKind({ kind: 'series', label: '剧集', icon: 'tv', episodeLabel: '话' })
    const seasonWithCustomLabel: Item = {
      id: 'sea-x',
      kind: 'series.season',
      title: '第一季',
      seasonNumber: 1,
      library: { id: 'lib-x', name: '剧集', kind: 'series', kindInfo: customSeasonKind },
      children: [{ id: 'ex', kind: 'series.episode', title: '第一话', episodeNumber: 1 }],
    }
    const fifth = await mountDetail(
      async (path: string) => {
        if (path === '/items/sea-x') return { item: seasonWithCustomLabel }
        return {}
      },
      '/item/sea-x',
    )
    expect(fifth.wrapper.find('.detail__ep-head .section-title').text()).toContain('话')
    expect(fifth.wrapper.find('.detail__play').text()).toContain('从第 1 话开始')
    expect(fifth.wrapper.find('.ep-card').text()).toContain('第 1 话')
  })

  it('shows error state, default missing message, retry and route change reload', async () => {
    let fail = true
    const apiImpl = async (path: string) => {
      if (path === '/items/it1') {
        if (fail) {
          fail = false
          throw new Error('未找到')
        }
        return { item: movieItem }
      }
      if (path === '/items/it1/similar') return { items: [] }
      if (path === '/items/it2') {
        return { item: { id: 'it2', kind: 'movie', title: '第二部', overview: '' } }
      }
      if (path === '/items/it2/similar') throw new Error('相似失败')
      return {}
    }
    const { wrapper, router, push } = await mountDetail(apiImpl)
    expect(wrapper.find('.detail__error h2').text()).toBe('没有找到这部作品')
    expect(wrapper.find('.detail__error').text()).toContain('未找到')
    await wrapper.find('.detail__error .btn-primary').trigger('click')
    await flushPromises()
    expect(wrapper.find('.detail__title').text()).toBe('电影标题')

    // route param change reloads and similar errors are swallowed
    push.mockRestore()
    await router.push('/item/it2')
    await flushPromises()
    expect(wrapper.find('.detail__title').text()).toBe('第二部')
    expect(wrapper.find('.detail__play').exists()).toBe(false)
    expect(wrapper.find('.row-section').exists()).toBe(false)

    // null item yields an error state (and keeps retry/back actions available)
    pinia = freshPinia()
    const nullCase = await mountDetail(
      async (path: string) => {
        if (path === '/items/it1') return { item: null }
        return {}
      },
      '/item/it1',
    )
    expect(nullCase.wrapper.find('.detail__error h2').text()).toBe('没有找到这部作品')
    expect(nullCase.wrapper.find('.detail__error p').text()).toBe('它可能已经从媒体库中移除。')
  })

  it('toggles subscriptions for series roots and handles busy/failure/load-error states', async () => {
    const subscriptionKind = makeKind({
      kind: 'series',
      label: '剧集',
      icon: 'tv',
      episodeLabel: '集',
      structure: 'series',
    })
    const seriesRoot: Item = {
      id: 'sub-series',
      kind: 'series',
      title: '追更剧集',
      overview: '',
      children: [],
      library: { id: 'lib-s', name: '剧集库', kind: 'series', kindInfo: subscriptionKind },
    }
    let subscribed = false
    let resolvePost!: (v: any) => void
    let deferPost = false
    const calls: Array<[string, any]> = []
    const apiImpl = async (path: string, options?: any) => {
      calls.push([path, options])
      if (path === '/items/sub-series' || path === '/items/sub-series-2') {
        return { item: { ...seriesRoot, id: path.split('/')[2] } }
      }
      if (path.endsWith('/similar')) return { items: [] }
      if (path === '/me/subscriptions/sub-series' && !options?.method) return { subscribed }
      if (path === '/me/subscriptions/sub-series-2' && !options?.method) return { subscribed: true }
      if (path === '/me/subscriptions' && options?.method === 'POST') {
        if (deferPost) return new Promise((r) => (resolvePost = r))
        subscribed = true
        return {}
      }
      if (path === '/me/subscriptions/sub-series' && options?.method === 'DELETE') {
        subscribed = false
        return {}
      }
      return {}
    }
    const { wrapper } = await mountDetail(apiImpl, '/item/sub-series')
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    expect(mockedApi).toHaveBeenCalledWith('/me/subscriptions/sub-series')
    expect(wrapper.find('[aria-label="追更"]').exists()).toBe(true)
    expect(wrapper.find('[aria-label="取消追更"]').exists()).toBe(false)

    // Busy subscription request disables the button and ignores duplicate clicks.
    deferPost = true
    await wrapper.find('[aria-label="追更"]').trigger('click')
    await nextTick()
    const busyBtn = wrapper.find('[aria-label="追更"]')
    expect(busyBtn.attributes('disabled')).toBeDefined()
    await busyBtn.trigger('click')
    expect(calls.filter(([p, o]) => p === '/me/subscriptions' && o?.method === 'POST')).toHaveLength(1)
    resolvePost({})
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('已追更，新剧集入库时会通知你', 'success', 2200)
    expect(wrapper.find('[aria-label="取消追更"]').classes()).toContain('is-active')
    deferPost = false

    // Unsubscribe
    await wrapper.find('[aria-label="取消追更"]').trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/me/subscriptions/sub-series', { method: 'DELETE' })
    expect(toastSpy).toHaveBeenCalledWith('已取消追更', 'info', 1600)
    expect(wrapper.find('[aria-label="追更"]').exists()).toBe(true)

    // Subscribe failure keeps unsubscribed state.
    mockedApi.mockRejectedValueOnce(new Error('订阅失败'))
    await wrapper.find('[aria-label="追更"]').trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('订阅失败', 'error')
    expect(wrapper.find('[aria-label="追更"]').exists()).toBe(true)

    // Already subscribed on load renders the cancel state.
    pinia = freshPinia()
    const already = await mountDetail(apiImpl, '/item/sub-series-2')
    expect(already.wrapper.find('[aria-label="取消追更"]').exists()).toBe(true)
    expect(already.wrapper.find('[aria-label="取消追更"]').classes()).toContain('is-active')

    // Load failure silently falls back to unsubscribed.
    pinia = freshPinia()
    const loadFail = await mountDetail(async (path: string) => {
      if (path === '/items/sub-series') return { item: seriesRoot }
      if (path === '/me/subscriptions/sub-series') throw new Error('订阅加载失败')
      return { items: [] }
    }, '/item/sub-series')
    expect(loadFail.wrapper.find('[aria-label="追更"]').exists()).toBe(true)

    // Non-root series items (episodes/seasons) do not show subscription controls.
    pinia = freshPinia()
    mockedApi.mockClear()
    const episodeItem: Item = { ...seriesRoot, id: 'ep1', kind: 'series.episode', title: '第一集' }
    const nonRoot = await mountDetail(async (path: string) => {
      if (path === '/items/ep1') return { item: episodeItem }
      return { items: [] }
    }, '/item/ep1')
    expect(nonRoot.wrapper.find('[aria-label="追更"]').exists()).toBe(false)
    expect(mockedApi.mock.calls.some(([p]) => String(p).startsWith('/me/subscriptions'))).toBe(false)
  })

  it('opens the share poster modal with an encoded token and download link, and closes it', async () => {
    localStorage.setItem('solune.access', 'abc+def')
    const { wrapper } = await mountDetail(movieApi(), '/item/it1')
    const openBtn = wrapper.find('[aria-label="分享海报"]')
    expect(openBtn.exists()).toBe(true)
    expect(wrapper.find('.poster-modal').exists()).toBe(false)

    await openBtn.trigger('click')
    const modal = wrapper.find('.poster-modal')
    expect(modal.exists()).toBe(true)
    expect(modal.attributes('role')).toBe('dialog')
    expect(modal.text()).toContain('分享海报')
    const expectedUrl = '/api/v1/items/it1/share-poster?token=abc%2Bdef'
    expect(wrapper.find('.poster-preview img').attributes('src')).toBe(expectedUrl)
    expect(wrapper.find('.poster-preview img').attributes('alt')).toBe('电影标题 分享海报')
    const download = wrapper.find('.poster-actions a')
    expect(download.attributes('href')).toBe(expectedUrl)
    expect(download.attributes('download')).toBe('solune-电影标题-poster.jpg')
    expect(download.text()).toContain('下载海报')
    // template and accent switches update the preview/download URL
    const templates = wrapper.findAll('.poster-template')
    expect(templates).toHaveLength(4)
    await templates[1].trigger('click')
    const cinemaUrl = '/api/v1/items/it1/share-poster?token=abc%2Bdef&template=cinema'
    expect(wrapper.find('.poster-preview img').attributes('src')).toBe(cinemaUrl)
    await wrapper.find('[aria-label="强调色 #5B8CFF"]').trigger('click')
    const accentUrl = `${cinemaUrl}&accent=%235B8CFF`
    expect(wrapper.find('.poster-preview img').attributes('src')).toBe(accentUrl)
    expect(wrapper.find('.poster-actions a').attributes('href')).toBe(accentUrl)
    await wrapper.find('.poster-accent').trigger('click')
    expect(wrapper.find('.poster-preview img').attributes('src')).toBe(cinemaUrl)

    // Inner modal click does not dismiss (mask self only)
    await wrapper.find('.poster-modal').trigger('mousedown')
    expect(wrapper.find('.poster-modal').exists()).toBe(true)

    // Close via header X, footer close button, and mask.
    await wrapper.find('.poster-modal .modal-card__close').trigger('click')
    expect(wrapper.find('.poster-modal').exists()).toBe(false)

    await openBtn.trigger('click')
    await wrapper.find('.poster-actions .btn-ghost').trigger('click')
    expect(wrapper.find('.poster-modal').exists()).toBe(false)

    await openBtn.trigger('click')
    await wrapper.find('.modal-mask').trigger('mousedown')
    expect(wrapper.find('.poster-modal').exists()).toBe(false)
  })

  it('closes collection and poster modals with Escape', async () => {
    const { wrapper } = await mountDetail(async (path: string) => {
      if (path === '/items/it1') return { item: movieItem }
      if (path === '/items/it1/similar') return { items: [] }
      if (path === '/me/collections') return { items: [] }
      return {}
    })
    await wrapper.find('.detail__fav[aria-label="加入片单"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('.modal-card').exists()).toBe(true)
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }))
    expect(wrapper.find('.modal-card').exists()).toBe(true)
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await flushPromises()
    expect(wrapper.find('.modal-card').exists()).toBe(false)

    await wrapper.find('[aria-label="分享海报"]').trigger('click')
    expect(wrapper.find('.poster-modal').exists()).toBe(true)
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await flushPromises()
    expect(wrapper.find('.poster-modal').exists()).toBe(false)
    wrapper.unmount()
  })

  it('refreshes the collections list when creating a collection succeeds but adding the item fails', async () => {
    let created = false
    let patchList: any[] = []
    const apiImpl = async (path: string, options?: any) => {
      if (path === '/items/it1') return { item: movieItem }
      if (path === '/items/it1/similar') return { items: [] }
      if (path === '/me/collections' && !options?.method) {
        return {
          items: created
            ? [{ id: 'c9', name: '半成品片单', description: '', isPublic: false, itemCount: 0, items: [], contains: false }]
            : patchList,
        }
      }
      if (path === '/me/collections' && options?.method === 'POST') {
        created = true
        return { collection: { id: 'c9', name: options.body.name } }
      }
      if (path === '/me/collections/c9/items' && options?.method === 'POST') throw new Error('加入条目失败')
      return {}
    }
    const { wrapper } = await mountDetail(apiImpl)
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    await wrapper.find('.detail__fav[aria-label="加入片单"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('.modal-card__empty').exists()).toBe(true)
    await wrapper.find('.collection-create input').setValue('半成品片单')
    await wrapper.find('.collection-create').trigger('submit')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('加入条目失败', 'error')
    expect(toastSpy).not.toHaveBeenCalledWith('已创建片单「半成品片单」并加入', 'success')
    expect((wrapper.find('.collection-create input').element as HTMLInputElement).value).toBe('')
    expect(wrapper.find('.collection-option').text()).toContain('半成品片单')
  })

  it('downloads the share poster through fetch and the native save helper', async () => {
    const originalFetch = globalThis.fetch
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      blob: () => Promise.resolve(new Blob(['poster-bytes'], { type: 'image/jpeg' })),
    })
    globalThis.fetch = fetchMock as any
    mockedSaveBlob.mockReset().mockResolvedValue('native')
    try {
      const { wrapper } = await mountDetail(movieApi(), '/item/it1')
      await wrapper.find('[aria-label="分享海报"]').trigger('click')
      const ui = useUiStore(pinia)
      const toastSpy = vi.spyOn(ui, 'toast')
      await wrapper.find('.poster-actions a').trigger('click')
      await flushPromises()
      expect(fetchMock).toHaveBeenCalledWith('/api/v1/items/it1/share-poster?token=', { credentials: 'include' })
      expect(mockedSaveBlob).toHaveBeenCalledTimes(1)
      const [name, mime, blob] = mockedSaveBlob.mock.calls[0]
      expect(name).toBe('solune-电影标题-poster.jpg')
      expect(mime).toBe('image/jpeg')
      expect((blob as Blob).size).toBe('poster-bytes'.length)
      expect((blob as Blob).type).toBe('image/jpeg')
      expect(toastSpy).toHaveBeenCalledWith('已打开保存窗口', 'success', 1800)

      fetchMock.mockResolvedValueOnce({ ok: false, status: 500 })
      await wrapper.find('.poster-actions a').trigger('click')
      await flushPromises()
      expect(toastSpy).toHaveBeenCalledWith('下载海报失败', 'error')
    } finally {
      globalThis.fetch = originalFetch
    }
  })

  it('reports cancelled native poster saves without treating them as failures', async () => {
    const originalFetch = globalThis.fetch
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      blob: () => Promise.resolve(new Blob(['poster-bytes'], { type: 'image/jpeg' })),
    })
    globalThis.fetch = fetchMock as any
    mockedSaveBlob.mockReset().mockResolvedValue('cancelled')
    try {
      const { wrapper } = await mountDetail(movieApi(), '/item/it1')
      await wrapper.find('[aria-label="分享海报"]').trigger('click')
      const ui = useUiStore(pinia)
      const toastSpy = vi.spyOn(ui, 'toast')
      await wrapper.find('.poster-actions a').trigger('click')
      await flushPromises()
      expect(mockedSaveBlob).toHaveBeenCalledTimes(1)
      expect(toastSpy).toHaveBeenCalledWith('已取消保存', 'info', 1800)
    } finally {
      globalThis.fetch = originalFetch
    }
  })

  it('ignores stale subscription lookups after navigating to another series', async () => {
    let resolveFirst!: (v: any) => void
    const seriesKind = makeKind({
      kind: 'series',
      label: '剧集',
      icon: 'tv',
      structure: 'series',
      episodeLabel: '集',
      nav: true,
    } as any)
    const seriesA: Item = {
      id: 'sa',
      kind: 'series',
      title: '剧集A',
      playable: false,
      libraryId: 'lib-s',
      library: { id: 'lib-s', name: '剧集库', kind: 'series', kindInfo: seriesKind },
    }
    const seriesB: Item = { ...seriesA, id: 'sb', title: '剧集B' }
    const apiImpl = async (path: string) => {
      if (path === '/items/sa') return { item: seriesA }
      if (path === '/items/sb') return { item: seriesB }
      if (path === '/me/subscriptions/sa') return new Promise((r) => (resolveFirst = r))
      if (path === '/me/subscriptions/sb') return { subscribed: false }
      return { items: [] }
    }
    const { wrapper, router, push } = await mountDetail(apiImpl, '/item/sa')
    expect(wrapper.find('[aria-label="追更"]').exists()).toBe(true)
    push.mockRestore()
    await router.push('/item/sb')
    await flushPromises()
    expect(wrapper.find('.detail__title').text()).toBe('剧集B')
    resolveFirst({ subscribed: true })
    await flushPromises()
    expect(wrapper.find('[aria-label="追更"]').exists()).toBe(true)
    expect(wrapper.find('[aria-label="取消追更"]').exists()).toBe(false)
  })

  it('ignores an initial subscription lookup that resolves after a newer toggle', async () => {
    let resolveLookup!: (v: any) => void
    const seriesKind = makeKind({
      kind: 'series',
      label: '剧集',
      icon: 'tv',
      structure: 'series',
      episodeLabel: '集',
      nav: true,
    } as any)
    const series: Item = {
      id: 'race-series',
      kind: 'series',
      title: '追更竞态',
      playable: false,
      libraryId: 'lib-s',
      library: { id: 'lib-s', name: '剧集库', kind: 'series', kindInfo: seriesKind },
    }
    const apiImpl = async (path: string, options?: any) => {
      if (path === '/items/race-series' && !options?.method) return { item: series }
      if (path === '/items/race-series/similar') return { items: [] }
      if (path === '/me/subscriptions/race-series' && !options?.method) {
        return new Promise((r) => (resolveLookup = r))
      }
      if (path === '/me/subscriptions' && options?.method === 'POST') return {}
      return {}
    }
    const { wrapper } = await mountDetail(apiImpl, '/item/race-series')
    await wrapper.find('[aria-label="追更"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[aria-label="取消追更"]').exists()).toBe(true)
    expect(wrapper.find('[aria-label="取消追更"]').classes()).toContain('is-active')
    resolveLookup({ subscribed: false })
    await flushPromises()
    expect(wrapper.find('[aria-label="取消追更"]').exists()).toBe(true)
    expect(wrapper.find('[aria-label="追更"]').exists()).toBe(false)
  })
})
