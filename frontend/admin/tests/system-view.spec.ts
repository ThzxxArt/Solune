import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'

vi.mock('naive-ui', () => import('./helpers/naive-mock'))
vi.mock('@/lib/api', () => import('./helpers/api-mock'))
vi.mock('@/ui', () => import('./helpers/ui-mock'))

import { api } from '@/lib/api'
import { message } from '@/ui'
import SystemView from '@/views/SystemView.vue'

const mockApi = vi.mocked(api)

function mountView() {
  return mount(SystemView)
}

function buttonWithText(root: { findAll: (selector: string) => any[] }, text: string) {
  const button = root.findAll('button').find((b) => b.text().includes(text))
  if (!button) throw new Error(`button not found: ${text}`)
  return button
}

const system = {
  version: '0.1.24',
  kernelApi: '2.0',
  python: '3.12.1',
  platform: 'linux',
  dbUrl: 'sqlite:///data/solune.db',
  dataDir: '/data/solune',
  transcodeDir: '/tmp/solune-transcode',
  ffmpeg: true,
  hardware: { name: 'Intel QSV', availableEncoders: ['h264_qsv', 'hevc_qsv'] },
  plugins: { running: 4, total: 6 },
  imageCacheBytes: 1536,
  jobTypes: ['scan.library', 'enrich'],
  extensionPoints: ['media.kind', 'metadata.provider'],
  pluginSandbox: { bubblewrap: true, rlimit: true, defaultBackend: 'bwrap' },
  transcode: {
    maxConcurrent: 2,
    active: 1,
    queued: 1,
    sessions: [
      {
        sessionId: 'session-abcdef123456',
        state: 'active',
        mode: 'transcode',
        encoder: 'h264_vaapi',
        profileId: '1080p',
        cpuSeconds: 12.5,
        segments: 8,
        bytes: 2048,
        elapsedSeconds: 9.5,
      },
      {
        sessionId: 'session-queued123456',
        state: 'queued',
        mode: 'remux',
        encoder: 'copy',
        profileId: 'auto',
        cpuSeconds: null,
        segments: 0,
        bytes: 0,
        elapsedSeconds: 0.5,
      },
    ],
  },
}

const logs = [
  {
    id: 'a1',
    createdAt: '2026-01-02T03:04:05Z',
    actorName: 'root',
    action: 'user.login',
    target: 'u1',
    ip: '127.0.0.1',
    detail: { ok: true },
  },
  { id: 'a2', createdAt: 'bad-date', actorName: '', action: 'user.update', target: '', ip: '', detail: undefined },
  { id: 'a3', createdAt: null, actorName: null, action: 'job.cancel', target: null, ip: null, detail: {} },
]

