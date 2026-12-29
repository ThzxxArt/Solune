import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { usePlayerStore, type Track } from '@/stores/player'
import { useUiStore } from '@/stores/ui'
import { freshPinia } from '../helpers'

const hlsState = vi.hoisted(() => {
  class FakeHls {
    static supported = true
    static instances: FakeHls[] = []
    static Events = { ERROR: 'hlsError' }
    static isSupported() {
      return FakeHls.supported
    }
    options: any
    source = ''
    media: any = null
    destroyed = false
    handlers = new Map<string, Array<(...args: any[]) => void>>()
    constructor(options: any) {
      this.options = options
      FakeHls.instances.push(this)
    }
    on(event: string, callback: (...args: any[]) => void) {
      const rows = this.handlers.get(event) || []
      rows.push(callback)
      this.handlers.set(event, rows)
    }
    loadSource(url: string) {
      this.source = url
    }
    attachMedia(media: any) {
      this.media = media
      media.src = 'blob:hls-audio'
    }
    destroy() {
      this.destroyed = true
    }
    emit(event: string, ...args: any[]) {
      for (const callback of this.handlers.get(event) || []) callback(...args)
    }
  }
  return { FakeHls }
})

vi.mock('hls.js', () => ({ default: hlsState.FakeHls }))

vi.mock('@/lib/api', () => ({
  api: vi.fn(),
}))

const mockedApi = vi.mocked(api)

class MockAudio extends EventTarget {
  static instances: MockAudio[] = []
  preload = ''
  volume = 1
  muted = false
  paused = true
  ended = false
  duration = 0
  currentTime = 0
  src = ''
  play = vi.fn(async () => {
    this.paused = false
    this.dispatchEvent(new Event('play'))
  })
  pause = vi.fn(() => {
    this.paused = true
    this.dispatchEvent(new Event('pause'))
  })
  load = vi.fn()
  constructor() {
    super()
    MockAudio.instances.push(this)
  }
  getAttribute(name: string) {
    return name === 'src' ? this.src || null : null
  }
  removeAttribute(name: string) {
    if (name === 'src') this.src = ''
  }
  emit(type: string) {
    this.dispatchEvent(new Event(type))
  }
}

let pinia: ReturnType<typeof freshPinia>
let apiCalls: Array<{ path: string; options: any }>

async function flushAsync() {
  for (let i = 0; i < 8; i++) await Promise.resolve()
}

const t1: Track = { id: 't1', title: 'Track One', artist: 'Artist A', album: 'Album', durationMs: 120_000 }
const t2: Track = { id: 't2', title: 'Track Two', durationMs: 180_000 }
const t3: Track = { id: 't3', title: 'Track Three' }

beforeEach(() => {
  pinia = freshPinia()
  MockAudio.instances = []
  hlsState.FakeHls.instances = []
  hlsState.FakeHls.supported = true
  vi.stubGlobal('Audio', MockAudio)
  vi.useFakeTimers()
  mockedApi.mockReset()
  apiCalls = []
  mockedApi.mockImplementation(async (path: string, options?: any) => {
    apiCalls.push({ path, options })
    if (path === '/playback/decide') {
      const itemId = options?.body?.itemId
      return { url: `https://media.test/${itemId}.mp3`, playbackId: `pb-${itemId}` }
    }
    return {}
  })
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  delete (navigator as any).mediaSession
  delete (globalThis as any).MediaMetadata
  vi.restoreAllMocks()
})

function lastAudio() {
  return MockAudio.instances[MockAudio.instances.length - 1]
}

