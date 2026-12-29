import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

vi.mock('naive-ui', () => import('./helpers/naive-mock'))
vi.mock('@/lib/api', () => import('./helpers/api-mock'))
vi.mock('@/ui', () => import('./helpers/ui-mock'))
vi.mock('vue-router', () => import('./helpers/router-mock'))

import { api } from '@/lib/api'
import { message } from '@/ui'
import { push, resetRouterMock } from './helpers/router-mock'
import DashboardView from '@/views/DashboardView.vue'

const mockApi = vi.mocked(api)
const mountedWrappers: ReturnType<typeof mount>[] = []

function mountDashboard() {
  const wrapper = mount(DashboardView)
  mountedWrappers.push(wrapper)
  return wrapper
}

function fullOverview(overrides: Record<string, any> = {}) {
  return {
    stats: {
      items: 42,
      libraries: 3,
      files: 120,
      missingFiles: 2,
      totalSize: 1536,
      users: 5,
      reviewPending: 4,
      ...(overrides.stats || {}),
    },
    system: {
      version: '0.1.25',
      uptimeSeconds: 3660,
      ffmpeg: true,
      dataDir: '/data/solune',
      dbBytes: 512,
      disk: { used: 50, total: 100, free: 150 * 1024 ** 2 },
      ...(overrides.system || {}),
    },
    itemsByLibrary: overrides.itemsByLibrary ?? [
      { libraryId: 'l1', name: '电影', count: 30, accent: '#f6b64b' },
      { libraryId: 'l2', name: '空库', count: 0, accent: '#5b8cff' },
    ],
    plugins: overrides.plugins ?? { running: 6, error: 1, disabled: 2 },
    recentItems: overrides.recentItems ?? [
      { id: 'i1', title: '让子弹飞', kind: 'movie', year: 2010, createdAt: '2026-01-01T11:59:50Z', status: 'ready' },
      { id: 'i2', title: '庆余年', kind: 'series', year: null, createdAt: '2026-01-01T11:55:00Z', status: 'needs_review' },
      { id: 'i3', title: '旧片', kind: 'movie', year: 1999, createdAt: '2026-01-01T10:00:00Z', status: 'ready' },
      { id: 'i4', title: '老片', kind: 'movie', year: 1980, createdAt: '2025-12-30T12:00:00Z', status: 'ready' },
      { id: 'i5', title: '无时间', kind: 'movie', year: null, status: 'ready' },
    ],
    jobs: overrides.jobs ?? [
      { id: 'j1', type: 'scan.library', status: 'running', progress: 0.5, message: '扫描中', createdAt: '2025-12-31T11:55:00Z' },
      { id: 'j2', type: 'enrich', status: 'pending', progress: null, createdAt: '2025-12-31T11:55:00Z' },
      { id: 'j3', type: 'scan.library', status: 'succeeded', progress: 1, createdAt: '2025-12-31T11:55:00Z' },
      { id: 'j4', type: 'scan.library', status: 'failed', progress: 1, error: 'boom', createdAt: '2025-12-31T11:55:00Z' },
      { id: 'j5', type: 'scan.library', status: 'cancelled', message: '已取消', createdAt: '2025-12-31T11:55:00Z' },
      { id: 'j6', type: 'scan.library', status: 'weird', createdAt: '2025-12-31T11:55:00Z' },
    ],
    activeSessions: overrides.activeSessions ?? [
      { id: 's1', title: '电影A', userName: 'alice', mode: 'direct', profileId: null, startedAt: '2026-01-01T11:59:50Z' },
      { id: 's2', title: '', userName: 'bob', mode: 'remux', profileId: 'p1', startedAt: '2026-01-01T11:55:00Z' },
      { id: 's3', title: '电影C', userName: 'carol', mode: 'transcode', startedAt: '2026-01-01T10:00:00Z' },
      { id: 's4', title: '电影D', userName: 'dave', mode: 'weird', startedAt: '2025-12-30T12:00:00Z' },
    ],
    ...(overrides.top || {}),
  }
}

