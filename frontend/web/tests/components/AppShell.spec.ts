import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import AppShell from '@/components/AppShell.vue'
import { api } from '@/lib/api'
import { loadUiPlugins, pluginUi } from '@/lib/plugins'
import { useAuthStore } from '@/stores/auth'
import { useLibraryStore } from '@/stores/library'
import { usePlayerStore } from '@/stores/player'
import { useUiStore } from '@/stores/ui'
import type { KindInfo, Library, User } from '@/lib/types'
import { freshPinia, makeTestRouter } from '../helpers'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn(), refreshSession: vi.fn(), refreshSessionWithStatus: vi.fn() }
})

vi.mock('@/lib/plugins', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/plugins')>()
  return { ...actual, loadUiPlugins: vi.fn() }
})

const mockedApi = vi.mocked(api)
const mockedLoadPlugins = vi.mocked(loadUiPlugins)
let pinia: ReturnType<typeof freshPinia>

const adminUser: User = {
  id: 'u1',
  username: 'papa',
  displayName: '爸爸',
  role: 'admin',
  preferences: {},
}
const memberUser: User = {
  id: 'u2',
  username: 'bob',
  displayName: '',
  role: 'user',
}

function makeKind(partial: Partial<KindInfo> & { kind: string; libraryKind: string }): KindInfo {
  return {
    label: partial.kind,
    icon: 'film',
    structure: 'single',
    extensions: [],
    accent: '#fff',
    description: '',
    ...partial,
  } as KindInfo
}

const kinds: KindInfo[] = [
  makeKind({ kind: 'movie', libraryKind: 'movie', label: '电影', icon: 'film' }),
  makeKind({ kind: 'series', libraryKind: 'series', label: '剧集', icon: 'tv' }),
  makeKind({ kind: 'short_video', libraryKind: 'short_video', label: '短视频', icon: 'clapperboard' }),
  makeKind({ kind: 'music', libraryKind: 'music', label: '音乐', icon: 'music' }),
  makeKind({ kind: 'photo', libraryKind: 'photo', label: '图片', icon: 'image' }),
  makeKind({ kind: 'custom', libraryKind: 'custom', label: '自定义', icon: 'unknown-icon' }),
]

const libraries: Library[] = [
  { id: 'mv', name: '电影库', kind: 'movie', itemCount: 12 },
  { id: 'sr', name: '剧集库', kind: 'series', itemCount: 5 },
  { id: 'sv', name: '短视频库', kind: 'short_video', itemCount: 3 },
  { id: 'mu', name: '音乐库', kind: 'music', itemCount: 2 },
  { id: 'ph', name: '图片库', kind: 'photo', itemCount: 4 },
  { id: 'cu', name: '自定义库', kind: 'custom', itemCount: 0 },
]

