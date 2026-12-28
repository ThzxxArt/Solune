<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Artplayer from 'artplayer'
import Hls from 'hls.js'
import {
  ArrowLeft,
  Cast,
  Check,
  Copy,
  Crown,
  Info,
  Languages,
  Loader2,
  MessageSquare,
  RotateCcw,
  Scissors,
  Send,
  SkipForward,
  Subtitles,
  Sun,
  Users,
  Volume2,
  X,
  Zap,
} from 'lucide-vue-next'
import { api, errorMessage } from '@/lib/api'
import { copyText } from '@/lib/clipboard'
import { t, locale } from '@/lib/i18n'
import { canUseAss, createAssRenderer, type AssRendererHandle } from '@/lib/ass'
import { BASE_PATH } from '@/lib/runtime'
import { detectCapabilities } from '@/lib/capabilities'
import {
  DanmakuRenderer,
  loadDanmakuSettings,
  saveDanmakuSettings,
  type DanmakuComment,
  type DanmakuSettings,
} from '@/lib/danmaku'
import { artworkUrl, formatDuration, topKind } from '@/lib/media'
import {
  installMediaActions,
  setMediaMetadata,
  setMediaPlaybackState,
  setMediaPosition,
} from '@/lib/media-session'
import type { Item, PartySync, PlaybackDecision, SkipMark, SkipMarkSuggestion, SkipMarks } from '@/lib/types'
import { useAuthStore } from '@/stores/auth'
import { useLibraryStore } from '@/stores/library'
import { usePartyStore } from '@/stores/party'
import { usePlayerStore } from '@/stores/player'
import { useUiStore } from '@/stores/ui'

const route = useRoute()
const router = useRouter()
const ui = useUiStore()
const libraryStore = useLibraryStore()
const auth = useAuthStore()
const party = usePartyStore()
const music = usePlayerStore()

const stageEl = ref<HTMLDivElement | null>(null)
const item = ref<Item | null>(null)
const decision = ref<PlaybackDecision | null>(null)
const loading = ref(true)
const error = ref('')
const showInfo = ref(false)
const showSubs = ref(false)
const showSkip = ref(false)
const showParty = ref(false)
const activeSub = ref('off')
const assActive = ref(false)
const collectionId = ref('')
const collectionQueue = ref<Item[]>([])
const collectionIndex = ref(-1)
const controlsVisible = ref(true)
const playbackTime = ref(0)
const playbackDuration = ref(0)
const chatDraft = ref('')
const chatList = ref<HTMLDivElement | null>(null)
const copyState = ref(false)
const partyBusy = ref(false)

// Skip marks (片头 / 片尾)
const marks = ref<SkipMarks | null>(null)
const marksTargetId = ref('')
const marksBusy = ref(false)
const marksDetecting = ref(false)
const activeSkip = ref<'intro' | 'outro' | null>(null)
const skipDismissed = ref({ intro: false, outro: false })
const pendingIntroStart = ref<number | null>(null)
const pendingOutroStart = ref<number | null>(null)
const effectiveMarks = computed(() => {
  const current = marks.value
  return {
    intro: current?.intro ?? current?.suggested?.intro ?? null,
    outro: current?.outro ?? current?.suggested?.outro ?? null,
  }
})

// Danmaku (弹幕)
const danmakuCanvas = ref<HTMLCanvasElement | null>(null)
const danmakuSettings = ref<DanmakuSettings>(loadDanmakuSettings())
const danmakuComments = ref<DanmakuComment[]>([])
const danmakuCount = ref(0)
const showDanmaku = ref(false)
const danmakuLoading = ref(false)
const danmakuError = ref('')
let danmakuRenderer: DanmakuRenderer | null = null
let danmakuLoadedId = ''

// Casting (DLNA)
const showCast = ref(false)
const castDevices = ref<any[]>([])
const castLoading = ref(false)
const castBusy = ref('')
const castControlBusy = ref(false)
const activeCast = ref<{ itemId: string; deviceId: string; name: string; paused: boolean } | null>(null)

// Quality profiles (backend `/playback/profiles` merged with transcode.profile plugins)
const profiles = ref<{ id: string; label: string; description?: string; maxHeight?: number; maxrateKbps?: number }[]>([])
const quality = ref(
  (() => {
    try {
      return localStorage.getItem('solune.quality') || 'auto'
    } catch {
      return 'auto'
    }
  })(),
)
let pendingResume: { itemId: string; seconds: number } | null = null

// Online subtitles + AI translation
const onlineSubQuery = ref('')
const onlineSubs = ref<any[]>([])
const onlineSubSearching = ref(false)
const onlineSubSearched = ref(false)
const onlineSubBusy = ref('')
const translateLang = ref('zh-Hans')
const translatingSub = ref(false)

// Touch gestures
const HUD_INITIAL = { visible: false, kind: 'bright' as 'bright' | 'volume' | 'seek' | 'speed', label: '' }
const hud = ref({ ...HUD_INITIAL })
const brightness = ref(1)

let art: InstanceType<typeof Artplayer> | null = null
let hls: Hls | null = null
let assHandle: AssRendererHandle | null = null
let assToken = 0
let progressTimer: number | undefined
let hideTimer: number | undefined
let hudTimer: number | undefined
let autoNextTimer: number | undefined
let loadSeq = 0
let marksSeq = 0
let danmakuSeq = 0
let onlineSubSeq = 0
let translateSeq = 0
let castSeq = 0
let castDevicesSeq = 0
let finished = false
let readyHandler: (() => void) | null = null
let playerReady = false
let lastPartySync: (PartySync & { itemId?: string }) | null = null
let partySyncReceivedAt = 0
let partySyncInitialElapsed = 0
let applyingRemoteTimer: number | undefined
let disposeMediaActions: (() => void) | null = null
const translatedUrls = new Set<string>()
let attachedVideo: HTMLVideoElement | null = null
let applyingRemote = false
let resyncTimer: number | undefined
let copyTimer: number | undefined
let touchGesture: {
  startX: number
  startY: number
  mode: 'none' | 'bright' | 'volume' | 'seek'
  startVolume: number
  startTime: number
  moved: boolean
  longTimer: number | null
  seekTarget: number
  rateBefore: number
  boosting: boolean
} | null = null

const kind = computed(() => topKind(item.value?.kind, item.value?.library?.kind))
const titleText = computed(() => {
  const current = item.value
  if (!current) return ''
  if (current.kind.endsWith('.episode') && current.series) return `${current.series.title} · ${current.title}`
  return current.title
})
const modeLabel = computed(() => {
  const mode = decision.value?.mode
  if (mode === 'direct') return t('直链播放')
  if (mode === 'remux') return t('重封装播放')
  if (mode === 'transcode') return t('实时转码')
  return ''
})
const durationForDisplay = computed(() => {
  if (playbackDuration.value > 0) return playbackDuration.value * 1000
  return decision.value?.source.durationMs || 0
})
const autoplayNext = computed(() => auth.user?.preferences?.autoplayNext !== false)
const collectionNext = computed<Item | null>(() => {
  if (!collectionId.value) return null
  for (let i = collectionIndex.value + 1; i < collectionQueue.value.length; i += 1) {
    return collectionQueue.value[i]
  }
  return null
})
const nextTarget = computed<Item | null>(() => decision.value?.next || collectionNext.value)
const nextIsEpisode = computed(() => !!decision.value?.next)
const nextLabel = computed(() => (nextIsEpisode.value ? t('下一集') : t('下一项')))
const inviteLink = computed(() => {
  const current = decision.value
  if (!current || !party.roomId) return ''
  return `${window.location.origin}${BASE_PATH}/play/${current.itemId}?party=${party.roomId}`
})
const brightnessStyle = computed(() => ({ opacity: Math.max(0, (1 - brightness.value) * 0.72) }))
const partyMessages = computed(() => party.chats)

function goBack() {
  if (window.history.length > 1) router.back()
  else router.push('/')
}

async function loadProfiles() {
  try {
    const res = await api<{ items: { id: string; label: string; description?: string }[] }>('/playback/profiles')
    if (res?.items?.length) profiles.value = res.items
  } catch {
    /* the selector falls back to built-in defaults below */
  }
  if (!profiles.value.length) {
    profiles.value = [
      { id: 'auto', label: '自动' },
      { id: '1080p', label: '1080p 高清' },
      { id: '720p', label: '720p 流畅' },
      { id: '480p', label: '480p 省流' },
    ]
  }
  if (!profiles.value.some((profile) => profile.id === quality.value)) quality.value = 'auto'
}

async function changeQuality(next: string) {
  if (!next || next === quality.value) return
  quality.value = next
  try {
    localStorage.setItem('solune.quality', next)
  } catch {
    /* ignore */
  }
  const current = decision.value
  const targetId = current?.itemId || String(route.params.itemId || '')
  if (!targetId) return
  const time = art ? Number(art.currentTime) || 0 : 0
  pendingResume = time > 1 ? { itemId: targetId, seconds: time } : null
  ui.toast(t('正在切换转码画质…'), 'info', 1400)
  await load(targetId, party.active)
}

async function report(final = false) {
  const d = decision.value
  const it = item.value
  const player = art
  if (!d || !it || !player) return
  const time = Number(player.currentTime) || 0
  const position = Math.max(0, Math.floor(time * 1000))
  const total = Number.isFinite(player.duration) && player.duration > 0 ? player.duration : (d.source.durationMs || 0) / 1000
  if (!final && position < 1000) return
  try {
    await api('/playback/progress', {
      method: 'POST',
      body: {
        itemId: it.id,
        fileId: d.fileId,
        positionMs: position,
        durationMs: Math.max(Math.round(total * 1000), d.source.durationMs || 0),
        finished: final ? true : finished,
      },
    })
  } catch {
    /* progress sync is best-effort */
  }
}

async function stopSession() {
  const d = decision.value
  if (d?.playbackId) {
    const id = d.playbackId
    decision.value = null
    api(`/playback/sessions/${id}/stop`, { method: 'POST' }).catch(() => undefined)
  }
}

function detachVideoListeners() {
  if (!attachedVideo) return
  attachedVideo.removeEventListener('play', onVideoPlay)
  attachedVideo.removeEventListener('pause', onVideoPause)
  attachedVideo.removeEventListener('seeked', onVideoSeeked)
  attachedVideo.removeEventListener('error', onVideoError)
  attachedVideo = null
}

function onVideoError() {
  if (loading.value || error.value) return
  const text = t('视频加载失败，请检查媒体文件后重试')
  error.value = text
  if (progressTimer) {
    window.clearInterval(progressTimer)
    progressTimer = undefined
  }
  try {
    art?.video?.pause()
  } catch {
    /* ignore */
  }
  ui.toast(text, 'error')
}

function destroyAss() {
  assToken += 1
  const handle = assHandle
  assHandle = null
  assActive.value = false
  if (handle) void handle.destroy()
}

