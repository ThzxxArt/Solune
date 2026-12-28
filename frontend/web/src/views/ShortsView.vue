<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import Hls from 'hls.js'
import { ChevronDown, ChevronUp, Clapperboard, Heart, Info, Play, Volume2, VolumeX } from 'lucide-vue-next'
import { api, errorMessage } from '@/lib/api'
import { detectCapabilities } from '@/lib/capabilities'
import { t } from '@/lib/i18n'
import { artworkUrl, gradientFor } from '@/lib/media'
import {
  installMediaActions,
  setMediaMetadata,
  setMediaPlaybackState,
  setMediaPosition,
} from '@/lib/media-session'
import { ADMIN_PATH } from '@/lib/runtime'
import type { Item, PlaybackDecision } from '@/lib/types'
import { useLibraryStore } from '@/stores/library'
import { usePlayerStore } from '@/stores/player'
import { useUiStore } from '@/stores/ui'

const libraryStore = useLibraryStore()
const music = usePlayerStore()
const ui = useUiStore()
const router = useRouter()

const items = ref<Item[]>([])
const total = ref(0)
const page = ref(1)
const loading = ref(true)
const loadingMore = ref(false)
const error = ref('')
const index = ref(0)
const videoEl = ref<HTMLVideoElement | null>(null)
const muted = ref(true)
const paused = ref(false)
const liked = ref<Set<string>>(new Set())
const progress = ref(0)
const decision = ref<PlaybackDecision | null>(null)
const playError = ref('')
const likeBusy = ref(false)

let hls: Hls | null = null
let lastNav = 0
let touchStartY = 0
let touchStartX = 0
let lastTap = 0
let lastTouchLikeAt = 0
let requestSeq = 0
let loadSeq = 0
let disposeMediaActions: (() => void) | null = null

const current = computed<Item | null>(() => items.value[index.value] || null)
const ambient = computed(() => gradientFor(current.value?.title || 'solune'))
const hasLibrary = computed(() => !!libraryStore.byKind['short_video'])
const hasMore = computed(() => items.value.length < total.value)

function destroyMedia() {
  if (hls) {
    hls.destroy()
    hls = null
  }
  const el = videoEl.value
  if (el) {
    el.pause()
    el.removeAttribute('src')
    el.load()
  }
}

function clearMediaSession() {
  disposeMediaActions?.()
  disposeMediaActions = null
  setMediaMetadata(null)
  setMediaPlaybackState('none')
  setMediaPosition(null)
}

function clampSeek(target: number): number {
  const el = videoEl.value
  if (!el) return 0
  const max = Number.isFinite(el.duration) && el.duration > 0 ? el.duration : Number.POSITIVE_INFINITY
  return Math.max(0, Math.min(max, target))
}

function seekBy(delta: number) {
  const el = videoEl.value
  if (!el) return
  el.currentTime = clampSeek((el.currentTime || 0) + delta)
  syncMediaState()
}

function syncMediaState() {
  const el = videoEl.value
  if (!el) return
  setMediaPlaybackState(el.paused ? 'paused' : 'playing')
  if (Number.isFinite(el.duration) && el.duration > 0) {
    setMediaPosition({ duration: el.duration, position: el.currentTime || 0, rate: 1 })
  }
}

function setupMediaSession(item: Item) {
  disposeMediaActions?.()
  setMediaMetadata({
    title: item.title,
    artist: item.extra?.author || t('拾光'),
    album: t('短视频'),
    artwork: artworkUrl(item.poster) || null,
  })
  disposeMediaActions = installMediaActions({
    play: () => {
      const el = videoEl.value
      if (el && el.paused) void el.play().catch(() => undefined)
    },
    pause: () => videoEl.value?.pause(),
    stop: () => {
      const el = videoEl.value
      if (!el) return
      el.pause()
      el.currentTime = 0
      syncMediaState()
    },
    nexttrack: () => void next(),
    previoustrack: () => prev(),
    seekto: (details) => {
      const el = videoEl.value
      if (!el || typeof details.seekTime !== 'number' || !Number.isFinite(details.seekTime)) return
      el.currentTime = clampSeek(details.seekTime)
      syncMediaState()
    },
    seekbackward: (details) => {
      const offset = typeof details.seekOffset === 'number' && details.seekOffset > 0 ? details.seekOffset : 10
      seekBy(-offset)
    },
    seekforward: (details) => {
      const offset = typeof details.seekOffset === 'number' && details.seekOffset > 0 ? details.seekOffset : 10
      seekBy(offset)
    },
  })
}

