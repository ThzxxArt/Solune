import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import MyView from '@/views/MyView.vue'
import { api } from '@/lib/api'
import { useAuthStore } from '@/stores/auth'
import { useLibraryStore } from '@/stores/library'
import { usePlayerStore } from '@/stores/player'
import { useUiStore } from '@/stores/ui'
import type { Item, User } from '@/lib/types'
import { freshPinia, makeTestRouter } from '../helpers'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn(), refreshSession: vi.fn(), refreshSessionWithStatus: vi.fn() }
})

const mockedApi = vi.mocked(api)
let pinia: ReturnType<typeof freshPinia>

const admin: User = {
  id: 'u1',
  username: 'papa',
  displayName: '爸爸',
  role: 'admin',
  createdAt: '2025-05-06T12:00:00Z',
}

const episode: Item = {
  id: 'e1',
  kind: 'series.episode',
  title: '第一集',
  seasonNumber: 2,
  episodeNumber: 3,
  libraryId: 'lib-movie',
}
const movie: Item = {
  id: 'm1',
  kind: 'movie',
  title: '电影',
  year: 2020,
  genres: ['剧情'],
  libraryId: 'lib-movie',
}
const music: Item = { id: 'mu1', kind: 'music', title: '专辑' }

const historyData = {
  items: [
    {
      item: episode,
      series: { id: 's1', kind: 'series', title: '剧集名', libraryId: 'lib-movie' },
      progress: { percent: 0.5, finished: false, positionMs: 120_000, durationMs: 3_600_000 },
    },
    {
      item: movie,
      progress: { percent: 1, finished: true, positionMs: 3_600_000, durationMs: 3_600_000 },
    },
    {
      item: { id: 'x', kind: 'movie', title: '零进度' },
      progress: { percent: 0, finished: false, positionMs: 0, durationMs: 0 },
    },
  ],
  total: 3,
  page: 1,
  pageSize: 50,
}

const favData = {
  items: [movie, music],
  total: 2,
  page: 1,
  pageSize: 60,
}

const subscriptionsData = {
  items: [
    {
      id: 'sub1',
      seriesId: 's1',
      series: {
        id: 's1',
        kind: 'series',
        title: '追更剧集',
        year: 2024,
        genres: ['悬疑', '剧情', '科幻', '额外'],
      },
    },
    {
      id: 'sub2',
      seriesId: 's2',
      series: { id: 's2', kind: 'series', title: '无年份剧集', genres: [] },
    },
  ],
  total: 2,
}

function defaultApi(overrides: Record<string, () => any> = {}) {
  return async (path: string) => {
    if (overrides[path]) return overrides[path]()
    if (path === '/me/history') return historyData
    if (path === '/me/favorites') return favData
    if (path === '/me/subscriptions') return subscriptionsData
    return {}
  }
}

beforeEach(() => {
  pinia = freshPinia()
  mockedApi.mockReset()
  localStorage.clear()
})

async function mountView(apiImpl = defaultApi(), user: User | null = admin) {
  const router = await makeTestRouter('/me')
  mockedApi.mockImplementation(apiImpl)
  const auth = useAuthStore(pinia)
  auth.user = user as any
  const libraryStore = useLibraryStore(pinia)
  libraryStore.libraries = [
    { id: 'lib-movie', name: '电影库', kind: 'movie', itemCount: 1 },
    { id: 'lib-music', name: '音乐库', kind: 'music', itemCount: 1 },
  ] as any
  const push = vi.spyOn(router, 'push').mockResolvedValue(undefined as any)
  const wrapper = mount(MyView, { global: { plugins: [pinia, router] } })
  return { wrapper, router, push, auth, libraryStore }
}

