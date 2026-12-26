import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api, refreshSession, refreshSessionWithStatus } from '@/lib/api'
import { useAuthStore } from '@/stores/auth'
import router from '@/router'
import { freshPinia } from './helpers'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return {
    ...actual,
    api: vi.fn(),
    refreshSession: vi.fn(),
    refreshSessionWithStatus: vi.fn(),
  }
})

const mockedApi = vi.mocked(api)
const mockedRefresh = vi.mocked(refreshSession)
const mockedRefreshStatus = vi.mocked(refreshSessionWithStatus)

const admin = { id: 'u1', username: 'admin', displayName: 'Admin', role: 'admin' }

beforeEach(() => {
  freshPinia()
  localStorage.clear()
  mockedApi.mockReset()
  mockedRefresh.mockReset()
  mockedRefreshStatus.mockReset()
  mockedRefreshStatus.mockImplementation(async () => ({
    data: await mockedRefresh(),
    transient: false,
  }))
})

describe('router', () => {
  it('redirects unauthenticated users to login and preserves the redirect target', async () => {
    mockedRefresh.mockResolvedValue(null)
    await router.push('/shared/collections/tok123')
    expect(router.currentRoute.value.name).toBe('shared-collection')
    expect(router.currentRoute.value.path).toBe('/shared/collections/tok123')
    expect(mockedRefresh).toHaveBeenCalled()

    await router.push('/login')
    expect(router.currentRoute.value.name).toBe('login')
    expect(mockedRefresh).toHaveBeenCalled()

    await router.push('/browse/lib1')
    expect(router.currentRoute.value.path).toBe('/login')
    expect(router.currentRoute.value.query.redirect).toBe('/browse/lib1')

    await router.push('/')
    expect(router.currentRoute.value.path).toBe('/login')
    expect(router.currentRoute.value.query.redirect).toBeUndefined()

    await router.push('/does-not-exist')
    expect(router.currentRoute.value.path).toBe('/login')

    // photos redirect resolves before the guard
    await router.push('/photos/p1')
    expect(router.currentRoute.value.path).toBe('/login')
    expect(router.currentRoute.value.query.redirect).toBe('/item/p1')
  })

  it('loads every lazy route for authenticated users and handles redirects', async () => {
    const auth = useAuthStore()
    auth.ready = true
    auth.user = admin as any

    const cases: Array<[string, string]> = [
      ['/', 'home'],
      ['/browse/lib1', 'browse'],
      ['/item/it1', 'detail'],
      ['/search', 'search'],
      ['/music', 'music'],
      ['/photos', 'photos'],
      ['/shorts', 'shorts'],
      ['/collections', 'collections'],
      ['/collections/c1', 'collection'],
      ['/shared/collections/tok123', 'shared-collection'],
      ['/settings', 'settings'],
      ['/me', 'me'],
      ['/play/it1', 'play'],
    ]
    for (const [path, name] of cases) {
      await router.push(path)
      expect(router.currentRoute.value.name).toBe(name)
    }

    await router.push('/photos/p9')
    expect(router.currentRoute.value.path).toBe('/item/p9')
    expect(router.currentRoute.value.name).toBe('detail')

    await router.push('/unknown/path')
    expect(router.currentRoute.value.name).toBe('home')

    await router.push('/login')
    expect(router.currentRoute.value.name).toBe('home')
  })

  it('uses the auth bootstrap result in the navigation guard', async () => {
    mockedRefresh.mockResolvedValue({ user: admin })
    await router.push('/me')
    expect(router.currentRoute.value.name).toBe('me')
    expect(useAuthStore().user).toEqual(admin)
  })

  it('implements scrollBehavior for saved position, hash and top', () => {
    const behavior = router.options.scrollBehavior as any
    expect(behavior({ hash: '' }, {}, { left: 0, top: 120 })).toEqual({ left: 0, top: 120 })
    expect(behavior({ hash: '#section' }, {}, null)).toEqual({ el: '#section', behavior: 'smooth' })
    expect(behavior({ hash: '' }, {}, null)).toEqual({ top: 0 })
    expect(behavior({ hash: '#section' }, {}, { top: 10 })).toEqual({ top: 10 })
  })
})
