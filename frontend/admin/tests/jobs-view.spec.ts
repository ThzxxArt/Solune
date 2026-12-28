import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

vi.mock('naive-ui', () => import('./helpers/naive-mock'))
vi.mock('@/lib/api', () => import('./helpers/api-mock'))
vi.mock('@/ui', () => import('./helpers/ui-mock'))

import { api } from '@/lib/api'
import { message } from '@/ui'
import JobsView from '@/views/JobsView.vue'

const mockApi = vi.mocked(api)
const mountedWrappers: ReturnType<typeof mount>[] = []

function mountView() {
  const wrapper = mount(JobsView)
  mountedWrappers.push(wrapper)
  return wrapper
}

function buttonWithText(root: { findAll: (selector: string) => any[] }, text: string) {
  const button = root.findAll('button').find((b) => b.text().includes(text))
  if (!button) throw new Error(`button not found: ${text}`)
  return button
}

const jobs = [
  { id: 'j1', type: 'scan.library', status: 'pending', progress: 0.1, payload: { libraryId: 'lib-1' }, createdAt: '2026-01-02T03:04:05Z' },
  { id: 'j2', type: 'scan.library', status: 'running', progress: 0.5, message: '扫描中', createdAt: 'bad-date' },
  {
    id: 'j3',
    type: 'enrich',
    status: 'succeeded',
    progress: 1,
    result: { found: 3, new: 2, moved: 1, missing: 4 },
    startedAt: '2026-01-02T03:04:05Z',
    finishedAt: '2026-01-02T03:05:05Z',
  },
  { id: 'j4', type: 'scan.library', status: 'failed', error: '磁盘错误' },
  { id: 'j5', type: 'scan.library', status: 'cancelled', result: {} },
  { id: 'j6', type: 'scan.library', status: 'weird', payload: undefined },
]

