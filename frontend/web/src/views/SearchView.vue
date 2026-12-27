<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Loader2, Search, SearchX, Sparkles } from 'lucide-vue-next'
import PosterCard from '@/components/PosterCard.vue'
import { api, errorMessage } from '@/lib/api'
import { t } from '@/lib/i18n'
import { KIND_LABEL_FALLBACK, topKind } from '@/lib/media'
import type { Item } from '@/lib/types'
import { useUiStore } from '@/stores/ui'

const route = useRoute()
const router = useRouter()
const ui = useUiStore()

const input = ref('')
const items = ref<Item[]>([])
const total = ref(0)
const loading = ref(false)
const loadingMore = ref(false)
const searched = ref(false)
const error = ref('')
const kindFilter = ref('all')
const aiMode = ref(false)
const aiInterpretation = ref<any>(null)
const serverHasMore = ref<boolean | null>(null)

const SUGGESTIONS = ['让子弹飞', 'rzdf', '漫长的季节', 'qyn', '千与千寻', '夜航']
let searchSeq = 0
let loadMoreToken = 0

watch(
  () => route.query.q,
  () => {
    input.value = typeof route.query.q === 'string' ? route.query.q : ''
    kindFilter.value = 'all'
    void runSearch()
  },
  { immediate: true },
)

async function runSearch() {
  const q = (typeof route.query.q === 'string' ? route.query.q : '').trim()
  const seq = ++searchSeq
  loadMoreToken += 1
  loadingMore.value = false
  if (!q) {
    items.value = []
    total.value = 0
    serverHasMore.value = null
    searched.value = false
    error.value = ''
    aiInterpretation.value = null
    loading.value = false
    return
  }
  loading.value = true
  error.value = ''
  serverHasMore.value = null
  try {
    if (aiMode.value) {
      const res = await api('/search/assistant', { method: 'POST', body: { q, limit: 40 } })
      if (seq !== searchSeq) return
      items.value = res.items || []
      total.value = res.total ?? items.value.length
      aiInterpretation.value = res.interpretation || null
    } else {
      const res = await api('/search', { query: { q, limit: 80 } })
      if (seq !== searchSeq) return
      items.value = res.items || []
      total.value = res.total ?? items.value.length
      serverHasMore.value = typeof res.hasMore === 'boolean' ? res.hasMore : null
      aiInterpretation.value = null
    }
    if (kindFilter.value !== 'all' && !items.value.some((item) => topKind(item.kind) === kindFilter.value)) {
      kindFilter.value = 'all'
    }
  } catch (e) {
    if (seq !== searchSeq) return
    error.value = errorMessage(e)
    items.value = []
    total.value = 0
    aiInterpretation.value = null
  } finally {
    if (seq === searchSeq) {
      loading.value = false
      searched.value = true
    }
  }
}

async function loadMore() {
  const q = queryText.value
  if (!q || aiMode.value || loadingMore.value || loading.value || !hasMore.value) return
  const seq = searchSeq
  const token = ++loadMoreToken
  loadingMore.value = true
  try {
    const res = await api('/search', {
      query: { q, limit: 40, offset: items.value.length },
    })
    if (seq !== searchSeq || token !== loadMoreToken || queryText.value !== q) return
    const existing = new Set(items.value.map((item) => item.id))
    const incoming = (res.items || []).filter((item: Item) => !existing.has(item.id))
    items.value = [...items.value, ...incoming]
    total.value = Math.max(res.total ?? 0, items.value.length)
    serverHasMore.value = typeof res.hasMore === 'boolean' ? res.hasMore : null
    if (!incoming.length) {
      total.value = items.value.length
      serverHasMore.value = false
    }
  } catch (e) {
    if (seq === searchSeq && token === loadMoreToken && queryText.value === q) {
      ui.toast(errorMessage(e), 'error')
    }
  } finally {
    if (token === loadMoreToken) loadingMore.value = false
  }
}

function toggleAi() {
  aiMode.value = !aiMode.value
  kindFilter.value = 'all'
  if (queryText.value) void runSearch()
}

function submit(value?: string) {
  const q = (value ?? input.value).trim()
  if (!q) return
  input.value = q
  if (q === queryText.value) {
    void runSearch()
    return
  }
  router.push({ path: '/search', query: { q } })
}

const presentKinds = computed(() => {
  const set = new Set<string>()
  for (const item of items.value) set.add(topKind(item.kind))
  return ['all', ...Array.from(set)]
})
const visible = computed(() =>
  kindFilter.value === 'all' ? items.value : items.value.filter((item) => topKind(item.kind) === kindFilter.value),
)
const queryText = computed(() => (typeof route.query.q === 'string' ? route.query.q.trim() : ''))
const hasMore = computed(
  () =>
    !aiMode.value &&
    (serverHasMore.value ?? items.value.length < total.value) &&
    items.value.length < 1000,
)

