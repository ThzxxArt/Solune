/** TV / remote-control focus mode: spatial keyboard navigation and large-focus styling. */

export type TvDirection = 'up' | 'down' | 'left' | 'right'

const STORAGE_KEY = 'solune.tv'
const SYNCED_KEY = 'solune.tv.synced'
const SELECTOR =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

let listenerInstalled = false
let activeListener: ((event: KeyboardEvent) => void) | null = null
let activeWindow: Window | null = null

export function isTvMode(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEY) === '1' || document.documentElement.dataset.tv === 'on'
  } catch {
    return document.documentElement.dataset.tv === 'on'
  }
}

function applyTvState(enabled: boolean): void {
  if (typeof document !== 'undefined') {
    if (enabled) document.documentElement.dataset.tv = 'on'
    else delete document.documentElement.dataset.tv
  }
  if (enabled) installTvNavigation()
}

export function setTvMode(enabled: boolean): void {
  applyTvState(enabled)
  try {
    if (enabled) localStorage.setItem(STORAGE_KEY, '1')
    else localStorage.removeItem(STORAGE_KEY)
    localStorage.setItem(SYNCED_KEY, enabled ? '1' : '0')
  } catch {
    /* ignore */
  }
}

export function initTvMode(): boolean {
  let enabled = false
  try {
    const params = new URLSearchParams(window.location.search)
    const query = params.get('tv')
    if (query === '1' || query === 'true') enabled = true
    else if (query === '0' || query === 'false') enabled = false
    else enabled = localStorage.getItem(STORAGE_KEY) === '1'
  } catch {
    enabled = false
  }
  applyTvState(enabled)
  try {
    if (enabled) localStorage.setItem(STORAGE_KEY, '1')
    else localStorage.removeItem(STORAGE_KEY)
  } catch {
    /* ignore */
  }
  return enabled
}

/** Apply the account-level TV-mode preference. Explicit local choices or ?tv= win; previously synced values follow the account. */
export function applyTvPreference(value?: unknown): void {
  if (typeof value !== 'boolean') return
  let storedRaw: string | null
  let syncedRaw: string | null
  try {
    const query = new URLSearchParams(window.location.search).get('tv')
    if (query === '1' || query === 'true' || query === '0' || query === 'false') return
    storedRaw = localStorage.getItem(STORAGE_KEY)
    syncedRaw = localStorage.getItem(SYNCED_KEY)
  } catch {
    return
  }
  const storedBool = storedRaw === '1'
  const desiredRaw = value ? '1' : '0'
  if (storedRaw === null && syncedRaw === null) {
    setTvMode(value)
    return
  }
  if (storedRaw !== null && syncedRaw === null) return
  if (syncedRaw !== null && (syncedRaw === '1') !== storedBool) return
  if (storedBool === value) {
    try {
      localStorage.setItem(SYNCED_KEY, desiredRaw)
    } catch {
      /* ignore */
    }
    return
  }
  setTvMode(value)
}

export function focusableElements(root: Document | HTMLElement = document): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(SELECTOR)).filter((element) => {
    if (element.hasAttribute('disabled') || element.getAttribute('aria-hidden') === 'true') return false
    const style = typeof window !== 'undefined' && window.getComputedStyle ? window.getComputedStyle(element) : null
    if (
      style &&
      (style.display === 'none' ||
        style.visibility === 'hidden' ||
        style.opacity === '0' ||
        style.pointerEvents === 'none')
    ) {
      return false
    }
    return true
  })
}

function center(element: HTMLElement): { x: number; y: number; width: number; height: number } {
  const rect = element.getBoundingClientRect()
  return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2, width: rect.width, height: rect.height }
}

