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