function setupVideoMediaSession() {
  disposeMediaActions?.()
  disposeMediaActions = null
  const current = item.value
  if (!current) return
  const isEpisode = current.kind.endsWith('.episode') || !!current.series
  const seriesTitle = current.series?.title || ''
  setMediaMetadata({
    title: titleText.value || current.title,
    artist: isEpisode ? seriesTitle : t('Solune 拾光'),
    album: isEpisode && seriesTitle ? seriesTitle : t('视频'),
    artwork: artworkUrl(current.poster || current.series?.poster) || null,
  })
  const video = () => art?.video || null
  const seekBy = (delta: number) => {
    const el = video()
    if (!el) return
    const max = Number.isFinite(el.duration) && el.duration > 0 ? el.duration : Number.POSITIVE_INFINITY
    el.currentTime = Math.max(0, Math.min(max, (el.currentTime || 0) + delta))
  }
  disposeMediaActions = installMediaActions({
    play: () => {
      const el = video()
      if (el && el.paused) void el.play().catch(() => undefined)
    },
    pause: () => video()?.pause(),
    stop: () => {
      const el = video()
      if (!el) return
      el.pause()
      el.currentTime = 0
    },
    nexttrack: () => {
      if (nextTarget.value) playNext()
    },
    previoustrack: () => {
      const el = video()
      if (el) el.currentTime = 0
    },
    seekto: (details) => {
      const el = video()
      if (!el || typeof details.seekTime !== 'number' || !Number.isFinite(details.seekTime)) return
      const max = Number.isFinite(el.duration) && el.duration > 0 ? el.duration : Number.POSITIVE_INFINITY
      el.currentTime = Math.max(0, Math.min(max, details.seekTime))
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

function destroyPlayer() {
  destroyAss()
  disposeMediaActions?.()
  disposeMediaActions = null
  for (const url of translatedUrls) URL.revokeObjectURL(url)
  translatedUrls.clear()
  setMediaMetadata(null)
  setMediaPlaybackState('none')
  setMediaPosition(null)
  if (progressTimer) {
    window.clearInterval(progressTimer)
    progressTimer = undefined
  }
  danmakuRenderer?.stop()
  if (readyHandler && art) {
    try {
      art.off('ready', readyHandler)
    } catch {
      /* ignore */
    }
  }
  readyHandler = null
  playerReady = false
  if (applyingRemoteTimer) {
    window.clearTimeout(applyingRemoteTimer)
    applyingRemoteTimer = undefined
  }
  applyingRemote = false
  detachVideoListeners()
  if (hls) {
    hls.destroy()
    hls = null
  }
  if (art) {
    try {
      art.destroy(false)
    } catch {
      /* ignore */
    }
    art = null
  }
}

/* ------------------------------------------------------------------------- */
/* Subtitles                                                                 */
/* ------------------------------------------------------------------------- */

function attachVttTrack(video: HTMLVideoElement, sub: { title: string; language?: string; url: string }) {
  const track = document.createElement('track')
  track.kind = 'subtitles'
  track.label = sub.title
  track.srclang = (sub.language || 'zh').slice(0, 2)
  track.src = sub.url
  track.default = true
  track.dataset.solune = '1'
  video.appendChild(track)
  try {
    ;(track as any).track.mode = 'showing'
  } catch {
    /* ignore */
  }
}

function applySubtitle(id: string) {
  destroyAss()
  activeSub.value = id
  const player = art
  if (!player) return
  const video = player.video
  video.querySelectorAll('track[data-solune]').forEach((node) => node.remove())
  if (id === 'off' || !decision.value) return
  const sub = decision.value.subtitles.find((s) => s.id === id)
  if (!sub) return
  if (sub.ass && sub.assUrl && canUseAss()) {
    const token = assToken
    assActive.value = true
    void createAssRenderer(video, { subUrl: sub.assUrl })
      .then((handle) => {
        if (token !== assToken || activeSub.value !== id) {
          void handle.destroy()
          return
        }
        assHandle = handle
      })
      .catch(() => {
        if (token !== assToken) return
        assActive.value = false
        attachVttTrack(video, sub)
        ui.toast(t('ASS 特效字幕加载失败，已回退为标准字幕'), 'info', 2200)
      })
    return
  }
  attachVttTrack(video, sub)
}

/* ------------------------------------------------------------------------- */
/* 一起看 (Watch Party)                                                      */
/* ------------------------------------------------------------------------- */

function applyPendingPartySync() {
  const sync = lastPartySync
  if (!sync || party.isHost || !art || !playerReady) return
  if (sync.itemId && item.value && sync.itemId !== item.value.id) return
  const video = art.video
  if (!video) return
  applyingRemote = true
  if (applyingRemoteTimer) window.clearTimeout(applyingRemoteTimer)
  // Prefer an elapsed value derived from the server's `at` timestamp when both clocks are
  // reasonably aligned, and fall back to local receipt time when the clocks skew apart.
  const localElapsed = Math.max(0, Date.now() - partySyncReceivedAt)
  const elapsed = partySyncInitialElapsed + localElapsed
  const target = (sync.positionMs + (sync.paused ? 0 : elapsed)) / 1000
  if (sync.paused) {
    if (!video.paused) video.pause()
  } else if (video.paused) {
    video.play().catch(() => undefined)
  }
  const duration = Number(video.duration)
  if (Number.isFinite(duration) && duration > 0) {
    if (Math.abs((Number(art.currentTime) || 0) - target) > 1.5) {
      try {
        art.currentTime = target
      } catch {
        video.currentTime = target
      }
    }
  } else if (target > 0) {
    try {
      art.currentTime = target
    } catch {
      video.currentTime = target
    }
  }
  applyingRemoteTimer = window.setTimeout(() => {
    applyingRemoteTimer = undefined
    applyingRemote = false
  }, 300)
}

function applyPartySync(sync: PartySync & { itemId?: string }) {
  lastPartySync = sync
  const receivedAt = Date.now()
  partySyncReceivedAt = receivedAt
  const serverAt = Number(sync.at)
  partySyncInitialElapsed =
    Number.isFinite(serverAt) && Math.abs(serverAt - receivedAt) <= 30_000
      ? Math.max(0, receivedAt - serverAt)
      : 0
  if (sync.itemId && item.value && sync.itemId !== item.value.id) {
    void router.replace(`/play/${sync.itemId}?party=${party.roomId}`)
    return
  }
  if (party.isHost || !art || !playerReady) return
  applyPendingPartySync()
}

function queueGuestResync() {
  if (resyncTimer) window.clearTimeout(resyncTimer)
  resyncTimer = window.setTimeout(() => {
    if (party.active && !party.isHost && !applyingRemote) party.requestSync()
  }, 180)
}

function cancelAutoNext() {
  if (!autoNextTimer) return
  window.clearTimeout(autoNextTimer)
  autoNextTimer = undefined
}

function clearFinishedWhenBeforeEnd() {
  const video = art?.video
  if (!finished || !video) return
  const duration = Number(video.duration)
  if (Number.isFinite(duration) && duration > 0 && (Number(art?.currentTime) || 0) < duration - 0.5) {
    finished = false
  }
}

function onVideoPlay() {
  if (!art) return
  clearFinishedWhenBeforeEnd()
  cancelAutoNext()
  setMediaPlaybackState('playing')
  if (party.active && party.isHost) party.sendControl('play', (art.currentTime || 0) * 1000)
  else if (party.active && !party.isHost && !applyingRemote) queueGuestResync()
}

function onVideoPause() {
  if (!art) return
  setMediaPlaybackState('paused')
  // Report the paused position once; the periodic progress timer only runs while playing.
  if (!finished) void report(false)
  if (party.active && party.isHost) {
    if (!finished) party.sendControl('pause', (art.currentTime || 0) * 1000)
  } else if (party.active && !party.isHost && !applyingRemote && !finished) {
    queueGuestResync()
  }
}

function onVideoSeeked() {
  if (!art) return
  clearFinishedWhenBeforeEnd()
  cancelAutoNext()
  if (party.active && party.isHost) party.sendControl('seek', (art.currentTime || 0) * 1000)
  else if (party.active && !party.isHost && !applyingRemote) queueGuestResync()
}

async function toggleParty() {
  if (party.active) {
    showParty.value = !showParty.value
    return
  }
  const d = decision.value
  if (!d) return
  partyBusy.value = true
  try {
    showInfo.value = false
    showSubs.value = false
    showSkip.value = false
    party.setSyncHandler(applyPartySync)
    const roomId = await party.create(d.itemId, auth.user?.id || '')
    if (!roomId || !party.active) return
    showParty.value = true
    ui.toast(t('放映厅 {roomId} 已创建，把链接发给朋友一起看吧', { roomId }), 'success', 3200)
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    partyBusy.value = false
  }
}

function leaveParty(showToast = false, stripQuery = false) {
  const wasActive = party.active
  party.leave()
  lastPartySync = null
  partySyncReceivedAt = 0
  partySyncInitialElapsed = 0
  showParty.value = false
  chatDraft.value = ''
  if (stripQuery && typeof route.query.party === 'string') {
    const query = { ...route.query }
    delete query.party
    void router.replace({ path: route.path, query })
  }
  if (showToast && wasActive) ui.toast(t('已离开放映厅'), 'info', 1600)
}

watch(
  () => party.itemId,
  (next) => {
    if (!next || !party.active || route.name !== 'play') return
    const currentId = decision.value?.itemId || String(route.params.itemId || '')
    if (currentId && next !== currentId) {
      void router.replace(`/play/${next}?party=${encodeURIComponent(party.roomId)}`)
    }
  },
)

watch(
  () => party.active,
  (active) => {
    if (active) cancelAutoNext()
  },
)

watch(
  () => [party.active, party.lastError] as const,
  ([active, message]) => {
    if (active || !message || !showParty.value) return
    // A terminal WebSocket close clears the store room state; close the panel and surface why.
    showParty.value = false
    chatDraft.value = ''
    lastPartySync = null
    partySyncReceivedAt = 0
    partySyncInitialElapsed = 0
    ui.toast(message, 'error', 3200)
  },
)

async function setupPartyForItem(itemId: string) {
  if (party.active) return
  const seq = loadSeq
  party.setSyncHandler(applyPartySync)
  const code = typeof route.query.party === 'string' ? route.query.party.trim().toUpperCase() : ''
  if (!code || !auth.user) return
  try {
    const ok = await party.join(code, auth.user.id)
    if (seq !== loadSeq || route.name !== 'play') return
    if (!ok) {
      ui.toast(party.lastError || t('无法加入放映厅'), 'error')
      return
    }
    showParty.value = true
    ui.toast(t('已加入放映厅，播放节奏将跟随房主'), 'info', 2600)
    if (party.itemId && party.itemId !== itemId) {
      await router.replace(`/play/${party.itemId}?party=${party.roomId}`)
    }
  } catch (e) {
    if (seq !== loadSeq || route.name !== 'play') return
    party.leave()
    ui.toast(errorMessage(e) || t('无法加入放映厅'), 'error')
  }
}

async function copyInvite() {
  const link = inviteLink.value
  if (!link) return
  if (await copyText(link)) {
    copyState.value = true
    if (copyTimer) window.clearTimeout(copyTimer)
    copyTimer = window.setTimeout(() => (copyState.value = false), 1800)
    ui.toast(t('邀请链接已复制'), 'success', 1600)
  } else {
    ui.toast(t('复制失败，请手动复制链接'), 'error')
  }
}

async function sendChat() {
  const text = chatDraft.value.trim()
  if (!text || !party.connected) return
  party.sendChat(text)
  chatDraft.value = ''
  await nextTick()
  if (chatList.value) chatList.value.scrollTop = chatList.value.scrollHeight
}

watch(
  () => party.chats.length,
  async () => {
    await nextTick()
    if (chatList.value) chatList.value.scrollTop = chatList.value.scrollHeight
  },
)

/* ------------------------------------------------------------------------- */
/* 跳过片头 / 片尾                                                           */
/* ------------------------------------------------------------------------- */

async function loadMarks(itemId: string) {
  const seq = ++marksSeq
  activeSkip.value = null
  skipDismissed.value = { intro: false, outro: false }
  pendingIntroStart.value = null
  pendingOutroStart.value = null
  try {
    const res = await api<SkipMarks>(`/items/${itemId}/skip-marks`)
    if (seq !== marksSeq || item.value?.id !== itemId) return
    marks.value = res
    marksTargetId.value = res.targetId
    updateSkipWindow()
  } catch {
    if (seq !== marksSeq || item.value?.id !== itemId) return
    marks.value = null
    marksTargetId.value = ''
  }
}

function updateSkipWindow() {
  const ms = playbackTime.value * 1000
  const current = effectiveMarks.value
  if (!current.intro && !current.outro) {
    activeSkip.value = null
    return
  }
  const within = (mark: SkipMark | null) => !!mark && ms >= mark.startMs && ms < mark.endMs - 700
  if (within(current.intro)) {
    activeSkip.value = skipDismissed.value.intro ? null : 'intro'
  } else if (within(current.outro)) {
    activeSkip.value = skipDismissed.value.outro ? null : 'outro'
  } else {
    activeSkip.value = null
    if (!current.intro || ms < current.intro.startMs - 1200) skipDismissed.value.intro = false
    if (!current.outro || ms < current.outro.startMs - 1200) skipDismissed.value.outro = false
  }
}

function skipActive() {
  const target = activeSkip.value
  const mark = target ? effectiveMarks.value[target] : null
  if (!target || !mark || !art) return
  skipDismissed.value[target] = true
  activeSkip.value = null
  try {
    art.currentTime = mark.endMs / 1000
  } catch {
    art.video.currentTime = mark.endMs / 1000
  }
  ui.toast(target === 'intro' ? t('已跳过片头') : t('已跳过片尾'), 'info', 1600)
}

function adoptSuggestion(kindName: 'intro' | 'outro') {
  const suggestion = marks.value?.suggested?.[kindName]
  if (!suggestion) return
  void saveMark(kindName, suggestion.startMs, suggestion.endMs)
}

function suggestionText(suggestion: SkipMarkSuggestion): string {
  const source = suggestion.source === 'auto' ? t('自动探测') : t('同好推荐')
  const unit = suggestion.source === 'auto' ? t('集') : t('人')
  return `${source} ${formatDuration(suggestion.startMs)} – ${formatDuration(suggestion.endMs)} · ${suggestion.count} ${unit}`
}

/* ------------------------------------------------------------------------- */
/* 弹幕                                                                       */
/* ------------------------------------------------------------------------- */

function applyDanmakuSettings() {
  saveDanmakuSettings(danmakuSettings.value)
  danmakuRenderer?.setSettings({ ...danmakuSettings.value })
}

function toggleDanmakuSettings() {
  showDanmaku.value = !showDanmaku.value
  if (showDanmaku.value) {
    showSubs.value = false
    showSkip.value = false
    showInfo.value = false
    showCast.value = false
  }
}

async function loadDanmakuFor(itemId: string, force = false) {
  if (!itemId || (!force && danmakuLoadedId === itemId)) return
  const seq = ++danmakuSeq
  danmakuLoading.value = true
  danmakuError.value = ''
  try {
    const res = await api<{ comments: DanmakuComment[]; count: number }>(`/items/${itemId}/danmaku`)
    if (seq !== danmakuSeq || item.value?.id !== itemId) return
    danmakuLoadedId = itemId
    danmakuError.value = ''
    danmakuComments.value = res.comments || []
    danmakuCount.value = res.count ?? danmakuComments.value.length
    danmakuRenderer?.setComments(danmakuComments.value)
  } catch (e) {
    if (seq !== danmakuSeq || item.value?.id !== itemId) return
    danmakuError.value = errorMessage(e)
    danmakuComments.value = []
    danmakuCount.value = 0
    danmakuRenderer?.setComments([])
    danmakuRenderer?.clear()
  } finally {
    if (seq === danmakuSeq) danmakuLoading.value = false
  }
}

/* ------------------------------------------------------------------------- */
/* 投屏（DLNA）                                                              */
/* ------------------------------------------------------------------------- */

async function toggleCast() {
  showCast.value = !showCast.value
  if (showCast.value) {
    showSubs.value = false
    showSkip.value = false
    showInfo.value = false
    showDanmaku.value = false
    await loadCastDevices()
  }
}

async function loadCastDevices(refresh = false) {
  const seq = ++castDevicesSeq
  castLoading.value = true
  try {
    const res = await api<{ items: any[] }>('/cast/devices', { query: refresh ? { refresh: 'true' } : undefined })
    if (seq !== castDevicesSeq) return
    castDevices.value = res.items || []
  } catch (e) {
    if (seq !== castDevicesSeq) return
    castDevices.value = []
    ui.toast(errorMessage(e), 'error')
  } finally {
    if (seq === castDevicesSeq) castLoading.value = false
  }
}

async function castTo(device: any) {
  const current = decision.value
  if (!current || castBusy.value) return
  const token = ++castSeq
  const seq = loadSeq
  castBusy.value = device.id
  try {
    const url = new URL(current.url, window.location.origin).toString()
    await api('/cast/play', {
      method: 'POST',
      body: {
        itemId: current.itemId,
        deviceId: device.id,
        url,
        title: titleText.value,
        mime: current.mode === 'direct' ? 'video/mp4' : 'application/vnd.apple.mpegurl',
      },
    })
    if (token !== castSeq || seq !== loadSeq || decision.value !== current || item.value?.id !== current.itemId) {
      // The user switched items while the request was in flight: stop the now-stale cast and
      // leave the new playback state untouched.
      api('/cast/control', { method: 'POST', body: { deviceId: device.id, action: 'stop' } }).catch(
        () => undefined,
      )
      return
    }
    if (attachedVideo && !attachedVideo.paused) attachedVideo.pause()
    else if (art && typeof (art as any).pause === 'function' && !(art as any).paused) (art as any).pause()
    activeCast.value = { itemId: current.itemId, deviceId: device.id, name: device.name || device.id, paused: false }
    ui.toast(t('已投屏到「{name}」', { name: device.name }), 'success', 2200)
    showCast.value = false
  } catch (e) {
    if (token === castSeq && seq === loadSeq && decision.value === current) {
      ui.toast(errorMessage(e), 'error')
    }
  } finally {
    if (token === castSeq) castBusy.value = ''
  }
}

function stopActiveCastSilently() {
  const cast = activeCast.value
  if (!cast) return
  activeCast.value = null
  castControlBusy.value = false
  api('/cast/control', { method: 'POST', body: { deviceId: cast.deviceId, action: 'stop' } }).catch(() => undefined)
}

async function castControl(action: 'play' | 'pause' | 'stop') {
  const cast = activeCast.value
  if (!cast || castControlBusy.value) return
  castControlBusy.value = true
  try {
    await api('/cast/control', {
      method: 'POST',
      body: { deviceId: cast.deviceId, action },
    })
    // The active cast may have been stopped/replaced while this control request was in flight.
    if (activeCast.value !== cast) return
    if (action === 'stop') {
      activeCast.value = null
      ui.toast(t('已停止投屏'), 'info', 1800)
    } else {
      cast.paused = action === 'pause'
      ui.toast(action === 'pause' ? t('已暂停投屏') : t('已继续播放'), 'info', 1800)
    }
  } catch (e) {
    if (activeCast.value === cast) ui.toast(errorMessage(e), 'error')
  } finally {
    castControlBusy.value = false
  }
}

/* ------------------------------------------------------------------------- */
/* 在线字幕与 AI 翻译                                                        */
/* ------------------------------------------------------------------------- */

async function searchOnlineSubtitles() {
  const current = decision.value
  if (!current || onlineSubSearching.value) return
  const seq = ++onlineSubSeq
  const targetId = current.itemId
  onlineSubSearching.value = true
  onlineSubSearched.value = false
  try {
    const res = await api<{ items: any[] }>(`/items/${targetId}/subtitles/search`, {
      query: { query: onlineSubQuery.value.trim() || undefined },
    })
    if (seq !== onlineSubSeq || decision.value !== current) return
    onlineSubs.value = res.items || []
    onlineSubSearched.value = true
  } catch (e) {
    if (seq !== onlineSubSeq || decision.value !== current) return
    onlineSubs.value = []
    onlineSubSearched.value = true
    ui.toast(errorMessage(e), 'error')
  } finally {
    if (seq === onlineSubSeq) onlineSubSearching.value = false
  }
}

async function downloadOnlineSub(result: any) {
  const current = decision.value
  if (!current || onlineSubBusy.value) return
  const busyKey = `${result.provider}:${result.id}`
  onlineSubBusy.value = busyKey
  try {
    const res = await api<{ subtitle: any }>(`/items/${current.itemId}/subtitles/download`, {
      method: 'POST',
      body: { provider: result.provider, resultId: result.id, payload: result.payload || {} },
    })
    if (decision.value !== current) return
    const sub = res.subtitle
    let track = current.subtitles.find((entry) => entry.id === sub.streamId)
    if (!track) {
      track = {
        id: sub.streamId,
        index: current.subtitles.length,
        external: true,
        language: sub.language || '',
        codec: sub.format || '',
        title: sub.title || t('在线字幕'),
        format: sub.format || 'vtt',
        default: false,
        url: sub.url,
      }
      current.subtitles.push(track)
    }
    applySubtitle(track.id)
    showSubs.value = false
    ui.toast(t('字幕已下载并启用'), 'success', 2000)
  } catch (e) {
    if (decision.value === current) ui.toast(errorMessage(e), 'error')
  } finally {
    if (onlineSubBusy.value === busyKey) onlineSubBusy.value = ''
  }
}

async function translateActiveSubtitle() {
  const baseId = activeSub.value
  if (!baseId || baseId === 'off') {
    ui.toast(t('请先选择一条字幕轨道'), 'info')
    return
  }
  if (baseId.startsWith('ai-')) {
    ui.toast(t('当前已是 AI 翻译字幕'), 'info')
    return
  }
  const current = decision.value
  if (!current || translatingSub.value) return
  const seq = ++translateSeq
  translatingSub.value = true
  try {
    const res = await api<{ vtt: string; provider: string }>(`/media/subtitles/${baseId}/translate`, {
      method: 'POST',
      body: { targetLanguage: translateLang.value },
    })
    if (seq !== translateSeq || decision.value !== current) return
    const url = URL.createObjectURL(new Blob([res.vtt], { type: 'text/vtt' }))
    const id = `ai-${baseId}-${translateLang.value}`
    const existing = current.subtitles.find((entry) => entry.id === id)
    if (existing) {
      if (existing.url.startsWith('blob:')) {
        URL.revokeObjectURL(existing.url)
        translatedUrls.delete(existing.url)
      }
      existing.url = url
    } else {
      current.subtitles.push({
        id,
        index: current.subtitles.length,
        external: true,
        language: translateLang.value,
        codec: 'vtt',
        title: t('AI 翻译 · {lang}', { lang: translateLang.value }),
        format: 'vtt',
        default: false,
        url,
      })
    }
    translatedUrls.add(url)
    if (activeSub.value === baseId) applySubtitle(id)
    ui.toast(t('AI 翻译完成（{provider}）', { provider: res.provider }), 'success', 2200)
  } catch (e) {
    if (seq === translateSeq && decision.value === current) ui.toast(errorMessage(e), 'error')
  } finally {
    if (seq === translateSeq) translatingSub.value = false
  }
}

async function saveMark(kindName: 'intro' | 'outro', startMs: number, endMs: number) {
  if (!marksTargetId.value || marksBusy.value || marksDetecting.value) return
  if (endMs <= startMs) {
    ui.toast(t('终点时间需要晚于起点时间'), 'info')
    return
  }
  const seq = marksSeq
  const target = marksTargetId.value
  marksBusy.value = true
  try {
    const res = await api<SkipMarks>(`/items/${target}/skip-marks/${kindName}`, {
      method: 'PUT',
      body: { startMs: Math.round(startMs), endMs: Math.round(endMs) },
    })
    if (seq !== marksSeq) return
    marks.value = res
    if (kindName === 'intro') pendingIntroStart.value = null
    else pendingOutroStart.value = null
    skipDismissed.value[kindName] = false
    ui.toast(kindName === 'intro' ? t('片头标记已保存，对该剧所有剧集生效') : t('片尾标记已保存，对该剧所有剧集生效'), 'success', 2400)
    showSkip.value = false
  } catch (e) {
    if (seq === marksSeq) ui.toast(errorMessage(e), 'error')
  } finally {
    if (seq === marksSeq) marksBusy.value = false
  }
}

async function detectMarks(refresh = false) {
  if (marksBusy.value || marksDetecting.value) return
  const target = marksTargetId.value || String(route.params.itemId || '')
  if (!target) return
  const seq = marksSeq
  marksDetecting.value = true
  try {
    const res = await api<SkipMarks>(
      `/items/${target}/skip-marks/auto${refresh ? '?refresh=true' : ''}`,
      { method: 'POST' },
    )
    if (seq !== marksSeq) return
    marks.value = res
    marksTargetId.value = res.targetId
    const detection = res.detection
    if (detection?.intro || detection?.outro) {
      const parts = [
        detection.intro ? t('片头') : '',
        detection.outro ? t('片尾') : '',
      ].filter(Boolean)
      const episodes = detection.episodes ? t('（分析了 {count} 集）', { count: detection.episodes }) : ''
      ui.toast(t('自动探测完成：{parts}{episodes}', { parts: parts.join(' / '), episodes }), 'success', 2400)
      updateSkipWindow()
    } else {
      ui.toast(detection?.notes?.[0] || t('未检测到可用的片头片尾片段'), 'info', 2400)
    }
  } catch (e) {
    if (seq === marksSeq) ui.toast(errorMessage(e), 'error')
  } finally {
    if (seq === marksSeq) marksDetecting.value = false
  }
}

async function clearMark(kindName: 'intro' | 'outro') {
  if (!marksTargetId.value || marksBusy.value || marksDetecting.value) return
  const seq = marksSeq
  const target = marksTargetId.value
  marksBusy.value = true
  try {
    const res = await api<SkipMarks>(`/items/${target}/skip-marks/${kindName}`, { method: 'DELETE' })
    if (seq !== marksSeq) return
    marks.value = res
    ui.toast(kindName === 'intro' ? t('片头标记已清除') : t('片尾标记已清除'), 'success', 1800)
  } catch (e) {
    if (seq === marksSeq) ui.toast(errorMessage(e), 'error')
  } finally {
    if (seq === marksSeq) marksBusy.value = false
  }
}

function recordMarkStart(kindName: 'intro' | 'outro') {
  const ms = Math.round(playbackTime.value * 1000)
  if (kindName === 'intro') pendingIntroStart.value = ms
  else pendingOutroStart.value = ms
  ui.toast(t('已记录{kind}起点 {time}，播放到终点后再点「记录终点并保存」', { kind: kindName === 'intro' ? t('片头') : t('片尾'), time: formatDuration(ms) }), 'info', 3000)
}

function recordMarkEnd(kindName: 'intro' | 'outro') {
  const pending = kindName === 'intro' ? pendingIntroStart.value : pendingOutroStart.value
  const existing = marks.value?.[kindName]?.startMs ?? null
  const startMs = pending ?? existing
  if (startMs === null) {
    ui.toast(t('请先播放到起点位置并点击「记录起点」'), 'info')
    return
  }
  void saveMark(kindName, startMs, Math.round(playbackTime.value * 1000))
}

/* ------------------------------------------------------------------------- */
/* Touch gestures: brightness (left), volume (right), seek (horizontal), 2x  */
/* ------------------------------------------------------------------------- */

function showHud(kindOf: typeof HUD_INITIAL.kind, label: string, autoHide = true) {
  hud.value = { visible: true, kind: kindOf, label }
  if (hudTimer) window.clearTimeout(hudTimer)
  if (autoHide) hudTimer = window.setTimeout(() => (hud.value.visible = false), 900)
}

function setBrightness(value: number) {
  brightness.value = Math.max(0.25, Math.min(1, value))
  try {
    localStorage.setItem('solune.brightness', String(brightness.value))
  } catch {
    /* ignore */
  }
}

function isInteractiveGestureTarget(target: EventTarget | null): boolean {
  const element = target instanceof Element ? target : null
  if (!element) return false
  return !!element.closest(
    '.player-top, .player-menu, .player-info, .player-party, .player-skip, .art-bottom, .art-controls, .art-settings, .art-info, .art-notice, .art-contextmenus, button, a, input, select, textarea, label',
  )
}

function cancelTouchGesture() {
  const state = touchGesture
  touchGesture = null
  if (!state) return
  if (state.longTimer) {
    window.clearTimeout(state.longTimer)
    state.longTimer = null
  }
  if (state.boosting && art) {
    art.playbackRate = state.rateBefore
    state.boosting = false
  }
  if (hudTimer) window.clearTimeout(hudTimer)
  hudTimer = window.setTimeout(() => (hud.value.visible = false), 300)
}

function onTouchStart(event: TouchEvent) {
  wake()
  if (event.touches.length !== 1) {
    cancelTouchGesture()
    return
  }
  if (!art || loading.value || error.value || isInteractiveGestureTarget(event.target)) return
  const point = event.touches[0]
  const state = {
    startX: point.clientX,
    startY: point.clientY,
    mode: 'none' as 'none' | 'bright' | 'volume' | 'seek',
    startVolume: art.volume,
    startTime: Number(art.currentTime) || 0,
    moved: false,
    longTimer: null as number | null,
    seekTarget: Number(art.currentTime) || 0,
    rateBefore: 1,
    boosting: false,
  }
  touchGesture = state
  state.longTimer = window.setTimeout(() => {
    if (touchGesture === state && !state.moved && art && !art.video.paused) {
      state.rateBefore = art.playbackRate
      state.boosting = true
      art.playbackRate = 2
      showHud('speed', t('2× 倍速播放中'), false)
      try {
        navigator.vibrate?.(18)
      } catch {
        /* ignore */
      }
    }
  }, 460)
}

function onTouchMove(event: TouchEvent) {
  const state = touchGesture
  if (event.touches.length !== 1) {
    cancelTouchGesture()
    return
  }
  const point = event.touches[0]
  if (!state || !point || !art) return
  const dx = point.clientX - state.startX
  const dy = point.clientY - state.startY
  if (!state.moved) {
    if (Math.hypot(dx, dy) < 14) return
    state.moved = true
    if (state.longTimer) {
      window.clearTimeout(state.longTimer)
      state.longTimer = null
    }
    if (state.boosting) {
      art.playbackRate = state.rateBefore
      state.boosting = false
      hud.value.visible = false
      return
    }
    if (Math.abs(dy) >= Math.abs(dx)) state.mode = state.startX < window.innerWidth / 2 ? 'bright' : 'volume'
    else state.mode = 'seek'
  }
  if (state.boosting) return
  if (state.mode === 'bright') {
    const next = Math.max(0.25, Math.min(1, 1 - dy / (window.innerHeight * 0.55)))
    if (Math.abs(next - brightness.value) > 0.004) {
      setBrightness(next)
      showHud('bright', t('亮度 {percent}%', { percent: Math.round(brightness.value * 100) }), false)
    }
  } else if (state.mode === 'volume') {
    const next = Math.max(0, Math.min(1, state.startVolume - dy / (window.innerHeight * 0.55)))
    if (Math.abs(next - art.volume) > 0.004) {
      art.volume = next
      showHud('volume', t('音量 {percent}%', { percent: Math.round(next * 100) }), false)
    }
  } else if (state.mode === 'seek') {
    const total = Number.isFinite(art.duration) && art.duration > 0 ? art.duration : (decision.value?.source.durationMs || 0) / 1000
    const delta = (dx / window.innerWidth) * 180
    state.seekTarget = Math.max(0, Math.min(total || Number.MAX_SAFE_INTEGER, state.startTime + delta))
    const diff = state.seekTarget - state.startTime
    showHud('seek', diff >= 0 ? t('快进 {seconds} 秒', { seconds: Math.abs(Math.round(diff)) }) : t('快退 {seconds} 秒', { seconds: Math.abs(Math.round(diff)) }), false)
  }
}

function onTouchEnd() {
  const state = touchGesture
  touchGesture = null
  if (!state) return
  if (state.longTimer) {
    window.clearTimeout(state.longTimer)
    state.longTimer = null
  }
  if (state.boosting && art) {
    art.playbackRate = state.rateBefore
  } else if (state.mode === 'seek' && state.moved && art) {
    try {
      art.currentTime = state.seekTarget
    } catch {
      art.video.currentTime = state.seekTarget
    }
  }
  if (hudTimer) window.clearTimeout(hudTimer)
  hudTimer = window.setTimeout(() => (hud.value.visible = false), 650)
}

function onTouchCancel() {
  cancelTouchGesture()
}

/* ------------------------------------------------------------------------- */
/* Player lifecycle                                                          */
/* ------------------------------------------------------------------------- */

function wake() {
  controlsVisible.value = true
  if (hideTimer) window.clearTimeout(hideTimer)
  hideTimer = window.setTimeout(() => {
    if (
      art &&
      !art.video.paused &&
      !showInfo.value &&
      !showSubs.value &&
      !showSkip.value &&
      !showParty.value &&
      !showDanmaku.value &&
      !showCast.value
    ) {
      controlsVisible.value = false
    }
  }, 3500)
}

function isHlsSource(raw: string): boolean {
  try {
    const pathname = new URL(raw, window.location.origin).pathname.toLowerCase()
    return pathname.includes('/hls/') || pathname.endsWith('.m3u8')
  } catch {
    const clean = raw.split('?')[0].toLowerCase()
    return clean.includes('/hls/') || clean.endsWith('.m3u8')
  }
}

function mountPlayer(d: PlaybackDecision) {
  if (!stageEl.value) return
  destroyPlayer()
  const isHls = isHlsSource(d.url)
  const file = item.value?.files?.find((f) => f.id === d.fileId)
  const directType = file?.container === 'webm' ? 'webm' : 'mp4'

  art = new Artplayer({
    container: stageEl.value,
    url: d.url,
    type: isHls ? 'm3u8' : directType,
    autoplay: true,
    volume: 0.85,
    theme: '#f6b64b',
    pip: true,
    fullscreen: true,
    fullscreenWeb: true,
    playbackRate: true,
    aspectRatio: true,
    hotkey: true,
    setting: true,
    mutex: true,
    lang: locale.value === 'en' ? 'en' : 'zh-cn',
    customType: {
      m3u8(video: HTMLMediaElement, url: string, instance: any) {
        if (Hls.isSupported()) {
          hls = new Hls({ maxBufferLength: 40, enableWorker: true })
          const hlsEvents = (Hls as any).Events
          if (hlsEvents?.ERROR && typeof (hls as any).on === 'function') {
            ;(hls as any).on(hlsEvents.ERROR, (_event: unknown, data: any) => {
              if (data?.fatal) onVideoError()
            })
          }
          hls.loadSource(url)
          hls.attachMedia(video)
          instance.on('destroy', () => {
            if (hls) {
              hls.destroy()
              hls = null
            }
          })
        } else {
          video.src = url
        }
      },
    },
  } as any)

  const player = art
  readyHandler = () => {
    playerReady = true
    const p = d.progress
    const totalMs = d.source.durationMs || 0
    const resumeQuality = pendingResume && pendingResume.itemId === d.itemId ? pendingResume.seconds : null
    pendingResume = null
    const guestFollowingParty = party.active && !party.isHost
    if (guestFollowingParty) {
      // The host's latest sync wins over any local resume position.
    } else if (resumeQuality !== null) {
      player.currentTime = resumeQuality
    } else if (p && !p.finished && p.positionMs > 5000 && (!totalMs || p.positionMs < totalMs - 5000)) {
      player.currentTime = p.positionMs / 1000
      ui.toast(t('已从上次观看位置 {time} 继续', { time: formatDuration(p.positionMs) }), 'info', 2600)
    }
    if (d.subtitles.length) applySubtitle(d.subtitles.find((s) => s.default)?.id || 'off')
    attachedVideo = player.video
    attachedVideo.addEventListener('play', onVideoPlay)
    attachedVideo.addEventListener('pause', onVideoPause)
    attachedVideo.addEventListener('seeked', onVideoSeeked)
    attachedVideo.addEventListener('error', onVideoError)
    setupVideoMediaSession()
    setMediaPlaybackState(attachedVideo.paused ? 'paused' : 'playing')
    if (Number.isFinite(attachedVideo.duration) && attachedVideo.duration > 0) {
      setMediaPosition({
        duration: attachedVideo.duration,
        position: attachedVideo.currentTime || 0,
        rate: attachedVideo.playbackRate || 1,
      })
    }
    danmakuRenderer?.attach(danmakuCanvas.value)
    danmakuRenderer?.setComments(danmakuComments.value)
    danmakuRenderer?.setSettings({ ...danmakuSettings.value })
    danmakuRenderer?.start()
    if (party.active) {
      if (party.isHost) {
        const position = Math.max(0, (player.currentTime || 0) * 1000)
        party.sendControl(player.video?.paused ? 'pause' : 'play', position)
      } else {
        applyPendingPartySync()
        party.requestSync()
      }
    }
    wake()
  }
  player.on('ready', readyHandler)

  player.on('video:timeupdate', () => {
    playbackTime.value = Number(player.currentTime) || 0
    if (Number.isFinite(player.duration) && player.duration > 0) playbackDuration.value = player.duration
    if (Number.isFinite(player.duration) && player.duration > 0) {
      setMediaPosition({
        duration: player.duration,
        position: Number(player.currentTime) || 0,
        rate: player.playbackRate || 1,
      })
    }
    danmakuRenderer?.setTime(playbackTime.value)
    updateSkipWindow()
  })

  player.on('video:ended', () => {
    finished = true
    void report(true)
    if (nextTarget.value && autoplayNext.value && !party.active) {
      const upcoming = nextTarget.value
      const startedFor = item.value?.id
      ui.toast(t(nextIsEpisode.value ? '即将播放下一集：{title}' : '即将播放下一项：{title}', { title: upcoming.title }), 'info', 1800)
      cancelAutoNext()
      autoNextTimer = window.setTimeout(() => {
        autoNextTimer = undefined
        if (
          finished &&
          !party.active &&
          router.currentRoute.value.name === 'play' &&
          item.value?.id === startedFor &&
          nextTarget.value?.id === upcoming.id
        ) {
          advanceTo(upcoming)
        }
      }, 1200)
    }
  })

  progressTimer = window.setInterval(() => {
    if (player.video && !player.video.paused && !player.video.ended) void report(false)
    // Hosts periodically re-broadcast their position so guests stay aligned.
    if (
      party.active &&
      party.isHost &&
      player.video &&
      !player.video.paused &&
      !player.video.ended &&
      !applyingRemote
    ) {
      party.sendControl('seek', (player.currentTime || 0) * 1000)
    }
  }, 5000)
  wake()
}

async function syncCollection(rawId: string, seq = loadSeq) {
  const cid = typeof route.query.collection === 'string' ? route.query.collection : ''
  if (!cid) {
    collectionId.value = ''
    collectionQueue.value = []
    collectionIndex.value = -1
    return
  }
  if (cid !== collectionId.value || !collectionQueue.value.length) {
    let loaded: Item[] = []
    try {
      const res = await api<{ collection: { items?: Item[] } }>(`/me/collections/${encodeURIComponent(cid)}`)
      loaded = (res.collection.items || []).filter(
        (entry) => entry.kind !== 'photo' && entry.kind !== 'photo.image',
      )
    } catch {
      loaded = []
    }
    if (seq !== loadSeq) return
    collectionId.value = cid
    collectionQueue.value = loaded
    collectionIndex.value = loaded.findIndex((entry) => entry.id === rawId)
  } else {
    // Episodes/tracks inside a collection item have their own ids; keep the current collection
    // position when navigating within the same item instead of resetting to -1 (queue start).
    const found = collectionQueue.value.findIndex((entry) => entry.id === rawId)
    if (found >= 0) collectionIndex.value = found
  }
}

async function load(rawId: string, keepParty = false) {
  if (!rawId) return
  const seq = ++loadSeq
  danmakuSeq += 1
  onlineSubSeq += 1
  translateSeq += 1
  marksSeq += 1
  cancelAutoNext()
  loading.value = true
  error.value = ''
  // Report the outgoing progress *before* resetting `finished` so an auto-advanced
  // episode keeps its "watched" flag on the server. Capture the request before teardown.
  void report(false)
  destroyPlayer()
  await stopSession()
  if (seq !== loadSeq) return
  await syncCollection(rawId, seq)
  if (seq !== loadSeq) return
  stopActiveCastSilently()
  const keepForParty = party.active ? !party.itemId || party.itemId === rawId : keepParty
  if (!keepForParty) leaveParty()
  finished = false
  showInfo.value = false
  showSubs.value = false
  showSkip.value = false
  showCast.value = false
  showDanmaku.value = false
  danmakuLoadedId = ''
  danmakuComments.value = []
  danmakuCount.value = 0
  danmakuError.value = ''
  danmakuRenderer?.setComments([])
  danmakuRenderer?.clear()
  danmakuRenderer?.setTime(0)
  marks.value = null
  marksTargetId.value = ''
  activeSkip.value = null
  pendingIntroStart.value = null
  pendingOutroStart.value = null
  skipDismissed.value = { intro: false, outro: false }
  marksBusy.value = false
  marksDetecting.value = false
  onlineSubs.value = []
  onlineSubSearched.value = false
  onlineSubQuery.value = ''
  onlineSubSearching.value = false
  onlineSubBusy.value = ''
  translatingSub.value = false
  castSeq += 1
  castDevicesSeq += 1
  castBusy.value = ''
  castLoading.value = false
  castControlBusy.value = false
  activeSub.value = 'off'
  playbackTime.value = 0
  playbackDuration.value = 0
  hud.value.visible = false
  try {
    const capabilities = detectCapabilities()
    const d = await api<PlaybackDecision>('/playback/decide', {
      method: 'POST',
      body: { itemId: rawId, capabilities, preferences: { quality: quality.value } },
    })
    if (seq !== loadSeq) {
      if (d.playbackId) api(`/playback/sessions/${d.playbackId}/stop`, { method: 'POST' }).catch(() => undefined)
      return
    }
    decision.value = d
    let detail
    try {
      detail = await api(`/items/${d.itemId}`)
    } catch (e) {
      if (seq === loadSeq) await stopSession()
      throw e
    }
    if (seq !== loadSeq) {
      // A newer load owns the current decision now: only stop the session created by this
      // superseded request, never whatever playback session the newer load may already have started.
      if (d.playbackId) {
        if (decision.value === d) decision.value = null
        api(`/playback/sessions/${d.playbackId}/stop`, { method: 'POST' }).catch(() => undefined)
      }
      return
    }
    item.value = detail.item
    void loadMarks(d.itemId)
    void loadDanmakuFor(d.itemId)
    loading.value = false
    await nextTick()
    if (seq !== loadSeq) return
    mountPlayer(d)
    await setupPartyForItem(d.itemId)
  } catch (e) {
    if (seq !== loadSeq) return
    pendingResume = null
    loading.value = false
    error.value = errorMessage(e)
  }
}

function onMediaKey(event: Event) {
  const action = (event as CustomEvent).detail
  if (!art) return
  if (action === 'playpause') art.toggle()
  else if (action === 'next') playNext()
  else if (action === 'prev') {
    try {
      art.currentTime = 0
    } catch {
      art.video.currentTime = 0
    }
  } else if (action === 'stop') art.pause()
}

function resizeDanmaku() {
  danmakuRenderer?.resize()
}

async function leave() {
  loadSeq += 1
  marksSeq += 1
  danmakuSeq += 1
  onlineSubSeq += 1
  translateSeq += 1
  castSeq += 1
  castDevicesSeq += 1
  castBusy.value = ''
  castLoading.value = false
  castControlBusy.value = false
  pendingResume = null
  if (autoNextTimer) {
    window.clearTimeout(autoNextTimer)
    autoNextTimer = undefined
  }
  window.removeEventListener('solune:media-key', onMediaKey)
  // Capture the final progress request before tearing the player down, then destroy immediately.
  const pendingReport = report(false)
  destroyPlayer()
  danmakuRenderer?.stop()
  await stopSession()
  stopActiveCastSilently()
  leaveParty()
  if (hideTimer) window.clearTimeout(hideTimer)
  if (hudTimer) window.clearTimeout(hudTimer)
  if (resyncTimer) window.clearTimeout(resyncTimer)
  if (copyTimer) window.clearTimeout(copyTimer)
  await pendingReport
}

onMounted(() => {
  music.pause()
  window.addEventListener('solune:media-key', onMediaKey)
  try {
    const saved = Number(localStorage.getItem('solune.brightness'))
    if (saved >= 0.25 && saved <= 1) brightness.value = saved
  } catch {
    /* ignore */
  }
  danmakuRenderer = new DanmakuRenderer(danmakuCanvas.value, [], { ...danmakuSettings.value })
  applyDanmakuSettings()
  window.addEventListener('resize', resizeDanmaku)
  document.addEventListener('fullscreenchange', resizeDanmaku)
  void loadProfiles()
  void load(String(route.params.itemId || ''), !!route.query.party || party.active)
})
onBeforeUnmount(() => {
  window.removeEventListener('resize', resizeDanmaku)
  document.removeEventListener('fullscreenchange', resizeDanmaku)
  void leave()
})

watch(
  () => route.params.itemId,
  (id) => {
    if (route.name === 'play' && id) {
      void load(String(id), !!route.query.party || party.active)
    }
  },
)

watch(
  () => party.connected,
  (connected) => {
    if (!connected || !party.active || !art || !playerReady) return
    if (party.isHost) {
      const position = Math.max(0, (art.currentTime || 0) * 1000)
      party.sendControl(art.video?.paused ? 'pause' : 'play', position)
    } else {
      party.requestSync()
    }
  },
)

function toggleSubs() {
  showSubs.value = !showSubs.value
  showInfo.value = false
  showSkip.value = false
  showDanmaku.value = false
  showCast.value = false
}
function toggleInfo() {
  showInfo.value = !showInfo.value
  showSubs.value = false
  showSkip.value = false
  showDanmaku.value = false
  showCast.value = false
}
function toggleSkip() {
  showSkip.value = !showSkip.value
  showSubs.value = false
  showInfo.value = false
  showDanmaku.value = false
  showCast.value = false
}
function pickSubtitle(id: string) {
  applySubtitle(id)
  showSubs.value = false
}
function playNext() {
  const next = nextTarget.value
  if (!next) return
  leaveParty()
  advanceTo(next)
}

function advanceTo(next: Item) {
  if (!decision.value?.next && collectionId.value) {
    const found = collectionQueue.value.findIndex((entry) => entry.id === next.id)
    if (found >= 0) collectionIndex.value = found
  }
  const suffix = collectionId.value ? `?collection=${encodeURIComponent(collectionId.value)}` : ''
  router.replace(`/play/${next.id}${suffix}`)
}
</script>

<template>
  <div
    class="player-view"
    :class="{ 'controls-hidden': !controlsVisible && !loading && !error }"
    @mousemove="wake"
    @touchstart.passive="onTouchStart"
    @touchmove.passive="onTouchMove"
    @touchend.passive="onTouchEnd"
    @touchcancel.passive="onTouchCancel"
  >
    <div class="player-brightness" :style="brightnessStyle" aria-hidden="true"></div>
    <canvas ref="danmakuCanvas" class="danmaku-canvas" aria-hidden="true"></canvas>

    <!-- Loading -->
    <div v-if="loading" class="player-state">
      <span class="player-state__spinner"></span>
      <h2>{{ t('正在准备播放…') }}</h2>
      <p>{{ t('探测客户端能力，并为这部作品选择最佳播放方式') }}</p>
    </div>

    <!-- Error -->
    <div v-else-if="error" class="player-state">
      <span class="player-state__icon"><X :size="26" /></span>
      <h2>{{ t('无法播放') }}</h2>
      <p>{{ error }}</p>
      <div class="player-state__actions">
        <button class="btn btn-primary" type="button" @click="load(String(route.params.itemId), !!route.query.party || party.active)">
          <RotateCcw :size="16" /> {{ t('重试') }}
        </button>
        <button class="btn btn-ghost" type="button" @click="goBack"><ArrowLeft :size="16" /> {{ t('返回') }}</button>
      </div>
    </div>

    <template v-else>
      <div ref="stageEl" class="player-stage"></div>

      <!-- Gesture HUD -->
      <transition name="fade">
        <div v-if="hud.visible" class="player-hud" role="status">
          <Sun v-if="hud.kind === 'bright'" :size="22" />
          <Volume2 v-else-if="hud.kind === 'volume'" :size="22" />
          <SkipForward v-else-if="hud.kind === 'seek'" :size="22" />
          <Zap v-else :size="22" />
          <span>{{ hud.label }}</span>
        </div>
      </transition>

      <!-- Skip intro / outro -->
      <transition name="info">
        <button v-if="activeSkip" class="player-skip" type="button" @click="skipActive">
          <SkipForward :size="16" />
          {{ activeSkip === 'intro' ? t('跳过片头') : t('跳过片尾') }}
        </button>
      </transition>

      <!-- Top bar -->
      <header class="player-top" :class="{ visible: controlsVisible }">
        <button class="player-round" type="button" :aria-label="t('返回')" @click="goBack"><ArrowLeft :size="20" /></button>
        <div class="player-top__title">
          <strong class="clamp-1">{{ titleText }}</strong>
          <small v-if="decision">
            <span class="mode-dot" :class="decision.mode"></span>
            {{ modeLabel }}
            <template v-if="decision.profile"> · {{ t(decision.profile.label) }}</template>
            <template v-if="decision.source.width"> · {{ decision.source.width }}×{{ decision.source.height }}</template>
          </small>
        </div>
        <div class="player-top__actions">
          <!-- 一起看 -->
          <button
            class="player-pill"
            :class="{ on: party.active }"
            type="button"
            :disabled="partyBusy"
            :aria-label="party.active ? t('放映厅 {roomId}', { roomId: party.roomId }) : t('一起看')"
            @click="toggleParty"
          >
            <Loader2 v-if="partyBusy" :size="16" class="spin" />
            <Users v-else :size="16" />
            <span class="hide-xs">{{ party.active ? t('放映厅 {roomId}', { roomId: party.roomId }) : t('一起看') }}</span>
          </button>

          <!-- 跳过设置 -->
          <div class="player-pop">
            <button
              class="player-pill"
              :class="{ on: showSkip || !!marks?.intro || !!marks?.outro }"
              type="button"
              :aria-label="t('跳过')"
              @click="toggleSkip"
            >
              <Scissors :size="16" />
              <span class="hide-xs">{{ t('跳过') }}</span>
            </button>
            <div v-if="showSkip" class="player-menu player-menu--wide">
              <div class="skip-head">
                <p class="player-menu__label">{{ t('片头片尾标记（对该剧所有剧集生效）') }}</p>
                <button class="skip-detect" type="button" :disabled="marksDetecting || marksBusy" @click="detectMarks()">
                  {{ marksDetecting ? t('探测中…') : t('自动探测') }}
                </button>
              </div>
              <div class="skip-block">
                <div class="skip-block__status">
                  <strong>{{ t('片头') }}</strong>
                  <small v-if="marks?.intro">{{ t('已保存 {start} – {end}', { start: formatDuration(marks.intro.startMs), end: formatDuration(marks.intro.endMs) }) }}</small>
                  <small v-else-if="marks?.suggested?.intro" class="suggested">
                    {{ suggestionText(marks.suggested.intro) }}
                  </small>
                  <small v-else>{{ t('尚未标记') }}</small>
                </div>
                <p v-if="pendingIntroStart !== null" class="skip-block__pending">{{ t('起点 {time} → 等待终点', { time: formatDuration(pendingIntroStart) }) }}</p>
                <div class="skip-block__actions">
                  <button class="skip-action" type="button" @click="recordMarkStart('intro')">{{ t('记录起点') }}</button>
                  <button class="skip-action primary" type="button" :disabled="marksBusy || marksDetecting" @click="recordMarkEnd('intro')">{{ t('记录终点并保存') }}</button>
                  <button v-if="!marks?.intro && marks?.suggested?.intro" class="skip-action primary" type="button" :disabled="marksBusy || marksDetecting" @click="adoptSuggestion('intro')">{{ t('采纳推荐') }}</button>
                  <button v-if="marks?.intro" class="skip-action" type="button" :disabled="marksBusy || marksDetecting" @click="clearMark('intro')">{{ t('清除') }}</button>
                </div>
              </div>
              <div class="skip-block">
                <div class="skip-block__status">
                  <strong>{{ t('片尾') }}</strong>
                  <small v-if="marks?.outro">{{ t('已保存 {start} – {end}', { start: formatDuration(marks.outro.startMs), end: formatDuration(marks.outro.endMs) }) }}</small>
                  <small v-else-if="marks?.suggested?.outro" class="suggested">
                    {{ suggestionText(marks.suggested.outro) }}
                  </small>
                  <small v-else>{{ t('尚未标记') }}</small>
                </div>
                <p v-if="pendingOutroStart !== null" class="skip-block__pending">{{ t('起点 {time} → 等待终点', { time: formatDuration(pendingOutroStart) }) }}</p>
                <div class="skip-block__actions">
                  <button class="skip-action" type="button" @click="recordMarkStart('outro')">{{ t('记录起点') }}</button>
                  <button class="skip-action primary" type="button" :disabled="marksBusy || marksDetecting" @click="recordMarkEnd('outro')">{{ t('记录终点并保存') }}</button>
                  <button v-if="!marks?.outro && marks?.suggested?.outro" class="skip-action primary" type="button" :disabled="marksBusy || marksDetecting" @click="adoptSuggestion('outro')">{{ t('采纳推荐') }}</button>
                  <button v-if="marks?.outro" class="skip-action" type="button" :disabled="marksBusy || marksDetecting" @click="clearMark('outro')">{{ t('清除') }}</button>
                </div>
              </div>
            </div>
          </div>

          <!-- 弹幕 -->
          <div class="player-pop">
            <button class="player-pill" :class="{ on: danmakuSettings.enabled && danmakuCount > 0 }" type="button" :aria-label="t('弹幕')" @click="toggleDanmakuSettings">
              <MessageSquare :size="16" />
              <span class="hide-xs">{{ t('弹幕') }}</span>
            </button>
            <div v-if="showDanmaku" class="player-menu danmaku-menu">
              <p class="player-menu__label">
                {{ danmakuLoading ? t('弹幕 · 加载中…') : t('弹幕 · {count} 条', { count: danmakuCount }) }}
              </p>
              <label class="danmaku-toggle">
                <input v-model="danmakuSettings.enabled" type="checkbox" @change="applyDanmakuSettings" />
                <span>{{ t('显示弹幕') }}</span>
              </label>
              <label class="danmaku-slider">
                <span>{{ t('不透明度 {percent}%', { percent: Math.round(danmakuSettings.opacity * 100) }) }}</span>
                <input v-model.number="danmakuSettings.opacity" type="range" min="0.2" max="1" step="0.05" @input="applyDanmakuSettings" />
              </label>
              <label class="danmaku-slider">
                <span>{{ t('速度 {speed}×', { speed: danmakuSettings.speed }) }}</span>
                <input v-model.number="danmakuSettings.speed" type="range" min="0.5" max="2" step="0.25" @input="applyDanmakuSettings" />
              </label>
              <label class="danmaku-slider">
                <span>{{ t('字号 {size}px', { size: danmakuSettings.fontSize }) }}</span>
                <input v-model.number="danmakuSettings.fontSize" type="range" min="14" max="40" step="2" @input="applyDanmakuSettings" />
              </label>
              <label class="danmaku-words">
                <span>{{ t('屏蔽词（逗号或换行分隔）') }}</span>
                <input v-model="danmakuSettings.blockWords" type="text" :placeholder="t('剧透, 广告')" :aria-label="t('弹幕屏蔽词')" @change="applyDanmakuSettings" />
              </label>
              <p v-if="!danmakuCount && !danmakuLoading" class="player-menu__empty">{{ t('暂无弹幕，可在插件中心启用弹幕提供方') }}</p>
              <button
                v-if="danmakuError && !danmakuLoading"
                class="danmaku-retry"
                type="button"
                @click="loadDanmakuFor(item?.id || decision?.itemId || '', true)"
              >
                {{ t('重新加载弹幕') }}
              </button>
            </div>
          </div>

          <!-- 字幕 -->
          <div class="player-pop">
            <button class="player-pill" :class="{ on: activeSub !== 'off' }" type="button" :aria-label="t('字幕')" @click="toggleSubs">
              <Subtitles :size="16" />
              <span class="hide-xs">{{ t('字幕') }}</span>
            </button>
            <div v-if="showSubs" class="player-menu">
              <p class="player-menu__label">{{ t('字幕轨道') }}</p>
              <button class="player-menu__item" :class="{ active: activeSub === 'off' }" type="button" @click="pickSubtitle('off')">
                {{ t('关闭字幕') }}
                <Check v-if="activeSub === 'off'" :size="14" />
              </button>
              <button
                v-for="sub in decision?.subtitles || []"
                :key="sub.id"
                class="player-menu__item"
                :class="{ active: activeSub === sub.id }"
                type="button"
                @click="pickSubtitle(sub.id)"
              >
                <span class="sub-label">{{ sub.title }}</span>
                <span v-if="sub.ass" class="sub-tag">ASS</span>
                <Check v-if="activeSub === sub.id" :size="14" />
              </button>
              <p v-if="assActive" class="player-menu__note">{{ t('ASS 特效字幕已由 JASSUB 渲染（保留字体与特效）') }}</p>
              <p v-if="!decision?.subtitles?.length" class="player-menu__empty">{{ t('没有检测到字幕轨道') }}</p>

              <div class="sub-online">
                <p class="player-menu__label">{{ t('在线字幕搜索') }}</p>
                <form class="sub-online__search" @submit.prevent="searchOnlineSubtitles">
                  <input v-model="onlineSubQuery" type="search" :placeholder="t('关键词（默认片名）')" :aria-label="t('字幕关键词')" />
                  <button type="submit" :disabled="onlineSubSearching">{{ onlineSubSearching ? t('搜索中…') : t('搜索') }}</button>
                </form>
                <ul v-if="onlineSubs.length" class="sub-online__list">
                  <li v-for="sub in onlineSubs" :key="`${sub.provider}:${sub.id}`">
                    <div>
                      <strong class="clamp-1">{{ sub.title }}</strong>
                      <small>{{ sub.provider }} · {{ sub.language || t('未知语言') }} · ↓{{ sub.downloads }}</small>
                    </div>
                    <button
                      type="button"
                      :disabled="!!onlineSubBusy"
                      @click="downloadOnlineSub(sub)"
                    >
                      {{ onlineSubBusy === `${sub.provider}:${sub.id}` ? t('下载中…') : t('下载') }}
                    </button>
                  </li>
                </ul>
                <p v-else-if="onlineSubSearched && !onlineSubSearching" class="player-menu__empty">{{ t('没有找到字幕，试试更短的关键词') }}</p>
                <div v-if="decision?.subtitles?.length" class="sub-ai">
                  <select v-model="translateLang" :aria-label="t('翻译目标语言')">
                    <option value="zh-Hans">{{ t('简体中文') }}</option>
                    <option value="zh-Hant">{{ t('繁體中文') }}</option>
                    <option value="en">English</option>
                    <option value="ja">日本語</option>
                  </select>
                  <button type="button" :disabled="translatingSub" @click="translateActiveSubtitle">
                    <Languages :size="14" />
                    {{ translatingSub ? t('翻译中…') : t('AI 翻译当前字幕') }}
                  </button>
                </div>
              </div>
            </div>
          </div>

          <!-- 投屏 -->
          <div class="player-pop">
            <button class="player-pill" :class="{ on: showCast || !!activeCast }" type="button" :aria-label="t('投屏')" @click="toggleCast">
              <Cast :size="16" />
              <span class="hide-xs">{{ t('投屏') }}</span>
            </button>
            <div v-if="showCast" class="player-menu cast-menu">
              <template v-if="activeCast">
                <p class="player-menu__label">{{ t('正在投屏到「{name}」', { name: activeCast.name }) }}</p>
                <div class="cast-active">
                  <button type="button" :disabled="castControlBusy" @click="castControl(activeCast.paused ? 'play' : 'pause')">
                    {{ castControlBusy ? t('处理中…') : activeCast.paused ? t('继续播放') : t('暂停') }}
                  </button>
                  <button type="button" :disabled="castControlBusy" @click="castControl('stop')">{{ t('停止投屏') }}</button>
                </div>
                <p class="player-menu__label">{{ t('投屏到其他 DLNA 设备') }}</p>
              </template>
              <p v-else class="player-menu__label">{{ t('投屏到 DLNA 设备') }}</p>
              <p v-if="castLoading" class="player-menu__empty">{{ t('正在搜索局域网设备…') }}</p>
              <ul v-else-if="castDevices.length" class="cast-list">
                <li v-for="device in castDevices" :key="device.id">
                  <span class="cast-list__name">{{ device.name }}</span>
                  <button type="button" :disabled="castBusy === device.id" @click="castTo(device)">
                    {{ castBusy === device.id ? t('连接中…') : t('播放') }}
                  </button>
                </li>
              </ul>
              <p v-else class="player-menu__empty">{{ t('未发现支持 DLNA 的播放设备') }}</p>
              <button class="cast-refresh" type="button" :disabled="castLoading" @click="loadCastDevices(true)">{{ t('重新搜索') }}</button>
            </div>
          </div>

          <button class="player-pill" :class="{ on: showInfo }" type="button" :aria-label="t('播放信息')" @click="toggleInfo">
            <Info :size="16" />
            <span class="hide-xs">{{ t('播放信息') }}</span>
          </button>
          <button
            v-if="nextTarget && !party.active"
            class="player-pill player-pill--next"
            type="button"
            :aria-label="nextLabel"
            @click="playNext"
          >
            <SkipForward :size="16" />
            <span class="hide-xs">{{ nextLabel }}</span>
          </button>
        </div>
      </header>

      <!-- Explainable playback info -->
      <transition name="info">
        <aside v-if="showInfo && decision" class="player-info">
          <header class="player-info__head">
            <h3><Info :size="16" /> {{ t('播放信息') }}</h3>
            <button class="player-info__close" type="button" :aria-label="t('关闭')" @click="showInfo = false"><X :size="16" /></button>
          </header>

          <div class="player-info__mode">
            <span class="mode-badge" :class="decision.mode">{{ modeLabel }}</span>
            <strong v-if="decision.profile">{{ t(decision.profile.label) }} · {{ t('上限 {rate} kbps', { rate: decision.profile.maxrateKbps }) }}</strong>
            <small>{{ formatDuration(playbackTime * 1000) }} / {{ formatDuration(durationForDisplay) }}</small>
          </div>

          <p class="player-info__why">{{ t('播放决策引擎给出的原因 —— 每一次转码都有据可查：') }}</p>
          <ul class="player-info__reasons">
            <li v-for="reason in decision.reasons" :key="reason.code">
              <code>{{ reason.code }}</code>
              <span>{{ reason.detail }}</span>
            </li>
          </ul>

          <dl class="player-info__grid">
            <div><dt>{{ t('传输方式') }}</dt><dd>{{ decision.mode === 'direct' ? t('HTTP Range 直链') : t('HLS · fMP4 分片') }}</dd></div>
            <div><dt>{{ t('源容器') }}</dt><dd>{{ decision.source.container || '—' }}</dd></div>
            <div><dt>{{ t('视频编码') }}</dt><dd>{{ decision.source.videoCodec || '—' }}</dd></div>
            <div><dt>{{ t('音频编码') }}</dt><dd>{{ decision.source.audioCodec || '—' }}</dd></div>
            <div><dt>{{ t('字幕轨道') }}</dt><dd>{{ t('{count} 条', { count: decision.subtitles.length }) }}</dd></div>
            <div><dt>{{ t('播放模式') }}</dt><dd>{{ decision.mode.toUpperCase() }}</dd></div>
          </dl>

          <label class="player-info__quality">
            <span>{{ t('转码画质') }}</span>
            <select
              :value="quality"
              :aria-label="t('转码画质')"
              @change="changeQuality(($event.target as HTMLSelectElement).value)"
            >
              <option v-for="profile in profiles" :key="profile.id" :value="profile.id">{{ t(profile.label) }}</option>
            </select>
          </label>
          <p class="player-info__quality-hint">{{ t('仅重封装或转码时生效；直链播放始终使用原始文件。') }}</p>

          <p class="player-info__tip">
            {{ t('直链秒开、不占 CPU；当容器或编码不被浏览器支持时，服务端会自动选择重封装或 H.264 / AAC 实时转码。触屏设备上：左半屏上下滑调亮度，右半屏上下滑调音量，横滑快进快退，长按 2× 倍速。') }}
          </p>
        </aside>
      </transition>

      <!-- Watch party panel -->
      <transition name="info">
        <aside v-if="showParty && party.active" class="player-party" :aria-label="t('一起看放映厅')">
          <header class="party-head">
            <div>
              <h3><Users :size="16" /> {{ t('一起看 · 放映厅') }}</h3>
              <p class="party-code">{{ t('房间号') }} <strong>{{ party.roomId }}</strong> · {{ party.isHost ? t('你是房主') : t('跟随房主播放') }}</p>
            </div>
            <button class="player-info__close" type="button" :aria-label="t('收起放映厅')" @click="showParty = false"><X :size="16" /></button>
          </header>

          <div class="party-invite">
            <code class="party-invite__link">{{ inviteLink }}</code>
            <button class="party-copy" type="button" @click="copyInvite">
              <Check v-if="copyState" :size="14" />
              <Copy v-else :size="14" />
              {{ copyState ? t('已复制') : t('复制链接') }}
            </button>
          </div>

          <div class="party-members">
            <span v-for="member in party.members" :key="member.userId" class="party-member" :class="{ host: member.isHost }">
              <Crown v-if="member.isHost" :size="12" />
              {{ member.name }}<small v-if="member.userId === auth.user?.id">{{ t('（我）') }}</small>
            </span>
            <span class="party-conn" :class="{ on: party.connected }">{{ party.connected ? t('已同步') : t('连接中…') }}</span>
          </div>

          <div ref="chatList" class="party-chat">
            <p v-if="!partyMessages.length" class="party-chat__empty">{{ t('还没有消息，和朋友打个招呼吧。') }}</p>
            <div v-for="(message, index) in partyMessages" :key="index" class="party-msg" :class="{ mine: message.userId === auth.user?.id }">
              <strong>{{ message.name }}</strong>
              <span>{{ message.text }}</span>
            </div>
          </div>

          <form class="party-form" @submit.prevent="sendChat">
            <input
              v-model="chatDraft"
              type="text"
              maxlength="300"
              :placeholder="t('说点什么…')"
              :aria-label="t('聊天消息')"
              :disabled="!party.connected"
            />
            <button class="party-send" type="submit" :disabled="!chatDraft.trim() || !party.connected" :aria-label="t('发送')"><Send :size="16" /></button>
          </form>
          <p class="party-note">
            {{ party.isHost ? t('你是房主，播放、暂停与拖动进度都会同步给所有人。') : t('只有房主可以控制播放；你的播放进度会自动跟随房主。') }}
          </p>
          <button class="party-leave" type="button" @click="leaveParty(true, true)">{{ party.isHost ? t('结束放映厅') : t('离开放映厅') }}</button>
        </aside>
      </transition>

      <!-- Bottom hint -->
      <footer class="player-hint" :class="{ visible: controlsVisible }">
        <span class="hide-sm">{{ t('空格 播放 / 暂停 · ← → 快退快进 · F 全屏 · P 画中画 · 双击全屏') }}</span>
        <span v-if="nextTarget" class="player-hint__next">
          {{ t(nextIsEpisode ? '下一集：{title}' : '下一项：{title}', { title: nextTarget.title }) }}
        </span>
      </footer>
    </template>
  </div>
</template>

<style scoped>
.player-view {
  position: fixed;
  inset: 0;
  z-index: 80;
  background: #000;
  overflow: hidden;
  color: #fff;
  user-select: none;
  touch-action: none;
}
.player-stage {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  /* Keep Artplayer's internal z-indexes (controls/menus up to 120) inside the stage so they
     never sit above our custom overlays (top bar, info/party panels, skip button, menus). */
  isolation: isolate;
  z-index: 1;
}
.player-brightness {
  position: absolute;
  inset: 0;
  z-index: 22;
  background: #000;
  pointer-events: none;
  transition: opacity 0.12s linear;
}
.player-hud {
  position: absolute;
  left: 50%;
  top: 18%;
  transform: translateX(-50%);
  z-index: 40;
  display: inline-flex;
  align-items: center;
  gap: 9px;
  padding: 12px 20px;
  border-radius: 999px;
  font-size: 14.5px;
  font-weight: 600;
  color: #fff;
  background: rgba(10, 12, 22, 0.72);
  border: 1px solid rgba(255, 255, 255, 0.16);
  backdrop-filter: blur(16px);
  box-shadow: 0 16px 40px -14px rgba(0, 0, 0, 0.8);
  pointer-events: none;
  white-space: nowrap;
}
.player-hud svg {
  color: var(--sol-gold-soft);
}
.player-skip {
  position: absolute;
  right: clamp(16px, 2.6vw, 30px);
  bottom: 98px;
  z-index: 32;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 42px;
  padding: 0 20px;
  border-radius: 999px;
  font-size: 14px;
  font-weight: 700;
  color: #1a1206;
  background: var(--sol-gold-grad);
  border: 0;
  box-shadow: 0 14px 34px -12px rgba(246, 182, 75, 0.8);
  transition:
    transform 0.2s var(--sol-ease-spring),
    box-shadow 0.2s;
}
.player-skip:hover {
  transform: translateY(-2px) scale(1.03);
}

/* Loading / error state */
.player-state {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 24px;
  text-align: center;
  background: radial-gradient(70% 60% at 50% 40%, #131a33 0%, #070810 70%);
  z-index: 5;
}
.player-state h2 {
  margin-top: 8px;
  font-size: 20px;
  font-weight: 700;
}
.player-state p {
  max-width: 460px;
  font-size: 13.5px;
  line-height: 1.75;
  color: rgba(255, 255, 255, 0.62);
}
.player-state__spinner {
  width: 46px;
  height: 46px;
  border-radius: 50%;
  border: 3px solid rgba(255, 255, 255, 0.14);
  border-top-color: var(--sol-gold);
  animation: sol-spin 0.9s linear infinite;
}
.player-state__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 64px;
  height: 64px;
  border-radius: 22px;
  color: #ffb3b3;
  background: rgba(242, 109, 109, 0.14);
  border: 1px solid rgba(242, 109, 109, 0.3);
}
.player-state__actions {
  display: flex;
  gap: 10px;
  margin-top: 14px;
}

/* Top bar */
.player-top {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  z-index: 30;
  display: flex;
  align-items: center;
  gap: 14px;
  padding: calc(16px + env(safe-area-inset-top)) max(clamp(14px, 2.4vw, 28px), env(safe-area-inset-right)) 46px
    max(clamp(14px, 2.4vw, 28px), env(safe-area-inset-left));
  background: linear-gradient(180deg, rgba(0, 0, 0, 0.78) 0%, rgba(0, 0, 0, 0.4) 55%, transparent 100%);
  transition:
    opacity 0.35s var(--sol-ease),
    transform 0.35s var(--sol-ease);
}
.controls-hidden .player-top {
  opacity: 0;
  transform: translateY(-10px);
  pointer-events: none;
}
.controls-hidden .player-hint {
  opacity: 0;
}
.player-round {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  border-radius: 50%;
  color: #fff;
  background: rgba(16, 19, 34, 0.6);
  border: 1px solid rgba(255, 255, 255, 0.16);
  backdrop-filter: blur(14px);
  transition:
    background 0.2s,
    transform 0.2s;
}
.player-round:hover {
  background: rgba(40, 44, 74, 0.85);
  transform: translateX(-2px);
}
.player-top__title {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 1px;
}
.player-top__title strong {
  font-size: 15.5px;
  font-weight: 600;
  text-shadow: 0 2px 12px rgba(0, 0, 0, 0.6);
}
.player-top__title small {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: rgba(255, 255, 255, 0.62);
}
.mode-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--sol-success);
}
.mode-dot.remux {
  background: var(--sol-gold);
}
.mode-dot.transcode {
  background: var(--sol-blue);
  box-shadow: 0 0 10px rgba(91, 140, 255, 0.85);
}

.player-top__actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.player-pop {
  position: relative;
}
.player-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 38px;
  padding: 0 14px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 500;
  color: rgba(255, 255, 255, 0.9);
  background: rgba(16, 19, 34, 0.58);
  border: 1px solid rgba(255, 255, 255, 0.14);
  backdrop-filter: blur(14px);
  transition:
    background 0.2s,
    border-color 0.2s,
    color 0.2s;
  white-space: nowrap;
}
.player-pill:hover {
  background: rgba(40, 44, 74, 0.82);
}
.player-pill.on {
  color: var(--sol-gold-soft);
  border-color: rgba(246, 182, 75, 0.45);
  background: rgba(246, 182, 75, 0.14);
}
.player-pill--next {
  color: #1a1206;
  font-weight: 700;
  background: var(--sol-gold-grad);
  border-color: transparent;
}
.player-pill--next:hover {
  background: var(--sol-gold-grad);
  filter: brightness(1.06);
}
.spin {
  animation: sol-spin 1s linear infinite;
}

.player-menu {
  position: absolute;
  right: 0;
  top: calc(100% + 8px);
  z-index: 45;
  min-width: 220px;
  max-width: min(320px, 86vw);
  padding: 8px;
  border-radius: 16px;
  display: grid;
  gap: 2px;
  background: rgba(14, 17, 32, 0.96);
  border: 1px solid rgba(255, 255, 255, 0.14);
  box-shadow: 0 24px 60px -20px rgba(0, 0, 0, 0.9);
  backdrop-filter: blur(20px);
}
.player-menu--wide {
  width: 310px;
}
.player-menu__label {
  padding: 4px 10px 6px;
  font-size: 11px;
  letter-spacing: 0.08em;
  color: rgba(255, 255, 255, 0.5);
}
.player-menu__item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 10px;
  border-radius: 10px;
  font-size: 13px;
  text-align: left;
  color: rgba(255, 255, 255, 0.86);
  transition: background 0.15s;
}
.player-menu__item:hover {
  background: rgba(255, 255, 255, 0.07);
}
.player-menu__item.active {
  color: var(--sol-gold-soft);
}
.player-menu__empty {
  padding: 8px 10px;
  font-size: 12.5px;
  color: rgba(255, 255, 255, 0.45);
}
.player-menu__note {
  margin: 4px 0 0;
  padding: 6px 9px;
  border-radius: 8px;
  font-size: 11.5px;
  line-height: 1.5;
  color: #ffd98f;
  background: rgba(246, 182, 75, 0.12);
}
.sub-label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.sub-tag {
  padding: 1px 6px;
  border-radius: 6px;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: #0b0d18;
  background: var(--sol-gold);
}

