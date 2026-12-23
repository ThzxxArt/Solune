import { describe, expect, it, vi } from 'vitest'
import { createRouter, createWebHistory } from 'vue-router'

const auth = vi.hoisted(() => ({
  user: null as any,
  isAdmin: false,
  bootstrap: vi.fn(async () => {}),
}))

vi.mock('@/stores/auth', () => ({
  useAuthStore: () => auth,
}))

vi.mock('naive-ui', () => import('./helpers/naive-mock'))

import router from '@/router'

describe('router', () => {
  it('registers child routes with expected names and metadata', () => {
    const resolved = router.resolve('/libraries')
    expect(resolved.name).toBe('libraries')
    expect(resolved.meta.title).toBe('媒体库')
    expect(resolved.meta.subtitle).toContain('扫描目录')

    const market = router.resolve('/market')
    expect(market.name).toBe('market')
    expect(market.meta.title).toBe('插件市场')
    expect(market.meta.subtitle).toContain('签名索引')

    const storages = router.resolve('/storages')
    expect(storages.name).toBe('storages')
    expect(storages.meta.title).toBe('存储')

    const login = router.resolve('/login')
    expect(login.name).toBe('login')
    expect(login.meta.public).toBe(true)
    expect(login.meta.bare).toBe(true)

    expect(router.getRoutes().map((r) => r.name)).toEqual(
      expect.arrayContaining(['login', 'dashboard', 'libraries', 'storages', 'items', 'market', 'review', 'users', 'plugins', 'jobs', 'system']),
    )
    expect(router.options.history.base).toBe('/admin')
  })

  it('redirects unauthenticated users to login', async () => {
    auth.user = null
    auth.isAdmin = false
    await router.push('/libraries')
    expect(router.currentRoute.value.path).toBe('/login')
    expect(router.currentRoute.value.name).toBe('login')
    expect(auth.bootstrap).toHaveBeenCalled()
  })

  it('allows unauthenticated users to visit login', async () => {
    auth.user = null
    auth.isAdmin = false
    await router.push('/login')
    expect(router.currentRoute.value.name).toBe('login')
  })

  it('redirects admin users away from login', async () => {
    auth.user = { id: 'u1', role: 'admin' }
    auth.isAdmin = true
    await router.push('/')
    expect(router.currentRoute.value.name).toBe('dashboard')
    await router.push('/login')
    expect(router.currentRoute.value.path).toBe('/')
    expect(router.currentRoute.value.name).toBe('dashboard')
  })

  it('allows non-admin users to visit login', async () => {
    auth.user = { id: 'u2', role: 'user' }
    auth.isAdmin = false
    await router.push('/login')
    expect(router.currentRoute.value.name).toBe('login')
  })

  it('redirects non-admin users away from admin-only routes to login', async () => {
    auth.user = { id: 'u2', role: 'user' }
    auth.isAdmin = false
    await router.push('/system')
    expect(router.currentRoute.value.path).toBe('/login')
    expect(router.currentRoute.value.name).toBe('login')
  })

  it('allows authenticated users to visit protected routes', async () => {
    auth.user = { id: 'u1', role: 'admin' }
    auth.isAdmin = true
    await router.push('/system')
    expect(router.currentRoute.value.name).toBe('system')
    expect(router.currentRoute.value.meta.title).toBe('系统')
  })

  it('redirects unknown paths to dashboard for admins', async () => {
    auth.user = { id: 'u1', role: 'admin' }
    auth.isAdmin = true
    await router.push('/unknown/path')
    expect(router.currentRoute.value.path).toBe('/')
    expect(router.currentRoute.value.name).toBe('dashboard')
  })

  it('creates compatible browser history instances', () => {
    const memory = createRouter({
      history: createWebHistory('/admin/'),
      routes: [{ path: '/', component: { render: () => null } }],
    })
    expect(memory.options.history.base).toBe('/admin')
  })
})
