import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import CollectionDetailView from '@/views/CollectionDetailView.vue'
import { api } from '@/lib/api'
import { saveBlob } from '@/lib/native'
import { useUiStore } from '@/stores/ui'
import type { Collection, Item } from '@/lib/types'
import { freshPinia, makeTestRouter } from '../helpers'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn() }
})

vi.mock('@/lib/native', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/native')>()
  return {
    ...actual,
    saveBlob: vi.fn((...args: Parameters<typeof actual.saveBlob>) => actual.saveBlob(...args)),
  }
})

const mockedApi = vi.mocked(api)
const mockedSaveBlob = vi.mocked(saveBlob)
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

afterEach(() => {
  vi.useRealTimers()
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
    expect(push).toHaveBeenCalledWith('/play/mu1?collection=c1')
  })

  it('edits collection name and description with validation and error handling', async () => {
    let patched: any = null
    const { wrapper } = await mountView(async (path, options) => {
      if (path === '/me/collections/c1' && !options?.method) return { collection: makeCollection() }
      if (path === '/me/collections/c1' && options?.method === 'PATCH') {
        patched = options.body
        return {
          collection: makeCollection({
            name: options.body.name,
            description: options.body.description,
          }),
        }
      }
      return {}
    })
    await flushPromises()
    await wrapper.get('.collection-hero__actions .btn-ghost').trigger('click')
    const form = wrapper.get('.meta-edit__form')
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    await form.get('input').setValue('  ')
    await form.trigger('submit')
    expect(toastSpy).toHaveBeenCalledWith('片单名称不能为空', 'info')

    const inputs = form.findAll('input')
    await inputs[0].setValue('  新片单名  ')
    await inputs[1].setValue('  新描述  ')
    await form.trigger('submit')
    await flushPromises()
    expect(patched).toEqual({ name: '新片单名', description: '新描述' })
    expect(wrapper.find('.collection-hero h1').text()).toBe('新片单名')
    expect(wrapper.find('.collection-hero__desc').text()).toBe('新描述')
    expect(toastSpy).toHaveBeenCalledWith('片单信息已更新', 'success')
    expect(wrapper.find('.meta-edit').exists()).toBe(false)

    // Cancel closes the inline editor.
    await wrapper.get('.collection-hero__actions .btn-ghost').trigger('click')
    expect(wrapper.find('.meta-edit').exists()).toBe(true)
    await wrapper.findAll('.meta-edit__actions .btn')[1].trigger('click')
    expect(wrapper.find('.meta-edit').exists()).toBe(false)

    // Save failure surfaces the error and keeps the editor open.
    await wrapper.get('.collection-hero__actions .btn-ghost').trigger('click')
    mockedApi.mockRejectedValueOnce(new Error('更新失败'))
    await wrapper.get('.meta-edit__form').trigger('submit')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('更新失败', 'error')
    expect(wrapper.find('.meta-edit').exists()).toBe(true)
  })

  it('ignores stale collection responses after navigating to another collection', async () => {
    let resolveOld!: (value: any) => void
    let resolveNew!: (value: any) => void
    const router = await makeTestRouter('/collections/c1')
    mockedApi.mockImplementation((path: string) => {
      if (path === '/me/collections/c1') return new Promise((resolve) => (resolveOld = resolve))
      if (path === '/me/collections/c2') return new Promise((resolve) => (resolveNew = resolve))
      return Promise.resolve({})
    })
    const wrapper = mount(CollectionDetailView, { global: { plugins: [pinia, router] } })
    await flushPromises()
    await router.push('/collections/c2')
    await flushPromises()
    resolveNew({ collection: makeCollection({ id: 'c2', name: '新片单' }) })
    await flushPromises()
    expect(wrapper.find('.collection-hero h1').text()).toBe('新片单')
    resolveOld({ collection: makeCollection({ id: 'c1', name: '旧片单' }) })
    await flushPromises()
    expect(wrapper.find('.collection-hero h1').text()).toBe('新片单')
  })

  it('does not let a stale mutation overwrite the newly opened collection', async () => {
    let resolveDelete!: (value: any) => void
    const { wrapper, router, push } = await mountView(async (path: string, options?: any) => {
      if (path === '/me/collections/c1' && !options?.method) return { collection: makeCollection() }
      if (path === '/me/collections/c1/items/m1' && options?.method === 'DELETE') {
        return new Promise((resolve) => (resolveDelete = resolve))
      }
      if (path === '/me/collections/c2' && !options?.method) {
        return {
          collection: makeCollection({ id: 'c2', name: '新片单', items: [photo], itemCount: 1 }),
        }
      }
      return {}
    })
    await flushPromises()
    push.mockRestore()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    await wrapper.findAll('.collection-item__remove')[3].trigger('click')
    await router.push('/collections/c2')
    await flushPromises()
    expect(wrapper.find('.collection-hero h1').text()).toBe('新片单')

    resolveDelete({
      collection: makeCollection({ items: [photo, music, short], itemCount: 3 }),
    })
    await flushPromises()
    expect(wrapper.find('.collection-hero h1').text()).toBe('新片单')
    expect(wrapper.findAll('.collection-item')).toHaveLength(1)
    expect(toastSpy).not.toHaveBeenCalledWith('已从片单移除「电影一」', 'success', 1800)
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
    const deleteBtn = wrapper.findAll('.collection-hero__actions .btn-ghost').find((b) => b.text().includes('删除片单'))!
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

  it('toggles the public share link, shows the URL and handles failures/busy state', async () => {
    const base = makeCollection({ shared: false, sharePath: '' })
    const shared = makeCollection({ shared: true, sharePath: '/shared/collections/tok123' })
    let resolvePost!: (v: any) => void
    let pendingPost = false
    const { wrapper } = await mountView(async (path, options) => {
      if (path === '/me/collections/c1' && !options?.method) return { collection: base }
      if (path === '/me/collections/c1/share' && options?.method === 'POST') {
        if (pendingPost) return new Promise((r) => (resolvePost = r))
        return { collection: shared }
      }
      if (path === '/me/collections/c1/share' && options?.method === 'DELETE') {
        return { collection: base }
      }
      return {}
    })
    await flushPromises()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    expect(wrapper.find('.share-row').exists()).toBe(false)

    const shareBtn = wrapper.findAll('.collection-hero__actions button').find((b) => b.text().includes('生成分享链接'))!
    await shareBtn.trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/me/collections/c1/share', { method: 'POST' })
    expect(toastSpy).toHaveBeenCalledWith('分享链接已开启，复制发给朋友吧', 'success', 2200)
    expect(wrapper.find('.share-row__link').text()).toBe(`${window.location.origin}/shared/collections/tok123`)
    const closeShareBtn = wrapper.findAll('.collection-hero__actions button').find((b) => b.text().includes('关闭分享'))!
    expect(closeShareBtn.exists()).toBe(true)

    await closeShareBtn.trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/me/collections/c1/share', { method: 'DELETE' })
    expect(toastSpy).toHaveBeenCalledWith('已关闭分享链接', 'success', 2200)
    expect(wrapper.find('.share-row').exists()).toBe(false)
    expect(wrapper.findAll('.collection-hero__actions button').some((b) => b.text().includes('生成分享链接'))).toBe(true)

    // failure path leaves the button idle and reports the error
    mockedApi.mockRejectedValueOnce(new Error('分享失败'))
    await wrapper.findAll('.collection-hero__actions button').find((b) => b.text().includes('生成分享链接'))!.trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('分享失败', 'error')

    // busy state disables the button and ignores duplicate clicks
    pinia = freshPinia()
    pendingPost = true
    mockedApi.mockReset()
    const busy = await mountView(async (path, options) => {
      if (path === '/me/collections/c1' && !options?.method) return { collection: base }
      if (path === '/me/collections/c1/share' && options?.method === 'POST') {
        return new Promise((r) => (resolvePost = r))
      }
      return {}
    })
    await flushPromises()
    const busyBtn = busy.wrapper.findAll('.collection-hero__actions button').find((b) => b.text().includes('生成分享链接'))!
    await busyBtn.trigger('click')
    await nextTick()
    expect(busyBtn.attributes('disabled')).toBeDefined()
    await busyBtn.trigger('click')
    expect(mockedApi.mock.calls.filter(([p, o]) => p === '/me/collections/c1/share' && o?.method === 'POST')).toHaveLength(1)
    resolvePost({ collection: shared })
    await flushPromises()
    expect(busy.wrapper.find('.share-row__link').exists()).toBe(true)
  })

  it('copies the share link and handles clipboard failures', async () => {
    const shared = makeCollection({ shared: true, sharePath: '/shared/collections/tok123' })
    const { wrapper } = await mountView(async (path) => {
      if (path === '/me/collections/c1') return { collection: shared }
      return {}
    })
    await flushPromises()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined)
    vi.useFakeTimers()

    const copyBtn = wrapper.find('.share-row button')
    await copyBtn.trigger('click')
    await flushPromises()
    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/shared/collections/tok123`)
    expect(toastSpy).toHaveBeenCalledWith('分享链接已复制', 'success', 1600)
    expect(copyBtn.text()).toContain('已复制')
    vi.advanceTimersByTime(1800)
    await flushPromises()
    expect(copyBtn.text()).toContain('复制链接')

    writeText.mockRejectedValueOnce(new Error('denied'))
    await copyBtn.trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('复制失败，请手动复制链接', 'error')
    expect(copyBtn.text()).toContain('复制链接')
  })

  it('invites and removes collaborators for the owner, including validation and errors', async () => {
    const bob = { id: 'u2', username: 'bob', displayName: '朋友' }
    const alice = { id: 'u3', username: 'alice', displayName: '' }
    const base = makeCollection({
      shared: true,
      sharePath: '/shared/collections/tok123',
      collaborators: [bob],
    })
    let resolveAdd!: (v: any) => void
    let deferAdd = false
    const { wrapper } = await mountView(async (path, options) => {
      if (path === '/me/collections/c1' && !options?.method) return { collection: base }
      if (path === '/me/collections/c1/collaborators' && options?.method === 'POST') {
        if (deferAdd) return new Promise((r) => (resolveAdd = r))
        return { collection: { ...base, collaborators: [bob, alice] } }
      }
      if (path === '/me/collections/c1/collaborators/u2' && options?.method === 'DELETE') {
        return { collection: { ...base, collaborators: [] } }
      }
      return {}
    })
    await flushPromises()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')

    expect(wrapper.findAll('.collab-chip')).toHaveLength(1)
    expect(wrapper.find('.collab-chip').text()).toContain('朋友')
    expect(wrapper.find('[aria-label="移除协作者 bob"]').exists()).toBe(true)
    expect(wrapper.find('.collab-form').exists()).toBe(true)

    // blank submission is ignored
    await wrapper.find('.collab-form').trigger('submit')
    expect(mockedApi).not.toHaveBeenCalledWith('/me/collections/c1/collaborators', expect.anything())

    const input = wrapper.find('[aria-label="协作者用户名"]')
    await input.setValue('   ')
    await wrapper.find('.collab-form').trigger('submit')
    expect(mockedApi).not.toHaveBeenCalledWith('/me/collections/c1/collaborators', expect.anything())

    await input.setValue('  alice  ')
    await wrapper.find('.collab-form').trigger('submit')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/me/collections/c1/collaborators', {
      method: 'POST',
      body: { username: 'alice' },
    })
    expect(toastSpy).toHaveBeenCalledWith('已邀请 @alice 协作', 'success', 2000)
    expect(wrapper.findAll('.collab-chip')).toHaveLength(2)
    expect(wrapper.findAll('.collab-chip')[1].text()).toContain('alice')
    expect((input.element as HTMLInputElement).value).toBe('')

    // busy guard while request is in flight
    deferAdd = true
    await input.setValue('alice')
    await wrapper.find('.collab-form').trigger('submit')
    await nextTick()
    await wrapper.find('.collab-form').trigger('submit')
    expect(
      mockedApi.mock.calls.filter(([p, o]) => p === '/me/collections/c1/collaborators' && o?.method === 'POST'),
    ).toHaveLength(2)
    resolveAdd({ collection: { ...base, collaborators: [bob, alice] } })
    await flushPromises()
    deferAdd = false

    // invite failure
    await input.setValue('bad')
    mockedApi.mockRejectedValueOnce(new Error('邀请失败'))
    await wrapper.find('.collab-form').trigger('submit')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('邀请失败', 'error')

    // remove collaborator success and failure
    await wrapper.find('[aria-label="移除协作者 bob"]').trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/me/collections/c1/collaborators/u2', { method: 'DELETE' })
    expect(toastSpy).toHaveBeenCalledWith('已移除协作者', 'info', 1600)
    expect(wrapper.find('[aria-label="移除协作者 bob"]').exists()).toBe(false)
    expect(wrapper.find('.muted').text()).toContain('还没有协作者')

    // restore a chip to test failure path
    pinia = freshPinia()
    mockedApi.mockReset()
    const removeFail = await mountView(async (path, options) => {
      if (path === '/me/collections/c1' && !options?.method) {
        return { collection: makeCollection({ collaborators: [bob] }) }
      }
      if (path.includes('/collaborators/') && options?.method === 'DELETE') {
        throw new Error('移除失败')
      }
      return {}
    })
    await flushPromises()
    const ui2 = useUiStore(pinia)
    const toastSpy2 = vi.spyOn(ui2, 'toast')
    await removeFail.wrapper.find('[aria-label="移除协作者 bob"]').trigger('click')
    await flushPromises()
    expect(toastSpy2).toHaveBeenCalledWith('移除失败', 'error')
    expect(removeFail.wrapper.findAll('.collab-chip')).toHaveLength(1)
  })

  it('hides owner-only sharing and collaborator controls from editors', async () => {
    const bob = { id: 'u2', username: 'bob', displayName: '朋友' }
    const editorCollection = makeCollection({
      role: 'editor',
      shared: true,
      sharePath: '/shared/collections/tok123',
      collaborators: [bob],
    })
    const { wrapper } = await mountView(async (path) => {
      if (path === '/me/collections/c1') return { collection: editorCollection }
      return {}
    })
    await flushPromises()
    expect(wrapper.find('.share-row__link').text()).toContain('/shared/collections/tok123')
    expect(wrapper.find('.collab-row').exists()).toBe(true)
    expect(wrapper.findAll('.collab-chip')).toHaveLength(1)
    expect(wrapper.find('.collab-form').exists()).toBe(false)
    expect(wrapper.find('[aria-label="移除协作者 bob"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('生成分享链接')
    expect(wrapper.text()).not.toContain('关闭分享')
    expect(wrapper.text()).not.toContain('删除片单')
    expect(wrapper.text()).toContain('导出 JSON')

    pinia = freshPinia()
    mockedApi.mockReset()
    const editorNoCollab = await mountView(async (path) => {
      if (path === '/me/collections/c1') {
        return { collection: makeCollection({ role: 'editor', shared: true, sharePath: '/shared/collections/x', collaborators: [] }) }
      }
      return {}
    })
    await flushPromises()
    expect(editorNoCollab.wrapper.find('.collab-row').exists()).toBe(false)
  })

  it('exports the collection to a JSON blob download and handles errors', async () => {
    const collection = makeCollection()
    let resolveExport!: (v: any) => void
    let deferExport = false
    const { wrapper } = await mountView(async (path, options) => {
      if (path === '/me/collections/c1' && !options?.method) return { collection }
      if (path === '/me/collections/c1/export') {
        if (deferExport) return new Promise((r) => (resolveExport = r))
        return { name: collection.name, items: [{ id: 'm1' }] }
      }
      return {}
    })
    await flushPromises()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const createUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:export-url')
    const revokeUrl = vi.spyOn(URL, 'revokeObjectURL')
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    const anchors: HTMLAnchorElement[] = []
    const originalCreate = document.createElement.bind(document)
    vi.spyOn(document, 'createElement').mockImplementation(((tag: string, options?: any) => {
      const element = originalCreate(tag, options)
      if (String(tag).toLowerCase() === 'a') anchors.push(element as HTMLAnchorElement)
      return element
    }) as any)

    const exportBtn = () => wrapper.findAll('.collection-hero__actions button').find((b) => b.text().includes('导出'))!
    await exportBtn().trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/me/collections/c1/export')
    expect(createUrl).toHaveBeenCalledTimes(1)
    const blob = createUrl.mock.calls[0][0] as Blob
    expect(blob).toBeInstanceOf(Blob)
    expect(blob.type).toBe('application/json')
    expect(anchors).toHaveLength(1)
    expect(anchors[0].getAttribute('href')).toBe('blob:export-url')
    expect(anchors[0].getAttribute('download')).toBe('我的片单.solune.json')
    expect(clickSpy).toHaveBeenCalledTimes(1)
    expect(document.body.contains(anchors[0])).toBe(false)
    expect(revokeUrl).not.toHaveBeenCalled()
    expect(toastSpy).toHaveBeenCalledWith('片单已导出为 JSON', 'success', 2000)
    expect(exportBtn().text()).toContain('导出 JSON')
    expect((exportBtn().element as HTMLButtonElement).disabled).toBe(false)

    // pending state disables the export button
    deferExport = true
    await exportBtn().trigger('click')
    await nextTick()
    expect(exportBtn().text()).toContain('导出中')
    expect((exportBtn().element as HTMLButtonElement).disabled).toBe(true)
    resolveExport({ name: 'x' })
    await flushPromises()
    expect(exportBtn().text()).toContain('导出 JSON')

    // failure path
    deferExport = false
    mockedApi.mockRejectedValueOnce(new Error('导出失败'))
    await exportBtn().trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('导出失败', 'error')
    expect((exportBtn().element as HTMLButtonElement).disabled).toBe(false)
  })

  it('shows an info toast when the native save dialog is cancelled', async () => {
    mockedSaveBlob.mockResolvedValueOnce('cancelled')
    const { wrapper } = await mountView(async (path: string) => {
      if (path === '/me/collections/c1') return { collection: makeCollection() }
      if (path === '/me/collections/c1/export') return { name: '我的片单', items: [] }
      return {}
    })
    await flushPromises()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const exportBtn = wrapper.findAll('.collection-hero__actions button').find((b) => b.text().includes('导出'))!
    await exportBtn.trigger('click')
    await flushPromises()
    expect(mockedSaveBlob).toHaveBeenCalledWith('我的片单.solune.json', 'application/json', expect.any(Blob))
    expect(toastSpy).toHaveBeenCalledWith('已取消保存', 'info', 2000)
  })

  it('ignores duplicate delete clicks while the delete request is pending', async () => {
    let resolveDelete!: (v: any) => void
    const { wrapper, push } = await mountView(async (path: string, options?: any) => {
      if (path === '/me/collections/c1' && !options?.method) return { collection: makeCollection() }
      if (path === '/me/collections/c1' && options?.method === 'DELETE') {
        return new Promise((r) => (resolveDelete = r))
      }
      return {}
    })
    await flushPromises()
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const deleteBtn = wrapper.findAll('.collection-hero__actions button').find((b) => b.text().includes('删除片单'))!
    await deleteBtn.trigger('click')
    await nextTick()
    expect(deleteBtn.attributes('disabled')).toBeDefined()
    expect(deleteBtn.text()).toContain('删除中')
    await deleteBtn.trigger('click')
    expect(
      mockedApi.mock.calls.filter(
        ([path, options]) => path === '/me/collections/c1' && options?.method === 'DELETE',
      ),
    ).toHaveLength(1)
    resolveDelete({ ok: true })
    await flushPromises()
    expect(push).toHaveBeenCalledWith('/collections')
    confirmSpy.mockRestore()
  })
})
