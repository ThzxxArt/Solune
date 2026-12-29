import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  applyTvPreference,
  dispatchMediaKey,
  findNextFocusable,
  focusableElements,
  initTvMode,
  installTvNavigation,
  isTvMode,
  setTvMode,
  type TvDirection,
} from '@/lib/tv'

let windowKeydownHandlers: Array<EventListenerOrEventListenerObject> = []
let cleanups: Array<() => void> = []

function fakeTarget() {
  const listeners = new Map<string, Set<EventListenerOrEventListenerObject>>()
  const addEventListener = vi.fn((type: string, listener: EventListenerOrEventListenerObject) => {
    if (!listeners.has(type)) listeners.set(type, new Set())
    listeners.get(type)!.add(listener)
  })
  const removeEventListener = vi.fn((type: string, listener: EventListenerOrEventListenerObject) => {
    listeners.get(type)?.delete(listener)
  })
  return {
    target: { addEventListener, removeEventListener } as unknown as Window,
    addEventListener,
    removeEventListener,
    listeners,
  }
}

function setRect(el: Element, left: number, top: number, width: number, height: number) {
  Object.defineProperty(el, 'getBoundingClientRect', {
    configurable: true,
    value: () => ({
      left,
      top,
      width,
      height,
      right: left + width,
      bottom: top + height,
      x: left,
      y: top,
      toJSON: () => ({}),
    }),
  })
}

function makeButton(parent: HTMLElement, label: string) {
  const button = document.createElement('button')
  button.type = 'button'
  button.textContent = label
  parent.appendChild(button)
  return button
}

function makeKey(key: string, init: KeyboardEventInit = {}) {
  return new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...init })
}

beforeEach(() => {
  localStorage.clear()
  delete document.documentElement.dataset.tv
  document.body.innerHTML = ''
  window.history.replaceState({}, '', '/')
  windowKeydownHandlers = []
  cleanups = []
  const originalAdd = window.addEventListener.bind(window)
  vi.spyOn(window, 'addEventListener').mockImplementation((type: string, listener: any, options?: any) => {
    if (type === 'keydown') windowKeydownHandlers.push(listener)
    return originalAdd(type, listener, options)
  })
})

afterEach(() => {
  for (const handler of windowKeydownHandlers) {
    window.removeEventListener('keydown', handler as EventListener)
  }
  // Reset the module-level listener singleton without touching the real window.
  const reset = installTvNavigation(fakeTarget().target)
  reset()
  for (const cleanup of cleanups.reverse()) cleanup()
  cleanups = []
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
  delete document.documentElement.dataset.tv
  localStorage.clear()
  window.history.replaceState({}, '', '/')
})