describe('MyView', () => {
  it('links music history to its album, shows posters and paginates history and favorites', async () => {
    const album = { id: 'al1', kind: 'music', title: '专辑名', poster: 'album-poster' }
    let historyCalls = 0
    let favoriteCalls = 0
    const { wrapper } = await mountView(async (path: string, options: any = {}) => {
      if (path === '/me/history') {
        historyCalls += 1
        if (historyCalls === 1) {
          return {
            items: [
              {
                item: { id: 'tr1', kind: 'music.track', title: '曲目一', poster: 'track-poster' },
                series: album,
                progress: { percent: 0.5, finished: false, positionMs: 30_000, durationMs: 60_000 },
              },
            ],
            total: 2,
            page: 1,
          }
        }
        expect(options.query).toEqual({ page: 2, page_size: 50 })
        return { items: [{ item: movie, progress: { percent: 1, finished: true, positionMs: 10, durationMs: 10 } }], total: 2, page: 2 }
      }
      if (path === '/me/favorites') {
        favoriteCalls += 1
        if (favoriteCalls === 1) return { items: [movie], total: 2, page: 1 }
        expect(options.query).toEqual({ page: 2, page_size: 60 })
        return { items: [music], total: 2, page: 2 }
      }
      if (path === '/me/subscriptions') return { items: [], total: 0 }
      return {}
    })
    await flushPromises()
    const first = wrapper.find('.h-card')
    expect(first.attributes('href')).toBe('/item/al1')
    expect(first.find('.h-card__thumb-img').attributes('src')).toContain('album-poster')
    const moreHistory = wrapper.find('.me-load-more button')
    expect(moreHistory.text()).toContain('1 / 2')
    await moreHistory.trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.h-card')).toHaveLength(2)
    expect(mockedApi).toHaveBeenCalledWith('/me/history', { query: { page: 2, page_size: 50 } })

    await wrapper.findAll('.tab-btn')[1].trigger('click')
    expect(wrapper.findAll('.fav-grid .pcard')).toHaveLength(1)
    await wrapper.find('.me-load-more button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.fav-grid .pcard')).toHaveLength(2)
    expect(mockedApi).toHaveBeenCalledWith('/me/favorites', { query: { page: 2, page_size: 60 } })
  })

  it('stops paginating when additional pages only contain duplicates or empty items', async () => {
    const { wrapper } = await mountView(async (path: string, options: any = {}) => {
      if (path === '/me/history') {
        if (options.query?.page === 2) {
          return { items: [{ item: movie, progress: { percent: 1, finished: true, positionMs: 1, durationMs: 1 } }], total: 5, page: 2 }
        }
        return { items: [{ item: movie, progress: { percent: 0.5, finished: false, positionMs: 10, durationMs: 100 } }], total: 2, page: 1 }
      }
      if (path === '/me/favorites') {
        if (options.query?.page === 2) {
          return { items: [music], total: 5, page: 2 }
        }
        return { items: [music], total: 2, page: 1 }
      }
      if (path === '/me/subscriptions') return { items: [], total: 0 }
      return {}
    })
    await flushPromises()
    await wrapper.find('.me-load-more button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.h-card')).toHaveLength(1)
    expect(wrapper.find('.me-load-more').exists()).toBe(false)

    await wrapper.findAll('.tab-btn')[1].trigger('click')
    await wrapper.find('.me-load-more button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.fav-grid .pcard')).toHaveLength(1)
    expect(wrapper.find('.me-load-more').exists()).toBe(false)
  })

  it('shows loading skeletons then profile, history cards and favorites', async () => {
    let resolveHistory!: (v: any) => void
    const router = await makeTestRouter('/me')
    mockedApi.mockImplementation((path: string) => {
      if (path === '/me/history') return new Promise((r) => (resolveHistory = r))
      if (path === '/me/favorites') return Promise.resolve(favData)
      return Promise.resolve({})
    })
    const auth = useAuthStore(pinia)
    auth.user = admin as any
    const wrapper = mount(MyView, { global: { plugins: [pinia, router] } })
    expect(wrapper.findAll('.me__skeleton')).toHaveLength(4)
    resolveHistory(historyData)
    await flushPromises()

    expect(wrapper.find('.profile__name h1').text()).toBe('爸爸')
    expect(wrapper.find('.profile__handle').text()).toContain('@papa')
    expect(wrapper.find('.profile__role').classes()).toContain('admin')
    expect(wrapper.find('.profile__role').text()).toContain('管理员')
    expect(wrapper.find('.profile__since').text()).toContain('2025-05-06')
    expect(wrapper.find('.profile__avatar').text()).toBe('爸')
    expect(wrapper.find('.profile__actions a[href="/admin/"]').exists()).toBe(true)
    expect(wrapper.findAll('.profile__stats strong').map((s) => s.text())).toEqual(['3', '2'])

    const tabs = wrapper.findAll('.tab-btn')
    expect(tabs[0].classes()).toContain('active')
    expect(tabs[0].text()).toContain('3')
    expect(tabs[1].text()).toContain('2')

    const cards = wrapper.findAll('.h-card')
    expect(cards).toHaveLength(3)
    expect(cards[0].find('h3').text()).toBe('剧集名')
    expect(cards[0].find('.h-card__body p').text()).toBe('第 2 季 · 第 3 集 · 第一集')
    expect(cards[0].find('.h-card__bar i').attributes('style')).toContain('width: 50%')
    expect(cards[0].find('.h-card__meta').text()).toContain('剩余')
    expect(cards[0].find('.h-card__thumb-inner').text()).toBe('剧集')

    expect(cards[1].find('h3').text()).toBe('电影')
    expect(cards[1].find('.done').text()).toBe('已看完')
    expect(cards[1].find('.h-card__bar i').attributes('style')).toContain('width: 100%')
    expect(cards[2].find('.h-card__body p').text()).toBe('')
    expect(cards[2].find('.h-card__bar').exists()).toBe(false)
    expect(cards[2].find('.h-card__meta').text()).not.toContain('已看完')

    // switch to favorites tab
    await tabs[1].trigger('click')
    expect(wrapper.findAll('.h-card')).toHaveLength(0)
    const favCards = wrapper.findAll('.fav-grid .pcard')
    expect(favCards).toHaveLength(2)
    expect(favCards[0].classes()).toContain('pcard--poster')
    expect(favCards[1].classes()).toContain('pcard--square')
    await tabs[0].trigger('click')
    expect(wrapper.findAll('.h-card')).toHaveLength(3)
  })

  it('shows empty history and favorites states and fallback profile data', async () => {
    const { wrapper } = await mountView(
      defaultApi({
        '/me/history': () => ({ items: [], total: 0 }),
        '/me/favorites': () => ({ items: [], total: 0 }),
      }),
      { id: 'u2', username: 'bob', displayName: '', role: 'user', preferences: {} },
    )
    await flushPromises()
    expect(wrapper.find('.profile__name h1').text()).toBe('bob')
    expect(wrapper.find('.profile__avatar').text()).toBe('b')
    expect(wrapper.find('.profile__role').text()).toContain('成员')
    expect(wrapper.find('.profile__since').text()).toContain('—')
    expect(wrapper.find('a[href="/admin/"]').exists()).toBe(false)
    expect(wrapper.find('.me__empty h3').text()).toBe('还没有观看记录')
    expect(wrapper.find('.me__empty a').attributes('href')).toBe('/')

    await wrapper.findAll('.tab-btn')[1].trigger('click')
    expect(wrapper.find('.me__empty h3').text()).toBe('收藏夹还是空的')
    expect(wrapper.find('.me__empty a').attributes('href')).toBe('/')
  })

  it('shows error state and retries loading', async () => {
    let fail = true
    const { wrapper } = await mountView(async (path: string) => {
      if (path === '/me/history' || path === '/me/favorites') {
        if (fail) {
          fail = false
          throw new Error('加载失败')
        }
      }
      if (path === '/me/history') return historyData
      if (path === '/me/favorites') return favData
      return {}
    })
    await flushPromises()
    expect(wrapper.find('.me__empty h3').text()).toBe('加载失败')
    expect(wrapper.text()).toContain('加载失败')
    await wrapper.find('.me__empty button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.h-card')).toHaveLength(3)
  })

  it('keeps history visible when subscriptions fail and retries the subscription list', async () => {
    let failSubscriptions = true
    const { wrapper } = await mountView(
      defaultApi({
        '/me/subscriptions': () => {
          if (failSubscriptions) throw new Error('追更失败')
          return subscriptionsData
        },
      }),
    )
    await flushPromises()
    expect(wrapper.findAll('.h-card')).toHaveLength(3)
    expect(wrapper.find('.me__empty h3').exists()).toBe(false)
    await wrapper.findAll('.tab-btn')[2].trigger('click')
    expect(wrapper.find('.me__empty h3').text()).toBe('追更列表加载失败')
    expect(wrapper.find('.me__empty').text()).toContain('追更失败')

    failSubscriptions = false
    await wrapper.find('.me__empty button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.sub-card')).toHaveLength(2)
    expect(wrapper.findAll('.tab-btn')[2].text()).toContain('2')
  })

  it('edits the display name inline', async () => {
    const { wrapper, auth } = await mountView()
    await flushPromises()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const updateSpy = vi.spyOn(auth, 'updateProfile').mockResolvedValue({ ...admin })

    await wrapper.find('.profile__edit').trigger('click')
    const input = wrapper.find('.profile__form input')
    expect((input.element as HTMLInputElement).value).toBe('爸爸')

    await input.setValue('   ')
    await wrapper.find('.profile__form').trigger('submit')
    expect(updateSpy).not.toHaveBeenCalled()
    expect(toastSpy).toHaveBeenCalledWith('昵称不能为空', 'info')

    await input.setValue('  新昵称  ')
    await wrapper.find('.profile__form').trigger('submit')
    await flushPromises()
    expect(updateSpy).toHaveBeenCalledWith({ displayName: '新昵称' })
    expect(toastSpy).toHaveBeenCalledWith('昵称已更新', 'success')
    expect(wrapper.find('.profile__form').exists()).toBe(false)

    // cancel path
    await wrapper.find('.profile__edit').trigger('click')
    expect(wrapper.find('.profile__form').exists()).toBe(true)
    await wrapper.find('.profile__form .btn-ghost').trigger('click')
    expect(wrapper.find('.profile__form').exists()).toBe(false)

    // failure path keeps form open
    await wrapper.find('.profile__edit').trigger('click')
    updateSpy.mockRejectedValueOnce(new Error('改名失败'))
    await wrapper.find('.profile__form input').setValue('坏名字')
    await wrapper.find('.profile__form').trigger('submit')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('改名失败', 'error')
    expect(wrapper.find('.profile__form').exists()).toBe(true)
  })

  it('logs out from the profile', async () => {
    const { wrapper, auth, libraryStore, push } = await mountView()
    await flushPromises()
    const logoutSpy = vi.spyOn(auth, 'logout').mockResolvedValue(undefined)
    const resetSpy = vi.spyOn(libraryStore, 'reset')
    const player = usePlayerStore(pinia)
    const closeSpy = vi.spyOn(player, 'close').mockResolvedValue(undefined)
    await wrapper.find('.profile__actions button').trigger('click')
    await flushPromises()
    expect(logoutSpy).toHaveBeenCalled()
    expect(resetSpy).toHaveBeenCalled()
    expect(closeSpy).toHaveBeenCalled()
    expect(push).toHaveBeenCalledWith('/login')
  })

  it('handles non-error logout or missing user gracefully', async () => {
    const { wrapper } = await mountView(defaultApi(), null)
    await flushPromises()
    expect(wrapper.find('.profile__avatar').text()).toBe('拾')
    expect(wrapper.find('.profile__since').text()).toContain('—')
    expect(wrapper.find('a[href="/admin/"]').exists()).toBe(false)
  })

  it('shows a loading state instead of an empty subscription state while the list loads', async () => {
    let resolveSubs!: (v: any) => void
    const { wrapper } = await mountView(async (path: string) => {
      if (path === '/me/history') return historyData
      if (path === '/me/favorites') return favData
      if (path === '/me/subscriptions') return new Promise((r) => (resolveSubs = r))
      return {}
    })
    await flushPromises()
    await wrapper.findAll('.tab-btn')[2].trigger('click')
    expect(wrapper.find('.me__empty h3').text()).toBe('加载中…')
    expect(wrapper.text()).not.toContain('还没有追更任何剧集')
    resolveSubs(subscriptionsData)
    await flushPromises()
    expect(wrapper.findAll('.sub-card')).toHaveLength(2)
  })

  it('lists subscriptions in the third tab, unsubscribes and handles busy/failure state', async () => {
    const { wrapper } = await mountView()
    await flushPromises()
    const tabs = wrapper.findAll('.tab-btn')
    expect(tabs).toHaveLength(3)
    expect(tabs[2].text()).toContain('我的追更')
    expect(tabs[2].text()).toContain('2')

    await tabs[2].trigger('click')
    const cards = wrapper.findAll('.sub-card')
    expect(cards).toHaveLength(2)
    expect(cards[0].find('.sub-card__main').attributes('href')).toBe('/item/s1')
    expect(cards[0].find('strong').text()).toBe('追更剧集')
    expect(cards[0].find('small').text()).toBe('2024 · 悬疑 / 剧情 / 科幻')
    expect(cards[0].find('.sub-card__thumb').text()).toBe('追更')
    expect(cards[1].find('small').text()).toBe('年份未知 · 剧集')

    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    let resolveDelete!: (v: any) => void
    mockedApi.mockImplementationOnce(() => new Promise((r) => (resolveDelete = r)))
    const unsubBtn = cards[0].find('button')
    await unsubBtn.trigger('click')
    expect(unsubBtn.attributes('disabled')).toBeDefined()
    // busy guard ignores duplicate unsubscribe clicks
    await unsubBtn.trigger('click')
    expect(mockedApi.mock.calls.filter(([p, o]) => p === '/me/subscriptions/s1' && o?.method === 'DELETE')).toHaveLength(1)
    resolveDelete({})
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/me/subscriptions/s1', { method: 'DELETE' })
    expect(toastSpy).toHaveBeenCalledWith('已取消追更', 'info', 1600)
    expect(wrapper.findAll('.sub-card')).toHaveLength(1)
    expect(wrapper.findAll('.tab-btn')[2].text()).toContain('1')

    // failure keeps the remaining subscription and clears busy state
    mockedApi.mockRejectedValueOnce(new Error('取消失败'))
    await wrapper.findAll('.sub-card button')[0].trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('取消失败', 'error')
    expect(wrapper.findAll('.sub-card')).toHaveLength(1)
    expect((wrapper.findAll('.sub-card button')[0].element as HTMLButtonElement).disabled).toBe(false)
  })

  it('serializes subscription reloads and discards the stale first response after retry', async () => {
    let resolveFirst!: (v: any) => void
    let resolveSecond!: (v: any) => void
    let subscriptionCalls = 0
    let failMain = true
    const { wrapper } = await mountView(async (path: string) => {
      if (path === '/me/subscriptions') {
        subscriptionCalls += 1
        if (subscriptionCalls === 1) return new Promise((r) => (resolveFirst = r))
        return new Promise((r) => (resolveSecond = r))
      }
      if (path === '/me/history' || path === '/me/favorites') {
        if (failMain) {
          failMain = false
          throw new Error('加载失败')
        }
      }
      if (path === '/me/history') return historyData
      if (path === '/me/favorites') return favData
      return {}
    })
    await flushPromises()
    expect(wrapper.find('.me__empty h3').text()).toBe('加载失败')
    expect(subscriptionCalls).toBe(1)

    // Retry the failed page while the first subscription request is still in flight.
    await wrapper.find('.me__empty button').trigger('click')
    await flushPromises()
    expect(subscriptionCalls).toBe(2)
    expect(wrapper.findAll('.h-card')).toHaveLength(3)

    // Second (current) response resolves first, then the stale first response arrives late.
    resolveSecond({
      items: [
        {
          id: 'fresh',
          seriesId: 'sf',
          series: { id: 'sf', kind: 'series', title: '最新追更', genres: [] },
        },
      ],
      total: 1,
    })
    await flushPromises()
    resolveFirst(subscriptionsData)
    await flushPromises()
    expect(wrapper.findAll('.tab-btn')[2].text()).toContain('1')
    await wrapper.findAll('.tab-btn')[2].trigger('click')
    expect(wrapper.findAll('.sub-card')).toHaveLength(1)
    expect(wrapper.find('.sub-card').text()).toContain('最新追更')
  })

  it('shows subscription empty state and falls back when total/items are omitted', async () => {
    const { wrapper } = await mountView(
      defaultApi({
        '/me/subscriptions': () => ({ items: [] }),
      }),
    )
    await flushPromises()
    const tabs = wrapper.findAll('.tab-btn')
    expect(tabs[2].text()).toContain('0')
    await tabs[2].trigger('click')
    expect(wrapper.find('.me__empty h3').text()).toBe('还没有追更任何剧集')
    expect(wrapper.find('.me__empty a').attributes('href')).toBe('/')
    expect(wrapper.findAll('.sub-card')).toHaveLength(0)

    pinia = freshPinia()
    const fallback = await mountView(
      defaultApi({
        '/me/subscriptions': () => ({ items: subscriptionsData.items }),
      }),
    )
    await flushPromises()
    expect(fallback.wrapper.findAll('.tab-btn')[2].text()).toContain('2')
    await fallback.wrapper.findAll('.tab-btn')[2].trigger('click')
    expect(fallback.wrapper.findAll('.sub-card')).toHaveLength(2)
  })

  it('does not let a stale subscription list response restore a just-removed subscription', async () => {
    let subscriptionCalls = 0
    let resolveReload!: (v: any) => void
    let resolveDelete!: (v: any) => void
    const { wrapper } = await mountView(async (path: string) => {
      if (path === '/me/subscriptions') {
        subscriptionCalls += 1
        if (subscriptionCalls === 1) return subscriptionsData
        return new Promise((r) => (resolveReload = r))
      }
      if (path === '/me/subscriptions/s1') {
        return new Promise((r) => (resolveDelete = r))
      }
      return defaultApi()(path)
    })
    await flushPromises()
    await wrapper.findAll('.tab-btn')[2].trigger('click')
    const state = (wrapper.vm as any).$.setupState
    const reload = state.loadSubscriptions()
    await wrapper.findAll('.sub-card button')[0].trigger('click')
    resolveDelete({ subscribed: false })
    await flushPromises()
    resolveReload(subscriptionsData)
    await flushPromises()
    await reload
    expect(wrapper.findAll('.sub-card')).toHaveLength(1)
    expect(wrapper.text()).not.toContain('追更剧集')
    expect(wrapper.find('.sub-card').text()).toContain('无年份剧集')
  })
})
