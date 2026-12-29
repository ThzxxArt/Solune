<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowUpRight, CornerDownLeft, Search, Star, X } from 'lucide-vue-next'
import MediaImage from './MediaImage.vue'
import { api } from '@/lib/api'
import { t } from '@/lib/i18n'
import { KIND_LABEL_FALLBACK, topKind } from '@/lib/media'
import { useUiStore } from '@/stores/ui'

const ui = useUiStore()
const router = useRouter()

const query = ref('')
const items = ref<any[]>([])
const loading = ref(false)
const active = ref(0)
const inputEl = ref<HTMLInputElement | null>(null)
let debounce: number | undefined
let querySeq = 0

const HINTS = ['让子弹飞', 'rzdf', '漫长的季节', 'qyn', '讓子彈飛']

watch(
  () => ui.paletteOpen,
  async (open) => {
    if (open) {
      await nextTick()
      inputEl.value?.focus()
      inputEl.value?.select()
    } else {
      // Invalidate pending debounce / suggest requests as soon as the palette closes so a late
      // response cannot repopulate results or flip the loading state afterwards.
      window.clearTimeout(debounce)
      debounce = undefined
      querySeq += 1
      loading.value = false
      // Reset the palette so reopening after an interrupted lookup starts from a clean state
      // instead of showing a stale "no results" empty state for a discarded request.
      query.value = ''
      items.value = []
      active.value = 0
    }
  },
)

watch(query, (value) => {
  window.clearTimeout(debounce)
  debounce = undefined
  const text = value.trim()
  const seq = ++querySeq
  // Never leave suggestions for the previous query clickable while a new search is pending.
  items.value = []
  active.value = 0
  if (!text) {
    loading.value = false
    return
  }
  loading.value = true
  debounce = window.setTimeout(async () => {
    debounce = undefined
    if (seq !== querySeq || query.value.trim() !== text) return
    try {
      const data = await api('/search/suggest', { query: { q: text, limit: 8 } })
      if (seq !== querySeq || query.value.trim() !== text) return
      items.value = data.items || []
      active.value = 0
    } catch {
      if (seq === querySeq && query.value.trim() === text) items.value = []
    } finally {
      if (seq === querySeq && query.value.trim() === text) loading.value = false
    }
  }, 160)
})

function close() {
  ui.closePalette()
}

function submit(text?: string) {
  const value = (text ?? query.value).trim()
  if (!value) return
  ui.closePalette()
  router.push({ path: '/search', query: { q: value } })
}

function openItem(item: any) {
  ui.closePalette()
  router.push(`/item/${item.id}`)
}

function handleNav(event: KeyboardEvent) {
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    if (items.value.length) active.value = (active.value + 1) % items.value.length
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    if (items.value.length) active.value = (active.value - 1 + items.value.length) % items.value.length
  } else if (event.key === 'Enter') {
    event.preventDefault()
    if (items.value[active.value]) openItem(items.value[active.value])
    else submit()
  } else if (event.key === 'Escape') {
    event.preventDefault()
    event.stopPropagation()
    close()
  }
}

function onKeydown(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229) return
  if (!['ArrowDown', 'ArrowUp', 'Enter', 'Escape'].includes(event.key)) return
  event.stopPropagation()
  handleNav(event)
}

function onGlobalKey(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    if (ui.paletteOpen) ui.closePalette()
    else ui.openPalette()
    return
  }
  if (!ui.paletteOpen || event.isComposing || event.keyCode === 229) return
  if (event.key === 'Escape') {
    // Capture phase ensures the topmost search palette consumes Escape before player/onboarding layers.
    event.preventDefault()
    event.stopImmediatePropagation()
    close()
    return
  }
  const target = event.target instanceof Element ? event.target : null
  if (event.key === 'Enter' && target?.closest('button, a, [role="button"]')) return
  handleNav(event)
}

onMounted(() => window.addEventListener('keydown', onGlobalKey, true))
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onGlobalKey, true)
  window.clearTimeout(debounce)
  debounce = undefined
  querySeq += 1
})
</script>

