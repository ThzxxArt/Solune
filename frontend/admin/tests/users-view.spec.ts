import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

vi.mock('naive-ui', () => import('./helpers/naive-mock'))
vi.mock('@/lib/api', () => import('./helpers/api-mock'))
vi.mock('@/ui', () => import('./helpers/ui-mock'))

import { api } from '@/lib/api'
import { message } from '@/ui'
import { useAuthStore } from '@/stores/auth'
import UsersView from '@/views/UsersView.vue'

const mockApi = vi.mocked(api)

function mountView() {
  return mount(UsersView)
}

function buttonWithText(root: { findAll: (selector: string) => any[] }, text: string) {
  const button = root.findAll('button').find((b) => b.text().includes(text))
  if (!button) throw new Error(`button not found: ${text}`)
  return button
}

const users = [
  {
    id: 'u1',
    username: 'root',
    displayName: 'Root',
    role: 'admin',
    disabled: false,
    lastLoginAt: '2026-01-01T10:00:00Z',
    createdAt: '2025-01-01T00:00:00Z',
  },
  {
    id: 'u2',
    username: 'alice',
    displayName: '',
    role: 'user',
    disabled: true,
    lastLoginAt: null,
    createdAt: 'bad-date',
  },
  {
    id: 'u3',
    username: 'bob',
    displayName: 'Bob',
    role: 'guest',
    disabled: false,
    lastLoginAt: '2026-01-02T10:00:00Z',
    createdAt: '2025-05-05T00:00:00Z',
  },
]

function setupAuth() {
  const auth = useAuthStore()
  auth.user = { id: 'u1', username: 'root', displayName: 'Root', role: 'admin' }
  return auth
}