function onVideoPlay() {
  paused.value = false
  syncMediaState()
}

function onVideoPause() {
  paused.value = true
  syncMediaState()
}

/** Report progress/stop the active transcode session before switching items or leaving. */
function finishCurrentPlayback(finished = false) {
  const d = decision.value
  if (!d) return
  decision.value = null
  const el = videoEl.value
  const position = el ? Math.round((el.currentTime || 0) * 1000) : 0
  if (position > 500 || finished) {
    api('/playback/progress', {
      method: 'POST',
      body: {
        itemId: d.itemId,
        fileId: d.fileId,
        positionMs: position,
        durationMs: d.source.durationMs,
        finished,
      },
    }).catch(() => undefined)
  }
  if (d.playbackId) {
    api(`/playback/sessions/${d.playbackId}/stop`, { method: 'POST' }).catch(() => undefined)
  }
}

async function activate(target: number) {
  if (target < 0 || target >= items.value.length) return
  finishCurrentPlayback(false)
  const seq = ++requestSeq
  destroyMedia()
  clearMediaSession()
  index.value = target
  progress.value = 0
  paused.value = false
  playError.value = ''
  decision.value = null
  const item = items.value[target]
  try {
    const d = await api<PlaybackDecision>('/playback/decide', {
      method: 'POST',
      body: { itemId: item.id, capabilities: detectCapabilities(), preferences: {} },
    })
    if (seq !== requestSeq || index.value !== target) {
      if (d.playbackId) {
        api(`/playback/sessions/${d.playbackId}/stop`, { method: 'POST' }).catch(() => undefined)
      }
      return
    }
    decision.value = d
    await nextTick()
    const el = videoEl.value
    if (!el) {
      decision.value = null
      if (d.playbackId) {
        api(`/playback/sessions/${d.playbackId}/stop`, { method: 'POST' }).catch(() => undefined)
      }
      return
    }
    setupMediaSession(item)
    if (d.mode === 'direct') {
      el.src = d.url
    } else if (Hls.isSupported()) {
      hls = new Hls({ maxBufferLength: 20 })
      const hlsEvents = (Hls as any).Events
      if (hlsEvents?.ERROR && typeof (hls as any).on === 'function') {
        ;(hls as any).on(hlsEvents.ERROR, (_event: unknown, data: any) => {
          if (data?.fatal) onVideoError()
        })
      }
      hls.loadSource(d.url)
      hls.attachMedia(el)
    } else {
      el.src = d.url
    }
    el.muted = muted.value
    try {
      await el.play()
      if (seq !== requestSeq || index.value !== target) return
      paused.value = false
    } catch {
      if (seq === requestSeq && index.value === target) paused.value = true
    }
    if (seq !== requestSeq || index.value !== target) return
    syncMediaState()
  } catch (e) {
    if (seq === requestSeq) {
      playError.value = errorMessage(e)
      ui.toast(playError.value, 'error')
    }
  }
}

async function load() {
  const seq = ++loadSeq
  loading.value = true
  loadingMore.value = false
  error.value = ''
  try {
    if (!libraryStore.loaded) await libraryStore.load()
    if (seq !== loadSeq) return
    const lib = libraryStore.byKind['short_video']
    if (!lib) {
      items.value = []
      total.value = 0
      loading.value = false
      return
    }
    const res = await api(`/libraries/${lib.id}/items`, { query: { sort: 'recent', page_size: 60 } })
    if (seq !== loadSeq) return
    items.value = res.items || []
    total.value = res.total ?? items.value.length
    page.value = 1
    try {
      const fav = await api<{ items?: Item[] }>('/me/favorites', { query: { page_size: 100 } })
      if (seq !== loadSeq) return
      const favIds = new Set((fav.items || []).map((entry) => entry.id))
      liked.value = new Set(items.value.filter((entry) => favIds.has(entry.id)).map((entry) => entry.id))
    } catch {
      /* favorites are optional for the first paint */
    }
    if (seq !== loadSeq) return
    loading.value = false
    await nextTick()
    if (seq !== loadSeq) return
    await activate(0)
  } catch (e) {
    if (seq !== loadSeq) return
    error.value = errorMessage(e)
    loading.value = false
  }
}

