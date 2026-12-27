import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

vi.mock('naive-ui', () => import('./helpers/naive-mock'))
vi.mock('@/lib/api', () => import('./helpers/api-mock'))
vi.mock('@/ui', () => import('./helpers/ui-mock'))

import { api } from '@/lib/api'
import { message } from '@/ui'
import StoragesView from '@/views/StoragesView.vue'

const mockApi = vi.mocked(api)
const mountedWrappers: ReturnType<typeof mount>[] = []

function mountView() {
  const wrapper = mount(StoragesView)
  mountedWrappers.push(wrapper)
  return wrapper
}

function buttonWithText(root: ReturnType<typeof mount>, text: string) {
  const button = root.findAll('button').find((b) => b.text().includes(text))
  if (!button) throw new Error(`button not found: ${text}`)
  return button
}

const local = { id: 'local', pluginId: 'local', name: '本地存储', config: {}, enabled: true, builtin: true }
const webdav = {
  id: 's1',
  pluginId: 'storage.webdav',
  name: '家庭 NAS',
  config: { url: 'https://dav.example.com/media', username: 'u', password: 'secret', verify_tls: true },
  enabled: true,
  builtin: false,
}
const smb = {
  id: 's2',
  pluginId: 'storage.smb',
  name: 'SMB 共享',
  config: { server: 'nas.local', share: 'media' },
  enabled: false,
  builtin: false,
}
const cloud = {
  id: 's3',
  pluginId: 'storage.cloud',
  name: '阿里云盘',
  config: { provider: 'aliyun', refresh_token: 'r' },
  enabled: true,
  builtin: false,
}
const plugins = [
  { pluginId: 'local', label: '本地存储' },
  { pluginId: 'storage.webdav', label: 'WebDAV 远程存储' },
  { pluginId: 'storage.smb', label: 'SMB / CIFS 存储' },
  { pluginId: 'storage.cloud', label: '云盘存储（阿里云盘 / 115 / 夸克）' },
  { pluginId: 'storage.custom', label: '自定义存储' },
]

