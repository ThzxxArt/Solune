import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import App from '@/App.vue'
import ToastHost from '@/components/ToastHost.vue'
import { loadUiPlugins } from '@/lib/plugins'
import { useAuthStore } from '@/stores/auth'
import { usePlayerStore } from '@/stores/player'
import { freshPinia } from './helpers'

vi.mock('@/lib/plugins', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/plugins')>()
  return { ...actual, loadUiPlugins: vi.fn() }
})

const mockedLoadPlugins = vi.mocked(loadUiPlugins)

const BareView = defineComponent({ render: () => h('div', { class: 'bare-view' }, 'bare') })
const WrappedView = defineComponent({ render: () => h('div', { class: 'wrapped-view' }, 'wrapped') })
const ShellStub = defineComponent({
  name: 'AppShellStub',
  setup(_, { slots }) {
    return () => h('div', { class: 'shell-stub' }, slots.default?.())
  },
})

let pinia: ReturnType<typeof freshPinia>

async function makeRouter(path: string) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/bare', name: 'bare', meta: { bare: true }, component: BareView },
      { path: '/login', name: 'login', meta: { bare: true, public: true }, component: BareView },
      { path: '/wrapped', name: 'wrapped', component: WrappedView },
      { path: '/:pathMatch(.*)*', redirect: '/wrapped' },
    ],
  })
  await router.push(path)
  await router.isReady()
  return router
}

beforeEach(() => {
  pinia = freshPinia()
  mockedLoadPlugins.mockReset().mockResolvedValue(undefined)
})

describe('App', () => {
  it('renders the bare layout for routes with meta.bare and skips plugin loading when logged out', async () => {
    const router = await makeRouter('/bare')
    const auth = useAuthStore(pinia)
    auth.user = null
    const wrapper = mount(App, {
      global: { plugins: [pinia, router], stubs: { AppShell: ShellStub } },
    })
    await flushPromises()
    expect(wrapper.find('.bare-view').exists()).toBe(true)
    expect(wrapper.find('.shell-stub').exists()).toBe(false)
    expect(wrapper.find('.aurora-bg').exists()).toBe(true)
    expect(wrapper.findComponent(ToastHost).exists()).toBe(true)
    expect(mockedLoadPlugins).not.toHaveBeenCalled()
  })

  it('renders the shell layout, loads plugins for signed-in users and reacts to route changes', async () => {
    const router = await makeRouter('/wrapped')
    const auth = useAuthStore(pinia)
    auth.user = { id: 'u1', username: 'admin', displayName: 'Admin', role: 'admin' }
    const wrapper = mount(App, {
      global: { plugins: [pinia, router], stubs: { AppShell: ShellStub } },
    })
    await flushPromises()
    expect(wrapper.find('.shell-stub .wrapped-view').exists()).toBe(true)
    expect(wrapper.find('.bare-view').exists()).toBe(false)
    expect(mockedLoadPlugins).toHaveBeenCalledTimes(1)

    await router.push('/bare')
    await flushPromises()
    expect(wrapper.find('.bare-view').exists()).toBe(true)
    expect(wrapper.find('.shell-stub').exists()).toBe(false)
  })

  it('clears the session, stops music and redirects to login on an unauthorized event', async () => {
    const router = await makeRouter('/wrapped')
    const auth = useAuthStore(pinia)
    auth.user = { id: 'u1', username: 'admin', displayName: 'Admin', role: 'admin' }
    const player = usePlayerStore(pinia)
    const closeSpy = vi.spyOn(player, 'close').mockResolvedValue(undefined)
    const wrapper = mount(App, {
      global: { plugins: [pinia, router], stubs: { AppShell: ShellStub } },
    })
    await flushPromises()
    window.dispatchEvent(new Event('solune:unauthorized'))
    await flushPromises()
    expect(auth.user).toBeNull()
    expect(closeSpy).toHaveBeenCalled()
    expect(router.currentRoute.value.path).toBe('/login')
    expect(router.currentRoute.value.query.redirect).toBe('/wrapped')
    wrapper.unmount()
  })

  it('retries a transient bootstrap failure and follows the login redirect when back online', async () => {
    const router = await makeRouter('/login?redirect=%2Fwrapped')
    const auth = useAuthStore(pinia)
    auth.user = null
    vi.spyOn(auth, 'bootstrap').mockImplementation(async (force?: boolean) => {
      if (force) auth.user = { id: 'u1', username: 'admin', displayName: 'Admin', role: 'admin' }
    })
    const wrapper = mount(App, {
      global: { plugins: [pinia, router], stubs: { AppShell: ShellStub } },
    })
    await flushPromises()
    window.dispatchEvent(new Event('online'))
    await flushPromises()
    expect(auth.bootstrap).toHaveBeenCalledWith(true)
    expect(router.currentRoute.value.path).toBe('/wrapped')
    wrapper.unmount()
  })

  it('shows an offline banner when the browser loses connectivity', async () => {
    const original = Object.getOwnPropertyDescriptor(navigator, 'onLine')
    let online = true
    Object.defineProperty(navigator, 'onLine', { configurable: true, get: () => online })
    try {
      const router = await makeRouter('/bare')
      const auth = useAuthStore(pinia)
      auth.user = null
      const wrapper = mount(App, {
        global: { plugins: [pinia, router], stubs: { AppShell: ShellStub } },
      })
      await flushPromises()
      expect(wrapper.find('.offline-banner').exists()).toBe(false)

      online = false
      window.dispatchEvent(new Event('offline'))
      await flushPromises()
      expect(wrapper.find('.offline-banner').exists()).toBe(true)
      expect(wrapper.find('.offline-banner').text()).toContain('当前处于离线状态')

      online = true
      window.dispatchEvent(new Event('online'))
      await flushPromises()
      expect(wrapper.find('.offline-banner').exists()).toBe(false)

      wrapper.unmount()
      window.dispatchEvent(new Event('offline'))
    } finally {
      if (original) Object.defineProperty(navigator, 'onLine', original)
      else delete (navigator as any).onLine
    }
  })
})
