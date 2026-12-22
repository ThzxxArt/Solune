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
  details?: any

  constructor(status: number, code: string, message: string, details?: any) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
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

let refreshPromise: Promise<any | null> | null = null

/** Try to obtain a fresh session using the HttpOnly refresh cookie. */
export async function refreshSession(): Promise<any | null> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      try {
        const res = await fetch(`${API_BASE}/auth/refresh`, {
          method: 'POST',
          credentials: 'include',
          headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
          body: '{}',
        })
        if (!res.ok) return null
        const data = await res.json()
        if (data?.accessToken) tokenStore.set(data.accessToken)
        return data
      } catch {
        return null
      }
    })().finally(() => {
      refreshPromise = null
    })
  }
  return refreshPromise
}

export interface ApiOptions {
  method?: string
  query?: Query
  body?: any
  auth?: boolean
  retry?: boolean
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

  if (res.status === 401 && auth && retry && !path.startsWith('/auth/')) {
    const refreshed = await refreshSession()
    if (refreshed) return api<T>(path, { ...options, retry: false })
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
    throw new ApiError(res.status, code, message, details)
  }

  if (res.status === 204) return undefined as T
  const text = await res.text()
  return (text ? JSON.parse(text) : undefined) as T
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message
  if (error instanceof Error) return error.message
  return t('发生了未知错误')
}
