<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, X } from 'lucide-vue-next'
import { t } from '@/lib/i18n'

export interface LightboxImage {
  src: string
  thumb?: string
  title?: string
  subtitle?: string
  poster?: string
}

const props = defineProps<{ images: LightboxImage[]; index: number }>()
const emit = defineEmits<{ (e: 'close'): void; (e: 'update:index', value: number): void }>()

const current = computed(() => props.images[props.index] || null)
const loaded = ref(false)
const closeButton = ref<HTMLButtonElement | null>(null)
let touchStartX = 0
let touchStartY = 0
let previousBodyOverflow = ''
let previousFocus: HTMLElement | null = null

function go(delta: number) {
  const total = props.images.length
  if (!total) return
  loaded.value = false
  emit('update:index', (props.index + delta + total) % total)
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    if (event.defaultPrevented) return
    event.preventDefault()
    event.stopPropagation()
    emit('close')
  } else if (event.key === 'ArrowLeft') {
    event.preventDefault()
    go(-1)
  } else if (event.key === 'ArrowRight') {
    event.preventDefault()
    go(1)
  }
}

function onTouchStart(event: TouchEvent) {
  touchStartX = event.touches[0]?.clientX ?? 0
  touchStartY = event.touches[0]?.clientY ?? 0
}

function onTouchEnd(event: TouchEvent) {
  const touch = event.changedTouches[0]
  if (!touch) return
  const dx = touch.clientX - touchStartX
  const dy = touch.clientY - touchStartY
  if (Math.abs(dx) > 48 && Math.abs(dx) > Math.abs(dy)) go(dx > 0 ? -1 : 1)
  else if (dy > 90 && Math.abs(dy) > Math.abs(dx)) emit('close')
}

watch(
  () => props.index,
  () => {
    loaded.value = false
  },
)

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  previousBodyOverflow = document.body.style.overflow
  document.body.style.overflow = 'hidden'
  previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  closeButton.value?.focus()
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  document.body.style.overflow = previousBodyOverflow
  if (previousFocus?.isConnected) previousFocus.focus()
})
</script>

<template>
  <Teleport to="body">
    <div class="lightbox" role="dialog" aria-modal="true" :aria-label="t('图片查看器')" @click.self="emit('close')" @touchstart.passive="onTouchStart" @touchend.passive="onTouchEnd">
      <header class="lightbox__top">
        <div class="lightbox__meta">
          <strong class="clamp-1">{{ current?.title || t('照片') }}</strong>
          <small>
            {{ index + 1 }} / {{ images.length }}
            <template v-if="current?.subtitle"> · {{ current.subtitle }}</template>
          </small>
        </div>
        <button ref="closeButton" class="lightbox__btn" type="button" :aria-label="t('关闭')" @click="emit('close')"><X :size="20" /></button>
      </header>

      <div class="lightbox__stage" @click.self="emit('close')">
        <transition name="lb">
          <div v-if="current" :key="current.src" class="lightbox__frame">
            <div v-if="!loaded" class="lightbox__loader"><span class="spinner"></span></div>
            <img :src="current.src" :alt="current.title || t('照片')" @load="loaded = true" @click.stop />
          </div>
        </transition>
      </div>

      <button v-if="images.length > 1" class="lightbox__nav left" type="button" :aria-label="t('上一张')" @click="go(-1)">
        <ChevronLeft :size="24" />
      </button>
      <button v-if="images.length > 1" class="lightbox__nav right" type="button" :aria-label="t('下一张')" @click="go(1)">
        <ChevronRight :size="24" />
      </button>

      <footer class="lightbox__hint">{{ t('← → 切换 · Esc 关闭 · 移动端左右滑动切换') }}</footer>
    </div>
  </Teleport>
</template>

<style scoped>
.lightbox {
  position: fixed;
  inset: 0;
  z-index: 140;
  display: flex;
  flex-direction: column;
  background: rgba(4, 5, 11, 0.95);
  backdrop-filter: blur(18px);
  -webkit-backdrop-filter: blur(18px);
}
.lightbox__top {
  position: relative;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: max(18px, env(safe-area-inset-top)) max(clamp(16px, 3vw, 32px), env(safe-area-inset-right)) 18px
    max(clamp(16px, 3vw, 32px), env(safe-area-inset-left));
}
.lightbox__meta {
  display: grid;
  gap: 2px;
  min-width: 0;
}
.lightbox__meta strong {
  font-size: 15px;
  font-weight: 600;
}
.lightbox__meta small {
  font-size: 12px;
  color: var(--sol-text-3);
  letter-spacing: 0.04em;
}
.lightbox__btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  border-radius: 50%;
  color: #fff;
  background: rgba(255, 255, 255, 0.08);
  border: 1px solid rgba(255, 255, 255, 0.14);
  transition: background 0.2s;
}
.lightbox__btn:hover {
  background: rgba(255, 255, 255, 0.16);
}
.lightbox__stage {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 0 clamp(12px, 6vw, 96px);
}
.lightbox__frame {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  max-width: 100%;
  max-height: 100%;
  min-width: 120px;
  min-height: 120px;
}
.lightbox__frame img {
  max-width: 100%;
  max-height: calc(100dvh - 190px);
  object-fit: contain;
  border-radius: 10px;
  box-shadow: 0 40px 100px -30px rgba(0, 0, 0, 0.95);
  user-select: none;
  -webkit-user-drag: none;
}
.lightbox__loader {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
}
.spinner {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  border: 2.5px solid rgba(255, 255, 255, 0.18);
  border-top-color: var(--sol-gold);
  animation: sol-spin 0.85s linear infinite;
}
.lightbox__nav {
  position: absolute;
  top: 50%;
  transform: translateY(-50%);
  z-index: 3;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 50px;
  height: 50px;
  border-radius: 50%;
  color: #fff;
  background: rgba(18, 21, 38, 0.72);
  border: 1px solid rgba(255, 255, 255, 0.16);
  backdrop-filter: blur(14px);
  transition:
    background 0.2s,
    transform 0.2s;
}
.lightbox__nav:hover {
  background: rgba(40, 44, 74, 0.9);
  transform: translateY(-50%) scale(1.06);
}
.lightbox__nav.left {
  left: clamp(10px, 2vw, 28px);
}
.lightbox__nav.right {
  right: clamp(10px, 2vw, 28px);
}
.lightbox__hint {
  padding: 14px 16px 20px;
  text-align: center;
  font-size: 12px;
  color: var(--sol-text-3);
  letter-spacing: 0.04em;
}
.lb-enter-active,
.lb-leave-active {
  transition:
    opacity 0.3s var(--sol-ease),
    transform 0.35s var(--sol-ease-out);
}
.lb-enter-from,
.lb-leave-to {
  opacity: 0;
  transform: scale(0.97);
}
@media (max-width: 640px) {
  .lightbox__nav {
    display: none;
  }
  .lightbox__hint {
    font-size: 11px;
  }
}
</style>