describe('UsersView.vue', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    mockApi.mockReset()
    vi.mocked(message.success).mockClear()
    vi.mocked(message.error).mockClear()
    vi.mocked(message.warning).mockClear()
  })

  it('loads and renders users table, disabling delete for current user', async () => {
    let resolveLoad!: (value: any) => void
    mockApi.mockImplementationOnce(() => new Promise((resolve) => (resolveLoad = resolve)))
    setupAuth()
    const wrapper = mountView()
    expect(buttonWithText(wrapper.find('.page-head'), '刷新').attributes('data-loading')).toBe('true')

    resolveLoad({ items: users })
    await flushPromises()

    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(3)
    expect(wrapper.text()).toContain('Root')
    expect(wrapper.text()).toContain('@root')
    expect(wrapper.text()).toContain('管理员')
    expect(wrapper.text()).toContain('普通用户')
    expect(wrapper.text()).toContain('已禁用')
    expect(wrapper.text()).toContain('正常')
    const formattedLogin = new Date('2026-01-01T10:00:00Z').toLocaleString('zh-CN', { hour12: false })
    expect(wrapper.text()).toContain(formattedLogin)
    const secondRow = wrapper.findAll('.n-data-table-row')[1]
    expect(secondRow.find('.cell-lastLoginAt').text()).toBe('—')
    expect(secondRow.find('.cell-createdAt').text()).toBe('—')
    expect(wrapper.findAll('.n-data-table-row')[0].find('.cell-role .n-tag').attributes('data-type')).toBe('warning')
    expect(secondRow.find('.cell-role .n-tag').attributes('data-type')).toBe('default')
    expect(secondRow.find('.cell-disabled .n-tag').attributes('data-type')).toBe('error')
    expect(wrapper.findAll('.n-data-table-row')[2].find('.cell-disabled .n-tag').attributes('data-type')).toBe('success')

    const rows = wrapper.findAll('.n-data-table-row')
    const selfDelete = buttonWithText(rows[0].find('.cell-actions'), '删除')
    const otherDelete = buttonWithText(rows[1].find('.cell-actions'), '删除')
    expect(selfDelete.attributes('disabled')).toBeDefined()
    expect(otherDelete.attributes('disabled')).toBeUndefined()
    expect(buttonWithText(rows[2].find('.cell-actions'), '编辑').exists()).toBe(true)
  })

  it('copies a user ID to the clipboard', async () => {
    setupAuth()
    mockApi.mockResolvedValue({ items: users })
    const wrapper = mountView()
    await flushPromises()
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined)
    const row = wrapper.findAll('.n-data-table-row')[1]
    expect(row.find('.cell-id').text()).toContain('u2')
    const copyBtn = row.find('.cell-id button')
    expect(copyBtn.attributes('aria-label')).toBe('复制用户 ID')
    await copyBtn.trigger('click')
    await flushPromises()
    expect(writeText).toHaveBeenCalledWith('u2')
    expect(message.success).toHaveBeenCalledWith('已复制用户 ID')

    writeText.mockRejectedValueOnce(new Error('denied'))
    await copyBtn.trigger('click')
    await flushPromises()
    expect(message.warning).toHaveBeenCalledWith('复制失败，请手动复制用户 ID')
  })

  it('handles load failure and manual refresh', async () => {
    setupAuth()
    mockApi.mockRejectedValueOnce(new Error('用户列表失败')).mockResolvedValueOnce({ items: users })
    const wrapper = mountView()
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('用户列表失败')

    await buttonWithText(wrapper.find('.page-head'), '刷新').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(3)
  })

  it('validates and creates users with and without display names', async () => {
    const posts: any[] = []
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/users' && (!options.method || options.method === 'GET')) return { items: users }
      if (path === '/admin/users' && options.method === 'POST') {
        posts.push(options.body)
        return {}
      }
      return {}
    })
    setupAuth()
    const wrapper = mountView()
    await flushPromises()

    await buttonWithText(wrapper.find('.page-head'), '新建用户').trigger('click')
    expect(wrapper.find('.n-modal-title').text()).toBe('新建用户')
    expect(wrapper.find('.n-modal .n-switch').exists()).toBe(false)
    await buttonWithText(wrapper.find('.n-modal-footer'), '创建用户').trigger('click')
    expect(message.warning).toHaveBeenCalledWith('请填写用户名和初始密码')

    const inputs = wrapper.findAll('.n-modal input')
    await inputs[0].setValue('newuser')
    await inputs[1].setValue('')
    await inputs[2].setValue('short')
    await buttonWithText(wrapper.find('.n-modal-footer'), '创建用户').trigger('click')
    expect(message.warning).toHaveBeenCalledWith('密码至少需要 8 位')

    await inputs[1].setValue('  New User  ')
    await inputs[2].setValue('password123')
    await wrapper.find('.n-modal select').setValue('admin')
    await buttonWithText(wrapper.find('.n-modal-footer'), '创建用户').trigger('click')
    await flushPromises()
    expect(posts[0]).toEqual({
      username: 'newuser',
      displayName: 'New User',
      password: 'password123',
      role: 'admin',
    })
    expect(message.success).toHaveBeenCalledWith('用户已创建')
    expect(wrapper.find('.n-modal').exists()).toBe(false)

    await buttonWithText(wrapper.find('.page-head'), '新建用户').trigger('click')
    const inputs2 = wrapper.findAll('.n-modal input')
    await inputs2[0].setValue('  second ')
    await inputs2[1].setValue('   ')
    await inputs2[2].setValue('password123')
    await buttonWithText(wrapper.find('.n-modal-footer'), '创建用户').trigger('click')
    await flushPromises()
    expect(posts[1]).toEqual({
      username: 'second',
      displayName: undefined,
      password: 'password123',
      role: 'user',
    })
  })

  it('reports create failures and allows cancelling the modal', async () => {
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/users' && (!options.method || options.method === 'GET')) return { items: users }
      if (path === '/admin/users' && options.method === 'POST') throw new Error('创建用户失败')
      return {}
    })
    setupAuth()
    const wrapper = mountView()
    await flushPromises()

    await buttonWithText(wrapper.find('.page-head'), '新建用户').trigger('click')
    const inputs = wrapper.findAll('.n-modal input')
    await inputs[0].setValue('bad')
    await inputs[2].setValue('password123')
    await buttonWithText(wrapper.find('.n-modal-footer'), '创建用户').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('创建用户失败')
    expect(wrapper.find('.n-modal').exists()).toBe(true)

    await wrapper.find('.n-modal-footer').findAll('button')[0].trigger('click')
    expect(wrapper.find('.n-modal').exists()).toBe(false)
  })

  it('edits users, validates new password and toggles disabled state', async () => {
    const patches: any[] = []
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/users' && (!options.method || options.method === 'GET')) return { items: users }
      if (path.startsWith('/admin/users/') && options.method === 'PATCH') {
        patches.push({ path, body: options.body })
        return {}
      }
      return {}
    })
    setupAuth()
    const wrapper = mountView()
    await flushPromises()

    const secondRow = wrapper.findAll('.n-data-table-row')[1]
    await buttonWithText(secondRow.find('.cell-actions'), '编辑').trigger('click')
    expect(wrapper.find('.n-modal-title').text()).toBe('编辑用户')
    const inputs = wrapper.findAll('.n-modal input')
    expect((inputs[0].element as HTMLInputElement).value).toBe('alice')
    expect(inputs[0].attributes('disabled')).toBeDefined()
    expect((inputs[1].element as HTMLInputElement).value).toBe('')
    expect((inputs[2].element as HTMLInputElement).value).toBe('')
    expect(wrapper.find('.n-modal .n-switch').attributes('data-value')).toBe('true')
    expect(wrapper.find('.n-modal .n-switch').attributes('disabled')).toBeUndefined()

    await inputs[2].setValue('short')
    await buttonWithText(wrapper.find('.n-modal-footer'), '保存修改').trigger('click')
    expect(message.warning).toHaveBeenCalledWith('新密码至少需要 8 位')

    await inputs[1].setValue('   ')
    await inputs[2].setValue('')
    await wrapper.find('.n-modal .n-switch').trigger('click')
    await wrapper.find('.n-modal select').setValue('admin')
    await buttonWithText(wrapper.find('.n-modal-footer'), '保存修改').trigger('click')
    await flushPromises()
    expect(patches[0]).toEqual({
      path: '/admin/users/u2',
      body: { displayName: 'alice', role: 'admin', disabled: false },
    })
    expect(message.success).toHaveBeenCalledWith('用户已更新')

    const thirdRow = wrapper.findAll('.n-data-table-row')[2]
    await buttonWithText(thirdRow.find('.cell-actions'), '编辑').trigger('click')
    const inputs2 = wrapper.findAll('.n-modal input')
    await inputs2[1].setValue(' Robert ')
    await inputs2[2].setValue('newpassword')
    await buttonWithText(wrapper.find('.n-modal-footer'), '保存修改').trigger('click')
    await flushPromises()
    expect(patches[1]).toEqual({
      path: '/admin/users/u3',
      body: { displayName: 'Robert', role: 'guest', disabled: false, password: 'newpassword' },
    })

    const firstRow = wrapper.findAll('.n-data-table-row')[0]
    await buttonWithText(firstRow.find('.cell-actions'), '编辑').trigger('click')
    expect(wrapper.find('.n-modal .n-switch').attributes('disabled')).toBeDefined()
    await wrapper.find('.n-modal-footer').findAll('button')[0].trigger('click')
    expect(wrapper.find('.n-modal').exists()).toBe(false)
  })

  it('filters users by search text, role and status', async () => {
    setupAuth()
    mockApi.mockResolvedValue({ items: users })
    const wrapper = mountView()
    await flushPromises()
    const filters = wrapper.find('.filters')
    expect(filters.text()).toContain('显示 3 / 3 个用户')
    const searchInput = filters.find('input')
    await searchInput.setValue('bob')
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(1)
    expect(wrapper.text()).toContain('Bob')
    await searchInput.setValue('u1')
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(1)
    await searchInput.setValue('')
    const selects = filters.findAll('select')
    await selects[0].setValue('admin')
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(1)
    await selects[0].setValue('all')
    await selects[1].setValue('disabled')
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(1)
    await selects[1].setValue('active')
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(2)
    await selects[1].setValue('all')
    await searchInput.setValue('nobody')
    expect(wrapper.findAll('.n-data-table-row')).toHaveLength(0)
    expect(filters.text()).toContain('显示 0 / 3 个用户')
  })

  it('validates usernames, protects the current admin role and syncs self profile updates', async () => {
    const auth = setupAuth()
    let patchBody: any
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/users' && (!options.method || options.method === 'GET')) return { items: users }
      if (path === '/admin/users' && options.method === 'POST') return {}
      if (path === '/admin/users/u1' && options.method === 'PATCH') {
        patchBody = options.body
        return { user: { ...users[0], displayName: options.body.displayName } }
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    await buttonWithText(wrapper.find('.page-head'), '新建用户').trigger('click')
    const inputs = wrapper.findAll('.n-modal input')
    await inputs[0].setValue('bad name!')
    await inputs[2].setValue('password123')
    await buttonWithText(wrapper.find('.n-modal-footer'), '创建用户').trigger('click')
    expect(message.warning).toHaveBeenCalledWith('用户名需为 3–32 位字母、数字、下划线、点或短横线')
    await wrapper.find('.n-modal-footer').findAll('button')[0].trigger('click')

    await buttonWithText(wrapper.findAll('.n-data-table-row')[0].find('.cell-actions'), '编辑').trigger('click')
    const modal = wrapper.find('.n-modal')
    expect(modal.find('select').attributes('disabled')).toBeDefined()
    expect(modal.text()).toContain('不能修改当前登录账号的管理员角色')
    const editInputs = modal.findAll('input')
    await editInputs[1].setValue('新的站长名')
    await buttonWithText(modal.find('.n-modal-footer'), '保存修改').trigger('click')
    await flushPromises()
    expect(patchBody).toMatchObject({ displayName: '新的站长名', role: 'admin', disabled: false })
    expect(auth.user?.displayName).toBe('新的站长名')
  })

  it('reports edit failures', async () => {
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/users' && (!options.method || options.method === 'GET')) return { items: users }
      if (options.method === 'PATCH') throw new Error('更新用户失败')
      return {}
    })
    setupAuth()
    const wrapper = mountView()
    await flushPromises()
    await buttonWithText(wrapper.findAll('.n-data-table-row')[1].find('.cell-actions'), '编辑').trigger('click')
    await buttonWithText(wrapper.find('.n-modal-footer'), '保存修改').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('更新用户失败')
    expect(wrapper.find('.n-modal').exists()).toBe(true)
  })

  it('deletes users with success and error handling', async () => {
    let failDelete = false
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/users' && (!options.method || options.method === 'GET')) return { items: users }
      if (options.method === 'DELETE') {
        if (failDelete) throw new Error('删除用户失败')
        return {}
      }
      return {}
    })
    setupAuth()
    const wrapper = mountView()
    await flushPromises()

    await wrapper.findAll('.n-data-table-row')[1].find('.popconfirm-confirm').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/users/u2', { method: 'DELETE' })
    expect(message.success).toHaveBeenCalledWith('用户已删除')
    expect(wrapper.text()).toContain('确定删除用户「alice」及其播放历史、收藏、片单、追更与 API 密钥吗')

    failDelete = true
    await wrapper.findAll('.n-data-table-row')[2].find('.popconfirm-confirm').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('删除用户失败')
  })
})
