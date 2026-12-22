/** TV / remote-control focus mode: spatial keyboard navigation and large-focus styling. */

export type TvDirection = 'up' | 'down' | 'left' | 'right'

const STORAGE_KEY = 'solune.tv'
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

export function setTvMode(enabled: boolean): void {
  try {
    if (enabled) localStorage.setItem(STORAGE_KEY, '1')
    else localStorage.removeItem(STORAGE_KEY)
  } catch {
    /* ignore */
  }
  if (typeof document !== 'undefined') {
    if (enabled) document.documentElement.dataset.tv = 'on'
    else delete document.documentElement.dataset.tv
  }
  if (enabled) installTvNavigation()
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
  setTvMode(enabled)
  return enabled
}

export function focusableElements(root: Document | HTMLElement = document): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(SELECTOR)).filter((element) => {
    if (element.hasAttribute('disabled') || element.getAttribute('aria-hidden') === 'true') return false
    const style = typeof window !== 'undefined' && window.getComputedStyle ? window.getComputedStyle(element) : null
    if (style && (style.display === 'none' || style.visibility === 'hidden')) return false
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
    const direction = map[event.key]
    if (direction) {
      const current = document.activeElement instanceof HTMLElement ? document.activeElement : null
      const next = findNextFocusable(current, direction)
      if (next) {
        event.preventDefault()
        next.focus()
      }
      return
    }
    if (event.key === 'Enter') {
      const current = document.activeElement
      if (!current || current === document.body) {
        const first = focusableElements()[0]
        if (first) {
          event.preventDefault()
          first.focus()
        }
      }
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
