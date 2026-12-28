/** Small bridge layer for the official Tauri / Capacitor native shells. */
import { APP_VERSION, withBase } from './runtime'

export const TAURI_RECONFIGURE_URL = 'https://solune.invalid/reconfigure'

interface SoluneNativeBridge {
  connect?: (url: string) => void
  openSetup?: () => void
  getLastUrl?: () => string
  clearLastUrl?: () => void
  openExternal?: (url: string) => boolean
  saveFile?: (filename: string, mime: string, base64: string) => boolean
}

interface SoluneShellBridge {
  platform?: string
  version?: string
  openSetup?: () => void
}

interface CapacitorBridge {
  isNativePlatform?: () => boolean
  getServerUrl?: () => string
  nativePromise?: (plugin: string, method: string, options?: Record<string, unknown>) => Promise<unknown>
}

declare global {
  interface Window {
    SoluneNative?: SoluneNativeBridge
    __SOLUNE_SHELL__?: SoluneShellBridge
    Capacitor?: CapacitorBridge
  }
}

export type NativePlatform = 'android' | 'ios' | 'tauri' | 'web'

export function nativePlatform(): NativePlatform {
  if (typeof window === 'undefined') return 'web'
  if (window.SoluneNative) return 'android'
  if (window.__SOLUNE_SHELL__?.platform === 'tauri') return 'tauri'
  const userAgent = typeof navigator !== 'undefined' ? navigator.userAgent || '' : ''
  if (/SoluneMobile\/.*iOS/i.test(userAgent)) return 'ios'
  if (/SoluneMobile\/.*Android/i.test(userAgent)) return 'android'
  let capacitorNative = false
  try {
    capacitorNative = !!window.Capacitor?.isNativePlatform?.()
  } catch {
    capacitorNative = false
  }
  if (capacitorNative) {
    let serverUrl = ''
    try {
      serverUrl = String(window.Capacitor?.getServerUrl?.() || '')
    } catch {
      /* malformed bridge: treat as Android local shell */
    }
    return /^capacitor:/i.test(serverUrl) ? 'ios' : 'android'
  }
  return 'web'
}

export function isNativeShell(): boolean {
  return nativePlatform() !== 'web'
}

const MOBILE_CLIENT_UA = /SoluneMobile\/([0-9][0-9A-Za-z.+-]*)/i

/** Version reported by the native shell bridge or the Capacitor user-agent suffix. */
export function nativeClientVersion(): string {
  if (typeof window === 'undefined') return ''
  const shell = window.__SOLUNE_SHELL__
  if (shell?.platform === 'tauri' && typeof shell.version === 'string' && shell.version.trim()) {
    return shell.version.trim()
  }
  const userAgent = typeof navigator !== 'undefined' ? navigator.userAgent || '' : ''
  const match = userAgent.match(MOBILE_CLIENT_UA)
  return match ? match[1] : ''
}

/** Whether the app is running as an installed standalone PWA (or inside a native shell). */
export function isStandaloneDisplay(): boolean {
  if (typeof window === 'undefined') return false
  try {
    if (typeof window.matchMedia === 'function' && window.matchMedia('(display-mode: standalone)').matches) {
      return true
    }
  } catch {
    /* matchMedia may be unavailable in embedded webviews */
  }
  return Boolean((navigator as unknown as { standalone?: boolean }).standalone)
}

export interface NativeClientInfo {
  platform: NativePlatform
  platformLabel: string
  version: string
  standalone: boolean
  appVersion: string
}

/** Summarize the active client shell for the Settings page. */
export function nativeClientInfo(): NativeClientInfo {
  const platform = nativePlatform()
  const labels: Record<NativePlatform, string> = {
    android: 'Android 客户端',
    ios: 'iOS 客户端',
    tauri: '桌面客户端',
    web: '网页 / PWA',
  }
  return {
    platform,
    platformLabel: labels[platform],
    version: nativeClientVersion() || APP_VERSION,
    standalone: platform !== 'web' || isStandaloneDisplay(),
    appVersion: APP_VERSION,
  }
}

