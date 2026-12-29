import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h, nextTick } from 'vue'

vi.mock('naive-ui', () => import('./helpers/naive-mock'))
vi.mock('@/lib/api', () => import('./helpers/api-mock'))
vi.mock('vue-router', () => import('./helpers/router-mock'))

import { api, tokenStore } from '@/lib/api'
import { locale, setLocale } from '@/lib/i18n'
import { useAuthStore } from '@/stores/auth'
import { push, replace, route, resetRouterMock } from './helpers/router-mock'
import LayoutView from '@/views/LayoutView.vue'

const mockApi = vi.mocked(api)

const RouterLinkStub = defineComponent({
  name: 'RouterLink',
  props: { to: [String, Object] },
  setup(props, { slots }) {
    return () => h('a', { class: 'router-link-stub', 'data-to': String(props.to) }, slots.default?.())
  },
})

const RouterViewStub = defineComponent({
  name: 'RouterView',
  setup(_, { slots }) {
    const Child = defineComponent({
      name: 'ChildView',
      render() {
        return h('div', { class: 'child-view' }, 'child')
      },
    })
    return () => h('div', { class: 'router-view-stub' }, slots.default ? slots.default({ Component: Child }) : [])
  },
})

const mountedWrappers: ReturnType<typeof mount>[] = []

function mountLayout() {
  const wrapper = mount(LayoutView, {
    global: {
      stubs: {
        RouterLink: RouterLinkStub,
        RouterView: RouterViewStub,
      },
    },
  })
  mountedWrappers.push(wrapper)
  return wrapper
}

