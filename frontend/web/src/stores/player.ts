import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import Hls from 'hls.js'
import { api } from '@/lib/api'
import { AUDIO_CAPABILITIES } from '@/lib/capabilities'
import { t } from '@/lib/i18n'
import { artworkUrl, mediaUrl } from '@/lib/media'
import {
  installMediaActions,
  setMediaMetadata,
  setMediaPlaybackState,
  setMediaPosition,
} from '@/lib/media-session'
import { useUiStore } from './ui'

export interface Track {
  id: string
  title: string
  artist?: string
  album?: string
  durationMs?: number | null
  cover?: string | null
}

/** Global music player: a singleton <audio> element with queue, repeat/shuffle and progress sync. */
export const usePlayerStore = defineStore('player', () => {
  const queue = ref<Track[]>([])
  const index = ref(-1)
  const playing = ref(false)
  const loading = ref(false)
  const currentTime = ref(0)
  const duration = ref(0)
  const volume = ref(0.8)
  const muted = ref(false)
  const expanded = ref(false)
  const repeat = ref<'off' | 'all' | 'one'>('all')
  const shuffle = ref(false)

  const current = computed<Track | null>(() => (index.value >= 0 ? queue.value[index.value] ?? null : null))
  const progress = computed(() => (duration.value > 0 ? Math.min(1, currentTime.value / duration.value) : 0))

  let audio: HTMLAudioElement | null = null
  let hls: Hls | null = null
  let loadedTrack: Track | null = null
  let pauseReportTrack: Track | null = null
  let skipPauseProgressOnce = false
  let reportTimer: number | undefined
  let lastPlaybackId: string | null = null
  let disposeMediaActions: (() => void) | null = null
  let generation = 0
  let endedToken = 0
  let closing = false
  let closed = false

  function destroyHls() {
    if (!hls) return
    try {
      hls.destroy()
    } catch {
      /* ignore */
    }
    hls = null
  }

  function isHlsUrl(raw: string): boolean {
    try {
      const pathname = new URL(raw, window.location.origin).pathname.toLowerCase()
      return pathname.includes('/hls/') || pathname.endsWith('.m3u8')
    } catch {
      const clean = raw.split('?')[0].toLowerCase()
      return clean.includes('/hls/') || clean.endsWith('.m3u8')
    }
  }

  function handlePlaybackFailure(el: HTMLAudioElement) {
    destroyHls()
    stopReporting()
    stopPreviousSession()
    playing.value = false
    loading.value = false
    loadedTrack = null
    pauseReportTrack = null
    skipPauseProgressOnce = false
    el.removeAttribute('src')
    try {
      el.load()
    } catch {
      /* ignore */
    }
    setMediaPlaybackState('none')
    setMediaPosition(null)
    useUiStore().toast(t('无法播放这首歌'), 'error')
  }

  function setAudioSource(el: HTMLAudioElement, rawUrl: string) {
    destroyHls()
    el.removeAttribute('src')
    el.load()
    const nativeHls =
      typeof el.canPlayType === 'function' && el.canPlayType('application/vnd.apple.mpegurl') !== ''
    if (isHlsUrl(rawUrl) && !nativeHls && Hls.isSupported()) {
      // Audio transcodes/remuxes are served as HLS; bind hls.js for browsers without native support.
      const instance = new Hls({ maxBufferLength: 30, enableWorker: true })
      hls = instance
      const events = (Hls as any).Events
      if (events?.ERROR && typeof (instance as any).on === 'function') {
        ;(instance as any).on(events.ERROR, (_event: unknown, data: any) => {
          if (data?.fatal && hls === instance) {
            handlePlaybackFailure(el)
          }
        })
      }
      instance.loadSource(rawUrl)
      instance.attachMedia(el)
    } else {
      el.src = rawUrl
      el.load()
    }
  }

  function syncMediaMetadata(track: Track | null) {
    if (!track) {
      setMediaMetadata(null)
      return
    }
    setMediaMetadata({
      title: track.title,
      artist: track.artist || t('未知歌手'),
      album: track.album || 'Solune',
      artwork: artworkUrl(track.cover) || null,
    })
  }

  function syncMediaPosition(el: HTMLAudioElement) {
    if (!Number.isFinite(el.duration) || el.duration <= 0) {
      setMediaPosition(null)
      return
    }
    setMediaPosition({ duration: el.duration, position: el.currentTime || 0, rate: el.playbackRate || 1 })
  }

  function ensureMediaActions() {
    if (disposeMediaActions) return
    disposeMediaActions = installMediaActions({
      play: () => {
        const el = ensureAudio()
        void el.play().catch(() => undefined)
      },
      pause: () => ensureAudio().pause(),
      stop: () => {
        const el = ensureAudio()
        el.pause()
        el.currentTime = 0
        currentTime.value = 0
        syncMediaPosition(el)
      },
      nexttrack: () => void next(),
      previoustrack: () => void prev(),
      seekto: (details) => {
        const el = ensureAudio()
        if (typeof details.seekTime === 'number' && Number.isFinite(details.seekTime)) {
          el.currentTime = Math.max(0, details.seekTime)
          currentTime.value = el.currentTime
          syncMediaPosition(el)
        }
      },
      seekbackward: (details) => {
        const el = ensureAudio()
        const offset = typeof details.seekOffset === 'number' && details.seekOffset > 0 ? details.seekOffset : 10
        el.currentTime = Math.max(0, (el.currentTime || 0) - offset)
        currentTime.value = el.currentTime
        syncMediaPosition(el)
      },
      seekforward: (details) => {
        const el = ensureAudio()
        const offset = typeof details.seekOffset === 'number' && details.seekOffset > 0 ? details.seekOffset : 10
        const max = Number.isFinite(el.duration) && el.duration > 0 ? el.duration : Number.POSITIVE_INFINITY
        el.currentTime = Math.min(max, (el.currentTime || 0) + offset)
        currentTime.value = el.currentTime
        syncMediaPosition(el)
      },
    })
  }

  function ensureAudio(): HTMLAudioElement {
    if (audio) return audio
    const el = new Audio()
    el.preload = 'auto'
    el.volume = volume.value
    el.addEventListener('timeupdate', () => {
      currentTime.value = el.currentTime || 0
      syncMediaPosition(el)
    })
    el.addEventListener('durationchange', () => {
      if (Number.isFinite(el.duration) && el.duration > 0) duration.value = el.duration
      syncMediaPosition(el)
    })
    el.addEventListener('loadedmetadata', () => {
      if (Number.isFinite(el.duration) && el.duration > 0) duration.value = el.duration
      syncMediaPosition(el)
    })
    el.addEventListener('play', () => {
      playing.value = true
      setMediaPlaybackState('playing')
      syncMediaPosition(el)
      startReporting()
    })
    el.addEventListener('pause', () => {
      const track = pauseReportTrack ?? loadedTrack ?? current.value
      pauseReportTrack = null
      const skipReport = skipPauseProgressOnce
      skipPauseProgressOnce = false
      if (el.ended) return
      if (closing || closed) {
        playing.value = false
        return
      }
      playing.value = false
      setMediaPlaybackState('paused')
      syncMediaPosition(el)
      stopReporting()
      if (track && !skipReport) void reportProgressFor(track, el, false)
    })
    el.addEventListener('ended', () => {
      playing.value = false
      setMediaPlaybackState('paused')
      stopReporting()
      void handleEnded()
    })
    el.addEventListener('error', () => {
      if (el.getAttribute('src') || hls) {
        handlePlaybackFailure(el)
      }
    })
    audio = el
    return el
  }

  async function reportProgressFor(
    track: Track | null,
    el: HTMLAudioElement | null,
    finished = false,
  ): Promise<void> {
    if (!track || !el || (!el.getAttribute('src') && !hls)) return
    const positionMs = Math.round((el.currentTime || 0) * 1000)
    if (!finished && positionMs < 1000) return
    const total = Number.isFinite(el.duration) && el.duration > 0 ? el.duration : duration.value
    try {
      await api('/playback/progress', {
        method: 'POST',
        body: { itemId: track.id, positionMs, durationMs: Math.round(total * 1000), finished },
      })
    } catch {
      /* progress sync is best-effort */
    }
  }

  function reportProgress(finished = false): Promise<void> {
    return reportProgressFor(loadedTrack ?? current.value, audio, finished)
  }

  function startReporting() {
    stopReporting()
    reportTimer = window.setInterval(() => void reportProgress(false), 10000)
  }

  function stopReporting() {
    if (reportTimer) {
      window.clearInterval(reportTimer)
      reportTimer = undefined
    }
  }

  function pickNextIndex(auto: boolean): number | null {
    if (!queue.value.length) return null
    if (shuffle.value) {
      if (queue.value.length === 1) return 0
      let cursor = index.value
      for (let attempt = 0; attempt < 8 && cursor === index.value; attempt += 1) {
        cursor = Math.floor(Math.random() * queue.value.length)
      }
      if (cursor === index.value) cursor = (index.value + 1) % queue.value.length
      return cursor
    }
    const next = index.value + 1
    if (next < queue.value.length) return next
    if (repeat.value === 'all' || !auto) return 0
    return null
  }

  function stopPreviousSession() {
    if (!lastPlaybackId) return
    const previous = lastPlaybackId
    lastPlaybackId = null
    api(`/playback/sessions/${previous}/stop`, { method: 'POST' }).catch(() => undefined)
  }

  async function startTrack(i: number, autoplay = true) {
    const track = queue.value[i]
    if (!track) return
    const gen = ++generation
    closed = false
    stopPreviousSession()
    const el = ensureAudio()
    if (el.getAttribute('src') || hls) {
      const previousTrack = loadedTrack ?? current.value
      if (previousTrack && !el.ended) void reportProgressFor(previousTrack, el, false)
      if (!el.paused) {
        skipPauseProgressOnce = true
        pauseReportTrack = previousTrack
        el.pause()
      }
      destroyHls()
      el.removeAttribute('src')
      el.load()
      loadedTrack = null
    }
    index.value = i
    loading.value = true
    currentTime.value = 0
    duration.value = (track.durationMs || 0) / 1000
    ensureMediaActions()
    syncMediaMetadata(track)
    try {
      const decision = await api('/playback/decide', {
        method: 'POST',
        body: { itemId: track.id, capabilities: AUDIO_CAPABILITIES, preferences: {} },
      })
      if (gen !== generation || index.value !== i) {
        if (decision.playbackId) {
          api(`/playback/sessions/${decision.playbackId}/stop`, { method: 'POST' }).catch(() => undefined)
        }
        return
      }
      lastPlaybackId = decision.playbackId || null
      loadedTrack = track
      setAudioSource(el, decision.url)
      if (autoplay) await el.play()
    } catch (error) {
      if (gen === generation) {
        playing.value = false
        useUiStore().toast(error instanceof Error ? error.message : t('无法播放这首歌'), 'error')
      }
    } finally {
      if (gen === generation) loading.value = false
    }
  }

  async function handleEnded() {
    const gen = generation
    const token = ++endedToken
    await reportProgress(true)
    // The user may have switched tracks or closed the player while the final progress request
    // was in flight; never advance/restart the newly selected playback from a stale ended event.
    if (gen !== generation || token !== endedToken) return
    if (repeat.value === 'one') {
      const el = ensureAudio()
      el.currentTime = 0
      await el.play().catch(() => undefined)
      return
    }
    const nextIndex = pickNextIndex(true)
    if (nextIndex !== null) {
      await startTrack(nextIndex, true)
    } else {
      playing.value = false
      currentTime.value = 0
    }
  }

  async function playQueue(tracks: Track[], startIndex = 0) {
    if (!tracks.length) return
    const sameQueue =
      queue.value.length === tracks.length && queue.value.every((track, i) => track.id === tracks[i].id)
    if (sameQueue) {
      if (index.value === startIndex) {
        toggle()
        return
      }
      await startTrack(startIndex, true)
      return
    }
    queue.value = tracks.slice()
    await startTrack(Math.max(0, Math.min(startIndex, tracks.length - 1)), true)
  }

  async function playSingle(track: Track) {
    if (current.value?.id === track.id) {
      toggle()
      return
    }
    if (!queue.value.some((item) => item.id === track.id)) {
      queue.value.push(track)
    }
    const target = queue.value.findIndex((item) => item.id === track.id)
    await startTrack(target, true)
  }

  function toggle() {
    if (loading.value) return
    const track = current.value
    if (!track) return
    const el = ensureAudio()
    if (!el.getAttribute('src') && !hls) {
      void startTrack(index.value, true)
      return
    }
    if (el.paused) void el.play().catch(() => undefined)
    else el.pause()
  }

  /** Pause music playback (used when a video player/short takes over the audio session). */
  function pause() {
    if (audio && !audio.paused) audio.pause()
  }

  async function next() {
    const nextIndex = pickNextIndex(false)
    if (nextIndex !== null) await startTrack(nextIndex, true)
  }

  async function prev() {
    const el = ensureAudio()
    if ((el.getAttribute('src') || hls) && el.currentTime > 3) {
      el.currentTime = 0
      return
    }
    if (!queue.value.length) return
    const prevIndex = index.value - 1 < 0 ? queue.value.length - 1 : index.value - 1
    await startTrack(prevIndex, true)
  }

  function seekRatio(ratio: number) {
    const el = ensureAudio()
    if ((!el.getAttribute('src') && !hls) || !(el.duration > 0)) return
    el.currentTime = Math.max(0, Math.min(1, ratio)) * el.duration
    currentTime.value = el.currentTime
    syncMediaPosition(el)
  }

  function setVolume(value: number) {
    volume.value = Math.max(0, Math.min(1, value))
    const el = ensureAudio()
    el.volume = volume.value
    if (volume.value > 0 && muted.value) {
      muted.value = false
      el.muted = false
    }
  }

  function toggleMute() {
    muted.value = !muted.value
    ensureAudio().muted = muted.value
  }

  function toggleShuffle() {
    shuffle.value = !shuffle.value
  }

  function cycleRepeat() {
    repeat.value = repeat.value === 'all' ? 'one' : repeat.value === 'one' ? 'off' : 'all'
  }

  async function close() {
    const el = ensureAudio()
    generation += 1
    closing = true
    closed = true
    stopReporting()
    void reportProgress(false)
    el.pause()
    destroyHls()
    el.removeAttribute('src')
    el.load()
    loadedTrack = null
    pauseReportTrack = null
    skipPauseProgressOnce = false
    stopPreviousSession()
    queue.value = []
    index.value = -1
    currentTime.value = 0
    duration.value = 0
    expanded.value = false
    playing.value = false
    disposeMediaActions?.()
    disposeMediaActions = null
    syncMediaMetadata(null)
    setMediaPlaybackState('none')
    setMediaPosition(null)
    loading.value = false
    closing = false
  }

  function init() {
    const el = ensureAudio()
    el.volume = volume.value
    ensureMediaActions()
  }

  return {
    queue,
    index,
    playing,
    loading,
    currentTime,
    duration,
    volume,
    muted,
    expanded,
    repeat,
    shuffle,
    current,
    progress,
    init,
    playQueue,
    playSingle,
    toggle,
    pause,
    next,
    prev,
    seekRatio,
    setVolume,
    toggleMute,
    toggleShuffle,
    cycleRepeat,
    close,
  }
})