/** Return to the shell's bundled setup page. */
export function openServerSettings(): void {
  if (typeof window === 'undefined') return
  if (typeof window.SoluneNative?.openSetup === 'function') {
    try {
      window.SoluneNative.openSetup()
      return
    } catch {
      /* fall through to the platform-specific navigation fallback */
    }
  }
  const platform = nativePlatform()
  if (platform === 'tauri') {
    if (typeof window.__SOLUNE_SHELL__?.openSetup === 'function') {
      window.__SOLUNE_SHELL__.openSetup()
    } else {
      window.location.assign(TAURI_RECONFIGURE_URL)
    }
    return
  }
  if (platform === 'ios') {
    // iOS keeps the local setup bundle at the local Capacitor origin; getServerUrl() reports it.
    let base = 'capacitor://localhost'
    try {
      const current = String(window.Capacitor?.getServerUrl?.() || '').replace(/\/+$/, '')
      // Only trust the bundled local scheme; remote server configs may report their own URL.
      if (/^capacitor:\/\//i.test(current)) base = current
    } catch {
      /* keep the default local origin */
    }
    // Replace the current entry so returning to setup does not leave an old server in history.
    if (typeof window.Capacitor?.nativePromise === 'function') {
      try {
        void window.Capacitor.nativePromise('SoluneLink', 'openSetup', {}).catch(() => {
          window.location.replace(`${base}/index.html?setup=1`)
        })
        return
      } catch {
        /* fall back to local navigation */
      }
    }
    window.location.replace(`${base}/index.html?setup=1`)
    return
  }
  if (platform === 'android') {
    // Capacitor's bundled shell always lives on http://localhost; the active server may be remote.
    window.location.assign('http://localhost/index.html?setup=1')
    return
  }
  window.location.assign(withBase('/'))
}

function openViaWindow(url: string): void {
  if (typeof window.open === 'function') window.open(url, '_blank', 'noopener,noreferrer')
}

async function invokeNativePlugin(plugin: string, method: string, options: Record<string, unknown>): Promise<boolean> {
  if (typeof window.Capacitor?.nativePromise !== 'function') return false
  try {
    await window.Capacitor.nativePromise(plugin, method, options)
    return true
  } catch {
    return false
  }
}

/** Open an external URL in the system / in-app browser instead of the shell WebView. */
export async function openExternal(rawUrl: string): Promise<void> {
  const target = String(rawUrl || '').trim()
  if (!/^(https?:|mailto:|tel:)/i.test(target)) return
  if (typeof window.SoluneNative?.openExternal === 'function') {
    try {
      if (window.SoluneNative.openExternal(target) !== false) return
    } catch {
      /* fall through to the platform fallbacks */
    }
  }
  if (nativePlatform() === 'ios') {
    // Browser (SFSafariViewController) only accepts http(s); mailto:/tel: use the system opener.
    if (/^https?:/i.test(target) && (await invokeNativePlugin('Browser', 'open', { url: target }))) return
    if (await invokeNativePlugin('SoluneLink', 'openExternal', { url: target })) return
  }
  openViaWindow(target)
}

function sameOriginUrl(raw: string): URL | null {
  try {
    const url = new URL(raw, window.location.href)
    if ((url.protocol === 'http:' || url.protocol === 'https:') && url.origin === window.location.origin) return url
  } catch {
    /* ignore malformed URLs */
  }
  return null
}

function isExternalUrl(raw: string): URL | null {
  try {
    const url = new URL(raw, window.location.href)
    if (url.protocol === 'http:' || url.protocol === 'https:') {
      return url.origin === window.location.origin ? null : url
    }
    if (url.protocol === 'mailto:' || url.protocol === 'tel:') return url
  } catch {
    /* ignore malformed URLs */
  }
  return null
}

function anchorFromEvent(event: Event): HTMLAnchorElement | null {
  const path = typeof event.composedPath === 'function' ? event.composedPath() : []
  for (const node of path) {
    if (typeof HTMLAnchorElement !== 'undefined' && node instanceof HTMLAnchorElement) return node
  }
  const target = event.target as Element | null
  const anchor = target?.closest?.('a[href]')
  return typeof HTMLAnchorElement !== 'undefined' && anchor instanceof HTMLAnchorElement ? anchor : null
}

/** Route external links and new-tab same-origin links inside the iOS shell. */
// True once the document click listener has been installed.
let linkHandlingInstalled = false

export function installNativeLinkHandling(): void {
  if (typeof document === 'undefined' || linkHandlingInstalled) return
  linkHandlingInstalled = true
  document.addEventListener('click', (event) => {
    if (nativePlatform() !== 'ios') return
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return
    }
    const anchor = anchorFromEvent(event)
    if (!anchor || anchor.hasAttribute('download')) return
    // WKWebView would otherwise hand same-origin target="_blank" links to Safari. Keep them in-app.
    if (anchor.target && anchor.target.toLowerCase() !== '_self') {
      const internal = sameOriginUrl(anchor.href)
      if (internal) {
        event.preventDefault()
        window.location.assign(internal.href)
        return
      }
    }
    const external = isExternalUrl(anchor.href)
    if (!external) return
    event.preventDefault()
    void openExternal(external.href)
  })
}