<template>
  <Teleport to="body">
    <transition name="palette">
      <div v-if="ui.paletteOpen" class="palette-overlay" @mousedown.self="close">
        <div class="palette" role="dialog" aria-modal="true" :aria-label="t('全局搜索')">
          <div class="palette__input">
            <Search :size="20" class="palette__icon" />
            <input
              ref="inputEl"
              v-model="query"
              type="text"
              :placeholder="t('搜索电影、剧集、综艺、音乐… 试试拼音首字母')"
              :aria-label="t('全局搜索关键词')"
              autocomplete="off"
              spellcheck="false"
              @keydown="onKeydown"
            />
            <button class="palette__esc" type="button" @click="close">ESC</button>
          </div>

          <div class="palette__body">
            <template v-if="!query.trim()">
              <p class="palette__label">{{ t('试试搜索') }}</p>
              <div class="palette__hints">
                <button v-for="hint in HINTS" :key="hint" class="chip" type="button" @click="submit(hint)">
                  {{ hint }}
                </button>
              </div>
              <div class="palette__tips">
                <p><strong>{{ t('拼音首字母') }}</strong>{{ t('：输入') }} <code>rzdf</code> {{ t('找到《让子弹飞》') }}</p>
                <p><strong>{{ t('繁简互通') }}</strong>{{ t('：输入繁体《讓子彈飛》也能搜到') }}</p>
                <p><strong>{{ t('全域搜索') }}</strong>{{ t('：标题、原名、演员、导演、类型与简介') }}</p>
              </div>
            </template>

            <template v-else>
              <p class="palette__label">
                {{ loading ? t('正在搜索…') : items.length ? t('联想结果') : t('没有找到相关作品') }}
              </p>
              <div v-if="loading && !items.length" class="palette__skeletons">
                <div v-for="i in 3" :key="i" class="skeleton palette__skeleton"></div>
              </div>
              <ul v-else-if="items.length" class="palette__list">
                <li v-for="(item, index) in items" :key="item.id">
                  <button
                    class="palette__item"
                    :class="{ active: index === active }"
                    type="button"
                    @mouseenter="active = index"
                    @click="openItem(item)"
                  >
                    <span class="palette__thumb">
                      <MediaImage :source="item.poster" size="sm" :title="item.title" :kind="topKind(item.kind)" />
                    </span>
                    <span class="palette__text">
                      <strong class="clamp-1">{{ item.title }}</strong>
                      <small>
                        {{ KIND_LABEL_FALLBACK[topKind(item.kind)] || topKind(item.kind) }}
                        <template v-if="item.year"> · {{ item.year }}</template>
                        <template v-if="item.rating"> · ★ {{ item.rating }}</template>
                      </small>
                    </span>
                    <CornerDownLeft :size="16" class="palette__enter" />
                  </button>
                </li>
              </ul>
              <button v-else class="palette__all" type="button" @click="submit()">
                <Search :size="16" />
                {{ t('搜索“{query}”的全部结果', { query: query.trim() }) }}
                <ArrowUpRight :size="15" />
              </button>
            </template>
          </div>

          <div class="palette__foot">
            <span><kbd>↑</kbd><kbd>↓</kbd> {{ t('选择') }}</span>
            <span><kbd>Enter</kbd> {{ t('打开') }}</span>
            <span><kbd>Esc</kbd> {{ t('关闭') }}</span>
            <span class="palette__brand">{{ t('Solune 搜索') }}</span>
          </div>
        </div>
      </div>
    </transition>
  </Teleport>
</template>