describe('LayoutView.vue', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    setActivePinia(createPinia())
    mockApi.mockReset()
    resetRouterMock()
    push.mockReset()
    push.mockResolvedValue(undefined)
    replace.mockReset()
    replace.mockResolvedValue(undefined)
    route.name = 'dashboard'
    route.meta = { title: '总览', subtitle: '媒体库运行状态一览' }
  })

  afterEach(() => {
    for (const wrapper of mountedWrappers.splice(0)) wrapper.unmount()
    vi.useRealTimers()
  })

  it('renders navigation, user info, title and badges from overview', async () => {
    const auth = useAuthStore()
    auth.user = { id: 'u1', username: 'root', displayName: 'Root', role: 'admin' }
    mockApi.mockResolvedValue({ stats: { reviewPending: 3 }, jobs: [{ status: 'running' }, { status: 'pending' }, { status: 'succeeded' }] })

    const wrapper = mountLayout()
    await flushPromises()

    expect(mockApi).toHaveBeenCalledWith('/admin/overview')
    expect(wrapper.find('h2').text()).toBe('总览')
    expect(wrapper.find('.admin-top__sub').text()).toBe('媒体库运行状态一览')
    expect(wrapper.find('.admin-avatar').text()).toBe('R')
    expect(wrapper.find('.admin-user__meta strong').text()).toBe('Root')
    expect(wrapper.find('.admin-user__meta small').text()).toBe('管理员 · @root')
    const navItems = wrapper.findAll('.admin-nav__item')
    expect(navItems).toHaveLength(10)
    const marketNav = navItems.find((item) => item.text().includes('插件市场'))
    expect(marketNav).toBeTruthy()
    expect(navItems.find((item) => item.text().includes('存储'))).toBeTruthy()
    expect(marketNav!.attributes('data-to')).toBe('/market')
    expect(wrapper.find('.admin-nav__badge.review').text()).toBe('3')
    expect(wrapper.find('.admin-nav__badge.jobs').text()).toBe('2')
    expect(wrapper.find('.child-view').exists()).toBe(true)
  })

  it('handles missing statistics and failed overview requests silently', async () => {
    const auth = useAuthStore()
    auth.user = { id: 'u1', username: 'root', displayName: '', role: 'admin' }
    mockApi.mockResolvedValueOnce({ stats: {} })
    const wrapper = mountLayout()
    await flushPromises()
    expect(wrapper.find('.admin-avatar').text()).toBe('r')
    expect(wrapper.find('.admin-nav__badge').exists()).toBe(false)

    mockApi.mockRejectedValueOnce(new Error('offline'))
    await wrapper.find('.admin-top__actions button').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(2)
  })

  it('falls back to username, generic title and default avatar', async () => {
    const auth = useAuthStore()
    auth.user = { id: 'u1', username: 'guest', displayName: '', role: 'admin' }
    route.meta = {}
    mockApi.mockResolvedValue({ stats: { reviewPending: 0 }, jobs: [] })
    const wrapper = mountLayout()
    await flushPromises()
    expect(wrapper.find('h2').text()).toBe('管理后台')
    expect(wrapper.find('.admin-top__sub').text()).toBe('')
    expect(wrapper.find('.admin-avatar').text()).toBe('g')
    expect(wrapper.find('.admin-nav__badge').exists()).toBe(false)
  })

  it('uses default avatar when no user is loaded', async () => {
    route.meta = { title: 123 }
    mockApi.mockResolvedValue({ stats: { reviewPending: 0 }, jobs: [] })
    const wrapper = mountLayout()
    await flushPromises()
    expect(wrapper.find('.admin-avatar').text()).toBe('A')
    expect(wrapper.find('h2').text()).toBe('123')
  })

  it('refreshes badges when route name changes and on timer', async () => {
    const auth = useAuthStore()
    auth.user = { id: 'u1', username: 'root', displayName: 'Root', role: 'admin' }
    mockApi.mockResolvedValue({ stats: { reviewPending: 1 }, jobs: [] })
    mountLayout()
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(1)

    route.name = 'libraries'
    await nextTick()
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(2)

    await vi.advanceTimersByTimeAsync(15000)
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(3)
  })

  it('clears the badge refresh timer on unmount', async () => {
    const auth = useAuthStore()
    auth.user = { id: 'u1', username: 'root', displayName: 'Root', role: 'admin' }
    mockApi.mockResolvedValue({ stats: { reviewPending: 0 }, jobs: [] })
    const wrapper = mountLayout()
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(1)
    wrapper.unmount()
    mountedWrappers.splice(mountedWrappers.indexOf(wrapper), 1)
    await vi.advanceTimersByTimeAsync(30000)
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(1)
  })

  it('skips silent timer refreshes while a badge request is already in flight', async () => {
    const pending: Array<(value: any) => void> = []
    mockApi.mockImplementation(() => new Promise((resolve) => pending.push(resolve)))
    const wrapper = mountLayout()
    expect(pending).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(15000)
    expect(pending).toHaveLength(1)
    pending[0]({ stats: { reviewPending: 2 }, jobs: [] })
    await flushPromises()
    await wrapper.find('.admin-top__actions button').trigger('click')
    expect(pending).toHaveLength(2)
    await vi.advanceTimersByTimeAsync(15000)
    expect(pending).toHaveLength(2)
    pending[1]({ stats: { reviewPending: 3 }, jobs: [] })
    await flushPromises()
    expect(wrapper.find('.admin-nav__badge.review').text()).toBe('3')
  })

  it('logs out from the popconfirm and navigates to login', async () => {
    const auth = useAuthStore()
    auth.user = { id: 'u1', username: 'root', displayName: 'Root', role: 'admin' }
    mockApi.mockImplementation(async (path: string) => {
      if (path === '/admin/overview') return { stats: { reviewPending: 0 }, jobs: [] }
      return {}
    })
    const wrapper = mountLayout()
    await flushPromises()

    expect(wrapper.find('.admin-logout').exists()).toBe(true)
    expect(wrapper.text()).toContain('确定要退出管理后台吗')
    await wrapper.find('.popconfirm-confirm').trigger('click')
    await flushPromises()

    expect(mockApi).toHaveBeenCalledWith('/auth/logout', { method: 'POST', body: {} })
    expect(auth.user).toBeNull()
    expect(push).toHaveBeenCalledWith('/login')
  })

  it('ignores stale badge responses when refreshes overlap', async () => {
    const pending: Array<(value: any) => void> = []
    mockApi.mockImplementation(() => new Promise((resolve) => pending.push(resolve)))
    const wrapper = mountLayout()
    expect(pending).toHaveLength(1)
    pending[0]({ stats: { reviewPending: 1 }, jobs: [] })
    await flushPromises()
    expect(wrapper.find('.admin-nav__badge.review').text()).toBe('1')

    await wrapper.find('.admin-top__actions button').trigger('click')
    await wrapper.find('.admin-top__actions button').trigger('click')
    expect(pending).toHaveLength(3)
    pending[2]({ stats: { reviewPending: 4 }, jobs: [] })
    await flushPromises()
    expect(wrapper.find('.admin-nav__badge.review').text()).toBe('4')
    pending[1]({ stats: { reviewPending: 9 }, jobs: [] })
    await flushPromises()
    expect(wrapper.find('.admin-nav__badge.review').text()).toBe('4')
  })

  it('re-invokes badge refresh on button click', async () => {
    mockApi.mockResolvedValue({ stats: { reviewPending: 2 }, jobs: [{ status: 'running' }] })
    const wrapper = mountLayout()
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(1)
    await wrapper.find('.admin-top__actions button').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(2)
    expect(wrapper.find('.admin-nav__badge.review').text()).toBe('2')
    expect(wrapper.find('.admin-nav__badge.jobs').text()).toBe('1')
  })

  it('leaves the admin shell when the session expires on a background request', async () => {
    const auth = useAuthStore()
    auth.user = { id: 'u1', username: 'root', displayName: 'Root', role: 'admin' }
    mockApi.mockResolvedValue({ stats: { reviewPending: 0 }, jobs: [] })
    mountLayout()
    await flushPromises()
    window.dispatchEvent(new Event('solune:admin-unauthorized'))
    await flushPromises()
    expect(auth.user).toBeNull()
    expect(tokenStore.clear).toHaveBeenCalled()
    expect(replace).toHaveBeenCalledWith('/login')
  })

  it('switches interface language between Chinese and English', async () => {
    setLocale('zh-CN')
    const auth = useAuthStore()
    auth.user = { id: 'u1', username: 'root', displayName: 'Root', role: 'admin' }
    mockApi.mockResolvedValue({ stats: { reviewPending: 0 }, jobs: [] })
    const wrapper = mountLayout()
    await flushPromises()
    expect(wrapper.find('h2').text()).toBe('总览')
    const buttons = wrapper.findAll('.admin-top__actions button')
    await buttons[1].trigger('click')
    await flushPromises()
    expect(locale.value).toBe('en')
    expect(wrapper.find('h2').text()).toBe('Overview')
    expect(wrapper.find('.admin-nav').text()).toContain('Libraries')
    expect(wrapper.find('.admin-nav').text()).toContain('Storages')
    expect(wrapper.findAll('.admin-top__actions button')[1].text()).toContain('中文')
    // switch back and confirm persisted locale is restored
    await wrapper.findAll('.admin-top__actions button')[1].trigger('click')
    await flushPromises()
    expect(locale.value).toBe('zh-CN')
    expect(wrapper.find('h2').text()).toBe('总览')
  })

  it('serializes locale toggles and rolls back when saving the preference fails', async () => {
    setLocale('zh-CN')
    const auth = useAuthStore()
    auth.user = { id: 'u1', username: 'root', displayName: 'Root', role: 'admin' }
    let resolveProfile!: (value: any) => void
    mockApi.mockImplementation((path: string) => {
      if (path === '/admin/overview') return Promise.resolve({ stats: { reviewPending: 0 }, jobs: [] })
      if (path === '/auth/me') return new Promise((resolve) => (resolveProfile = resolve)) as any
      return Promise.resolve({})
    })
    const wrapper = mountLayout()
    await flushPromises()
    const button = wrapper.findAll('.admin-top__actions button')[1]
    await button.trigger('click')
    await button.trigger('click')
    expect(locale.value).toBe('en')
    const profileCalls = mockApi.mock.calls.filter(([path]) => path === '/auth/me')
    expect(profileCalls).toHaveLength(1)
    expect(profileCalls[0][1]?.body).toEqual({ preferences: { language: 'en' } })
    resolveProfile({ user: { ...auth.user, preferences: { language: 'en' } } })
    await flushPromises()

    mockApi.mockImplementation((path: string) => {
      if (path === '/admin/overview') return Promise.resolve({ stats: { reviewPending: 0 }, jobs: [] })
      if (path === '/auth/me') return Promise.reject(new Error('保存失败'))
      return Promise.resolve({})
    })
    await wrapper.findAll('.admin-top__actions button')[1].trigger('click')
    await flushPromises()
    // The failed toggle rolls back to the locale that was active before it was clicked.
    expect(locale.value).toBe('en')
  })
})
