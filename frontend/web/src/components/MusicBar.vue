<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted } from 'vue'
import {
  ChevronDown,
  Loader2,
  Music,
  Pause,
  Play,
  Repeat,
  Repeat1,
  Shuffle,
  SkipBack,
  SkipForward,
  Volume2,
  VolumeX,
  X,
} from 'lucide-vue-next'
import { t } from '@/lib/i18n'
import { formatClock, formatDuration, gradientFor } from '@/lib/media'
import { usePlayerStore } from '@/stores/player'

const player = usePlayerStore()

function onMediaKey(event: Event) {
  const action = (event as CustomEvent).detail
  if (document.querySelector('.player-view')) return
  if (!player.current) return
  if (action === 'playpause') player.toggle()
  else if (action === 'next') void player.next()
  else if (action === 'prev') void player.prev()
  else if (action === 'stop' && player.playing) player.toggle()
}

function onKeydown(event: KeyboardEvent) {
  if (event.key !== 'Escape' || event.defaultPrevented || !player.expanded) return
  event.preventDefault()
  event.stopPropagation()
  player.expanded = false
}

onMounted(() => {
  player.init()
  window.addEventListener('solune:media-key', onMediaKey)
  window.addEventListener('keydown', onKeydown)
})
onBeforeUnmount(() => {
  window.removeEventListener('solune:media-key', onMediaKey)
  window.removeEventListener('keydown', onKeydown)
})

const track = computed(() => player.current)
const artGradient = computed(() => gradientFor(track.value?.album || track.value?.title || 'solune'))
const glyph = computed(() => (track.value?.album || track.value?.title || '拾').slice(0, 1))
const repeatLabel = computed(() =>
  player.repeat === 'one' ? t('单曲循环') : player.repeat === 'all' ? t('列表循环') : t('顺序播放'),
)
const queueLength = computed(() => player.queue.length)

function onSeek(event: Event) {
  const input = event.target as HTMLInputElement
  player.seekRatio(Number(input.value) / 1000)
}

function onVolume(event: Event) {
  const input = event.target as HTMLInputElement
  player.setVolume(Number(input.value) / 100)
}
</script>

