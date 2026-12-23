/** Small bridge layer for the official Tauri / Capacitor native shells. */
import { withBase } from './runtime'

interface SoluneNativeBridge {
  connect?: (url: string) => void
  openSetup?: () => void
  getLastUrl?: () => string
  clearLastUrl?: () => void
}

interface CapacitorBridge {
  isNativePlatform?: () => boolean
  getServerUrl?: () => string
  nativePromise?: (plugin: string, method: string, options?: Record<string, unknown>) => Promise<unknown>
}

declare global {
  interface Window {
    SoluneNative?: SoluneNativeBridge
    Capacitor?: CapacitorBridge
  }
}

export type NativePlatform = 'android' | 'ios' | 'web'

export function nativePlatform(): NativePlatform {
  if (typeof window === 'undefined') return 'web'
  if (window.SoluneNative) return 'android'
  const userAgent = typeof navigator !== 'undefined' ? navigator.userAgent || '' : ''
  if (/SoluneMobile\/.*iOS/i.test(userAgent)) return 'ios'
  if (/SoluneMobile\/.*Android/i.test(userAgent)) return 'android'
  if (window.Capacitor?.isNativePlatform?.()) {
    const serverUrl = window.Capacitor?.getServerUrl?.() || ''
    return serverUrl.startsWith('capacitor://') ? 'ios' : 'android'
  }
  return 'web'
}

export function isNativeShell(): boolean {
  return nativePlatform() !== 'web'
}

/** Return to the shell's bundled setup page. */
export function openServerSettings(): void {
  if (typeof window === 'undefined') return
  if (window.SoluneNative?.openSetup) {
    window.SoluneNative.openSetup()
    return
  }
  if (isNativeShell()) {
    // iOS keeps the local setup bundle at the local Capacitor origin; getServerUrl() reports it.
    const base = (window.Capacitor?.getServerUrl?.() || 'capacitor://localhost').replace(/\/+$/, '')
    window.location.assign(`${base || 'capacitor://localhost'}/index.html?setup=1`)
    return
  }
  window.location.assign(withBase('/'))
}

/** Open an external URL in the system / in-app browser instead of the shell WebView. */
export async function openExternal(rawUrl: string): Promise<void> {
  const target = String(rawUrl || '').trim()
  if (!/^(https?:|mailto:|tel:)/i.test(target)) return
  // iOS WKWebView uses a wildcard navigation allowlist so dynamic servers stay in-app; hand
  // external links to the native Browser plugin (SFSafariViewController).
  if (nativePlatform() === 'ios' && window.Capacitor?.nativePromise) {
    try {
      await window.Capacitor.nativePromise('Browser', 'open', { url: target })
      return
    } catch {
      /* fall through to window.open */
    }
  }
  if (typeof window.open === 'function') window.open(target, '_blank', 'noopener,noreferrer')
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

/** Route external links/mail links to the system browser on iOS, where navigation is allowed in-app. */
// True once the document click listener has been installed (iOS shells only).
let linkHandlingInstalled = false

export function installNativeLinkHandling(): void {
  if (typeof document === 'undefined' || linkHandlingInstalled || nativePlatform() !== 'ios') return
  linkHandlingInstalled = true
  document.addEventListener(
    'click',
    (event) => {
      if (nativePlatform() !== 'ios') return
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
        return
      }
      const target = event.target as Element | null
      const anchor = target?.closest?.('a[href]') as HTMLAnchorElement | null
      if (!anchor || anchor.hasAttribute('download')) return
      const external = isExternalUrl(anchor.href)
      if (!external) return
      event.preventDefault()
      void openExternal(external.href)
    },
    true,
  )
}
