import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import SharedCollectionView from '@/views/SharedCollectionView.vue'
import { api } from '@/lib/api'
import type { Collection, Item } from '@/lib/types'
import { freshPinia, makeTestRouter } from '../helpers'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn() }
})

const mockedApi = vi.mocked(api)
let pinia: ReturnType<typeof freshPinia>

const movie: Item = { id: 'm1', kind: 'movie', title: '电影一', year: 2024 }
const music: Item = { id: 'mu1', kind: 'music', title: '专辑一', extra: { artist: '歌手' } }
const short: Item = { id: 's1', kind: 'short_video', title: '短视频一', extra: { author: '作者' } }

function makeCollection(overrides: Partial<Collection> = {}): Collection {
  return {
    id: 'c1',
    name: '周末片单',
    description: '适合周末慢慢看',
    isPublic: true,
    shared: true,
    shareToken: 'token abc',
    itemCount: 3,
    items: [movie, music, short],
    owner: { id: 'u1', username: 'papa', displayName: '爸爸' },
    ...overrides,
  }
}

async function mountView(
  apiImpl: (path: string, options?: any) => Promise<any>,
  path = '/shared/collections/token%20abc',
) {
  const router = await makeTestRouter(path)
  mockedApi.mockImplementation(apiImpl)
  const wrapper = mount(SharedCollectionView, { global: { plugins: [pinia, router] } })
  return { wrapper, router }
}

beforeEach(() => {
  pinia = freshPinia()
  mockedApi.mockReset()
})

describe('SharedCollectionView', () => {
  it('fetches the public collection with token encoding and auth disabled', async () => {
    let resolve!: (v: any) => void
    const pathSpy = vi.fn()
    const { wrapper } = await mountView((path, options) => {
      pathSpy(path, options)
      return new Promise((r) => (resolve = r))
    })
    expect(wrapper.find('.shared-state').text()).toContain('正在加载分享的片单')
    expect(wrapper.find('.spinner').exists()).toBe(true)
    expect(pathSpy).toHaveBeenCalledWith('/shared/collections/token%20abc', { auth: false })
    expect(mockedApi).toHaveBeenCalledWith('/shared/collections/token%20abc', { auth: false })

    resolve({ collection: makeCollection() })
    await flushPromises()
    expect(wrapper.find('.shared-hero h1').text()).toBe('周末片单')
    expect(wrapper.find('.shared-hero__eyebrow').text()).toContain('3 部作品')
    expect(wrapper.find('.shared-hero__desc').text()).toBe('适合周末慢慢看')
    expect(wrapper.find('.shared-hero__owner').text()).toContain('爸爸')

    const cards = wrapper.findAll('.shared-grid .pcard')
    expect(cards).toHaveLength(3)
    expect(cards[0].text()).toContain('电影一')
    expect(cards[0].classes()).toContain('pcard--poster')
    expect(cards[1].classes()).toContain('pcard--square')
    expect(cards[2].classes()).toContain('pcard--tall')
  })

  it('renders owner username fallback, empty description and empty item list', async () => {
    const { wrapper } = await mountView(async () => ({
      collection: makeCollection({
        items: [],
        itemCount: 0,
        description: '',
        owner: { id: 'u2', username: 'bob', displayName: '' },
      }),
    }))
    await flushPromises()
    expect(wrapper.find('.shared-hero__desc').text()).toBe('这个片单还没有描述。')
    expect(wrapper.find('.shared-hero__owner').text()).toContain('bob')
    expect(wrapper.find('.shared-grid').exists()).toBe(false)
    expect(wrapper.find('.shared-state h2').text()).toBe('这个片单暂时是空的')
    expect(wrapper.find('.shared-state p').text()).toContain('等片单主人添加作品')
    expect(wrapper.find('.shared-hero__owner').exists()).toBe(true)
  })

  it('hides owner when absent', async () => {
    const { wrapper } = await mountView(async () => ({
      collection: makeCollection({ owner: undefined, items: [movie], itemCount: 1 }),
    }))
    await flushPromises()
    expect(wrapper.find('.shared-hero__owner').exists()).toBe(false)
    expect(wrapper.findAll('.pcard')).toHaveLength(1)
  })

  it('shows API error details and a link home', async () => {
    const { wrapper } = await mountView(async () => {
      throw new Error('分享已失效')
    })
    await flushPromises()
    expect(wrapper.find('.shared-state h2').text()).toBe('这个分享链接不可用')
    expect(wrapper.find('.shared-state p').text()).toBe('分享已失效')
    expect(wrapper.find('.shared-state a').attributes('href')).toBe('/')
    expect(wrapper.find('.shared-state a').text()).toContain('去拾光看看')
  })

  it('shows fallback message when the collection payload is missing', async () => {
    const { wrapper } = await mountView(async () => ({ collection: null }))
    await flushPromises()
    expect(wrapper.find('.shared-state h2').text()).toBe('这个分享链接不可用')
    expect(wrapper.find('.shared-state p').text()).toBe('片单不存在或分享已被关闭。')
    expect(wrapper.find('.shared-grid').exists()).toBe(false)
  })
})
