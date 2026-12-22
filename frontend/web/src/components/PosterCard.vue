<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { Play, Star } from 'lucide-vue-next'
import MediaImage from './MediaImage.vue'
import { t } from '@/lib/i18n'
import type { Item } from '@/lib/types'
import { KIND_LABEL_FALLBACK, topKind } from '@/lib/media'

const props = withDefaults(
  defineProps<{
    item: Item
    aspect?: 'poster' | 'square' | 'video' | 'tall'
    libraryKind?: string
    corner?: string
    showCaption?: boolean
    eager?: boolean
    width?: string
  }>(),
  { aspect: 'poster', libraryKind: '', corner: '', showCaption: true, eager: false, width: '' },
)

const router = useRouter()
const kind = computed(() => topKind(props.item.kind, props.libraryKind))

const cornerText = computed(() => {
  if (props.corner) return props.corner
  if (['series', 'variety', 'short_drama'].includes(kind.value)) return KIND_LABEL_FALLBACK[kind.value] || ''
  if (kind.value === 'short_video' && props.item.extra?.author) return `@${props.item.extra.author}`
  return ''
})

const sub = computed(() => {
  const bits: string[] = []
  if (props.item.extra?.artist) bits.push(String(props.item.extra.artist))
  else if (props.item.extra?.author && props.aspect !== 'poster') bits.push(String(props.item.extra.author))
  else if (props.item.year) bits.push(String(props.item.year))
  const genre = (props.item.genres || [])[0]
  if (genre && props.aspect !== 'square') bits.push(genre)
  if (props.aspect === 'square' && props.item.extra?.trackCount) bits.push(t('{count} 首', { count: props.item.extra.trackCount }))
  return bits.join(' · ')
})

const progressPct = computed(() => {
  const p = props.item.progress
  if (!p || p.finished) return 0
  return Math.round(p.percent * 100)
})

function go() {
  router.push(`/item/${props.item.id}`)
}
</script>

<template>
  <article
    class="pcard"
    :class="[`pcard--${aspect}`, { 'has-caption': showCaption }]"
    :style="width ? { width } : undefined"
    role="link"
    tabindex="0"
    @click="go"
    @keydown.enter="go"
  >
    <div class="pcard__art">
      <MediaImage
        :source="item.poster || item.backdrop"
        :size="aspect === 'square' ? 'lg' : 'md'"
        :title="item.title"
        :kind="kind"
        :alt="item.title"
        :eager="eager"
      />
      <div class="pcard__shade"></div>

      <span v-if="item.rating" class="pcard__rating">
        <Star :size="11" fill="currentColor" stroke-width="0" />
        {{ item.rating.toFixed(1) }}
      </span>
      <span v-if="cornerText" class="pcard__corner">{{ cornerText }}</span>

      <div class="pcard__hover">
        <span class="pcard__play"><Play :size="18" fill="currentColor" stroke-width="0" /></span>
      </div>

      <div v-if="progressPct > 0" class="pcard__progress">
        <span :style="{ width: `${progressPct}%` }"></span>
      </div>
    </div>

    <div v-if="showCaption" class="pcard__caption">
      <h3 class="pcard__title clamp-1">{{ item.title }}</h3>
      <p v-if="sub" class="pcard__sub clamp-1">{{ sub }}</p>
    </div>
  </article>
</template>

<style scoped>
.pcard {
  flex: 0 0 auto;
  width: 176px;
  cursor: pointer;
  outline: none;
}
.pcard--square {
  width: 186px;
}
.pcard--video {
  width: 288px;
}
.pcard--tall {
  width: 150px;
}

