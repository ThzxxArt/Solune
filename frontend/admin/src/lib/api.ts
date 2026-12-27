import { t } from './i18n'
import { withBase } from './runtime'

export const API_BASE = withBase('/api/v1')
const TOKEN_KEY = 'solune.access'

export const tokenStore = {
  get(): string {
    try {
      return localStorage.getItem(TOKEN_KEY) || ''
    } catch {
      return ''
    }
  },
  set(value: string) {
    try {
      localStorage.setItem(TOKEN_KEY, value)
    } catch {
      /* ignore */
    }
  },
  clear() {
    try {
      localStorage.removeItem(TOKEN_KEY)
    } catch {
      /* ignore */
    }
  },
}

export class ApiError extends Error {
  status: number
  code: string
  transient: boolean
  constructor(status: number, code: string, message: string, transient = false) {
    super(message)
    this.status = status
    this.code = code
    this.transient = transient
  }
}

type Query = Record<string, string | number | boolean | null | undefined>

function buildQuery(query?: Query): string {
  if (!query) return ''
  const parts: string[] = []
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === '') continue
    parts.push(`${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`)
  }
  return parts.length ? `?${parts.join('&')}` : ''
}

let refreshPromise: Promise<RefreshOutcome> | null = null

interface RefreshOutcome {
  data: any | null
  transient: boolean
}

function isTransientStatus(status: number): boolean {
  return status === 0 || status === 429 || status >= 500
}

async function requestRefresh(): Promise<RefreshOutcome> {
  try {
    const res = await fetch(`${API_BASE}/auth/refresh`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: '{}',
    })
    if (!res.ok) return { data: null, transient: isTransientStatus(res.status) }
    const data = await res.json()
    if (data?.accessToken) tokenStore.set(data.accessToken)
    return { data, transient: false }
  } catch {
    return { data: null, transient: true }
  }
}

export async function refreshSessionWithStatus(): Promise<RefreshOutcome> {
  if (!refreshPromise) {
    const beforeToken = tokenStore.get()
    refreshPromise = (async (): Promise<RefreshOutcome> => {
      const locks = typeof navigator !== 'undefined' ? (navigator as any).locks : null
      if (locks?.request) {
        try {
          return await locks.request('solune-auth-refresh', async (): Promise<RefreshOutcome> => {
            // Another admin tab may already have rotated the cookie/token while this tab waited.
            const current = tokenStore.get()
            if (current && current !== beforeToken) {
              return { data: { accessToken: current }, transient: false }
            }
            return requestRefresh()
          })
        } catch {
          /* Web Locks unavailable or rejected: fall back to a direct refresh. */
        }
      }
      return requestRefresh()
    })().finally(() => {
      refreshPromise = null
    })
  }
  return refreshPromise
}

export async function refreshSession(): Promise<any | null> {
  const outcome = await refreshSessionWithStatus()
  return outcome.data
}

export interface ApiOptions {
  method?: string
  query?: Query
  body?: any
  auth?: boolean
  retry?: boolean
}

function requiresRefreshOn401(path: string): boolean {
  const clean = path.split('?')[0]
  if (!clean.startsWith('/auth/')) return true
  return clean === '/auth/me' || clean.startsWith('/auth/me/')
}

export async function api<T = any>(path: string, options: ApiOptions = {}): Promise<T> {
  const { method = 'GET', query, body, auth = true, retry = true } = options
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const token = tokenStore.get()
  if (auth && token) headers.Authorization = `Bearer ${token}`
  let res: Response
  try {
    res = await fetch(API_BASE + path + buildQuery(query), {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: 'include',
    })
  } catch {
    throw new ApiError(0, 'network_error', t('无法连接到 Solune 服务'))
  }
  let transientRefresh = false
  if (res.status === 401 && auth && requiresRefreshOn401(path)) {
    if (retry) {
      const refreshed = await refreshSessionWithStatus()
      if (refreshed.data) return api<T>(path, { ...options, retry: false })
      transientRefresh = refreshed.transient
    }
    if (!transientRefresh) {
      tokenStore.clear()
      if (typeof window !== 'undefined') window.dispatchEvent(new Event('solune:admin-unauthorized'))
    }
  }
  if (!res.ok) {
    let code = 'error'
    let message = t('请求失败（{status}）', { status: res.status })
    try {
      const data = await res.json()
      if (data?.error) {
        code = data.error.code || code
        message = data.error.message || message
      }
    } catch {
      /* ignore */
    }
    if (
      res.status === 403 &&
      code === 'forbidden' &&
      auth &&
      !path.startsWith('/auth/')
    ) {
      // An administrator demoted in another session must be returned to the login screen.
      tokenStore.clear()
      if (typeof window !== 'undefined') window.dispatchEvent(new Event('solune:admin-unauthorized'))
    }
    throw new ApiError(res.status, code, message, transientRefresh)
  }
  if (res.status === 204) return undefined as T
  const text = await res.text()
  if (!text) return undefined as T
  try {
    return JSON.parse(text) as T
  } catch {
    throw new ApiError(res.status, 'invalid_response', t('服务响应格式异常'))
  }
}

export function errorText(error: unknown): string {
  if (error instanceof Error) return error.message
  return t('操作失败')
}