describe('StoragesView.vue', () => {
  beforeEach(() => {
    mockApi.mockReset()
    vi.mocked(message.success).mockClear()
    vi.mocked(message.error).mockClear()
    vi.mocked(message.warning).mockClear()
  })

  afterEach(() => {
    for (const wrapper of mountedWrappers.splice(0)) wrapper.unmount()
  })

  it('loads and renders storage cards with config summaries', async () => {
    mockApi.mockResolvedValueOnce({ items: [local, webdav, smb, cloud], availablePlugins: plugins })
    const wrapper = mountView()
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/storages')
    expect(wrapper.findAll('.storage-card')).toHaveLength(4)
    expect(wrapper.find('.storage-grid').text()).toContain('本地存储')
    expect(wrapper.find('.storage-grid').text()).toContain('WebDAV · https://dav.example.com/media')
    expect(wrapper.find('.storage-grid').text()).toContain('SMB · \\\\nas.local\\media')
    expect(wrapper.find('.storage-grid').text()).toContain('云盘 · 阿里云盘')
    expect(wrapper.findAll('.storage-card')[0].text()).toContain('内置')
    expect(wrapper.findAll('.storage-card')[2].text()).toContain('已停用')
    // builtin local storage cannot be deleted; remote ones can
    expect(wrapper.findAll('.storage-card')[0].find('.n-popconfirm').exists()).toBe(false)
    expect(wrapper.findAll('.storage-card')[1].find('.n-popconfirm').exists()).toBe(true)
  })

  it('handles load error and retry', async () => {
    mockApi.mockRejectedValueOnce(new Error('后端不可用')).mockResolvedValueOnce({ items: [], availablePlugins: plugins })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain('后端不可用')
    await buttonWithText(wrapper, '重试').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.storage-card')).toHaveLength(0)
  })

  it('keeps storage cards with a refresh warning when a manual refresh fails', async () => {
    mockApi.mockResolvedValueOnce({ items: [local, webdav], availablePlugins: plugins })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.findAll('.storage-card')).toHaveLength(2)

    mockApi.mockRejectedValueOnce(new Error('刷新失败'))
    await buttonWithText(wrapper.find('.page-head'), '刷新').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.storage-card')).toHaveLength(2)
    expect(wrapper.find('.refresh-warning').text()).toContain('刷新失败：刷新失败')

    mockApi.mockResolvedValueOnce({ items: [local], availablePlugins: plugins })
    await buttonWithText(wrapper.find('.refresh-warning'), '重试').trigger('click')
    await flushPromises()
    expect(wrapper.find('.refresh-warning').exists()).toBe(false)
    expect(wrapper.findAll('.storage-card')).toHaveLength(1)
  })

  it('creates a WebDAV storage with dynamic fields and validates required inputs', async () => {
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/storages' && (!options.method || options.method === 'GET')) {
        return { items: [local], availablePlugins: plugins }
      }
      if (path === '/admin/storages' && options.method === 'POST') return { storage: { id: 'new' } }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()
    await buttonWithText(wrapper, '新增存储').trigger('click')
    expect(wrapper.find('.n-modal-title').text()).toBe('新增存储')
    // default plugin is the first non-local plugin (webdav)
    expect(wrapper.findAll('.n-form-item').some((item) => item.text().includes('WebDAV 地址'))).toBe(true)
    const nameInput = wrapper.find('.n-modal input')
    await nameInput.setValue('新存储')
    // submit without url → required warning and no POST
    await buttonWithText(wrapper, '创建存储').trigger('click')
    expect(message.warning).toHaveBeenCalledWith('请填写「WebDAV 地址」')
    // name missing warning
    await nameInput.setValue('   ')
    await buttonWithText(wrapper, '创建存储').trigger('click')
    expect(message.warning).toHaveBeenCalledWith('请填写存储名称')
    await nameInput.setValue('新 WebDAV')
    const inputs = wrapper.findAll('.n-modal input')
    // url, username, password, verify switch
    await inputs[1].setValue('https://dav/new')
    await inputs[2].setValue('alice')
    await inputs[3].setValue('pw')
    await wrapper.find('.n-modal .n-switch').trigger('click')
    await buttonWithText(wrapper, '创建存储').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/storages', {
      method: 'POST',
      body: {
        pluginId: 'storage.webdav',
        name: '新 WebDAV',
        config: { url: 'https://dav/new', username: 'alice', password: 'pw', verify_tls: false },
        enabled: true,
      },
    })
    expect(message.success).toHaveBeenCalledWith('存储已创建，可在媒体库路径中选择它')
    expect(wrapper.find('.n-modal').exists()).toBe(false)
  })

  it('preserves unknown storage config fields on edit and hides toggling for builtin storage', async () => {
    const rich = {
      ...webdav,
      config: {
        url: 'https://dav.example.com/media',
        username: 'u',
        password: 'secret',
        verify_tls: true,
        timeout_seconds: 75,
        custom_flag: 'keep-me',
      },
    }
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/storages' && (!options.method || options.method === 'GET')) {
        return { items: [local, rich], availablePlugins: plugins }
      }
      if (path === '/admin/storages/s1' && options.method === 'PATCH') return { storage: rich }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()
    // builtin local storage cannot be disabled from the card
    expect(wrapper.findAll('.storage-card')[0].text()).not.toContain('停用')
    await buttonWithText(wrapper.findAll('.storage-card')[1], '编辑').trigger('click')
    const fields = wrapper.findAll('.n-modal .n-form-item')
    expect(fields.some((field) => field.text().includes('超时时间'))).toBe(true)
    const timeoutInput = wrapper.find('.n-modal input[type="number"]')
    expect((timeoutInput.element as HTMLInputElement).value).toBe('75')
    await wrapper.find('.n-modal input[type="text"]').setValue('更新后的 NAS')
    await buttonWithText(wrapper, '保存修改').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/storages/s1', {
      method: 'PATCH',
      body: {
        name: '更新后的 NAS',
        config: {
          url: 'https://dav.example.com/media',
          username: 'u',
          password: 'secret',
          verify_tls: true,
          timeout_seconds: 75,
          custom_flag: 'keep-me',
        },
      },
    })
  })

  it('validates whitespace-only required fields, ports and timeouts before saving', async () => {
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/storages' && (!options.method || options.method === 'GET')) {
        return { items: [local], availablePlugins: plugins }
      }
      if (path === '/admin/storages' && options.method === 'POST') return { storage: { id: 'new' } }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()
    await buttonWithText(wrapper, '新增存储').trigger('click')
    await wrapper.find('.n-modal input').setValue('校验存储')
    await wrapper.findAll('.n-modal .n-select')[0].setValue('storage.smb')
    const smbInputs = wrapper.findAll('.n-modal input')
    // name, server, share, username, password, port
    await smbInputs[1].setValue('   ')
    await smbInputs[2].setValue('media')
    await buttonWithText(wrapper, '创建存储').trigger('click')
    expect(message.warning).toHaveBeenCalledWith('请填写「服务器」')
    await smbInputs[1].setValue('  nas.local  ')
    await smbInputs[2].setValue('  media  ')
    await wrapper.find('.n-modal input[type="number"]').setValue('70000')
    await buttonWithText(wrapper, '创建存储').trigger('click')
    expect(message.warning).toHaveBeenCalledWith('「端口」必须是 1–65535 的整数')

    await wrapper.findAll('.n-modal .n-select')[0].setValue('storage.webdav')
    const webdavInputs = wrapper.findAll('.n-modal input')
    await webdavInputs[1].setValue('  https://dav.example.com/root  ')
    await wrapper.find('.n-modal input[type="number"]').setValue('999')
    await buttonWithText(wrapper, '创建存储').trigger('click')
    expect(message.warning).toHaveBeenCalledWith('「超时时间（秒）」必须在 1–300 之间')
    await wrapper.find('.n-modal input[type="number"]').setValue('30')
    await buttonWithText(wrapper, '创建存储').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/storages', {
      method: 'POST',
      body: {
        pluginId: 'storage.webdav',
        name: '校验存储',
        config: {
          url: 'https://dav.example.com/root',
          verify_tls: true,
          timeout_seconds: 30,
        },
        enabled: true,
      },
    })
  })

  it('supports cloud provider selection, SMB fields and generic JSON config', async () => {
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/storages' && (!options.method || options.method === 'GET')) {
        return { items: [local], availablePlugins: plugins }
      }
      if (path === '/admin/storages' && options.method === 'POST') return { storage: { id: 'new' } }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()
    await buttonWithText(wrapper, '新增存储').trigger('click')
    const selects = wrapper.findAll('.n-modal .n-select')
    // plugin select is the first select in the modal
    await selects[0].setValue('storage.cloud')
    await wrapper.find('.n-modal input').setValue('我的云盘')
    expect(wrapper.find('.n-modal').text()).toContain('云盘类型')
    // provider select is added after plugin select
    const cloudSelects = wrapper.findAll('.n-modal .n-select')
    await cloudSelects[1].setValue('115')
    const inputs = wrapper.findAll('.n-modal input')
    // name, refresh_token, drive_id, cookie, base_url → fill cookie
    await inputs[3].setValue('cookie=abc')
    await buttonWithText(wrapper, '创建存储').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/storages', {
      method: 'POST',
      body: {
        pluginId: 'storage.cloud',
        name: '我的云盘',
        config: { provider: '115', cookie: 'cookie=abc' },
        enabled: true,
      },
    })
    // switch to SMB and verify server/share fields
    mockApi.mockClear()
    await buttonWithText(wrapper, '新增存储').trigger('click')
    await wrapper.findAll('.n-modal .n-select')[0].setValue('storage.smb')
    expect(wrapper.find('.n-modal').text()).toContain('服务器')
    expect(wrapper.find('.n-modal').text()).toContain('共享名')
    await wrapper.find('.n-modal input').setValue('SMB 存储')
    const smbInputs = wrapper.findAll('.n-modal input')
    await smbInputs[1].setValue('nas')
    await smbInputs[2].setValue('media')
    await wrapper.findAll('.n-modal .n-input-number')[0].setValue('445')
    await buttonWithText(wrapper, '创建存储').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/storages', {
      method: 'POST',
      body: {
        pluginId: 'storage.smb',
        name: 'SMB 存储',
        config: { server: 'nas', share: 'media', port: 445 },
        enabled: true,
      },
    })
    // unknown plugin falls back to raw JSON config
    mockApi.mockClear()
    await buttonWithText(wrapper, '新增存储').trigger('click')
    await wrapper.findAll('.n-modal .n-select')[0].setValue('storage.custom')
    const textarea = wrapper.find('.n-modal textarea')
    expect(textarea.exists()).toBe(true)
    await wrapper.find('.n-modal input').setValue('未知插件')
    await textarea.setValue('not-json')
    await buttonWithText(wrapper, '创建存储').trigger('click')
    expect(message.warning).toHaveBeenCalledWith('配置必须是合法的 JSON 对象')
    await textarea.setValue('["array"]')
    await buttonWithText(wrapper, '创建存储').trigger('click')
    expect(message.warning).toHaveBeenCalledWith('配置必须是合法的 JSON 对象')
    await textarea.setValue('{"token": "x"}')
    await buttonWithText(wrapper, '创建存储').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/storages', {
      method: 'POST',
      body: {
        pluginId: 'storage.custom',
        name: '未知插件',
        config: { token: 'x' },
        enabled: true,
      },
    })
  })

  it('edits, toggles and deletes storages with success and error handling', async () => {
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/storages' && (!options.method || options.method === 'GET')) {
        return { items: [local, webdav], availablePlugins: plugins }
      }
      if (path === '/admin/storages/s1' && options.method === 'PATCH') return { storage: webdav }
      if (path === '/admin/storages/s1' && options.method === 'DELETE') return { ok: true }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()
    // edit
    await buttonWithText(wrapper.findAll('.storage-card')[1], '编辑').trigger('click')
    expect(wrapper.find('.n-modal-title').text()).toBe('编辑存储')
    expect(wrapper.find('.n-modal').text()).toContain('WebDAV 地址')
    await wrapper.find('.n-modal input').setValue('更新的 NAS')
    await buttonWithText(wrapper, '保存修改').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/storages/s1', {
      method: 'PATCH',
      body: {
        name: '更新的 NAS',
        config: { url: 'https://dav.example.com/media', username: 'u', password: 'secret', verify_tls: true },
      },
    })
    expect(message.success).toHaveBeenCalledWith('存储已更新')
    // toggle
    await buttonWithText(wrapper.findAll('.storage-card')[1], '停用').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/storages/s1', { method: 'PATCH', body: { enabled: false } })
    expect(message.success).toHaveBeenCalledWith('已停用「家庭 NAS」')
    // delete via popconfirm
    await wrapper.findAll('.storage-card')[1].find('.popconfirm-confirm').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/storages/s1', { method: 'DELETE' })
    expect(message.success).toHaveBeenCalledWith('已删除「家庭 NAS」')
    // edit builtin local storage has no config fields and no delete
    await buttonWithText(wrapper.findAll('.storage-card')[0], '编辑').trigger('click')
    expect(wrapper.find('.n-modal').text()).not.toContain('WebDAV 地址')
    await buttonWithText(wrapper, '保存修改').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/storages/local', {
      method: 'PATCH',
      body: { name: '本地存储', config: {} },
    })
    // errors
    mockApi.mockRejectedValueOnce(new Error('保存失败'))
    mockApi.mockRejectedValueOnce(new Error('切换失败'))
    await buttonWithText(wrapper.findAll('.storage-card')[0], '编辑').trigger('click')
    await buttonWithText(wrapper, '保存修改').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('保存失败')
    await buttonWithText(wrapper.findAll('.storage-card')[1], '停用').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('切换失败')
    mockApi.mockRejectedValueOnce(new Error('删除失败'))
    await wrapper.findAll('.storage-card')[1].find('.popconfirm-confirm').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('删除失败')
  })
})
