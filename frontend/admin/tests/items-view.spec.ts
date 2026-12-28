import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

vi.mock('naive-ui', () => import('./helpers/naive-mock'))
vi.mock('@/lib/api', () => import('./helpers/api-mock'))
vi.mock('@/ui', () => import('./helpers/ui-mock'))

import { api } from '@/lib/api'
import { message } from '@/ui'
import ItemsView from '@/views/ItemsView.vue'

const mockApi = vi.mocked(api)

function mountView() {
  return mount(ItemsView)
}

function buttonWithText(root: { findAll: (selector: string) => any[] }, text: string) {
  const button = root.findAll('button').find((b) => b.text().includes(text))
  if (!button) throw new Error(`button not found: ${text}`)
  return button
}

const items = [
  {
    id: 'abcdefgh1234',
    title: '让子弹飞',
    originalTitle: 'Let the Bullets Fly',
    kind: 'movie',
    year: 2010,
    rating: 8.8,
    ageRating: 16,
    status: 'ready',
    genres: ['剧情', '动作'],
    tags: ['经典'],
    locked: ['title'],
    overview: '民国故事',
  },
  {
    id: 'bbbbbbbb9999',
    title: '待确认剧集',
    originalTitle: '',
    kind: 'unknown_kind',
    year: null,
    rating: null,
    status: 'needs_review',
  },
  { id: 'cccccccc', title: '', kind: 'series', year: null, rating: 0, status: 'discovered' },
  { id: 'dddddddd', title: '专辑', kind: 'music', status: 'matched' },
  { id: 'eeeeeeee', title: '照片', kind: 'photo', status: 'pending' },
  { id: 'ffffffff', title: '季', kind: 'series.season', status: 'weird' },
]