async function loadMore(): Promise<boolean> {
  const lib = libraryStore.byKind['short_video']
  if (!lib || loadingMore.value || !hasMore.value) return false
  const seq = loadSeq
  loadingMore.value = true
  try {
    const nextPage = page.value + 1
    const res = await api(`/libraries/${lib.id}/items`, {
      query: { sort: 'recent', page: nextPage, page_size: 60 },
    })
    if (seq !== loadSeq) return false
    const existing = new Set(items.value.map((entry) => entry.id))
    const incoming = (res.items || []).filter((entry: Item) => !existing.has(entry.id))
    items.value = [...items.value, ...incoming]
    total.value = res.total ?? items.value.length
    page.value = nextPage
    if (!incoming.length) {
      total.value = items.value.length
      return false
    }
    return true
  } catch (e) {
    if (seq !== loadSeq) return false
    ui.toast(errorMessage(e), 'error')
    return false
  } finally {
    if (seq === loadSeq) loadingMore.value = false
  }
}

onMounted(() => {
  music.pause()
  window.addEventListener('keydown', onKeydown)
  void load()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  loadSeq += 1
  requestSeq += 1
  loadingMore.value = false
  finishCurrentPlayback(false)
  destroyMedia()
  clearMediaSession()
})

watch(muted, (value) => {
  if (videoEl.value) videoEl.value.muted = value
})

async function next() {
  if (index.value + 1 < items.value.length) {
    await activate(index.value + 1)
    return
  }
  if (hasMore.value) {
    const added = await loadMore()
    if (added && index.value + 1 < items.value.length) await activate(index.value + 1)
  }
}
function prev() {
  if (index.value > 0) void activate(index.value - 1)
}
async function onEnded() {
  finishCurrentPlayback(true)
  if (index.value + 1 < items.value.length) {
    await activate(index.value + 1)
    return
  }
  if (hasMore.value) {
    const added = await loadMore()
    if (added && index.value + 1 < items.value.length) {
      await activate(index.value + 1)
      return
    }
  }
  await activate(0)
}
function togglePlay() {
  const el = videoEl.value
  if (!el) return
  if (el.paused) void el.play().catch(() => undefined)
  else el.pause()
}
function onVideoError() {
  if (!current.value || playError.value) return
  playError.value = t('视频加载失败，请检查媒体文件后重试')
  ui.toast(playError.value, 'error')
}
function toggleMute() {
  muted.value = !muted.value
}
function onTime() {
  const el = videoEl.value
  if (!el) return
  if (el.duration > 0) {
    progress.value = Math.min(1, el.currentTime / el.duration)
    setMediaPosition({ duration: el.duration, position: el.currentTime || 0, rate: 1 })
  }
}
async function like(item: Item | null) {
  if (!item || likeBusy.value) return
  likeBusy.value = true
  const active = liked.value.has(item.id)
  const nextSet = new Set(liked.value)
  try {
    await api(`/items/${item.id}/favorite`, { method: active ? 'DELETE' : 'POST' })
    if (active) nextSet.delete(item.id)
    else nextSet.add(item.id)
    liked.value = nextSet
    ui.toast(active ? t('已取消收藏') : t('已收藏'), 'success', 1600)
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    likeBusy.value = false
  }
}

function onWheel(event: WheelEvent) {
  if (Math.abs(event.deltaY) < 24) return
  const now = Date.now()
  if (now - lastNav < 650) return
  lastNav = now
  if (event.deltaY > 0) void next()
  else prev()
}

function onTouchStart(event: TouchEvent) {
  touchStartX = event.touches[0]?.clientX ?? 0
  touchStartY = event.touches[0]?.clientY ?? 0
}

