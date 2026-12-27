import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import SearchView from '@/views/SearchView.vue'
import { api } from '@/lib/api'
import type { Item } from '@/lib/types'
import { freshPinia, makeTestRouter } from '../helpers'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn() }
})

const mockedApi = vi.mocked(api)
let pinia: ReturnType<typeof freshPinia>

const mixedItems: Item[] = [
  { id: 'm1', kind: 'movie', title: '电影一' },
  { id: 'm2', kind: 'movie.episode', title: '电影二' },
  { id: 'mu1', kind: 'music.track', title: '歌曲一' },
  { id: 'sv1', kind: 'short_video', title: '短视频一' },
  { id: 'p1', kind: 'photo.image', title: '照片一' },
  { id: 'c1', kind: 'custom', title: '自定义一' },
]

beforeEach(() => {
  pinia = freshPinia()
  mockedApi.mockReset()
})

async function mountView(path: string, apiImpl?: (path: string, options?: any) => Promise<any>) {
  const router = await makeTestRouter(path)
  if (apiImpl) mockedApi.mockImplementation(apiImpl)
  const wrapper = mount(SearchView, { global: { plugins: [pinia, router] } })
  await flushPromises()
  return { wrapper, router }
}

describe('SearchView', () => {
  it('shows suggestions when there is no query and submits via chips, input and form', async () => {
    mockedApi.mockResolvedValueOnce({ items: mixedItems })
    const { wrapper, router } = await mountView('/search')
    expect(wrapper.find('.search-head__title').text()).toContain('搜索拾光里的每一束光')
    expect(wrapper.findAll('.search-suggest .chip')).toHaveLength(6)
    expect(wrapper.find('.search-suggest__tips').text()).toContain('拼音首字母')
    expect(mockedApi).not.toHaveBeenCalled()

    // empty submit does nothing
    await wrapper.find('.search-box').trigger('submit')
    expect(router.currentRoute.value.query.q).toBeUndefined()

    // suggestion chip
    await wrapper.findAll('.search-suggest .chip')[0].trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.q).toBe('让子弹飞')
    expect(mockedApi).toHaveBeenCalledWith('/search', { query: { q: '让子弹飞', limit: 80 } })
    expect(wrapper.findAll('.search-grid .pcard')).toHaveLength(6)

    // input form submit with a new query
    mockedApi.mockResolvedValueOnce({ items: [mixedItems[0]] })
    await wrapper.find('input[type="search"]').setValue('  新关键词  ')
    await wrapper.find('form.search-box').trigger('submit')
    await flushPromises()
    expect(router.currentRoute.value.query.q).toBe('新关键词')
    expect(mockedApi).toHaveBeenLastCalledWith('/search', { query: { q: '新关键词', limit: 80 } })

    // whitespace-only input submit ignored
    await wrapper.find('input[type="search"]').setValue('   ')
    await wrapper.find('form.search-box').trigger('submit')
    await flushPromises()
    expect(router.currentRoute.value.query.q).toBe('新关键词')
  })

  it('loads more results using offset and appends unique items', async () => {
    const firstPage: Item[] = [mixedItems[0], mixedItems[2]]
    const { wrapper } = await mountView('/search?q=more', async (path, options) => {
      if (path === '/search' && options?.query?.offset === undefined) {
        return { items: firstPage, total: 3 }
      }
      if (path === '/search') {
        expect(options.query).toEqual({ q: 'more', limit: 40, offset: 2 })
        return { items: [mixedItems[0], mixedItems[3]], total: 3 }
      }
      return {}
    })
    expect(wrapper.findAll('.pcard')).toHaveLength(2)
    expect(wrapper.find('.search-more button').text()).toContain('2 / 3')
    await wrapper.find('.search-more button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.pcard')).toHaveLength(3)
    expect(wrapper.find('.search-more').exists()).toBe(false)
  })

  it('honours backend hasMore even when total equals the loaded count', async () => {
    const { wrapper } = await mountView('/search?q=more', async (path, options) => {
      if (path === '/search' && options?.query?.offset === undefined) {
        return { items: [mixedItems[0]], total: 1, hasMore: true }
      }
      if (path === '/search') {
        return { items: [mixedItems[1]], total: 2, hasMore: false }
      }
      return {}
    })
    expect(wrapper.find('.search-more').exists()).toBe(true)
    await wrapper.find('.search-more button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.pcard')).toHaveLength(2)
    expect(wrapper.find('.search-more').exists()).toBe(false)
  })

  it('ignores a stale load-more response after the query changes', async () => {
    let resolveMore!: (v: any) => void
    let searchCalls = 0
    const { wrapper, router } = await mountView('/search?q=first', async (path, options) => {
      if (path === '/search') {
        searchCalls += 1
        if (options?.query?.offset === undefined && searchCalls === 1) {
          return { items: [mixedItems[0]], total: 3 }
        }
        if (options?.query?.offset !== undefined) {
          return new Promise((r) => (resolveMore = r))
        }
        return { items: [mixedItems[1]], total: 1 }
      }
      return {}
    })
    await wrapper.find('.search-more button').trigger('click')
    expect(wrapper.find('.search-more button').text()).toContain('加载中')
    await router.push({ path: '/search', query: { q: 'second' } })
    await flushPromises()
    expect(wrapper.find('.search-grid .pcard').text()).toContain('电影二')
    resolveMore({ items: [mixedItems[2]], total: 3 })
    await flushPromises()
    expect(wrapper.find('.search-grid .pcard').text()).not.toContain('歌曲一')
    expect(wrapper.findAll('.search-grid .pcard')).toHaveLength(1)
  })

  it('keeps a newer load-more pending state when an older superseded page settles', async () => {
    let resolveOldMore: ((value: any) => void) | null = null
    let resolveNewMore: ((value: any) => void) | null = null
    const { wrapper, router } = await mountView('/search?q=first', async (path, options) => {
      if (path !== '/search') return {}
      const q = options?.query?.q
      const offset = options?.query?.offset
      if (q === 'first' && offset === undefined) {
        return { items: [mixedItems[0]], total: 5, hasMore: true }
      }
      if (q === 'first' && offset === 1) {
        return new Promise((resolve) => {
          resolveOldMore = resolve
        })
      }
      if (q === 'second' && offset === undefined) {
        return { items: [mixedItems[1]], total: 5, hasMore: true }
      }
      if (q === 'second' && offset === 1) {
        return new Promise((resolve) => {
          resolveNewMore = resolve
        })
      }
      return {}
    })
    await wrapper.find('.search-more button').trigger('click')
    expect(wrapper.find('.search-more button').text()).toContain('加载中')

    await router.push({ path: '/search', query: { q: 'second' } })
    await flushPromises()
    expect(wrapper.findAll('.pcard')).toHaveLength(1)
    expect(wrapper.find('.search-more button').text()).toContain('加载更多')

    await wrapper.find('.search-more button').trigger('click')
    expect(wrapper.find('.search-more button').text()).toContain('加载中')
    expect(resolveOldMore).not.toBeNull()
    expect(resolveNewMore).not.toBeNull()

    resolveOldMore!({ items: [mixedItems[2]], total: 5, hasMore: true })
    await flushPromises()
    // The older response is ignored and its finally block must not clear the newer loading flag.
    expect(wrapper.find('.search-more button').text()).toContain('加载中')
    expect(wrapper.findAll('.pcard')).toHaveLength(1)

    resolveNewMore!({ items: [mixedItems[3]], total: 5, hasMore: false })
    await flushPromises()
    expect(wrapper.findAll('.pcard')).toHaveLength(2)
    expect(wrapper.find('.search-grid').text()).not.toContain('歌曲一')
    expect(wrapper.find('.search-grid').text()).toContain('短视频一')
    expect(wrapper.find('.search-more').exists()).toBe(false)
  })

  it('resets the selected kind filter when AI mode changes the result set', async () => {
    mockedApi.mockResolvedValueOnce({ items: mixedItems })
    const { wrapper } = await mountView('/search?q=mix')
    await wrapper.findAll('.search-filters .chip')[2].trigger('click')
    expect(wrapper.findAll('.pcard')).toHaveLength(1)
    mockedApi.mockResolvedValueOnce({ items: [mixedItems[0]], total: 1, interpretation: { provider: 'local', explanation: 'ok', keywords: [] } })
    await wrapper.find('.ai-chip').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.pcard')).toHaveLength(1)
    expect(wrapper.find('.ai-chip').classes()).toContain('is-active')
  })

  it('shows skeleton while loading and renders results with filters and aspect variants', async () => {
    let resolveSearch!: (v: any) => void
    mockedApi.mockImplementationOnce(() => new Promise((r) => (resolveSearch = r)))
    const { wrapper } = await mountView('/search?q=mix')
    expect(wrapper.find('.search-head__title').text()).toContain('“mix” 的搜索结果')
    expect((wrapper.find('.search-box button').element as HTMLButtonElement).disabled).toBe(true)
    expect(wrapper.findAll('.search-skeleton')).toHaveLength(10)
    resolveSearch({ items: mixedItems })
    await flushPromises()
    expect((wrapper.find('.search-box button').element as HTMLButtonElement).disabled).toBe(false)
    expect(wrapper.find('.search-count').text()).toContain('6')
    const filterChips = wrapper.findAll('.search-filters .chip')
    expect(filterChips.map((c) => c.text())).toEqual(['全部', '电影', '音乐', '短视频', '图片', 'custom'])
    expect(filterChips[0].classes()).toContain('is-active')
    expect(filterChips[1].classes()).not.toContain('is-active')

    const cards = wrapper.findAll('.search-grid .pcard')
    expect(cards).toHaveLength(6)
    expect(cards[0].classes()).toContain('pcard--poster')
    expect(cards[2].classes()).toContain('pcard--square')
    expect(cards[3].classes()).toContain('pcard--tall')
    expect(cards[4].classes()).toContain('pcard--video')
    expect(cards[5].classes()).toContain('pcard--poster')

    // filter by music (topKind strips .track)
    await filterChips[2].trigger('click')
    expect(wrapper.findAll('.search-grid .pcard')).toHaveLength(1)
    expect(wrapper.find('.search-count').text()).toContain('1')
    expect(wrapper.findAll('.search-filters .chip')[2].classes()).toContain('is-active')

    await wrapper.findAll('.search-filters .chip')[1].trigger('click')
    expect(wrapper.findAll('.search-grid .pcard')).toHaveLength(2)

    // all filter
    await wrapper.findAll('.search-filters .chip')[0].trigger('click')
    expect(wrapper.findAll('.search-grid .pcard')).toHaveLength(6)
  })

  it('renders filters with a single result kind', async () => {
    mockedApi.mockResolvedValueOnce({ items: [mixedItems[0]] })
    const { wrapper } = await mountView('/search?q=only')
    expect(wrapper.findAll('.search-filters .chip').map((c) => c.text())).toEqual(['全部', '电影'])
    expect(wrapper.findAll('.pcard')).toHaveLength(1)
  })

  it('shows empty results state and runs example search', async () => {
    mockedApi.mockResolvedValueOnce({ items: [] })
    const { wrapper, router } = await mountView('/search?q=nothing')
    expect(wrapper.find('.search-empty h3').text()).toContain('没有找到与“nothing”相关的作品')
    expect(wrapper.find('.search-filters').exists()).toBe(false)
    await wrapper.find('.search-empty .btn-ghost').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.q).toBe('让子弹飞')
    expect(mockedApi).toHaveBeenLastCalledWith('/search', { query: { q: '让子弹飞', limit: 80 } })
  })

  it('handles errors with retry and missing items arrays', async () => {
    let fail = true
    mockedApi.mockImplementation(async () => {
      if (fail) {
        fail = false
        throw new Error('搜索失败')
      }
      return { items: [mixedItems[0]] }
    })
    const { wrapper } = await mountView('/search?q=retry')
    expect(wrapper.find('.search-empty h3').text()).toBe('搜索出错了')
    expect(wrapper.text()).toContain('搜索失败')
    await wrapper.find('.search-empty button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.pcard')).toHaveLength(1)

    // missing items field yields empty results
    mockedApi.mockResolvedValueOnce({})
    const empty = await mountView('/search?q=empty')
    expect(empty.wrapper.find('.search-empty h3').text()).toContain('没有找到')
  })

  it('resets kind filter and input when the route query changes', async () => {
    mockedApi.mockResolvedValueOnce({ items: mixedItems })
    const { wrapper, router } = await mountView('/search?q=mix')
    await wrapper.findAll('.search-filters .chip')[2].trigger('click')
    expect(wrapper.findAll('.pcard')).toHaveLength(1)

    mockedApi.mockResolvedValueOnce({ items: [mixedItems[0]] })
    await router.push({ path: '/search', query: { q: 'new' } })
    await flushPromises()
    expect((wrapper.find('input[type="search"]').element as HTMLInputElement).value).toBe('new')
    expect(wrapper.findAll('.search-filters .chip')[0].classes()).toContain('is-active')

    // clearing query returns to suggestions and clears items
    await router.push('/search')
    await flushPromises()
    expect(wrapper.find('.search-suggest').exists()).toBe(true)
    expect(wrapper.find('.search-grid').exists()).toBe(false)
  })
})
