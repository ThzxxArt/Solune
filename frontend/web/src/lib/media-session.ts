/** Thin, testable wrapper around the browser Media Session API (lock screen / hardware media keys). */

export interface MediaArtwork {
  src: string
  sizes?: string
  type?: string
}

export interface MediaMetadataInput {
  title?: string
  artist?: string
  album?: string
  artwork?: string | MediaArtwork[] | null
}

export interface MediaPositionState {
  duration: number
  position: number
  rate?: number
}

export interface MediaActionHandlers {
  play?: () => void
  pause?: () => void
  stop?: () => void
  nexttrack?: () => void
  previoustrack?: () => void
  seekto?: (details: { seekTime?: number | null; fastSeek?: boolean | null }) => void
  seekbackward?: (details: { seekOffset?: number | null }) => void
  seekforward?: (details: { seekOffset?: number | null }) => void
}

function mediaSession(): any | null {
  if (typeof navigator === 'undefined') return null
  const session = (navigator as any).mediaSession
  return session && typeof session === 'object' ? session : null
}

function resolveArtwork(input: MediaMetadataInput['artwork']): MediaArtwork[] {
  if (!input) return []
  const items = Array.isArray(input) ? input : [{ src: input }]
  const out: MediaArtwork[] = []
  for (const item of items) {
    if (!item || typeof item.src !== 'string' || !item.src.trim()) continue
    let src = item.src.trim()
    try {
      if (typeof window !== 'undefined') src = new URL(src, window.location.href).href
    } catch {
      /* keep the original URL when it cannot be resolved */
    }
    const entry: MediaArtwork = { src }
    if (item.sizes) entry.sizes = item.sizes
    if (item.type) entry.type = item.type
    out.push(entry)
  }
  return out
}

/** Update lock-screen / OS media metadata. Passing null clears it. */
export function setMediaMetadata(input: MediaMetadataInput | null): void {
  const session = mediaSession()
  if (!session) return
  const Metadata = (globalThis as any).MediaMetadata
  if (typeof Metadata !== 'function') return
  try {
    if (!input) {
      session.metadata = new Metadata({ title: '', artist: '', album: '', artwork: [] })
      return
    }
    session.metadata = new Metadata({
      title: input.title || '',
      artist: input.artist || '',
      album: input.album || '',
      artwork: resolveArtwork(input.artwork),
    })
  } catch {
    /* MediaMetadata may reject malformed artwork; metadata is best-effort */
  }
}

export function setMediaPlaybackState(state: 'none' | 'paused' | 'playing'): void {
  const session = mediaSession()
  if (!session) return
  try {
    session.playbackState = state
  } catch {
    /* ignore unsupported states */
  }
}

export function setMediaPosition(state: MediaPositionState | null): void {
  const session = mediaSession()
  if (!session || typeof session.setPositionState !== 'function') return
  try {
    if (!state) {
      session.setPositionState()
      return
    }
    const duration = Number(state.duration)
    if (!Number.isFinite(duration) || duration <= 0) return
    const position = Math.max(0, Math.min(Number(state.position) || 0, duration))
    const rate = Number(state.rate)
    session.setPositionState({
      duration,
      position,
      playbackRate: Number.isFinite(rate) && rate > 0 ? rate : 1,
    })
  } catch {
    /* position updates are best-effort */
  }
}

interface InstalledEntry {
  actions: Map<string, (details?: unknown) => void>
}

const handlerStacks = new WeakMap<object, InstalledEntry[]>()

/** Register OS media-key handlers; returns a cleanup function that restores the previous owner. */
export function installMediaActions(handlers: MediaActionHandlers): () => void {
  const session = mediaSession()
  if (!session || typeof session.setActionHandler !== 'function') return () => undefined
  const entry: InstalledEntry = { actions: new Map() }
  for (const action of Object.keys(handlers) as Array<keyof MediaActionHandlers>) {
    const handler = handlers[action]
    if (typeof handler !== 'function') continue
    const wrapped = (details?: unknown) => {
      try {
        ;(handler as (value: unknown) => void)(details ?? {})
      } catch {
        /* a rejected action must not break the player */
      }
    }
    try {
      session.setActionHandler(action, wrapped)
      entry.actions.set(action, wrapped)
    } catch {
      /* the browser may not support every action */
    }
  }
  if (!entry.actions.size) return () => undefined
  let stack = handlerStacks.get(session)
  if (!stack) {
    stack = []
    handlerStacks.set(session, stack)
  }
  stack.push(entry)
  let disposed = false
  return () => {
    if (disposed) return
    disposed = true
    const owners = new Map<string, InstalledEntry>()
    for (const action of entry.actions.keys()) {
      for (let i = stack!.length - 1; i >= 0; i -= 1) {
        if (stack![i].actions.has(action)) {
          owners.set(action, stack![i])
          break
        }
      }
    }
    const index = stack!.indexOf(entry)
    if (index >= 0) stack!.splice(index, 1)
    for (const action of entry.actions.keys()) {
      // A newer player now owns this action; disposing an older owner must not clear it.
      if (owners.get(action) !== entry) continue
      let restore: ((details?: unknown) => void) | null = null
      for (let i = stack!.length - 1; i >= 0; i -= 1) {
        const previous = stack![i].actions.get(action)
        if (previous) {
          restore = previous
          break
        }
      }
      try {
        session.setActionHandler(action, restore)
      } catch {
        /* ignore */
      }
    }
    if (!stack!.length) handlerStacks.delete(session)
  }
}