<template>
  <div v-if="track" class="mbar" role="region" :aria-label="t('音乐播放器')">
    <span class="mbar__glow"></span>
    <div class="mbar__inner">
      <div class="mbar__meta">
        <button
          class="mbar__cover"
          type="button"
          :style="{ background: artGradient }"
          :aria-label="t('展开正在播放')"
          @click="player.expanded = true"
        >
          <Music :size="17" />
          <span>{{ glyph }}</span>
        </button>
        <div class="mbar__text">
          <strong class="clamp-1">{{ track.title }}</strong>
          <span class="clamp-1">
            {{ track.artist || t('未知歌手') }}<template v-if="track.album"> · {{ track.album }}</template>
          </span>
        </div>
      </div>

      <div class="mbar__center">
        <div class="mbar__controls">
          <button
            class="mbar__btn hide-sm"
            :class="{ on: player.repeat !== 'off' }"
            type="button"
            :title="repeatLabel"
            :aria-label="repeatLabel"
            @click="player.cycleRepeat()"
          >
            <Repeat1 v-if="player.repeat === 'one'" :size="17" />
            <Repeat v-else :size="17" />
          </button>
          <button class="mbar__btn" type="button" :aria-label="t('上一首')" @click="player.prev()">
            <SkipBack :size="19" fill="currentColor" />
          </button>
          <button
            class="mbar__play"
            type="button"
            :aria-label="player.playing ? t('暂停') : t('播放')"
            @click="player.toggle()"
          >
            <Loader2 v-if="player.loading" class="spin" :size="18" />
            <Pause v-else-if="player.playing" :size="19" fill="currentColor" />
            <Play v-else :size="19" fill="currentColor" class="nudge" />
          </button>
          <button class="mbar__btn" type="button" :aria-label="t('下一首')" @click="player.next()">
            <SkipForward :size="19" fill="currentColor" />
          </button>
          <button
            class="mbar__btn hide-sm"
            :class="{ on: player.shuffle }"
            type="button"
            :title="t('随机播放')"
            :aria-label="t('随机播放')"
            @click="player.toggleShuffle()"
          >
            <Shuffle :size="16" />
          </button>
        </div>
        <div class="mbar__progress">
          <span class="time">{{ formatClock(player.currentTime) }}</span>
          <input
            class="range"
            type="range"
            min="0"
            max="1000"
            :value="Math.round(player.progress * 1000)"
            :style="{ '--p': `${player.progress * 100}%` }"
            :aria-label="t('播放进度')"
            @input="onSeek"
          />
          <span class="time">{{ formatClock(player.duration) }}</span>
        </div>
      </div>

      <div class="mbar__side">
        <button class="mbar__btn hide-sm" type="button" :aria-label="player.muted ? t('取消静音') : t('静音')" @click="player.toggleMute()">
          <VolumeX v-if="player.muted" :size="18" />
          <Volume2 v-else :size="18" />
        </button>
        <input
          class="range mbar__vol hide-sm"
          type="range"
          min="0"
          max="100"
          :value="Math.round(player.volume * 100)"
          :style="{ '--p': `${player.volume * 100}%` }"
          :aria-label="t('音量')"
          @input="onVolume"
        />
        <button class="mbar__btn" type="button" :title="t('播放队列')" :aria-label="t('展开正在播放')" @click="player.expanded = true">
          <span class="mbar__count">{{ queueLength }}</span>
        </button>
        <button class="mbar__btn hide-sm" type="button" :title="t('收起播放器')" :aria-label="t('关闭播放器')" @click="player.close()">
          <X :size="18" />
        </button>
      </div>
    </div>
  </div>

  <Teleport to="body">
    <transition name="np">
      <div v-if="player.expanded && track" class="np" role="dialog" aria-modal="true" :aria-label="t('正在播放')">
        <div class="np__bg" :style="{ background: artGradient }"></div>
        <header class="np__top">
          <button class="btn-icon" type="button" :aria-label="t('收起')" @click="player.expanded = false">
            <ChevronDown :size="20" />
          </button>
          <div class="np__top-title">
            <span>{{ t('正在播放') }}</span>
            <small>{{ t('播放队列 · {count} 首', { count: queueLength }) }}</small>
          </div>
          <button class="btn-icon" type="button" :aria-label="t('关闭播放器')" @click="player.close()">
            <X :size="18" />
          </button>
        </header>

        <div class="np__body">
          <div class="np__main">
            <div class="np__art" :style="{ background: artGradient }">
              <span class="np__art-glyph">{{ glyph }}</span>
              <div class="np__disc" :class="{ spinning: player.playing }"></div>
            </div>
            <div class="np__info">
              <h2 class="clamp-1">{{ track.title }}</h2>
              <p class="clamp-1">
                {{ track.artist || t('未知歌手') }}<template v-if="track.album"> · {{ track.album }}</template>
              </p>
            </div>
            <div class="np__progress">
              <input
                class="range"
                type="range"
                min="0"
                max="1000"
                :value="Math.round(player.progress * 1000)"
                :style="{ '--p': `${player.progress * 100}%` }"
                :aria-label="t('播放进度')"
                @input="onSeek"
              />
              <div class="np__times">
                <span>{{ formatClock(player.currentTime) }}</span>
                <span>{{ formatClock(player.duration) }}</span>
              </div>
            </div>
            <div class="np__controls">
              <button class="np__ctrl" :class="{ on: player.shuffle }" type="button" :aria-label="t('随机播放')" @click="player.toggleShuffle()">
                <Shuffle :size="20" />
              </button>
              <button class="np__ctrl" type="button" :aria-label="t('上一首')" @click="player.prev()">
                <SkipBack :size="26" fill="currentColor" />
              </button>
              <button class="np__play" type="button" :aria-label="player.playing ? t('暂停') : t('播放')" @click="player.toggle()">
                <Loader2 v-if="player.loading" class="spin" :size="28" />
                <Pause v-else-if="player.playing" :size="28" fill="currentColor" />
                <Play v-else :size="28" fill="currentColor" class="nudge" />
              </button>
              <button class="np__ctrl" type="button" :aria-label="t('下一首')" @click="player.next()">
                <SkipForward :size="26" fill="currentColor" />
              </button>
              <button class="np__ctrl" :class="{ on: player.repeat !== 'off' }" type="button" :aria-label="repeatLabel" @click="player.cycleRepeat()">
                <Repeat1 v-if="player.repeat === 'one'" :size="20" />
                <Repeat v-else :size="20" />
              </button>
            </div>
          </div>

          <aside class="np__queue">
            <h3>{{ t('播放队列') }}</h3>
            <ul>
              <li v-for="(item, i) in player.queue" :key="`${item.id}-${i}`">
                <button
                  class="np__qitem"
                  :class="{ active: i === player.index }"
                  type="button"
                  @click="player.playQueue(player.queue, i)"
                >
                  <span class="np__qindex">
                    <span v-if="i === player.index && player.playing" class="np__eq"><i></i><i></i><i></i></span>
                    <template v-else>{{ i + 1 }}</template>
                  </span>
                  <span class="np__qtext">
                    <strong class="clamp-1">{{ item.title }}</strong>
                    <small class="clamp-1">{{ item.artist || t('未知歌手') }}</small>
                  </span>
                  <span class="np__qdur">{{ formatDuration(item.durationMs) }}</span>
                </button>
              </li>
            </ul>
          </aside>
        </div>
      </div>
    </transition>
  </Teleport>
