import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

vi.mock('naive-ui', () => import('./helpers/naive-mock'))
vi.mock('@/lib/api', () => import('./helpers/api-mock'))
vi.mock('@/ui', () => import('./helpers/ui-mock'))

import { api } from '@/lib/api'
import { message } from '@/ui'
import PluginsView from '@/views/PluginsView.vue'

const mockApi = vi.mocked(api)

function mountView() {
  return mount(PluginsView)
}

function buttonWithText(root: { findAll: (selector: string) => any[] }, text: string) {
  const button = root.findAll('button').find((b) => b.text().includes(text))
  if (!button) throw new Error(`button not found: ${text}`)
  return button
}

function cardByName(wrapper: ReturnType<typeof mountView>, name: string) {
  const card = wrapper.findAll('.plugin-card').find((c) => c.text().includes(name))
  if (!card) throw new Error(`card not found: ${name}`)
  return card
}

const plugins = [
  {
    id: 'core.kind',
    name: '媒体类型',
    icon: '🎬',
    version: '1.0.0',
    source: 'builtin',
    enabled: true,
    status: 'running',
    description: '内置媒体类型',
    capabilities: [
      { point: 'media.kind', name: 'movie' },
      { point: 'custom.point', name: 'thing' },
    ],
    type: ['capability', 'code', 'ui', 'service', 'unknown-type'],
    permissions: { fs: ['/media', '/data'], net: 'outbound' },
    authors: ['Solune'],
    license: 'MIT',
    configSchema: {
      enabled: { type: 'boolean', label: '启用', default: true },
      count: { type: 'number', label: '数量' },
      emptyNumber: { type: 'number', label: '空数字' },
      token: { type: 'password', placeholder: '输入 token' },
      endpoint: { label: '地址' },
      extra: {},
    },
    config: { count: 5, endpoint: 'http://localhost', extra: 'value' },
    homepage: 'https://example.com/plugin',
  },
  {
    id: 'third.party',
    name: '第三方插件',
    icon: '',
    version: '2.1.0',
    source: 'local',
    enabled: false,
    status: 'disabled',
    description: '',
    capabilities: [],
    type: [],
    error: '加载失败',
    permissions: {},
    authors: [],
    license: 'Apache-2.0',
  },
  {
    id: 'broken.plugin',
    name: '异常插件',
    icon: '🧩',
    version: '0.1.0',
    source: 'local',
    enabled: true,
    status: 'error',
    description: '出错了',
    capabilities: [],
    type: ['capability'],
    error: '插件崩溃',
    permissions: {},
    authors: ['A', 'B'],
    license: 'MIT',
  },
  {
    id: 'weird.plugin',
    name: '未知状态插件',
    version: '0.2.0',
    source: 'local',
    enabled: true,
    status: 'starting',
    description: '状态未知',
    capabilities: [],
    type: [],
    permissions: {},
    license: 'MIT',
  },
  {
    id: 'raw.plugin',
    name: '无 Schema 插件',
    version: '0.3.0',
    source: 'local',
    enabled: true,
    status: 'running',
    description: '原始配置',
    capabilities: [],
    type: [],
    permissions: {},
    license: 'MIT',
  },
]

const extensions = [
  { point: 'media.kind', name: 'movie', pluginId: 'core.kind', priority: 10, hasImpl: true, meta: { a: 1 } },
  { point: 'unknown.point', name: 'x', pluginId: 'broken.plugin', priority: 0, hasImpl: false, meta: {} },
]

