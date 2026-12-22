import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import CollectionDetailView from '@/views/CollectionDetailView.vue'
import { api } from '@/lib/api'
import { useUiStore } from '@/stores/ui'
import type { Collection, Item } from '@/lib/types'
import { freshPinia, makeTestRouter } from '../helpers'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn() }
})

const mockedApi = vi.mocked(api)
let pinia: ReturnType<typeof freshPinia>

const movie: Item = { id: 'm1', kind: 'movie', title: '电影一' }
const music: Item = { id: 'mu1', kind: 'music', title: '专辑一' }
const photo: Item = { id: 'p1', kind: 'photo', title: '相册一' }
const short: Item = { id: 's1', kind: 'short_video', title: '短视频一' }

function makeCollection(overrides: Partial<Collection> = {}): Collection {
  return {
    id: 'c1',
    name: '我的片单',
    description: '片单描述',
    isPublic: false,
    itemCount: 4,
    items: [photo, music, short, movie],
    ...overrides,
  }
}

beforeEach(() => {
  pinia = freshPinia()
  mockedApi.mockReset()
})

async function mountView(apiImpl?: (path: string, options?: any) => Promise<any>) {
  const router = await makeTestRouter('/collections/c1')
  const push = vi.spyOn(router, 'push').mockResolvedValue(undefined as any)
  const collection = makeCollection()
  mockedApi.mockImplementation(
    apiImpl ||
      (async (path: string, options?: any) => {
        if (path === '/me/collections/c1' && !options?.method) return { collection }
        if (path === '/me/collections/c1/items/m1' && options?.method === 'DELETE') {
          return { collection: { ...collection, items: [photo, music, short], itemCount: 3 } }
        }
        return {}
      }),
  )
  const wrapper = mount(CollectionDetailView, { global: { plugins: [pinia, router] } })
  return { wrapper, router, push }
}

describe('CollectionDetailView', () => {
  it('shows loading skeleton and then renders collection details', async () => {
    let resolve!: (v: any) => void
    mockedApi.mockImplementationOnce(() => new Promise((r) => (resolve = r)))
    const router = await makeTestRouter('/collections/c1')
    const push = vi.spyOn(router, 'push').mockResolvedValue(undefined as any)
    const wrapper = mount(CollectionDetailView, { global: { plugins: [pinia, router] } })
    expect(wrapper.find('.detail-skeleton').exists()).toBe(true)
    resolve({ collection: makeCollection() })
    await flushPromises()
    expect(wrapper.find('.collection-hero h1').text()).toBe('我的片单')
    expect(wrapper.find('.collection-hero__desc').text()).toBe('片单描述')
    expect(wrapper.find('.collection-hero__eyebrow').text()).toContain('4 部作品')
    expect(wrapper.findAll('.collection-item')).toHaveLength(4)
    expect(wrapper.find('.collection-hero__actions .btn-primary').text()).toContain('播放全部')

    await wrapper.find('.back-btn').trigger('click')
    expect(push).toHaveBeenCalledWith('/collections')
  })

  it('shows error/not-found states', async () => {
    const errorCase = await mountView(async () => {
      throw new Error('不存在')
    })
    await flushPromises()
    expect(errorCase.wrapper.find('.collection-empty h3').text()).toBe('片单不存在')
    expect(errorCase.wrapper.text()).toContain('不存在')
    expect(errorCase.wrapper.find('.collection-empty a').attributes('href')).toBe('/collections')

    pinia = freshPinia()
    const emptyCase = await mountView(async () => ({ collection: null }))
    await flushPromises()
    expect(emptyCase.wrapper.text()).toContain('这个片单可能已被删除。')
  })

  it('renders empty collection with fallback description and no play button', async () => {
    const collection = makeCollection({ items: [], itemCount: 0, description: '' })
    const { wrapper } = await mountView(async () => ({ collection }))
    await flushPromises()
    expect(wrapper.find('.collection-hero__desc').text()).toBe('这个片单还没有描述。')
    expect(wrapper.find('.collection-hero__actions .btn-primary').exists()).toBe(false)
    expect(wrapper.find('.collection-item').exists()).toBe(false)
    expect(wrapper.text()).toContain('这个片单还是空的')
    expect(wrapper.find('.collection-empty a').attributes('href')).toBe('/')
  })

  it('plays the first non-photo item', async () => {
    const { wrapper, push } = await mountView()
    await flushPromises()
    await wrapper.find('.collection-hero__actions .btn-primary').trigger('click')
    expect(push).toHaveBeenCalledWith('/play/mu1')
  })

  it('has no play button when all items are photos', async () => {
    const collection = makeCollection({ items: [photo, { id: 'p2', kind: 'photo.image', title: '图' }], itemCount: 2 })
    const { wrapper } = await mountView(async () => ({ collection }))
    await flushPromises()
    expect(wrapper.find('.collection-hero__actions .btn-primary').exists()).toBe(false)
  })

  it('removes an item from the collection and handles failure/busy state', async () => {
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    let resolveDelete!: (v: any) => void
    const { wrapper } = await mountView(async (path, options) => {
      if (path === '/me/collections/c1') return { collection: makeCollection() }
      if (options?.method === 'DELETE') {
        return new Promise((r) => (resolveDelete = r))
      }
      return {}
    })
    await flushPromises()
    const removeButtons = wrapper.findAll('.collection-item__remove')
    expect(removeButtons).toHaveLength(4)
    await removeButtons[3].trigger('click')
    expect(removeButtons[3].attributes('disabled')).toBeDefined()
    resolveDelete({
      collection: makeCollection({ items: [photo, music, short], itemCount: 3 }),
    })
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('已从片单移除「电影一」', 'success', 1800)
    expect(wrapper.findAll('.collection-item')).toHaveLength(3)

    // failure path
    mockedApi.mockRejectedValueOnce(new Error('移除失败'))
    await wrapper.find('.collection-item__remove').trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('移除失败', 'error')
    expect(wrapper.findAll('.collection-item')).toHaveLength(3)
  })

  it('deletes the collection after confirmation and handles cancel/failure', async () => {
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const { wrapper, push } = await mountView()
    await flushPromises()
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValueOnce(false)
    const deleteBtn = wrapper.find('.collection-hero__actions .btn-ghost')
    await deleteBtn.trigger('click')
    expect(confirmSpy).toHaveBeenCalled()
    expect(push).not.toHaveBeenCalled()

    confirmSpy.mockReturnValueOnce(true)
    await deleteBtn.trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/me/collections/c1', { method: 'DELETE' })
    expect(toastSpy).toHaveBeenCalledWith('片单已删除', 'success')
    expect(push).toHaveBeenCalledWith('/collections')

    // failure path
    push.mockClear()
    confirmSpy.mockReturnValueOnce(true)
    mockedApi.mockRejectedValueOnce(new Error('删除失败'))
    await deleteBtn.trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('删除失败', 'error')
    expect(push).not.toHaveBeenCalled()
  })
})
