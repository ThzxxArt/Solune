import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import HomeView from '@/views/HomeView.vue'
import { api } from '@/lib/api'
import { pluginUi } from '@/lib/plugins'
import { useAuthStore } from '@/stores/auth'
import { useLibraryStore } from '@/stores/library'
import type { HomeData, Item, KindInfo, Library, User } from '@/lib/types'
import { freshPinia, makeTestRouter } from '../helpers'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn() }
})

const mockedApi = vi.mocked(api)
let pinia: ReturnType<typeof freshPinia>

function makeKind(overrides: Partial<KindInfo> & { kind: string }): KindInfo {
  return {
    libraryKind: overrides.kind,
    label: overrides.kind,
    labelEn: `${overrides.kind}-en`,
    icon: 'film',
    structure: 'single',
    extensions: [],
    accent: '#abc',
    description: '',
    ...overrides,
  }
}

const movieKind = makeKind({ kind: 'movie', label: '电影', icon: 'film' })
const musicKind = makeKind({ kind: 'music', label: '音乐', icon: 'music', structure: 'album' })
const shortKind = makeKind({ kind: 'short_video', label: '短视频', icon: 'clapperboard' })
const photoKind = makeKind({ kind: 'photo', label: '图片', icon: 'image', structure: 'photo_album' })
const customKind = makeKind({ kind: 'custom', label: '自定义', icon: 'wat' })

const libraries: Library[] = [
  { id: 'mv', name: '电影库', kind: 'movie', kindInfo: movieKind, itemCount: 10 },
  { id: 'mv2', name: '重复电影库', kind: 'movie', kindInfo: movieKind, itemCount: 2 },
  { id: 'mu', name: '音乐库', kind: 'music', itemCount: 5 },
  { id: 'sv', name: '短视频库', kind: 'short_video', kindInfo: shortKind, itemCount: 3 },
  { id: 'ph', name: '图片库', kind: 'photo', kindInfo: photoKind, itemCount: 4 },
  { id: 'cu', name: '自定义库', kind: 'custom', kindInfo: customKind, itemCount: 1 },
  { id: 'nk', name: '未知库', kind: 'mystery', itemCount: 0 },
]

const heroItem: Item = { id: 'h1', kind: 'movie', title: '主推影片', backdrop: 'hb' }
const entryWithSeries = {
  item: { id: 'e1', kind: 'series.episode', title: '第一集', libraryId: 'mv', seriesId: 's1' },
  series: { id: 's1', kind: 'series', title: '剧集', libraryId: 'mv' },
  progress: { percent: 0.5, finished: false, positionMs: 1000, durationMs: 2000 },
}
const entryNoSeries = {
  item: { id: 'e2', kind: 'movie', title: '电影', libraryId: 'mu' },
  progress: { percent: 0.2, finished: false, positionMs: 1000, durationMs: 2000 },
}
const entryMissingLib = {
  item: { id: 'e3', kind: 'movie', title: '无库', libraryId: 'missing' },
  progress: { percent: 0, finished: false, positionMs: 0, durationMs: 0 },
}
const entryNoLib = {
  item: { id: 'e4', kind: 'movie', title: '无 libraryId' },
  progress: { percent: 0, finished: false, positionMs: 0, durationMs: 0 },
}

const fullData: HomeData = {
  hero: [heroItem],
  continueWatching: [entryWithSeries, entryNoSeries, entryMissingLib, entryNoLib],
  recentlyAdded: [
    { id: 'r1', kind: 'music', title: '新专辑', libraryId: 'mu' },
    { id: 'r2', kind: 'movie', title: '新电影', libraryId: 'mv' },
  ],
  libraries,
  favorites: [{ id: 'f1', kind: 'movie', title: '收藏电影' }],
}

const admin: User = { id: 'u1', username: 'admin', displayName: '管理员', role: 'admin' }
const member: User = { id: 'u2', username: 'user', displayName: '用户', role: 'user' }

beforeEach(() => {
  pinia = freshPinia()
  mockedApi.mockReset()
  pluginUi.slots = {}
  localStorage.clear()
})

async function mountView(
  data: HomeData | (() => Promise<HomeData>),
  user: User | null = admin,
  kinds: KindInfo[] = [musicKind],
  storeLibs: Library[] = [],
) {
  const router = await makeTestRouter('/')
  if (typeof data === 'function') {
    mockedApi.mockImplementation(data as any)
  } else {
    mockedApi.mockResolvedValue(data)
  }
  const auth = useAuthStore(pinia)
  auth.user = user as any
  const libraryStore = useLibraryStore(pinia)
  libraryStore.kinds = kinds
  libraryStore.libraries = storeLibs
  const wrapper = mount(HomeView, { global: { plugins: [pinia, router] } })
  return { wrapper, router, auth, libraryStore }
}