function onTouchEnd(event: TouchEvent) {
  const target = event.target instanceof Element ? event.target : null
  if (target?.closest('button, a, input, select, textarea, label')) {
    lastTap = 0
    return
  }
  const touch = event.changedTouches[0]
  if (!touch) return
  const dx = touch.clientX - touchStartX
  const dy = touch.clientY - touchStartY
  if (Math.abs(dy) > 56 && Math.abs(dy) > Math.abs(dx)) {
    if (dy < 0) void next()
    else prev()
    return
  }
  if (Math.abs(dx) < 12 && Math.abs(dy) < 12) {
    const now = Date.now()
    if (now - lastTap < 320) {
      lastTap = 0
      lastTouchLikeAt = now
      void like(current.value)
    } else {
      lastTap = now
    }
  }
}

function onDoubleClick() {
  if (Date.now() - lastTouchLikeAt < 600) return
  void like(current.value)
}

function onKeydown(event: KeyboardEvent) {
  if (event.repeat || event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return
  if (event.isComposing || event.keyCode === 229) return
  const target = event.target instanceof Element ? event.target : null
  if (target?.closest('input, textarea, select, button, a, label, [role="button"], [contenteditable="true"]')) {
    return
  }
  if (ui.paletteOpen || document.querySelector('[role="dialog"]')) return
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    void next()
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    prev()
  } else if (event.key.toLowerCase() === 'm') {
    toggleMute()
  } else if (event.key === ' ') {
    event.preventDefault()
    togglePlay()
  }
}

function retry() {
  void load()
}
</script>

<template>
  <div class="shorts-page" @wheel.prevent="onWheel" @touchstart.passive="onTouchStart" @touchend.passive="onTouchEnd">
    <div class="shorts-ambient" :style="{ background: ambient }"></div>

    <div v-if="loading" class="shorts-state">
      <span class="spinner"></span>
      <p>{{ t('正在准备短视频流…') }}</p>
    </div>

    <div v-else-if="error" class="shorts-state">
      <h2>{{ t('加载失败') }}</h2>
      <p>{{ error }}</p>
      <button class="btn btn-primary btn-sm" type="button" @click="retry">{{ t('重试') }}</button>
    </div>

    <div v-else-if="!hasLibrary" class="shorts-state glass">
      <span class="shorts-state__icon"><Clapperboard :size="26" /></span>
      <h2>{{ t('还没有短视频库') }}</h2>
      <p>{{ t('前往管理后台新建一个类型为「短视频」的媒体库，竖屏视频会自动出现在这里。') }}</p>
      <a class="btn btn-primary btn-sm" :href="ADMIN_PATH">{{ t('前往管理后台') }}</a>
    </div>

    <div v-else-if="!items.length" class="shorts-state glass">
      <span class="shorts-state__icon"><Clapperboard :size="26" /></span>
      <h2>{{ t('短视频库还是空的') }}</h2>
      <p>{{ t('把竖屏视频放进短视频库目录，然后在管理侧点击扫描。') }}</p>
      <button class="btn btn-ghost btn-sm" type="button" @click="load">{{ t('刷新') }}</button>
    </div>

    <template v-else-if="current">
      <div class="shorts-stage">
        <video
          ref="videoEl"
          class="shorts-video"
          playsinline
          preload="auto"
          @click="togglePlay"
          @dblclick="onDoubleClick"
          @ended="onEnded"
          @timeupdate="onTime"
          @play="onVideoPlay"
          @pause="onVideoPause"
          @error="onVideoError"
        ></video>
        <div class="shorts-shade"></div>

        <button v-if="paused" class="shorts-bigplay" type="button" :aria-label="t('播放')" @click="togglePlay">
          <Play :size="30" fill="currentColor" stroke-width="0" />
        </button>

        <header class="shorts-top">
          <span class="shorts-badge"><Clapperboard :size="13" /> {{ t('短视频') }}</span>
          <span class="shorts-index">{{ index + 1 }} / {{ items.length }}</span>
        </header>

        <div class="shorts-rail">
          <button class="rail-btn" :class="{ on: liked.has(current.id) }" type="button" :aria-label="liked.has(current.id) ? t('取消收藏') : t('收藏')" @click="like(current)">
            <Heart :size="24" :fill="liked.has(current.id) ? 'currentColor' : 'none'" />
            <span>{{ liked.has(current.id) ? t('已收藏') : t('收藏') }}</span>
          </button>
          <button class="rail-btn" type="button" :aria-label="muted ? t('取消静音') : t('静音')" @click="toggleMute">
            <VolumeX v-if="muted" :size="22" />
            <Volume2 v-else :size="22" />
            <span>{{ muted ? t('已静音') : t('有声') }}</span>
          </button>
          <button class="rail-btn" type="button" :aria-label="t('查看详情')" @click="router.push(`/item/${current.id}`)">
            <Info :size="22" />
            <span>{{ t('详情') }}</span>
          </button>
        </div>

        <div class="shorts-meta">
          <span class="shorts-author">@{{ current.extra?.author || t('拾光') }}</span>
          <h2 class="shorts-title">{{ current.title }}</h2>
          <p v-if="current.overview" class="clamp-2">{{ current.overview }}</p>
        </div>

        <div class="shorts-progress"><span :style="{ width: `${progress * 100}%` }"></span></div>
        <div v-if="playError" class="shorts-play-error glass" role="alert">
          <strong>{{ t('无法播放') }}</strong>
          <span>{{ playError }}</span>
          <button class="btn btn-primary btn-sm" type="button" @click="activate(index)">{{ t('重试') }}</button>
        </div>
      </div>

      <div class="shorts-nav">
        <button type="button" :disabled="index === 0" :aria-label="t('上一条')" @click="prev"><ChevronUp :size="20" /></button>
        <button type="button" :disabled="index >= items.length - 1 && !hasMore" :aria-label="t('下一条')" @click="next"><ChevronDown :size="20" /></button>
      </div>
      <p class="shorts-tip hide-m">{{ t('滚轮 / ↑↓ 切换 · 双击收藏 · M 静音') }}</p>
    </template>
  </div>