/** Pick the nearest focusable element in ``direction`` from ``current`` using geometry. */
export function findNextFocusable(
  current: HTMLElement | null,
  direction: TvDirection,
  root: Document | HTMLElement = document,
): HTMLElement | null {
  const candidates = focusableElements(root).filter((element) => element !== current)
  if (!candidates.length) return null
  if (!current || current === document.body || current === document.documentElement) {
    return candidates[0]
  }
  const from = center(current)
  let best: HTMLElement | null = null
  let bestScore = Number.POSITIVE_INFINITY
  for (const candidate of candidates) {
    const to = center(candidate)
    const dx = to.x - from.x
    const dy = to.y - from.y
    let primary = 0
    let secondary = 0
    if (direction === 'right') {
      if (dx <= 1) continue
      primary = dx
      secondary = Math.abs(dy)
    } else if (direction === 'left') {
      if (dx >= -1) continue
      primary = -dx
      secondary = Math.abs(dy)
    } else if (direction === 'down') {
      if (dy <= 1) continue
      primary = dy
      secondary = Math.abs(dx)
    } else {
      if (dy >= -1) continue
      primary = -dy
      secondary = Math.abs(dx)
    }
    const score = primary + secondary * 1.8
    if (score < bestScore) {
      bestScore = score
      best = candidate
    }
  }
  return best
}

function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  const tag = target.tagName.toLowerCase()
  return tag === 'input' || tag === 'textarea' || tag === 'select' || target.isContentEditable
}

/** Standard TV / remote media keys dispatched as ``solune:media-key`` CustomEvents. */
export function dispatchMediaKey(action: 'playpause' | 'next' | 'prev' | 'stop'): void {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('solune:media-key', { detail: action }))
  }
}

/** Install the global arrow-key spatial navigation handler (idempotent). */
export function installTvNavigation(targetWindow: Window = window): () => void {
  if (listenerInstalled && activeListener) {
    ;(activeWindow || targetWindow).removeEventListener('keydown', activeListener)
  }
  const handler = (event: KeyboardEvent) => {
    if (!isTvMode()) return
    if (event.altKey || event.ctrlKey || event.metaKey) return
    if (isTypingTarget(event.target)) return
    const map: Record<string, TvDirection> = {
      ArrowUp: 'up',
      ArrowDown: 'down',
      ArrowLeft: 'left',
      ArrowRight: 'right',
    }
    const dialog = document.querySelector<HTMLElement>('[role="dialog"]')
    const scope: Document | HTMLElement = dialog || document
    const direction = map[event.key]
    if (direction) {
      const current = document.activeElement instanceof HTMLElement ? document.activeElement : null
      const next = findNextFocusable(current, direction, scope)
      if (next) {
        event.preventDefault()
        next.focus()
      }
      return
    }
    if (event.key === 'Enter') {
      const current = document.activeElement
      if (!current || current === document.body) {
        const first = focusableElements(scope)[0]
        if (first) {
          event.preventDefault()
          first.focus()
        }
      }
      return
    }
    const lowered = event.key.toLowerCase()
    if (['goback', 'browserback', 'escape', 'back'].includes(lowered)) {
      // Let dialogs (lightbox / modals / onboarding) handle Escape themselves.
      if (document.querySelector('[role="dialog"]')) return
      if (window.history.length > 1) {
        event.preventDefault()
        window.history.back()
      }
      return
    }
    if (event.key === 'MediaPlayPause') {
      event.preventDefault()
      dispatchMediaKey('playpause')
    } else if (event.key === 'MediaPlay') {
      event.preventDefault()
      dispatchMediaKey('playpause')
    } else if (event.key === 'MediaPause' || event.key === 'MediaStop') {
      event.preventDefault()
      dispatchMediaKey('stop')
    } else if (event.key === 'MediaTrackNext') {
      event.preventDefault()
      dispatchMediaKey('next')
    } else if (event.key === 'MediaTrackPrevious') {
      event.preventDefault()
      dispatchMediaKey('prev')
    }
  }
  targetWindow.addEventListener('keydown', handler)
  listenerInstalled = true
  activeListener = handler
  activeWindow = targetWindow
  return () => {
    targetWindow.removeEventListener('keydown', handler)
    if (activeListener === handler) {
      listenerInstalled = false
      activeListener = null
      activeWindow = null
    }
  }
}
