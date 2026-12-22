// Shared browser-API polyfills for the jsdom test environment.
// NOTE: use plain functions (not vi.fn) so `restoreMocks: true` cannot wipe them.
import { afterEach } from 'vitest'
import { enableAutoUnmount } from '@vue/test-utils'

enableAutoUnmount(afterEach)

if (!window.matchMedia) {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => {},
      removeListener: () => {},
      addEventListener: () => {},
      removeEventListener: () => {},
      dispatchEvent: () => false,
    }),
  })
}

class ObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
  takeRecords() {
    return []
  }
}

if (!('ResizeObserver' in window)) {
  Object.defineProperty(window, 'ResizeObserver', { writable: true, value: ObserverStub })
}
if (!('IntersectionObserver' in window)) {
  Object.defineProperty(window, 'IntersectionObserver', { writable: true, value: ObserverStub })
}

Object.defineProperty(window, 'scrollTo', { writable: true, configurable: true, value: () => {} })
if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = () => {}
}
if (!URL.createObjectURL) {
  URL.createObjectURL = () => 'blob:mock-url'
}
if (!URL.revokeObjectURL) {
  URL.revokeObjectURL = () => {}
}

// jsdom does not implement media playback.
Object.defineProperty(HTMLMediaElement.prototype, 'play', {
  configurable: true,
  writable: true,
  value: () => Promise.resolve(),
})
Object.defineProperty(HTMLMediaElement.prototype, 'pause', {
  configurable: true,
  writable: true,
  value: () => {},
})
Object.defineProperty(HTMLMediaElement.prototype, 'load', {
  configurable: true,
  writable: true,
  value: () => {},
})

if (!navigator.clipboard) {
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: {
      writeText: async () => undefined,
      readText: async () => '',
    },
  })
}

// jsdom lacks these animation/fullscreen helpers used by the player & lightbox.
if (!Element.prototype.animate) {
  Element.prototype.animate = (() => ({
    cancel: () => {},
    finish: () => {},
    play: () => {},
    pause: () => {},
    onfinish: null,
    finished: Promise.resolve(),
    currentTime: 0,
  })) as unknown as Element['animate']
}
if (!('requestFullscreen' in Element.prototype)) {
  Object.defineProperty(Element.prototype, 'requestFullscreen', {
    configurable: true,
    writable: true,
    value: () => Promise.resolve(),
  })
}
if (!('exitFullscreen' in document)) {
  Object.defineProperty(document, 'exitFullscreen', {
    configurable: true,
    writable: true,
    value: () => Promise.resolve(),
  })
}
if (!('fullscreenElement' in document)) {
  Object.defineProperty(document, 'fullscreenElement', {
    configurable: true,
    get: () => null,
  })
}

// Silence jsdom "not implemented" navigation noise in tests.
if (!window.HTMLElement.prototype.scrollTo) {
  window.HTMLElement.prototype.scrollTo = () => {}
}
if (!window.HTMLElement.prototype.scrollBy) {
  window.HTMLElement.prototype.scrollBy = () => {}
}

// jsdom has no 2D canvas backend; provide a lightweight stub so canvas-based
// features (danmaku overlay) can run and be asserted in component/lib tests.
function makeCanvasContext(canvas: HTMLCanvasElement) {
  return {
    canvas,
    globalAlpha: 1,
    fillStyle: '#000000',
    strokeStyle: '#000000',
    font: '10px sans-serif',
    textBaseline: 'alphabetic',
    lineWidth: 1,
    lineCap: 'butt',
    lineJoin: 'miter',
    miterLimit: 10,
    shadowBlur: 0,
    shadowColor: 'rgba(0, 0, 0, 0)',
    shadowOffsetX: 0,
    shadowOffsetY: 0,
    textAlign: 'start',
    clearRect() {},
    fillRect() {},
    strokeRect() {},
    fillText() {},
    strokeText() {},
    measureText(text: string) {
      return { width: String(text).length * 10 }
    },
    save() {},
    restore() {},
    beginPath() {},
    closePath() {},
    moveTo() {},
    lineTo() {},
    rect() {},
    arc() {},
    fill() {},
    stroke() {},
    clip() {},
    translate() {},
    rotate() {},
    scale() {},
    setTransform() {},
    resetTransform() {},
    drawImage() {},
    createLinearGradient() {
      return { addColorStop() {} }
    },
    createRadialGradient() {
      return { addColorStop() {} }
    },
  }
}

const canvasContexts = new WeakMap<HTMLCanvasElement, ReturnType<typeof makeCanvasContext>>()
Object.defineProperty(HTMLCanvasElement.prototype, 'getContext', {
  configurable: true,
  writable: true,
  value: function getContext(this: HTMLCanvasElement, type: string) {
    if (type !== '2d') return null
    let ctx = canvasContexts.get(this)
    if (!ctx) {
      ctx = makeCanvasContext(this)
      canvasContexts.set(this, ctx)
    }
    return ctx
  },
})
