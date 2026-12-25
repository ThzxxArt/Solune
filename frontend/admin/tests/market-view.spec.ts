import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

vi.mock('naive-ui', () => import('./helpers/naive-mock'))
vi.mock('@/lib/api', () => import('./helpers/api-mock'))
vi.mock('@/ui', () => import('./helpers/ui-mock'))

import { api } from '@/lib/api'
import { message } from '@/ui'
import MarketView from '@/views/MarketView.vue'

const mockApi = vi.mocked(api)

function mountView() {
  return mount(MarketView)
}

function buttonWithText(root: { findAll: (selector: string) => any[] }, text: string) {
  const button = root.findAll('button').find((b) => b.text().includes(text))
  if (!button) throw new Error(`button not found: ${text}`)
  return button
}

function cardByName(wrapper: ReturnType<typeof mountView>, name: string) {
  const card = wrapper.findAll('.market-card').find((c) => c.text().includes(name))
  if (!card) throw new Error(`card not found: ${name}`)
  return card
}

const plugins = [
  {
    id: 'meta.douban',
    name: '豆瓣刮削',
    icon: '🎬',
    version: '1.2.0',
    description: '从豆瓣获取元数据',
    type: ['metadata', 'scraper'],
    authors: ['Alice', 'Bob'],
    license: 'MIT',
    installed: false,
    updateAvailable: false,
    signatureValid: true,
    availableVersions: ['1.0.0', '1.2.0'],
  },
  {
    id: 'notify.webhook',
    name: '',
    icon: '',
    version: '2.0.0',
    description: '',
    type: [],
    authors: [],
    license: '',
    installed: true,
    updateAvailable: true,
    signatureValid: true,
    installedVersion: '1.0.0',
    installedSource: 'data-dir',
    availableVersions: ['2.0.0'],
  },
  {
    id: 'core.builtin',
    name: '内置扩展',
    icon: '⚙️',
    version: '0.1.0',
    description: '随系统附带',
    type: ['service'],
    authors: ['Solune'],
    license: 'Apache-2.0',
    installed: true,
    updateAvailable: false,
    signatureValid: false,
    signatureError: 'Ed25519 签名不匹配',
    installedVersion: '0.1.0',
    installedSource: 'builtin',
  },
  {
    id: 'unsigned.plugin',
    name: '',
    icon: '',
    version: '0.0.1',
    description: undefined,
    type: undefined,
    authors: undefined,
    license: '',
    installed: false,
    updateAvailable: false,
    signatureValid: false,
  },
  {
    id: 'local.plugins',
    name: '本地通知',
    icon: '🔔',
    version: '1.1.0',
    description: '发送系统通知',
    type: ['notify'],
    authors: ['Local'],
    license: 'MIT',
    installed: true,
    updateAvailable: true,
    signatureValid: true,
    installedVersion: '1.0.5',
    installedSource: 'data-dir',
    availableVersions: ['1.0.5', '1.1.0'],
  },
  {
    id: 'plain.plugin',
    name: '',
    icon: undefined,
    version: '0.2.0',
    description: '简单插件',
    type: ['tool'],
    authors: ['X'],
    license: '',
    installed: false,
    updateAvailable: false,
    signatureValid: true,
  },
]

const marketResponse = {
  name: '社区插件市场',
  sources: ['https://market.example/index.json', 'https://mirror.example/index.json'],
  plugins,
}

