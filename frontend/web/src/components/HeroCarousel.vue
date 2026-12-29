<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ChevronLeft, ChevronRight, Info, Pause, Play, Star } from 'lucide-vue-next'
import MediaImage from './MediaImage.vue'
import type { Item } from '@/lib/types'
import { t } from '@/lib/i18n'
import { KIND_LABEL_FALLBACK, topKind } from '@/lib/media'
import { useLibraryStore } from '@/stores/library'

const props = defineProps<{ items: Item[] }>()
const router = useRouter()
const libraryStore = useLibraryStore()

const index = ref(0)
const hovered = ref(false)
const focused = ref(false)
const userPaused = ref(false)
const pageHidden = ref(false)
const reduced = ref(false)
let timer: number | undefined
let mediaQuery: MediaQueryList | null = null

const paused = computed(
  () => hovered.value || focused.value || userPaused.value || pageHidden.value || reduced.value,
)

const current = computed<Item | null>(() => props.items[index.value] || null)
const currentKind = computed(() => topKind(current.value?.kind))
const kindLabel = computed(
  () => KIND_LABEL_FALLBACK[currentKind.value] || libraryStore.kindInfoFor(currentKind.value)?.label || '',
)

function restart() {
  if (timer) window.clearInterval(timer)
  timer = undefined
  if (props.items.length > 1 && !paused.value) {
    timer = window.setInterval(() => {
      index.value = (index.value + 1) % props.items.length
    }, 7000)
  }
}

function go(target: number) {
  if (!props.items.length) return
  index.value = (target + props.items.length) % props.items.length
  restart()
}

function onFocusOut(event: FocusEvent) {
  const root = event.currentTarget as HTMLElement | null
  const next = event.relatedTarget as Node | null
  if (!root || !next || !root.contains(next)) focused.value = false
}

function onReducedChange(event: MediaQueryListEvent) {
  reduced.value = event.matches
}

function onVisibilityChange() {
  pageHidden.value = typeof document !== 'undefined' && document.hidden
}

onMounted(() => {
  if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    mediaQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
    reduced.value = mediaQuery.matches
    if (typeof mediaQuery.addEventListener === 'function') {
      mediaQuery.addEventListener('change', onReducedChange)
    } else if (typeof mediaQuery.addListener === 'function') {
      mediaQuery.addListener(onReducedChange)
    }
  }
  if (typeof document !== 'undefined') {
    pageHidden.value = document.hidden
    document.addEventListener('visibilitychange', onVisibilityChange)
  }
  restart()
})
onBeforeUnmount(() => {
  if (timer) window.clearInterval(timer)
  if (mediaQuery) {
    if (typeof mediaQuery.removeEventListener === 'function') {
      mediaQuery.removeEventListener('change', onReducedChange)
    } else if (typeof mediaQuery.removeListener === 'function') {
      mediaQuery.removeListener(onReducedChange)
    }
  }
  if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', onVisibilityChange)
})
watch(
  () => props.items.length,
  () => {
    index.value = 0
    restart()
  },
)
watch(paused, () => restart())

function play() {
  if (current.value) router.push(`/play/${current.value.id}`)
}
function detail() {
  if (current.value) router.push(`/item/${current.value.id}`)
}
</script>