beforeEach(() => {
  pinia = freshPinia()
  mockedApi.mockReset()
  mockedLoadPlugins.mockReset().mockResolvedValue(undefined)
  pluginUi.manifest = { plugins: [], themes: [] }
  pluginUi.loaded = false
  localStorage.clear()
  document.documentElement.dataset.theme = ''
  mockedApi.mockImplementation(async (path: string) => {
    if (path === '/libraries') return { items: libraries, kinds }
    return {}
  })
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

interface MountOptions {
  path?: string
  user?: User | null
  libs?: Library[]
  kindList?: KindInfo[]
  pluginsError?: unknown
}

async function mountShell(options: MountOptions = {}) {
  const router = await makeTestRouter(options.path ?? '/')
  const auth = useAuthStore(pinia)
  auth.user = (options.user === undefined ? adminUser : options.user) as any
  auth.ready = true

  if (options.libs || options.kindList) {
    mockedApi.mockImplementation(async (path: string) => {
      if (path === '/libraries') return { items: options.libs ?? [], kinds: options.kindList ?? [] }
      return {}
    })
  }
  if (options.pluginsError !== undefined) {
    mockedLoadPlugins.mockRejectedValueOnce(options.pluginsError)
  }
  const push = vi.spyOn(router, 'push').mockResolvedValue(undefined as any)
  const wrapper = mount(AppShell, {
    slots: { default: '<div class="slot-content">page content</div>' },
    global: {
      plugins: [pinia, router],
      stubs: {
        MusicBar: true,
        SearchPalette: true,
        ToastHost: true,
        teleport: true,
      },
    },
  })
  await flushPromises()
  return { wrapper, router, auth, push }
}

describe('AppShell', () => {
  it('renders navigation, user profile, greeting and active states', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date(2026, 0, 1, 8, 30, 0))
    const { wrapper } = await mountShell({ path: '/' })
    expect(wrapper.find('.slot-content').text()).toBe('page content')
    expect(wrapper.find('.shell').classes()).not.toContain('has-player')

    // brand & navigation
    expect(wrapper.find('.brand__name').text()).toBe('Solune')
    const sideLinks = wrapper.findAll('.side-link')
    expect(wrapper.find('.side-nav a[href="/shorts"]').text()).toContain('短视频')
    expect(wrapper.find('.side-nav a[href="/music"]').text()).toContain('音乐')
    expect(wrapper.find('.side-nav a[href="/photos"]').text()).toContain('图片')
    expect(wrapper.find('.side-nav a[href="/browse/mv"]').text()).toContain('电影')
    expect(wrapper.find('.side-nav a[href="/browse/sr"]').text()).toContain('剧集')
    expect(wrapper.find('.side-nav a[href="/browse/cu"]').text()).toContain('自定义')
    expect(wrapper.find('.side-nav a[href="/browse/mv"] .side-count').text()).toBe('12')
    expect(wrapper.find('.side-nav a[href="/browse/cu"] .side-count').exists()).toBe(false)
    expect(wrapper.find('.side-nav a[href="/"]').classes()).toContain('active')
    expect(sideLinks.length).toBeGreaterThan(5)
    expect(wrapper.find('a[href="/admin/"]').exists()).toBe(true)
    expect(wrapper.find('.side-nav a[href="/collections"]').text()).toContain('我的片单')
    expect(wrapper.find('.side-nav a[href="/settings"]').text()).toContain('设置')

    // user block
    expect(wrapper.find('.side-user__meta strong').text()).toBe('爸爸')
    expect(wrapper.find('.side-user__meta small').text()).toBe('管理员 · @papa')
    expect(wrapper.find('.side-user__chip .avatar').text()).toBe('爸')
    expect(wrapper.find('.topbar__greet').text()).toContain('早上好，爸爸')

    // tabs
    const tabs = wrapper.findAll('.tab')
    expect(tabs.map((t) => t.text())).toEqual(['首页', '影视', '短视频', '音乐', '我的'])
    expect(tabs[0].classes()).toContain('active')
    expect(tabs[1].attributes('href')).toBe('/browse/mv')

    // palette triggers
    const ui = useUiStore(pinia)
    await wrapper.find('.search-trigger').trigger('click')
    expect(ui.paletteOpen).toBe(true)
    ui.closePalette()
    const buttons = wrapper.findAll('.side-nav button.side-link')
    await buttons[0].trigger('click')
    expect(ui.paletteOpen).toBe(true)
  })

  it('shows player-aware class and greeting hour variants', async () => {
    const player = usePlayerStore(pinia)
    player.queue = [{ id: 't', title: 'song' }]
    player.index = 0
    const { wrapper } = await mountShell({ path: '/' })
    expect(wrapper.find('.shell').classes()).toContain('has-player')
  })

  it.each([
    [3, '夜深了'],
    [8, '早上好'],
    [12, '中午好'],
    [15, '下午好'],
    [20, '晚上好'],
  ])('greets at hour %i as %s', async (hour, expected) => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date(2026, 0, 1, hour, 15, 0))
    const { wrapper } = await mountShell({ path: '/' })
    expect(wrapper.find('.topbar__greet').text()).toContain(expected)
    wrapper.unmount()
    vi.useRealTimers()
  })

  it('shows admin empty-library hint and non-admin text', async () => {
    const admin = await mountShell({ path: '/', libs: [], kindList: [] })
    expect(admin.wrapper.find('.side-empty').text()).toContain('还没有媒体库')
    expect(admin.wrapper.find('.side-empty a').attributes('href')).toBe('/admin/')
    expect(admin.wrapper.find('.side-empty').text()).toContain('去管理后台创建')
    admin.wrapper.unmount()

    const member = await mountShell({ path: '/', user: memberUser, libs: [], kindList: [] })
    expect(member.wrapper.find('.side-empty').text()).toContain('请联系管理员创建媒体库')
    expect(member.wrapper.find('.side-empty a').exists()).toBe(false)
    expect(member.wrapper.find('a[href="/admin/"]').exists()).toBe(false)
    expect(member.wrapper.find('.side-user__meta small').text()).toBe('成员 · @bob')
    expect(member.wrapper.find('.side-user__chip .avatar').text()).toBe('b')
    member.wrapper.unmount()
  })

  it('handles a missing user gracefully', async () => {
    const { wrapper } = await mountShell({ path: '/', user: null, libs: [], kindList: [] })
    expect(wrapper.find('.side-user__chip .avatar').text()).toBe('拾')
    expect(wrapper.find('.topbar__greet').text()).toContain('，')
    expect(wrapper.find('.side-empty').exists()).toBe(true)
    expect(wrapper.find('.shell').exists()).toBe(true)
  })

  it('marks the cinema tab active for browse movie/series, detail and search routes', async () => {
    const browseMovie = await mountShell({ path: '/browse/mv' })
    expect(browseMovie.wrapper.findAll('.tab')[1].classes()).toContain('active')
    expect(browseMovie.wrapper.find('.side-nav a[href="/browse/mv"]').classes()).toContain('active')
    browseMovie.wrapper.unmount()

    const browseSeries = await mountShell({ path: '/browse/sr' })
    expect(browseSeries.wrapper.findAll('.tab')[1].classes()).toContain('active')
    browseSeries.wrapper.unmount()

    const browseMusic = await mountShell({ path: '/browse/mu' })
    expect(browseMusic.wrapper.findAll('.tab')[1].classes()).not.toContain('active')
    expect(browseMusic.wrapper.findAll('.tab')[3].classes()).not.toContain('active')
    expect(browseMusic.wrapper.find('.side-nav a[href="/music"]').classes()).not.toContain('active')
    browseMusic.wrapper.unmount()

    const browseUnknown = await mountShell({ path: '/browse/nope' })
    expect(browseUnknown.wrapper.findAll('.tab')[1].classes()).not.toContain('active')
    browseUnknown.wrapper.unmount()

    const detail = await mountShell({ path: '/item/123' })
    expect(detail.wrapper.findAll('.tab')[1].classes()).toContain('active')
    detail.wrapper.unmount()

    const search = await mountShell({ path: '/search' })
    expect(search.wrapper.findAll('.tab')[1].classes()).toContain('active')
    search.wrapper.unmount()

    const shorts = await mountShell({ path: '/shorts' })
    expect(shorts.wrapper.find('.tab[href="/shorts"]').classes()).toContain('active')
    expect(shorts.wrapper.find('.side-nav a[href="/shorts"]').classes()).toContain('active')
    shorts.wrapper.unmount()

    const me = await mountShell({ path: '/me' })
    expect(me.wrapper.find('.tab[href="/me"]').classes()).toContain('active')
    expect(me.wrapper.find('.side-nav a[href="/me"]').classes()).toContain('active')
    me.wrapper.unmount()

    const music = await mountShell({ path: '/music' })
    expect(music.wrapper.find('.tab[href="/music"]').classes()).toContain('active')
    music.wrapper.unmount()

    const collection = await mountShell({ path: '/collections/abc' })
    expect(collection.wrapper.find('.side-nav a[href="/collections"]').classes()).toContain('active')
    collection.wrapper.unmount()

    const settings = await mountShell({ path: '/settings' })
    expect(settings.wrapper.find('.side-nav a[href="/settings"]').classes()).toContain('active')
    settings.wrapper.unmount()
  })

  it('falls back cinema target to home when no movie/series library exists', async () => {
    const libs: Library[] = [{ id: 'mu', name: '音乐', kind: 'music', itemCount: 1 }]
    const klist: KindInfo[] = [makeKind({ kind: 'music', libraryKind: 'music', label: '音乐', icon: 'music' })]
    const { wrapper } = await mountShell({ path: '/', libs, kindList: klist })
    expect(wrapper.findAll('.tab')[1].attributes('href')).toBe('/')
    expect(wrapper.find('.side-nav a[href="/music"]').exists()).toBe(true)
  })

  it('logs out: calls auth.logout, resets stores, closes player and navigates to login', async () => {
    const { wrapper, auth, push } = await mountShell({ path: '/me' })
    const logoutSpy = vi.spyOn(auth, 'logout').mockResolvedValue(undefined)
    const libraryStore = useLibraryStore(pinia)
    const resetSpy = vi.spyOn(libraryStore, 'reset')
    const player = usePlayerStore(pinia)
    const closeSpy = vi.spyOn(player, 'close').mockResolvedValue(undefined)

    await wrapper.find('.side-logout').trigger('click')
    await flushPromises()
    expect(logoutSpy).toHaveBeenCalled()
    expect(resetSpy).toHaveBeenCalled()
    expect(closeSpy).toHaveBeenCalled()
    expect(push).toHaveBeenCalledWith('/login')
  })

  it('toasts load errors and string errors during boot', async () => {
    mockedApi.mockRejectedValueOnce(new Error('库加载失败'))
    const errorCase = await mountShell({ path: '/' })
    const ui = useUiStore(pinia)
    expect(ui.toasts.some((t) => t.tone === 'error' && t.message === '库加载失败')).toBe(true)
    expect(errorCase.wrapper.find('.side-retry').exists()).toBe(true)
    await errorCase.wrapper.find('.side-retry').trigger('click')
    await flushPromises()
    expect(errorCase.wrapper.find('.side-retry').exists()).toBe(false)
    expect(errorCase.wrapper.find('.side-nav').text()).toContain('电影')
    errorCase.wrapper.unmount()

    // non-Error plugin failure falls back to default message
    pinia = freshPinia()
    const second = await mountShell({ path: '/', pluginsError: 'nope' })
    const ui2 = useUiStore(pinia)
    expect(ui2.toasts.some((t) => t.tone === 'error' && t.message === '加载媒体库失败')).toBe(true)
    second.wrapper.unmount()
  })
})
