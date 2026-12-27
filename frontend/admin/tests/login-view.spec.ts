import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

vi.mock('naive-ui', () => import('./helpers/naive-mock'))
vi.mock('@/lib/api', () => import('./helpers/api-mock'))
vi.mock('vue-router', () => import('./helpers/router-mock'))

import { api } from '@/lib/api'
import { useAuthStore } from '@/stores/auth'
import { push, resetRouterMock } from './helpers/router-mock'
import LoginView from '@/views/LoginView.vue'

const mockApi = vi.mocked(api)

function mountLogin() {
  return mount(LoginView)
}

function inputAt(wrapper: ReturnType<typeof mountLogin>, index: number) {
  return wrapper.findAll('input').at(index)!
}

describe('LoginView.vue', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    mockApi.mockReset()
    resetRouterMock()
    push.mockReset()
    push.mockResolvedValue(undefined)
    localStorage.clear()
  })

  it('shows checking state while status request is pending', async () => {
    let resolveStatus!: (value: any) => void
    mockApi.mockImplementationOnce(() => new Promise((resolve) => (resolveStatus = resolve)))
    const wrapper = mountLogin()
    expect(wrapper.find('.login-checking').exists()).toBe(true)
    expect(wrapper.find('.login-checking').text()).toContain('正在连接服务')
    resolveStatus({ setupRequired: false })
    await flushPromises()
    expect(wrapper.find('.login-checking').exists()).toBe(false)
    expect(wrapper.find('h1').text()).toBe('登录管理后台')
    expect(wrapper.findAll('input')).toHaveLength(2)
  })

  it('shows error when auth status request fails and retries status check', async () => {
    mockApi.mockRejectedValueOnce(new Error('服务未启动'))
    const wrapper = mountLogin()
    await flushPromises()
    expect(wrapper.find('.n-alert').text()).toContain('服务未启动')
    expect(wrapper.find('h1').text()).toBe('登录管理后台')
    mockApi.mockResolvedValueOnce({ setupRequired: true, version: '1.2.3' })
    await wrapper.find('.login-alert button').trigger('click')
    await flushPromises()
    expect(wrapper.find('h1').text()).toBe('初始化管理员')
    expect(wrapper.find('.n-alert').exists()).toBe(false)
    expect(wrapper.find('.login-foot').text()).toContain('v1.2.3')
  })

  it('renders setup mode with extra fields', async () => {
    mockApi.mockResolvedValueOnce({ setupRequired: true })
    const wrapper = mountLogin()
    await flushPromises()
    expect(wrapper.find('h1').text()).toBe('初始化管理员')
    expect(wrapper.text()).toContain('首次使用，先创建管理员账号')
    expect(wrapper.findAll('input')).toHaveLength(4)
    expect(wrapper.text()).toContain('创建管理员并登录')
  })

  it('validates required fields in login mode', async () => {
    mockApi.mockResolvedValueOnce({ setupRequired: false })
    const wrapper = mountLogin()
    await flushPromises()
    await wrapper.find('button.n-button').trigger('click')
    expect(wrapper.find('.n-alert').text()).toContain('请填写用户名与密码')
    expect(mockApi).toHaveBeenCalledTimes(1)

    await inputAt(wrapper, 0).setValue('   ')
    await inputAt(wrapper, 1).setValue('secret')
    await wrapper.find('button.n-button').trigger('click')
    expect(wrapper.find('.n-alert').text()).toContain('请填写用户名与密码')
  })

  it('validates setup password length and confirmation', async () => {
    mockApi.mockResolvedValueOnce({ setupRequired: true })
    const wrapper = mountLogin()
    await flushPromises()

    await inputAt(wrapper, 1).setValue('admin')
    await inputAt(wrapper, 2).setValue('short')
    await inputAt(wrapper, 3).setValue('short')
    await wrapper.find('button.n-button').trigger('click')
    expect(wrapper.find('.n-alert').text()).toContain('密码至少 8 位')

    await inputAt(wrapper, 2).setValue('password1')
    await inputAt(wrapper, 3).setValue('password2')
    await wrapper.find('button.n-button').trigger('click')
    expect(wrapper.find('.n-alert').text()).toContain('两次输入的密码不一致')
    expect(mockApi).toHaveBeenCalledTimes(1)
  })

  it('completes setup with display name and redirects to dashboard', async () => {
    mockApi
      .mockResolvedValueOnce({ setupRequired: true })
      .mockResolvedValueOnce({
        accessToken: 'tok',
        user: { id: 'u1', username: 'root', displayName: 'Root', role: 'admin' },
      })
    const wrapper = mountLogin()
    await flushPromises()

    await inputAt(wrapper, 0).setValue('  Root  ')
    await inputAt(wrapper, 1).setValue(' root ')
    await inputAt(wrapper, 2).setValue('password1')
    await inputAt(wrapper, 3).setValue('password1')
    await wrapper.find('button.n-button').trigger('click')
    await flushPromises()

    expect(mockApi).toHaveBeenNthCalledWith(2, '/auth/setup', {
      method: 'POST',
      body: { username: 'root', password: 'password1', displayName: 'Root' },
      auth: false,
    })
    expect(push).toHaveBeenCalledWith('/')
  })

  it('falls back to username as display name and supports enter key submit', async () => {
    mockApi
      .mockResolvedValueOnce({ setupRequired: true })
      .mockResolvedValueOnce({
        accessToken: 'tok',
        user: { id: 'u1', username: 'root', displayName: 'Root', role: 'admin' },
      })
    const wrapper = mountLogin()
    await flushPromises()

    await inputAt(wrapper, 1).setValue('root')
    await inputAt(wrapper, 2).setValue('password1')
    await inputAt(wrapper, 3).setValue('password1')
    await inputAt(wrapper, 3).trigger('keyup.enter')
    await flushPromises()

    expect(mockApi).toHaveBeenNthCalledWith(2, '/auth/setup', {
      method: 'POST',
      body: { username: 'root', password: 'password1', displayName: 'root' },
      auth: false,
    })
    expect(push).toHaveBeenCalledWith('/')
  })

  it('logs out non-admin users after setup and shows an error', async () => {
    mockApi
      .mockResolvedValueOnce({ setupRequired: true })
      .mockResolvedValueOnce({
        accessToken: 'tok',
        user: { id: 'u2', username: 'alice', displayName: 'Alice', role: 'user' },
      })
      .mockResolvedValueOnce({})
    const wrapper = mountLogin()
    await flushPromises()

    await inputAt(wrapper, 1).setValue('alice')
    await inputAt(wrapper, 2).setValue('password1')
    await inputAt(wrapper, 3).setValue('password1')
    await wrapper.find('button.n-button').trigger('click')
    await flushPromises()

    expect(mockApi).toHaveBeenNthCalledWith(3, '/auth/logout', { method: 'POST', body: {} })
    expect(wrapper.find('.n-alert').text()).toContain('该账号不是管理员')
    expect(push).not.toHaveBeenCalled()
  })

  it('shows server version and switches language on the login screen', async () => {
    mockApi.mockResolvedValueOnce({ setupRequired: false, version: '9.9.9' })
    const wrapper = mountLogin()
    await flushPromises()
    expect(wrapper.find('.login-foot').text()).toContain('v9.9.9')
    await wrapper.find('.login-lang').trigger('click')
    expect(wrapper.find('h1').text()).toBe('Sign In to Admin')
    expect(wrapper.find('.login-lang').text()).toBe('中文')
    await wrapper.find('.login-lang').trigger('click')
    expect(wrapper.find('h1').text()).toBe('登录管理后台')
  })

  it('logs in as admin successfully', async () => {
    mockApi
      .mockResolvedValueOnce({ setupRequired: false })
      .mockResolvedValueOnce({
        accessToken: 'tok',
        user: { id: 'u1', username: 'root', displayName: 'Root', role: 'admin' },
      })
    const wrapper = mountLogin()
    await flushPromises()

    await inputAt(wrapper, 0).setValue('root')
    await inputAt(wrapper, 1).setValue('secret')
    await inputAt(wrapper, 1).trigger('keyup.enter')
    await flushPromises()

    expect(mockApi).toHaveBeenNthCalledWith(2, '/auth/login', {
      method: 'POST',
      body: { username: 'root', password: 'secret', deviceName: 'Admin Console' },
      auth: false,
    })
    expect(push).toHaveBeenCalledWith('/')
  })

  it('logs out non-admin users after login', async () => {
    mockApi
      .mockResolvedValueOnce({ setupRequired: false })
      .mockResolvedValueOnce({
        accessToken: 'tok',
        user: { id: 'u2', username: 'alice', displayName: 'Alice', role: 'user' },
      })
      .mockResolvedValueOnce({})
    const wrapper = mountLogin()
    await flushPromises()

    await inputAt(wrapper, 0).setValue('alice')
    await inputAt(wrapper, 1).setValue('secret')
    await wrapper.find('button.n-button').trigger('click')
    await flushPromises()

    expect(wrapper.find('.n-alert').text()).toContain('该账号不是管理员')
    expect(push).not.toHaveBeenCalled()
  })

  it('shows login failure message and resets loading state', async () => {
    mockApi
      .mockResolvedValueOnce({ setupRequired: false })
      .mockRejectedValueOnce(new Error('密码错误'))
    const wrapper = mountLogin()
    await flushPromises()

    await inputAt(wrapper, 0).setValue('root')
    await inputAt(wrapper, 1).setValue('wrong')
    await wrapper.find('button.n-button').trigger('click')
    await flushPromises()

    expect(wrapper.find('.n-alert').text()).toContain('密码错误')
    expect(wrapper.find('button.n-button').attributes('data-loading')).toBeUndefined()
  })

  it('sets loading state while submitting', async () => {
    let resolveLogin!: (value: any) => void
    mockApi
      .mockResolvedValueOnce({ setupRequired: false })
      .mockImplementationOnce(() => new Promise((resolve) => (resolveLogin = resolve)))
    const wrapper = mountLogin()
    await flushPromises()

    await inputAt(wrapper, 0).setValue('root')
    await inputAt(wrapper, 1).setValue('secret')
    await wrapper.find('button.n-button').trigger('click')
    await flushPromises()
    expect(wrapper.find('button.n-button').attributes('data-loading')).toBe('true')

    resolveLogin({
      accessToken: 'tok',
      user: { id: 'u1', username: 'root', displayName: 'Root', role: 'admin' },
    })
    await flushPromises()
    expect(push).toHaveBeenCalledWith('/')
  })

  it('ignores repeated submit clicks while a login request is pending', async () => {
    let resolveLogin!: (value: any) => void
    mockApi
      .mockResolvedValueOnce({ setupRequired: false })
      .mockImplementationOnce(() => new Promise((resolve) => (resolveLogin = resolve)))
    const wrapper = mountLogin()
    await flushPromises()

    await inputAt(wrapper, 0).setValue('root')
    await inputAt(wrapper, 1).setValue('secret')
    await wrapper.find('button.n-button').trigger('click')
    await wrapper.find('button.n-button').trigger('click')
    expect(mockApi).toHaveBeenCalledTimes(2)

    resolveLogin({
      accessToken: 'tok',
      user: { id: 'u1', username: 'root', displayName: 'Root', role: 'admin' },
    })
    await flushPromises()
    expect(push).toHaveBeenCalledWith('/')
  })

  it('keeps the setup form responsive when initialization races another tab (409)', async () => {
    mockApi
      .mockResolvedValueOnce({ setupRequired: true })
      .mockRejectedValueOnce(Object.assign(new Error('系统已初始化，请直接登录'), { code: 'already_initialized' }))
      .mockResolvedValueOnce({ setupRequired: false })
    const wrapper = mountLogin()
    await flushPromises()
    await inputAt(wrapper, 1).setValue('root')
    await inputAt(wrapper, 2).setValue('password1')
    await inputAt(wrapper, 3).setValue('password1')
    await wrapper.find('button.n-button').trigger('click')
    await flushPromises()
    expect(wrapper.find('h1').text()).toBe('登录管理后台')
    expect(wrapper.find('.login-alert').text()).toContain('系统已初始化')
    expect(wrapper.findAll('input')).toHaveLength(2)
  })

  it('redirects to the dashboard when an online retry restores the admin session', async () => {
    mockApi.mockResolvedValueOnce({ setupRequired: false })
    mountLogin()
    await flushPromises()
    const auth = useAuthStore()
    auth.user = { id: 'u1', username: 'root', displayName: 'Root', role: 'admin' }
    window.dispatchEvent(new Event('solune:admin-session-restored'))
    await flushPromises()
    expect(push).toHaveBeenCalledWith('/')
  })
})
