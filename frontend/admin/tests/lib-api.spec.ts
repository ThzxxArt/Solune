import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, api, errorText, refreshSession, tokenStore } from '@/lib/api'

const fetchMock = vi.fn()

function jsonResponse(status: number, body: any, ok = status >= 200 && status < 300) {
  return {
    status,
    ok,
    json: vi.fn().mockResolvedValue(body),
    text: vi.fn().mockResolvedValue(body === undefined ? '' : JSON.stringify(body)),
  } as any
}

function textResponse(status: number, text: string, ok = status >= 200 && status < 300) {
  return {
    status,
    ok,
    json: vi.fn().mockRejectedValue(new Error('not json')),
    text: vi.fn().mockResolvedValue(text),
  } as any
}

describe('lib/api', () => {
  beforeEach(() => {
    localStorage.clear()
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  describe('tokenStore', () => {
    it('reads, writes and clears tokens via localStorage', () => {
      expect(tokenStore.get()).toBe('')
      tokenStore.set('abc')
      expect(localStorage.getItem('solune.access')).toBe('abc')
      expect(tokenStore.get()).toBe('abc')
      tokenStore.clear()
      expect(localStorage.getItem('solune.access')).toBeNull()
      expect(tokenStore.get()).toBe('')
    })

    it('swallows localStorage errors', () => {
      const getSpy = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
        throw new Error('denied')
      })
      expect(tokenStore.get()).toBe('')
      getSpy.mockRestore()

      const setSpy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
        throw new Error('denied')
      })
      expect(() => tokenStore.set('x')).not.toThrow()
      setSpy.mockRestore()

      const removeSpy = vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => {
        throw new Error('denied')
      })
      expect(() => tokenStore.clear()).not.toThrow()
      removeSpy.mockRestore()
    })
  })

  describe('ApiError and errorText', () => {
    it('creates ApiError instances', () => {
      const err = new ApiError(404, 'not_found', 'missing')
      expect(err).toBeInstanceOf(Error)
      expect(err.status).toBe(404)
      expect(err.code).toBe('not_found')
      expect(err.message).toBe('missing')
    })

    it('returns messages for Errors and fallback for other values', () => {
      expect(errorText(new Error('boom'))).toBe('boom')
      expect(errorText('nope')).toBe('操作失败')
      expect(errorText(null)).toBe('操作失败')
    })
  })

  describe('refreshSession', () => {
    it('refreshes and persists access token', async () => {
      fetchMock.mockResolvedValueOnce(jsonResponse(200, { accessToken: 'fresh', user: { id: 'u1' } }))
      const data = await refreshSession()
      expect(data).toEqual({ accessToken: 'fresh', user: { id: 'u1' } })
      expect(tokenStore.get()).toBe('fresh')
      expect(fetchMock).toHaveBeenCalledWith('/api/v1/auth/refresh', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: '{}',
      })
    })

    it('returns data without access token', async () => {
      fetchMock.mockResolvedValueOnce(jsonResponse(200, { user: { id: 'u1' } }))
      const data = await refreshSession()
      expect(data).toEqual({ user: { id: 'u1' } })
      expect(tokenStore.get()).toBe('')
    })

    it('returns null when response is not ok', async () => {
      fetchMock.mockResolvedValueOnce({ ok: false, status: 401 } as any)
      expect(await refreshSession()).toBeNull()
    })

    it('returns null when fetch rejects', async () => {
      fetchMock.mockRejectedValueOnce(new Error('offline'))
      expect(await refreshSession()).toBeNull()
    })

    it('deduplicates concurrent refresh calls', async () => {
      let resolveFetch!: (value: any) => void
      fetchMock.mockImplementationOnce(() => new Promise((resolve) => (resolveFetch = resolve)))
      const p1 = refreshSession()
      const p2 = refreshSession()
      expect(fetchMock).toHaveBeenCalledTimes(1)
      resolveFetch(jsonResponse(200, { accessToken: 'shared' }))
      const [r1, r2] = await Promise.all([p1, p2])
      expect(r1).toBe(r2)
      expect(r1).toEqual({ accessToken: 'shared' })
      expect(tokenStore.get()).toBe('shared')
    })

    it('reuses a token rotated by another admin tab through Web Locks', async () => {
      tokenStore.set('before-tab')
      const request = vi.fn(async (_name: string, callback: () => Promise<any>) => {
        tokenStore.set('other-tab-token')
        return callback()
      })
      Object.defineProperty(navigator, 'locks', { configurable: true, value: { request } })
      try {
        const data = await refreshSession()
        expect(data).toEqual({ accessToken: 'other-tab-token' })
        expect(fetchMock).not.toHaveBeenCalled()
        expect(request).toHaveBeenCalledWith('solune-auth-refresh', expect.any(Function))
        expect(tokenStore.get()).toBe('other-tab-token')
      } finally {
        tokenStore.clear()
        delete (navigator as any).locks
      }
    })
  })

  describe('api', () => {
    it('performs GET without auth and parses JSON text', async () => {
      fetchMock.mockResolvedValueOnce(textResponse(200, '{"items":[1,2]}'))
      const result = await api('/public')
      expect(result).toEqual({ items: [1, 2] })
      expect(fetchMock).toHaveBeenCalledWith('/api/v1/public', {
        method: 'GET',
        headers: { Accept: 'application/json' },
        body: undefined,
        credentials: 'include',
      })
    })

    it('adds bearer token, body and query string, skipping empty values', async () => {
      tokenStore.set('tok')
      fetchMock.mockResolvedValueOnce(jsonResponse(200, { ok: true }))
      const result = await api('/things', {
        method: 'POST',
        query: {
          q: 'hello world',
          status: 'ready',
          page: 2,
          active: false,
          empty: '',
          nothing: null,
          missing: undefined,
        },
        body: { name: 'x' },
      })
      expect(result).toEqual({ ok: true })
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/v1/things?q=hello%20world&status=ready&page=2&active=false',
        {
          method: 'POST',
          headers: {
            Accept: 'application/json',
            'Content-Type': 'application/json',
            Authorization: 'Bearer tok',
          },
          body: '{"name":"x"}',
          credentials: 'include',
        },
      )
    })

    it('returns empty query string when all query values are empty', async () => {
      fetchMock.mockResolvedValueOnce(jsonResponse(200, {}))
      await api('/things', { query: { a: undefined, b: null, c: '' } })
      expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/things')
    })

    it('omits auth header when auth disabled or no token', async () => {
      fetchMock.mockResolvedValueOnce(jsonResponse(200, {}))
      await api('/auth/login', { method: 'POST', auth: false })
      expect((fetchMock.mock.calls[0][1].headers as any).Authorization).toBeUndefined()
      tokenStore.set('tok')
      fetchMock.mockResolvedValueOnce(jsonResponse(200, {}))
      await api('/public', { auth: false })
      expect((fetchMock.mock.calls[1][1].headers as any).Authorization).toBeUndefined()
    })

    it('returns undefined for 204 and empty body', async () => {
      fetchMock.mockResolvedValueOnce({ status: 204, ok: true, text: vi.fn() } as any)
      expect(await api('/delete', { method: 'DELETE' })).toBeUndefined()
      fetchMock.mockResolvedValueOnce(textResponse(200, ''))
      expect(await api('/empty')).toBeUndefined()
    })

    it('throws ApiError for network failures', async () => {
      fetchMock.mockRejectedValueOnce(new Error('ECONNREFUSED'))
      await expect(api('/x')).rejects.toMatchObject({
        status: 0,
        code: 'network_error',
        message: '无法连接到 Solune 服务',
      })
    })

    it('parses structured errors from failed responses', async () => {
      fetchMock.mockResolvedValueOnce(jsonResponse(400, { error: { code: 'bad_input', message: '参数错误' } }, false))
      await expect(api('/x')).rejects.toMatchObject({
        status: 400,
        code: 'bad_input',
        message: '参数错误',
      })
    })

    it('falls back to defaults when error body lacks fields or is not json', async () => {
      fetchMock.mockResolvedValueOnce(jsonResponse(500, { error: {} }, false))
      await expect(api('/x')).rejects.toMatchObject({
        status: 500,
        code: 'error',
        message: '请求失败（500）',
      })

      fetchMock.mockResolvedValueOnce({
        status: 502,
        ok: false,
        json: vi.fn().mockRejectedValue(new Error('bad')),
        text: vi.fn(),
      } as any)
      await expect(api('/x')).rejects.toMatchObject({
        status: 502,
        code: 'error',
        message: '请求失败（502）',
      })
    })

    it('clears the session and notifies the shell when refresh fails', async () => {
      tokenStore.set('old')
      const listener = vi.fn()
      window.addEventListener('solune:admin-unauthorized', listener)
      fetchMock
        .mockResolvedValueOnce(jsonResponse(401, {}, false))
        .mockResolvedValueOnce({ ok: false, status: 401 } as any)
      await expect(api('/admin/overview')).rejects.toMatchObject({ status: 401 })
      expect(tokenStore.get()).toBe('')
      expect(listener).toHaveBeenCalledTimes(1)
      window.removeEventListener('solune:admin-unauthorized', listener)
    })

    it('retries once after a successful refresh on 401', async () => {
      tokenStore.set('old')
      fetchMock
        .mockResolvedValueOnce(jsonResponse(401, {}, false))
        .mockResolvedValueOnce(jsonResponse(200, { accessToken: 'new-token' }))
        .mockResolvedValueOnce(jsonResponse(200, { ok: true }))

      const result = await api('/admin/overview')
      expect(result).toEqual({ ok: true })
      expect(fetchMock).toHaveBeenCalledTimes(3)
      expect(fetchMock.mock.calls[1][0]).toBe('/api/v1/auth/refresh')
      expect(fetchMock.mock.calls[2][1].headers.Authorization).toBe('Bearer new-token')
    })

    it('throws the original error when refresh fails on 401', async () => {
      fetchMock
        .mockResolvedValueOnce(jsonResponse(401, { error: { code: 'expired', message: '登录已过期' } }, false))
        .mockResolvedValueOnce({ ok: false, status: 401 } as any)

      await expect(api('/admin/overview')).rejects.toMatchObject({
        status: 401,
        code: 'expired',
        message: '登录已过期',
      })
    })

    it('does not refresh for unauthenticated auth endpoints, auth=false, or retry=false but refreshes /auth/me', async () => {
      fetchMock.mockResolvedValueOnce(jsonResponse(401, {}, false))
      await expect(api('/auth/login')).rejects.toMatchObject({ status: 401 })
      expect(fetchMock).toHaveBeenCalledTimes(1)

      fetchMock.mockResolvedValueOnce(jsonResponse(401, {}, false))
      await expect(api('/admin/overview', { auth: false })).rejects.toMatchObject({ status: 401 })
      expect(fetchMock).toHaveBeenCalledTimes(2)

      fetchMock.mockResolvedValueOnce(jsonResponse(401, {}, false))
      await expect(api('/admin/overview', { retry: false })).rejects.toMatchObject({ status: 401 })
      expect(fetchMock).toHaveBeenCalledTimes(3)

      tokenStore.set('old')
      fetchMock
        .mockResolvedValueOnce(jsonResponse(401, {}, false))
        .mockResolvedValueOnce(jsonResponse(200, { accessToken: 'fresh', user: { id: 'u1' } }))
        .mockResolvedValueOnce(jsonResponse(200, { user: { id: 'u1' } }))
      await expect(api('/auth/me')).resolves.toEqual({ user: { id: 'u1' } })
      expect(fetchMock).toHaveBeenCalledTimes(6)
      expect(fetchMock.mock.calls[5][1].headers.Authorization).toBe('Bearer fresh')
    })

    it('clears the session when the retried request is also 401 and does not retry infinitely', async () => {
      tokenStore.set('old')
      const listener = vi.fn()
      window.addEventListener('solune:admin-unauthorized', listener)
      fetchMock
        .mockResolvedValueOnce(jsonResponse(401, {}, false))
        .mockResolvedValueOnce(jsonResponse(200, { accessToken: 'new' }))
        .mockResolvedValueOnce(jsonResponse(401, { error: { code: 'still', message: 'still bad' } }, false))

      await expect(api('/admin/overview')).rejects.toMatchObject({ status: 401, code: 'still' })
      expect(tokenStore.get()).toBe('')
      expect(listener).toHaveBeenCalledTimes(1)
      window.removeEventListener('solune:admin-unauthorized', listener)
    })

    it('preserves the session on transient refresh failures (network/5xx/429)', async () => {
      tokenStore.set('keep')
      const listener = vi.fn()
      window.addEventListener('solune:admin-unauthorized', listener)
      fetchMock
        .mockResolvedValueOnce(jsonResponse(401, { error: { code: 'expired', message: 'expired' } }, false))
        .mockRejectedValueOnce(new Error('offline'))
      await expect(api('/admin/overview')).rejects.toMatchObject({
        status: 401,
        code: 'expired',
        transient: true,
      })
      expect(tokenStore.get()).toBe('keep')
      expect(listener).not.toHaveBeenCalled()

      fetchMock
        .mockResolvedValueOnce(jsonResponse(401, {}, false))
        .mockResolvedValueOnce(jsonResponse(503, {}, false))
      await expect(api('/admin/overview')).rejects.toMatchObject({ status: 401, transient: true })
      expect(tokenStore.get()).toBe('keep')
      expect(listener).not.toHaveBeenCalled()
      window.removeEventListener('solune:admin-unauthorized', listener)
    })

    it('clears the session when a forbidden response indicates a lost admin role', async () => {
      tokenStore.set('old')
      const listener = vi.fn()
      window.addEventListener('solune:admin-unauthorized', listener)
      fetchMock.mockResolvedValueOnce(
        jsonResponse(403, { error: { code: 'forbidden', message: '需要管理员权限' } }, false),
      )
      await expect(api('/admin/overview')).rejects.toMatchObject({ status: 403, code: 'forbidden' })
      expect(tokenStore.get()).toBe('')
      expect(listener).toHaveBeenCalledTimes(1)
      window.removeEventListener('solune:admin-unauthorized', listener)
    })

    it('treats non-JSON success bodies as an invalid response without clearing the session', async () => {
      tokenStore.set('keep')
      fetchMock.mockResolvedValueOnce(textResponse(200, '<html>proxy</html>'))
      await expect(api('/admin/overview')).rejects.toMatchObject({
        status: 200,
        code: 'invalid_response',
        message: '服务响应格式异常',
      })
      expect(tokenStore.get()).toBe('keep')
    })
  })
})