describe('DashboardView.vue', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-01-01T12:00:00Z'))
    mockApi.mockReset()
    vi.mocked(message.success).mockClear()
    vi.mocked(message.error).mockClear()
    resetRouterMock()
    push.mockReset()
    push.mockResolvedValue(undefined)
  })

  afterEach(() => {
    for (const wrapper of mountedWrappers.splice(0)) wrapper.unmount()
    vi.useRealTimers()
  })

  it('skips overlapping silent polling while the initial request is still pending', async () => {
    let resolveData!: (value: any) => void
    mockApi.mockImplementationOnce(() => new Promise((resolve) => (resolveData = resolve)))
    const wrapper = mountDashboard()
    await vi.advanceTimersByTimeAsync(6_000)
    await vi.advanceTimersByTimeAsync(6_000)
    expect(mockApi).toHaveBeenCalledTimes(1)
    resolveData(fullOverview())
    await flushPromises()
    expect(wrapper.text()).toContain('条目总数')
    mockApi.mockResolvedValueOnce(fullOverview())
    await vi.advanceTimersByTimeAsync(6_000)
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(2)
  })

  it('shows loading panel while data is pending', async () => {
    let resolveData!: (value: any) => void
    mockApi.mockImplementationOnce(() => new Promise((resolve) => (resolveData = resolve)))
    const wrapper = mountDashboard()
    expect(wrapper.text()).toContain('正在汇总数据')
    resolveData(fullOverview())
    await flushPromises()
    expect(wrapper.text()).toContain('条目总数')
  })

  it('renders full dashboard data and navigates from cards and buttons', async () => {
    mockApi.mockResolvedValue(fullOverview())
    const wrapper = mountDashboard()
    await flushPromises()

    expect(wrapper.find('.review-banner').text()).toContain('4')
    expect(wrapper.findAll('.stat-card')).toHaveLength(5)
    expect(wrapper.text()).toContain('其中 2 个缺失')
    expect(wrapper.text()).toContain('1.5 KB')
    expect(wrapper.text()).toContain('512 B')
    expect(wrapper.text()).toContain('150 MB')
    expect(wrapper.text()).toContain('4 个活跃播放会话')
    expect(wrapper.text()).toContain('点击去处理')
    expect(wrapper.text()).toContain('1 小时 1 分钟')
    expect(wrapper.text()).toContain('6 个运行中')
    expect(wrapper.text()).toContain('1 个异常')
    expect(wrapper.text()).toContain('2 个已停用')
    expect(wrapper.text()).toContain('50% · 剩余 150 MB')
    expect(wrapper.text()).toContain('年份未知')
    expect(wrapper.text()).toContain('待确认')
    expect(wrapper.text()).toContain('已就绪')
    expect(wrapper.text()).toContain('刚刚')
    expect(wrapper.text()).toContain('5 分钟前')
    expect(wrapper.text()).toContain('2 小时前')
    expect(wrapper.text()).toContain('2 天前')
    expect(wrapper.findAll('.lib-bar')).toHaveLength(2)
    expect(wrapper.text()).toContain('未知内容')
    expect(wrapper.text()).toContain('直链')
    expect(wrapper.text()).toContain('重封装')
    expect(wrapper.text()).toContain('转码')
    expect(wrapper.text()).toContain('weird')
    expect(wrapper.text()).toContain('排队中')
    expect(wrapper.text()).toContain('运行中')
    expect(wrapper.text()).toContain('已完成')
    expect(wrapper.text()).toContain('失败')
    expect(wrapper.text()).toContain('已取消')
    expect(wrapper.text()).toContain('boom')
    expect(wrapper.text()).toContain('扫描中')

    await wrapper.find('.review-banner').trigger('click')
    expect(push).toHaveBeenCalledWith('/review')
    await wrapper.findAll('.stat-card')[4].trigger('click')
    expect(push).toHaveBeenCalledTimes(2)
    await wrapper.find('.lib-bar').trigger('click')
    expect(push).toHaveBeenLastCalledWith('/libraries')

    const quickButtons = wrapper.findAll('.quick')
    for (const [index, path] of ['/libraries', '/plugins', '/jobs', '/review'].entries()) {
      await quickButtons[index].trigger('click')
      expect(push).toHaveBeenLastCalledWith(path)
    }
  })

  it('stops an active playback session and handles failures', async () => {
    let failStop = false
    let overviewCalls = 0
    mockApi.mockImplementation(async (path: string) => {
      if (path === '/playback/sessions/s1/stop') {
        if (failStop) throw new Error('无法停止')
        return {}
      }
      overviewCalls += 1
      return fullOverview({ activeSessions: [fullOverview().activeSessions[0]] })
    })
    const wrapper = mountDashboard()
    await flushPromises()
    const stopBtn = wrapper.find('.session__stop')
    expect(stopBtn.attributes('aria-label')).toContain('停止播放会话')
    await stopBtn.trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/playback/sessions/s1/stop', { method: 'POST' })
    expect(message.success).toHaveBeenCalledWith('已停止播放会话')
    expect(overviewCalls).toBe(2)

    failStop = true
    await wrapper.find('.session__stop').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('无法停止')
  })

  it('renders empty states and fallback labels', async () => {
    mockApi.mockResolvedValue(
      fullOverview({
        stats: { reviewPending: 0, missingFiles: 0, totalSize: 0 },
        system: { ffmpeg: false, uptimeSeconds: 0, dbBytes: 0, disk: { used: 0, total: 0, free: 0 } },
        itemsByLibrary: [],
        plugins: { running: 0, error: 0, disabled: 0 },
        recentItems: [],
        jobs: [],
        activeSessions: [],
      }),
    )
    const wrapper = mountDashboard()
    await flushPromises()

    expect(wrapper.find('.review-banner').exists()).toBe(false)
    expect(wrapper.text()).toContain('全部在线可用')
    expect(wrapper.text()).toContain('全部已确认')
    expect(wrapper.text()).toContain('0 B')
    expect(wrapper.text()).toContain('刚刚启动')
    expect(wrapper.text()).toContain('未找到，转码与探测不可用')
    expect(wrapper.text()).toContain('0% · 剩余 0 B')
    expect(wrapper.text()).toContain('还没有媒体库')
    expect(wrapper.text()).toContain('暂无最近入库记录')
    expect(wrapper.text()).toContain('还没有后台任务')
    expect(wrapper.text()).toContain('当前没有正在播放的会话')
    expect(wrapper.text()).not.toContain('个异常')
  })

  it('handles missing system disk and short uptime', async () => {
    mockApi.mockResolvedValue(
      fullOverview({
        stats: { reviewPending: 0, totalSize: 500 },
        system: { disk: undefined, uptimeSeconds: 180, dbBytes: 1024 ** 5 * 3 } as any,
        recentItems: [],
        jobs: [],
        activeSessions: [],
      }),
    )
    const wrapper = mountDashboard()
    await flushPromises()
    expect(wrapper.text()).toContain('3 分钟')
    expect(wrapper.text()).toContain('500 B')
    expect(wrapper.text()).toContain('3072 TB')
    expect(wrapper.find('.health__disk').exists()).toBe(false)
  })

  it('rounds byte values and handles zero-item library bars', async () => {
    mockApi.mockResolvedValue(
      fullOverview({
        stats: { totalSize: 300 * 1024 },
        system: { dbBytes: 500 },
        itemsByLibrary: [{ libraryId: 'l0', name: '空', count: 0, accent: '#fff' }],
      }),
    )
    const wrapper = mountDashboard()
    await flushPromises()
    expect(wrapper.text()).toContain('300 KB')
    expect(wrapper.text()).toContain('500 B')
    expect(wrapper.find('.lib-bar__track i').attributes('style')).toContain('width: 4%')
  })

  it('shows error state and retries loading', async () => {
    mockApi.mockRejectedValueOnce(new Error('服务异常')).mockResolvedValueOnce(fullOverview())
    const wrapper = mountDashboard()
    await flushPromises()
    expect(wrapper.text()).toContain('加载失败：服务异常')
    await wrapper.find('button.n-button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('条目总数')
  })

  it('uses generic failure message for non-Error rejections', async () => {
    mockApi.mockRejectedValueOnce('nope')
    const wrapper = mountDashboard()
    await flushPromises()
    expect(wrapper.text()).toContain('加载失败：加载失败')
  })

  it('polls silently every six seconds and keeps stale data with a warning on failure', async () => {
    mockApi.mockResolvedValueOnce(fullOverview()).mockRejectedValueOnce(new Error('离线'))
    const wrapper = mountDashboard()
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(1)

    await vi.advanceTimersByTimeAsync(6000)
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(2)
    expect(wrapper.text()).toContain('自动刷新失败：离线')
    expect(wrapper.text()).toContain('条目总数')

    mockApi.mockResolvedValueOnce(fullOverview())
    await wrapper.find('.refresh-warning button').trigger('click')
    await flushPromises()
    expect(wrapper.find('.refresh-warning').exists()).toBe(false)
  })

  it('opens recent items in content management and supports keyboard activation', async () => {
    mockApi.mockResolvedValue(fullOverview())
    const wrapper = mountDashboard()
    await flushPromises()
    await wrapper.find('.recent-item').trigger('click')
    expect(push).toHaveBeenLastCalledWith({ path: '/items', query: { q: '让子弹飞' } })
    await wrapper.find('.review-banner').trigger('keydown.enter')
    expect(push).toHaveBeenLastCalledWith('/review')
    await wrapper.findAll('.stat-card')[4].trigger('keydown.space')
    expect(push).toHaveBeenCalledTimes(3)
    await wrapper.find('.stat-card[role="button"]').trigger('keydown.enter')
  })

  it('handles empty stats and system objects', async () => {
    mockApi.mockResolvedValue({
      stats: {},
      system: {},
      itemsByLibrary: [],
      plugins: { running: 0, disabled: 0 },
      recentItems: [],
      jobs: [],
      activeSessions: [],
    })
    const wrapper = mountDashboard()
    await flushPromises()
    expect(wrapper.text()).toContain('0 B')
    expect(wrapper.text()).toContain('还没有媒体库')
  })
})