describe('JobsView.vue', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    mockApi.mockReset()
    vi.mocked(message.success).mockClear()
    vi.mocked(message.error).mockClear()
  })

  afterEach(() => {
    for (const wrapper of mountedWrappers.splice(0)) wrapper.unmount()
    vi.useRealTimers()
  })

  it('loads and renders jobs table with all status and message formats', async () => {
    let resolveLoad!: (value: any) => void
    mockApi.mockImplementationOnce(() => new Promise((resolve) => (resolveLoad = resolve)))
    const wrapper = mountView()
    expect(buttonWithText(wrapper.find('.page-head'), '刷新').attributes('data-loading')).toBe('true')

    resolveLoad({ items: jobs, total: 45 })
    await flushPromises()

    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(6)
    expect(wrapper.text()).toContain('scan.library')
    expect(wrapper.text()).toContain('排队中')
    expect(wrapper.text()).toContain('运行中')
    expect(wrapper.text()).toContain('已完成')
    expect(wrapper.text()).toContain('失败')
    expect(wrapper.text()).toContain('已取消')
    expect(wrapper.text()).toContain('weird')
    expect(wrapper.text()).toContain('10%')
    expect(wrapper.text()).toContain('50%')
    expect(wrapper.text()).toContain('扫描中')
    expect(wrapper.text()).toContain('错误：磁盘错误')
    expect(wrapper.text()).toContain('发现 3 · 新增 2 · 移动 1 · 缺失 4')
    expect(wrapper.text()).toContain('共 45 个任务')
    expect(wrapper.text()).toContain('第 1 / 3 页')
    const formatted = new Date('2026-01-02T03:04:05Z').toLocaleString('zh-CN', { hour12: false })
    expect(wrapper.text()).toContain(formatted)
    expect(wrapper.findAll('.n-data-table-row')[1].text()).toContain('—')
  })

  it('paginates and resets to page one when filters change', async () => {
    mockApi.mockResolvedValue({ items: jobs, total: 45 })
    const wrapper = mountView()
    await flushPromises()

    const pagerButtons = wrapper.findAll('.pager button')
    expect(pagerButtons[0].attributes('disabled')).toBeDefined()
    expect(pagerButtons[1].attributes('disabled')).toBeUndefined()
    await pagerButtons[1].trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenLastCalledWith('/admin/jobs', {
      query: { status: undefined, type: undefined, page: 2, page_size: 20 },
    })
    expect(wrapper.text()).toContain('第 2 / 3 页')
    await wrapper.findAll('.pager button')[0].trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('第 1 / 3 页')

    const selects = wrapper.findAll('.filters select')
    await selects[0].setValue('failed')
    await flushPromises()
    expect(mockApi).toHaveBeenLastCalledWith('/admin/jobs', {
      query: { status: 'failed', type: undefined, page: 1, page_size: 20 },
    })

    await selects[1].setValue('scan.library')
    await flushPromises()
    expect(mockApi).toHaveBeenLastCalledWith('/admin/jobs', {
      query: { status: 'failed', type: 'scan.library', page: 1, page_size: 20 },
    })
  })

  it('populates the type filter from backend job types', async () => {
    mockApi.mockImplementation(async (path: string) => {
      if (path === '/admin/jobs') return { items: jobs, total: 6, types: ['scan.library', 'plugin.sync'] }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()
    const selects = wrapper.findAll('.filters select')
    expect(selects[1].text()).toContain('plugin.sync')
    await selects[1].setValue('plugin.sync')
    await flushPromises()
    expect(mockApi).toHaveBeenLastCalledWith('/admin/jobs', {
      query: { status: undefined, type: 'plugin.sync', page: 1, page_size: 20 },
    })
  })

  it('shows 1/1 pagination when there are no jobs', async () => {
    mockApi.mockResolvedValue({ items: [], total: 0 })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain('第 1 / 1 页')
    for (const button of wrapper.findAll('.pager button')) {
      expect(button.attributes('disabled')).toBeDefined()
    }
  })

  it('keeps page and rows unchanged after a failed pager request', async () => {
    mockApi.mockResolvedValueOnce({ items: jobs, total: 45 })
    const wrapper = mountView()
    await flushPromises()
    mockApi.mockRejectedValueOnce(new Error('翻页失败'))
    await wrapper.findAll('.pager button')[1].trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('翻页失败')
    expect(wrapper.text()).toContain('第 1 / 3 页')
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(6)

    mockApi.mockResolvedValueOnce({ items: jobs, total: 45 })
    await wrapper.findAll('.pager button')[1].trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('第 2 / 3 页')
  })

  it('reports non-silent load errors but keeps silent polling errors quiet', async () => {
    mockApi.mockRejectedValueOnce(new Error('加载任务失败'))
    const wrapper = mountView()
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('加载任务失败')
    expect(message.error).toHaveBeenCalledTimes(1)
    expect(wrapper.find('.n-data-table').exists()).toBe(false)

    mockApi.mockRejectedValueOnce(new Error('后台刷新失败'))
    await vi.advanceTimersByTimeAsync(10000)
    await flushPromises()
    expect(message.error).toHaveBeenCalledTimes(1)
    expect(wrapper.find('.n-data-table').exists()).toBe(false)
  })

  it('shows a refresh warning after a silent poll fails while keeping rows', async () => {
    mockApi.mockResolvedValueOnce({ items: jobs, total: 6 })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(6)

    mockApi.mockRejectedValueOnce(new Error('后台刷新失败'))
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(message.error).not.toHaveBeenCalled()
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(6)
    expect(wrapper.find('.refresh-warning').text()).toContain('刷新失败：后台刷新失败')

    mockApi.mockResolvedValueOnce({ items: jobs, total: 6 })
    await buttonWithText(wrapper.find('.refresh-warning'), '重试').trigger('click')
    await flushPromises()
    expect(wrapper.find('.refresh-warning').exists()).toBe(false)
  })

  it('polls every two seconds silently and refreshes manually', async () => {
    mockApi.mockResolvedValue({ items: jobs, total: 6 })
    const wrapper = mountView()
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(1)

    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(2)

    await buttonWithText(wrapper.find('.page-head'), '刷新').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(3)
  })

  it('slows polling while idle jobs are shown', async () => {
    const finished = jobs.filter((job) => !['pending', 'running'].includes(job.status))
    mockApi.mockResolvedValue({ items: finished, total: 4 })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(4)
    await vi.advanceTimersByTimeAsync(9000)
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1000)
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(2)
  })

  it('shows an error panel for initial failures and retries', async () => {
    let rejectFirst!: (e: any) => void
    mockApi
      .mockImplementationOnce(() => new Promise((_, reject) => (rejectFirst = reject)))
      .mockResolvedValue({ items: jobs, total: 6 })
    const wrapper = mountView()
    await flushPromises()
    rejectFirst(new Error('初始失败'))
    await flushPromises()
    expect(wrapper.text()).toContain('初始失败')
    await buttonWithText(wrapper.find('.panel'), '重试').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(6)
  })

  it('cancels active jobs with success and error handling', async () => {
    let fail = false
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/jobs') return { items: jobs, total: 6 }
      if (path.endsWith('/cancel') && options.method === 'POST') {
        if (fail) throw new Error('取消失败')
        return {}
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    const pendingRow = wrapper.findAll('.n-data-table-row')[0]
    await buttonWithText(pendingRow, '取消').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/jobs/j1/cancel', { method: 'POST' })
    expect(message.success).toHaveBeenCalledWith('已请求取消任务')

    fail = true
    await buttonWithText(wrapper.findAll('.n-data-table-row')[1], '取消').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('取消失败')
  })

  it('retries failed or cancelled jobs with success and error handling', async () => {
    let fail = false
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/jobs') return { items: jobs, total: 6 }
      if (path.endsWith('/retry') && options.method === 'POST') {
        if (fail) throw new Error('重试失败')
        return {}
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    await buttonWithText(wrapper.findAll('.n-data-table-row')[3], '重试').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/jobs/j4/retry', { method: 'POST' })
    expect(message.success).toHaveBeenCalledWith('任务已重新排队')

    fail = true
    await buttonWithText(wrapper.findAll('.n-data-table-row')[4], '重试').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('重试失败')
  })

  it('shows generic result JSON for non-scan jobs', async () => {
    mockApi.mockResolvedValue({
      items: [{ id: 'p1', type: 'plugin.sync', status: 'succeeded', progress: 1, result: { synced: 9 } }],
      total: 1,
      types: ['plugin.sync'],
    })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain('{"synced":9}')
    expect(wrapper.text()).not.toContain('发现 0')
  })

  it('does not start or continue polling after unmount while a load is pending', async () => {
    vi.useFakeTimers()
    let resolveLoad!: (value: any) => void
    mockApi.mockImplementationOnce(() => new Promise((resolve) => (resolveLoad = resolve)))
    const wrapper = mount(JobsView)
    expect(mockApi).toHaveBeenCalledTimes(1)
    wrapper.unmount()
    resolveLoad({ items: jobs, total: 6 })
    await flushPromises()
    await vi.advanceTimersByTimeAsync(30000)
    expect(mockApi).toHaveBeenCalledTimes(1)
    vi.useRealTimers()
  })

  it('renders inactive actions for finished and unknown job states', async () => {
    mockApi.mockResolvedValue({ items: jobs, total: 6 })
    const wrapper = mountView()
    await flushPromises()
    for (const index of [2, 5]) {
      const row = wrapper.findAll('.n-data-table-row')[index]
      expect(row.find('.cell-actions').findAll('button')).toHaveLength(0)
      expect(row.find('.cell-actions').text()).toContain('—')
    }
  })
})
