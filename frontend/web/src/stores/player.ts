import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api } from '@/lib/api'
import { AUDIO_CAPABILITIES } from '@/lib/capabilities'
import { t } from '@/lib/i18n'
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
  let reportTimer: number | undefined
  let lastPlaybackId: string | null = null

  function ensureAudio(): HTMLAudioElement {
    if (audio) return audio
    const el = new Audio()
    el.preload = 'auto'
    el.volume = volume.value
    el.addEventListener('timeupdate', () => {
      currentTime.value = el.currentTime || 0
    })
    el.addEventListener('durationchange', () => {
      if (Number.isFinite(el.duration) && el.duration > 0) duration.value = el.duration
    })
    el.addEventListener('loadedmetadata', () => {
      if (Number.isFinite(el.duration) && el.duration > 0) duration.value = el.duration
    })
    el.addEventListener('play', () => {
      playing.value = true
      startReporting()
    })
    el.addEventListener('pause', () => {
      if (!el.ended) {
        playing.value = false
        stopReporting()
        void reportProgress(false)
      }
    })
    el.addEventListener('ended', () => {
      playing.value = false
      stopReporting()
      void handleEnded()
    })
    el.addEventListener('error', () => {
      if (el.getAttribute('src')) {
        playing.value = false
        loading.value = false
      }
    })
    audio = el
    return el
  }

  async function reportProgress(finished = false) {
    const track = current.value
    const el = audio
    if (!track || !el || !el.getAttribute('src')) return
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
      while (cursor === index.value) cursor = Math.floor(Math.random() * queue.value.length)
      return cursor
    }
    const next = index.value + 1
    if (next < queue.value.length) return next
    if (repeat.value === 'all' || !auto) return 0
    return null
  }

  async function startTrack(i: number, autoplay = true) {
    const track = queue.value[i]
    if (!track) return
    index.value = i
    loading.value = true
    currentTime.value = 0
    duration.value = (track.durationMs || 0) / 1000
    const el = ensureAudio()
    try {
      const decision = await api('/playback/decide', {
        method: 'POST',
        body: { itemId: track.id, capabilities: AUDIO_CAPABILITIES, preferences: {} },
      })
      if (index.value !== i) return
      lastPlaybackId = decision.playbackId || null
      el.src = decision.url
      el.load()
      if (autoplay) await el.play()
    } catch (error) {
      playing.value = false
      useUiStore().toast(error instanceof Error ? error.message : t('无法播放这首歌'), 'error')
    } finally {
      loading.value = false
    }
  }

  async function handleEnded() {
    await reportProgress(true)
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
    const el = ensureAudio()
    if (el.getAttribute('src')) void reportProgress(false)
    queue.value = tracks.slice()
    await startTrack(Math.max(0, Math.min(startIndex, tracks.length - 1)), true)
  }

  async function playSingle(track: Track) {
    const last = queue.value.length - 1
    if (current.value?.id === track.id) {
      toggle()
      return
    }
    if (!queue.value.some((item) => item.id === track.id)) {
      queue.value.push(track)
    }
    const target = queue.value.findIndex((item) => item.id === track.id)
    void last
    await startTrack(target, true)
  }

  function toggle() {
    const track = current.value
    if (!track) return
    const el = ensureAudio()
    if (!el.getAttribute('src')) {
      void startTrack(index.value, true)
      return
    }
    if (el.paused) void el.play().catch(() => undefined)
    else el.pause()
  }

  async function next() {
    const nextIndex = pickNextIndex(false)
    if (nextIndex !== null) await startTrack(nextIndex, true)
  }

  async function prev() {
    const el = ensureAudio()
    if (el.getAttribute('src') && el.currentTime > 3) {
      el.currentTime = 0
      return
    }
    if (!queue.value.length) return
    const prevIndex = index.value - 1 < 0 ? queue.value.length - 1 : index.value - 1
    await startTrack(prevIndex, true)
  }

  function seekRatio(ratio: number) {
    const el = ensureAudio()
    if (!el.getAttribute('src') || !(el.duration > 0)) return
    el.currentTime = Math.max(0, Math.min(1, ratio)) * el.duration
    currentTime.value = el.currentTime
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
    stopReporting()
    void reportProgress(false)
    el.pause()
    el.removeAttribute('src')
    el.load()
    if (lastPlaybackId) {
      api(`/playback/sessions/${lastPlaybackId}/stop`, { method: 'POST' }).catch(() => undefined)
      lastPlaybackId = null
    }
    queue.value = []
    index.value = -1
    currentTime.value = 0
    duration.value = 0
    expanded.value = false
    playing.value = false
  }

  function init() {
    const el = ensureAudio()
    el.volume = volume.value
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
