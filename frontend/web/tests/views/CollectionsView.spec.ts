import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import CollectionsView from '@/views/CollectionsView.vue'
import { api } from '@/lib/api'
import { useUiStore } from '@/stores/ui'
import type { Collection } from '@/lib/types'
import { freshPinia, makeTestRouter } from '../helpers'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn() }
})

const mockedApi = vi.mocked(api)
let pinia: ReturnType<typeof freshPinia>

const colWithCover: Collection = {
  id: 'c1',
  name: '周末重温',
  description: '经典老片',
  isPublic: false,
  itemCount: 3,
  cover: 'cover-hash',
  items: [],
}
const colNoCover: Collection = {
  id: 'c2',
  name: '治愈动画',
  description: '',
  isPublic: true,
  itemCount: 1,
  cover: null,
  items: [],
}

beforeEach(() => {
  pinia = freshPinia()
  mockedApi.mockReset()
})

async function mountView(initialItems?: { collection?: () => Promise<any> }) {
  const router = await makeTestRouter('/collections')
  const push = vi.spyOn(router, 'push').mockResolvedValue(undefined as any)
  mockedApi.mockImplementation(async (path: string, options?: any) => {
    if (path === '/me/collections' && !options?.method) {
      return initialItems?.collection ? initialItems.collection() : { items: [colWithCover, colNoCover] }
    }
    if (path === '/me/collections' && options?.method === 'POST') {
      return { collection: { ...colWithCover, id: 'c3', name: options.body.name, description: options.body.description } }
    }
    if (path.startsWith('/me/collections/') && options?.method === 'DELETE') {
      return {}
    }
    return {}
  })
  const wrapper = mount(CollectionsView, { global: { plugins: [pinia, router] } })
  return { wrapper, router, push }
}

describe('CollectionsView', () => {
  it('shows loading skeletons then empty state and opens the create form', async () => {
    let resolve!: (v: any) => void
    mockedApi.mockImplementationOnce(() => new Promise((r) => (resolve = r)))
    const router = await makeTestRouter('/collections')
    const wrapper = mount(CollectionsView, { global: { plugins: [pinia, router] } })
    expect(wrapper.findAll('.collection-skeleton')).toHaveLength(4)
    resolve({ items: [] })
    await flushPromises()
    expect(wrapper.find('.collections-empty').exists()).toBe(true)
    expect(wrapper.text()).toContain('还没有片单')

    await wrapper.find('.collections-empty button').trigger('click')
    expect(wrapper.find('.create-card').exists()).toBe(true)
    expect(wrapper.find('.page-head .btn-primary').text()).toContain('取消')
    await wrapper.find('.page-head .btn-primary').trigger('click')
    expect(wrapper.find('.create-card').exists()).toBe(false)
  })

  it('shows load error and retries', async () => {
    const { wrapper } = await mountView({
      collection: () => Promise.reject(new Error('加载失败')),
    })
    await flushPromises()
    expect(wrapper.find('.collections-empty h3').text()).toBe('加载失败')
    expect(wrapper.text()).toContain('加载失败')

    mockedApi.mockResolvedValueOnce({ items: [colWithCover] })
    await wrapper.find('.collections-empty button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.collection-card')).toHaveLength(1)
  })

  it('renders collection cards with covers, gradients and fallbacks and opens them', async () => {
    const { wrapper, push } = await mountView()
    await flushPromises()
    const cards = wrapper.findAll('.collection-card')
    expect(cards).toHaveLength(2)
    expect(cards[0].find('.collection-card__body strong').text()).toBe('周末重温')
    expect(cards[0].find('.collection-card__body p').text()).toBe('经典老片')
    expect(cards[0].find('.collection-card__count').text()).toBe('3 部')
    expect(cards[0].find('img').attributes('src')).toContain('/media/images/cover-hash')
    expect(cards[1].find('img').exists()).toBe(false)
    expect(cards[1].find('.collection-card__glyph').text()).toBe('治愈')
    expect(cards[1].find('.collection-card__body p').text()).toBe('还没有写描述')

    await cards[0].trigger('click')
    expect(push).toHaveBeenCalledWith('/collections/c1')
    await cards[1].trigger('keydown.enter')
    expect(push).toHaveBeenCalledWith('/collections/c2')
  })

  it('creates a collection with validation and handles errors', async () => {
    const { wrapper } = await mountView()
    await flushPromises()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')

    await wrapper.find('.page-head .btn-primary').trigger('click')
    await wrapper.find('.create-card').trigger('submit')
    expect(toastSpy).toHaveBeenCalledWith('请填写片单名称', 'info')
    expect(mockedApi).not.toHaveBeenCalledWith('/me/collections', expect.objectContaining({ method: 'POST' }))

    const inputs = wrapper.findAll('.create-card input')
    await inputs[0].setValue('  新片单  ')
    await inputs[1].setValue(' 描述 ')
    await wrapper.find('.create-card').trigger('submit')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/me/collections', {
      method: 'POST',
      body: { name: '新片单', description: '描述' },
    })
    expect(toastSpy).toHaveBeenCalledWith('片单已创建', 'success')
    expect(wrapper.findAll('.collection-card')).toHaveLength(3)
    expect(wrapper.find('.collection-card strong').text()).toBe('新片单')
    expect(wrapper.find('.create-card').exists()).toBe(false)

    // failure path keeps form open and toasts error
    mockedApi.mockRejectedValueOnce(new Error('创建失败'))
    await wrapper.find('.page-head .btn-primary').trigger('click')
    const inputs2 = wrapper.findAll('.create-card input')
    await inputs2[0].setValue('失败片单')
    await wrapper.find('.create-card').trigger('submit')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('创建失败', 'error')
    expect(wrapper.find('.create-card').exists()).toBe(true)
  })

  it('deletes a collection after confirm and handles cancel/failure', async () => {
    const { wrapper, push } = await mountView()
    await flushPromises()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValueOnce(false)
    await wrapper.find('.collection-card__delete').trigger('click')
    expect(confirmSpy).toHaveBeenCalled()
    expect(wrapper.findAll('.collection-card')).toHaveLength(2)

    confirmSpy.mockReturnValueOnce(true)
    await wrapper.find('.collection-card__delete').trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/me/collections/c1', { method: 'DELETE' })
    expect(wrapper.findAll('.collection-card')).toHaveLength(1)
    expect(wrapper.find('.collection-card strong').text()).toBe('治愈动画')
    expect(toastSpy).toHaveBeenCalledWith('片单已删除', 'success')
    // stop propagation prevented navigation
    expect(push).not.toHaveBeenCalled()

    confirmSpy.mockReturnValueOnce(true)
    mockedApi.mockRejectedValueOnce(new Error('删除失败'))
    await wrapper.find('.collection-card__delete').trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('删除失败', 'error')
    expect(wrapper.findAll('.collection-card')).toHaveLength(1)
  })
})
