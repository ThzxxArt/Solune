<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowDownWideNarrow, ChevronDown, Film, Inbox, Loader2 } from 'lucide-vue-next'
import PosterCard from '@/components/PosterCard.vue'
import { api, errorMessage } from '@/lib/api'
import { t } from '@/lib/i18n'
import type { Item, Library } from '@/lib/types'
import { useLibraryStore } from '@/stores/library'

const route = useRoute()
const libraryStore = useLibraryStore()

const library = ref<Library | null>(null)
const items = ref<Item[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 40
const sort = ref('recent')
const genre = ref('')
const year = ref('')
const loading = ref(true)
const loadingMore = ref(false)
const error = ref('')
const metaError = ref('')
const loadMoreError = ref('')

const libraryId = computed(() => String(route.params.libraryId || ''))
const kind = computed(() => library.value?.kind || '')
const kindInfo = computed(() => library.value?.kindInfo || libraryStore.kindInfoFor(kind.value))
const filters = computed(() => library.value?.filters || { genres: [] })
const years = computed(() => {
  const min = filters.value.yearMin
  const max = filters.value.yearMax
  if (!min && !max) return []
  const list: number[] = []
  const top = max || new Date().getFullYear()
  const bottom = min || top - 30
  for (let y = top; y >= Math.max(bottom, top - 80); y--) list.push(y)
  return list
})
const cardAspect = computed(() => {
  if (kind.value === 'music') return 'square' as const
  if (kind.value === 'photo') return 'video' as const
  if (kind.value === 'short_video') return 'tall' as const
  return 'poster' as const
})
const gridClass = computed(() => `grid--${cardAspect.value}`)

async function fetchMeta() {
  const id = libraryId.value
  if (!id) return
  try {
    const res = await api(`/libraries/${id}`)
    if (libraryId.value !== id) return
    library.value = res.library
    metaError.value = ''
  } catch (e) {
    if (libraryId.value !== id) return
    metaError.value = errorMessage(e)
  }
}

let fetchSeq = 0

async function fetchItems(reset = true) {
  const id = libraryId.value
  if (!id) return
  const seq = ++fetchSeq
  if (reset) {
    page.value = 1
    loading.value = true
    loadingMore.value = false
    error.value = ''
    loadMoreError.value = ''
  } else {
    loadingMore.value = true
    loadMoreError.value = ''
  }
  try {
    const targetPage = reset ? 1 : page.value + 1
    const res = await api(`/libraries/${id}/items`, {
      query: {
        sort: sort.value,
        genre: genre.value || undefined,
        year_from: year.value || undefined,
        year_to: year.value || undefined,
        page: targetPage,
        page_size: pageSize,
      },
    })
    if (seq !== fetchSeq || libraryId.value !== id) return
    if (reset) {
      items.value = res.items
      total.value = res.total
    } else {
      const existing = new Set(items.value.map((item) => item.id))
      const incoming = (res.items || []).filter((item: Item) => !existing.has(item.id))
      items.value = [...items.value, ...incoming]
      total.value = incoming.length ? (res.total ?? items.value.length) : items.value.length
    }
    page.value = targetPage
    if (res.library && !library.value) {
      library.value = res.library
      metaError.value = ''
    }
  } catch (e) {
    if (seq !== fetchSeq || libraryId.value !== id) return
    if (reset) error.value = errorMessage(e)
    else loadMoreError.value = errorMessage(e)
  } finally {
    if (seq === fetchSeq) {
      loading.value = false
      loadingMore.value = false
    }
  }
}

let suppressFilterWatch = false

async function loadAll() {
  library.value = null
  items.value = []
  total.value = 0
  error.value = ''
  metaError.value = ''
  loadMoreError.value = ''
  suppressFilterWatch = true
  sort.value = 'recent'
  genre.value = ''
  year.value = ''
  void fetchMeta()
  const itemsRequest = fetchItems(true)
  await nextTick()
  suppressFilterWatch = false
  await itemsRequest
}

watch(libraryId, () => void loadAll(), { immediate: true })
watch([sort, genre, year], () => {
  if (suppressFilterWatch) return
  void fetchItems(true)
})

function resetFilters() {
  genre.value = ''
  year.value = ''
  sort.value = 'recent'
}

const hasMore = computed(() => items.value.length < total.value)
</script>

<template>
  <div class="container browse">
    <header class="browse__head">
      <div class="browse__eyebrow">
        <component :is="Film" :size="14" />
        <span>{{ t('媒体库') }}</span>
        <template v-if="kindInfo?.labelEn"><span class="dot">·</span><span>{{ kindInfo.labelEn }}</span></template>
      </div>
      <h1 class="browse__title">{{ library?.name || kindInfo?.label || t('媒体库') }}</h1>
      <p class="browse__desc">
        {{ kindInfo?.description || t('正在加载…') }}
        <template v-if="library"><span class="dot">·</span>{{ t('共 {count} 部作品', { count: library.itemCount }) }}</template>
      </p>
    </header>

    <div v-if="metaError" class="browse__meta-warning" role="status">
      <span>{{ t('媒体库信息加载失败：{error}', { error: metaError }) }}</span>
      <button class="btn btn-ghost btn-sm" type="button" @click="fetchMeta">{{ t('重试') }}</button>
    </div>

    <div class="toolbar glass">
      <div class="toolbar__chips">
        <button class="chip" :class="{ 'is-active': !genre }" type="button" @click="genre = ''">{{ t('全部类型') }}</button>
        <button
          v-for="g in filters.genres"
          :key="g"
          class="chip"
          :class="{ 'is-active': genre === g }"
          type="button"
          @click="genre = genre === g ? '' : g"
        >
          {{ g }}
        </button>
      </div>
      <div class="toolbar__right">
        <div class="select-wrap">
          <select v-model="year" class="select" :aria-label="t('年份')">
            <option value="">{{ t('全部年份') }}</option>
            <option v-for="y in years" :key="y" :value="String(y)">{{ t('{year} 年', { year: y }) }}</option>
          </select>
          <ChevronDown :size="14" />
        </div>
        <div class="select-wrap">
          <ArrowDownWideNarrow :size="15" class="select-icon" />
          <select v-model="sort" class="select select--with-icon" :aria-label="t('排序方式')">
            <option value="recent">{{ t('最近添加') }}</option>
            <option value="title">{{ t('按名称') }}</option>
            <option value="rating">{{ t('评分最高') }}</option>
            <option value="year">{{ t('年份最新') }}</option>
          </select>
          <ChevronDown :size="14" />
        </div>
      </div>
    </div>

    <div v-if="loading" class="grid" :class="gridClass">
      <div v-for="i in 12" :key="i" class="browse__skeleton">
        <div class="skeleton browse__skeleton-art"></div>
        <div class="skeleton browse__skeleton-line"></div>
      </div>
    </div>

    <div v-else-if="error" class="browse__empty glass">
      <h3>{{ t('加载失败') }}</h3>
      <p>{{ error }}</p>
      <button class="btn btn-primary btn-sm" type="button" @click="loadAll">{{ t('重试') }}</button>
    </div>

    <div v-else-if="!items.length" class="browse__empty glass">
      <span class="browse__empty-icon"><Inbox :size="26" /></span>
      <h3>{{ t('这里还没有作品') }}</h3>
      <p v-if="genre || year">{{ t('换个筛选条件试试，或者看看全部内容。') }}</p>
      <p v-else>{{ t('把文件放进媒体库目录，然后在管理侧点击「扫描」。') }}</p>
      <button v-if="genre || year" class="btn btn-ghost btn-sm" type="button" @click="resetFilters">{{ t('清除筛选') }}</button>
    </div>

    <template v-else>
      <div class="grid" :class="gridClass">
        <PosterCard
          v-for="(item, index) in items"
          :key="item.id"
          :item="item"
          :library-kind="kind"
          :aspect="cardAspect"
          :corner="kind === 'photo' && item.extra?.photoCount ? t('{count} 张', { count: item.extra.photoCount }) : ''"
          :eager="index < 8"
        />
      </div>
      <div class="browse__foot">
        <span class="browse__count">{{ t('已显示 {shown} / {total} 部', { shown: items.length, total }) }}</span>
        <span v-if="loadMoreError" class="browse__more-error" role="alert">{{ loadMoreError }}</span>
        <button
          v-if="loadMoreError"
          class="btn btn-ghost"
          type="button"
          :disabled="loadingMore"
          @click="fetchItems(false)"
        >
          <Loader2 v-if="loadingMore" :size="16" class="spin" />
          {{ loadingMore ? t('加载中…') : t('重试') }}
        </button>
        <button v-else-if="hasMore" class="btn btn-ghost" type="button" :disabled="loadingMore" @click="fetchItems(false)">
          <Loader2 v-if="loadingMore" :size="16" class="spin" />
          {{ loadingMore ? t('加载中…') : t('加载更多') }}
        </button>
      </div>
    </template>
  </div>
</template>

<style scoped>
.browse {
  padding-bottom: 30px;
}
.browse__head {
  padding: 18px 0 22px;
}
.browse__eyebrow {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.16em;
  color: var(--sol-gold);
  text-transform: uppercase;
}
.browse__title {
  margin-top: 10px;
  font-size: clamp(28px, 3.4vw, 44px);
  font-weight: 800;
  letter-spacing: 0.005em;
  line-height: 1.15;
  background: linear-gradient(120deg, #ffffff 20%, #ffe6b8 70%, #f6b64b 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.browse__desc {
  margin-top: 10px;
  font-size: 13.5px;
  color: var(--sol-text-2);
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.dot {
  opacity: 0.5;
}
.browse__meta-warning {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin: 0 0 12px;
  padding: 9px 14px;
  border-radius: 13px;
  font-size: 12.5px;
  color: #ffd98f;
  background: rgba(246, 182, 75, 0.08);
  border: 1px solid rgba(246, 182, 75, 0.24);
}
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 12px 14px;
  border-radius: 18px;
  margin-bottom: 26px;
  position: sticky;
  top: calc(var(--sol-topbar-h) - 10px);
  z-index: 20;
  background: rgba(12, 15, 28, 0.78);
}
.toolbar__chips {
  display: flex;
  gap: 8px;
  overflow-x: auto;
  scrollbar-width: none;
  flex: 1;
  min-width: 0;
  padding: 2px;
}
.toolbar__chips::-webkit-scrollbar {
  display: none;
}
.toolbar__chips .chip {
  flex: 0 0 auto;
}
.toolbar__right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.select-wrap {
  position: relative;
  display: inline-flex;
  align-items: center;
}
.select-wrap select {
  appearance: none;
  -webkit-appearance: none;
  height: 36px;
  padding: 0 32px 0 14px;
  border-radius: 12px;
  font-size: 13px;
  color: var(--sol-text);
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid var(--sol-border);
  outline: none;
  cursor: pointer;
  transition: border-color 0.2s;
}
.select-wrap select:hover {
  border-color: var(--sol-border-strong);
}
.select-wrap select:focus {
  border-color: rgba(246, 182, 75, 0.6);
}
.select-wrap select option {
  background: #121627;
  color: var(--sol-text);
}
.select-wrap > svg:last-child {
  position: absolute;
  right: 11px;
  pointer-events: none;
  color: var(--sol-text-3);
}
.select-wrap .select-icon {
  position: absolute;
  left: 11px;
  pointer-events: none;
  color: var(--sol-text-3);
}
.select--with-icon {
  padding-left: 32px !important;
}

.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: 26px 18px;
}
.grid--square {
  grid-template-columns: repeat(auto-fill, minmax(178px, 1fr));
}
.grid--video {
  grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
}
.grid--tall {
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
}
.grid :deep(.pcard) {
  width: 100% !important;
}
.browse__skeleton-art {
  aspect-ratio: 2 / 3;
  border-radius: 16px;
}
.browse__skeleton-line {
  height: 14px;
  width: 72%;
  margin-top: 12px;
  border-radius: 6px;
}
.browse__empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 54px 24px;
  border-radius: 24px;
  text-align: center;
}
.browse__empty-icon {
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
.browse__empty h3 {
  font-size: 18px;
}
.browse__empty p {
  font-size: 13.5px;
  color: var(--sol-text-2);
  margin-bottom: 8px;
}
.browse__foot {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 34px 0 8px;
}
.browse__count {
  font-size: 12.5px;
  color: var(--sol-text-3);
  letter-spacing: 0.03em;
}
.browse__more-error {
  font-size: 13px;
  color: var(--sol-danger, #ff8a8a);
}
.spin {
  animation: sol-spin 1s linear infinite;
}

@media (max-width: 860px) {
  .toolbar {
    flex-direction: column;
    align-items: stretch;
    gap: 10px;
    padding: 10px 12px;
    top: calc(var(--sol-topbar-h) - 14px);
  }
  .toolbar__right {
    justify-content: flex-end;
  }
}
@media (max-width: 640px) {
  .browse__head {
    padding: 10px 0 16px;
  }
  .grid {
    grid-template-columns: repeat(auto-fill, minmax(118px, 1fr));
    gap: 20px 12px;
  }
  .grid--square {
    grid-template-columns: repeat(auto-fill, minmax(126px, 1fr));
  }
  .grid--video {
    grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
  }
  .grid--tall {
    grid-template-columns: repeat(auto-fill, minmax(110px, 1fr));
  }
  .browse__skeleton-art {
    aspect-ratio: 2 / 3;
    border-radius: 14px;
  }
}
</style>
