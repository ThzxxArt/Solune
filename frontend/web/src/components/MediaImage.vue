<script setup lang="ts">
import { computed, ref, watch, type Component } from 'vue'
import { Clapperboard, Film, Image as ImageIcon, Library, Mic, Music, Sparkles, Tv, Zap } from 'lucide-vue-next'
import { mediaUrl, type ImageSize } from '@/lib/media'

const props = withDefaults(
  defineProps<{
    source?: string | null
    size?: ImageSize
    alt?: string
    title?: string
    kind?: string
    icon?: string
    eager?: boolean
  }>(),
  { source: null, size: 'md', alt: '', title: '', kind: '', icon: '', eager: false },
)

const loaded = ref(false)
const failed = ref(false)
const url = computed(() => (props.source ? mediaUrl(props.source, props.size) : ''))
watch([() => props.source, url], () => {
  // A failed image (e.g. transient network/401) must retry when the source or auth token changes.
  loaded.value = false
  failed.value = false
})

const ICONS: Record<string, Component> = {
  film: Film,
  tv: Tv,
  mic: Mic,
  zap: Zap,
  clapperboard: Clapperboard,
  music: Music,
  image: ImageIcon,
  library: Library,
}
const KIND_ICONS: Record<string, Component> = {
  movie: Film,
  series: Tv,
  variety: Mic,
  short_drama: Zap,
  short_video: Clapperboard,
  music: Music,
  photo: ImageIcon,
}

const PALETTES: [string, string, string][] = [
  ['#1c2a5e', '#5a3aa6', '#ffd27a'],
  ['#3a1418', '#8c3324', '#ffb65c'],
  ['#07302f', '#0f6166', '#8bf0d4'],
  ['#2a1440', '#6e2e97', '#ff9ad5'],
  ['#0c2240', '#1e4e8c', '#93d6ff'],
  ['#33200a', '#8f4e12', '#ffe08a'],
]

const hash = computed(() => {
  let value = 0
  for (const ch of props.title || props.alt || 'solune') value = (value * 31 + ch.codePointAt(0)!) >>> 0
  return value
})
const palette = computed(() => PALETTES[hash.value % PALETTES.length])
const fallbackStyle = computed(() => ({
  background: `radial-gradient(120% 90% at 22% 12%, ${palette.value[2]}4d 0%, transparent 56%), linear-gradient(150deg, ${palette.value[0]} 0%, ${palette.value[1]} 100%)`,
}))
const glyph = computed(() => (props.title || '拾光').slice(0, 2))
const iconComp = computed<Component>(
  () => ICONS[props.icon] || KIND_ICONS[props.kind] || Sparkles,
)
</script>

<template>
  <div class="media-image" :class="{ 'is-loaded': loaded, 'is-fallback': !url || failed }">
    <img
      v-if="url && !failed"
      :src="url"
      :alt="alt || title"
      :loading="eager ? 'eager' : 'lazy'"
      decoding="async"
      draggable="false"
      @load="loaded = true"
      @error="failed = true"
    />
    <div v-else class="fallback" :style="fallbackStyle">
      <span class="fallback-shine"></span>
      <component :is="iconComp" class="fallback-icon" :size="20" :stroke-width="1.6" />
      <span class="fallback-glyph">{{ glyph }}</span>
    </div>
  </div>
</template>

<style scoped>
.media-image {
  position: relative;
  width: 100%;
  height: 100%;
  overflow: hidden;
  background: rgba(255, 255, 255, 0.035);
}
img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  opacity: 0;
  transform: scale(1.05);
  transition:
    opacity 0.7s var(--sol-ease),
    transform 1s var(--sol-ease);
}
.is-loaded img {
  opacity: 1;
  transform: scale(1);
}
.fallback {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  overflow: hidden;
}
.fallback-shine {
  position: absolute;
  inset: 0;
  background: linear-gradient(125deg, transparent 30%, rgba(255, 255, 255, 0.14) 48%, transparent 62%);
  transform: translateX(-30%);
}
.fallback-icon {
  color: rgba(255, 255, 255, 0.72);
  filter: drop-shadow(0 2px 10px rgba(0, 0, 0, 0.35));
}
.fallback-glyph {
  font-weight: 800;
  font-size: clamp(20px, 2.4vw, 34px);
  letter-spacing: 0.08em;
  color: rgba(255, 255, 255, 0.94);
  text-shadow: 0 4px 24px rgba(0, 0, 0, 0.4);
  line-height: 1.2;
  text-align: center;
  padding: 0 10px;
}
</style>