<template>
  <section
    v-if="current"
    class="hero"
    @mouseenter="hovered = true"
    @mouseleave="hovered = false"
    @focusin="focused = true"
    @focusout="onFocusOut"
  >
    <div class="hero__bg">
      <transition name="hero-bg">
        <MediaImage
          :key="current.id"
          class="hero__image"
          :source="current.backdrop || current.poster"
          size="lg"
          :title="current.title"
          :kind="currentKind"
          :alt="current.title"
          eager
        />
      </transition>
    </div>
    <div class="hero__veil"></div>

    <div class="hero__content">
      <transition name="hero-text" mode="out-in">
        <div :key="current.id" class="hero__text">
          <div class="hero__eyebrow">
            <span v-if="kindLabel" class="hero__pill">{{ kindLabel }}</span>
            <span v-if="current.year">{{ current.year }}</span>
            <span v-if="current.rating" class="hero__rating">
              <Star :size="13" fill="currentColor" stroke-width="0" />
              {{ current.rating.toFixed(1) }}
            </span>
            <span v-if="current.genres?.length" class="hero__genres">{{ current.genres.slice(0, 3).join(' / ') }}</span>
          </div>
          <h1 class="hero__title">{{ current.title }}</h1>
          <p v-if="current.originalTitle && current.originalTitle !== current.title" class="hero__orig">
            {{ current.originalTitle }}
          </p>
          <p v-if="current.overview" class="hero__overview clamp-2">{{ current.overview }}</p>
          <div class="hero__actions">
            <button class="btn btn-primary hero__play" type="button" @click="play">
              <Play :size="18" fill="currentColor" stroke-width="0" />
              {{ t('立即播放') }}
            </button>
            <button class="btn btn-ghost" type="button" @click="detail">
              <Info :size="17" />
              {{ t('查看详情') }}
            </button>
          </div>
        </div>
      </transition>
    </div>

    <template v-if="items.length > 1">
      <button class="hero__arrow left" type="button" :aria-label="t('上一部')" @click="go(index - 1)">
        <ChevronLeft :size="22" />
      </button>
      <button class="hero__arrow right" type="button" :aria-label="t('下一部')" @click="go(index + 1)">
        <ChevronRight :size="22" />
      </button>
      <div class="hero__dots">
        <button
          class="hero__pause"
          type="button"
          :aria-label="userPaused ? t('继续自动轮播') : t('暂停自动轮播')"
          :aria-pressed="userPaused"
          :title="userPaused ? t('继续自动轮播') : t('暂停自动轮播')"
          @click="userPaused = !userPaused"
        >
          <Play v-if="userPaused" :size="13" fill="currentColor" stroke-width="0" />
          <Pause v-else :size="13" fill="currentColor" stroke-width="0" />
        </button>
        <button
          v-for="(item, i) in items"
          :key="item.id"
          class="hero__dot"
          :class="{ active: i === index }"
          type="button"
          :aria-label="t('切换到 {title}', { title: item.title })"
          @click="go(i)"
        ></button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.hero {
  position: relative;
  height: clamp(440px, 60vh, 640px);
  margin-top: 6px;
  border-radius: clamp(20px, 2.2vw, 32px);
  overflow: hidden;
  background: #0a0c18;
  border: 1px solid rgba(255, 255, 255, 0.08);
  box-shadow: var(--sol-shadow-lg);
  isolation: isolate;
}
.hero__bg {
  position: absolute;
  inset: 0;
}
.hero__image {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}
.hero__image :deep(img) {
  object-position: center 32%;
  animation: hero-zoom 16s ease-out both;
}
@keyframes hero-zoom {
  from {
    transform: scale(1.02);
  }
  to {
    transform: scale(1.1);
  }
}
.hero__veil {
  position: absolute;
  inset: 0;
  background:
    linear-gradient(90deg, rgba(6, 7, 14, 0.93) 0%, rgba(6, 7, 14, 0.68) 34%, rgba(6, 7, 14, 0.14) 64%, rgba(6, 7, 14, 0.34) 100%),
    linear-gradient(180deg, rgba(6, 7, 14, 0.4) 0%, transparent 24%, rgba(6, 7, 14, 0.04) 52%, rgba(7, 8, 16, 0.95) 100%);
  pointer-events: none;
}
.hero__content {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  padding: clamp(22px, 4vw, 60px);
  padding-bottom: clamp(56px, 6vw, 88px);
}
.hero__text {
  max-width: 640px;
}
.hero__eyebrow {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  font-size: 13.5px;
  color: var(--sol-text-2);
  letter-spacing: 0.02em;
}
.hero__pill {
  display: inline-flex;
  align-items: center;
  height: 26px;
  padding: 0 12px;
  border-radius: 999px;
  font-size: 12.5px;
  font-weight: 700;
  color: #1a1206;
  background: var(--sol-gold-grad);
  box-shadow: 0 8px 22px -10px rgba(246, 182, 75, 0.8);
}
.hero__rating {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--sol-gold-soft);
  font-weight: 700;
}
.hero__genres {
  color: var(--sol-text-3);
}
.hero__title {
  margin: 14px 0 8px;
  font-size: clamp(34px, 4.6vw, 66px);
  font-weight: 800;
  line-height: 1.08;
  letter-spacing: -0.005em;
  text-shadow: 0 14px 44px rgba(0, 0, 0, 0.55);
}
.hero__orig {
  font-family: var(--sol-font-display);
  font-size: clamp(13px, 1.1vw, 15px);
  letter-spacing: 0.06em;
  color: var(--sol-text-3);
  text-transform: uppercase;
}
.hero__overview {
  margin-top: 14px;
  max-width: 560px;
  color: var(--sol-text-2);
  font-size: clamp(13.5px, 1.02vw, 15px);
  line-height: 1.85;
}
.hero__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 26px;
}
.hero__play {
  height: 48px;
  padding: 0 28px;
  font-size: 15px;
}
.hero__arrow {
  position: absolute;
  top: 50%;
  z-index: 3;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  border-radius: 50%;
  color: #fff;
  background: rgba(10, 12, 22, 0.5);
  border: 1px solid rgba(255, 255, 255, 0.16);
  backdrop-filter: blur(14px);
  opacity: 0;
  transform: translateY(-50%);
  transition:
    opacity 0.3s var(--sol-ease),
    background 0.2s,
    transform 0.25s var(--sol-ease);
}
.hero__arrow:hover {
  background: rgba(34, 38, 62, 0.8);
  transform: translateY(-50%) scale(1.06);
}
.hero__arrow.left {
  left: 18px;
}
.hero__arrow.right {
  right: 18px;
}
.hero:hover .hero__arrow,
.hero:focus-within .hero__arrow,
.hero__arrow:focus-visible {
  opacity: 1;
}
.hero__dots {
  position: absolute;
  right: clamp(22px, 3vw, 46px);
  bottom: clamp(20px, 2.4vw, 32px);
  z-index: 3;
  display: flex;
  align-items: center;
  gap: 8px;
}
.hero__pause {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 999px;
  color: #fff;
  background: rgba(10, 12, 22, 0.5);
  border: 1px solid rgba(255, 255, 255, 0.22);
  transition: background 0.2s;
}
.hero__pause:hover,
.hero__pause:focus-visible {
  background: rgba(34, 38, 62, 0.85);
}
.hero__dot {
  width: 8px;
  height: 8px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.3);
  transition:
    width 0.35s var(--sol-ease),
    background 0.35s;
}
.hero__dot:hover {
  background: rgba(255, 255, 255, 0.6);
}
.hero__dot.active {
  width: 30px;
  background: var(--sol-gold-grad);
  box-shadow: 0 0 14px rgba(246, 182, 75, 0.7);
}

