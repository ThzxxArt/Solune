<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Artplayer from 'artplayer'
import Hls from 'hls.js'
import { ArrowLeft, Check, Info, RotateCcw, SkipForward, Subtitles, X } from 'lucide-vue-next'
import { api, errorMessage } from '@/lib/api'
import { detectCapabilities } from '@/lib/capabilities'
import { formatDuration, topKind } from '@/lib/media'
import type { Item, PlaybackDecision } from '@/lib/types'
import { useLibraryStore } from '@/stores/library'
import { useUiStore } from '@/stores/ui'

const route = useRoute()
const router = useRouter()
const ui = useUiStore()
const libraryStore = useLibraryStore()

const stageEl = ref<HTMLDivElement | null>(null)
const item = ref<Item | null>(null)
const decision = ref<PlaybackDecision | null>(null)
const loading = ref(true)
const error = ref('')
const showInfo = ref(false)
const showSubs = ref(false)
const activeSub = ref('off')
const controlsVisible = ref(true)
const playbackTime = ref(0)
const playbackDuration = ref(0)

let art: InstanceType<typeof Artplayer> | null = null
let hls: Hls | null = null
let progressTimer: number | undefined
let hideTimer: number | undefined
let finished = false
let readyHandler: (() => void) | null = null

const kind = computed(() => topKind(item.value?.kind, item.value?.library?.kind))
const titleText = computed(() => {
  const current = item.value
  if (!current) return ''
  if (current.kind.endsWith('.episode') && current.series) return `${current.series.title} · ${current.title}`
  return current.title
})
const modeLabel = computed(() => {
  const mode = decision.value?.mode
  if (mode === 'direct') return '直链播放'
  if (mode === 'remux') return '重封装播放'
  if (mode === 'transcode') return '实时转码'
  return ''
})
const durationForDisplay = computed(() => {
  if (playbackDuration.value > 0) return playbackDuration.value * 1000
  return decision.value?.source.durationMs || 0
})