</template>

<style scoped>
.spin {
  animation: sol-spin 1s linear infinite;
}
.nudge {
  margin-left: 2px;
}

/* Shared range slider */
.range {
  -webkit-appearance: none;
  appearance: none;
  width: 100%;
  height: 4px;
  border-radius: 4px;
  background: linear-gradient(90deg, var(--sol-gold) 0%, var(--sol-gold-soft) var(--p, 0%), rgba(255, 255, 255, 0.16) var(--p, 0%));
  cursor: pointer;
  outline: none;
}
.range::-webkit-slider-thumb {
  -webkit-appearance: none;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 0 0 4px rgba(246, 182, 75, 0.22);
  opacity: 0;
  transition: opacity 0.2s;
}
.range::-moz-range-thumb {
  width: 12px;
  height: 12px;
  border: 0;
  border-radius: 50%;
  background: #fff;
  opacity: 0;
}
.range:hover::-webkit-slider-thumb,
.range:focus-visible::-webkit-slider-thumb {
  opacity: 1;
}
.range:hover::-moz-range-thumb {
  opacity: 1;
}

/* ---- Bar ---------------------------------------------------------------- */
.mbar {
  position: fixed;
  left: var(--sol-sidebar-w);
  right: 0;
  bottom: 0;
  z-index: 45;
  height: 78px;
  background: rgba(10, 12, 23, 0.9);
  border-top: 1px solid var(--sol-border);
  backdrop-filter: blur(26px) saturate(150%);
  -webkit-backdrop-filter: blur(26px) saturate(150%);
}
.mbar__glow {
  position: absolute;
  top: -1px;
  left: 0;
  right: 0;
  height: 1px;
  background: linear-gradient(90deg, transparent, rgba(246, 182, 75, 0.65), rgba(139, 108, 255, 0.55), transparent);
  opacity: 0.7;
}
.mbar__inner {
  display: grid;
  grid-template-columns: minmax(180px, 1fr) minmax(320px, 1.4fr) minmax(180px, 1fr);
  align-items: center;
  gap: 20px;
  height: 100%;
  max-width: var(--sol-page-max);
  margin-inline: auto;
  padding: 0 clamp(14px, 2.2vw, 28px);
}
.mbar__meta {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}
.mbar__cover {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  width: 48px;
  height: 48px;
  border-radius: 12px;
  color: rgba(255, 255, 255, 0.92);
  box-shadow:
    inset 0 0 0 1px rgba(255, 255, 255, 0.2),
    0 8px 20px -8px rgba(0, 0, 0, 0.7);
  overflow: hidden;
  transition: transform 0.25s var(--sol-ease-spring);
}
.mbar__cover:hover {
  transform: scale(1.06);
}
.mbar__cover svg {
  position: absolute;
  right: 5px;
  bottom: 5px;
  opacity: 0.55;
}
.mbar__cover span {
  font-weight: 800;
  font-size: 20px;
}
.mbar__text {
  display: grid;
  gap: 1px;
  min-width: 0;
}
.mbar__text strong {
  font-size: 14px;
  font-weight: 600;
}
.mbar__text span {
  font-size: 12px;
  color: var(--sol-text-3);
}
.mbar__center {
  display: grid;
  gap: 4px;
  min-width: 0;
}
.mbar__controls {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 14px;
}
.mbar__btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: 50%;
  color: var(--sol-text-2);
  transition:
    color 0.2s,
    background 0.2s,
    transform 0.2s;
}
.mbar__btn:hover {
  color: #fff;
  background: var(--sol-surface-2);
  transform: translateY(-1px);
}
.mbar__btn.on {
  color: var(--sol-gold);
}
.mbar__play {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border-radius: 50%;
  color: #1a1206;
  background: var(--sol-gold-grad);
  box-shadow: 0 6px 18px -8px rgba(246, 182, 75, 0.8);
  transition: transform 0.2s var(--sol-ease-spring);
}
.mbar__play:hover {
  transform: scale(1.07);
}
.mbar__count {
  font-size: 11px;
  min-width: 22px;
  height: 20px;
  padding: 0 5px;
  border-radius: 7px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: var(--sol-surface-2);
  border: 1px solid var(--sol-border);
  color: var(--sol-text-2);
}
.mbar__progress {
  display: flex;
  align-items: center;
  gap: 10px;
}
.mbar__progress .time {
  flex: 0 0 36px;
  font-size: 11px;
  color: var(--sol-text-3);
  text-align: center;
  font-variant-numeric: tabular-nums;
}
.mbar__progress .range {
  flex: 1;
}
.mbar__side {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
}
.mbar__vol {
  width: 84px !important;
  flex: 0 0 84px;
}