describe('MarketView.vue', () => {
  beforeEach(() => {
    mockApi.mockReset()
    vi.mocked(message.success).mockClear()
    vi.mocked(message.error).mockClear()
    vi.mocked(message.warning).mockClear()
  })

  it('shows loading state and renders all market card variants', async () => {
    let resolveLoad!: (value: any) => void
    mockApi.mockImplementationOnce(() => new Promise((resolve) => (resolveLoad = resolve)))
    const wrapper = mountView()
    expect(wrapper.text()).toContain('正在获取插件市场索引')
    expect(buttonWithText(wrapper.find('.page-head'), '刷新索引').attributes('data-loading')).toBe('true')

    resolveLoad(marketResponse)
    await flushPromises()

    expect(mockApi).toHaveBeenCalledWith('/admin/market', { query: undefined })
    expect(wrapper.find('.market-meta__title strong').text()).toBe('社区插件市场')
    expect(wrapper.text()).toContain('2 个索引源 · 已安装 3 · 可更新 2')
    expect(wrapper.findAll('.market-sources code')).toHaveLength(2)
    expect(wrapper.text()).toContain('https://market.example/index.json')
    expect(wrapper.findAll('.market-card')).toHaveLength(6)

    const cards = wrapper.findAll('.market-card')

    // Uninstalled, signed, rich metadata.
    expect(cards[0].classes()).not.toContain('installed')
    expect(cards[0].text()).toContain('豆瓣刮削')
    expect(cards[0].text()).toContain('meta.douban · v1.2.0')
    expect(cards[0].text()).toContain('从豆瓣获取元数据')
    expect(cards[0].text()).toContain('metadata')
    expect(cards[0].text()).toContain('scraper')
    expect(cards[0].text()).toContain('Alice, Bob')
    expect(cards[0].text()).toContain('· MIT')
    expect(cards[0].text()).toContain('签名校验通过')
    expect(cards[0].text()).toContain('可选版本：1.0.0 / 1.2.0')
    expect(cards[0].find('.n-tag').text()).toBe('未安装')
    expect(buttonWithText(cards[0], '安装').attributes('disabled')).toBeUndefined()

    // Installed with update, empty metadata fallbacks.
    expect(cards[1].classes()).toContain('installed')
    expect(cards[1].find('.market-card__icon').text()).toBe('🧩')
    expect(cards[1].find('.market-card__title strong').text()).toBe('notify.webhook')
    expect(cards[1].text()).toContain('（没有描述）')
    expect(cards[1].find('.n-tag').text()).toBe('可更新')
    expect(cards[1].text()).toContain('已安装 v1.0.0')
    expect(cards[1].text()).not.toContain('可选版本')
    expect(buttonWithText(cards[1], '更新到 v2.0.0').attributes('disabled')).toBeUndefined()
    expect(buttonWithText(cards[1], '卸载').attributes('disabled')).toBeUndefined()

    // Installed, up to date, invalid signature, non data-dir source.
    expect(cards[2].find('.n-tag').text()).toBe('已安装')
    expect(cards[2].text()).toContain('Ed25519 签名不匹配')
    expect(cards[2].text()).not.toContain('签名校验通过')
    expect(buttonWithText(cards[2], '已是最新').attributes('disabled')).toBeDefined()
    expect(buttonWithText(cards[2], '卸载').attributes('disabled')).toBeDefined()

    // Invalid signature with default error, missing optional fields.
    expect(cards[3].find('.market-card__icon').text()).toBe('🧩')
    expect(cards[3].find('.market-card__title strong').text()).toBe('unsigned.plugin')
    expect(cards[3].text()).toContain('（没有描述）')
    expect(cards[3].text()).toContain('签名无效')
    expect(cards[3].find('.n-tag').text()).toBe('未安装')
    expect(cards[3].find('.market-card__versions').text()).toBe('')
    expect(buttonWithText(cards[3], '安装').attributes('disabled')).toBeDefined()

    // Installed with update and full name.
    expect(cards[4].text()).toContain('本地通知')
    expect(cards[4].text()).toContain('可选版本：1.0.5 / 1.1.0')
    expect(buttonWithText(cards[4], '更新到 v1.1.0').attributes('disabled')).toBeUndefined()

    // Uninstalled with default icon and name fallback in title.
    expect(cards[5].find('.market-card__icon').text()).toBe('🧩')
    expect(cards[5].find('.market-card__title strong').text()).toBe('plain.plugin')
    expect(buttonWithText(cards[5], '安装').attributes('disabled')).toBeUndefined()

    mockApi.mockResolvedValueOnce({ ...marketResponse })
    await buttonWithText(wrapper.find('.page-head'), '刷新索引').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenLastCalledWith('/admin/market', { query: { refresh: 'true' } })
    expect(wrapper.findAll('.market-card')).toHaveLength(6)
  })

  it('renders empty state with default market metadata', async () => {
    mockApi.mockResolvedValueOnce({})
    const wrapper = mountView()
    await flushPromises()

    expect(mockApi).toHaveBeenCalledWith('/admin/market', { query: undefined })
    expect(wrapper.find('.market-meta__title strong').text()).toBe('插件市场')
    expect(wrapper.text()).toContain('尚未配置索引源')
    expect(wrapper.find('.market-sources').exists()).toBe(false)
    expect(wrapper.text()).toContain('市场里还没有插件')
    expect(wrapper.findAll('.market-card')).toHaveLength(0)
  })

  it('renders error state and retries with a refresh request', async () => {
    mockApi.mockRejectedValueOnce(new Error('502 Bad Gateway'))
    const wrapper = mountView()
    await flushPromises()

    expect(wrapper.text()).toContain('暂时无法访问插件市场')
    expect(wrapper.text()).toContain('502 Bad Gateway')
    expect(wrapper.text()).toContain('SOLUNE_MARKET_URLS')
    expect(wrapper.find('.market-grid').exists()).toBe(false)

    let resolveRetry!: (value: any) => void
    mockApi.mockImplementationOnce(() => new Promise((resolve) => (resolveRetry = resolve)))
    await buttonWithText(wrapper, '重试').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenLastCalledWith('/admin/market', { query: { refresh: 'true' } })
    expect(buttonWithText(wrapper.find('.page-head'), '刷新索引').attributes('data-loading')).toBe('true')

    resolveRetry(marketResponse)
    await flushPromises()
    expect(wrapper.findAll('.market-card')).toHaveLength(6)
    expect(wrapper.text()).not.toContain('暂时无法访问插件市场')
  })

  it('keeps stale market data with a warning when a refresh fails', async () => {
    mockApi
      .mockResolvedValueOnce(marketResponse)
      .mockRejectedValueOnce(new Error('网络中断'))
      .mockResolvedValueOnce(marketResponse)
    const wrapper = mountView()
    await flushPromises()
    await buttonWithText(wrapper.find('.page-head'), '刷新索引').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.market-card')).toHaveLength(6)
    expect(wrapper.find('.refresh-warning').text()).toContain('刷新失败：网络中断')
    expect(wrapper.find('.market-state').exists()).toBe(false)
    await buttonWithText(wrapper.find('.refresh-warning'), '重试').trigger('click')
    await flushPromises()
    expect(wrapper.find('.refresh-warning').exists()).toBe(false)
  })

  it('keeps the newest market response when refresh requests finish out of order', async () => {
    let resolveOld!: (value: any) => void
    let resolveNew!: (value: any) => void
    mockApi
      .mockResolvedValueOnce(marketResponse)
      .mockImplementationOnce(() => new Promise((resolve) => (resolveOld = resolve)))
      .mockImplementationOnce(() => new Promise((resolve) => (resolveNew = resolve)))
    const wrapper = mountView()
    await flushPromises()

    await buttonWithText(wrapper.find('.page-head'), '刷新索引').trigger('click')
    await flushPromises()
    await buttonWithText(wrapper.find('.page-head'), '刷新索引').trigger('click')
    await flushPromises()

    resolveNew({ ...marketResponse, name: '新索引' })
    await flushPromises()
    expect(wrapper.find('.market-meta__title strong').text()).toBe('新索引')

    resolveOld({ ...marketResponse, name: '旧索引' })
    await flushPromises()
    expect(wrapper.find('.market-meta__title strong').text()).toBe('新索引')
    expect(wrapper.findAll('.market-card')).toHaveLength(6)
  })

  it('installs plugins with loading state, success, warnings and errors', async () => {
    let holdInstall = false
    let resolveInstall!: (value: any) => void
    let installResponse: any = { ok: true, version: '1.2.0' }
    let rejectInstall = false
    const installBodies: any[] = []
    let marketCalls = 0
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/market') {
        marketCalls += 1
        return marketResponse
      }
      if (path === '/admin/market/install') {
        installBodies.push(options.body)
        if (holdInstall) return new Promise((resolve) => (resolveInstall = resolve))
        if (rejectInstall) throw new Error('安装超时')
        return installResponse
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()
    expect(marketCalls).toBe(1)

    holdInstall = true
    await buttonWithText(cardByName(wrapper, '豆瓣刮削'), '安装').trigger('click')
    await flushPromises()
    expect(buttonWithText(cardByName(wrapper, '豆瓣刮削'), '安装').attributes('data-loading')).toBe('true')
    expect(mockApi).toHaveBeenCalledWith('/admin/market/install', { method: 'POST', body: { pluginId: 'meta.douban' } })
    holdInstall = false
    resolveInstall({ ok: true, version: '1.2.0' })
    await flushPromises()
    expect(message.success).toHaveBeenLastCalledWith('「豆瓣刮削」v1.2.0 已安装并启用')
    expect(buttonWithText(cardByName(wrapper, '豆瓣刮削'), '安装').attributes('data-loading')).toBeUndefined()
    expect(marketCalls).toBe(2)

    installResponse = { ok: false, error: '启动崩溃' }
    await buttonWithText(cardByName(wrapper, '豆瓣刮削'), '安装').trigger('click')
    await flushPromises()
    expect(message.warning).toHaveBeenLastCalledWith('已安装但启动失败：启动崩溃')

    installResponse = { ok: false }
    await buttonWithText(cardByName(wrapper, '豆瓣刮削'), '安装').trigger('click')
    await flushPromises()
    expect(message.warning).toHaveBeenLastCalledWith('已安装但启动失败：未知错误')

    installResponse = { ok: true, version: '0.2.0' }
    await buttonWithText(cardByName(wrapper, 'plain.plugin'), '安装').trigger('click')
    await flushPromises()
    expect(message.success).toHaveBeenLastCalledWith('「plain.plugin」v0.2.0 已安装并启用')
    expect(installBodies.at(-1)).toEqual({ pluginId: 'plain.plugin' })

    rejectInstall = true
    const beforeCalls = marketCalls
    await buttonWithText(cardByName(wrapper, '豆瓣刮削'), '安装').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenLastCalledWith('安装超时')
    expect(marketCalls).toBe(beforeCalls)
  })

  it('updates plugins with loading state, success, warnings and errors', async () => {
    let holdUpdate = false
    let resolveUpdate!: (value: any) => void
    let updateResponse: any = { ok: true, version: '2.0.0' }
    let rejectUpdate = false
    let marketCalls = 0
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/market') {
        marketCalls += 1
        return marketResponse
      }
      if (path === '/admin/market/update') {
        if (holdUpdate) return new Promise((resolve) => (resolveUpdate = resolve))
        if (rejectUpdate) throw new Error('更新超时')
        return updateResponse
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    holdUpdate = true
    await buttonWithText(cardByName(wrapper, 'notify.webhook'), '更新到 v2.0.0').trigger('click')
    await flushPromises()
    expect(buttonWithText(cardByName(wrapper, 'notify.webhook'), '更新到 v2.0.0').attributes('data-loading')).toBe('true')
    expect(mockApi).toHaveBeenCalledWith('/admin/market/update', { method: 'POST', body: { pluginId: 'notify.webhook' } })
    holdUpdate = false
    resolveUpdate({ ok: true, version: '2.0.0' })
    await flushPromises()
    expect(message.success).toHaveBeenLastCalledWith('「notify.webhook」已更新到 v2.0.0')
    expect(buttonWithText(cardByName(wrapper, 'notify.webhook'), '更新到 v2.0.0').attributes('data-loading')).toBeUndefined()
    expect(marketCalls).toBe(2)

    updateResponse = { ok: true, version: '1.1.0' }
    await buttonWithText(cardByName(wrapper, '本地通知'), '更新到 v1.1.0').trigger('click')
    await flushPromises()
    expect(message.success).toHaveBeenLastCalledWith('「本地通知」已更新到 v1.1.0')

    updateResponse = { ok: false, error: '新版启动失败' }
    await buttonWithText(cardByName(wrapper, 'notify.webhook'), '更新到 v2.0.0').trigger('click')
    await flushPromises()
    expect(message.warning).toHaveBeenLastCalledWith('已更新但启动失败：新版启动失败')

    updateResponse = { ok: false }
    await buttonWithText(cardByName(wrapper, 'notify.webhook'), '更新到 v2.0.0').trigger('click')
    await flushPromises()
    expect(message.warning).toHaveBeenLastCalledWith('已更新但启动失败：未知错误')

    rejectUpdate = true
    const beforeCalls = marketCalls
    await buttonWithText(cardByName(wrapper, 'notify.webhook'), '更新到 v2.0.0').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenLastCalledWith('更新超时')
    expect(marketCalls).toBe(beforeCalls)
  })

  it('uninstalls plugins with loading state, success and errors', async () => {
    let holdUninstall = false
    let resolveUninstall!: (value: any) => void
    let rejectUninstall = false
    let marketCalls = 0
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/market') {
        marketCalls += 1
        return marketResponse
      }
      if (path === '/admin/market/uninstall') {
        if (holdUninstall) return new Promise((resolve) => (resolveUninstall = resolve))
        if (rejectUninstall) throw new Error('卸载失败')
        return {}
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    holdUninstall = true
    await buttonWithText(cardByName(wrapper, 'notify.webhook'), '卸载').trigger('click')
    expect(mockApi).not.toHaveBeenCalledWith('/admin/market/uninstall', expect.anything())
    await cardByName(wrapper, 'notify.webhook').find('.popconfirm-confirm').trigger('click')
    await flushPromises()
    expect(buttonWithText(cardByName(wrapper, 'notify.webhook'), '卸载').attributes('data-loading')).toBe('true')
    expect(mockApi).toHaveBeenCalledWith('/admin/market/uninstall', {
      method: 'POST',
      body: { pluginId: 'notify.webhook' },
    })
    holdUninstall = false
    resolveUninstall({})
    await flushPromises()
    expect(message.success).toHaveBeenLastCalledWith('已卸载「notify.webhook」')
    expect(buttonWithText(cardByName(wrapper, 'notify.webhook'), '卸载').attributes('data-loading')).toBeUndefined()
    expect(marketCalls).toBe(2)

    await buttonWithText(cardByName(wrapper, '本地通知'), '卸载').trigger('click')
    await cardByName(wrapper, '本地通知').find('.popconfirm-confirm').trigger('click')
    await flushPromises()
    expect(message.success).toHaveBeenLastCalledWith('已卸载「本地通知」')
    expect(marketCalls).toBe(3)

    rejectUninstall = true
    await buttonWithText(cardByName(wrapper, '本地通知'), '卸载').trigger('click')
    await cardByName(wrapper, '本地通知').find('.popconfirm-confirm').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenLastCalledWith('卸载失败')
    expect(marketCalls).toBe(3)
  })
})
