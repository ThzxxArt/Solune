import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  installNativeLinkHandling,
  isNativeShell,
  nativePlatform,
  openExternal,
  openServerSettings,
} from '@/lib/native'

const originalUserAgent = navigator.userAgent

function setUserAgent(value: string) {
  Object.defineProperty(navigator, 'userAgent', { configurable: true, value })
}

function setCapacitor(value: any) {
  if (value === undefined) delete (window as any).Capacitor
  else (window as any).Capacitor = value
}

function setSoluneNative(value: any) {
  if (value === undefined) delete (window as any).SoluneNative
  else (window as any).SoluneNative = value
}

afterEach(() => {
  setUserAgent(originalUserAgent)
  setCapacitor(undefined)
  setSoluneNative(undefined)
  document.body.innerHTML = ''
  vi.restoreAllMocks()
})

describe('native shell bridge', () => {
  it('detects Android/iOS Capacitor and Tauri-like UA markers', () => {
    setUserAgent('Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36')
    expect(nativePlatform()).toBe('web')
    expect(isNativeShell()).toBe(false)

    setUserAgent('Mozilla/5.0 (Linux; Android 14) SoluneMobile/0.1.0 Android')
    expect(nativePlatform()).toBe('android')
    expect(isNativeShell()).toBe(true)

    setUserAgent('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) SoluneMobile/0.1.0 iOS')
    expect(nativePlatform()).toBe('ios')
    expect(isNativeShell()).toBe(true)
  })

  it('falls back to Capacitor platform info when UA markers are absent', () => {
    setCapacitor({ isNativePlatform: () => false })
    expect(nativePlatform()).toBe('web')
    setCapacitor({ isNativePlatform: () => true, getServerUrl: () => 'capacitor://localhost' })
    expect(nativePlatform()).toBe('ios')
    setCapacitor({ isNativePlatform: () => true, getServerUrl: () => 'http://192.168.1.5:8000' })
    expect(nativePlatform()).toBe('android')
  })

  it('uses the Android native bridge for server settings and falls back to local origin on iOS', () => {
    const openSetup = vi.fn()
    setSoluneNative({ openSetup })
    openServerSettings()
    expect(openSetup).toHaveBeenCalledTimes(1)

    setSoluneNative(undefined)
    setUserAgent('Mozilla/5.0 SoluneMobile/0.1.0 iOS')
    setCapacitor({ isNativePlatform: () => true, getServerUrl: () => 'capacitor://localhost/' })
    const assign = vi.fn()
    vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, assign } as any)
    openServerSettings()
    expect(assign).toHaveBeenCalledWith('capacitor://localhost/index.html?setup=1')

    setUserAgent(originalUserAgent)
    setCapacitor(undefined)
    const fallbackAssign = vi.fn()
    vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, assign: fallbackAssign } as any)
    openServerSettings()
    expect(fallbackAssign).toHaveBeenCalledWith('/')
  })

  it('opens external URLs through the iOS Browser plugin and falls back to window.open', async () => {
    const nativePromise = vi.fn().mockResolvedValue(undefined)
    setUserAgent('Mozilla/5.0 SoluneMobile/0.1.0 iOS')
    setCapacitor({ isNativePlatform: () => true, nativePromise })
    await openExternal('https://example.com/docs')
    expect(nativePromise).toHaveBeenCalledWith('Browser', 'open', { url: 'https://example.com/docs' })
    await openExternal('mailto:admin@example.com')
    expect(nativePromise).toHaveBeenCalledWith('Browser', 'open', { url: 'mailto:admin@example.com' })
    await openExternal('javascript:alert(1)')
    expect(nativePromise).toHaveBeenCalledTimes(2)

    nativePromise.mockRejectedValueOnce(new Error('no plugin'))
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    await openExternal('https://example.com/fallback')
    expect(open).toHaveBeenCalledWith('https://example.com/fallback', '_blank', 'noopener,noreferrer')

    // Android/Tauri native shells rely on the platform's own external-link handling.
    setCapacitor(undefined)
    setUserAgent('Mozilla/5.0 SoluneMobile/0.1.0 Android')
    await openExternal('https://example.com/android')
    expect(open).toHaveBeenCalledWith('https://example.com/android', '_blank', 'noopener,noreferrer')
  })

  function clickElement(id: string, init: MouseEventInit = {}) {
    // Capture whether our handler prevented the click before a bubble listener stops jsdom's
    // unimplemented navigation default action.
    let prevented = false
    const guard = (event: Event) => {
      prevented = event.defaultPrevented
      event.preventDefault()
    }
    document.addEventListener('click', guard, { once: true })
    document.getElementById(id)!.dispatchEvent(
      new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, ...init }),
    )
    document.removeEventListener('click', guard)
    return prevented
  }

  it('intercepts external links on iOS while leaving same-origin and downloaded links alone', () => {
    const nativePromise = vi.fn().mockResolvedValue(undefined)
    setUserAgent('Mozilla/5.0 SoluneMobile/0.1.0 iOS')
    setCapacitor({ isNativePlatform: () => true, nativePromise })
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined)
    document.body.innerHTML = `
      <a id="external" href="https://example.com/x">external</a>
      <a id="internal" href="/item/1">internal</a>
      <a id="download" href="https://example.com/file.zip" download>download</a>
      <span id="plain">plain</span>
      <a id="mail" href="mailto:admin@example.com">mail</a>
    `
    installNativeLinkHandling()

    expect(clickElement('external')).toBe(true)
    expect(nativePromise).toHaveBeenCalledWith('Browser', 'open', { url: 'https://example.com/x' })

    expect(clickElement('internal')).toBe(false)
    expect(clickElement('download')).toBe(false)

    document.getElementById('plain')!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    expect(clickElement('mail')).toBe(true)
    expect(nativePromise).toHaveBeenCalledWith('Browser', 'open', { url: 'mailto:admin@example.com' })

    // Modifier clicks and non-primary buttons are left to the browser.
    expect(clickElement('external', { ctrlKey: true })).toBe(false)
  })

  it('does not install iOS link interception in a plain web browser', () => {
    installNativeLinkHandling()
    document.body.innerHTML = '<a id="external" href="https://example.com/x">external</a>'
    const guard = (event: Event) => event.preventDefault()
    document.addEventListener('click', guard, { once: true })
    const event = new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 })
    document.getElementById('external')!.dispatchEvent(event)
    document.removeEventListener('click', guard)
    expect(event.defaultPrevented).toBe(true)
  })
})