describe('ItemsView.vue', () => {
  beforeEach(() => {
    mockApi.mockReset()
    vi.mocked(message.success).mockClear()
    vi.mocked(message.error).mockClear()
    vi.mocked(message.warning).mockClear()
  })

  it('loads and renders items table with statuses, ratings and pagination', async () => {
    let resolveLoad!: (value: any) => void
    mockApi.mockImplementationOnce(() => new Promise((resolve) => (resolveLoad = resolve)))
    mockApi.mockResolvedValue({ items, total: 30 })
    const wrapper = mountView()
    expect(wrapper.find('.n-data-table').attributes('data-loading')).toBe('true')

    resolveLoad({ items, total: 30 })
    await flushPromises()

    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(6)
    expect(wrapper.text()).toContain('让子弹飞')
    expect(wrapper.text()).toContain('Let the Bullets Fly')
    expect(wrapper.text()).toContain('abcdefgh…')
    expect(wrapper.text()).toContain('电影')
    expect(wrapper.text()).toContain('unknown_kind')
    expect(wrapper.text()).toContain('★ 8.8')
    expect(wrapper.text()).toContain('待确认')
    expect(wrapper.text()).toContain('已就绪')
    expect(wrapper.text()).toContain('已发现')
    expect(wrapper.text()).toContain('已匹配')
    expect(wrapper.text()).toContain('处理中')
    expect(wrapper.text()).toContain('weird')
    expect(wrapper.text()).toContain('共 30 个条目')
    expect(wrapper.text()).toContain('第 1 / 2 页')
    expect(wrapper.text()).toContain('用户侧')

    const [prev, next] = wrapper.findAll('.pager button')
    expect(prev.attributes('disabled')).toBeDefined()
    expect(next.attributes('disabled')).toBeUndefined()
    await next.trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenLastCalledWith('/admin/items', {
      query: { q: undefined, status: undefined, page: 2, page_size: 15 },
    })
    expect(wrapper.text()).toContain('第 2 / 2 页')
    const pagerButtons = wrapper.findAll('.pager button')
    expect(pagerButtons[1].attributes('disabled')).toBeDefined()
    await pagerButtons[0].trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('第 1 / 2 页')
  })

  it('shows 1/1 pagination and disables both buttons when there are no items', async () => {
    mockApi.mockResolvedValue({ items: [], total: 0 })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain('第 1 / 1 页')
    for (const button of wrapper.findAll('.pager button')) {
      expect(button.attributes('disabled')).toBeDefined()
    }
  })

  it('keeps the current page and rows when a pager request fails', async () => {
    mockApi.mockResolvedValueOnce({ items, total: 30 })
    const wrapper = mountView()
    await flushPromises()
    mockApi.mockRejectedValueOnce(new Error('翻页失败'))
    const next = wrapper.findAll('.pager button')[1]
    await next.trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('翻页失败')
    expect(wrapper.text()).toContain('第 1 / 2 页')
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(6)

    mockApi.mockResolvedValueOnce({ items, total: 30 })
    await wrapper.findAll('.pager button')[1].trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('第 2 / 2 页')
  })

  it('searches, filters by status, resets filters and refreshes', async () => {
    mockApi.mockResolvedValue({ items, total: 6 })
    const wrapper = mountView()
    await flushPromises()

    const searchInput = wrapper.find('.filters input')
    await searchInput.setValue('  子弹 ')
    await buttonWithText(wrapper.find('.filters'), '搜索').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenLastCalledWith('/admin/items', {
      query: { q: '子弹', status: undefined, page: 1, page_size: 15 },
    })

    await wrapper.find('.filters select').setValue('ready')
    await flushPromises()
    expect(mockApi).toHaveBeenLastCalledWith('/admin/items', {
      query: { q: '子弹', status: 'ready', page: 1, page_size: 15 },
    })

    await searchInput.setValue('other')
    await searchInput.trigger('keyup.enter')
    await flushPromises()
    expect(mockApi).toHaveBeenLastCalledWith('/admin/items', {
      query: { q: 'other', status: 'ready', page: 1, page_size: 15 },
    })

    await buttonWithText(wrapper.find('.filters'), '重置').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenLastCalledWith('/admin/items', {
      query: { q: undefined, status: undefined, page: 1, page_size: 15 },
    })

    await buttonWithText(wrapper.find('.page-head'), '刷新').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(6)
  })

  it('reports load failure via message.error and shows a retry panel', async () => {
    mockApi.mockRejectedValueOnce(new Error('列表加载失败')).mockResolvedValueOnce({ items, total: 6 })
    const wrapper = mountView()
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('列表加载失败')
    expect(wrapper.text()).toContain('列表加载失败')
    expect(wrapper.find('.n-data-table').exists()).toBe(false)
    await wrapper.find('.panel button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(6)
  })

  it('keeps existing rows when a later refresh fails', async () => {
    mockApi.mockResolvedValueOnce({ items, total: 6 }).mockRejectedValueOnce(new Error('刷新失败'))
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(6)
    await buttonWithText(wrapper.find('.page-head'), '刷新').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('刷新失败')
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(6)
  })

  it('opens edit modal, validates title and saves changes', async () => {
    let patchBody: any
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/items' && (!options.method || options.method === 'GET')) {
        return { items, total: 6 }
      }
      if (options.method === 'PATCH') {
        patchBody = options.body
        return {}
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    const firstRow = wrapper.findAll('.n-data-table-row')[0]
    await buttonWithText(firstRow, '编辑').trigger('click')
    expect(wrapper.find('.n-modal-title').text()).toContain('让子弹飞')
    expect(wrapper.findAll('.n-checkbox')).toHaveLength(9)
    const textInputs = wrapper.findAll('.n-modal input[type="text"]')
    expect((textInputs[0].element as HTMLInputElement).value).toBe('让子弹飞')
    expect((textInputs[1].element as HTMLInputElement).value).toBe('Let the Bullets Fly')
    expect((textInputs[2].element as HTMLInputElement).value).toBe('剧情，动作')
    expect((textInputs[3].element as HTMLInputElement).value).toBe('经典')
    const numberInputs = wrapper.findAll('.n-modal input[type="number"]')
    expect(numberInputs).toHaveLength(2)
    expect((numberInputs[0].element as HTMLInputElement).value).toBe('2010')
    expect((numberInputs[1].element as HTMLInputElement).value).toBe('16')

    await textInputs[0].setValue('   ')
    await buttonWithText(wrapper.find('.n-modal-footer'), '保存修改').trigger('click')
    expect(message.warning).toHaveBeenCalledWith('标题不能为空')
    expect(patchBody).toBeUndefined()

    await textInputs[0].setValue(' 新标题 ')
    await textInputs[1].setValue(' New Title ')
    await textInputs[2].setValue('剧情， 喜剧,动作 ,')
    await textInputs[3].setValue('a,b, ')
    await numberInputs[0].setValue('2011')
    await numberInputs[1].setValue('18')
    await wrapper.find('.n-modal textarea').setValue('新简介')
    await buttonWithText(wrapper.find('.n-modal-footer'), '保存修改').trigger('click')
    await flushPromises()

    expect(patchBody).toEqual({
      title: '新标题',
      originalTitle: 'New Title',
      year: 2011,
      overview: '新简介',
      genres: ['剧情', '喜剧', '动作'],
      tags: ['a', 'b'],
      locked: ['title'],
      ageRating: 18,
    })
    expect(message.success).toHaveBeenCalledWith('条目信息已更新，搜索索引已同步')
    expect(wrapper.find('.n-modal').exists()).toBe(false)
  })

  it('handles edit defaults and save failure', async () => {
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/items' && (!options.method || options.method === 'GET')) {
        return { items, total: 6 }
      }
      if (options.method === 'PATCH') throw new Error('保存失败')
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    const secondRow = wrapper.findAll('.n-data-table-row')[1]
    await buttonWithText(secondRow, '编辑').trigger('click')
    const textInputs = wrapper.findAll('.n-modal input[type="text"]')
    expect((textInputs[2].element as HTMLInputElement).value).toBe('')
    const numberInputs = wrapper.findAll('.n-modal input[type="number"]')
    expect((numberInputs[0].element as HTMLInputElement).value).toBe('')
    expect((numberInputs[1].element as HTMLInputElement).value).toBe('0')
    await buttonWithText(wrapper.find('.n-modal-footer'), '保存修改').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('保存失败')

    await wrapper.find('.n-modal-footer').findAll('button')[0].trigger('click')
    expect(wrapper.find('.n-modal').exists()).toBe(false)
  })

  it('enriches items with all outcome messages', async () => {
    const outcomes = ['applied', 'needs_review', 'no_provider', 'nothing_new']
    mockApi.mockImplementation(async (path: string) => {
      if (path === '/admin/items') return { items, total: 6 }
      if (path.endsWith('/enrich')) return { outcome: outcomes.shift() }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    const expected = [
      '已重新刮削并应用最佳候选',
      '重新刮削完成，置信度不足，已送入待确认队列',
      '当前没有可用的刮削源',
      '没有找到新的候选',
    ]
    for (const label of expected) {
      const row = wrapper.findAll('.n-data-table-row')[0]
      await buttonWithText(row, '重新刮削').trigger('click')
      await flushPromises()
      expect(message.success).toHaveBeenLastCalledWith(label)
    }
    expect(mockApi).toHaveBeenCalledWith('/admin/items/abcdefgh1234/enrich', { method: 'POST' })
  })

  it('ignores a second enrich click while the first request is still in flight', async () => {
    let resolveEnrich!: (value: any) => void
    mockApi.mockImplementation(async (path: string) => {
      if (path === '/admin/items') return { items, total: 6 }
      if (path.endsWith('/enrich')) return new Promise((resolve) => (resolveEnrich = resolve))
      return {}
    })
    const wrapper = mountView()
    await flushPromises()
    const row = wrapper.findAll('.n-data-table-row')[0]
    const button = buttonWithText(row, '重新刮削')
    await button.trigger('click')
    await button.trigger('click')
    const enrichCalls = mockApi.mock.calls.filter(([path]) => path.endsWith('/enrich'))
    expect(enrichCalls).toHaveLength(1)
    resolveEnrich({ outcome: 'applied' })
    await flushPromises()
    expect(message.success).toHaveBeenCalledWith('已重新刮削并应用最佳候选')
  })

  it('shows loading while enriching and reports enrich errors', async () => {
    let rejectEnrich!: (error: any) => void
    mockApi.mockImplementation(async (path: string) => {
      if (path === '/admin/items') return { items, total: 6 }
      if (path.endsWith('/enrich')) return new Promise((_resolve, reject) => (rejectEnrich = reject))
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    const row = wrapper.findAll('.n-data-table-row')[0]
    await buttonWithText(row, '重新刮削').trigger('click')
    await flushPromises()
    expect(buttonWithText(wrapper.findAll('.n-data-table-row')[0], '重新刮削').attributes('data-loading')).toBe('true')

    rejectEnrich(new Error('刮削超时'))
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('刮削超时')
    expect(buttonWithText(wrapper.findAll('.n-data-table-row')[0], '重新刮削').attributes('data-loading')).toBeUndefined()
  })
})