describe('SystemView.vue', () => {
  beforeEach(() => {
    mockApi.mockReset()
    vi.mocked(message.error).mockClear()
  })

  it('loads system info and audit logs and renders all fields', async () => {
    let resolveSystem!: (value: any) => void
    let resolveLogs!: (value: any) => void
    mockApi.mockImplementation((path: string) => {
      if (path === '/admin/system') return new Promise((resolve) => (resolveSystem = resolve))
      return new Promise((resolve) => (resolveLogs = resolve))
    })
    const wrapper = mountView()
    await nextTick()
    expect(wrapper.find('.n-data-table').attributes('data-loading')).toBe('true')
    resolveSystem(system)
    resolveLogs({ items: logs, total: 40 })
    await flushPromises()

    expect(mockApi).toHaveBeenCalledWith('/admin/system')
    expect(mockApi).toHaveBeenCalledWith('/admin/audit-logs', { query: { page: 1, page_size: 15 } })
    expect(wrapper.text()).toContain('v0.1.24')
    expect(wrapper.text()).toContain('2.0')
    expect(wrapper.text()).toContain('3.12.1 · linux')
    expect(wrapper.text()).toContain('sqlite:///data/solune.db')
    expect(wrapper.text()).toContain('/data/solune')
    expect(wrapper.text()).toContain('/tmp/solune-transcode')
    expect(wrapper.text()).toContain('可用')
    expect(wrapper.text()).toContain('Intel QSV')
    expect(wrapper.text()).toContain('已探测 h264_qsv、hevc_qsv')
    expect(wrapper.text()).toContain('4 / 6')
    expect(wrapper.text()).toContain('1.5 KB')
    expect(wrapper.text()).toContain('scan.library、enrich')
    expect(wrapper.text()).toContain('2 个扩展点正在被插件使用')
    expect(wrapper.text()).toContain('media.kind')
    expect(wrapper.text()).toContain('metadata.provider')
    expect(wrapper.text()).toContain('Bubblewrap')
    expect(wrapper.text()).toContain('1 / 2 使用中 · 排队 1')
    expect(wrapper.text()).toContain('h264_vaapi · transcode')
    expect(wrapper.text()).toContain('12.5s')
    expect(wrapper.text()).toContain('2.0 KB')
    expect(wrapper.text()).toContain('排队中')
    expect(wrapper.text()).toContain('共 40 条')
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(3)
    expect(wrapper.text()).toContain('user.login')
    expect(wrapper.text()).toContain('127.0.0.1')
    expect(wrapper.text()).toContain('{"ok":true}')
    expect(wrapper.text()).toContain('job.cancel')
    const formatted = new Date('2026-01-02T03:04:05Z').toLocaleString('zh-CN', { hour12: false })
    expect(wrapper.text()).toContain(formatted)
    expect(wrapper.findAll('.n-data-table-row')[1].find('.cell-actorName').text()).toBe('—')
    expect(wrapper.findAll('.n-data-table-row')[1].find('.cell-target').text()).toBe('—')
    expect(wrapper.findAll('.n-data-table-row')[1].find('.cell-ip').text()).toBe('—')
    expect(wrapper.findAll('.n-data-table-row')[2].find('.cell-detail').text()).toBe('{}')
  })

  it('renders fallback values when system capabilities are unavailable', async () => {
    mockApi.mockImplementation(async (path: string) => {
      if (path === '/admin/system') {
        return {
          ...system,
          ffmpeg: false,
          hardware: undefined,
          imageCacheBytes: 0,
          jobTypes: [],
          extensionPoints: [],
        }
      }
      return { items: [], total: 0 }
    })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain('不可用（探测与转码受限）')
    expect(wrapper.text()).not.toContain('转码编码器')
    expect(wrapper.text()).toContain('0 B')
    expect(wrapper.text()).toContain('第 1 / 1 页')
    for (const button of wrapper.findAll('.pager button')) {
      expect(button.attributes('disabled')).toBeDefined()
    }
  })

  it('shows hardware without encoder list and another size unit', async () => {
    mockApi.mockImplementation(async (path: string) => {
      if (path === '/admin/system') {
        return {
          ...system,
          hardware: { name: 'Software', availableEncoders: [] },
          imageCacheBytes: 1024 ** 4 * 2,
          jobTypes: ['only'],
        }
      }
      return { items: [], total: 0 }
    })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain('Software')
    expect(wrapper.text()).not.toContain('已探测')
    expect(wrapper.text()).toContain('2.0 TB')
    expect(wrapper.text()).toContain('only')
  })

  it('paginates audit logs', async () => {
    mockApi.mockImplementation(async (path: string) => {
      if (path === '/admin/system') return system
      return { items: logs, total: 40 }
    })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain('第 1 / 3 页')
    const [prev, next] = wrapper.findAll('.pager button')
    expect(prev.attributes('disabled')).toBeDefined()
    await next.trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenLastCalledWith('/admin/audit-logs', { query: { page: 2, page_size: 15 } })
    expect(wrapper.text()).toContain('第 2 / 3 页')
    await wrapper.findAll('.pager button')[1].trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('第 3 / 3 页')
    expect(wrapper.findAll('.pager button')[1].attributes('disabled')).toBeDefined()
    await wrapper.findAll('.pager button')[0].trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('第 2 / 3 页')
  })

  it('reports system and log load errors independently and retries', async () => {
    let systemFail = true
    let logsFail = true
    mockApi.mockImplementation(async (path: string) => {
      if (path === '/admin/system') {
        if (systemFail) throw new Error('系统信息失败')
        return system
      }
      if (logsFail) throw new Error('日志加载失败')
      return { items: logs, total: 3 }
    })
    const wrapper = mountView()
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('系统信息失败')
    expect(message.error).toHaveBeenCalledWith('日志加载失败')
    expect(wrapper.find('.sys-grid').exists()).toBe(false)
    expect(wrapper.find('.sys-error').exists()).toBe(true)
    expect(wrapper.find('.logs-error').text()).toContain('日志加载失败：日志加载失败')

    systemFail = false
    logsFail = false
    await buttonWithText(wrapper.find('.sys-error'), '重试').trigger('click')
    await flushPromises()
    expect(wrapper.find('.sys-grid').exists()).toBe(true)
    await buttonWithText(wrapper.find('.logs-error'), '重试').trigger('click')
    await flushPromises()
    expect(wrapper.find('.logs-error').exists()).toBe(false)
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(3)
  })

  it('refreshes system info and audit logs from the toolbar', async () => {
    mockApi.mockImplementation(async (path: string) => {
      if (path === '/admin/system') return system
      return { items: [], total: 0 }
    })
    const wrapper = mountView()
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(2)
    await buttonWithText(wrapper.find('.page-head'), '刷新').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(4)
    expect(mockApi.mock.calls.filter(([path]) => path === '/admin/system')).toHaveLength(2)
    expect(mockApi.mock.calls.filter(([path]) => path === '/admin/audit-logs')).toHaveLength(2)
  })

  it('keeps the audit log page unchanged when a pager request fails', async () => {
    let auditCalls = 0
    mockApi.mockImplementation(async (path: string) => {
      if (path === '/admin/system') return system
      auditCalls += 1
      if (auditCalls === 1) return { items: logs, total: 40 }
      if (auditCalls === 2) throw new Error('日志翻页失败')
      return { items: logs, total: 40 }
    })
    const wrapper = mountView()
    await flushPromises()
    await wrapper.findAll('.pager button')[1].trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('日志翻页失败')
    expect(wrapper.text()).toContain('第 1 / 3 页')
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(3)

    await wrapper.findAll('.pager button')[1].trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('第 2 / 3 页')
  })

  it('ignores a stale audit-log page response after a newer request', async () => {
    let resolveFirst!: (value: any) => void
    let auditCalls = 0
    mockApi.mockImplementation((path: string) => {
      if (path === '/admin/system') return Promise.resolve(system)
      auditCalls += 1
      if (auditCalls === 1) return Promise.resolve({ items: logs, total: 40 })
      if (auditCalls === 2) return new Promise((resolve) => (resolveFirst = resolve))
      return Promise.resolve({ items: [logs[0]], total: 31 })
    })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(3)
    const nextButtons = wrapper.findAll('button').filter((button) => button.text().includes('下一页'))
    await nextButtons[0].trigger('click')
    await flushPromises()
    // While the page-2 request is pending, trigger the toolbar refresh (stays on page 2).
    await buttonWithText(wrapper.find('.page-head'), '刷新').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(1)
    resolveFirst({ items: logs, total: 40 })
    await flushPromises()
    expect(mockApi.mock.calls.filter(([path]) => path === '/admin/audit-logs')).toHaveLength(3)
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(1)
  })
})
