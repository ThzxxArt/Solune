/** Runtime deployment configuration injected by the Solune backend into index.html. */
interface SoluneRuntimeConfig {
  basePath?: string
  adminPath?: string
}

declare global {
  interface Window {
    __SOLUNE_CONFIG__?: SoluneRuntimeConfig
  }
}

export function normalizeBasePath(value?: string | null): string {
  let text = (value || '').trim()
  if (!text || text === '/') return ''
  if (!text.startsWith('/')) text = '/' + text
  text = text.replace(/\/+$/, '')
  return text === '/' ? '' : text
}

function runtimeConfig(): SoluneRuntimeConfig {
  if (typeof window === 'undefined') return {}
  return window.__SOLUNE_CONFIG__ || {}
}

export const BASE_PATH = normalizeBasePath(runtimeConfig().basePath)
export const ADMIN_PATH = `${BASE_PATH}/admin/`

/** Prefix an application-relative path with the configured sub-path deployment prefix. */
export function withBase(path: string): string {
  if (!path) return path
  if (/^[a-z][a-z0-9+.-]*:/i.test(path) || path.startsWith('//') || path.startsWith('#')) return path
  const clean = path.startsWith('/') ? path : `/${path}`
  return BASE_PATH ? `${BASE_PATH}${clean}` : clean
}
