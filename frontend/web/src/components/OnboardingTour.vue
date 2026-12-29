<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, Sparkles, X } from 'lucide-vue-next'
import { t } from '@/lib/i18n'
import { useAuthStore } from '@/stores/auth'

interface TourStep {
  target: string[]
  title: string
  body: string
}

const auth = useAuthStore()
const dismissed = ref(false)
const step = ref(0)
let highlightTimer: number | undefined
let alive = true

function scheduleHighlight(delay = 0) {
  if (typeof window === 'undefined') return
  if (highlightTimer) window.clearTimeout(highlightTimer)
  highlightTimer = window.setTimeout(() => {
    highlightTimer = undefined
    if (alive) highlightTarget()
  }, delay)
}

const steps = computed<TourStep[]>(() => [
  {
    target: ['[data-tour="search"]', '.topbar__actions'],
    title: t('欢迎来到拾光'),
    body: t('按 ⌘K 或点击这里，随时搜索电影、剧集、音乐与演员。'),
  },
  {
    target: ['[data-tour="kinds"]', '.kind-grid'],
    title: t('七种媒体，一个家'),
    body: t('电影、剧集、综艺、短剧、短视频、音乐与图片，全部由插件声明与扩展。'),
  },
  {
    target: ['[data-tour="nav"]', '[data-tour="tabbar"]'],
    title: t('片单与设置'),
    body: t('在这里整理我的片单、查看播放历史，并在设置里切换主题与界面语言。'),
  },
  {
    target: ['[data-tour="settings"]', '.side-user', '[data-tour="tabbar"]'],
    title: t('个性化你的拾光'),
    body: t('主题、语言、自动连播与 TV 焦点模式都会跟随账号同步到每一台设备。'),
  },
])

const visible = computed(() => !!auth.user && auth.user.preferences?.onboardingDone !== true && !dismissed.value)
const currentStep = computed(() => steps.value[Math.min(step.value, steps.value.length - 1)])
const isLast = computed(() => step.value >= steps.value.length - 1)

function clearHighlight() {
  if (typeof document === 'undefined') return
  document.querySelectorAll('.solune-tour-target').forEach((el) => el.classList.remove('solune-tour-target'))
}

function highlightTarget() {
  clearHighlight()
  if (!visible.value || typeof document === 'undefined') return
  for (const selector of currentStep.value.target) {
    const element = document.querySelector<HTMLElement>(selector)
    if (!element) continue
    const rect = element.getBoundingClientRect()
    if (rect.width <= 0 || rect.height <= 0) continue
    const style = window.getComputedStyle(element)
    if (style.display === 'none' || style.visibility === 'hidden') continue
    element.classList.add('solune-tour-target')
    return
  }
}

async function dismiss() {
  dismissed.value = true
  clearHighlight()
  if (!auth.user) return
  try {
    await auth.updateProfile({
      preferences: { ...(auth.user.preferences || {}), onboardingDone: true },
    })
  } catch {
    /* dismiss locally even if the network request fails; it will be retried on next visit */
  }
}

function next() {
  if (isLast.value) {
    void dismiss()
    return
  }
  step.value += 1
}

function prev() {
  if (step.value > 0) step.value -= 1
}

function restart() {
  dismissed.value = false
  step.value = 0
  scheduleHighlight()
}

function onKeydown(event: KeyboardEvent) {
  if (!visible.value) return
  if (event.key === 'Escape' && !event.defaultPrevented) {
    event.preventDefault()
    event.stopPropagation()
    void dismiss()
  }
}

watch(
  () => auth.user?.preferences?.onboardingDone,
  (done) => {
    if (done === false) restart()
  },
)

watch([step, visible, currentStep], () => {
  if (visible.value) scheduleHighlight()
  else clearHighlight()
})

onMounted(() => {
  alive = true
  window.addEventListener('keydown', onKeydown)
  window.addEventListener('solune:onboarding', restart)
  scheduleHighlight(120)
})

onBeforeUnmount(() => {
  alive = false
  if (highlightTimer && typeof window !== 'undefined') window.clearTimeout(highlightTimer)
  highlightTimer = undefined
  clearHighlight()
  if (typeof window !== 'undefined') {
    window.removeEventListener('keydown', onKeydown)
    window.removeEventListener('solune:onboarding', restart)
  }
})
</script>