</template>

<style scoped>
.shorts-page {
  position: relative;
  height: calc(100dvh - var(--sol-topbar-h) - 6px);
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 22px;
  overflow: hidden;
  overscroll-behavior: contain;
}
.shorts-ambient {
  position: absolute;
  inset: 0;
  opacity: 0.3;
  filter: blur(120px) saturate(130%);
  transform: scale(1.25);
  pointer-events: none;
  transition: background 0.6s;
}
.shorts-state {
  position: relative;
  z-index: 2;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 44px 30px;
  border-radius: 26px;
  text-align: center;
  color: var(--sol-text);
}
.shorts-state__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 60px;
  height: 60px;
  border-radius: 20px;
  color: var(--sol-gold);
  background: rgba(246, 182, 75, 0.12);
  border: 1px solid rgba(246, 182, 75, 0.24);
}
.shorts-state h2 {
  font-size: 20px;
}
.shorts-state p {
  max-width: 380px;
  font-size: 13.5px;
  line-height: 1.75;
  color: var(--sol-text-2);
  margin-bottom: 8px;
}
.spinner {
  width: 38px;
  height: 38px;
  border-radius: 50%;
  border: 3px solid rgba(255, 255, 255, 0.14);
  border-top-color: var(--sol-gold);
  animation: sol-spin 0.9s linear infinite;
}