/* Skip menu blocks */
.skip-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.skip-detect {
  border: 1px solid rgba(246, 182, 75, 0.34);
  background: rgba(246, 182, 75, 0.12);
  color: var(--sol-gold-soft);
  border-radius: 999px;
  padding: 3px 9px;
  font-size: 11px;
  cursor: pointer;
  white-space: nowrap;
}
.skip-detect:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.skip-block {
  display: grid;
  gap: 6px;
  padding: 10px 10px 11px;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.045);
  margin-top: 4px;
}
.skip-block__status {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
}
.skip-block__status strong {
  font-size: 13px;
  font-weight: 700;
}
.skip-block__status small {
  font-size: 11.5px;
  color: rgba(255, 255, 255, 0.55);
  text-align: right;
}
.skip-block__pending {
  font-size: 11.5px;
  color: var(--sol-gold-soft);
}
.skip-block__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.skip-action {
  height: 28px;
  padding: 0 10px;
  border-radius: 8px;
  font-size: 12px;
  color: rgba(255, 255, 255, 0.85);
  background: rgba(255, 255, 255, 0.08);
  border: 1px solid rgba(255, 255, 255, 0.1);
  transition: background 0.15s;
}
.skip-action:hover:not(:disabled) {
  background: rgba(255, 255, 255, 0.16);
}
.skip-action.primary {
  color: #1a1206;
  font-weight: 700;
  background: var(--sol-gold-grad);
  border-color: transparent;
}
.skip-action:disabled {
  opacity: 0.5;
  cursor: default;
}