describe('tv mode persistence', () => {
  it('reads localStorage and dataset flags and falls back when storage throws', () => {
    expect(isTvMode()).toBe(false)
    localStorage.setItem('solune.tv', '1')
    expect(isTvMode()).toBe(true)
    localStorage.removeItem('solune.tv')
    document.documentElement.dataset.tv = 'on'
    expect(isTvMode()).toBe(true)

    const getSpy = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied')
    })
    expect(isTvMode()).toBe(true)
    delete document.documentElement.dataset.tv
    expect(isTvMode()).toBe(false)
    getSpy.mockRestore()
  })

  it('sets and clears tv mode flags, installs navigation and tolerates storage errors', () => {
    setTvMode(true)
    expect(localStorage.getItem('solune.tv')).toBe('1')
    expect(document.documentElement.dataset.tv).toBe('on')
    expect(windowKeydownHandlers.length).toBeGreaterThanOrEqual(1)
    expect(window.addEventListener).toHaveBeenCalledWith('keydown', expect.any(Function))

    setTvMode(false)
    expect(localStorage.getItem('solune.tv')).toBeNull()
    expect(document.documentElement.dataset.tv).toBeUndefined()

    const setSpy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('quota')
    })
    const removeSpy = vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => {
      throw new Error('denied')
    })
    expect(() => setTvMode(true)).not.toThrow()
    expect(document.documentElement.dataset.tv).toBe('on')
    expect(() => setTvMode(false)).not.toThrow()
    expect(document.documentElement.dataset.tv).toBeUndefined()
    setSpy.mockRestore()
    removeSpy.mockRestore()
  })

  it('initializes from the ?tv query parameter, then localStorage, and handles failures', () => {
    window.history.replaceState({}, '', '/?tv=1')
    expect(initTvMode()).toBe(true)
    expect(localStorage.getItem('solune.tv')).toBe('1')
    expect(document.documentElement.dataset.tv).toBe('on')

    window.history.replaceState({}, '', '/?tv=true')
    expect(initTvMode()).toBe(true)

    window.history.replaceState({}, '', '/?tv=0')
    expect(initTvMode()).toBe(false)
    expect(localStorage.getItem('solune.tv')).toBeNull()
    expect(document.documentElement.dataset.tv).toBeUndefined()

    localStorage.setItem('solune.tv', '1')
    window.history.replaceState({}, '', '/?tv=false')
    expect(initTvMode()).toBe(false)
    expect(localStorage.getItem('solune.tv')).toBeNull()

    // Any other query value falls back to the stored preference.
    localStorage.setItem('solune.tv', '1')
    window.history.replaceState({}, '', '/?tv=maybe')
    expect(initTvMode()).toBe(true)

    window.history.replaceState({}, '', '/')
    expect(initTvMode()).toBe(true)

    localStorage.removeItem('solune.tv')
    window.history.replaceState({}, '', '/')
    expect(initTvMode()).toBe(false)

    // URLSearchParams failure falls back to disabled.
    localStorage.setItem('solune.tv', '1')
    vi.stubGlobal(
      'URLSearchParams',
      class {
        constructor() {
          throw new Error('bad url')
        }
      },
    )
    expect(initTvMode()).toBe(false)
    expect(localStorage.getItem('solune.tv')).toBeNull()
    expect(document.documentElement.dataset.tv).toBeUndefined()
  })
})

