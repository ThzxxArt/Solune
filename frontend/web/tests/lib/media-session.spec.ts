import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  installMediaActions,
  setMediaMetadata,
  setMediaPlaybackState,
  setMediaPosition,
} from '@/lib/media-session'

class FakeMediaMetadata {
  title = ''
  artist = ''
  album = ''
  artwork: unknown[] = []
  constructor(init: Record<string, unknown> = {}) {
    this.title = String(init.title || '')
    this.artist = String(init.artist || '')
    this.album = String(init.album || '')
    this.artwork = Array.isArray(init.artwork) ? init.artwork : []
  }
}

function installFakeSession(options: { failPosition?: boolean; failAction?: string; rejectMetadata?: boolean } = {}) {
  const handlers = new Map<string, ((details?: any) => void) | null>()
  const session: any = {
    metadata: null,
    playbackState: 'none',
    setPositionState: vi.fn((state?: any) => {
      if (options.failPosition) throw new Error('unsupported')
      session.lastPosition = state
    }),
    setActionHandler: vi.fn((action: string, handler: any) => {
      if (options.failAction === action) throw new Error('unsupported')
      handlers.set(action, handler)
    }),
    lastPosition: undefined,
    handlers,
  }
  Object.defineProperty(navigator, 'mediaSession', { configurable: true, value: session })
  return session
}

afterEach(() => {
  delete (navigator as any).mediaSession
  delete (globalThis as any).MediaMetadata
  vi.restoreAllMocks()
})

