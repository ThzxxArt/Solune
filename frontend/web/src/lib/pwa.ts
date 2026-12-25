/** PWA service-worker update notifications (desktop installs and mobile browsers). */

export interface ServiceWorkerLike {
  state?: string
  addEventListener?: (type: string, listener: () => void) => void
  removeEventListener?: (type: string, listener: () => void) => void
}

export interface ServiceWorkerRegistrationLike {
  installing?: ServiceWorkerLike | null
  addEventListener?: (type: string, listener: () => void) => void
  removeEventListener?: (type: string, listener: () => void) => void
}

/**
 * Notify once when a newly installed worker takes over an already-controlled page.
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

  const checkInstalling = () => {
    const installing = registration.installing
    if (!installing) return
    if (workerListeners.some((entry) => entry.worker === installing)) return
    const listener = () => {
      if (disposed || notified || !hadController) return
      if (installing.state === 'installed') {
        notified = true
        onUpdate()
      }
    }
    workerListeners.push({ worker: installing, listener })
    installing.addEventListener?.('statechange', listener)
    listener()
  }

  const onUpdateFound = () => checkInstalling()
  registration.addEventListener('updatefound', onUpdateFound)
  checkInstalling()

  return () => {
    disposed = true
    registration.removeEventListener?.('updatefound', onUpdateFound)
    for (const entry of workerListeners) entry.worker.removeEventListener?.('statechange', entry.listener)
    workerListeners.length = 0
  }
}
