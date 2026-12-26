/** PWA service-worker update notifications (desktop installs and mobile browsers). */

export interface ServiceWorkerLike {
  state?: string
  addEventListener?: (type: string, listener: () => void) => void
  removeEventListener?: (type: string, listener: () => void) => void
}

export interface ServiceWorkerRegistrationLike {
  installing?: ServiceWorkerLike | null
  waiting?: ServiceWorkerLike | null
  addEventListener?: (type: string, listener: () => void) => void
  removeEventListener?: (type: string, listener: () => void) => void
}

/**
 * Notify once when a newly installed worker is ready for an already-controlled page.
 * Covers workers already in `waiting` at attach time as well as updates discovered later.
 * Returns a cleanup function that detaches every listener.
 */
export function watchServiceWorkerUpdates(
  registration: ServiceWorkerRegistrationLike | null | undefined,
  hadController: boolean,
  onUpdate: () => void,
): () => void {
  if (!registration || typeof registration.addEventListener !== 'function') return () => undefined
  let notified = false
  let disposed = false
  const workerListeners: Array<{ worker: ServiceWorkerLike; listener: () => void }> = []

  const notify = () => {
    if (disposed || notified || !hadController) return
    notified = true
    onUpdate()
  }

  const watchWorker = (worker: ServiceWorkerLike | null | undefined) => {
    if (!worker || workerListeners.some((entry) => entry.worker === worker)) return
    const listener = () => {
      if (disposed || notified || !hadController) return
      if (worker.state === 'installed') notify()
    }
    workerListeners.push({ worker, listener })
    worker.addEventListener?.('statechange', listener)
    listener()
  }

  const checkWorkers = () => {
    watchWorker(registration.installing)
    watchWorker(registration.waiting)
  }

  const onUpdateFound = () => checkWorkers()
  registration.addEventListener('updatefound', onUpdateFound)
  checkWorkers()

  return () => {
    disposed = true
    registration.removeEventListener?.('updatefound', onUpdateFound)
    for (const entry of workerListeners) entry.worker.removeEventListener?.('statechange', entry.listener)
    workerListeners.length = 0
  }
}
