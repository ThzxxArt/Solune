<script setup lang="ts">
import { ref } from 'vue'
import { ChevronLeft, ChevronRight } from 'lucide-vue-next'
import { t } from '@/lib/i18n'

defineProps<{
  title: string
  subtitle?: string
  moreTo?: string
  moreLabel?: string
}>()

const scroller = ref<HTMLElement | null>(null)

function scrollBy(direction: number) {
  const el = scroller.value
  if (!el) return
  el.scrollBy({ left: direction * Math.max(320, el.clientWidth * 0.78), behavior: 'smooth' })
}
</script>

<template>
  <section class="row-section">
    <div class="section-head">
      <div>
        <h2 class="section-title">
          <span class="accent-bar"></span>
          {{ title }}
        </h2>
        <p v-if="subtitle" class="section-sub">{{ subtitle }}</p>
      </div>
      <router-link v-if="moreTo" :to="moreTo" class="section-more">
        {{ moreLabel || t('查看全部') }}
        <ChevronRight :size="15" />
      </router-link>
    </div>
    <div class="row-wrap">
      <button class="row-arrow left" type="button" :aria-label="t('向左滚动')" @click="scrollBy(-1)">
        <ChevronLeft :size="20" />
      </button>
      <div ref="scroller" class="row-scroller">
        <slot />
      </div>
      <button class="row-arrow right" type="button" :aria-label="t('向右滚动')" @click="scrollBy(1)">
        <ChevronRight :size="20" />
      </button>
    </div>
  </section>
</template>

<style scoped>
.row-section {
  margin-top: clamp(28px, 3.4vw, 44px);
}
.row-wrap {
  position: relative;
}
.row-scroller {
  display: flex;
  gap: 18px;
  overflow-x: auto;
  overflow-y: hidden;
  padding: 8px 2px 12px;
  scroll-snap-type: x proximity;
  scrollbar-width: none;
  -webkit-overflow-scrolling: touch;
}
.row-scroller::-webkit-scrollbar {
  display: none;
}
.row-arrow {
  position: absolute;
  top: 42%;
  z-index: 5;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  border-radius: 50%;
  color: var(--sol-text);
  background: rgba(12, 14, 26, 0.78);
  border: 1px solid var(--sol-border-strong);
  backdrop-filter: blur(14px);
  box-shadow: 0 12px 30px -10px rgba(0, 0, 0, 0.8);
  opacity: 0;
  transform: translateY(-50%) scale(0.92);
  transition:
    opacity 0.25s var(--sol-ease),
    transform 0.25s var(--sol-ease),
    background 0.2s;
  pointer-events: none;
}
.row-arrow:hover {
  background: rgba(30, 34, 56, 0.92);
}
.row-arrow.left {
  left: -16px;
}
.row-arrow.right {
  right: -16px;
}
.row-wrap:hover .row-arrow,
.row-wrap:focus-within .row-arrow,
.row-arrow:focus-visible {
  opacity: 1;
  transform: translateY(-50%) scale(1);
  pointer-events: auto;
}
@media (hover: none) {
  .row-arrow {
    display: none;
  }
}
@media (max-width: 640px) {
  .row-scroller {
    gap: 12px;
    margin-inline: -16px;
    padding-inline: 16px;
  }
}
</style>
