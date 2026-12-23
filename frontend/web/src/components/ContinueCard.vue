<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { Play } from 'lucide-vue-next'
import MediaImage from './MediaImage.vue'
import type { ContinueEntry } from '@/lib/types'
import { t } from '@/lib/i18n'
import { KIND_LABEL_FALLBACK, formatDurationLong, subtitleForEpisode, topKind } from '@/lib/media'

const props = defineProps<{ entry: ContinueEntry; libraryKind?: string }>()
const router = useRouter()

const kind = computed(() => topKind(props.entry.series?.kind || props.entry.item.kind, props.libraryKind))
const title = computed(() => props.entry.series?.title || props.entry.item.title)
const isEpisode = computed(() => props.entry.item.kind.endsWith('.episode'))
const episodeLine = computed(() => {
  const item = props.entry.item
  if (isEpisode.value) return subtitleForEpisode(item)
  return KIND_LABEL_FALLBACK[kind.value] || ''
})
const remaining = computed(() => {
  const p = props.entry.progress
  return formatDurationLong(Math.max(0, (p.durationMs || 0) - (p.positionMs || 0)))
})
const percent = computed(() => Math.round((props.entry.progress.percent || 0) * 100))

function play() {
  if (topKind(props.entry.item.kind) === 'music' || props.entry.item.kind.endsWith('.track')) {
    router.push(`/item/${props.entry.series?.id || props.entry.item.id}`)
    return
  }
  router.push(`/play/${props.entry.item.id}`)
}
</script>

<template>
  <article class="ccard" role="link" tabindex="0" @click="play" @keydown.enter="play">
    <div class="ccard__art">
      <MediaImage
        :source="entry.item.backdrop || entry.series?.backdrop || entry.item.poster || entry.series?.poster"
        size="md"
        :title="title"
        :kind="kind"
        :alt="title"
      />
      <div class="ccard__shade"></div>
      <span class="ccard__play"><Play :size="17" fill="currentColor" stroke-width="0" /></span>
      <span class="ccard__time">{{ t('剩余 {time}', { time: remaining }) }}</span>
      <div class="ccard__bar"><span :style="{ width: `${percent}%` }"></span></div>
    </div>
    <div class="ccard__caption">
      <h3 class="clamp-1">{{ title }}</h3>
      <p class="clamp-1">
        <template v-if="isEpisode">{{ episodeLine }} · {{ entry.item.title }}</template>
        <template v-else>{{ episodeLine }}<template v-if="entry.item.year"> · {{ entry.item.year }}</template></template>
      </p>
    </div>
  </article>
</template>

<style scoped>
.ccard {
  flex: 0 0 auto;
  width: 292px;
  cursor: pointer;
  outline: none;
}
.ccard__art {
  position: relative;
  aspect-ratio: 16 / 9;
  border-radius: var(--sol-radius);
  overflow: hidden;
  background: #0e1120;
  border: 1px solid rgba(255, 255, 255, 0.07);
  box-shadow: 0 14px 34px -20px rgba(0, 0, 0, 0.85);
  transition:
    transform 0.4s var(--sol-ease-out),
    box-shadow 0.4s var(--sol-ease);
}
.ccard:hover .ccard__art,
.ccard:focus-visible .ccard__art {
  transform: translateY(-5px);
  box-shadow: 0 24px 50px -22px rgba(0, 0, 0, 0.92);
}
.ccard__shade {
  position: absolute;
  inset: 0;
  background: linear-gradient(180deg, rgba(5, 6, 12, 0.08) 0%, transparent 40%, rgba(5, 6, 12, 0.78) 100%);
  pointer-events: none;
}
.ccard__play {
  position: absolute;
  left: 50%;
  top: 46%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  padding-left: 3px;
  border-radius: 50%;
  color: #1a1206;
  background: var(--sol-gold-grad);
  box-shadow: 0 10px 26px -8px rgba(246, 182, 75, 0.75);
  transform: translate(-50%, -50%) scale(0.86);
  opacity: 0.92;
  transition: transform 0.35s var(--sol-ease-spring);
}
.ccard:hover .ccard__play {
  transform: translate(-50%, -50%) scale(1.06);
}
.ccard__time {
  position: absolute;
  right: 12px;
  bottom: 16px;
  font-size: 12px;
  color: rgba(255, 255, 255, 0.86);
  text-shadow: 0 2px 10px rgba(0, 0, 0, 0.6);
}
.ccard__bar {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 4px;
  background: rgba(255, 255, 255, 0.18);
}
.ccard__bar span {
  display: block;
  height: 100%;
  background: var(--sol-gold-grad);
  box-shadow: 0 0 12px rgba(246, 182, 75, 0.7);
}
.ccard__caption {
  padding: 10px 2px 0;
}
.ccard__caption h3 {
  font-size: 14px;
  font-weight: 600;
  line-height: 1.4;
}
.ccard__caption p {
  margin-top: 2px;
  font-size: 12px;
  color: var(--sol-text-3);
}
@media (max-width: 640px) {
  .ccard {
    width: 236px;
  }
}
</style>