/* Info panel */
.player-info,
.player-party {
  position: absolute;
  top: calc(80px + env(safe-area-inset-top));
  z-index: 36;
  width: min(372px, calc(100vw - 28px));
  max-height: calc(100dvh - 170px - env(safe-area-inset-top) - env(safe-area-inset-bottom));
  overflow-y: auto;
  padding: 18px 18px 16px;
  border-radius: 22px;
  background: rgba(12, 15, 28, 0.92);
  border: 1px solid rgba(255, 255, 255, 0.14);
  backdrop-filter: blur(26px) saturate(140%);
  box-shadow: 0 34px 80px -26px rgba(0, 0, 0, 0.92);
  user-select: text;
  color: #f4f5f8;
}
.player-info {
  right: max(clamp(14px, 2.4vw, 28px), env(safe-area-inset-right));
}
.player-party {
  left: max(clamp(14px, 2.4vw, 28px), env(safe-area-inset-left));
  display: flex;
  flex-direction: column;
  width: min(340px, calc(100vw - 28px));
  max-height: calc(100dvh - 160px - env(safe-area-inset-top) - env(safe-area-inset-bottom));
  overflow: hidden;
  touch-action: pan-y;
  overscroll-behavior: contain;
}
.player-info {
  touch-action: pan-y;
  overscroll-behavior: contain;
}