function labelFor(kind: string): string {
  return kind === 'all' ? t('全部') : t(KIND_LABEL_FALLBACK[kind] || kind)
}
function aspectFor(item: Item): 'poster' | 'square' | 'video' | 'tall' {
  const kind = topKind(item.kind)
  if (kind === 'music') return 'square'
  if (kind === 'short_video') return 'tall'
  if (kind === 'photo') return 'video'
  return 'poster'
}
</script>

<template>
  <div class="container search-page">
    <header class="search-head">
      <p class="search-head__eyebrow"><Search :size="14" /> {{ t('全域搜索') }}</p>
      <h1 class="search-head__title">
        <template v-if="queryText">“<span class="text-gradient">{{ queryText }}</span>” {{ t('的搜索结果') }}</template>
        <template v-else>{{ t('搜索拾光里的每一束光') }}</template>
      </h1>
      <form class="search-box glass" @submit.prevent="submit()">
        <Search :size="19" class="search-box__icon" />
        <input v-model="input" type="search" :placeholder="t('片名、演员、导演、类型，或拼音首字母（如 rzdf）')" autocomplete="off" spellcheck="false" :aria-label="t('搜索关键词')" />
        <button class="btn btn-primary btn-sm" type="submit" :disabled="loading">
          <Loader2 v-if="loading" :size="15" class="spin" />
          {{ t('搜索') }}
        </button>
      </form>
      <div class="search-ai-bar">
        <button class="chip ai-chip" :class="{ 'is-active': aiMode }" type="button" @click="toggleAi">
          <Sparkles :size="13" />
          {{ aiMode ? t('AI 自然语言搜索 · 已开启') : t('AI 自然语言搜索') }}
        </button>
        <span class="search-ai-hint">
          {{ aiMode ? t('试试：「2019 年之后的科幻电视剧」或「想看点轻松的古装剧」') : t('例如「2020 年之后的科幻电影」，未配置 AI 插件时使用本地理解') }}
        </span>
      </div>
      <div v-if="aiInterpretation && aiMode" class="search-ai-result glass">
        <strong><Sparkles :size="14" /> {{ t('AI 理解（{provider}）', { provider: aiInterpretation.provider }) }}</strong>
        <span>{{ aiInterpretation.explanation }}</span>
        <span v-if="aiInterpretation.keywords?.length" class="ai-tags">
          <code v-for="keyword in aiInterpretation.keywords" :key="keyword">{{ keyword }}</code>
        </span>
      </div>
    </header>

    <template v-if="!queryText">
      <div class="search-suggest">
        <p class="search-suggest__label">{{ t('试试这些') }}</p>
        <div class="search-suggest__chips">
          <button v-for="item in SUGGESTIONS" :key="item" class="chip" type="button" @click="submit(item)">{{ t(item) }}</button>
        </div>
        <div class="search-suggest__tips glass">
          <p><strong>{{ t('拼音首字母') }}</strong>{{ t('：') }}<code>rzdf</code>{{ t(' → 《让子弹飞》，') }}<code>mcdjj</code>{{ t(' → 《漫长的季节》') }}</p>
          <p><strong>{{ t('繁体也能搜') }}</strong>{{ t('：输入《讓子彈飛》会自动转换为简体匹配') }}</p>
          <p><strong>{{ t('搜得更深') }}</strong>{{ t('：标题、别名、演员、导演、类型标签与简介都在索引里') }}</p>
        </div>
      </div>
    </template>

    <template v-else>
      <div v-if="presentKinds.length > 1" class="search-filters">
        <button
          v-for="kind in presentKinds"
          :key="kind"
          class="chip"
          :class="{ 'is-active': kindFilter === kind }"
          type="button"
          @click="kindFilter = kind"
        >
          {{ labelFor(kind) }}
        </button>
      </div>

      <div v-if="loading" class="search-grid">
        <div v-for="i in 10" :key="i" class="search-skeleton">
          <div class="skeleton search-skeleton__art"></div>
          <div class="skeleton search-skeleton__line"></div>
        </div>
      </div>

      <div v-else-if="error" class="search-empty glass">
        <h3>{{ t('搜索出错了') }}</h3>
        <p>{{ error }}</p>
        <button class="btn btn-primary btn-sm" type="button" @click="runSearch">{{ t('重试') }}</button>
      </div>

      <div v-else-if="searched && !visible.length" class="search-empty glass">
        <span class="search-empty__icon"><SearchX :size="26" /></span>
        <h3>{{ t('没有找到与“{query}”相关的作品', { query: queryText }) }}</h3>
        <p>{{ t('检查一下输入，或者换个更短的关键词。还可以去管理侧为媒体库开启 TMDB / 豆瓣刮削，补充更多别名。') }}</p>
        <button class="btn btn-ghost btn-sm" type="button" @click="submit('让子弹飞')">{{ t('搜索示例：让子弹飞') }}</button>
      </div>

      <template v-else-if="visible.length">
        <p class="search-count">{{ t('找到') }} <strong>{{ visible.length }}</strong> {{ t('个结果') }}</p>
        <div class="search-grid">
          <PosterCard
            v-for="(item, index) in visible"
            :key="item.id"
            :item="item"
            :library-kind="topKind(item.kind)"
            :aspect="aspectFor(item)"
            :eager="index < 8"
          />
        </div>
        <div v-if="hasMore" class="search-more">
          <button class="btn btn-ghost" type="button" :disabled="loadingMore" @click="loadMore">
            {{ loadingMore ? t('加载中…') : t('加载更多（已显示 {shown} / {total}）', { shown: items.length, total }) }}
          </button>
        </div>
      </template>
    </template>
  </div>