/* transitions */
.hero-bg-enter-active,
.hero-bg-leave-active {
  transition: opacity 0.9s var(--sol-ease);
}
.hero-bg-enter-from,
.hero-bg-leave-to {
  opacity: 0;
}
.hero-text-enter-active {
  transition:
    opacity 0.5s var(--sol-ease) 0.05s,
    transform 0.55s var(--sol-ease-out) 0.05s;
}
.hero-text-leave-active {
  transition:
    opacity 0.22s var(--sol-ease),
    transform 0.22s var(--sol-ease);
}
.hero-text-enter-from {
  opacity: 0;
  transform: translateY(16px);
}
.hero-text-leave-to {
  opacity: 0;
  transform: translateY(-8px);
}

@media (max-width: 720px) {
  .hero {
    height: min(74vh, 580px);
    border-radius: 22px;
  }
  .hero__veil {
    background:
      linear-gradient(180deg, rgba(6, 7, 14, 0.32) 0%, rgba(6, 7, 14, 0.05) 26%, rgba(6, 7, 14, 0.62) 58%, rgba(7, 8, 16, 0.97) 100%);
  }
  .hero__content {
    align-items: flex-end;
    padding: 20px 20px 58px;
  }
  .hero__title {
    font-size: clamp(30px, 8.6vw, 42px);
    margin-top: 10px;
  }
  .hero__overview {
    font-size: 13px;
    line-height: 1.7;
    margin-top: 10px;
  }
  .hero__actions {
    margin-top: 18px;
  }
  .hero__play {
    height: 44px;
    padding: 0 22px;
  }
  .hero__arrow {
    display: none;
  }
  .hero__dots {
    left: 20px;
    right: auto;
    bottom: 20px;
  }
}
</style>