/* ---- Now Playing overlay ------------------------------------------------- */
.np {
  position: fixed;
  inset: 0;
  z-index: 100;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: rgba(6, 7, 14, 0.88);
  backdrop-filter: blur(42px) saturate(140%);
  -webkit-backdrop-filter: blur(42px) saturate(140%);
}
.np__bg {
  position: absolute;
  inset: -12%;
  filter: blur(120px);
  opacity: 0.26;
  transform: scale(1.1);
  pointer-events: none;
}
.np__top {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: max(20px, env(safe-area-inset-top)) max(clamp(18px, 3vw, 36px), env(safe-area-inset-right)) 20px
    max(clamp(18px, 3vw, 36px), env(safe-area-inset-left));
}
.np__top-title {
  display: grid;
  text-align: center;
  line-height: 1.3;
}
.np__top-title span {
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.14em;
  color: var(--sol-text-2);
}
.np__top-title small {
  font-size: 11.5px;
  color: var(--sol-text-3);
}
.np__body {
  position: relative;
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 370px;
  gap: clamp(24px, 4vw, 64px);
  padding: 6px clamp(20px, 4.5vw, 72px) 36px;
}
.np__main {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 20px;
  min-width: 0;
}
.np__art {
  position: relative;
  display: grid;
  place-items: center;
  width: min(40vh, 360px);
  aspect-ratio: 1;
  border-radius: 30px;
  overflow: hidden;
  box-shadow:
    inset 0 0 0 1px rgba(255, 255, 255, 0.2),
    0 40px 90px -30px rgba(0, 0, 0, 0.9);
}
.np__art-glyph {
  position: absolute;
  left: 22px;
  top: 16px;
  font-size: 46px;
  font-weight: 800;
  color: rgba(255, 255, 255, 0.9);
  text-shadow: 0 8px 30px rgba(0, 0, 0, 0.32);
}
.np__disc {
  position: relative;
  width: 62%;
  aspect-ratio: 1;
  border-radius: 50%;
  background:
    radial-gradient(circle, rgba(8, 10, 18, 0.9) 0 8%, transparent 9%),
    radial-gradient(circle, transparent 0 30%, rgba(255, 255, 255, 0.14) 31% 32%, transparent 33% 48%, rgba(255, 255, 255, 0.1) 49% 50%, transparent 51%),
    repeating-radial-gradient(circle, rgba(12, 14, 24, 0.7) 0 2px, rgba(24, 27, 44, 0.7) 2px 4px);
  box-shadow:
    inset 0 0 0 1px rgba(255, 255, 255, 0.18),
    0 16px 40px -12px rgba(0, 0, 0, 0.75);
}
.np__disc.spinning {
  animation: sol-spin 16s linear infinite;
}
.np__info {
  text-align: center;
  max-width: 520px;
}
.np__info h2 {
  font-size: clamp(20px, 2.2vw, 28px);
  font-weight: 700;
  letter-spacing: 0.01em;
}
.np__info p {
  margin-top: 4px;
  font-size: 14px;
  color: var(--sol-text-2);
}
.np__progress {
  width: min(100%, 480px);
}
.np__times {
  display: flex;
  justify-content: space-between;
  margin-top: 8px;
  font-size: 11.5px;
  color: var(--sol-text-3);
}
.np__controls {
  display: flex;
  align-items: center;
  gap: clamp(14px, 1.8vw, 24px);
}
.np__ctrl {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  border-radius: 50%;
  color: var(--sol-text-2);
  transition:
    color 0.2s,
    background 0.2s,
    transform 0.2s;
}
.np__ctrl:hover {
  color: #fff;
  background: var(--sol-surface-2);
  transform: translateY(-1px);
}
.np__ctrl.on {
  color: var(--sol-gold);
}
.np__play {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 68px;
  height: 68px;
  border-radius: 50%;
  color: #1a1206;
  background: var(--sol-gold-grad);
  box-shadow: 0 18px 44px -16px rgba(246, 182, 75, 0.75);
  transition: transform 0.25s var(--sol-ease-spring);
}
.np__play:hover {
  transform: scale(1.06);
}
.np__queue {
  display: flex;
  flex-direction: column;
  min-height: 0;
  padding-top: 10px;
}
.np__queue h3 {
  margin-bottom: 12px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.16em;
  color: var(--sol-text-3);
}
.np__queue ul {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: grid;
  align-content: start;
  gap: 4px;
  padding-right: 6px;
}
.np__qitem {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  padding: 9px 12px;
  border-radius: 12px;
  text-align: left;
  transition: background 0.18s;
}
.np__qitem:hover {
  background: var(--sol-surface);
}
.np__qitem.active {
  background: var(--sol-surface-2);
}
.np__qindex {
  flex: 0 0 22px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  color: var(--sol-text-3);
}
.np__qitem.active .np__qindex {
  color: var(--sol-gold);
}
.np__qtext {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 1px;
}
.np__qtext strong {
  font-size: 13.5px;
  font-weight: 600;
}
.np__qitem.active .np__qtext strong {
  color: var(--sol-gold-soft);
}
.np__qtext small {
  font-size: 11.5px;
  color: var(--sol-text-3);
}
.np__qdur {
  font-size: 11.5px;
  color: var(--sol-text-3);
}
.np__eq {
  display: inline-flex;
  align-items: flex-end;
  gap: 2px;
  height: 12px;
}
.np__eq i {
  width: 3px;
  height: 100%;
  border-radius: 2px;
  background: var(--sol-gold);
  transform-origin: bottom;
  animation: np-eq 0.9s ease-in-out infinite;
}
.np__eq i:nth-child(2) {
  animation-delay: 0.25s;
}
.np__eq i:nth-child(3) {
  animation-delay: 0.5s;
}
@keyframes np-eq {
  0%,
  100% {
    transform: scaleY(0.35);
  }
  50% {
    transform: scaleY(1);
  }
}