describe('media session wrapper', () => {
  it('is a safe no-op when the browser has no Media Session API', () => {
    expect(() => setMediaMetadata({ title: 'x' })).not.toThrow()
    expect(() => setMediaPlaybackState('playing')).not.toThrow()
    expect(() => setMediaPosition({ duration: 10, position: 2 })).not.toThrow()
    const dispose = installMediaActions({ play: () => undefined })
    expect(() => dispose()).not.toThrow()
  })

  it('sets metadata, artwork, playback state and position state', () => {
    const session = installFakeSession()
    ;(globalThis as any).MediaMetadata = FakeMediaMetadata

    setMediaMetadata({
      title: '夜航',
      artist: '林间',
      album: '夜航专辑',
      artwork: '/api/v1/items/a/poster',
    })
    expect(session.metadata).toBeInstanceOf(FakeMediaMetadata)
    expect(session.metadata).toMatchObject({ title: '夜航', artist: '林间', album: '夜航专辑' })
    expect(session.metadata.artwork[0].src).toContain('/api/v1/items/a/poster')

    setMediaMetadata({
      title: 'Track',
      artwork: [{ src: 'https://cdn.example.com/a.jpg', sizes: '512x512', type: 'image/jpeg' }, { src: ' ' }],
    })
    expect(session.metadata.artwork).toEqual([
      { src: 'https://cdn.example.com/a.jpg', sizes: '512x512', type: 'image/jpeg' },
    ])

    // Unsupported / malformed artwork input is ignored rather than throwing.
    setMediaMetadata({ title: 'Empty', artwork: [{ src: '' }] })
    expect(session.metadata.artwork).toEqual([])
    setMediaMetadata(null)
    expect(session.metadata.title).toBe('')

    setMediaPlaybackState('playing')
    expect(session.playbackState).toBe('playing')
    setMediaPlaybackState('paused')
    expect(session.playbackState).toBe('paused')

    setMediaPosition({ duration: 120, position: 30, rate: 1.25 })
    expect(session.lastPosition).toEqual({ duration: 120, position: 30, playbackRate: 1.25 })
    // Clamps out-of-range values and falls back to rate 1.
    setMediaPosition({ duration: 100, position: 150, rate: -2 })
    expect(session.lastPosition).toEqual({ duration: 100, position: 100, playbackRate: 1 })
    setMediaPosition({ duration: 0, position: 5 })
    expect(session.lastPosition.position).toBe(100)
    setMediaPosition(null)
    expect(session.lastPosition).toBeUndefined()
  })

  it('handles metadata constructor failures and missing MediaMetadata gracefully', () => {
    const session = installFakeSession()
    ;(globalThis as any).MediaMetadata = class {
      constructor() {
        throw new Error('bad artwork')
      }
    }
    expect(() => setMediaMetadata({ title: 'x' })).not.toThrow()
    delete (globalThis as any).MediaMetadata
    expect(() => setMediaMetadata({ title: 'x' })).not.toThrow()
    expect(session.metadata).toBeNull()
  })

  it('registers action handlers, forwards details and cleans up', () => {
    const session = installFakeSession({ failAction: 'stop' })
    const play = vi.fn()
    const pause = vi.fn()
    const seekto = vi.fn()
    const seekbackward = vi.fn()
    const seekforward = vi.fn()
    const nexttrack = vi.fn()
    const previoustrack = vi.fn()
    const stop = vi.fn()
    const dispose = installMediaActions({
      play,
      pause,
      stop,
      nexttrack,
      previoustrack,
      seekto,
      seekbackward,
      seekforward,
    })
    const actions = [...session.handlers.keys()].sort()
    expect(actions).toEqual(['nexttrack', 'pause', 'play', 'previoustrack', 'seekbackward', 'seekforward', 'seekto'])
    // Unsupported stop action is skipped without aborting the rest.
    expect(actions).not.toContain('stop')

    session.handlers.get('play')!({})
    session.handlers.get('pause')!({})
    session.handlers.get('seekto')!({ seekTime: 42 })
    session.handlers.get('seekbackward')!({ seekOffset: 5 })
    session.handlers.get('seekforward')!({})
    session.handlers.get('nexttrack')!({})
    session.handlers.get('previoustrack')!({})
    expect(play).toHaveBeenCalledTimes(1)
    expect(pause).toHaveBeenCalledTimes(1)
    expect(seekto).toHaveBeenCalledWith({ seekTime: 42 })
    expect(seekbackward).toHaveBeenCalledWith({ seekOffset: 5 })
    expect(seekforward).toHaveBeenCalledWith({})
    expect(nexttrack).toHaveBeenCalledTimes(1)
    expect(previoustrack).toHaveBeenCalledTimes(1)
    expect(stop).not.toHaveBeenCalled()

    dispose()
    for (const action of actions) expect(session.handlers.get(action)).toBeNull()
  })

  it('restores the previous owner handlers when a newer player detaches', () => {
    const session = installFakeSession()
    const firstPlay = vi.fn()
    const secondPlay = vi.fn()
    const disposeFirst = installMediaActions({ play: firstPlay })
    const disposeSecond = installMediaActions({ play: secondPlay })

    session.handlers.get('play')!({})
    expect(secondPlay).toHaveBeenCalledTimes(1)
    expect(firstPlay).not.toHaveBeenCalled()

    disposeSecond()
    expect(session.handlers.get('play')).not.toBeNull()
    session.handlers.get('play')!({})
    expect(firstPlay).toHaveBeenCalledTimes(1)

    disposeFirst()
    expect(session.handlers.get('play')).toBeNull()
  })

  it('disposing an older owner while a newer player is active keeps the newer handlers', () => {
    const session = installFakeSession()
    const firstPlay = vi.fn()
    const secondPlay = vi.fn()
    const disposeFirst = installMediaActions({ play: firstPlay })
    const disposeSecond = installMediaActions({ play: secondPlay })

    disposeFirst()
    expect(session.handlers.get('play')).not.toBeNull()
    session.handlers.get('play')!({})
    expect(secondPlay).toHaveBeenCalledTimes(1)
    expect(firstPlay).not.toHaveBeenCalled()

    disposeSecond()
    expect(session.handlers.get('play')).toBeNull()
  })

  it('ignores handler errors, non-function entries and unavailable action APIs', () => {
    const session = installFakeSession()
    const dispose = installMediaActions({
      play: () => {
        throw new Error('boom')
      },
      pause: undefined,
    })
    expect(() => session.handlers.get('play')!({})).not.toThrow()
    dispose()
    dispose() // idempotent cleanup

    delete (navigator as any).mediaSession
    ;(navigator as any).mediaSession = { metadata: null }
    expect(() => setMediaPosition({ duration: 10, position: 1 })).not.toThrow()
    expect(() => installMediaActions({ play: () => undefined })()).not.toThrow()
    expect(() => setMediaPlaybackState('playing')).not.toThrow()
  })

  it('ignores position/state API exceptions', () => {
    const session = installFakeSession({ failPosition: true })
    expect(() => setMediaPosition({ duration: 10, position: 1 })).not.toThrow()
    session.setPositionState = undefined
    expect(() => setMediaPosition({ duration: 10, position: 1 })).not.toThrow()
    session.setPositionState = vi.fn()
    session.playbackState = 'none'
    Object.defineProperty(session, 'playbackState', {
      get: () => 'none',
      set: () => {
        throw new Error('readonly')
      },
    })
    expect(() => setMediaPlaybackState('playing')).not.toThrow()
  })
})