.player-info__head,
.party-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}
.player-info__head h3,
.party-head h3 {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14.5px;
  font-weight: 700;
  letter-spacing: 0.02em;
}
.player-info__head h3 svg,
.party-head h3 svg {
  color: var(--sol-gold);
}
.player-info__close {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border-radius: 9px;
  color: rgba(255, 255, 255, 0.6);
  transition:
    background 0.2s,
    color 0.2s;
}
.player-info__close:hover {
  background: rgba(255, 255, 255, 0.08);
  color: #fff;
}
.player-info__mode {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 10px;
  margin-top: 14px;
  padding: 12px 12px;
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.045);
  border: 1px solid rgba(255, 255, 255, 0.07);
}
.mode-badge {
  display: inline-flex;
  align-items: center;
  height: 24px;
  padding: 0 10px;
  border-radius: 8px;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: #06281c;
  background: var(--sol-success);
}
.mode-badge.remux {
  color: #1a1206;
  background: var(--sol-gold);
}
.mode-badge.transcode {
  color: #fff;
  background: linear-gradient(135deg, #5b8cff, #8b6cff);
}
.player-info__mode strong {
  font-size: 12.5px;
  font-weight: 600;
  color: rgba(255, 255, 255, 0.88);
}
.player-info__mode small {
  margin-left: auto;
  font-size: 11.5px;
  color: rgba(255, 255, 255, 0.5);
  font-variant-numeric: tabular-nums;
}
.player-info__why {
  margin-top: 14px;
  font-size: 12.5px;
  color: rgba(255, 255, 255, 0.62);
}
.player-info__reasons {
  display: grid;
  gap: 8px;
  margin-top: 10px;
}
.player-info__reasons li {
  display: grid;
  gap: 4px;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgba(246, 182, 75, 0.07);
  border: 1px solid rgba(246, 182, 75, 0.16);
}
.player-info__reasons code {
  font-family: var(--sol-font-mono);
  font-size: 11px;
  color: var(--sol-gold-soft);
  letter-spacing: 0.02em;
  background: none;
  padding: 0;
}
.player-info__reasons span {
  font-size: 12.5px;
  line-height: 1.6;
  color: rgba(255, 255, 255, 0.82);
}
.player-info__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 12px;
  margin: 16px 0 0;
}
.player-info__grid div {
  padding: 9px 11px;
  border-radius: 11px;
  background: rgba(255, 255, 255, 0.035);
}
.player-info__grid dt {
  font-size: 11px;
  color: rgba(255, 255, 255, 0.45);
  letter-spacing: 0.04em;
}
.player-info__grid dd {
  margin: 2px 0 0;
  font-size: 12.5px;
  font-weight: 500;
  color: rgba(255, 255, 255, 0.9);
  word-break: break-all;
}
.player-info__quality {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 12px;
  padding: 9px 11px;
  border-radius: 11px;
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid rgba(255, 255, 255, 0.09);
  font-size: 12.5px;
  color: var(--sol-text-2);
}
.player-info__quality select {
  height: 30px;
  padding: 0 26px 0 10px;
  border-radius: 9px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: rgba(8, 10, 20, 0.65);
  color: #fff;
  font-size: 12.5px;
}
.player-info__quality-hint {
  margin: 6px 2px 0;
  font-size: 11.5px;
  color: var(--sol-text-3);
}
.player-info__tip {
  margin-top: 14px;
  font-size: 11.5px;
  line-height: 1.7;
  color: rgba(255, 255, 255, 0.45);
}