describe('PluginsView.vue', () => {
  beforeEach(() => {
    mockApi.mockReset()
    vi.mocked(message.success).mockClear()
    vi.mocked(message.error).mockClear()
    vi.mocked(message.warning).mockClear()
  })

  it('loads plugins and extensions and renders all card variants', async () => {
    let resolveLoad!: (value: any) => void
    mockApi.mockImplementationOnce(() => new Promise((resolve) => (resolveLoad = resolve)))
    const wrapper = mountView()
    expect(wrapper.text()).toContain('内核 API 1.0')
    expect(buttonWithText(wrapper.find('.page-head'), '刷新').attributes('data-loading')).toBe('true')

    resolveLoad({ items: plugins, extensions, kernelApi: '2.0' })
    await flushPromises()

    expect(wrapper.text()).toContain('内核 API 2.0')
    expect(wrapper.text()).toContain('当前共 2 个扩展实现')
    expect(wrapper.findAll('.plugin-card')).toHaveLength(5)
    expect(wrapper.text()).toContain('内置媒体类型')
    expect(wrapper.text()).toContain('官方预装')
    expect(wrapper.text()).toContain('落盘插件')
    expect(wrapper.text()).toContain('（没有描述）')
    expect(wrapper.text()).toContain('媒体类型 · movie')
    expect(wrapper.text()).toContain('custom.point · thing')
    expect(wrapper.text()).toContain('能力声明')
    expect(wrapper.text()).toContain('代码')
    expect(wrapper.text()).toContain('界面')
    expect(wrapper.text()).toContain('服务')
    expect(wrapper.text()).toContain('unknown-type')
    expect(wrapper.text()).toContain('fs: /media, /data')
    expect(wrapper.text()).toContain('net: outbound')
    expect(wrapper.text()).toContain('Solune · MIT')
    expect(wrapper.text()).toContain('加载失败')
    expect(wrapper.text()).toContain('插件崩溃')
    expect(wrapper.text()).toContain('运行中')
    expect(wrapper.text()).toContain('已停用')
    expect(wrapper.text()).toContain('异常')
    expect(wrapper.text()).toContain('starting')
    expect(cardByName(wrapper, '第三方插件').classes()).toContain('disabled')
    expect(cardByName(wrapper, '异常插件').classes()).toContain('error')
    expect(cardByName(wrapper, '第三方插件').find('.n-button[disabled]').exists()).toBe(true)

    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(2)
    expect(wrapper.text()).toContain('媒体类型')
    expect(wrapper.text()).toContain('media.kind')
    expect(wrapper.text()).toContain('unknown.point')
    expect(wrapper.text()).toContain('broken.plugin')
    expect(wrapper.text()).toContain('声明')
    expect(wrapper.text()).toContain('{"a":1}')
    expect(wrapper.text()).toContain('{}')
  })

  it('hides filters and extension table while the initial plugin load is failing', async () => {
    mockApi.mockRejectedValueOnce(new Error('插件加载失败'))
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.find('.plugins-error').exists()).toBe(true)
    expect(wrapper.find('.filters').exists()).toBe(false)
    expect(wrapper.find('.n-data-table').exists()).toBe(false)
  })

  it('reports load failure and reloads from toolbar', async () => {
    mockApi.mockRejectedValueOnce(new Error('插件加载失败'))
    const wrapper = mountView()
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('插件加载失败')

    mockApi.mockResolvedValueOnce({ items: plugins, extensions, kernelApi: '2.0' })
    await buttonWithText(wrapper.find('.page-head'), '刷新').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.plugin-card')).toHaveLength(5)
  })

  it('shows an inline error panel with retry and keeps cards on refresh failures', async () => {
    mockApi.mockRejectedValueOnce(new Error('插件加载失败'))
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.find('.plugins-error').text()).toContain('加载失败：插件加载失败')

    mockApi.mockResolvedValueOnce({ items: plugins, extensions, kernelApi: '2.0' })
    await wrapper.find('.plugins-error button').trigger('click')
    await flushPromises()
    expect(wrapper.find('.plugins-error').exists()).toBe(false)
    expect(wrapper.findAll('.plugin-card')).toHaveLength(5)

    mockApi.mockRejectedValueOnce(new Error('刷新失败'))
    await buttonWithText(wrapper.find('.page-head'), '刷新').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.plugin-card')).toHaveLength(5)
    expect(wrapper.find('.refresh-warning').text()).toContain('刷新失败：刷新失败')

    mockApi.mockResolvedValueOnce({ items: plugins, extensions, kernelApi: '2.0' })
    await buttonWithText(wrapper.find('.refresh-warning'), '重试').trigger('click')
    await flushPromises()
    expect(wrapper.find('.refresh-warning').exists()).toBe(false)
  })

  it('reloads plugin sources with success and error feedback', async () => {
    mockApi.mockImplementation(async (path: string) => {
      if (path === '/admin/plugins') return { items: plugins, extensions, kernelApi: '2.0' }
      if (path === '/admin/plugins/reload') {
        return { items: [plugins[3]], extensions: [], kernelApi: '2.0' }
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    await buttonWithText(wrapper.find('.page-head'), '重新扫描插件源').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/plugins/reload', { method: 'POST' })
    expect(message.success).toHaveBeenCalledWith('已重新扫描插件源')
    expect(wrapper.findAll('.plugin-card')).toHaveLength(1)

    mockApi.mockRejectedValueOnce(new Error('重载失败'))
    await buttonWithText(wrapper.find('.page-head'), '重新扫描插件源').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('重载失败')
  })

  it('toggles plugins and handles error status, unknown error and request failure', async () => {
    let toggleResponse: any = { item: { status: 'disabled' } }
    let rejectToggle = false
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/plugins') return { items: plugins, extensions, kernelApi: '2.0' }
      if (path.includes('/disable') || path.includes('/enable')) {
        if (rejectToggle) throw new Error('切换失败')
        return toggleResponse
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    const coreCard = cardByName(wrapper, '媒体类型')
    await coreCard.find('.n-switch').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/plugins/core.kind/disable', { method: 'POST' })
    expect(message.success).toHaveBeenCalledWith('已停用「媒体类型」')

    toggleResponse = { item: { status: 'error', error: '崩溃' } }
    await cardByName(wrapper, '媒体类型').find('.n-switch').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('插件启用失败：崩溃')

    toggleResponse = { item: { status: 'error' } }
    await cardByName(wrapper, '媒体类型').find('.n-switch').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('插件启用失败：未知错误')

    toggleResponse = { item: { status: 'running' } }
    await cardByName(wrapper, '第三方插件').find('.n-switch').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/plugins/third.party/enable', { method: 'POST' })
    expect(message.success).toHaveBeenCalledWith('已启用「第三方插件」')

    rejectToggle = true
    await cardByName(wrapper, '媒体类型').find('.n-switch').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('切换失败')
  })

  it('shows loading state on switch while toggle request is pending', async () => {
    let resolveToggle!: (value: any) => void
    mockApi.mockImplementation(async (path: string) => {
      if (path === '/admin/plugins') return { items: plugins, extensions, kernelApi: '2.0' }
      if (path.includes('/disable')) return new Promise((resolve) => (resolveToggle = resolve))
      return {}
    })
    const wrapper = mountView()
    await flushPromises()
    await cardByName(wrapper, '媒体类型').find('.n-switch').trigger('click')
    await flushPromises()
    expect(cardByName(wrapper, '媒体类型').find('.n-switch').attributes('data-loading')).toBe('true')
    resolveToggle({ item: { status: 'disabled' } })
    await flushPromises()
    expect(cardByName(wrapper, '媒体类型').find('.n-switch').attributes('data-loading')).toBeUndefined()
  })

  it('restarts plugins with success and error handling', async () => {
    let failRestart = false
    let restartItem: any = {}
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/plugins') return { items: plugins, extensions, kernelApi: '2.0' }
      if (path.endsWith('/restart') && options.method === 'POST') {
        if (failRestart) throw new Error('重启失败')
        return { item: restartItem }
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    await buttonWithText(cardByName(wrapper, '媒体类型'), '重启').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/plugins/core.kind/restart', { method: 'POST' })
    expect(message.success).toHaveBeenCalledWith('已重启「媒体类型」')

    restartItem = { status: 'error', error: '端口被占用' }
    await buttonWithText(cardByName(wrapper, '媒体类型'), '重启').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('插件重启失败：端口被占用')

    failRestart = true
    await buttonWithText(cardByName(wrapper, '媒体类型'), '重启').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('重启失败')
  })

  it('opens config drawer with schema fields and saves hot-restarted config', async () => {
    let savedBody: any
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/plugins') return { items: plugins, extensions, kernelApi: '2.0' }
      if (path.endsWith('/config') && options.method === 'PUT') {
        savedBody = options.body
        return { item: { status: 'running' } }
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    const coreCard = cardByName(wrapper, '媒体类型')
    await buttonWithText(coreCard, '配置').trigger('click')

    expect(wrapper.find('.n-drawer-title').text()).toBe('配置 · 媒体类型')
    expect(wrapper.find('.n-drawer').exists()).toBe(true)
    expect(wrapper.find('.n-drawer a').attributes('href')).toBe('https://example.com/plugin')
    const switches = wrapper.findAll('.n-drawer .n-switch')
    expect(switches).toHaveLength(1)
    expect(switches[0].attributes('data-value')).toBe('true')
    const numberInputs = wrapper.findAll('.n-drawer input[type="number"]')
    expect(numberInputs).toHaveLength(2)
    expect((numberInputs[0].element as HTMLInputElement).value).toBe('5')
    expect((numberInputs[1].element as HTMLInputElement).value).toBe('')
    expect(wrapper.find('.n-drawer input[type="password"]').exists()).toBe(true)
    expect((wrapper.find('.n-drawer input[type="password"]').element as HTMLInputElement).placeholder).toBe('输入 token')
    const textInputs = wrapper.findAll('.n-drawer input[type="text"]')
    expect(textInputs).toHaveLength(2)
    expect((textInputs[0].element as HTMLInputElement).value).toBe('http://localhost')
    expect((textInputs[1].element as HTMLInputElement).value).toBe('value')
    expect(wrapper.find('.n-drawer .n-form-item-label').text()).toBeTruthy()

    await switches[0].trigger('click')
    await wrapper.find('.n-drawer input[type="password"]').setValue('secret-token')
    await buttonWithText(wrapper.find('.n-drawer-footer'), '保存配置').trigger('click')
    await flushPromises()

    expect(savedBody).toEqual({
      config: {
        enabled: false,
        count: 5,
        token: 'secret-token',
        endpoint: 'http://localhost',
        extra: 'value',
      },
    })
    expect(message.success).toHaveBeenCalledWith('配置已保存，插件已热重启')
    expect(wrapper.find('.n-drawer').exists()).toBe(false)
    expect(mockApi).toHaveBeenCalledWith('/admin/plugins/core.kind/config', {
      method: 'PUT',
      body: savedBody,
    })
  })

  it('saves config without hot restart message and reports request failures', async () => {
    let fail = false
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/plugins') return { items: plugins, extensions, kernelApi: '2.0' }
      if (path.endsWith('/config') && options.method === 'PUT') {
        if (fail) throw new Error('配置保存失败')
        return { item: { status: 'disabled' } }
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    await buttonWithText(cardByName(wrapper, '媒体类型'), '配置').trigger('click')
    await buttonWithText(wrapper.find('.n-drawer-footer'), '保存配置').trigger('click')
    await flushPromises()
    expect(message.success).toHaveBeenCalledWith('配置已保存')

    await buttonWithText(cardByName(wrapper, '媒体类型'), '配置').trigger('click')
    fail = true
    await buttonWithText(wrapper.find('.n-drawer-footer'), '保存配置').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('配置保存失败')
    expect(wrapper.find('.n-drawer').exists()).toBe(true)
  })

  it('edits raw JSON config and validates JSON errors', async () => {
    let savedBody: any
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/plugins') return { items: plugins, extensions, kernelApi: '2.0' }
      if (path.endsWith('/config') && options.method === 'PUT') {
        savedBody = options.body
        return { item: { status: 'running' } }
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    await buttonWithText(cardByName(wrapper, '无 Schema 插件'), '配置').trigger('click')
    expect(wrapper.find('.n-drawer-title').text()).toBe('配置 · 无 Schema 插件')
    const textarea = wrapper.find('.n-drawer textarea')
    expect((textarea.element as HTMLTextAreaElement).value).toBe('{}')

    await textarea.setValue('{bad json')
    await buttonWithText(wrapper.find('.n-drawer-footer'), '保存配置').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('JSON 格式不正确')
    expect(savedBody).toBeUndefined()
    expect(wrapper.find('.n-drawer').exists()).toBe(true)

    await textarea.setValue('[]')
    await buttonWithText(wrapper.find('.n-drawer-footer'), '保存配置').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('配置必须是合法的 JSON 对象')
    expect(savedBody).toBeUndefined()
    expect(wrapper.find('.n-drawer').exists()).toBe(true)

    await textarea.setValue('{"foo":"baz"}')
    await buttonWithText(wrapper.find('.n-drawer-footer'), '保存配置').trigger('click')
    await flushPromises()
    expect(savedBody).toEqual({ config: { foo: 'baz' } })
    expect(wrapper.find('.n-drawer').exists()).toBe(false)

    await buttonWithText(cardByName(wrapper, '无 Schema 插件'), '配置').trigger('click')
    await wrapper.find('.n-drawer textarea').setValue('')
    await buttonWithText(wrapper.find('.n-drawer-footer'), '保存配置').trigger('click')
    await flushPromises()
    expect(savedBody).toEqual({ config: {} })

    await buttonWithText(cardByName(wrapper, '无 Schema 插件'), '配置').trigger('click')
    await wrapper.find('.n-drawer-footer').findAll('button')[0].trigger('click')
    expect(wrapper.find('.n-drawer').exists()).toBe(false)
  })

  it('filters plugins by text and status and hides unsafe homepage links', async () => {
    const unsafe = { ...plugins[0], id: 'unsafe.plugin', name: '可疑主页插件', homepage: 'javascript:alert(1)' }
    mockApi.mockResolvedValue({ items: [unsafe, ...plugins.slice(1)], extensions, kernelApi: '2.0' })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.find('.filters').text()).toContain('显示 5 / 5 个插件')
    const search = wrapper.find('.filters input')
    await search.setValue('broken')
    expect(wrapper.findAll('.plugin-card')).toHaveLength(1)
    expect(wrapper.text()).toContain('异常插件')
    await search.setValue('no-such-plugin')
    expect(wrapper.find('.plugin-card').exists()).toBe(false)
    expect(wrapper.text()).toContain('没有匹配的插件')
    await search.setValue('')
    await wrapper.find('.filters select').setValue('error')
    expect(wrapper.findAll('.plugin-card')).toHaveLength(1)
    await wrapper.find('.filters select').setValue('all')
    await buttonWithText(cardByName(wrapper, '可疑主页插件'), '配置').trigger('click')
    expect(wrapper.find('.n-drawer a').exists()).toBe(false)
  })

  it('reports config saved but restart failed and skips cleared numbers', async () => {
    let savedBody: any
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/plugins') return { items: plugins, extensions, kernelApi: '2.0' }
      if (path.endsWith('/config') && options.method === 'PUT') {
        savedBody = options.body
        return { item: { status: 'error', error: '启动崩溃' } }
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()
    await buttonWithText(cardByName(wrapper, '媒体类型'), '配置').trigger('click')
    const numberInputs = wrapper.findAll('.n-drawer input[type="number"]')
    await numberInputs[0].setValue('')
    await buttonWithText(wrapper.find('.n-drawer-footer'), '保存配置').trigger('click')
    await flushPromises()
    expect(savedBody.config).not.toHaveProperty('count')
    expect(savedBody.config).not.toHaveProperty('emptyNumber')
    expect(message.error).toHaveBeenCalledWith('配置已保存，但插件重启失败：启动崩溃')
    expect(wrapper.find('.n-drawer').exists()).toBe(false)
  })

  it('resets config form between different plugins', async () => {
    mockApi.mockResolvedValue({ items: plugins, extensions, kernelApi: '2.0' })
    const wrapper = mountView()
    await flushPromises()

    await buttonWithText(cardByName(wrapper, '媒体类型'), '配置').trigger('click')
    expect(wrapper.findAll('.n-drawer .n-form-item')).toHaveLength(6)
    await wrapper.find('.n-drawer-footer').findAll('button')[0].trigger('click')
    await buttonWithText(cardByName(wrapper, '第三方插件'), '配置').trigger('click')
    expect(wrapper.find('.n-drawer textarea').exists()).toBe(true)
    expect(wrapper.findAll('.n-drawer .n-form-item')).toHaveLength(0)
    expect(wrapper.find('.n-drawer a').exists()).toBe(false)
  })
})
