/** Runtime deployment configuration injected by the Solune backend into index.html. */
interface SoluneRuntimeConfig {
  basePath?: string
  adminPath?: string
  version?: string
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

function resolveAdminPath(value: string | undefined, basePath: string): string {
  const raw = (value || '').trim()
  if (!raw) return `${basePath}/admin/`
  const normalized = normalizeBasePath(raw)
  return normalized ? `${normalized}/` : '/admin/'
}

export const ADMIN_PATH = resolveAdminPath(runtimeConfig().adminPath, BASE_PATH)

/** Injected server version; kept as a fallback for isolated frontend builds/tests. */
export const APP_VERSION = String(runtimeConfig().version || '0.1.18')

/** Prefix an application-relative path with the configured sub-path deployment prefix. */
export function withBase(path: string): string {
  if (!path) return path
  if (/^[a-z][a-z0-9+.-]*:/i.test(path) || path.startsWith('//') || path.startsWith('#')) return path
  const clean = path.startsWith('/') ? path : `/${path}`
  if (!BASE_PATH) return clean
  if (clean === BASE_PATH || clean.startsWith(`${BASE_PATH}/`)) return clean
  return `${BASE_PATH}${clean}`
}