<template>
  <Teleport to="body">
    <transition name="fade">
      <div v-if="visible" class="tour" role="dialog" aria-modal="true" :aria-label="t('新手引导')">
        <div class="tour__scrim" aria-hidden="true"></div>
        <section class="tour__card glass" data-testid="onboarding-tour">
          <header class="tour__head">
            <span class="tour__badge"><Sparkles :size="13" /> {{ t('新手引导') }} · {{ step + 1 }} / {{ steps.length }}</span>
            <button class="tour__close" type="button" :aria-label="t('跳过引导')" :title="t('跳过引导')" @click="dismiss">
              <X :size="16" />
            </button>
          </header>
          <h3 class="tour__title">{{ currentStep.title }}</h3>
          <p class="tour__body">{{ currentStep.body }}</p>
          <div class="tour__dots" aria-hidden="true">
            <i v-for="(_, index) in steps" :key="index" :class="{ active: index === step }"></i>
          </div>
          <footer class="tour__actions">
            <button class="btn btn-ghost btn-sm tour__skip" type="button" @click="dismiss">{{ t('跳过引导') }}</button>
            <div class="tour__nav">
              <button v-if="step > 0" class="btn btn-ghost btn-sm" type="button" @click="prev">
                <ChevronLeft :size="15" /> {{ t('上一步') }}
              </button>
              <button class="btn btn-primary btn-sm" type="button" @click="next">
                {{ isLast ? t('完成引导') : t('下一步') }}
                <ChevronRight v-if="!isLast" :size="15" />
              </button>
            </div>
          </footer>
        </section>
      </div>
    </transition>
  </Teleport>
</template>

<style scoped>
.tour {
  position: fixed;
  inset: 0;
  z-index: 160;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  padding: 20px 16px calc(24px + env(safe-area-inset-bottom));
  pointer-events: none;
}
.tour__scrim {
  position: absolute;
  inset: 0;
  background: rgba(4, 5, 11, 0.42);
  backdrop-filter: blur(2px);
  pointer-events: auto;
}
.tour__card {
  position: relative;
  z-index: 1;
  width: min(440px, 100%);
  padding: 18px 20px 16px;
  border-radius: 22px;
  background: linear-gradient(160deg, rgba(28, 32, 56, 0.98), rgba(12, 14, 28, 0.98));
  border: 1px solid rgba(246, 182, 75, 0.32);
  box-shadow: 0 30px 80px -24px rgba(0, 0, 0, 0.9);
  pointer-events: auto;
  margin-bottom: 40px;
}
.tour__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.tour__badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--sol-gold);
}
.tour__close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border-radius: 9px;
  color: var(--sol-text-3);
  transition: background 0.2s, color 0.2s;
}
.tour__close:hover {
  color: var(--sol-text);
  background: var(--sol-surface-2);
}
.tour__title {
  margin-top: 10px;
  font-size: 19px;
  font-weight: 800;
}
.tour__body {
  margin-top: 6px;
  font-size: 13.5px;
  line-height: 1.75;
  color: var(--sol-text-2);
}
.tour__dots {
  display: flex;
  gap: 6px;
  margin-top: 14px;
}
.tour__dots i {
  width: 16px;
  height: 4px;
  border-radius: 999px;
  background: var(--sol-surface-3);
  transition: background 0.2s, width 0.2s;
}
.tour__dots i.active {
  width: 26px;
  background: var(--sol-gold);
}
.tour__actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 16px;
}
.tour__nav {
  display: flex;
  align-items: center;
  gap: 6px;
}
:global(.solune-tour-target) {
  position: relative;
  z-index: 162 !important;
  outline: 3px solid var(--sol-gold) !important;
  outline-offset: 3px;
  border-radius: 12px;
  box-shadow: 0 0 0 6px rgba(246, 182, 75, 0.18) !important;
  /* Highlight only; never let the spotlighted element intercept tour button clicks. */
  pointer-events: none !important;
}
@media (max-width: 1023px) {
  .tour__card {
    margin-bottom: calc(72px + env(safe-area-inset-bottom));
  }
}
</style>