.pcard__art {
  position: relative;
  overflow: hidden;
  border-radius: var(--sol-radius);
  background: #0e1120;
  box-shadow: 0 10px 30px -18px rgba(0, 0, 0, 0.8);
  transition:
    transform 0.45s var(--sol-ease-out),
    box-shadow 0.45s var(--sol-ease),
    border-color 0.3s;
  border: 1px solid rgba(255, 255, 255, 0.07);
  aspect-ratio: 2 / 3;
  width: 100%;
}
.pcard--square .pcard__art {
  aspect-ratio: 1 / 1;
}
.pcard--video .pcard__art {
  aspect-ratio: 16 / 9;
}
.pcard--tall .pcard__art {
  aspect-ratio: 9 / 16;
}
.pcard:hover .pcard__art,
.pcard:focus-visible .pcard__art {
  transform: translateY(-6px) scale(1.015);
  box-shadow:
    0 26px 54px -22px rgba(0, 0, 0, 0.9),
    0 0 0 1px rgba(255, 255, 255, 0.12);
}
.pcard__art :deep(img) {
  transition:
    opacity 0.7s var(--sol-ease),
    transform 0.8s var(--sol-ease) !important;
}
.pcard:hover .pcard__art :deep(img) {
  transform: scale(1.07) !important;
}

.pcard__shade {
  position: absolute;
  inset: 0;
  background: linear-gradient(180deg, rgba(5, 6, 12, 0.22) 0%, transparent 32%, transparent 56%, rgba(5, 6, 12, 0.72) 100%);
  opacity: 0.85;
  transition: opacity 0.3s;
  pointer-events: none;
}

.pcard__rating {
  position: absolute;
  top: 10px;
  left: 10px;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  height: 24px;
  padding: 0 8px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  color: var(--sol-gold-soft);
  background: rgba(7, 8, 16, 0.62);
  border: 1px solid rgba(255, 255, 255, 0.12);
  backdrop-filter: blur(10px);
}
.pcard__corner {
  position: absolute;
  top: 10px;
  right: 10px;
  display: inline-flex;
  align-items: center;
  height: 24px;
  padding: 0 8px;
  border-radius: 8px;
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: rgba(255, 255, 255, 0.92);
  background: rgba(7, 8, 16, 0.55);
  border: 1px solid rgba(255, 255, 255, 0.1);
  backdrop-filter: blur(10px);
  max-width: 62%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pcard__hover {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  opacity: 0;
  transition: opacity 0.3s var(--sol-ease);
  background: radial-gradient(60% 45% at 50% 45%, rgba(245, 182, 75, 0.2), transparent 70%);
  pointer-events: none;
}
.pcard:hover .pcard__hover,
.pcard:focus-visible .pcard__hover {
  opacity: 1;
}
.pcard__play {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 48px;
  height: 48px;
  border-radius: 50%;
  color: #1a1206;
  background: var(--sol-gold-grad);
  box-shadow: 0 12px 30px -8px rgba(246, 182, 75, 0.75);
  transform: scale(0.8);
  transition: transform 0.35s var(--sol-ease-spring);
  padding-left: 3px;
}
.pcard:hover .pcard__play {
  transform: scale(1);
}

.pcard__progress {
  position: absolute;
  left: 10px;
  right: 10px;
  bottom: 9px;
  height: 4px;
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.22);
  overflow: hidden;
}
.pcard__progress span {
  display: block;
  height: 100%;
  border-radius: 4px;
  background: var(--sol-gold-grad);
}

.pcard__caption {
  padding: 10px 2px 0;
}
.pcard__title {
  font-size: 14px;
  font-weight: 600;
  letter-spacing: 0.01em;
  color: var(--sol-text);
  line-height: 1.4;
  transition: color 0.2s;
}
.pcard:hover .pcard__title {
  color: #fff;
}
.pcard__sub {
  margin-top: 2px;
  font-size: 12px;
  color: var(--sol-text-3);
}

@media (max-width: 640px) {
  .pcard {
    width: 124px;
  }
  .pcard--square {
    width: 136px;
  }
  .pcard--video {
    width: 232px;
  }
  .pcard--tall {
    width: 128px;
  }
  .pcard__caption {
    padding-top: 8px;
  }
  .pcard__title {
    font-size: 13px;
  }
}
</style>
