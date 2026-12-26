import { describe, expect, it, vi } from 'vitest'
import { watchServiceWorkerUpdates } from '@/lib/pwa'

function fakeWorker(state = 'installing') {
  const listeners = new Map<string, Set<() => void>>()
  const worker: any = {
    state,
    addEventListener: vi.fn((type: string, listener: () => void) => {
      if (!listeners.has(type)) listeners.set(type, new Set())
      listeners.get(type)!.add(listener)
    }),
    removeEventListener: vi.fn((type: string, listener: () => void) => {
      listeners.get(type)?.delete(listener)
    }),
    setState(next: string) {
      worker.state = next
      for (const listener of [...(listeners.get('statechange') || [])]) listener()
    },
  }
  return worker
}

function fakeRegistration() {
  const listeners = new Map<string, Set<() => void>>()
  const registration: any = {
    installing: null,
    waiting: null,
    addEventListener: vi.fn((type: string, listener: () => void) => {
      if (!listeners.has(type)) listeners.set(type, new Set())
      listeners.get(type)!.add(listener)
    }),
    removeEventListener: vi.fn((type: string, listener: () => void) => {
      listeners.get(type)?.delete(listener)
    }),
    fireUpdateFound() {
      for (const listener of [...(listeners.get('updatefound') || [])]) listener()
    },
  }
  return registration
}

describe('PWA service worker updates', () => {
  it('notifies once when an installing worker becomes ready for an existing page', () => {
    const registration = fakeRegistration()
    const worker = fakeWorker()
    const onUpdate = vi.fn()
    const stop = watchServiceWorkerUpdates(registration, true, onUpdate)

    registration.installing = worker
    registration.fireUpdateFound()
    expect(onUpdate).not.toHaveBeenCalled()
    worker.setState('activated')
    expect(onUpdate).not.toHaveBeenCalled()
    worker.setState('installed')
    expect(onUpdate).toHaveBeenCalledTimes(1)
    worker.setState('installed')
    expect(onUpdate).toHaveBeenCalledTimes(1)
    stop()
    expect(registration.removeEventListener).toHaveBeenCalledWith('updatefound', expect.any(Function))
    expect(worker.removeEventListener).toHaveBeenCalledWith('statechange', expect.any(Function))
  })

  it('ignores first installs, already notified workers and missing registrations', () => {
    expect(typeof watchServiceWorkerUpdates(null, true, () => undefined)).toBe('function')
    expect(typeof watchServiceWorkerUpdates(undefined, false, () => undefined)).toBe('function')
    expect(typeof watchServiceWorkerUpdates({} as any, true, () => undefined)).toBe('function')

    const registration = fakeRegistration()
    const worker = fakeWorker()
    const onUpdate = vi.fn()
    watchServiceWorkerUpdates(registration, false, onUpdate)
    registration.installing = worker
    registration.fireUpdateFound()
    worker.setState('installed')
    expect(onUpdate).not.toHaveBeenCalled()

    const alreadyInstalled = fakeRegistration()
    const readyWorker = fakeWorker('installed')
    alreadyInstalled.installing = readyWorker
    const notifyReady = vi.fn()
    watchServiceWorkerUpdates(alreadyInstalled, true, notifyReady)
    expect(notifyReady).toHaveBeenCalledTimes(1)
    alreadyInstalled.installing = readyWorker
    alreadyInstalled.fireUpdateFound()
    expect(notifyReady).toHaveBeenCalledTimes(1)
  })

  it('notifies for a worker already waiting when the page attaches', () => {
    const registration = fakeRegistration()
    const waiting = fakeWorker('installed')
    registration.waiting = waiting
    const onUpdate = vi.fn()
    const stop = watchServiceWorkerUpdates(registration, true, onUpdate)
    expect(onUpdate).toHaveBeenCalledTimes(1)
    registration.installing = waiting
    registration.fireUpdateFound()
    expect(onUpdate).toHaveBeenCalledTimes(1)
    stop()
    expect(waiting.removeEventListener).toHaveBeenCalledWith('statechange', expect.any(Function))

    const firstInstall = fakeRegistration()
    firstInstall.waiting = fakeWorker('installed')
    const noUpdate = vi.fn()
    watchServiceWorkerUpdates(firstInstall, false, noUpdate)
    expect(noUpdate).not.toHaveBeenCalled()

    // A waiting worker whose listener is registered before it reaches the installed state.
    const becomingReady = fakeRegistration()
    const pending = fakeWorker('activating')
    becomingReady.waiting = pending
    const notifyLater = vi.fn()
    watchServiceWorkerUpdates(becomingReady, true, notifyLater)
    expect(notifyLater).not.toHaveBeenCalled()
    pending.setState('installed')
    expect(notifyLater).toHaveBeenCalledTimes(1)
  })

  it('does not notify after cleanup even if a pending state change arrives', () => {
    const registration = fakeRegistration()
    const worker = fakeWorker()
    const onUpdate = vi.fn()
    const stop = watchServiceWorkerUpdates(registration, true, onUpdate)
    registration.installing = worker
    registration.fireUpdateFound()
    stop()
    worker.setState('installed')
    expect(onUpdate).not.toHaveBeenCalled()
  })
})
