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

  it('clears a stale load error after creating a collection', async () => {
    mockedApi.mockImplementation(async (path: string, options?: any) => {
      if (path === '/me/collections' && !options?.method) throw new Error('片单加载失败')
      if (path === '/me/collections' && options?.method === 'POST') {
        return {
          collection: { ...colWithCover, id: 'fresh', name: options.body.name, description: options.body.description },
        }
      }
      return {}
    })
    const router = await makeTestRouter('/collections')
    const wrapper = mount(CollectionsView, { global: { plugins: [pinia, router] } })
    await flushPromises()
    expect(wrapper.find('.collections-empty h3').text()).toBe('加载失败')

    await wrapper.find('.page-head .btn-primary').trigger('click')
    await wrapper.find('.create-card input').setValue('错误后新建')
    await wrapper.find('.create-card').trigger('submit')
    await flushPromises()
    expect(wrapper.find('.collections-empty').exists()).toBe(false)
    expect(wrapper.find('.collection-card strong').text()).toBe('错误后新建')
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
    // pressing Enter on the nested delete button must not trigger the card's link handler
    const deleteBtn = wrapper.find('.collection-card__delete')
    await deleteBtn.trigger('keydown', { key: 'Enter' })
    expect(push).not.toHaveBeenCalled()

    confirmSpy.mockReturnValueOnce(true)
    mockedApi.mockRejectedValueOnce(new Error('删除失败'))
    await wrapper.find('.collection-card__delete').trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('删除失败', 'error')
    expect(wrapper.findAll('.collection-card')).toHaveLength(1)
  })

  it('prevents duplicate delete submissions while a deletion is pending', async () => {
    let resolveDelete!: (v: any) => void
    const { wrapper } = await mountView()
    await flushPromises()
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const defaultImpl = mockedApi.getMockImplementation()!
    mockedApi.mockImplementation((path: string, options?: any) => {
      if (path === '/me/collections/c1' && options?.method === 'DELETE') {
        return new Promise((r) => (resolveDelete = r)) as any
      }
      return defaultImpl(path, options)
    })

    const firstDelete = wrapper.findAll('.collection-card__delete')[0]
    await firstDelete.trigger('click')
    expect(firstDelete.attributes('disabled')).toBeDefined()
    expect(wrapper.findAll('.collection-card__delete').every((b) => b.attributes('disabled') !== undefined)).toBe(true)
    // Second click / other card click while pending must not issue another DELETE.
    await wrapper.findAll('.collection-card__delete')[0].trigger('click')
    await wrapper.findAll('.collection-card__delete')[1].trigger('click')
    const deleteCalls = () =>
      mockedApi.mock.calls.filter(([, options]) => options?.method === 'DELETE')
    expect(deleteCalls()).toHaveLength(1)
    for (const [, options] of deleteCalls()) {
      expect(options).toEqual({ method: 'DELETE' })
    }
    expect(wrapper.findAll('.collection-card')).toHaveLength(2)

    resolveDelete({})
    await flushPromises()
    expect(wrapper.findAll('.collection-card')).toHaveLength(1)
    expect(wrapper.find('.collection-card strong').text()).toBe('治愈动画')
    expect(wrapper.find('.collection-card__delete').attributes('disabled')).toBeUndefined()
  })

  it('shows collaborator and shared badges on cards', async () => {
    const { wrapper } = await mountView({
      collection: async () => ({
        items: [
          { ...colWithCover, id: 'e1', role: 'editor', shared: true },
          { ...colNoCover, id: 's1', role: 'owner', shared: true },
          { ...colWithCover, id: 'o1', role: 'owner', shared: false },
        ],
      }),
    })
    await flushPromises()
    const badges = wrapper.findAll('.collection-card__badge')
    expect(badges.map((b) => b.text())).toEqual(['协作', '已分享'])
    expect(wrapper.findAll('.collection-card')[0].find('.collection-card__delete').exists()).toBe(false)
    expect(wrapper.findAll('.collection-card')[1].find('.collection-card__delete').exists()).toBe(true)
    expect(wrapper.findAll('.collection-card')[2].find('.collection-card__badge').exists()).toBe(false)
  })

  it('opens the file picker, imports a JSON collection and falls back to the filename', async () => {
    const { wrapper } = await mountView()
    await flushPromises()
    const input = wrapper.find('.import-input')
    const inputEl = input.element as HTMLInputElement
    const clickSpy = vi.spyOn(inputEl, 'click').mockImplementation(() => {})
    const importBtn = wrapper.findAll('.page-head__actions button').find((b) => b.text().includes('导入片单'))!
    await importBtn.trigger('click')
    expect(clickSpy).toHaveBeenCalled()

    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    let resolveText!: (v: string) => void
    const deferredFile = {
      name: 'deferred.json',
      text: vi.fn(
        () =>
          new Promise<string>((r) => {
            resolveText = r
          }),
      ),
    }
    Object.defineProperty(inputEl, 'files', { configurable: true, value: [deferredFile] })
    await input.trigger('change')
    await flushPromises()
    expect(importBtn.text()).toContain('导入中')
    expect((importBtn.element as HTMLButtonElement).disabled).toBe(true)
    // picker is ignored while importing
    await importBtn.trigger('click')
    expect(clickSpy).toHaveBeenCalledTimes(1)
    mockedApi.mockImplementationOnce(async () => ({
      collection: { ...colWithCover, id: 'c9', name: '延迟导入', itemCount: 2 },
      matched: 2,
      itemsTotal: 3,
    }))
    resolveText(JSON.stringify({ name: '延迟导入', description: '导入描述', items: [{ id: 'x1' }] }))
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/me/collections/import', {
      method: 'POST',
      body: { name: '延迟导入', description: '导入描述', items: [{ id: 'x1' }] },
    })
    expect(toastSpy).toHaveBeenCalledWith('已导入片单「延迟导入」，匹配 2/3 部作品', 'success', 2600)
    expect(wrapper.findAll('.collection-card')).toHaveLength(3)
    expect(wrapper.find('.collection-card strong').text()).toBe('延迟导入')
    expect(importBtn.text()).toContain('导入片单')
    expect((importBtn.element as HTMLButtonElement).disabled).toBe(false)

    // Payload without name/description/items uses file name and empty fallbacks.
    const fallbackFile = { name: 'backup.json', text: vi.fn(async () => JSON.stringify({})) }
    Object.defineProperty(inputEl, 'files', { configurable: true, value: [fallbackFile] })
    mockedApi.mockImplementationOnce(async () => ({
      collection: { ...colWithCover, id: 'c10', name: 'backup', itemCount: 0 },
      matched: 0,
      itemsTotal: 0,
    }))
    await input.trigger('change')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/me/collections/import', {
      method: 'POST',
      body: { name: 'backup', description: '', items: [] },
    })
    expect(toastSpy).toHaveBeenCalledWith('已导入片单「backup」，匹配 0/0 部作品', 'success', 2600)
    expect(wrapper.findAll('.collection-card')).toHaveLength(4)

    // No selected file is ignored.
    Object.defineProperty(inputEl, 'files', { configurable: true, value: [] })
    const callsBefore = mockedApi.mock.calls.length
    await input.trigger('change')
    expect(mockedApi.mock.calls.length).toBe(callsBefore)
  })

  it('rejects oversized import files without reading them', async () => {
    const { wrapper } = await mountView()
    await flushPromises()
    const input = wrapper.find('.import-input')
    const inputEl = input.element as HTMLInputElement
    const hugeFile = {
      name: 'huge.json',
      size: 6 * 1024 * 1024,
      text: vi.fn(async () => '{}'),
    }
    Object.defineProperty(inputEl, 'files', { configurable: true, value: [hugeFile] })
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    await input.trigger('change')
    await flushPromises()
    expect(hugeFile.text).not.toHaveBeenCalled()
    expect(toastSpy).toHaveBeenCalledWith('片单文件不能超过 5 MB', 'error')
    expect(mockedApi).not.toHaveBeenCalledWith('/me/collections/import', expect.anything())
    expect(wrapper.findAll('.collection-card')).toHaveLength(2)
  })

  it('ignores duplicate create submissions while the first request is pending', async () => {
    const { wrapper } = await mountView()
    await flushPromises()
    let resolveCreate!: (value: any) => void
    mockedApi.mockImplementationOnce(() => new Promise((resolve) => (resolveCreate = resolve)))
    await wrapper.find('.page-head .btn-primary').trigger('click')
    const input = wrapper.find('.create-card input')
    await input.setValue('防重复片单')
    await wrapper.find('.create-card').trigger('submit')
    await wrapper.find('.create-card').trigger('submit')
    const postCalls = mockedApi.mock.calls.filter(
      ([path, options]) => path === '/me/collections' && options?.method === 'POST',
    )
    expect(postCalls).toHaveLength(1)
    resolveCreate({
      collection: { ...colWithCover, id: 'c-new', name: '防重复片单', itemCount: 0, items: [] },
    })
    await flushPromises()
    expect(wrapper.findAll('.collection-card')).toHaveLength(3)
    expect(wrapper.findAll('.collection-card strong')[0].text()).toBe('防重复片单')
  })

  it('ignores a stale initial list response that resolves after an import', async () => {
    let resolveLoad!: (value: any) => void
    mockedApi.mockImplementation((path: string, options?: any) => {
      if (path === '/me/collections' && !options?.method) {
        return new Promise((resolve) => {
          resolveLoad = resolve
        }) as any
      }
      if (path === '/me/collections/import' && options?.method === 'POST') {
        return Promise.resolve({
          collection: { ...colWithCover, id: 'c-stale', name: '导入片单', itemCount: 1 },
          matched: 1,
          itemsTotal: 1,
        })
      }
      return Promise.resolve({})
    })
    const router = await makeTestRouter('/collections')
    const wrapper = mount(CollectionsView, { global: { plugins: [pinia, router] } })
    expect(wrapper.findAll('.collection-skeleton')).toHaveLength(4)

    const input = wrapper.find('.import-input')
    const inputEl = input.element as HTMLInputElement
    Object.defineProperty(inputEl, 'files', {
      configurable: true,
      value: [{ name: 'import.json', text: vi.fn(async () => JSON.stringify({ name: '导入片单' })) }],
    })
    await input.trigger('change')
    await flushPromises()
    expect(wrapper.findAll('.collection-card')).toHaveLength(1)
    expect(wrapper.find('.collection-card strong').text()).toBe('导入片单')

    resolveLoad({ items: [colWithCover, colNoCover] })
    await flushPromises()
    expect(wrapper.findAll('.collection-card')).toHaveLength(1)
    expect(wrapper.find('.collection-card strong').text()).toBe('导入片单')
  })

  it('reports invalid JSON and import API failures', async () => {
    const { wrapper } = await mountView()
    await flushPromises()
    const input = wrapper.find('.import-input')
    const inputEl = input.element as HTMLInputElement
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const importBtn = () => wrapper.findAll('.page-head__actions button').find((b) => b.text().includes('导入'))!

    Object.defineProperty(inputEl, 'files', {
      configurable: true,
      value: [{ name: 'bad.json', text: vi.fn(async () => 'not-json') }],
    })
    await input.trigger('change')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('无法解析片单文件，请选择由拾光导出的 JSON', 'error')
    expect(mockedApi).not.toHaveBeenCalledWith('/me/collections/import', expect.anything())
    expect(importBtn().text()).toContain('导入片单')

    // Reader failure is treated as an invalid file as well.
    Object.defineProperty(inputEl, 'files', {
      configurable: true,
      value: [{ name: 'unreadable.json', text: vi.fn(async () => Promise.reject(new Error('read failed'))) }],
    })
    await input.trigger('change')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('无法解析片单文件，请选择由拾光导出的 JSON', 'error')

    // Non-object JSON payloads and invalid field types are rejected before calling the API.
    for (const invalid of ['[]', 'null', '{"items":"oops"}', '{"name":123}']) {
      Object.defineProperty(inputEl, 'files', {
        configurable: true,
        value: [{ name: 'shape.json', text: vi.fn(async () => invalid) }],
      })
      await input.trigger('change')
      await flushPromises()
    }
    expect(toastSpy.mock.calls.filter(([message]) => message === '无法解析片单文件，请选择由拾光导出的 JSON')).toHaveLength(6)
    expect(mockedApi).not.toHaveBeenCalledWith('/me/collections/import', expect.anything())

    // Valid JSON but import endpoint failure
    Object.defineProperty(inputEl, 'files', {
      configurable: true,
      value: [{ name: 'good.json', text: vi.fn(async () => JSON.stringify({ name: '失败片单' })) }],
    })
    mockedApi.mockRejectedValueOnce(new Error('导入失败'))
    await input.trigger('change')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('导入失败', 'error')
    expect(wrapper.findAll('.collection-card')).toHaveLength(2)
    expect(importBtn().text()).toContain('导入片单')
  })
})