describe('focusable elements and spatial navigation', () => {
  it('returns visible focusable elements in document order and filters disabled/hidden nodes', () => {
    const root = document.createElement('div')
    root.innerHTML = `
      <a id="link" href="/x">link</a>
      <a id="nohref">no href</a>
      <button id="btn">button</button>
      <button id="disabled-btn" disabled>disabled</button>
      <input id="input" />
      <input id="disabled-input" disabled />
      <select id="select"></select>
      <select id="disabled-select" disabled></select>
      <textarea id="textarea"></textarea>
      <div id="tab" tabindex="0"></div>
      <div id="tab-neg" tabindex="-1"></div>
      <div id="tab-hidden" tabindex="0" aria-hidden="true"></div>
      <div id="tab-disabled" tabindex="0" disabled></div>
      <button id="btn-hidden">hidden</button>
      <button id="btn-none" style="display: none">none</button>
      <button id="btn-vis" style="visibility: hidden">vis</button>
      <button id="btn-ghost" style="opacity: 0">ghost</button>
      <button id="btn-inert" style="pointer-events: none">inert</button>
    `
    document.body.appendChild(root)
    const ids = focusableElements(root).map((el) => el.id)
    expect(ids).toEqual(['link', 'btn', 'input', 'select', 'textarea', 'tab', 'btn-hidden'])
    // Returned elements are HTMLElement instances.
    expect(focusableElements(root).every((el) => el instanceof HTMLElement)).toBe(true)
  })

  it('picks the nearest element in each direction and handles empty/root states', () => {
    const root = document.createElement('div')
    document.body.appendChild(root)
    const current = makeButton(root, 'current')
    const right = makeButton(root, 'right')
    const diagonal = makeButton(root, 'diagonal')
    const left = makeButton(root, 'left')
    const down = makeButton(root, 'down')
    const up = makeButton(root, 'up')
    setRect(current, 100, 100, 20, 20) // center (110, 110)
    setRect(right, 200, 100, 20, 20) // dx 100, dy 0
    setRect(diagonal, 200, 300, 20, 20) // dx 100, dy 200
    setRect(left, 0, 100, 20, 20) // dx -100
    setRect(down, 100, 200, 20, 20) // dy 100
    setRect(up, 100, 0, 20, 20) // dy -100

    expect(findNextFocusable(current, 'right', root)).toBe(right)
    expect(findNextFocusable(current, 'left', root)).toBe(left)
    expect(findNextFocusable(current, 'down', root)).toBe(down)
    expect(findNextFocusable(current, 'up', root)).toBe(up)

    // Current element itself is excluded and no-candidate roots return null.
    expect(findNextFocusable(current, 'right', document.createElement('div'))).toBeNull()
    const onlyCurrent = document.createElement('div')
    document.body.appendChild(onlyCurrent)
    const lone = makeButton(onlyCurrent, 'lone')
    setRect(lone, 0, 0, 10, 10)
    expect(findNextFocusable(lone, 'right', onlyCurrent)).toBeNull()

    // Without a current focusable, the first candidate is chosen.
    expect(findNextFocusable(null, 'right', root)).toBe(current)
    expect(findNextFocusable(document.body, 'left', root)).toBe(current)
    expect(findNextFocusable(document.documentElement, 'down', root)).toBe(current)
  })

  it('requires strictly forward geometry and penalizes perpendicular distance', () => {
    const root = document.createElement('div')
    document.body.appendChild(root)
    const current = makeButton(root, 'current')
    const edgeRight = makeButton(root, 'edge-right')
    const near = makeButton(root, 'near')
    const farSide = makeButton(root, 'far-side')
    setRect(current, 100, 100, 20, 20) // center (110,110)
    // center exactly 1px to the right → rejected by `dx <= 1`
    setRect(edgeRight, 110, 100, 2, 20) // center x = 111, dx = 1
    // same primary distance but less vertical offset should win
    setRect(near, 210, 110, 20, 20) // center (220,120): dx 110, dy 10
    setRect(farSide, 210, 190, 20, 20) // center (220,200): dx 110, dy 90
    expect(findNextFocusable(current, 'right', root)).toBe(near)

    // No-right candidate case: all others are left/at same x.
    const leftOnlyRoot = document.createElement('div')
    document.body.appendChild(leftOnlyRoot)
    const cur2 = makeButton(leftOnlyRoot, 'cur')
    const sameX = makeButton(leftOnlyRoot, 'same')
    const left2 = makeButton(leftOnlyRoot, 'left')
    setRect(cur2, 100, 100, 20, 20)
    setRect(sameX, 100, 200, 20, 20)
    setRect(left2, 0, 100, 20, 20)
    expect(findNextFocusable(cur2, 'right', leftOnlyRoot)).toBeNull()
    expect(findNextFocusable(cur2, 'left', leftOnlyRoot)).toBe(left2)
    expect(findNextFocusable(cur2, 'down', leftOnlyRoot)).toBe(sameX)
    expect(findNextFocusable(cur2, 'up', leftOnlyRoot)).toBeNull()

    // Directions that are all excluded by boundary checks return null.
    const dirs: TvDirection[] = ['right', 'up']
    for (const direction of dirs) {
      expect(findNextFocusable(cur2, direction, leftOnlyRoot)).toBeNull()
    }
    expect(findNextFocusable(cur2, 'down', leftOnlyRoot)).toBe(sameX)
  })
})

