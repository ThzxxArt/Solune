import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  TAURI_RECONFIGURE_URL,
  installNativeLinkHandling,
  isNativeShell,
  isStandaloneDisplay,
  nativeClientInfo,
  nativeClientVersion,
  nativePlatform,
  openExternal,
  openServerSettings,
  sanitizeFilename,
  saveBlob,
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

function setShell(value: any) {
  if (value === undefined) delete (window as any).__SOLUNE_SHELL__
  else (window as any).__SOLUNE_SHELL__ = value
}

afterEach(() => {
  setUserAgent(originalUserAgent)
  setCapacitor(undefined)
  setSoluneNative(undefined)
  setShell(undefined)
  document.body.innerHTML = ''
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('native shell bridge', () => {
  it('detects Android/iOS Capacitor and Tauri markers', () => {
    setUserAgent('Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36')
    expect(nativePlatform()).toBe('web')
    expect(isNativeShell()).toBe(false)

    setUserAgent('Mozilla/5.0 (Linux; Android 14) SoluneMobile/0.1.25 Android')
    expect(nativePlatform()).toBe('android')
    expect(isNativeShell()).toBe(true)

    setUserAgent('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) SoluneMobile/0.1.25 iOS')
    expect(nativePlatform()).toBe('ios')
    expect(isNativeShell()).toBe(true)

    setUserAgent(originalUserAgent)
    setShell({ platform: 'tauri', version: '0.1.25' })
    expect(nativePlatform()).toBe('tauri')
    expect(isNativeShell()).toBe(true)
  })

  it('reports client platform, shell version, standalone mode and address info', () => {
    setUserAgent(originalUserAgent)
    vi.spyOn(window, 'matchMedia').mockReturnValue({ matches: false } as any)
    expect(nativeClientVersion()).toBe('')
    expect(isStandaloneDisplay()).toBe(false)
    expect(nativeClientInfo()).toMatchObject({
      platform: 'web',
      version: '0.1.25',
      standalone: false,
    })

    setUserAgent('Mozilla/5.0 SoluneMobile/0.1.25 Android')
    expect(nativeClientVersion()).toBe('0.1.25')
    expect(nativeClientInfo()).toMatchObject({ platform: 'android', platformLabel: 'Android 客户端', version: '0.1.25', standalone: true })

    setUserAgent('Mozilla/5.0 SoluneMobile/0.1.25 iOS')
    expect(nativeClientInfo()).toMatchObject({ platform: 'ios', platformLabel: 'iOS 客户端', version: '0.1.25' })

    setUserAgent(originalUserAgent)
    setShell({ platform: 'tauri', version: ' 0.1.25 ' })
    expect(nativeClientVersion()).toBe('0.1.25')
    expect(nativeClientInfo()).toMatchObject({ platform: 'tauri', platformLabel: '桌面客户端', version: '0.1.25' })
    setShell(undefined)

    vi.spyOn(window, 'matchMedia').mockReturnValue({ matches: true } as any)
    expect(isStandaloneDisplay()).toBe(true)
    vi.spyOn(window, 'matchMedia').mockReturnValue({ matches: false } as any)
    Object.defineProperty(navigator, 'standalone', { configurable: true, value: true })
    try {
      expect(isStandaloneDisplay()).toBe(true)
    } finally {
      delete (navigator as any).standalone
    }
  })

  it('falls back to Capacitor platform info when UA markers are absent', () => {
    setCapacitor({ isNativePlatform: () => false })
    expect(nativePlatform()).toBe('web')
    setCapacitor({ isNativePlatform: () => true, getServerUrl: () => 'capacitor://localhost' })
    expect(nativePlatform()).toBe('ios')
    setCapacitor({ isNativePlatform: () => true, getServerUrl: () => 'http://192.168.1.5:8000' })
    expect(nativePlatform()).toBe('android')
    setCapacitor({
      isNativePlatform: () => true,
      getServerUrl: () => {
        throw new Error('malformed bridge')
      },
    })
    expect(nativePlatform()).toBe('android')
    setCapacitor({ isNativePlatform: () => true })
    expect(nativePlatform()).toBe('android')
  })

  it('uses the Android native bridge for server settings and falls back to local origin on iOS', () => {
    const openSetup = vi.fn()
    setSoluneNative({ openSetup })
    openServerSettings()
    expect(openSetup).toHaveBeenCalledTimes(1)

    // Android bridge without openSetup still navigates to the Capacitor local shell.
    setSoluneNative({})
    const androidAssign = vi.fn()
    vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, assign: androidAssign } as any)
    openServerSettings()
    expect(androidAssign).toHaveBeenCalledWith('http://localhost/index.html?setup=1')

    setSoluneNative(undefined)
    setUserAgent('Mozilla/5.0 SoluneMobile/0.1.25 iOS')
    setCapacitor({ isNativePlatform: () => true, getServerUrl: () => 'capacitor://localhost/' })
    const replace = vi.fn()
    vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, replace } as any)
    openServerSettings()
    expect(replace).toHaveBeenCalledWith('capacitor://localhost/index.html?setup=1')

    // A misbehaving bridge reporting a remote URL must not leave the bundled local shell.
    setCapacitor({ isNativePlatform: () => true, getServerUrl: () => 'https://media.example.com' })
    const replaceRemote = vi.fn()
    vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, replace: replaceRemote } as any)
    openServerSettings()
    expect(replaceRemote).toHaveBeenCalledWith('capacitor://localhost/index.html?setup=1')

    // Tauri shell calls the bridge injected by the Rust initialization script.
    setUserAgent(originalUserAgent)
    setCapacitor(undefined)
    const tauriOpen = vi.fn()
    setShell({ platform: 'tauri', version: '0.1.25', openSetup: tauriOpen })
    openServerSettings()
    expect(tauriOpen).toHaveBeenCalledTimes(1)

    setShell({ platform: 'tauri' })
    const tauriFallback = vi.fn()
    vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, assign: tauriFallback } as any)
    openServerSettings()
    expect(tauriFallback).toHaveBeenCalledWith(TAURI_RECONFIGURE_URL)

    setShell(undefined)
    const fallbackAssign = vi.fn()
    vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, assign: fallbackAssign } as any)
    openServerSettings()
    expect(fallbackAssign).toHaveBeenCalledWith('/')
  })

  it('uses the native setup plugin on iOS when available and falls back on rejection', () => {
    setUserAgent('Mozilla/5.0 SoluneMobile/0.1.25 iOS')
    const nativePromise = vi.fn().mockResolvedValue({ ok: true })
    setCapacitor({ isNativePlatform: () => true, getServerUrl: () => 'capacitor://localhost/', nativePromise })
    const replace = vi.fn()
    vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, replace } as any)
    openServerSettings()
    expect(nativePromise).toHaveBeenCalledWith('SoluneLink', 'openSetup', {})
    expect(replace).not.toHaveBeenCalled()

    nativePromise.mockRejectedValueOnce(new Error('nope'))
    openServerSettings()
    return Promise.resolve()
      .then(() => Promise.resolve())
      .then(() => {
        expect(replace).toHaveBeenCalledWith('capacitor://localhost/index.html?setup=1')
      })
  })

  it('opens external URLs through native shells and falls back to window.open', async () => {
    const nativePromise = vi.fn().mockResolvedValue(undefined)
    setUserAgent('Mozilla/5.0 SoluneMobile/0.1.25 iOS')
    setCapacitor({ isNativePlatform: () => true, nativePromise })
    await openExternal('https://example.com/docs')
    expect(nativePromise).toHaveBeenCalledWith('Browser', 'open', { url: 'https://example.com/docs' })
    // mailto/tel never reach SFSafariViewController; iOS uses the system URL opener.
    await openExternal('mailto:admin@example.com')
    expect(nativePromise).toHaveBeenCalledWith('SoluneLink', 'openExternal', { url: 'mailto:admin@example.com' })
    await openExternal('tel:+8613800138000')
    expect(nativePromise).toHaveBeenCalledWith('SoluneLink', 'openExternal', { url: 'tel:+8613800138000' })
    const callCount = nativePromise.mock.calls.length
    await openExternal('javascript:alert(1)')
    expect(nativePromise).toHaveBeenCalledTimes(callCount)

    // If the in-app browser plugin is unavailable, http(s) falls back to the system opener.
    nativePromise.mockReset()
    nativePromise.mockImplementation(async (plugin: string, method: string) => {
      if (plugin === 'Browser') throw new Error('no browser plugin')
      return undefined
    })
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    await openExternal('https://example.com/system')
    expect(nativePromise).toHaveBeenCalledWith('Browser', 'open', { url: 'https://example.com/system' })
    expect(nativePromise).toHaveBeenCalledWith('SoluneLink', 'openExternal', { url: 'https://example.com/system' })
    expect(open).not.toHaveBeenCalled()

    // When both native plugins fail, window.open is the last resort.
    nativePromise.mockRejectedValue(new Error('no plugin'))
    await openExternal('https://example.com/fallback')
    expect(open).toHaveBeenCalledWith('https://example.com/fallback', '_blank', 'noopener,noreferrer')

    // Android uses the native ACTION_VIEW bridge when available.
    setCapacitor(undefined)
    setUserAgent(originalUserAgent)
    const androidOpen = vi.fn(() => true)
    const androidOpenWindow = vi.spyOn(window, 'open').mockReturnValue(null)
    setSoluneNative({ openExternal: androidOpen })
    await openExternal('https://example.com/android')
    expect(androidOpen).toHaveBeenCalledWith('https://example.com/android')
    expect(androidOpenWindow).not.toHaveBeenCalled()
    setSoluneNative({})

    // Other shells rely on the platform's own external-link handling.
    setUserAgent('Mozilla/5.0 SoluneMobile/0.1.25 Android')
    await openExternal('https://example.com/android-fallback')
    expect(androidOpenWindow).toHaveBeenCalledWith('https://example.com/android-fallback', '_blank', 'noopener,noreferrer')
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

  it('intercepts external and same-origin new-tab links on iOS while keeping downloads untouched', () => {
    const nativePromise = vi.fn().mockResolvedValue(undefined)
    const assign = vi.fn()
    vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, assign } as any)
    setUserAgent('Mozilla/5.0 SoluneMobile/0.1.25 iOS')
    setCapacitor({ isNativePlatform: () => true, nativePromise })
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined)
    document.body.innerHTML = `
      <a id="external" href="https://example.com/x">external</a>
      <a id="internal" href="/item/1">internal</a>
      <a id="blank-same" href="/admin/users" target="_blank">admin</a>
      <a id="download" href="https://example.com/file.zip" download>download</a>
      <span id="plain">plain</span>
      <a id="mail" href="mailto:admin@example.com">mail</a>
      <a id="phone" href="tel:+8613800138000">phone</a>
      <a id="js" href="javascript:alert(1)">js</a>
    `
    installNativeLinkHandling()

    expect(clickElement('external')).toBe(true)
    expect(nativePromise).toHaveBeenCalledWith('Browser', 'open', { url: 'https://example.com/x' })

    expect(clickElement('internal')).toBe(false)
    expect(clickElement('blank-same')).toBe(true)
    expect(assign).toHaveBeenCalledWith(expect.stringContaining('/admin/users'))
    expect(clickElement('download')).toBe(false)

    document.getElementById('plain')!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    expect(clickElement('mail')).toBe(true)
    expect(nativePromise).toHaveBeenCalledWith('SoluneLink', 'openExternal', { url: 'mailto:admin@example.com' })
    expect(clickElement('phone')).toBe(true)
    expect(nativePromise).toHaveBeenCalledWith('SoluneLink', 'openExternal', { url: 'tel:+8613800138000' })
    expect(clickElement('js')).toBe(false)

    // Modified clicks are left to the browser.
    expect(clickElement('external', { ctrlKey: true })).toBe(false)
  })

  it('does not intercept links in a plain web browser', () => {
    document.body.innerHTML = '<a id="external" href="https://example.com/x">external</a>'
    installNativeLinkHandling()
    const guard = (event: Event) => event.preventDefault()
    document.addEventListener('click', guard, { once: true })
    const event = new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 })
    document.getElementById('external')!.dispatchEvent(event)
    document.removeEventListener('click', guard)
    expect(event.defaultPrevented).toBe(true)
  })

  it('sanitizes download filenames for all platforms', () => {
    expect(sanitizeFilename('solune-poster.jpg')).toBe('solune-poster.jpg')
    expect(sanitizeFilename('../etc/passwd')).toBe('etcpasswd')
    expect(sanitizeFilename('a/b\\c.json')).toBe('abc.json')
    expect(sanitizeFilename('...')).toBe('solune-download')
    expect(sanitizeFilename('x'.repeat(200))).toHaveLength(120)
    expect(sanitizeFilename('CON.jpg')).toBe('_CON.jpg')
    expect(sanitizeFilename('nul')).toBe('_nul')
    expect(sanitizeFilename('com1.txt')).toBe('_com1.txt')
    expect(sanitizeFilename('console.jpg')).toBe('console.jpg')
    // Truncation must not reintroduce a trailing dot/space or split an emoji surrogate pair.
    const truncatedDot = sanitizeFilename('a'.repeat(119) + '.jpg')
    expect(truncatedDot.endsWith('.')).toBe(false)
    expect(truncatedDot).toBe('a'.repeat(119))
    const truncatedEmoji = sanitizeFilename('a'.repeat(119) + '😀')
    expect(truncatedEmoji).toHaveLength(119)
    const lastCode = truncatedEmoji.charCodeAt(truncatedEmoji.length - 1)
    expect(lastCode >= 0xd800 && lastCode <= 0xdbff).toBe(false)
    expect(sanitizeFilename('CON.')).toBe('_CON')
  })

  it('saves blobs through Android/iOS bridges and falls back to a browser download', async () => {
    const payload = new Blob(['{"ok":true}'], { type: 'application/json' })
    const androidSave = vi.fn(() => true)
    setSoluneNative({ saveFile: androidSave })
    await expect(saveBlob('../export.json', 'application/json', payload)).resolves.toBe('native')
    expect(androidSave).toHaveBeenCalledTimes(1)
    const [name, mime, base64] = androidSave.mock.calls[0] as unknown as [string, string, string]
    expect(name).toBe('export.json')
    expect(mime).toBe('application/json')
    expect(atob(base64)).toBe('{"ok":true}')
    setSoluneNative(undefined)

    setUserAgent('Mozilla/5.0 SoluneMobile/0.1.25 iOS')
    const nativePromise = vi.fn().mockResolvedValue(undefined)
    setCapacitor({ isNativePlatform: () => true, nativePromise, getServerUrl: () => 'capacitor://localhost' })
    await expect(saveBlob('poster.jpg', 'image/jpeg', new Blob(['hi'], { type: 'image/jpeg' }))).resolves.toBe('native')
    expect(nativePromise).toHaveBeenCalledWith('SoluneFile', 'save', {
      filename: 'poster.jpg',
      mime: 'image/jpeg',
      base64: 'aGk=',
    })

    // Cancelling the iOS export picker is reported distinctly and must not trigger a second download.
    nativePromise.mockResolvedValueOnce({ saved: false })
    const createCancel = vi.spyOn(URL, 'createObjectURL')
    await expect(saveBlob('poster.jpg', 'image/jpeg', new Blob(['hi']))).resolves.toBe('cancelled')
    expect(createCancel).not.toHaveBeenCalled()
    setCapacitor(undefined)

    setUserAgent(originalUserAgent)
    vi.useFakeTimers()
    const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:saved')
    const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined)
    await expect(saveBlob('report.json', 'application/json', payload)).resolves.toBe('download')
    expect(create).toHaveBeenCalledTimes(1)
    expect(click).toHaveBeenCalledTimes(1)
    expect(document.querySelector('a[download]')).toBeNull()
    vi.advanceTimersByTime(60_000)
    expect(revoke).toHaveBeenCalledWith('blob:saved')
  })
})
