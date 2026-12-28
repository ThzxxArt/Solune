import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  API_BASE,
  ApiError,
  api,
  errorMessage,
  refreshSession,
  refreshSessionWithStatus,
  tokenStore,
} from '@/lib/api'
import { mockResponse } from '../helpers'

const fetchMock = vi.fn()

beforeEach(() => {
  localStorage.clear()
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
})

describe('tokenStore', () => {
  it('gets, sets and clears the access token', () => {
    expect(tokenStore.get()).toBe('')
    tokenStore.set('abc')
    expect(localStorage.getItem('solune.access')).toBe('abc')
    expect(tokenStore.get()).toBe('abc')
    tokenStore.clear()
    expect(tokenStore.get()).toBe('')
  })

  it('swallows localStorage errors', () => {
    const getSpy = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied')
    })
    const setSpy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('denied')
    })
    const removeSpy = vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => {
      throw new Error('denied')
    })
    expect(tokenStore.get()).toBe('')
    expect(() => tokenStore.set('x')).not.toThrow()
    expect(() => tokenStore.clear()).not.toThrow()
    getSpy.mockRestore()
    setSpy.mockRestore()
    removeSpy.mockRestore()
  })
})

describe('ApiError and errorMessage', () => {
  it('stores status, code, message and details', () => {
    const err = new ApiError(404, 'not_found', 'missing', { id: 1 })
    expect(err).toBeInstanceOf(Error)
    expect(err.name).toBe('ApiError')
    expect(err.status).toBe(404)
    expect(err.code).toBe('not_found')
    expect(err.message).toBe('missing')
    expect(err.details).toEqual({ id: 1 })
  })

  it('formats different error kinds', () => {
    expect(errorMessage(new ApiError(400, 'bad', 'bad request'))).toBe('bad request')
    expect(errorMessage(new Error('boom'))).toBe('boom')
    expect(errorMessage('weird')).toBe('发生了未知错误')
    expect(errorMessage(null)).toBe('发生了未知错误')
  })
})

describe('refreshSession', () => {
  it('refreshes the session, stores the access token and returns data', async () => {
    fetchMock.mockResolvedValueOnce(mockResponse({ json: { accessToken: 'fresh', user: { id: 'u1' } } }))
    const data = await refreshSession()
    expect(data).toEqual({ accessToken: 'fresh', user: { id: 'u1' } })
    expect(tokenStore.get()).toBe('fresh')
    expect(fetchMock).toHaveBeenCalledWith(`${API_BASE}/auth/refresh`, expect.objectContaining({ method: 'POST' }))
  })

  it('returns null when response is not ok', async () => {
    fetchMock.mockResolvedValueOnce(mockResponse({ status: 401, json: {} }))
    await expect(refreshSession()).resolves.toBeNull()
  })

  it('returns null when fetch throws', async () => {
    fetchMock.mockRejectedValueOnce(new Error('offline'))
    await expect(refreshSession()).resolves.toBeNull()
  })

  it('returns data without token and deduplicates concurrent calls', async () => {
    let resolveFetch!: (value: any) => void
    fetchMock.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveFetch = resolve
        }),
    )
    const p1 = refreshSession()
    const p2 = refreshSession()
    expect(fetchMock).toHaveBeenCalledTimes(1)
    resolveFetch(mockResponse({ json: { user: { id: 'u2' } } }))
    const [a, b] = await Promise.all([p1, p2])
    expect(a).toEqual({ user: { id: 'u2' } })
    expect(b).toEqual(a)
    expect(tokenStore.get()).toBe('')
  })
})

describe('refreshSessionWithStatus', () => {
  it('reports transient failures for network errors and retryable statuses', async () => {
    fetchMock.mockRejectedValueOnce(new Error('offline'))
    await expect(refreshSessionWithStatus()).resolves.toEqual({ data: null, transient: true })
    for (const status of [429, 500, 503]) {
      fetchMock.mockResolvedValueOnce(mockResponse({ status, json: {} }))
      await expect(refreshSessionWithStatus()).resolves.toEqual({ data: null, transient: true })
    }
    fetchMock.mockResolvedValueOnce(mockResponse({ status: 401, json: {} }))
    await expect(refreshSessionWithStatus()).resolves.toEqual({ data: null, transient: false })
  })
})

