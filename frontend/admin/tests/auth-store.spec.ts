import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'

const mocks = vi.hoisted(() => ({
  api: vi.fn(),
  refreshSession: vi.fn(),
  refreshSessionWithStatus: vi.fn(),
  tokenStore: {
    get: vi.fn(),
    set: vi.fn(),
    clear: vi.fn(),
  },
}))

vi.mock('@/lib/api', () => ({
  api: mocks.api,
  refreshSession: mocks.refreshSession,
  refreshSessionWithStatus: mocks.refreshSessionWithStatus,
  tokenStore: mocks.tokenStore,
  ApiError: class ApiError extends Error {},
  errorText: (e: unknown) => (e instanceof Error ? e.message : '操作失败'),
  API_BASE: '/api/v1',
}))

import { useAuthStore, type AdminUser } from '@/stores/auth'

const adminUser: AdminUser = {
  id: 'u1',
  username: 'root',
  displayName: 'Root',
  role: 'admin',
}

const normalUser: AdminUser = {
  id: 'u2',
  username: 'alice',
  displayName: 'Alice',
  role: 'user',
}

describe('stores/auth', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    mocks.api.mockReset()
    mocks.refreshSession.mockReset()
    mocks.refreshSessionWithStatus.mockReset()
    mocks.refreshSessionWithStatus.mockImplementation(async () => ({
      data: await mocks.refreshSession(),
      transient: false,
    }))
    mocks.tokenStore.get.mockReset()
    mocks.tokenStore.set.mockReset()
    mocks.tokenStore.clear.mockReset()
  })

  it('initializes with no user and not ready', () => {
    const auth = useAuthStore()
    expect(auth.user).toBeNull()
    expect(auth.ready).toBe(false)
    expect(auth.isAdmin).toBe(false)
  })

  it('isAdmin reflects user role', () => {
    const auth = useAuthStore()
    auth.user = adminUser
    expect(auth.isAdmin).toBe(true)
    auth.user = normalUser
    expect(auth.isAdmin).toBe(false)
  })

  it('bootstrap skips work when already ready', async () => {
    const auth = useAuthStore()
    auth.ready = true
    await auth.bootstrap()
    expect(mocks.api).not.toHaveBeenCalled()
    expect(mocks.refreshSession).not.toHaveBeenCalled()
  })

  it('bootstrap loads /auth/me when a token is present', async () => {
    mocks.tokenStore.get.mockReturnValue('tok')
    mocks.api.mockResolvedValue({ user: adminUser })
    const auth = useAuthStore()
    await auth.bootstrap()
    expect(mocks.api).toHaveBeenCalledWith('/auth/me')
    expect(auth.user).toEqual(adminUser)
    expect(auth.ready).toBe(true)
    expect(mocks.refreshSession).not.toHaveBeenCalled()
  })

  it('bootstrap clears invalid token and falls back to refresh session', async () => {
    mocks.tokenStore.get.mockReturnValue('stale')
    mocks.api.mockRejectedValue(new Error('401'))
    mocks.refreshSession.mockResolvedValue({ accessToken: 'new', user: normalUser })
    const auth = useAuthStore()
    await auth.bootstrap()
    expect(mocks.tokenStore.clear).toHaveBeenCalled()
    expect(mocks.refreshSession).toHaveBeenCalled()
    expect(auth.user).toEqual(normalUser)
    expect(auth.ready).toBe(true)
  })

  it('bootstrap without token uses refresh session and handles null result', async () => {
    mocks.tokenStore.get.mockReturnValue('')
    mocks.refreshSession.mockResolvedValue(null)
    const auth = useAuthStore()
    await auth.bootstrap()
    expect(mocks.api).not.toHaveBeenCalled()
    expect(mocks.refreshSession).toHaveBeenCalled()
    expect(auth.user).toBeNull()
    expect(auth.ready).toBe(true)
  })

  it('bootstrap sets ready even if refreshSession rejects', async () => {
    mocks.tokenStore.get.mockReturnValue('')
    mocks.refreshSession.mockRejectedValue(new Error('down'))
    const auth = useAuthStore()
    await expect(auth.bootstrap()).rejects.toThrow('down')
    expect(auth.ready).toBe(true)
  })

  it('keeps the token on transient failures and recovers after the network returns', async () => {
    mocks.tokenStore.get.mockReturnValue('tok')
    const offline = Object.assign(new Error('offline'), { status: 0 })
    mocks.api.mockRejectedValueOnce(offline).mockResolvedValueOnce({ user: adminUser })
    const restored = vi.fn()
    window.addEventListener('solune:admin-session-restored', restored)
    const auth = useAuthStore()
    try {
      await auth.bootstrap()
      expect(mocks.tokenStore.clear).not.toHaveBeenCalled()
      expect(mocks.refreshSession).not.toHaveBeenCalled()
      expect(auth.user).toBeNull()
      expect(auth.ready).toBe(true)

      window.dispatchEvent(new Event('online'))
      await vi.waitFor(() => expect(auth.user).toEqual(adminUser))
      expect(mocks.api).toHaveBeenCalledTimes(2)
      expect(restored).toHaveBeenCalledTimes(1)
    } finally {
      window.removeEventListener('solune:admin-session-restored', restored)
    }
  })

  it('keeps the token when /auth/me returns 401 after a transient refresh failure', async () => {
    mocks.tokenStore.get.mockReturnValue('tok')
    const expired = Object.assign(new Error('expired'), { status: 401, transient: true })
    mocks.api.mockRejectedValueOnce(expired).mockResolvedValueOnce({ user: adminUser })
    const restored = vi.fn()
    window.addEventListener('solune:admin-session-restored', restored)
    const auth = useAuthStore()
    try {
      await auth.bootstrap()
      expect(mocks.tokenStore.clear).not.toHaveBeenCalled()
      expect(mocks.refreshSession).not.toHaveBeenCalled()
      expect(auth.user).toBeNull()
      expect(auth.ready).toBe(true)

      window.dispatchEvent(new Event('online'))
      await vi.waitFor(() => expect(auth.user).toEqual(adminUser))
      expect(restored).toHaveBeenCalledTimes(1)
    } finally {
      window.removeEventListener('solune:admin-session-restored', restored)
    }
  })

  it('recovers a transient refresh failure online and cancels pending retry on logout', async () => {
    mocks.tokenStore.get.mockReturnValue('')
    mocks.refreshSessionWithStatus.mockResolvedValueOnce({ data: null, transient: true })
    const auth = useAuthStore()
    const restored = vi.fn()
    window.addEventListener('solune:admin-session-restored', restored)
    try {
      await auth.bootstrap()
      expect(auth.user).toBeNull()
      expect(auth.ready).toBe(true)
      mocks.refreshSessionWithStatus.mockResolvedValueOnce({
        data: { accessToken: 'new', user: adminUser },
        transient: false,
      })
      window.dispatchEvent(new Event('online'))
      await vi.waitFor(() => expect(auth.user).toEqual(adminUser))
      expect(restored).toHaveBeenCalledTimes(1)
    } finally {
      window.removeEventListener('solune:admin-session-restored', restored)
    }

    mocks.refreshSessionWithStatus.mockReset()
    mocks.refreshSessionWithStatus.mockResolvedValueOnce({ data: null, transient: true })
    auth.ready = false
    auth.user = null
    await auth.bootstrap()
    mocks.api.mockResolvedValueOnce({})
    await auth.logout()
    window.dispatchEvent(new Event('online'))
    await Promise.resolve()
    expect(mocks.refreshSessionWithStatus).toHaveBeenCalledTimes(1)
    expect(auth.user).toBeNull()
  })

  it('deduplicates concurrent bootstrap calls', async () => {
    let resolveRefresh!: (value: any) => void
    mocks.refreshSession.mockImplementationOnce(() => new Promise((resolve) => (resolveRefresh = resolve)))
    const auth = useAuthStore()
    const p1 = auth.bootstrap()
    const p2 = auth.bootstrap()
    expect(mocks.refreshSession).toHaveBeenCalledTimes(1)
    resolveRefresh({ user: adminUser, accessToken: 'tok' })
    await Promise.all([p1, p2])
    expect(auth.user).toEqual(adminUser)
    expect(auth.ready).toBe(true)
  })

  it('clearSession clears token and user without an API call', () => {
    const auth = useAuthStore()
    auth.user = adminUser
    auth.clearSession()
    expect(mocks.tokenStore.clear).toHaveBeenCalled()
    expect(auth.user).toBeNull()
    expect(mocks.api).not.toHaveBeenCalled()
  })

  it('login posts credentials and applies token/user', async () => {
    mocks.api.mockResolvedValue({ accessToken: 'tok-login', user: adminUser })
    const auth = useAuthStore()
    const user = await auth.login('root', 'secret')
    expect(mocks.api).toHaveBeenCalledWith('/auth/login', {
      method: 'POST',
      body: { username: 'root', password: 'secret', deviceName: 'Admin Console' },
      auth: false,
    })
    expect(user).toEqual(adminUser)
    expect(mocks.tokenStore.set).toHaveBeenCalledWith('tok-login')
    expect(auth.user).toEqual(adminUser)
  })

  it('setup posts credentials and applies token/user', async () => {
    mocks.api.mockResolvedValue({ accessToken: 'tok-setup', user: adminUser })
    const auth = useAuthStore()
    const user = await auth.setup('root', 'password1', 'Root')
    expect(mocks.api).toHaveBeenCalledWith('/auth/setup', {
      method: 'POST',
      body: { username: 'root', password: 'password1', displayName: 'Root' },
      auth: false,
    })
    expect(user).toEqual(adminUser)
    expect(auth.user).toEqual(adminUser)
    expect(mocks.tokenStore.set).toHaveBeenCalledWith('tok-setup')
  })

  it('serializes concurrent updateProfile writes to avoid out-of-order responses', async () => {
    let resolveFirst!: (value: any) => void
    let resolveSecond!: (value: any) => void
    mocks.api
      .mockImplementationOnce(() => new Promise((resolve) => (resolveFirst = resolve)))
      .mockImplementationOnce(() => new Promise((resolve) => (resolveSecond = resolve)))
    const auth = useAuthStore()
    const first = auth.updateProfile({ preferences: { language: 'en' } })
    const second = auth.updateProfile({ preferences: { language: 'zh-CN' } })
    await Promise.resolve()
    expect(mocks.api).toHaveBeenCalledTimes(1)
    expect(mocks.api.mock.calls[0][1]?.body).toEqual({ preferences: { language: 'en' } })
    resolveFirst({ user: { ...adminUser, preferences: { language: 'en' } } })
    await vi.waitFor(() => expect(mocks.api).toHaveBeenCalledTimes(2))
    resolveSecond({ user: { ...adminUser, preferences: { language: 'zh-CN' } } })
    await Promise.all([first, second])
    expect(auth.user?.preferences).toEqual({ language: 'zh-CN' })
  })

  it('logout calls API, clears token and user even if API fails', async () => {
    const auth = useAuthStore()
    auth.user = adminUser
    mocks.api.mockResolvedValue({})
    await auth.logout()
    expect(mocks.api).toHaveBeenCalledWith('/auth/logout', { method: 'POST', body: {} })
    expect(mocks.tokenStore.clear).toHaveBeenCalled()
    expect(auth.user).toBeNull()

    mocks.tokenStore.clear.mockClear()
    auth.user = adminUser
    mocks.api.mockRejectedValue(new Error('offline'))
    await auth.logout()
    expect(mocks.tokenStore.clear).toHaveBeenCalled()
    expect(auth.user).toBeNull()
  })
})