describe('HomeView', () => {
  it('shows skeleton while loading then renders full home data', async () => {
    let resolve!: (v: HomeData) => void
    mockedApi.mockImplementationOnce(() => new Promise((r) => (resolve = r)))
    const router = await makeTestRouter('/')
    const auth = useAuthStore(pinia)
    auth.user = admin as any
    const libraryStore = useLibraryStore(pinia)
    libraryStore.kinds = [musicKind]
    libraryStore.libraries = libraries
    const wrapper = mount(HomeView, { global: { plugins: [pinia, router] } })
    expect(wrapper.find('.home__hero-skeleton').exists()).toBe(true)
    expect(wrapper.findAll('.home__card-skeleton')).toHaveLength(6)
    resolve(fullData)
    await flushPromises()

    // hero + continue watching
    expect(wrapper.find('.hero__title').text()).toBe('主推影片')
    const rows = wrapper.findAll('.row-section')
    expect(rows.length).toBe(3)
    expect(wrapper.findAll('.ccard')).toHaveLength(4)
    expect(wrapper.find('.row-section .section-sub').text()).toContain('4 部作品')

    // kind tiles: dedupe, skip unknown, link mapping
    const tiles = wrapper.findAll('.kind-tile')
    expect(tiles).toHaveLength(5)
    expect(tiles.map((t) => t.attributes('href'))).toEqual([
      '/browse/mv',
      '/music',
      '/shorts',
      '/photos',
      '/browse/cu',
    ])
    expect(tiles[0].text()).toContain('电影')
    expect(tiles[0].text()).toContain('movie-en · 10 部')
    expect(tiles[0].attributes('style')).toContain('--delay: 0ms')
    expect(tiles[1].attributes('style')).toContain('--delay: 45ms')
    // music kind resolved from libraryStore.kinds
    expect(tiles[1].text()).toContain('音乐')
    expect(tiles[4].find('svg').exists()).toBe(true)

    // recently added row + first library link + square music aspect
    expect(wrapper.find('.section-more').attributes('href')).toBe('/browse/mv')
    const allPosterCards = wrapper.findAll('.pcard')
    expect(allPosterCards).toHaveLength(3)
    expect(allPosterCards.some((c) => c.classes().includes('pcard--square'))).toBe(true)
    expect(allPosterCards.some((c) => c.classes().includes('pcard--poster'))).toBe(true)
    expect(wrapper.text()).toContain('我的收藏')
    expect(wrapper.text()).toContain('收藏电影')
    expect(wrapper.find('a[href="/me"].section-more').exists()).toBe(true)
  })

  it('renders plugin slot content on home', async () => {
    pluginUi.slots['home.sections'] = [
      {
        id: 'p1',
        order: 1,
        pluginId: 'p',
        component: defineComponent({ render: () => h('div', { class: 'plugin-home' }, 'plugin') }),
      },
    ]
    const { wrapper } = await mountView(fullData)
    await flushPromises()
    expect(wrapper.find('.plugin-home').text()).toBe('plugin')
  })

  it('renders welcome empty state for admins and non-admins', async () => {
    const empty: HomeData = {
      hero: [],
      continueWatching: [],
      recentlyAdded: [],
      favorites: [],
      libraries: [],
    }
    const adminCase = await mountView(empty, admin)
    await flushPromises()
    expect(adminCase.wrapper.find('.welcome').exists()).toBe(true)
    expect(adminCase.wrapper.find('.welcome').text()).toContain('前往管理后台创建第一个媒体库')
    expect(adminCase.wrapper.find('.welcome a[href="/admin/"]').exists()).toBe(true)
    expect(adminCase.wrapper.findAll('.welcome__kinds .chip')).toHaveLength(7)

    // refresh reloads data
    const pending = new Promise<HomeData>(() => {})
    mockedApi.mockImplementationOnce(() => pending)
    await adminCase.wrapper.find('.welcome__actions .btn-ghost').trigger('click')
    expect(adminCase.wrapper.find('.home__hero-skeleton').exists()).toBe(true)

    pinia = freshPinia()
    const memberCase = await mountView(empty, member)
    await flushPromises()
    expect(memberCase.wrapper.find('.welcome').text()).toContain('请联系管理员在管理后台创建媒体库')
    expect(memberCase.wrapper.find('.welcome a[href="/admin/"]').exists()).toBe(false)
  })

  it('hides empty sections when libraries exist but arrays are empty', async () => {
    const data: HomeData = {
      hero: [],
      continueWatching: [],
      recentlyAdded: [],
      favorites: [],
      libraries: [{ id: 'mu', name: '音乐', kind: 'music', itemCount: 1 }],
    }
    const { wrapper } = await mountView(data, admin, [musicKind])
    await flushPromises()
    expect(wrapper.find('.welcome').exists()).toBe(false)
    expect(wrapper.find('.hero').exists()).toBe(false)
    expect(wrapper.find('.row-section').exists()).toBe(false)
    expect(wrapper.findAll('.kind-tile')).toHaveLength(1)
  })

  it('uses library id link fallback when first library has no kind info and photo link for first library', async () => {
    const firstNoKind: Library = { id: 'nk', name: '未知', kind: 'mystery', itemCount: 0 }
    const data: HomeData = {
      ...fullData,
      libraries: [firstNoKind],
    }
    const { wrapper } = await mountView(data, admin, [])
    await flushPromises()
    expect(wrapper.findAll('.kind-tile')).toHaveLength(0)
    expect(wrapper.find('.section-more').attributes('href')).toBe('/browse/nk')

    pinia = freshPinia()
    const photoFirst: Library = { id: 'ph', name: '图片', kind: 'photo', kindInfo: photoKind, itemCount: 1 }
    const data2: HomeData = { ...fullData, libraries: [photoFirst] }
    const second = await mountView(data2, admin, [])
    await flushPromises()
    expect(second.wrapper.find('.section-more').attributes('href')).toBe('/photos')
  })

  it('shows error state and retries load', async () => {
    let fail = true
    const { wrapper } = await mountView(async () => {
      if (fail) {
        fail = false
        throw new Error('首页失败')
      }
      return fullData
    })
    await flushPromises()
    expect(wrapper.find('.home__error h2').text()).toBe('暂时没能加载首页')
    expect(wrapper.find('.home__error p').text()).toBe('首页失败')
    await wrapper.find('.home__error button').trigger('click')
    await flushPromises()
    expect(wrapper.find('.home__error').exists()).toBe(false)
    expect(wrapper.find('.hero__title').text()).toBe('主推影片')
  })
})