export function sanitizeFilename(raw: string, fallback = 'solune-download'): string {
  const cleaned = String(raw || '')
    // eslint-disable-next-line no-control-regex
    .replace(/[\u0000-\u001f\u007f/\\:*?"<>|]/g, '')
    .trim()
    .replace(/^[. ]+/, '')
    .replace(/[. ]+$/g, '')
  let safe = cleaned.slice(0, 120)
  // Do not leave an unpaired UTF-16 high surrogate from slicing an emoji at the limit.
  const lastCode = safe.charCodeAt(safe.length - 1)
  if (safe && lastCode >= 0xd800 && lastCode <= 0xdbff) safe = safe.slice(0, -1)
  // Truncation may expose a new trailing dot/space that was previously inside the name.
  safe = safe.replace(/[. ]+$/g, '')
  if (!safe) safe = fallback
  // Windows rejects reserved device names even when they carry an extension (e.g. CON.jpg).
  if (/^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(safe)) {
    safe = `_${safe}`.slice(0, 120).replace(/[. ]+$/g, '')
  }
  return safe || fallback
}

function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    if (typeof FileReader === 'undefined') {
      reject(new Error('FileReader unavailable'))
      return
    }
    const reader = new FileReader()
    reader.onload = () => {
      const result = String(reader.result || '')
      const comma = result.indexOf(',')
      resolve(comma >= 0 ? result.slice(comma + 1) : result)
    }
    reader.onerror = () => reject(reader.error || new Error('Unable to read file'))
    reader.readAsDataURL(blob)
  })
}

export type SaveBlobResult = 'native' | 'download' | 'cancelled'

/**
 * Save a blob on desktop/mobile. Capacitor shells use native file pickers; browsers and the
 * Tauri shell use a standard blob download handled by the WebView download manager.
 */
export async function saveBlob(filename: string, mime: string, blob: Blob): Promise<SaveBlobResult> {
  const safeName = sanitizeFilename(filename)
  const type = mime || blob.type || 'application/octet-stream'
  if (typeof window.SoluneNative?.saveFile === 'function') {
    try {
      const base64 = await blobToBase64(blob)
      if (window.SoluneNative.saveFile(safeName, type, base64) !== false) return 'native'
    } catch {
      /* fall through to the browser download path */
    }
  }
  if (nativePlatform() === 'ios' && typeof window.Capacitor?.nativePromise === 'function') {
    try {
      const base64 = await blobToBase64(blob)
      const result = await window.Capacitor.nativePromise('SoluneFile', 'save', {
        filename: safeName,
        mime: type,
        base64,
      })
      if (result && typeof result === 'object' && (result as { saved?: unknown }).saved === false) return 'cancelled'
      return 'native'
    } catch {
      /* fall through to the browser download path */
    }
  }
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = safeName
  anchor.style.display = 'none'
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  // Let the browser start and finish the download before revoking the object URL.
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
  return 'download'
}