<style scoped>
.palette-overlay {
  position: fixed;
  inset: 0;
  z-index: 120;
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding: calc(12vh + env(safe-area-inset-top)) max(16px, env(safe-area-inset-right))
    max(24px, env(safe-area-inset-bottom)) max(16px, env(safe-area-inset-left));
  background: rgba(4, 5, 11, 0.66);
  backdrop-filter: blur(10px);
}
.palette {
  width: min(660px, 100%);
  overflow: hidden;
  border-radius: 22px;
  background: linear-gradient(180deg, rgba(20, 24, 42, 0.98), rgba(11, 13, 24, 0.98));
  border: 1px solid rgba(255, 255, 255, 0.13);
  box-shadow: 0 44px 100px -30px rgba(0, 0, 0, 0.95);
}
.palette__input {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 16px 18px;
  border-bottom: 1px solid var(--sol-border);
}
.palette__icon {
  color: var(--sol-gold);
  flex-shrink: 0;
}
.palette__input input {
  flex: 1;
  min-width: 0;
  height: 34px;
  background: transparent;
  border: 0;
  outline: none;
  font-size: 16px;
  color: var(--sol-text);
}
.palette__input input::placeholder {
  color: var(--sol-text-3);
}
.palette__esc {
  height: 26px;
  padding: 0 9px;
  border-radius: 8px;
  font-size: 11px;
  letter-spacing: 0.06em;
  color: var(--sol-text-3);
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
}
.palette__body {
  padding: 14px 12px 12px;
  max-height: 52vh;
  overflow-y: auto;
}
.palette__label {
  padding: 0 8px 10px;
  font-size: 12px;
  letter-spacing: 0.08em;
  color: var(--sol-text-3);
}
.palette__hints {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding: 0 8px;
}
.palette__tips {
  margin-top: 18px;
  padding: 14px 16px;
  border-radius: 14px;
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
  font-size: 12.5px;
  color: var(--sol-text-2);
  display: grid;
  gap: 6px;
}
.palette__tips code {
  padding: 1px 6px;
  border-radius: 6px;
  background: rgba(246, 182, 75, 0.14);
  color: var(--sol-gold-soft);
  font-family: var(--sol-font-mono);
  font-size: 12px;
}
.palette__list {
  display: grid;
  gap: 2px;
}
.palette__item {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  padding: 8px 10px;
  border-radius: 12px;
  text-align: left;
  transition: background 0.15s;
}
.palette__item.active {
  background: var(--sol-surface-2);
}
.palette__thumb {
  flex: 0 0 auto;
  width: 38px;
  height: 54px;
  border-radius: 8px;
  overflow: hidden;
}
.palette__text {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 2px;
}
.palette__text strong {
  font-size: 14.5px;
  font-weight: 600;
}
.palette__text small {
  font-size: 12px;
  color: var(--sol-text-3);
}
.palette__enter {
  color: var(--sol-text-3);
  opacity: 0;
  transition: opacity 0.2s;
}
.palette__item.active .palette__enter {
  opacity: 1;
}
.palette__skeletons {
  display: grid;
  gap: 8px;
  padding: 0 8px;
}
.palette__skeleton {
  height: 58px;
  border-radius: 12px;
}
.palette__all {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 12px 10px;
  margin-top: 4px;
  border-radius: 12px;
  font-size: 13.5px;
  color: var(--sol-gold-soft);
  background: rgba(246, 182, 75, 0.08);
  border: 1px solid rgba(246, 182, 75, 0.18);
  justify-content: center;
}
.palette__foot {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 10px 18px;
  border-top: 1px solid var(--sol-border);
  font-size: 11.5px;
  color: var(--sol-text-3);
}
.palette__foot kbd {
  display: inline-block;
  margin-right: 3px;
  padding: 1px 5px;
  border-radius: 5px;
  font-family: var(--sol-font-mono);
  font-size: 10.5px;
  color: var(--sol-text-2);
  background: var(--sol-surface-2);
  border: 1px solid var(--sol-border);
}
.palette__brand {
  margin-left: auto;
  letter-spacing: 0.08em;
  color: var(--sol-text-3);
}
.palette-enter-active,
.palette-leave-active {
  transition: opacity 0.22s var(--sol-ease);
}
.palette-enter-active .palette,
.palette-leave-active .palette {
  transition:
    transform 0.3s var(--sol-ease-spring),
    opacity 0.25s;
}
.palette-enter-from,
.palette-leave-to {
  opacity: 0;
}
.palette-enter-from .palette,
.palette-leave-to .palette {
  transform: translateY(-14px) scale(0.96);
  opacity: 0;
}
@media (max-width: 640px) {
  .palette-overlay {
    padding-top: 8vh;
  }
  .palette__foot span:not(.palette__brand) {
    display: none;
  }
}
</style>
