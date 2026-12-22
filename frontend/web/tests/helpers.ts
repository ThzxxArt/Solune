import { createPinia, setActivePinia, type Pinia } from 'pinia'
import { createMemoryHistory, createRouter, type Router } from 'vue-router'
import { vi } from 'vitest'
import { defineComponent } from 'vue'

/** Create and activate a fresh Pinia instance for a test. */
export function freshPinia(): Pinia {
  const pinia = createPinia()
  setActivePinia(pinia)
  return pinia
}

const Dummy = defineComponent({ name: 'DummyRoute', template: '<div class="route-dummy" />' })

/**
 * A real memory router with all named routes used by the app views/components.
 * Route components are lightweight dummies; views are mounted directly.
 */
export async function makeTestRouter(path = '/'): Promise<Router> {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', name: 'home', component: Dummy },
      { path: '/login', name: 'login', component: Dummy },
      { path: '/play/:itemId', name: 'play', component: Dummy },
      { path: '/browse/:libraryId', name: 'browse', component: Dummy },
      { path: '/item/:id', name: 'detail', component: Dummy },
      { path: '/search', name: 'search', component: Dummy },
      { path: '/music', name: 'music', component: Dummy },
      { path: '/photos', name: 'photos', component: Dummy },
      { path: '/shorts', name: 'shorts', component: Dummy },
      { path: '/collections', name: 'collections', component: Dummy },
      { path: '/collections/:id', name: 'collection', component: Dummy },
      { path: '/shared/collections/:token', name: 'shared-collection', component: Dummy },
      { path: '/settings', name: 'settings', component: Dummy },
      { path: '/me', name: 'me', component: Dummy },
      { path: '/:pathMatch(.*)*', name: 'notfound', component: Dummy },
    ],
  })
  await router.push(path)
  await router.isReady()
  return router
}

export interface MockResponseInit {
  status?: number
  ok?: boolean
  json?: any
  text?: string
  jsonError?: boolean
}

/** Build a lightweight Response-like object for mocked fetch calls. */
export function mockResponse({ status = 200, ok, json, text, jsonError = false }: MockResponseInit = {}) {
  const resolvedOk = ok ?? (status >= 200 && status < 300)
  return {
    status,
    ok: resolvedOk,
    json: vi.fn(async () => {
      if (jsonError) throw new Error('invalid json')
      return json
    }),
    text: vi.fn(async () => {
      if (text !== undefined) return text
      if (json !== undefined) return JSON.stringify(json)
      return ''
    }),
  }
}

/** Flush timers/promises/microtasks a few times. */
export async function flush() {
  await Promise.resolve()
  await Promise.resolve()
}

/** Create a minimal TouchEvent-like object that works in jsdom. */
export function touchEvent(type: string, touches: Array<{ clientX: number; clientY: number }>) {
  const event = new Event(type, { bubbles: true, cancelable: true })
  Object.defineProperty(event, 'touches', { value: touches, configurable: true })
  Object.defineProperty(event, 'changedTouches', { value: touches, configurable: true })
  return event
}