describe('usePlayerStore', () => {
  it('initializes with defaults and ensures a single audio element', () => {
    const player = usePlayerStore(pinia)
    expect(player.queue).toEqual([])
    expect(player.index).toBe(-1)
    expect(player.playing).toBe(false)
    expect(player.loading).toBe(false)
    expect(player.currentTime).toBe(0)
    expect(player.duration).toBe(0)
    expect(player.volume).toBe(0.8)
    expect(player.muted).toBe(false)
    expect(player.expanded).toBe(false)
    expect(player.repeat).toBe('all')
    expect(player.shuffle).toBe(false)
    expect(player.current).toBeNull()
    expect(player.progress).toBe(0)

    player.init()
    player.init()
    expect(MockAudio.instances).toHaveLength(1)
    expect(lastAudio().preload).toBe('auto')
    expect(lastAudio().volume).toBe(0.8)
  })

  it('plays a queue, syncs media events and reports progress on intervals', async () => {
    const player = usePlayerStore(pinia)
    await player.playQueue([t1, t2], 0)
    const audio = lastAudio()
    expect(player.queue.map((t) => t.id)).toEqual(['t1', 't2'])
    expect(player.index).toBe(0)
    expect(player.current?.id).toBe('t1')
    expect(player.playing).toBe(true)
    expect(player.loading).toBe(false)
    expect(audio.src).toBe('https://media.test/t1.mp3')
    expect(audio.load).toHaveBeenCalled()
    expect(audio.play).toHaveBeenCalled()
    const decideCall = apiCalls.find((c) => c.path === '/playback/decide')!
    expect(decideCall.options.method).toBe('POST')
    expect(decideCall.options.body.itemId).toBe('t1')
    expect(decideCall.options.body.capabilities.hls).toBe(true)
    expect(decideCall.options.body.preferences).toEqual({})

    audio.currentTime = 12.5
    audio.emit('timeupdate')
    expect(player.currentTime).toBe(12.5)
    audio.duration = 100
    audio.emit('durationchange')
    expect(player.duration).toBe(100)
    expect(player.progress).toBeCloseTo(0.125)
    audio.duration = 120
    audio.emit('loadedmetadata')
    expect(player.duration).toBe(120)
    // non-positive durations are ignored
    audio.duration = 0
    audio.emit('loadedmetadata')
    expect(player.duration).toBe(120)

    // interval reporting every 10s
    apiCalls.length = 0
    vi.advanceTimersByTime(10_000)
    await Promise.resolve()
    expect(apiCalls.some((c) => c.path === '/playback/progress')).toBe(true)

    // pause reports progress and stops playing
    audio.currentTime = 2
    audio.paused = true
    audio.emit('pause')
    await Promise.resolve()
    expect(player.playing).toBe(false)
    const progressCall = apiCalls.filter((c) => c.path === '/playback/progress').pop()!
    expect(progressCall.options.body).toMatchObject({
      itemId: 't1',
      positionMs: 2000,
      durationMs: 120000,
      finished: false,
    })

    // paused while ended is ignored
    audio.ended = true
    audio.emit('pause')
    expect(player.playing).toBe(false)
  })

  it('skips progress reports for short positions and swallows progress errors', async () => {
    const player = usePlayerStore(pinia)
    await player.playQueue([t1], 0)
    const audio = lastAudio()
    audio.currentTime = 0.4
    audio.emit('pause')
    await Promise.resolve()
    expect(apiCalls.filter((c) => c.path === '/playback/progress')).toHaveLength(0)

    // progress error is best-effort
    mockedApi.mockImplementationOnce(async (path: string, options?: any) => {
      apiCalls.push({ path, options })
      throw new Error('offline')
    })
    audio.currentTime = 5
    audio.emit('timeupdate')
    audio.emit('pause')
    await flushAsync()
    expect(apiCalls.some((c) => c.path === '/playback/progress')).toBe(true)
  })

  it('reports progress with duration from store when audio duration is not finite', async () => {
    const player = usePlayerStore(pinia)
    await player.playQueue([t1], 0)
    const audio = lastAudio()
    audio.duration = Number.NaN
    audio.currentTime = 3
    audio.emit('pause')
    await Promise.resolve()
    const call = apiCalls.filter((c) => c.path === '/playback/progress').pop()!
    expect(call.options.body.durationMs).toBe(120000)
  })

  it('handles audio error events with and without a source', async () => {
    const player = usePlayerStore(pinia)
    await player.playQueue([t1], 0)
    const audio = lastAudio()
    player.loading = true
    audio.emit('error')
    expect(player.playing).toBe(false)
    expect(player.loading).toBe(false)

    // no src: error is ignored
    player.playing = true
    audio.removeAttribute('src')
    audio.emit('error')
    expect(player.playing).toBe(true)
  })

  it('returns early for empty queues and toggles the existing queue', async () => {
    const player = usePlayerStore(pinia)
    await player.playQueue([], 0)
    expect(MockAudio.instances).toHaveLength(0)

    await player.playQueue([t1, t2], 0)
    const audio = lastAudio()
    audio.paused = false
    await player.playQueue([t1, t2], 0)
    expect(audio.pause).toHaveBeenCalled()

    audio.paused = true
    await player.playQueue([t1, t2], 0)
    expect(audio.play).toHaveBeenCalledTimes(2)

    // same queue, different index starts that track
    await player.playQueue([t1, t2], 1)
    expect(player.index).toBe(1)
    expect(player.current?.id).toBe('t2')
  })

  it('replaces a different queue, reports old progress, and clamps start index', async () => {
    const player = usePlayerStore(pinia)
    await player.playQueue([t1], 0)
    const audio = lastAudio()
    audio.currentTime = 4
    apiCalls.length = 0
    await player.playQueue([t2, t3], 99)
    await Promise.resolve()
    expect(apiCalls.some((c) => c.path === '/playback/progress')).toBe(true)
    expect(player.index).toBe(1)
    expect(player.current?.id).toBe('t3')
    expect(player.queue.map((t) => t.id)).toEqual(['t2', 't3'])
  })

  it('attributes progress from the outgoing track when switching songs', async () => {
    const player = usePlayerStore(pinia)
    await player.playQueue([t1, t2], 0)
    const audio = lastAudio()
    audio.currentTime = 12
    apiCalls.length = 0
    await player.playQueue([t1, t2], 1)
    const progress = apiCalls.filter((call) => call.path === '/playback/progress')
    expect(progress.length).toBeGreaterThanOrEqual(1)
    expect(progress[0].options.body).toMatchObject({
      itemId: 't1',
      positionMs: 12000,
      finished: false,
    })
    expect(player.index).toBe(1)
    expect(player.current?.id).toBe('t2')
    expect(audio.src).toBe('https://media.test/t2.mp3')
  })

  it('breaks out of a stuck shuffle draw instead of looping forever', async () => {
    const player = usePlayerStore(pinia)
    player.shuffle = true
    await player.playQueue([t1, t2], 1)
    vi.spyOn(Math, 'random').mockReturnValue(0.9)
    await player.next()
    expect(player.index).toBe(0)
    expect(player.current?.id).toBe('t1')
  })

  it('ignores stale decide responses when the index changed meanwhile', async () => {
    const player = usePlayerStore(pinia)
    let resolveDecide!: (value: any) => void
    mockedApi.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveDecide = resolve
        }),
    )
    const pending = player.playQueue([t1], 0)
    await Promise.resolve()
    player.index = 5
    resolveDecide({ url: 'https://media.test/stale.mp3', playbackId: null })
    await pending
    expect(lastAudio().src).toBe('')
    expect(player.loading).toBe(false)
  })

  it('toasts errors from decide and autoplay failures', async () => {
    const player = usePlayerStore(pinia)
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    mockedApi.mockRejectedValueOnce(new Error('decide failed'))
    await player.playQueue([t1], 0)
    expect(toastSpy).toHaveBeenCalledWith('decide failed', 'error')
    expect(player.playing).toBe(false)
    expect(player.loading).toBe(false)

    mockedApi.mockRejectedValueOnce('nope')
    await player.playQueue([t1], 0)
    expect(toastSpy).toHaveBeenCalledWith('无法播放这首歌', 'error')

    mockedApi.mockImplementation(async (path: string, options?: any) => {
      apiCalls.push({ path, options })
      if (path === '/playback/decide') return { url: 'https://media.test/x.mp3', playbackId: 'pb-x' }
      return {}
    })
    await player.playQueue([t2], 0)
    const audio = lastAudio()
    audio.play.mockRejectedValueOnce(new Error('autoplay blocked'))
    await player.playQueue([t3], 0)
    expect(toastSpy).toHaveBeenCalledWith('autoplay blocked', 'error')
    expect(player.loading).toBe(false)
  })

  it('handles ended with repeat all, one and off', async () => {
    const player = usePlayerStore(pinia)
    await player.playQueue([t1, t2], 0)
    const audio = lastAudio()
    audio.currentTime = 1
    apiCalls.length = 0
    audio.ended = true
    audio.emit('ended')
    await flushAsync()
    expect(apiCalls.some((c) => c.path === '/playback/progress' && c.options.body.finished === true)).toBe(true)
    expect(player.index).toBe(1)

    // repeat one restarts the same track
    player.repeat = 'one'
    const second = lastAudio()
    second.currentTime = 30
    second.ended = true
    second.paused = true
    const playCalls = second.play.mock.calls.length
    second.emit('ended')
    await flushAsync()
    expect(second.currentTime).toBe(0)
    expect(second.play.mock.calls.length).toBe(playCalls + 1)

    // repeat off at end stops
    player.repeat = 'off'
    const third = lastAudio()
    third.ended = true
    third.emit('ended')
    await flushAsync()
    expect(player.playing).toBe(false)
    expect(player.currentTime).toBe(0)
  })

  it('picks shuffle tracks and handles a single-track shuffle queue', async () => {
    const player = usePlayerStore(pinia)
    player.shuffle = true
    await player.playQueue([t1], 0)
    const audio = lastAudio()
    audio.ended = true
    audio.emit('ended')
    await Promise.resolve()
    await Promise.resolve()
    // single-track shuffle picks index 0 again
    expect(player.index).toBe(0)

    player.shuffle = true
    await player.playQueue([t1, t2], 0)
    const audio2 = lastAudio()
    vi.spyOn(Math, 'random').mockReturnValue(0.9)
    audio2.ended = true
    audio2.emit('ended')
    await Promise.resolve()
    await Promise.resolve()
    expect(player.index).toBe(1)
    expect(player.current?.id).toBe('t2')
  })

  it('ignores stale ended events after the user switches tracks while progress reporting', async () => {
    const player = usePlayerStore(pinia)
    await player.playQueue([t1, t2], 0)
    const audio = lastAudio()
    let resolveProgress!: (value: any) => void
    mockedApi.mockImplementation((path: string) => {
      if (path === '/playback/progress') {
        return new Promise((resolve) => {
          resolveProgress = resolve
        })
      }
      if (path === '/playback/decide') {
        return Promise.resolve({ url: 'https://media.test/t2.mp3', playbackId: null })
      }
      return Promise.resolve({})
    })
    audio.ended = true
    audio.emit('ended')
    await Promise.resolve()
    // User manually selects the next track before the finished progress request resolves.
    await player.playQueue([t1, t2], 1)
    const decisions = apiCalls.filter((call) => call.path === '/playback/decide').length
    resolveProgress({})
    await flushAsync()
    // The stale ended handler must not start a third track / restart index 0.
    expect(player.index).toBe(1)
    expect(player.current?.id).toBe('t2')
    expect(apiCalls.filter((call) => call.path === '/playback/decide').length).toBe(decisions)
  })

  it('handles ended without a queue', async () => {
    const player = usePlayerStore(pinia)
    player.init()
    const audio = lastAudio()
    audio.ended = true
    audio.emit('ended')
    await Promise.resolve()
    await Promise.resolve()
    expect(player.playing).toBe(false)
  })

  it('playSingle toggles current, reuses existing entries and appends new ones', async () => {
    const player = usePlayerStore(pinia)
    await player.playQueue([t1, t2], 1)
    const audio = lastAudio()
    audio.paused = false
    await player.playSingle(t1)
    expect(player.index).toBe(0)
    expect(player.queue.map((t) => t.id)).toEqual(['t1', 't2'])

    // playing current again toggles pause
    audio.paused = false
    await player.playSingle(t1)
    expect(audio.pause).toHaveBeenCalled()

    // new track gets appended
    audio.paused = true
    await player.playSingle(t3)
    expect(player.queue.map((t) => t.id)).toEqual(['t1', 't2', 't3'])
    expect(player.index).toBe(2)
  })

  it('toggle handles no track, missing source and play/pause', async () => {
    const player = usePlayerStore(pinia)
    player.toggle()
    expect(MockAudio.instances).toHaveLength(0)

    player.queue = [t1]
    player.index = 0
    player.toggle()
    await Promise.resolve()
    await Promise.resolve()
    expect(lastAudio().src).toBe('https://media.test/t1.mp3')

    const audio = lastAudio()
    audio.paused = false
    player.toggle()
    expect(audio.pause).toHaveBeenCalled()
    audio.paused = true
    player.toggle()
    await Promise.resolve()
    expect(audio.play).toHaveBeenCalled()

    // While a new track is loading, toggle must not start a duplicate decide request.
    const decideCalls = apiCalls.filter((call) => call.path === '/playback/decide').length
    player.loading = true
    player.toggle()
    expect(apiCalls.filter((call) => call.path === '/playback/decide').length).toBe(decideCalls)
    player.loading = false
  })

  it('pauses music only when audio playback is active', async () => {
    const player = usePlayerStore(pinia)
    player.pause()
    expect(MockAudio.instances).toHaveLength(0)

    await player.playQueue([t1], 0)
    const audio = lastAudio()
    audio.paused = false
    player.pause()
    expect(audio.pause).toHaveBeenCalledTimes(1)
    audio.paused = true
    player.pause()
    expect(audio.pause).toHaveBeenCalledTimes(1)
  })

  it('navigates next/prev with wrap, restart threshold and empty queue', async () => {
    const player = usePlayerStore(pinia)
    await player.prev()
    expect(MockAudio.instances).toHaveLength(1)
    await player.next()
    expect(player.index).toBe(-1)

    await player.playQueue([t1, t2], 0)
    const audio = lastAudio()

    audio.currentTime = 5
    await player.prev()
    expect(audio.currentTime).toBe(0)

    audio.currentTime = 0
    await player.prev()
    expect(player.index).toBe(1)

    await player.next()
    // end of queue with repeat all wraps to 0
    expect(player.index).toBe(0)

    player.repeat = 'off'
    player.index = 1
    await player.next()
    // manual next wraps to the start even with repeat off
    expect(player.index).toBe(0)
  })

  it('seekRatio validates source and duration and clamps', async () => {
    const player = usePlayerStore(pinia)
    player.seekRatio(0.5)
    expect(lastAudio().currentTime).toBe(0)

    await player.playQueue([t1], 0)
    const audio = lastAudio()
    audio.duration = 0
    player.seekRatio(0.5)
    expect(audio.currentTime).toBe(0)

    audio.duration = 100
    player.seekRatio(2)
    expect(audio.currentTime).toBe(100)
    expect(player.currentTime).toBe(100)
    player.seekRatio(-1)
    expect(audio.currentTime).toBe(0)
    player.seekRatio(0.25)
    expect(audio.currentTime).toBe(25)
  })

  it('clamps volume, unmutes when raising volume, toggles mute/shuffle/repeat', () => {
    const player = usePlayerStore(pinia)
    const audio = lastAudioOrInit(player)
    player.setVolume(2)
    expect(player.volume).toBe(1)
    expect(audio.volume).toBe(1)
    player.setVolume(-1)
    expect(player.volume).toBe(0)
    expect(audio.volume).toBe(0)

    player.toggleMute()
    expect(player.muted).toBe(true)
    expect(audio.muted).toBe(true)
    player.setVolume(0)
    expect(player.muted).toBe(true)
    player.setVolume(0.5)
    expect(player.muted).toBe(false)
    expect(audio.muted).toBe(false)
    player.toggleMute()
    expect(player.muted).toBe(true)
    player.toggleMute()
    expect(player.muted).toBe(false)

    player.toggleShuffle()
    expect(player.shuffle).toBe(true)
    player.toggleShuffle()
    expect(player.shuffle).toBe(false)

    player.cycleRepeat()
    expect(player.repeat).toBe('one')
    player.cycleRepeat()
    expect(player.repeat).toBe('off')
    player.cycleRepeat()
    expect(player.repeat).toBe('all')
  })

  it('close stops playback, reports progress and clears state', async () => {
    const player = usePlayerStore(pinia)
    await player.playQueue([t1, t2], 0)
    const audio = lastAudio()
    audio.currentTime = 3
    player.expanded = true
    apiCalls.length = 0
    await player.close()
    await Promise.resolve()
    expect(apiCalls.some((c) => c.path === '/playback/progress')).toBe(true)
    expect(apiCalls.some((c) => c.path === '/playback/sessions/pb-t1/stop' && c.options.method === 'POST')).toBe(true)
    expect(audio.pause).toHaveBeenCalled()
    expect(audio.src).toBe('')
    expect(audio.load).toHaveBeenCalled()
    expect(player.queue).toEqual([])
    expect(player.index).toBe(-1)
    expect(player.currentTime).toBe(0)
    expect(player.duration).toBe(0)
    expect(player.expanded).toBe(false)
    expect(player.playing).toBe(false)
  })

  it('close skips stop call when there is no playbackId', async () => {
    mockedApi.mockImplementation(async (path: string) => {
      if (path === '/playback/decide') return { url: 'https://media.test/x.mp3', playbackId: null }
      return {}
    })
    const player = usePlayerStore(pinia)
    await player.playQueue([t1], 0)
    apiCalls.length = 0
    await player.close()
    await Promise.resolve()
    expect(apiCalls.some((c) => c.path.includes('/stop'))).toBe(false)
  })

  it('syncs Media Session metadata, playback state, position and hardware media-key actions', async () => {
    const handlers = new Map<string, (() => void) | null>()
    const setPositionState = vi.fn()
    const session: any = {
      metadata: null,
      playbackState: 'none',
      setActionHandler: vi.fn((action: string, handler: any) => handlers.set(action, handler)),
      setPositionState,
    }
    Object.defineProperty(navigator, 'mediaSession', { configurable: true, value: session })
    ;(globalThis as any).MediaMetadata = class {
      title: string
      artist: string
      album: string
      artwork: unknown[]
      constructor(init: any = {}) {
        this.title = init.title || ''
        this.artist = init.artist || ''
        this.album = init.album || ''
        this.artwork = init.artwork || []
      }
    }

    const player = usePlayerStore(pinia)
    player.init()
    expect([...handlers.keys()].sort()).toEqual([
      'nexttrack',
      'pause',
      'play',
      'previoustrack',
      'seekbackward',
      'seekforward',
      'seekto',
      'stop',
    ])

    await player.playQueue(
      [
        { ...t1, cover: '/api/v1/items/t1/poster' },
        { ...t2, artist: 'Artist B', album: 'Album B' },
      ],
      0,
    )
    const audio = lastAudio()
    expect(session.metadata).toMatchObject({ title: 'Track One', artist: 'Artist A', album: 'Album' })
    expect(session.metadata.artwork[0].src).toContain('/api/v1/items/t1/poster')
    expect(session.playbackState).toBe('playing')

    audio.duration = 120
    audio.currentTime = 30
    audio.dispatchEvent(new Event('timeupdate'))
    expect(setPositionState).toHaveBeenLastCalledWith({ duration: 120, position: 30, playbackRate: 1 })
    audio.duration = 0
    audio.dispatchEvent(new Event('durationchange'))
    expect(setPositionState).toHaveBeenLastCalledWith()

    handlers.get('seekto')!({} as any)
    expect(audio.currentTime).toBe(30)
    handlers.get('seekto')!({ seekTime: 42 } as any)
    expect(audio.currentTime).toBe(42)
    handlers.get('seekbackward')!({ seekOffset: 5 } as any)
    expect(audio.currentTime).toBe(37)
    handlers.get('seekbackward')!({} as any)
    expect(audio.currentTime).toBe(27)
    handlers.get('seekforward')!({ seekOffset: 3 } as any)
    expect(audio.currentTime).toBe(30)
    handlers.get('seekforward')!({} as any)
    expect(audio.currentTime).toBe(40)

    handlers.get('pause')!({} as any)
    expect(session.playbackState).toBe('paused')
    await flushAsync()
    handlers.get('play')!({} as any)
    await flushAsync()
    expect(session.playbackState).toBe('playing')

    handlers.get('nexttrack')!({} as any)
    await flushAsync()
    expect(session.metadata.title).toBe('Track Two')
    // Previous restarts the current track first if playback is past the restart threshold.
    audio.currentTime = 1
    handlers.get('previoustrack')!({} as any)
    await flushAsync()
    expect(session.metadata.title).toBe('Track One')

    handlers.get('stop')!({} as any)
    expect(audio.paused).toBe(true)
    expect(audio.currentTime).toBe(0)
    expect(session.playbackState).toBe('paused')

    await player.close()
    expect(session.metadata.title).toBe('')
    expect(session.playbackState).toBe('none')
    expect(setPositionState).toHaveBeenLastCalledWith()
    for (const action of handlers.keys()) expect(handlers.get(action)).toBeNull()
  })

  it('plays HLS-transcoded audio through hls.js and tears it down on close or fatal error', async () => {
    mockedApi.mockImplementation(async (path: string, options?: any) => {
      apiCalls.push({ path, options })
      if (path === '/playback/decide') {
        return { url: 'https://media.test/hls/t1/index.m3u8', playbackId: 'pb-hls', mode: 'transcode' }
      }
      return {}
    })
    const player = usePlayerStore(pinia)
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    await player.playQueue([t1], 0)
    expect(hlsState.FakeHls.instances).toHaveLength(1)
    const hls = hlsState.FakeHls.instances[0]
    expect(hls.options).toEqual({ maxBufferLength: 30, enableWorker: true })
    expect(hls.source).toBe('https://media.test/hls/t1/index.m3u8')
    expect(hls.media).toBe(lastAudio())
    expect(player.playing).toBe(true)
    expect(player.loading).toBe(false)

    // Progress reporting works through the hls.js-created blob source.
    const audio = lastAudio()
    audio.paused = false
    audio.currentTime = 4
    audio.emit('timeupdate')
    audio.emit('pause')
    await flushAsync()
    expect(apiCalls.some((c) => c.path === '/playback/progress' && c.options.body.positionMs === 4000)).toBe(true)

    // hls.js attaches through MSE; seeking and restart-threshold prev must still work without src.
    audio.removeAttribute('src')
    audio.duration = 100
    audio.currentTime = 30
    player.seekRatio(0.5)
    expect(audio.currentTime).toBe(50)
    audio.currentTime = 5
    await player.prev()
    expect(audio.currentTime).toBe(0)
    expect(apiCalls.filter((c) => c.path === '/playback/decide')).toHaveLength(1)

    await player.close()
    expect(hls.destroyed).toBe(true)

    // Fatal hls.js errors reset playback state, stop the active session and surface a toast.
    await player.playQueue([t1], 0)
    const nextHls = hlsState.FakeHls.instances[1]
    expect(nextHls).toBeTruthy()
    apiCalls.length = 0
    nextHls.emit('hlsError', {}, { fatal: true })
    await flushAsync()
    expect(nextHls.destroyed).toBe(true)
    expect(player.playing).toBe(false)
    expect(player.loading).toBe(false)
    expect(toastSpy).toHaveBeenCalledWith('无法播放这首歌', 'error')
    expect(apiCalls.some((c) => c.path === '/playback/sessions/pb-hls/stop')).toBe(true)
    apiCalls.length = 0
    vi.advanceTimersByTime(30_000)
    await Promise.resolve()
    expect(apiCalls.some((c) => c.path === '/playback/progress')).toBe(false)
  })

  it('stops progress reporting and active transcode session when audio playback errors', async () => {
    mockedApi.mockImplementation(async (path: string, options?: any) => {
      apiCalls.push({ path, options })
      if (path === '/playback/decide') {
        return { url: 'https://media.test/t1.mp3', playbackId: 'pb-audio', mode: 'remux' }
      }
      return {}
    })
    const player = usePlayerStore(pinia)
    await player.playQueue([t1], 0)
    const audio = lastAudio()
    audio.currentTime = 12
    apiCalls.length = 0
    audio.emit('error')
    await flushAsync()
    expect(player.playing).toBe(false)
    expect(player.loading).toBe(false)
    expect(audio.getAttribute('src')).toBeNull()
    expect(apiCalls.some((c) => c.path === '/playback/sessions/pb-audio/stop')).toBe(true)
    apiCalls.length = 0
    vi.advanceTimersByTime(30_000)
    await Promise.resolve()
    expect(apiCalls.some((c) => c.path === '/playback/progress')).toBe(false)
  })

  it('tolerates missing token/duration combinations in progress', async () => {
    const player = usePlayerStore(pinia)
    mockedApi.mockImplementation(async (path: string, options?: any) => {
      apiCalls.push({ path, options })
      if (path === '/playback/decide') return { url: 'https://media.test/x.mp3', playbackId: 'pb' }
      return {}
    })
    await player.playQueue([t1], 0)
    const audio = lastAudio()
    audio.currentTime = 0
    audio.emit('ended')
    await flushAsync()
    // finished report with zero position is still sent
    const prog = apiCalls.filter((c) => c.path === '/playback/progress')
    expect(prog.some((c) => c.options.body.finished === true)).toBe(true)
  })
})

function lastAudioOrInit(player: ReturnType<typeof usePlayerStore>) {
  player.init()
  return lastAudio()
}