.np-enter-active,
.np-leave-active {
  transition:
    opacity 0.3s var(--sol-ease),
    transform 0.4s var(--sol-ease-out);
}
.np-enter-from,
.np-leave-to {
  opacity: 0;
  transform: translateY(24px);
}

/* ---- Responsive ---------------------------------------------------------- */
@media (max-width: 1023px) {
  .mbar {
    left: 0;
    bottom: calc(var(--sol-tabbar-h) + env(safe-area-inset-bottom));
    height: 68px;
  }
  .mbar__inner {
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 10px;
    padding: 0 12px;
  }
  .mbar__center .mbar__controls .mbar__btn {
    display: none;
  }
  .mbar__controls {
    gap: 6px;
  }
  .mbar__progress {
    display: none;
  }
  .mbar__side .hide-sm,
  .hide-sm {
    display: none !important;
  }
  .mbar__side {
    gap: 2px;
  }
  .mbar__cover {
    width: 42px;
    height: 42px;
  }
  .np__body {
    grid-template-columns: 1fr;
    overflow-y: auto;
    padding-bottom: calc(28px + env(safe-area-inset-bottom));
  }
  .np__queue {
    display: none;
  }
  .np__art {
    width: min(56vw, 300px);
  }
  .np__art-glyph {
    font-size: 36px;
  }
}
</style>