describe('api()', () => {
  it('builds query strings and skips empty values', async () => {
    fetchMock.mockResolvedValueOnce(mockResponse({ json: { ok: true } }))
    const result = await api('/items', {
      query: { a: 'x y', b: 2, c: true, d: undefined, e: null, f: '' },
    })
    expect(result).toEqual({ ok: true })
    expect(fetchMock).toHaveBeenCalledWith(
      `${API_BASE}/items?a=x%20y&b=2&c=true`,
      expect.objectContaining({ method: 'GET', credentials: 'include' }),
    )
  })

  it('omits query string when all values are skipped or no query', async () => {
    fetchMock.mockResolvedValueOnce(mockResponse({ json: { ok: 1 } }))
    await api('/items', { query: { a: undefined, b: '' } })
    expect(fetchMock.mock.calls[0][0]).toBe(`${API_BASE}/items`)
    fetchMock.mockResolvedValueOnce(mockResponse({ json: { ok: 2 } }))
    await api('/items')
    expect(fetchMock.mock.calls[1][0]).toBe(`${API_BASE}/items`)
  })

  it('adds Authorization header when token exists and auth enabled', async () => {
    tokenStore.set('tok')
    fetchMock.mockResolvedValueOnce(mockResponse({ json: {} }))
    await api('/me')
    const headers = fetchMock.mock.calls[0][1].headers
    expect(headers.Authorization).toBe('Bearer tok')
    expect(headers.Accept).toBe('application/json')
    expect(headers['Content-Type']).toBeUndefined()
  })

  it('does not add Authorization header when auth is false or token missing', async () => {
    tokenStore.set('tok')
    fetchMock.mockResolvedValueOnce(mockResponse({ json: {} }))
    await api('/auth/login', { auth: false })
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBeUndefined()
    tokenStore.clear()
    fetchMock.mockResolvedValueOnce(mockResponse({ json: {} }))
    await api('/me')
    expect(fetchMock.mock.calls[1][1].headers.Authorization).toBeUndefined()
  })

  it('serializes JSON body and sets Content-Type', async () => {
    fetchMock.mockResolvedValueOnce(mockResponse({ json: { ok: true } }))
    await api('/items', { method: 'POST', body: { a: 1 } })
    const init = fetchMock.mock.calls[0][1]
    expect(init.method).toBe('POST')
    expect(init.body).toBe('{"a":1}')
    expect(init.headers['Content-Type']).toBe('application/json')
  })

  it('passes FormData body through without Content-Type', async () => {
    const form = new FormData()
    form.append('name', 'test')
    fetchMock.mockResolvedValueOnce(mockResponse({ json: { ok: true } }))
    await api('/upload', { method: 'POST', body: form })
    const init = fetchMock.mock.calls[0][1]
    expect(init.body).toBe(form)
    expect(init.headers['Content-Type']).toBeUndefined()
  })

  it('returns undefined for 204 responses and empty text', async () => {
    fetchMock.mockResolvedValueOnce(mockResponse({ status: 204 }))
    await expect(api('/items/1', { method: 'DELETE' })).resolves.toBeUndefined()
    fetchMock.mockResolvedValueOnce(mockResponse({ status: 200, text: '' }))
    await expect(api('/empty')).resolves.toBeUndefined()
  })

  it('parses JSON text responses', async () => {
    fetchMock.mockResolvedValueOnce(mockResponse({ text: '{"value":42}' }))
    await expect(api('/value')).resolves.toEqual({ value: 42 })
  })

  it('wraps non-JSON success responses in an ApiError', async () => {
    fetchMock.mockResolvedValueOnce(mockResponse({ status: 200, text: '<html>proxy page</html>' }))
    await expect(api('/value')).rejects.toMatchObject({
      name: 'ApiError',
      status: 200,
      code: 'invalid_response',
    })
  })

  it('throws network_error ApiError when fetch rejects', async () => {
    fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch'))
    await expect(api('/x')).rejects.toMatchObject({
      status: 0,
      code: 'network_error',
      message: '无法连接到 Solune 服务，请确认服务已启动',
    })
  })

  it('throws structured ApiError from JSON error body', async () => {
    fetchMock.mockResolvedValueOnce(
      mockResponse({
        status: 422,
        json: { error: { code: 'invalid', message: '参数错误', details: { field: 'name' } } },
      }),
    )
    await expect(api('/x')).rejects.toMatchObject({
      status: 422,
      code: 'invalid',
      message: '参数错误',
      details: { field: 'name' },
    })
  })

  it('falls back to defaults when error JSON lacks error field', async () => {
    fetchMock.mockResolvedValueOnce(mockResponse({ status: 500, json: { nope: true } }))
    await expect(api('/x')).rejects.toMatchObject({ status: 500, code: 'error', message: '请求失败（500）' })
  })

  it('falls back to defaults when error body is not JSON', async () => {
    fetchMock.mockResolvedValueOnce(mockResponse({ status: 502, jsonError: true }))
    await expect(api('/x')).rejects.toMatchObject({ status: 502, code: 'error', message: '请求失败（502）' })
  })

  it('retries once after refreshing on 401', async () => {
    fetchMock
      .mockResolvedValueOnce(mockResponse({ status: 401, json: {} }))
      .mockResolvedValueOnce(mockResponse({ json: { accessToken: 'newtok', user: { id: 'u1' } } }))
      .mockResolvedValueOnce(mockResponse({ json: { ok: true } }))
    await expect(api('/me')).resolves.toEqual({ ok: true })
    expect(fetchMock).toHaveBeenCalledTimes(3)
    expect(fetchMock.mock.calls[2][1].headers.Authorization).toBe('Bearer newtok')
  })

  it('clears the session when the refreshed retry still returns 401', async () => {
    tokenStore.set('stale')
    const unauthorized = vi.fn()
    window.addEventListener('solune:unauthorized', unauthorized)
    try {
      fetchMock
        .mockResolvedValueOnce(mockResponse({ status: 401, json: {} }))
        .mockResolvedValueOnce(mockResponse({ json: { accessToken: 'fresh', user: { id: 'u1' } } }))
        .mockResolvedValueOnce(mockResponse({ status: 401, json: {} }))
      await expect(api('/me')).rejects.toMatchObject({ status: 401, transient: false })
      expect(fetchMock).toHaveBeenCalledTimes(3)
      expect(tokenStore.get()).toBe('')
      expect(unauthorized).toHaveBeenCalledTimes(1)
    } finally {
      window.removeEventListener('solune:unauthorized', unauthorized)
    }
  })

  it('throws the 401 when refresh fails', async () => {
    tokenStore.set('stale')
    const unauthorized = vi.fn()
    window.addEventListener('solune:unauthorized', unauthorized)
    fetchMock
      .mockResolvedValueOnce(mockResponse({ status: 401, json: {} }))
      .mockResolvedValueOnce(mockResponse({ status: 401, json: {} }))
    await expect(api('/me')).rejects.toMatchObject({ status: 401, transient: false })
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(tokenStore.get()).toBe('')
    expect(unauthorized).toHaveBeenCalledTimes(1)
    window.removeEventListener('solune:unauthorized', unauthorized)
  })

  it('keeps the token and stays signed in when the refresh request fails transiently', async () => {
    tokenStore.set('still-valid')
    const unauthorized = vi.fn()
    window.addEventListener('solune:unauthorized', unauthorized)
    try {
      fetchMock
        .mockResolvedValueOnce(mockResponse({ status: 401, json: {} }))
        .mockRejectedValueOnce(new Error('offline'))
      await expect(api('/me')).rejects.toMatchObject({ status: 401, transient: true })
      expect(tokenStore.get()).toBe('still-valid')
      expect(unauthorized).not.toHaveBeenCalled()

      fetchMock
        .mockResolvedValueOnce(mockResponse({ status: 401, json: {} }))
        .mockResolvedValueOnce(mockResponse({ status: 503, json: {} }))
      await expect(api('/me')).rejects.toMatchObject({ status: 401, transient: true })
      expect(tokenStore.get()).toBe('still-valid')
      expect(unauthorized).not.toHaveBeenCalled()
    } finally {
      window.removeEventListener('solune:unauthorized', unauthorized)
      tokenStore.clear()
    }
  })

  it('does not retry on 401 when retry is disabled, auth is false, or path is an unauthenticated auth endpoint', async () => {
    fetchMock.mockResolvedValueOnce(mockResponse({ status: 401, json: {} }))
    await expect(api('/me', { retry: false })).rejects.toMatchObject({ status: 401 })
    expect(fetchMock).toHaveBeenCalledTimes(1)

    fetchMock.mockResolvedValueOnce(mockResponse({ status: 401, json: {} }))
    await expect(api('/me', { auth: false })).rejects.toMatchObject({ status: 401 })
    expect(fetchMock).toHaveBeenCalledTimes(2)

    fetchMock.mockResolvedValueOnce(mockResponse({ status: 401, json: {} }))
    await expect(api('/auth/login')).rejects.toMatchObject({ status: 401 })
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })

  it('refreshes and retries authenticated account endpoints under /auth/me', async () => {
    tokenStore.set('expired')
    fetchMock
      .mockResolvedValueOnce(mockResponse({ status: 401, json: {} }))
      .mockResolvedValueOnce(mockResponse({ json: { accessToken: 'fresh', user: { id: 'u1' } } }))
      .mockResolvedValueOnce(mockResponse({ json: { user: { id: 'u1' } } }))
    await expect(api('/auth/me')).resolves.toEqual({ user: { id: 'u1' } })
    expect(fetchMock).toHaveBeenCalledTimes(3)
    expect(fetchMock.mock.calls[2][1].headers.Authorization).toBe('Bearer fresh')
  })
})