</template>

<style scoped>
.search-page {
  padding-top: 22px;
  padding-bottom: 40px;
}
.search-head__eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.16em;
  color: var(--sol-gold);
  text-transform: uppercase;
}
.search-head__title {
  margin-top: 10px;
  font-size: clamp(24px, 2.8vw, 38px);
  font-weight: 800;
  line-height: 1.25;
  letter-spacing: 0.005em;
  overflow-wrap: anywhere;
}
.search-box {
  display: flex;
  align-items: center;
  gap: 12px;
  max-width: 760px;
  margin-top: 22px;
  padding: 8px 8px 8px 18px;
  border-radius: 20px;
  background: rgba(255, 255, 255, 0.05);
}
.search-box__icon {
  color: var(--sol-gold);
  flex-shrink: 0;
}
.search-box input {
  flex: 1;
  min-width: 0;
  height: 40px;
  background: transparent;
  border: 0;
  outline: none;
  font-size: 15px;
  color: var(--sol-text);
}
.search-box input::placeholder {
  color: var(--sol-text-3);
}
.search-box input::-webkit-search-cancel-button {
  display: none;
}
.search-box .btn {
  height: 40px;
  padding: 0 22px;
}
.search-suggest {
  margin-top: 34px;
}
.search-suggest__label {
  font-size: 12px;
  letter-spacing: 0.12em;
  color: var(--sol-text-3);
  margin-bottom: 10px;
}
.search-suggest__chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.search-suggest__tips {
  margin-top: 24px;
  max-width: 760px;
  padding: 18px 22px;
  border-radius: 18px;
  display: grid;
  gap: 8px;
  font-size: 13px;
  line-height: 1.75;
  color: var(--sol-text-2);
}
.search-suggest__tips strong {
  color: var(--sol-text);
  font-weight: 600;
  margin-right: 6px;
}
.search-suggest__tips code {
  padding: 1px 7px;
  border-radius: 6px;
  font-family: var(--sol-font-mono);
  font-size: 12px;
  color: var(--sol-gold-soft);
  background: rgba(246, 182, 75, 0.12);
}
.search-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 24px;
}
.search-count {
  margin-top: 22px;
  font-size: 13px;
  color: var(--sol-text-3);
}
.search-count strong {
  color: var(--sol-text);
  font-weight: 600;
}
.search-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: 26px 18px;
  margin-top: 18px;
}
.search-grid :deep(.pcard) {
  width: 100% !important;
}
.search-skeleton__art {
  aspect-ratio: 2 / 3;
  border-radius: 16px;
}
.search-skeleton__line {
  height: 14px;
  width: 70%;
  margin-top: 12px;
  border-radius: 6px;
}
.search-empty {
  margin-top: 30px;
  padding: 50px 24px;
  border-radius: 24px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  text-align: center;
}
.search-empty__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 60px;
  height: 60px;
  border-radius: 20px;
  color: var(--sol-gold);
  background: rgba(246, 182, 75, 0.1);
  border: 1px solid rgba(246, 182, 75, 0.2);
  margin-bottom: 6px;
}
.search-empty h3 {
  font-size: 18px;
}
.search-empty p {
  max-width: 520px;
  font-size: 13.5px;
  line-height: 1.75;
  color: var(--sol-text-2);
  margin-bottom: 8px;
}
.spin {
  animation: sol-spin 1s linear infinite;
}
@media (max-width: 640px) {
  .search-grid {
    grid-template-columns: repeat(auto-fill, minmax(118px, 1fr));
    gap: 20px 12px;
  }
  .search-box {
    padding-left: 14px;
    border-radius: 16px;
  }
  .search-box input {
    font-size: 14px;
  }
}
.search-ai-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 12px;
}
.ai-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border: 1px solid rgba(139, 108, 255, 0.35);
}
.ai-chip.is-active {
  background: linear-gradient(135deg, rgba(246, 182, 75, 0.9), rgba(139, 108, 255, 0.9));
  color: #0b0d18;
  border-color: transparent;
}
.search-ai-hint {
  font-size: 12px;
  color: var(--sol-text-3);
}
.search-ai-result {
  margin-top: 12px;
  padding: 12px 16px;
  border-radius: 16px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  font-size: 12.5px;
  color: var(--sol-text-2);
}
.search-ai-result strong {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--sol-gold);
}
.ai-tags {
  display: inline-flex;
  gap: 6px;
  flex-wrap: wrap;
}
.ai-tags code {
  padding: 2px 8px;
  border-radius: 7px;
  background: rgba(255, 255, 255, 0.07);
  color: var(--sol-text-1);
  font-size: 11.5px;
}
.search-more {
  display: flex;
  justify-content: center;
  margin-top: 18px;
}
</style>