/* Watch party panel */
.party-code {
  margin-top: 4px;
  font-size: 12px;
  color: rgba(255, 255, 255, 0.6);
}
.party-code strong {
  color: var(--sol-gold-soft);
  letter-spacing: 0.12em;
  font-family: var(--sol-font-mono);
}
.party-invite {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 12px;
  padding: 6px 6px 6px 10px;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid rgba(255, 255, 255, 0.08);
}
.party-invite__link {
  flex: 1;
  min-width: 0;
  background: none;
  padding: 0;
  color: rgba(255, 255, 255, 0.65);
  font-size: 11px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.party-copy {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 28px;
  padding: 0 10px;
  border-radius: 8px;
  font-size: 12px;
  font-weight: 600;
  color: #1a1206;
  background: var(--sol-gold-grad);
}
.party-members {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 12px;
}
.party-member {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 26px;
  padding: 0 9px;
  border-radius: 999px;
  font-size: 12px;
  background: rgba(255, 255, 255, 0.07);
  border: 1px solid rgba(255, 255, 255, 0.08);
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.party-member small {
  opacity: 0.55;
}
.party-member.host {
  color: var(--sol-gold-soft);
  background: rgba(246, 182, 75, 0.12);
  border-color: rgba(246, 182, 75, 0.28);
}
.party-conn {
  margin-left: auto;
  font-size: 11px;
  color: rgba(255, 255, 255, 0.45);
}
.party-conn.on {
  color: var(--sol-success);
}
.party-chat {
  flex: 1;
  min-height: 110px;
  max-height: 260px;
  overflow-y: auto;
  margin-top: 12px;
  padding: 10px;
  border-radius: 13px;
  background: rgba(0, 0, 0, 0.22);
  display: flex;
  flex-direction: column;
  gap: 8px;
  touch-action: pan-y;
  overscroll-behavior: contain;
}
.party-chat__empty {
  margin: auto;
  font-size: 12px;
  color: rgba(255, 255, 255, 0.4);
}
.party-msg {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px;
  font-size: 13px;
  line-height: 1.5;
}
.party-msg strong {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--sol-gold-soft);
}
.party-msg span {
  color: rgba(255, 255, 255, 0.9);
  word-break: break-word;
}
.party-msg.mine strong {
  color: #9db9ff;
}
.party-form {
  display: flex;
  gap: 6px;
  margin-top: 10px;
}
.party-form input {
  flex: 1;
  min-width: 0;
  height: 36px;
  padding: 0 12px;
  border-radius: 11px;
  font-size: 13px;
  color: #fff;
  background: rgba(255, 255, 255, 0.07);
  border: 1px solid rgba(255, 255, 255, 0.12);
  outline: none;
}
.party-form input:focus {
  border-color: rgba(246, 182, 75, 0.6);
}
.party-form input::placeholder {
  color: rgba(255, 255, 255, 0.4);
}
.party-send {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border-radius: 11px;
  color: #1a1206;
  background: var(--sol-gold-grad);
}
.party-send:disabled {
  opacity: 0.45;
  cursor: default;
}
.party-note {
  margin-top: 8px;
  font-size: 11px;
  line-height: 1.6;
  color: rgba(255, 255, 255, 0.45);
}
.party-leave {
  margin-top: 10px;
  height: 34px;
  border-radius: 10px;
  font-size: 12.5px;
  font-weight: 600;
  color: rgba(255, 255, 255, 0.8);
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(255, 255, 255, 0.1);
  transition: all 0.2s;
}
.party-leave:hover {
  color: #ffb3b3;
  border-color: rgba(242, 109, 109, 0.4);
  background: rgba(242, 109, 109, 0.1);
}

/* Hint */
.player-hint {
  position: absolute;
  left: 0;
  right: 0;
  bottom: calc(82px + env(safe-area-inset-bottom));
  z-index: 25;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 0 max(clamp(16px, 2.6vw, 30px), env(safe-area-inset-right)) 0 max(clamp(16px, 2.6vw, 30px), env(safe-area-inset-left));
  font-size: 12px;
  color: rgba(255, 255, 255, 0.5);
  pointer-events: none;
  transition: opacity 0.35s;
}
.player-hint__next {
  color: rgba(255, 255, 255, 0.68);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.info-enter-active,
.info-leave-active {
  transition:
    opacity 0.25s var(--sol-ease),
    transform 0.3s var(--sol-ease-out);
}
.info-enter-from,
.info-leave-to {
  opacity: 0;
  transform: translateX(14px);
}

@media (max-width: 900px), (max-height: 500px) {
  .hide-sm,
  .hide-xs {
    display: none !important;
  }
  .player-top {
    flex-wrap: wrap;
    row-gap: 8px;
    padding-top: calc(10px + env(safe-area-inset-top));
    padding-right: max(12px, env(safe-area-inset-right));
    padding-bottom: 20px;
    padding-left: max(12px, env(safe-area-inset-left));
    gap: 8px;
  }
  .player-top__title {
    flex: 1 1 0;
    min-width: 0;
  }
  .player-top__actions {
    order: 3;
    flex: 0 0 100%;
    gap: 4px;
    justify-content: flex-start;
    overflow-x: auto;
    padding-bottom: 1px;
    scrollbar-width: none;
    touch-action: pan-x;
  }
  .player-top__actions::-webkit-scrollbar {
    display: none;
  }
  .player-pill {
    flex: 0 0 36px;
    width: 36px;
    height: 36px;
    padding: 0;
    justify-content: center;
  }
  .player-pill--next {
    flex-basis: 36px;
    width: 36px;
  }
  .player-menu {
    position: fixed;
    left: max(10px, env(safe-area-inset-left));
    right: max(10px, env(safe-area-inset-right));
    top: calc(104px + env(safe-area-inset-top));
    min-width: 0;
    width: auto;
    max-width: none;
    max-height: calc(100dvh - 124px - env(safe-area-inset-top) - env(safe-area-inset-bottom));
    overflow-y: auto;
    touch-action: pan-y;
    overscroll-behavior: contain;
  }
  .player-menu--wide {
    width: auto;
  }
  .player-menu input,
  .player-menu select,
  .player-menu button,
  .player-menu label {
    touch-action: manipulation;
  }
  .player-hud {
    top: calc(26% + env(safe-area-inset-top));
  }
  .player-hint {
    display: none;
  }
  .player-info {
    top: calc(104px + env(safe-area-inset-top));
    right: max(10px, env(safe-area-inset-right));
    left: max(10px, env(safe-area-inset-left));
    width: auto;
    max-height: calc(100dvh - 120px - env(safe-area-inset-top) - env(safe-area-inset-bottom));
  }
  .player-party {
    top: calc(104px + env(safe-area-inset-top));
    right: max(10px, env(safe-area-inset-right));
    left: max(10px, env(safe-area-inset-left));
    width: auto;
    max-height: calc(100dvh - 120px - env(safe-area-inset-top) - env(safe-area-inset-bottom));
  }
  .player-skip {
    bottom: calc(86px + env(safe-area-inset-bottom));
    right: max(14px, env(safe-area-inset-right));
  }
}

/* Danmaku, online subtitles & casting */
.danmaku-canvas {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
  z-index: 4;
}
.danmaku-menu {
  width: 260px;
  gap: 10px;
  padding: 12px;
}
.danmaku-toggle {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  cursor: pointer;
}
.danmaku-slider,
.danmaku-words {
  display: grid;
  gap: 4px;
  font-size: 11.5px;
  color: rgba(244, 245, 248, 0.68);
}
.danmaku-slider input[type='range'] {
  width: 100%;
  accent-color: var(--sol-gold, #f6b64b);
}
.danmaku-words input,
.sub-online__search input {
  width: 100%;
  min-width: 0;
  padding: 6px 8px;
  border-radius: 8px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: rgba(255, 255, 255, 0.06);
  color: inherit;
  font-size: 12px;
}
.danmaku-retry {
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid rgba(246, 182, 75, 0.35);
  background: rgba(246, 182, 75, 0.12);
  color: var(--sol-gold-soft);
  font-size: 12px;
  cursor: pointer;
}
.sub-online {
  margin-top: 6px;
  padding-top: 8px;
  border-top: 1px solid rgba(255, 255, 255, 0.1);
  display: grid;
  gap: 8px;
}
.sub-online__search {
  display: flex;
  gap: 6px;
}
.sub-online__search button,
.sub-online__list button,
.sub-ai button,
.cast-list button,
.cast-refresh {
  flex-shrink: 0;
  padding: 5px 10px;
  border-radius: 8px;
  border: 1px solid rgba(255, 255, 255, 0.16);
  background: rgba(255, 255, 255, 0.08);
  color: inherit;
  font-size: 11.5px;
  cursor: pointer;
}
.sub-online__search button:hover:not(:disabled),
.sub-online__list button:hover:not(:disabled),
.sub-ai button:hover:not(:disabled),
.cast-list button:hover:not(:disabled),
.cast-refresh:hover:not(:disabled) {
  background: rgba(246, 182, 75, 0.2);
  border-color: rgba(246, 182, 75, 0.5);
}
.sub-online__list,
.cast-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 6px;
  max-height: 160px;
  overflow: auto;
  touch-action: pan-y;
  overscroll-behavior: contain;
}
.sub-online__list li,
.cast-list li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.sub-online__list li > div {
  min-width: 0;
}
.sub-online__list strong {
  display: block;
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 190px;
}
.sub-online__list small {
  font-size: 10.5px;
  color: rgba(244, 245, 248, 0.5);
}
.sub-ai {
  display: flex;
  gap: 6px;
  align-items: center;
}
.sub-ai select {
  flex: 1;
  min-width: 0;
  padding: 5px 6px;
  border-radius: 8px;
  border: 1px solid rgba(255, 255, 255, 0.16);
  background: rgba(255, 255, 255, 0.06);
  color: inherit;
  font-size: 11.5px;
}
.sub-ai button {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.cast-list__name {
  font-size: 12.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cast-refresh {
  width: 100%;
  margin-top: 4px;
}
.cast-active {
  display: flex;
  gap: 6px;
  margin-bottom: 6px;
}
.cast-active button {
  flex: 1;
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid rgba(255, 255, 255, 0.16);
  background: rgba(255, 255, 255, 0.08);
  color: inherit;
  font-size: 12px;
  cursor: pointer;
}
.cast-active button:hover:not(:disabled) {
  background: rgba(246, 182, 75, 0.2);
  border-color: rgba(246, 182, 75, 0.5);
}
.skip-block__status small.suggested {
  color: var(--sol-gold, #f6b64b);
}
</style>