function goBack() {
  if (window.history.length > 1) router.back()
  else router.push('/')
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

function destroyPlayer() {
  if (progressTimer) {
    window.clearInterval(progressTimer)
    progressTimer = undefined
  }
  if (readyHandler && art) {
    try {
      art.off('ready', readyHandler)
    } catch {
      /* ignore */
    }
  }
  readyHandler = null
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

function applySubtitle(id: string) {
  activeSub.value = id
  const player = art
  if (!player) return
  const video = player.video
  video.querySelectorAll('track[data-solune]').forEach((node) => node.remove())
  if (id === 'off' || !decision.value) return
  const sub = decision.value.subtitles.find((s) => s.id === id)
  if (!sub) return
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

function wake() {
  controlsVisible.value = true
  if (hideTimer) window.clearTimeout(hideTimer)
  hideTimer = window.setTimeout(() => {
    if (art && !art.video.paused && !showInfo.value && !showSubs.value) controlsVisible.value = false
  }, 3500)
}

function mountPlayer(d: PlaybackDecision) {
  if (!stageEl.value) return
  destroyPlayer()
  const isHls = d.url.includes('/hls/') || d.url.endsWith('.m3u8')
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
    lang: 'zh-cn',
    customType: {
      m3u8(video: HTMLMediaElement, url: string, instance: any) {
        if (Hls.isSupported()) {
          hls = new Hls({ maxBufferLength: 40, enableWorker: true })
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
    const p = d.progress
    const totalMs = d.source.durationMs || 0
    if (p && !p.finished && p.positionMs > 5000 && (!totalMs || p.positionMs < totalMs - 5000)) {
      player.currentTime = p.positionMs / 1000
      ui.toast(`已从上次观看位置 ${formatDuration(p.positionMs)} 继续`, 'info', 2600)
    }
    if (d.subtitles.length) applySubtitle(d.subtitles.find((s) => s.default)?.id || 'off')
  }
  player.on('ready', readyHandler)

  player.on('video:timeupdate', () => {
    playbackTime.value = Number(player.currentTime) || 0
    if (Number.isFinite(player.duration) && player.duration > 0) playbackDuration.value = player.duration
  })

  player.on('video:ended', () => {
    finished = true
    void report(true)
    if (d.next) {
      ui.toast(`即将播放下一集：${d.next.title}`, 'info', 1800)
      window.setTimeout(() => {
        if (router.currentRoute.value.name === 'play') router.replace(`/play/${d.next!.id}`)
      }, 1200)
    }
  })

  progressTimer = window.setInterval(() => {
    if (player.video && !player.video.ended) void report(false)
  }, 5000)
  wake()
}

async function load(rawId: string) {
  if (!rawId) return
  loading.value = true
  error.value = ''
  // Report the outgoing progress *before* resetting `finished` so an auto-advanced
  // episode keeps its "watched" flag on the server.
  await report(false)
  destroyPlayer()
  await stopSession()
  finished = false
  showInfo.value = false
  showSubs.value = false
  activeSub.value = 'off'
  playbackTime.value = 0
  playbackDuration.value = 0
  try {
    const capabilities = detectCapabilities()
    const d = await api<PlaybackDecision>('/playback/decide', {
      method: 'POST',
      body: { itemId: rawId, capabilities, preferences: {} },
    })
    decision.value = d
    const detail = await api(`/items/${d.itemId}`)
    item.value = detail.item
    loading.value = false
    await nextTick()
    mountPlayer(d)
  } catch (e) {
    loading.value = false
    error.value = errorMessage(e)
  }
}

async function leave() {
  await report(false)
  destroyPlayer()
  await stopSession()
  if (hideTimer) window.clearTimeout(hideTimer)
}

onMounted(() => void load(String(route.params.itemId || '')))
onBeforeUnmount(() => void leave())

watch(
  () => route.params.itemId,
  (id) => {
    if (route.name === 'play' && id) void load(String(id))
  },
)

function toggleSubs() {
  showSubs.value = !showSubs.value
  showInfo.value = false
}
function toggleInfo() {
  showInfo.value = !showInfo.value
  showSubs.value = false
}
function pickSubtitle(id: string) {
  applySubtitle(id)
  showSubs.value = false
}
function playNext() {
  const next = decision.value?.next
  if (next) router.replace(`/play/${next.id}`)
}
</script>

<template>
  <div class="player-view" :class="{ 'controls-hidden': !controlsVisible && !loading && !error }" @mousemove="wake" @touchstart.passive="wake">
    <!-- Loading -->
    <div v-if="loading" class="player-state">
      <span class="player-state__spinner"></span>
      <h2>正在准备播放…</h2>
      <p>探测客户端能力，并为这部作品选择最佳播放方式</p>
    </div>

    <!-- Error -->
    <div v-else-if="error" class="player-state">
      <span class="player-state__icon"><X :size="26" /></span>
      <h2>无法播放</h2>
      <p>{{ error }}</p>
      <div class="player-state__actions">
        <button class="btn btn-primary" type="button" @click="load(String(route.params.itemId))"><RotateCcw :size="16" /> 重试</button>
        <button class="btn btn-ghost" type="button" @click="goBack"><ArrowLeft :size="16" /> 返回</button>
      </div>
    </div>

    <template v-else>
      <div ref="stageEl" class="player-stage"></div>

      <!-- Top bar -->
      <header class="player-top" :class="{ visible: controlsVisible }">
        <button class="player-round" type="button" aria-label="返回" @click="goBack"><ArrowLeft :size="20" /></button>
        <div class="player-top__title">
          <strong class="clamp-1">{{ titleText }}</strong>
          <small v-if="decision">
            <span class="mode-dot" :class="decision.mode"></span>
            {{ modeLabel }}
            <template v-if="decision.profile"> · {{ decision.profile.label }}</template>
            <template v-if="decision.source.width"> · {{ decision.source.width }}×{{ decision.source.height }}</template>
          </small>
        </div>
        <div class="player-top__actions">
          <div class="player-pop">
            <button class="player-pill" :class="{ on: activeSub !== 'off' }" type="button" @click="toggleSubs">
              <Subtitles :size="16" />
              <span>字幕</span>
            </button>
            <div v-if="showSubs" class="player-menu">
              <p class="player-menu__label">字幕轨道</p>
              <button class="player-menu__item" :class="{ active: activeSub === 'off' }" type="button" @click="pickSubtitle('off')">
                关闭字幕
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
                {{ sub.title }}
                <Check v-if="activeSub === sub.id" :size="14" />
              </button>
              <p v-if="!decision?.subtitles?.length" class="player-menu__empty">没有检测到字幕轨道</p>
            </div>
          </div>
          <button class="player-pill" :class="{ on: showInfo }" type="button" @click="toggleInfo">
            <Info :size="16" />
            <span class="hide-xs">播放信息</span>
          </button>
          <button v-if="decision?.next" class="player-pill player-pill--next" type="button" @click="playNext">
            <SkipForward :size="16" />
            <span class="hide-xs">下一集</span>
          </button>
        </div>
      </header>

      <!-- Explainable playback info -->
      <transition name="info">
        <aside v-if="showInfo && decision" class="player-info">
          <header class="player-info__head">
            <h3><Info :size="16" /> 播放信息</h3>
            <button class="player-info__close" type="button" aria-label="关闭" @click="showInfo = false"><X :size="16" /></button>
          </header>

          <div class="player-info__mode">
            <span class="mode-badge" :class="decision.mode">{{ modeLabel }}</span>
            <strong v-if="decision.profile">{{ decision.profile.label }} · 上限 {{ decision.profile.maxrateKbps }} kbps</strong>
            <small>{{ formatDuration(playbackTime * 1000) }} / {{ formatDuration(durationForDisplay) }}</small>
          </div>

          <p class="player-info__why">播放决策引擎给出的原因 —— 每一次转码都有据可查：</p>
          <ul class="player-info__reasons">
            <li v-for="reason in decision.reasons" :key="reason.code">
              <code>{{ reason.code }}</code>
              <span>{{ reason.detail }}</span>
            </li>
          </ul>

          <dl class="player-info__grid">
            <div><dt>传输方式</dt><dd>{{ decision.mode === 'direct' ? 'HTTP Range 直链' : 'HLS · fMP4 分片' }}</dd></div>
            <div><dt>源容器</dt><dd>{{ decision.source.container || '—' }}</dd></div>
            <div><dt>视频编码</dt><dd>{{ decision.source.videoCodec || '—' }}</dd></div>
            <div><dt>音频编码</dt><dd>{{ decision.source.audioCodec || '—' }}</dd></div>
            <div><dt>字幕轨道</dt><dd>{{ decision.subtitles.length }} 条</dd></div>
            <div><dt>播放模式</dt><dd>{{ decision.mode.toUpperCase() }}</dd></div>
          </dl>

          <p class="player-info__tip">
            直链秒开、不占 CPU；当容器或编码不被浏览器支持时，服务端会自动选择重封装或 H.264 / AAC 实时转码。
          </p>
        </aside>
      </transition>

      <!-- Bottom hint -->
      <footer class="player-hint" :class="{ visible: controlsVisible }">
        <span class="hide-sm">空格 播放 / 暂停 · ← → 快退快进 · F 全屏 · P 画中画 · 双击全屏</span>
        <span v-if="decision?.next" class="player-hint__next">下一集：{{ decision.next.title }}</span>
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
}
.player-stage {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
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
  padding: 16px clamp(14px, 2.4vw, 28px) 46px;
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
.player-menu__label {
  padding: 4px 10px 6px;
  font-size: 11px;
  letter-spacing: 0.12em;
  color: rgba(255, 255, 255, 0.45);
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

/* Info panel */
.player-info {
  position: absolute;
  top: 80px;
  right: clamp(14px, 2.4vw, 28px);
  z-index: 36;
  width: min(372px, calc(100vw - 28px));
  max-height: calc(100dvh - 170px);
  overflow-y: auto;
  padding: 18px 18px 16px;
  border-radius: 22px;
  background: rgba(12, 15, 28, 0.9);
  border: 1px solid rgba(255, 255, 255, 0.14);
  backdrop-filter: blur(26px) saturate(140%);
  box-shadow: 0 34px 80px -26px rgba(0, 0, 0, 0.92);
  user-select: text;
}
.player-info__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.player-info__head h3 {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14.5px;
  font-weight: 700;
  letter-spacing: 0.02em;
}
.player-info__head h3 svg {
  color: var(--sol-gold);
}
.player-info__close {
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
.player-info__tip {
  margin-top: 14px;
  font-size: 11.5px;
  line-height: 1.7;
  color: rgba(255, 255, 255, 0.45);
}

/* Hint */
.player-hint {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 82px;
  z-index: 25;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 0 clamp(16px, 2.6vw, 30px);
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

@media (max-width: 700px) {
  .hide-sm,
  .hide-xs {
    display: none !important;
  }
  .player-top {
    padding-top: 12px;
    gap: 10px;
  }
  .player-pill {
    width: 38px;
    height: 38px;
    padding: 0;
    justify-content: center;
  }
  .player-pill--next {
    width: 38px;
  }
  .player-hint {
    display: none;
  }
  .player-info {
    top: 70px;
  }
}
</style>
