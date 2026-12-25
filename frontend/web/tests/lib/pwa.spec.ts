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