describe('installTvNavigation', () => {
  it('handles arrow keys, Enter, typing targets, modifiers and cleanup', () => {
    const root = document.createElement('div')
    document.body.appendChild(root)
    const first = makeButton(root, 'first')
    const second = makeButton(root, 'second')
    setRect(first, 0, 0, 40, 20)
    setRect(second, 100, 0, 40, 20)
    localStorage.setItem('solune.tv', '1')
    document.documentElement.dataset.tv = 'on'

    const { target, addEventListener, removeEventListener } = fakeTarget()
    const cleanup = installTvNavigation(target)
    cleanups.push(cleanup)
    expect(addEventListener).toHaveBeenCalledWith('keydown', expect.any(Function))
    const handler = addEventListener.mock.calls[0][1] as (event: KeyboardEvent) => void

    // Arrow navigation moves focus and prevents default.
    first.focus()
    expect(document.activeElement).toBe(first)
    const right = makeKey('ArrowRight')
    handler(right)
    expect(right.defaultPrevented).toBe(true)
    expect(document.activeElement).toBe(second)

    // No candidate in direction → no preventDefault/no focus change.
    const rightAgain = makeKey('ArrowRight')
    handler(rightAgain)
    expect(rightAgain.defaultPrevented).toBe(false)
    expect(document.activeElement).toBe(second)

    // Left moves back.
    const left = makeKey('ArrowLeft')
    handler(left)
    expect(left.defaultPrevented).toBe(true)
    expect(document.activeElement).toBe(first)

    // Modifier combos are ignored.
    for (const modifier of ['altKey', 'ctrlKey', 'metaKey'] as const) {
      const event = makeKey('ArrowRight', { [modifier]: true })
      handler(event)
      expect(event.defaultPrevented).toBe(false)
      expect(document.activeElement).toBe(first)
    }

    // Typing targets are ignored even for arrow keys.
    const input = document.createElement('input')
    const textarea = document.createElement('textarea')
    const select = document.createElement('select')
    const editable = document.createElement('div')
    Object.defineProperty(editable, 'isContentEditable', { configurable: true, value: true })
    root.append(input, textarea, select, editable)
    for (const targetEl of [input, textarea, select, editable]) {
      const event = makeKey('ArrowRight')
      Object.defineProperty(event, 'target', { configurable: true, value: targetEl })
      handler(event)
      expect(event.defaultPrevented).toBe(false)
      expect(document.activeElement).toBe(first)
    }
    // Non-HTMLElement event targets are not treated as typing targets.
    Object.defineProperty(document.body, 'getBoundingClientRect', {
      configurable: true,
      value: () => ({ left: 0, top: 0, width: 380, height: 800 }),
    })
    const docEvent = makeKey('ArrowRight')
    Object.defineProperty(docEvent, 'target', { configurable: true, value: document })
    handler(docEvent)
    expect(docEvent.defaultPrevented).toBe(true)
    expect(document.activeElement).toBe(second)

    // Enter from body focuses the first focusable.
    ;(document.activeElement as HTMLElement)?.blur()
    const enter = makeKey('Enter')
    handler(enter)
    expect(enter.defaultPrevented).toBe(true)
    expect(document.activeElement).toBe(first)

    // Enter with an active element (not body) is ignored.
    const enterFocused = makeKey('Enter')
    handler(enterFocused)
    expect(enterFocused.defaultPrevented).toBe(false)
    expect(document.activeElement).toBe(first)

    // Unrelated key and disabled TV mode are ignored.
    const other = makeKey('x')
    handler(other)
    expect(other.defaultPrevented).toBe(false)

    document.documentElement.dataset.tv = ''
    localStorage.removeItem('solune.tv')
    const disabledArrow = makeKey('ArrowRight')
    handler(disabledArrow)
    expect(disabledArrow.defaultPrevented).toBe(false)

    // Enter with no focusable candidates does nothing.
    localStorage.setItem('solune.tv', '1')
    root.innerHTML = ''
    document.body.innerHTML = ''
    const noFocusables = makeKey('Enter')
    handler(noFocusables)
    expect(noFocusables.defaultPrevented).toBe(false)

    cleanup()
    expect(removeEventListener).toHaveBeenCalledWith('keydown', handler)
  })

  it('scopes arrow navigation inside an open dialog instead of moving focus behind it', () => {
    const background = makeButton(document.body, '后台按钮')
    setRect(background, 200, 0, 40, 20)
    const dialog = document.createElement('div')
    dialog.setAttribute('role', 'dialog')
    const first = makeButton(dialog, '弹窗一')
    const second = makeButton(dialog, '弹窗二')
    document.body.appendChild(dialog)
    setRect(first, 0, 0, 40, 20)
    setRect(second, 100, 0, 40, 20)
    localStorage.setItem('solune.tv', '1')
    document.documentElement.dataset.tv = 'on'

    const { target, addEventListener } = fakeTarget()
    const cleanup = installTvNavigation(target)
    cleanups.push(cleanup)
    const handler = addEventListener.mock.calls[0][1] as (event: KeyboardEvent) => void
    first.focus()
    const event = makeKey('ArrowRight')
    handler(event)
    expect(event.defaultPrevented).toBe(true)
    expect(document.activeElement).toBe(second)
    // At the dialog edge there is no focusable target to the right; the background button must
    // not be activated.
    const blocked = makeKey('ArrowRight')
    handler(blocked)
    expect(document.activeElement).toBe(second)
  })

  it('handles TV remote back and media keys', () => {
    localStorage.setItem('solune.tv', '1')
    document.documentElement.dataset.tv = 'on'
    const events: string[] = []
    const listener = (event: Event) => events.push((event as CustomEvent).detail)
    window.addEventListener('solune:media-key', listener)
    const { target, addEventListener } = fakeTarget()
    const cleanup = installTvNavigation(target)
    cleanups.push(cleanup)
    const handler = addEventListener.mock.calls[0][1] as (event: KeyboardEvent) => void
    const fire = (key: string) => {
      const event = makeKey(key)
      handler(event)
      return event
    }
    expect(fire('MediaPlayPause').defaultPrevented).toBe(true)
    expect(fire('MediaPlay').defaultPrevented).toBe(true)
    expect(fire('MediaPause').defaultPrevented).toBe(true)
    expect(fire('MediaTrackNext').defaultPrevented).toBe(true)
    expect(fire('MediaTrackPrevious').defaultPrevented).toBe(true)
    expect(events).toEqual(['playpause', 'playpause', 'stop', 'next', 'prev'])
    // An open dialog keeps Escape/back for the dialog itself.
    const dialog = document.createElement('div')
    dialog.setAttribute('role', 'dialog')
    document.body.appendChild(dialog)
    const dialogBack = fire('Escape')
    expect(dialogBack.defaultPrevented).toBe(false)
    dialog.remove()
    // Back keys navigate history when no dialog is open.
    const back = vi.spyOn(window.history, 'back').mockImplementation(() => {})
    Object.defineProperty(window.history, 'length', { configurable: true, value: 3 })
    expect(fire('GoBack').defaultPrevented).toBe(true)
    expect(back).toHaveBeenCalledTimes(1)
    Object.defineProperty(window.history, 'length', { configurable: true, value: 1 })
    expect(fire('BrowserBack').defaultPrevented).toBe(false)
    expect(back).toHaveBeenCalledTimes(1)
    window.removeEventListener('solune:media-key', listener)
  })

  it('dispatches media key custom events', () => {
    const listener = vi.fn()
    window.addEventListener('solune:media-key', listener)
    dispatchMediaKey('next')
    expect(listener).toHaveBeenCalledTimes(1)
    expect((listener.mock.calls[0][0] as CustomEvent).detail).toBe('next')
    window.removeEventListener('solune:media-key', listener)
  })

  it('applies account TV preferences on fresh devices while respecting explicit local or ?tv choices', () => {
    window.history.replaceState({}, '', '/')
    localStorage.clear()
    delete document.documentElement.dataset.tv
    applyTvPreference(true)
    expect(document.documentElement.dataset.tv).toBe('on')
    expect(isTvMode()).toBe(true)
    // Non-boolean values are ignored.
    setTvMode(false)
    applyTvPreference('yes')
    expect(isTvMode()).toBe(false)
    // Explicit local choice wins.
    localStorage.setItem('solune.tv', '1')
    applyTvPreference(false)
    expect(isTvMode()).toBe(true)
    localStorage.removeItem('solune.tv')
    setTvMode(false)
    // A previously synced account value follows later account changes.
    setTvMode(true)
    applyTvPreference(false)
    expect(isTvMode()).toBe(false)
    applyTvPreference(true)
    expect(isTvMode()).toBe(true)
    setTvMode(false)
    // Explicit query parameter wins.
    window.history.replaceState({}, '', '/?tv=0')
    applyTvPreference(true)
    expect(isTvMode()).toBe(false)
    window.history.replaceState({}, '', '/')
    setTvMode(false)
  })

  it('replaces the previous listener idempotently and keeps cleanup isolated', () => {
    const first = fakeTarget()
    const second = fakeTarget()
    const cleanupFirst = installTvNavigation(first.target)
    const firstHandler = first.addEventListener.mock.calls[0][1]
    const cleanupSecond = installTvNavigation(second.target)
    expect(first.removeEventListener).toHaveBeenCalledWith('keydown', firstHandler)
    const secondHandler = second.addEventListener.mock.calls[0][1]
    expect(secondHandler).not.toBe(firstHandler)

    // Cleaning the stale first listener must not clear the active second one.
    cleanupFirst()
    expect(second.removeEventListener).not.toHaveBeenCalledWith('keydown', secondHandler)
    cleanupSecond()
    expect(second.removeEventListener).toHaveBeenCalledWith('keydown', secondHandler)
  })
})
