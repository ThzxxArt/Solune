import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import BrowseView from '@/views/BrowseView.vue'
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

const movieKind: KindInfo = {
  kind: 'movie',
  libraryKind: 'movie',
  label: '电影',
  labelEn: 'Movies',
  icon: 'film',
  structure: 'single',
  extensions: [],
  accent: '#f00',
  description: '电影库描述',
}

const movies: Item[] = [
  { id: 'm1', kind: 'movie', title: '电影一', poster: 'p1' },
  { id: 'm2', kind: 'movie', title: '电影二' },
]

function makeLibrary(overrides: Partial<Library> = {}): Library {
  return {
    id: 'lib1',
    name: '我的电影',
    kind: 'movie',
    kindInfo: movieKind,
    itemCount: 5,
    filters: { genres: ['动作', '喜剧'], yearMin: 2018, yearMax: 2022 },
    ...overrides,
  }
}

beforeEach(() => {
  pinia = freshPinia()
  mockedApi.mockReset()
})

interface ApiOverrides {
  meta?: () => any
  items?: (options: any) => any
}

function defaultApi(lib: Library = makeLibrary(), overrides: ApiOverrides = {}) {
  return async (path: string, options?: any) => {
    if (path === '/libraries/lib1') return overrides.meta ? overrides.meta() : { library: lib }
    if (path === '/libraries/lib1/items') {
      return overrides.items ? overrides.items(options) : { items: movies, total: 2 }
    }
    return {}
  }
}

async function mountView(path = '/browse/lib1', apiImpl = defaultApi(), kinds?: KindInfo[]) {
  const router = await makeTestRouter(path)
  mockedApi.mockImplementation(apiImpl)
  if (kinds) useLibraryStore(pinia).kinds = kinds
  const wrapper = mount(BrowseView, { global: { plugins: [pinia, router] } })
  return { wrapper, router }
}