.shorts-stage {
  position: relative;
  height: calc(100% - 22px);
  max-height: 920px;
  aspect-ratio: 9 / 16;
  max-width: min(100vw, 540px);
  border-radius: 26px;
  overflow: hidden;
  background: #000;
  box-shadow:
    0 34px 90px -26px rgba(0, 0, 0, 0.92),
    0 0 0 1px rgba(255, 255, 255, 0.1);
  user-select: none;
  touch-action: none;
}
.shorts-video {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  background: #000;
}
.shorts-shade {
  position: absolute;
  inset: 0;
  background: linear-gradient(180deg, rgba(0, 0, 0, 0.42) 0%, transparent 17%, transparent 56%, rgba(0, 0, 0, 0.84) 100%);
  pointer-events: none;
}
.shorts-bigplay {
  position: absolute;
  left: 50%;
  top: 50%;
  transform: translate(-50%, -50%);
  z-index: 3;
  display: grid;
  place-items: center;
  width: 76px;
  height: 76px;
  padding-left: 4px;
  border-radius: 50%;
  color: #1a1206;
  background: rgba(246, 182, 75, 0.94);
  box-shadow: 0 20px 50px -14px rgba(0, 0, 0, 0.75);
}
.shorts-top {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 18px;
  pointer-events: none;
}
.shorts-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 28px;
  padding: 0 12px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  color: #fff;
  background: rgba(10, 12, 22, 0.5);
  border: 1px solid rgba(255, 255, 255, 0.16);
  backdrop-filter: blur(12px);
}
.shorts-index {
  font-size: 12px;
  color: rgba(255, 255, 255, 0.78);
  font-variant-numeric: tabular-nums;
}
.shorts-rail {
  position: absolute;
  right: 14px;
  bottom: 116px;
  z-index: 3;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 16px;
}
.rail-btn {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  width: 54px;
  color: #fff;
  font-size: 10.5px;
  text-shadow: 0 2px 8px rgba(0, 0, 0, 0.6);
  transition: transform 0.2s;
}
.rail-btn svg {
  width: 42px;
  height: 42px;
  padding: 9px;
  border-radius: 50%;
  background: rgba(14, 17, 30, 0.55);
  border: 1px solid rgba(255, 255, 255, 0.16);
  backdrop-filter: blur(12px);
}
.rail-btn:hover {
  transform: scale(1.06);
}
.rail-btn.on {
  color: var(--sol-gold-soft);
}
.rail-btn.on svg {
  color: var(--sol-gold-soft);
  border-color: rgba(246, 182, 75, 0.5);
  background: rgba(246, 182, 75, 0.18);
}
.shorts-meta {
  position: absolute;
  left: 0;
  right: 68px;
  bottom: 30px;
  z-index: 2;
  padding: 0 18px;
  display: grid;
  gap: 6px;
  pointer-events: none;
}
.shorts-author {
  font-size: 14px;
  font-weight: 700;
  color: var(--sol-gold-soft);
}
.shorts-title {
  font-size: 19px;
  font-weight: 700;
  line-height: 1.35;
  color: #fff;
  text-shadow: 0 4px 18px rgba(0, 0, 0, 0.55);
}
.shorts-meta p {
  font-size: 12.5px;
  line-height: 1.6;
  color: rgba(255, 255, 255, 0.76);
}
.shorts-progress {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 3;
  height: 3px;
  background: rgba(255, 255, 255, 0.2);
}
.shorts-progress span {
  display: block;
  height: 100%;
  background: var(--sol-gold-grad);
  transition: width 0.15s linear;
}
.shorts-nav {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.shorts-nav button {
  display: grid;
  place-items: center;
  width: 42px;
  height: 42px;
  border-radius: 50%;
  color: #fff;
  background: var(--sol-surface-2);
  border: 1px solid var(--sol-border);
  transition: all 0.2s;
}
.shorts-nav button:hover:not(:disabled) {
  background: var(--sol-surface-3);
  transform: translateY(-1px);
}
.shorts-nav button:disabled {
  opacity: 0.3;
  cursor: default;
}
.shorts-tip {
  position: absolute;
  right: 26px;
  bottom: 22px;
  font-size: 11.5px;
  color: var(--sol-text-3);
  letter-spacing: 0.03em;
}
.shorts-play-error {
  position: absolute;
  left: 50%;
  top: 50%;
  z-index: 6;
  transform: translate(-50%, -50%);
  width: min(82%, 300px);
  padding: 18px 16px;
  border-radius: 18px;
  display: grid;
  justify-items: center;
  gap: 8px;
  text-align: center;
  color: var(--sol-text);
  background: rgba(12, 15, 28, 0.9);
}
.shorts-play-error strong {
  font-size: 15px;
}
.shorts-play-error span {
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--sol-text-2);
  word-break: break-word;
}

@media (max-width: 1023px) {
  .shorts-page {
    height: calc(
      100dvh - var(--sol-topbar-h) - env(safe-area-inset-top) - var(--sol-tabbar-h) -
        env(safe-area-inset-bottom)
    );
    gap: 0;
    margin-top: 0;
  }
  .shorts-stage {
    height: 100%;
    width: 100%;
    max-width: none;
    aspect-ratio: auto;
    border-radius: 0;
    box-shadow: none;
  }
  .shorts-nav,
  .shorts-tip {
    display: none;
  }
  .shorts-state {
    margin: 18px;
  }
  .shorts-page:has(.shorts-state) {
    padding: 16px;
  }
}
</style>
