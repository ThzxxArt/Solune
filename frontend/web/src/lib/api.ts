import { ref } from 'vue'
import { t } from './i18n'
import { withBase } from './runtime'

export const API_BASE = withBase('/api/v1')
const TOKEN_KEY = 'solune.access'
/** Bumped whenever the access token changes so computed media URLs can react to refreshes. */
export const tokenRevision = ref(0)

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
    tokenRevision.value += 1
  },
  clear() {
    try {
      localStorage.removeItem(TOKEN_KEY)
    } catch {
      /* ignore */
    }
    tokenRevision.value += 1
  },
}

export class ApiError extends Error {
  status: number
  code: string
  details?: any
  /** True when a refresh attempt failed transiently (network / 429 / 5xx) rather than being rejected. */
  transient: boolean

  constructor(status: number, code: string, message: string, details?: any, transient = false) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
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

export interface RefreshOutcome {
  data: any | null
  transient: boolean
}

let refreshPromise: Promise<RefreshOutcome> | null = null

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

/** Try to obtain a fresh session and report whether the failure was transient. */
export async function refreshSessionWithStatus(): Promise<RefreshOutcome> {
  if (!refreshPromise) {
    const beforeToken = tokenStore.get()
    refreshPromise = (async (): Promise<RefreshOutcome> => {
      const runRefresh = async (): Promise<RefreshOutcome> => {
        const locks = typeof navigator !== 'undefined' ? (navigator as any).locks : null
        if (locks?.request) {
          try {
            return await locks.request('solune-auth-refresh', async (): Promise<RefreshOutcome> => {
              // Another tab may have rotated the token while this tab waited for the lock.
              const current = tokenStore.get()
              if (current && current !== beforeToken) return { data: { accessToken: current }, transient: false }
              return requestRefresh()
            })
          } catch {
            /* Web Locks unavailable or rejected: fall back to a direct refresh. */
          }
        }
        return requestRefresh()
      }
      return runRefresh()
    })().finally(() => {
      refreshPromise = null
    })
  }
  return refreshPromise
}

/** Try to obtain a fresh session using the HttpOnly refresh cookie. */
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
  // Unauthenticated auth endpoints must never trigger refresh loops; authenticated
  // account endpoints such as /auth/me and /auth/me/api-keys should refresh like any API call.
  if (!clean.startsWith('/auth/')) return true
  return clean === '/auth/me' || clean.startsWith('/auth/me/')
}

export async function api<T = any>(path: string, options: ApiOptions = {}): Promise<T> {
  const { method = 'GET', query, body, auth = true, retry = true } = options
  const headers: Record<string, string> = { Accept: 'application/json' }
  const isForm = typeof FormData !== 'undefined' && body instanceof FormData
  if (body !== undefined && !isForm) headers['Content-Type'] = 'application/json'
  const token = tokenStore.get()
  if (auth && token) headers.Authorization = `Bearer ${token}`

  let res: Response
  try {
    res = await fetch(API_BASE + path + buildQuery(query), {
      method,
      headers,
      body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
      credentials: 'include',
    })
  } catch {
    throw new ApiError(0, 'network_error', t('无法连接到 Solune 服务，请确认服务已启动'))
  }

  let refreshTransient = false
  if (res.status === 401 && auth && requiresRefreshOn401(path)) {
    let freshToken = false
    if (retry) {
      const refreshed = await refreshSessionWithStatus()
      if (refreshed.data) return api<T>(path, { ...options, retry: false })
      // Network failures, 429 and 5xx must not log the user out: the refresh cookie is still
      // valid and an online retry can restore the session once connectivity returns.
      refreshTransient = refreshed.transient
      freshToken = !refreshed.transient && !!token
    } else {
      freshToken = !!token
    }
    if (freshToken && !refreshTransient) {
      // Refresh may have succeeded while the retried request still got 401 (account disabled,
      // session revoked, stale cross-tab token): clear the session just like admin does.
      tokenStore.clear()
      if (typeof window !== 'undefined') window.dispatchEvent(new Event('solune:unauthorized'))
    }
  }

  if (!res.ok) {
    let code = 'error'
    let message = t('请求失败（{status}）', { status: res.status })
    let details: any
    try {
      const data = await res.json()
      if (data?.error) {
        code = data.error.code || code
        message = data.error.message || message
        details = data.error.details
      }
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, code, message, details, refreshTransient)
  }

  if (res.status === 204) return undefined as T
  const text = await res.text()
  if (!text) return undefined as T
  try {
    return JSON.parse(text) as T
  } catch {
    throw new ApiError(res.status, 'invalid_response', t('服务器返回了无法解析的响应'))
  }
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message
  if (error instanceof Error) return error.message
  return t('发生了未知错误')
}