describe('BrowseView', () => {
  it('shows loading skeleton then renders library header, cards and grid variants', async () => {
    let resolve!: (v: any) => void
    let resolveMeta!: (v: any) => void
    const router = await makeTestRouter('/browse/lib1')
    mockedApi.mockImplementation((path: string) => {
      if (path === '/libraries/lib1') return new Promise((r) => (resolveMeta = r))
      if (path === '/libraries/lib1/items') return new Promise((r) => (resolve = r))
      return Promise.resolve({})
    })
    const wrapper = mount(BrowseView, { global: { plugins: [pinia, router] } })
    expect(wrapper.findAll('.browse__skeleton')).toHaveLength(12)
    resolveMeta({ library: makeLibrary() })
    await flushPromises()
    resolve({ items: movies, total: 2 })
    await flushPromises()

    expect(wrapper.find('.browse__title').text()).toBe('我的电影')
    expect(wrapper.find('.browse__eyebrow').text()).toContain('Movies')
    expect(wrapper.find('.browse__desc').text()).toContain('电影库描述')
    expect(wrapper.find('.browse__desc').text()).toContain('共 5 部作品')
    expect(wrapper.findAll('.grid .pcard')).toHaveLength(2)
    expect(wrapper.find('.grid').classes()).toContain('grid--poster')
    expect(wrapper.find('.pcard').classes()).toContain('pcard--poster')
    expect(wrapper.find('.pcard img').attributes('loading')).toBe('eager')
    expect(wrapper.find('.browse__count').text()).toBe('已显示 2 / 2 部')
    expect(wrapper.find('.browse__foot button').exists()).toBe(false)
  })

  it.each([
    ['music', 'square', 'square'],
    ['photo', 'video', 'video'],
    ['short_video', 'tall', 'tall'],
  ] as const)('uses %s layout', async (kind, aspect, gridClass) => {
    const lib = makeLibrary({
      kind,
      kindInfo: { ...movieKind, kind, label: '类型' + kind, labelEn: '' },
      filters: { genres: [] },
    })
    const item: Item =
      kind === 'photo'
        ? { id: 'i1', kind, title: '相册', extra: { photoCount: 4 } }
        : { id: 'i1', kind, title: '作品' }
    const { wrapper } = await mountView('/browse/lib1', defaultApi(lib, { items: () => ({ items: [item], total: 1 }) }))
    await flushPromises()
    expect(wrapper.find('.grid').classes()).toContain(`grid--${gridClass}`)
    const card = wrapper.find('.pcard')
    expect(card.classes()).toContain(`pcard--${aspect}`)
    if (kind === 'photo') {
      expect(card.find('.pcard__corner').text()).toBe('4 张')
    }
    expect(wrapper.find('.browse__eyebrow').text()).not.toContain('·')
  })

  it('falls back to library store kind info and empty description', async () => {
    const lib = makeLibrary({ kindInfo: null, name: '', description: '' })
    const kind = { ...movieKind }
    const { wrapper } = await mountView('/browse/lib1', defaultApi(lib), [kind])
    await flushPromises()
    expect(wrapper.find('.browse__title').text()).toBe('电影')
    expect(wrapper.find('.browse__desc').text()).toContain('电影库描述')
    expect(wrapper.find('.browse__eyebrow').text()).toContain('Movies')
  })

  it('renders basic fallbacks when no kind info or library name exists', async () => {
    const lib = makeLibrary({ kindInfo: null, kind: 'unknown', name: '', itemCount: 0, filters: undefined })
    const { wrapper } = await mountView('/browse/lib1', async (path: string) => {
      if (path === '/libraries/lib1') return { library: lib }
      if (path === '/libraries/lib1/items') return { items: [], total: 0 }
      return {}
    })
    await flushPromises()
    expect(wrapper.find('.browse__title').text()).toBe('媒体库')
    expect(wrapper.find('.browse__desc').text()).toContain('正在加载…')
    expect(wrapper.find('.browse__desc').text()).toContain('共 0 部作品')
    expect(wrapper.findAll('.toolbar__chips .chip')).toHaveLength(1)
    // no filters, empty default state without clear-filter button
    expect(wrapper.find('.browse__empty h3').text()).toBe('这里还没有作品')
    expect(wrapper.find('.browse__empty .btn').exists()).toBe(false)
  })

  it('handles genre, sort and year filters with API queries and clear filters', async () => {
    const calls: Array<{ path: string; options: any }> = []
    const lib = makeLibrary({
      filters: { genres: ['动作', '喜剧'], yearMin: 2020, yearMax: 2022 },
    })
    const apiImpl = defaultApi(lib, {
      items: (options) => {
        calls.push({ path: '/libraries/lib1/items', options })
        if (options.query.genre || options.query.year_from) return { items: [], total: 0 }
        return { items: movies, total: 2 }
      },
    })
    const { wrapper } = await mountView('/browse/lib1', apiImpl)
    await flushPromises()

    const chips = wrapper.findAll('.toolbar__chips .chip')
    expect(chips.map((c) => c.text())).toEqual(['全部类型', '动作', '喜剧'])
    expect(chips[0].classes()).toContain('is-active')

    // year options 2022..2020
    const yearSelect = wrapper.find('select[aria-label="年份"]')
    expect(yearSelect.findAll('option').map((o) => o.text())).toEqual(['全部年份', '2022 年', '2021 年', '2020 年'])
    const sortSelect = wrapper.find('select[aria-label="排序方式"]')
    await sortSelect.setValue('rating')
    await flushPromises()
    expect(calls.at(-1)!.options.query.sort).toBe('rating')

    await chips[1].trigger('click')
    await flushPromises()
    expect(calls.at(-1)!.options.query.genre).toBe('动作')
    expect(wrapper.findAll('.toolbar__chips .chip')[1].classes()).toContain('is-active')

    await yearSelect.setValue('2021')
    await flushPromises()
    expect(calls.at(-1)!.options.query.year_from).toBe('2021')
    expect(calls.at(-1)!.options.query.year_to).toBe('2021')
    // filtered empty state offers clear filters
    expect(wrapper.find('.browse__empty h3').text()).toBe('这里还没有作品')
    expect(wrapper.find('.browse__empty p').text()).toContain('换个筛选条件')
    expect(wrapper.find('.browse__empty .btn').text()).toBe('清除筛选')

    // toggle active genre off
    const filteredChips = wrapper.findAll('.toolbar__chips .chip')
    await filteredChips[1].trigger('click')
    await flushPromises()
    expect(calls.at(-1)!.options.query.genre).toBeUndefined()

    // set filters again and clear via button
    await wrapper.findAll('.toolbar__chips .chip')[2].trigger('click')
    await wrapper.find('select[aria-label="年份"]').setValue('2022')
    await flushPromises()
    await wrapper.find('.browse__empty .btn').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.toolbar__chips .chip')[0].classes()).toContain('is-active')
    expect((wrapper.find('select[aria-label="排序方式"]').element as HTMLSelectElement).value).toBe('recent')

    // 全部类型 chip resets genre
    await wrapper.findAll('.toolbar__chips .chip')[1].trigger('click')
    await flushPromises()
    await wrapper.findAll('.toolbar__chips .chip')[0].trigger('click')
    await flushPromises()
    expect(calls.at(-1)!.options.query.genre).toBeUndefined()
  })

  it('computes year options for min-only and max-only library filters', async () => {
    const libMin = makeLibrary({ filters: { genres: [], yearMin: 2020 } })
    const minCase = await mountView('/browse/lib1', defaultApi(libMin))
    await flushPromises()
    const minYears = minCase.wrapper.findAll('select[aria-label="年份"] option')
    expect(minYears[0].text()).toBe('全部年份')
    expect(minYears[1].text()).toBe(`${new Date().getFullYear()} 年`)
    expect(minYears.length).toBeGreaterThan(2)

    pinia = freshPinia()
    const libMax = makeLibrary({ filters: { genres: [], yearMax: 2021 } })
    const maxCase = await mountView('/browse/lib1', defaultApi(libMax))
    await flushPromises()
    const maxYears = maxCase.wrapper.findAll('select[aria-label="年份"] option')
    expect(maxYears[1].text()).toBe('2021 年')
    expect(maxYears.at(-1)!.text()).toBe('1991 年')
  })

  it('loads more items with loading state and appends results', async () => {
    let page = 0
    let resolveSecond!: (v: any) => void
    const apiImpl = defaultApi(makeLibrary(), {
      items: (options) => {
        page = options.query.page
        if (page === 1) return { items: movies, total: 5 }
        return new Promise((r) => (resolveSecond = r))
      },
    })
    const { wrapper } = await mountView('/browse/lib1', apiImpl)
    await flushPromises()
    expect(wrapper.find('.browse__count').text()).toBe('已显示 2 / 5 部')
    const moreBtn = wrapper.find('.browse__foot button')
    expect(moreBtn.text()).toContain('加载更多')
    await moreBtn.trigger('click')
    expect((moreBtn.element as HTMLButtonElement).disabled).toBe(true)
    expect(wrapper.find('.browse__foot button').text()).toContain('加载中…')
    resolveSecond({
      items: [
        { id: 'm3', kind: 'movie', title: '电影三' },
        { id: 'm4', kind: 'movie', title: '电影四' },
        { id: 'm5', kind: 'movie', title: '电影五' },
      ],
      total: 5,
    })
    await flushPromises()
    expect(wrapper.findAll('.pcard')).toHaveLength(5)
    expect(wrapper.find('.browse__count').text()).toBe('已显示 5 / 5 部')
    expect(wrapper.find('.browse__foot button').exists()).toBe(false)
  })

  it('clears loading-more state when a filter change supersedes a pending page', async () => {
    let resolveOldMore: ((value: any) => void) | null = null
    const calls: any[] = []
    const { wrapper } = await mountView(
      '/browse/lib1',
      defaultApi(makeLibrary(), {
        items: (options) => {
          calls.push(options.query)
          if (options.query.page === 1) return { items: movies, total: 5 }
          return new Promise((resolve) => {
            resolveOldMore = resolve
          })
        },
      }),
    )
    await flushPromises()
    await wrapper.find('.browse__foot button').trigger('click')
    expect((wrapper.find('.browse__foot button').element as HTMLButtonElement).disabled).toBe(true)

    await wrapper.find('select[aria-label="排序方式"]').setValue('rating')
    await flushPromises()
    expect(calls.at(-1)!.sort).toBe('rating')
    const more = wrapper.find('.browse__foot button')
    expect(more.exists()).toBe(true)
    expect((more.element as HTMLButtonElement).disabled).toBe(false)
    expect(more.text()).toContain('加载更多')

    resolveOldMore!({ items: [{ id: 'm3', kind: 'movie', title: '旧分页' }], total: 5 })
    await flushPromises()
    expect(wrapper.findAll('.pcard')).toHaveLength(2)
    expect(wrapper.text()).not.toContain('旧分页')
  })

  it('uses library returned by the items request when metadata is still loading', async () => {
    let resolveMeta!: (v: any) => void
    const lib = makeLibrary()
    const router = await makeTestRouter('/browse/lib1')
    mockedApi.mockImplementation((path: string) => {
      if (path === '/libraries/lib1') return new Promise((r) => (resolveMeta = r))
      if (path === '/libraries/lib1/items') return Promise.resolve({ items: movies, total: 2, library: lib })
      return Promise.resolve({})
    })
    const wrapper = mount(BrowseView, { global: { plugins: [pinia, router] } })
    await flushPromises()
    expect(wrapper.findAll('.pcard')).toHaveLength(2)
    expect(wrapper.find('.browse__title').text()).toBe('我的电影')
    resolveMeta({ library: lib })
    await flushPromises()
  })

  it('shows error state and retries loading everything', async () => {
    let metaFailed = false
    let itemsFailed = false
    const apiImpl = async (path: string, options?: any) => {
      if (path === '/libraries/lib1' && !metaFailed) {
        metaFailed = true
        throw new Error('加载失败')
      }
      if (path === '/libraries/lib1/items' && !itemsFailed) {
        itemsFailed = true
        throw new Error('加载失败')
      }
      if (path === '/libraries/lib1') return { library: makeLibrary() }
      if (path === '/libraries/lib1/items') return { items: movies, total: 2 }
      return {}
    }
    const { wrapper } = await mountView('/browse/lib1', apiImpl)
    await flushPromises()
    expect(wrapper.find('.browse__empty h3').text()).toBe('加载失败')
    expect(wrapper.text()).toContain('加载失败')
    await wrapper.find('.browse__empty button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.pcard')).toHaveLength(2)
  })

  it('handles load-more errors and retry, and metadata-only errors', async () => {
    let loadMoreFail = true
    const apiImpl = defaultApi(makeLibrary(), {
      items: (options) => {
        if (options.query.page === 1) return { items: movies, total: 5 }
        if (loadMoreFail) {
          loadMoreFail = false
          throw new Error('更多失败')
        }
        return { items: [{ id: 'm3', kind: 'movie', title: '三' }], total: 5 }
      },
    })
    const { wrapper } = await mountView('/browse/lib1', apiImpl)
    await flushPromises()
    await wrapper.find('.browse__foot button').trigger('click')
    await flushPromises()
    // A failed "load more" keeps the already loaded list visible and offers an inline retry.
    expect(wrapper.findAll('.pcard')).toHaveLength(2)
    expect(wrapper.find('.browse__more-error').text()).toBe('更多失败')
    await wrapper.find('.browse__foot button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.pcard')).toHaveLength(3)
    expect(wrapper.find('.browse__count').text()).toBe('已显示 3 / 5 部')
    expect(wrapper.find('.browse__foot button').text()).toContain('加载更多')

    // metadata error only: items remain usable and the warning offers an inline retry
    pinia = freshPinia()
    let metaAttempts = 0
    const metaError = await mountView('/browse/lib1', async (path: string) => {
      if (path === '/libraries/lib1') {
        metaAttempts += 1
        if (metaAttempts === 1) throw new Error('元数据失败')
        return { library: makeLibrary() }
      }
      if (path === '/libraries/lib1/items') return { items: movies, total: 2 }
      return {}
    })
    await flushPromises()
    expect(metaError.wrapper.findAll('.pcard')).toHaveLength(2)
    expect(metaError.wrapper.find('.browse__empty').exists()).toBe(false)
    const metaWarning = metaError.wrapper.find('.browse__meta-warning')
    expect(metaWarning.text()).toContain('元数据失败')
    await metaWarning.find('button').trigger('click')
    await flushPromises()
    expect(metaAttempts).toBe(2)
    expect(metaError.wrapper.find('.browse__meta-warning').exists()).toBe(false)
    expect(metaError.wrapper.find('.browse__title').text()).toBe('我的电影')
  })

  it('clears a stale load-more error after filters restart the list request', async () => {
    const apiImpl = defaultApi(makeLibrary(), {
      items: (options) => {
        if (options.query.page === 1) return { items: movies, total: 5 }
        throw new Error('更多失败')
      },
    })
    const { wrapper } = await mountView('/browse/lib1', apiImpl)
    await flushPromises()
    await wrapper.find('.browse__foot button').trigger('click')
    await flushPromises()
    expect(wrapper.find('.browse__more-error').exists()).toBe(true)

    await wrapper.findAll('.toolbar select')[1].setValue('title')
    await flushPromises()
    expect(wrapper.find('.browse__more-error').exists()).toBe(false)
    expect(wrapper.findAll('.pcard')).toHaveLength(2)
  })

  it('reloads when the route library id changes and ignores stale results', async () => {
    const requests: Record<string, { resolveMeta?: (v: any) => void; resolveItems?: (v: any) => void }> = {}
    const router = await makeTestRouter('/browse/lib1')
    mockedApi.mockImplementation((path: string) => {
      const m = path.match(/^\/libraries\/([^/]+)(\/items)?$/)
      if (!m) return Promise.resolve({})
      const id = m[1]
      const key = m[2] ? `${id}-items` : id
      const bucket = (requests[key] ||= {})
      return new Promise((resolve) => {
        if (m[2]) bucket.resolveItems = resolve
        else bucket.resolveMeta = resolve
      })
    })
    const wrapper = mount(BrowseView, { global: { plugins: [pinia, router] } })
    expect(requests['lib1'] && requests['lib1-items']).toBeTruthy()

    await router.push('/browse/lib2')
    await flushPromises()
    expect(requests['lib2']).toBeTruthy()
    expect(requests['lib2-items']).toBeTruthy()

    // resolve new route
    requests['lib2'].resolveMeta!({ library: makeLibrary({ id: 'lib2', name: '新库' }) })
    requests['lib2-items'].resolveItems!({ items: [{ id: 'n1', kind: 'movie', title: '新电影' }], total: 1 })
    await flushPromises()
    expect(wrapper.find('.browse__title').text()).toBe('新库')
    expect(wrapper.findAll('.pcard')).toHaveLength(1)

    // resolve stale old route results: should be ignored
    requests['lib1'].resolveMeta!({ library: makeLibrary({ id: 'lib1', name: '旧库' }) })
    requests['lib1-items'].resolveItems!({ items: movies, total: 2 })
    await flushPromises()
    expect(wrapper.find('.browse__title').text()).toBe('新库')
    expect(wrapper.findAll('.pcard')).toHaveLength(1)

    // navigate to a route with no id
    await router.push('/')
    await flushPromises()
    expect(wrapper.find('.browse__title').text()).toBe('媒体库')
  })
})
