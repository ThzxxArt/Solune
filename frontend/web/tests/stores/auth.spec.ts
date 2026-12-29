import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, api, refreshSession, refreshSessionWithStatus, tokenStore } from '@/lib/api'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import { freshPinia } from '../helpers'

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
let pinia: ReturnType<typeof freshPinia>

const admin = { id: 'u1', username: 'admin', displayName: '管理员', role: 'admin', preferences: { theme: 'light' } }
const member = { id: 'u2', username: 'member', displayName: '', role: 'user' }

beforeEach(() => {
  pinia = freshPinia()
  localStorage.clear()
  mockedApi.mockReset()
  mockedRefresh.mockReset()
  mockedRefreshStatus.mockReset()
  mockedRefreshStatus.mockImplementation(async () => ({
    data: await mockedRefresh(),
    transient: false,
  }))
  document.documentElement.dataset.theme = ''
})

describe('useAuthStore', () => {
  it('starts logged out and derives isAdmin', () => {
    const auth = useAuthStore(pinia)
    expect(auth.user).toBeNull()
    expect(auth.ready).toBe(false)
    expect(auth.isAdmin).toBe(false)
  })

  it('bootstrap uses /auth/me when a token exists and syncs preferences', async () => {
    tokenStore.set('tok')
    mockedApi.mockResolvedValueOnce({ user: admin })
    const auth = useAuthStore(pinia)
    const ui = useUiStore(pinia)
    await auth.bootstrap()
    expect(mockedApi).toHaveBeenCalledWith('/auth/me')
    expect(mockedRefresh).not.toHaveBeenCalled()
    expect(auth.user).toEqual(admin)
    expect(auth.isAdmin).toBe(true)
    expect(auth.ready).toBe(true)
    expect(ui.theme).toBe('light')
  })

  it('bootstrap clears invalid token and falls back to refreshSession', async () => {
    tokenStore.set('stale')
    mockedApi.mockRejectedValueOnce(new ApiError(401, 'unauthorized', '401'))
    mockedRefresh.mockResolvedValueOnce({ user: member })
    const auth = useAuthStore(pinia)
    await auth.bootstrap()
    expect(tokenStore.get()).toBe('')
    expect(auth.user).toEqual(member)
    expect(auth.ready).toBe(true)
  })

  it('keeps the token on transient bootstrap failures and recovers with a forced retry', async () => {
    tokenStore.set('keep-me')
    mockedApi.mockRejectedValueOnce(new ApiError(0, 'network_error', 'offline'))
    const auth = useAuthStore(pinia)
    await auth.bootstrap()
    expect(tokenStore.get()).toBe('keep-me')
    expect(auth.user).toBeNull()
    expect(auth.ready).toBe(true)
    expect(mockedRefresh).not.toHaveBeenCalled()

    mockedApi.mockResolvedValueOnce({ user: admin })
    await auth.bootstrap(true)
    expect(mockedApi).toHaveBeenLastCalledWith('/auth/me')
    expect(auth.user).toEqual(admin)
    expect(tokenStore.get()).toBe('keep-me')
  })

  it('retries transient refresh failures when the network returns', async () => {
    mockedRefreshStatus.mockResolvedValueOnce({ data: null, transient: true })
    const auth = useAuthStore(pinia)
    const restored = vi.fn()
    window.addEventListener('solune:session-restored', restored)
    try {
      await auth.bootstrap()
      expect(auth.user).toBeNull()
      expect(auth.ready).toBe(true)
      expect(mockedRefreshStatus).toHaveBeenCalledTimes(1)

      mockedRefreshStatus.mockResolvedValueOnce({
        data: { accessToken: 'fresh', user: member },
        transient: false,
      })
      window.dispatchEvent(new Event('online'))
      await vi.waitFor(() => expect(auth.user).toEqual(member))
      expect(restored).toHaveBeenCalledTimes(1)
    } finally {
      window.removeEventListener('solune:session-restored', restored)
    }
  })

  it('recovers a kept token online and dispatches the session-restored event', async () => {
    tokenStore.set('keep-online')
    mockedApi.mockRejectedValueOnce(new ApiError(0, 'network_error', 'offline'))
    const auth = useAuthStore(pinia)
    const restored = vi.fn()
    window.addEventListener('solune:session-restored', restored)
    try {
      await auth.bootstrap()
      expect(auth.user).toBeNull()
      expect(tokenStore.get()).toBe('keep-online')

      mockedApi.mockResolvedValueOnce({ user: admin })
      window.dispatchEvent(new Event('online'))
      await vi.waitFor(() => expect(auth.user).toEqual(admin))
      expect(restored).toHaveBeenCalledTimes(1)
      expect(tokenStore.get()).toBe('keep-online')
    } finally {
      window.removeEventListener('solune:session-restored', restored)
    }
  })

  it('treats a 401 after a transient refresh failure as recoverable and retries online', async () => {
    tokenStore.set('keep-expired')
    mockedApi
      .mockRejectedValueOnce(new ApiError(401, 'unauthorized', 'expired', undefined, true))
      .mockResolvedValueOnce({ user: admin })
    const auth = useAuthStore(pinia)
    const restored = vi.fn()
    window.addEventListener('solune:session-restored', restored)
    try {
      await auth.bootstrap()
      expect(tokenStore.get()).toBe('keep-expired')
      expect(auth.user).toBeNull()
      expect(auth.ready).toBe(true)
      expect(mockedRefresh).not.toHaveBeenCalled()

      window.dispatchEvent(new Event('online'))
      await vi.waitFor(() => expect(auth.user).toEqual(admin))
      expect(restored).toHaveBeenCalledTimes(1)
      expect(tokenStore.get()).toBe('keep-expired')
    } finally {
      window.removeEventListener('solune:session-restored', restored)
    }
  })

  it('cancels a pending online retry after logout', async () => {
    mockedRefreshStatus.mockResolvedValueOnce({ data: null, transient: true })
    const auth = useAuthStore(pinia)
    await auth.bootstrap()
    mockedApi.mockResolvedValueOnce({})
    await auth.logout()
    expect(mockedRefreshStatus).toHaveBeenCalledTimes(1)
    window.dispatchEvent(new Event('online'))
    await Promise.resolve()
    expect(mockedRefreshStatus).toHaveBeenCalledTimes(1)
    expect(auth.user).toBeNull()
  })

  it('sends a platform-specific device name when signing in', async () => {
    const original = Object.getOwnPropertyDescriptor(navigator, 'userAgent')
    Object.defineProperty(navigator, 'userAgent', {
      configurable: true,
      value: 'Mozilla/5.0 SoluneMobile/0.1.25 Android',
    })
    try {
      mockedApi.mockResolvedValueOnce({ accessToken: 'phone-token', user: admin })
      const auth = useAuthStore(pinia)
      await auth.login('admin', 'secret')
      expect(mockedApi).toHaveBeenCalledWith('/auth/login', {
        method: 'POST',
        body: { username: 'admin', password: 'secret', deviceName: 'Android' },
        auth: false,
      })
    } finally {
      if (original) Object.defineProperty(navigator, 'userAgent', original)
      else delete (navigator as any).userAgent
    }
  })

  it('bootstrap refreshes when no token exists and handles missing user', async () => {
    mockedRefresh.mockResolvedValueOnce({ user: admin })
    const auth = useAuthStore(pinia)
    await auth.bootstrap()
    expect(mockedApi).not.toHaveBeenCalled()
    expect(auth.user).toEqual(admin)

    pinia = freshPinia()
    mockedRefresh.mockResolvedValueOnce(null)
    const auth2 = useAuthStore(pinia)
    await auth2.bootstrap()
    expect(auth2.user).toBeNull()
    expect(auth2.ready).toBe(true)

    pinia = freshPinia()
    mockedRefresh.mockResolvedValueOnce({ accessToken: 'x' })
    mockedApi.mockResolvedValueOnce({ user: admin })
    const auth3 = useAuthStore(pinia)
    await auth3.bootstrap()
    expect(auth3.user).toEqual(admin)
    expect(auth3.ready).toBe(true)
  })

  it('deduplicates concurrent bootstrap calls', async () => {
    let resolveRefresh!: (value: any) => void
    mockedRefresh.mockImplementationOnce(() => new Promise((resolve) => (resolveRefresh = resolve)))
    const auth = useAuthStore(pinia)
    const p1 = auth.bootstrap()
    const p2 = auth.bootstrap()
    expect(mockedRefresh).toHaveBeenCalledTimes(1)
    resolveRefresh({ user: admin })
    await Promise.all([p1, p2])
    expect(auth.user).toEqual(admin)
    expect(auth.ready).toBe(true)
  })

  it('bootstrap is a no-op once ready', async () => {
    const auth = useAuthStore(pinia)
    await auth.bootstrap()
    expect(mockedRefresh).toHaveBeenCalledTimes(1)
    mockedRefresh.mockClear()
    mockedRefresh.mockResolvedValueOnce({ user: admin })
    await auth.bootstrap()
    expect(mockedRefresh).not.toHaveBeenCalled()
    expect(auth.user).toBeNull()
  })

  it('logs in, applies token/user/preferences and returns the user', async () => {
    mockedApi.mockResolvedValueOnce({ accessToken: 'new-token', user: admin })
    const auth = useAuthStore(pinia)
    const ui = useUiStore(pinia)
    const user = await auth.login('admin', 'secret')
    expect(mockedApi).toHaveBeenCalledWith('/auth/login', {
      method: 'POST',
      body: { username: 'admin', password: 'secret', deviceName: 'Web' },
      auth: false,
    })
    expect(user).toEqual(admin)
    expect(auth.user).toEqual(admin)
    expect(tokenStore.get()).toBe('new-token')
    expect(ui.theme).toBe('light')
  })

  it('sets up the first admin account', async () => {
    mockedApi.mockResolvedValueOnce({ accessToken: 'setup-token', user: admin })
    const auth = useAuthStore(pinia)
    const user = await auth.setup('admin', 'password1', 'Boss')
    expect(mockedApi).toHaveBeenCalledWith('/auth/setup', {
      method: 'POST',
      body: { username: 'admin', password: 'password1', displayName: 'Boss' },
      auth: false,
    })
    expect(user).toEqual(admin)
    expect(tokenStore.get()).toBe('setup-token')
  })

  it('registers a new member account', async () => {
    mockedApi.mockResolvedValueOnce({ accessToken: 'reg-token', user: member })
    const auth = useAuthStore(pinia)
    const user = await auth.register('newbie', 'password1', 'Newbie')
    expect(mockedApi).toHaveBeenCalledWith('/auth/register', {
      method: 'POST',
      body: { username: 'newbie', password: 'password1', displayName: 'Newbie' },
      auth: false,
    })
    expect(user).toEqual(member)
    expect(tokenStore.get()).toBe('reg-token')
  })

  it('updates the profile', async () => {
    const updated = { ...member, displayName: 'New Name' }
    mockedApi.mockResolvedValueOnce({ user: updated })
    const auth = useAuthStore(pinia)
    const result = await auth.updateProfile({ displayName: 'New Name' })
    expect(mockedApi).toHaveBeenCalledWith('/auth/me', { method: 'PATCH', body: { displayName: 'New Name' } })
    expect(result).toEqual(updated)
    expect(auth.user).toEqual(updated)
  })

  it('serializes concurrent profile writes so older responses cannot overwrite newer state', async () => {
    let resolveFirst!: (value: any) => void
    let resolveSecond!: (value: any) => void
    mockedApi
      .mockImplementationOnce(() => new Promise((resolve) => (resolveFirst = resolve)) as any)
      .mockImplementationOnce(() => new Promise((resolve) => (resolveSecond = resolve)) as any)
    const auth = useAuthStore(pinia)
    const first = auth.updateProfile({ preferences: { theme: 'light' } })
    const second = auth.updateProfile({ preferences: { language: 'en' } })
    await Promise.resolve()
    expect(mockedApi).toHaveBeenCalledTimes(1)
    expect(mockedApi.mock.calls[0][1]?.body).toEqual({ preferences: { theme: 'light' } })
    resolveFirst({ user: { ...admin, preferences: { theme: 'light' } } })
    await vi.waitFor(() => expect(mockedApi).toHaveBeenCalledTimes(2))
    resolveSecond({ user: { ...admin, preferences: { theme: 'light', language: 'en' } } })
    await Promise.all([first, second])
    expect(auth.user?.preferences).toEqual({ theme: 'light', language: 'en' })
    expect(document.documentElement.dataset.theme).toBe('light')
    expect(document.documentElement.lang).toBe('en')
    // Restore locale for other specs.
    const { setLocale } = await import('@/lib/i18n')
    setLocale('zh-CN')
  })

  it('applies account theme, language and TV preferences on a fresh device', async () => {
    localStorage.clear()
    tokenStore.set('tok')
    mockedApi.mockResolvedValueOnce({
      user: {
        ...admin,
        preferences: { theme: 'dark', language: 'en', tvMode: true },
      },
    })
    const auth = useAuthStore(pinia)
    await auth.bootstrap()
    expect(document.documentElement.dataset.theme).toBe('dark')
    expect(document.documentElement.lang).toBe('en')
    expect(document.documentElement.dataset.tv).toBe('on')
    expect(localStorage.getItem('solune.locale')).toBe('en')
    // Restore defaults for other test files.
    const { setLocale } = await import('@/lib/i18n')
    const { setTvMode } = await import('@/lib/tv')
    setLocale('zh-CN')
    setTvMode(false)
  })

  it('does not override an explicit local language or TV choice', async () => {
    localStorage.setItem('solune.locale', 'zh-CN')
    localStorage.setItem('solune.tv', '0')
    tokenStore.set('tok')
    mockedApi.mockResolvedValueOnce({
      user: { ...admin, preferences: { language: 'en', tvMode: true } },
    })
    const auth = useAuthStore(pinia)
    await auth.bootstrap()
    expect(document.documentElement.lang).toBe('zh-CN')
    expect(document.documentElement.dataset.tv).toBeUndefined()
  })

  it('logs out even when the server request fails', async () => {
    mockedApi.mockResolvedValueOnce({ user: admin, accessToken: 't' })
    const auth = useAuthStore(pinia)
    await auth.login('admin', 'pw')
    expect(tokenStore.get()).toBe('t')

    mockedApi.mockResolvedValueOnce({})
    await auth.logout()
    expect(mockedApi).toHaveBeenLastCalledWith('/auth/logout', { method: 'POST', body: {} })
    expect(tokenStore.get()).toBe('')
    expect(auth.user).toBeNull()

    tokenStore.set('t2')
    auth.user = admin as any
    mockedApi.mockRejectedValueOnce(new Error('offline'))
    await auth.logout()
    expect(tokenStore.get()).toBe('')
    expect(auth.user).toBeNull()
  })
})
