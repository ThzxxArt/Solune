<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Camera, Image as ImageIcon } from 'lucide-vue-next'
import MediaImage from '@/components/MediaImage.vue'
import { api, errorMessage } from '@/lib/api'
import { t } from '@/lib/i18n'
import { ADMIN_PATH } from '@/lib/runtime'
import type { Item, Library } from '@/lib/types'
import { useLibraryStore } from '@/stores/library'
import { useUiStore } from '@/stores/ui'

const libraryStore = useLibraryStore()
const ui = useUiStore()

const library = ref<Library | null>(null)
const albums = ref<Item[]>([])
const total = ref(0)
const page = ref(1)
const loading = ref(true)
const loadingMore = ref(false)
const error = ref('')
const hasMore = computed(() => albums.value.length < total.value)
const albumSummary = computed(() => {
  if (!library.value) return ''
  if (albums.value.length < total.value) {
    return t('已加载 {loaded} / {total} 个相册。', { loaded: albums.value.length, total: total.value })
  }
  return t('共 {count} 个相册。', { count: total.value })
})

let loadSeq = 0
let loadMoreToken = 0

async function load() {
  const seq = ++loadSeq
  loadMoreToken += 1
  loading.value = true
  loadingMore.value = false
  error.value = ''
  try {
    if (!libraryStore.loaded) await libraryStore.load()
    if (seq !== loadSeq) return
    const lib = libraryStore.byKind['photo']
    if (!lib) {
      library.value = null
      albums.value = []
      total.value = 0
      return
    }
    library.value = lib
    const res = await api(`/libraries/${lib.id}/items`, { query: { sort: 'recent', page_size: 100 } })
    if (seq !== loadSeq) return
    albums.value = res.items || []
    total.value = res.total ?? albums.value.length
    page.value = 1
  } catch (e) {
    if (seq === loadSeq) error.value = errorMessage(e)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

async function loadMore() {
  const lib = library.value
  if (!lib || loading.value || loadingMore.value || !hasMore.value) return
  const seq = loadSeq
  const token = ++loadMoreToken
  loadingMore.value = true
  try {
    const next = page.value + 1
    const res = await api(`/libraries/${lib.id}/items`, {
      query: { sort: 'recent', page: next, page_size: 100 },
    })
    if (seq !== loadSeq || token !== loadMoreToken) return
    const existing = new Set(albums.value.map((album) => album.id))
    const incoming = (res.items || []).filter((album: Item) => !existing.has(album.id))
    albums.value = [...albums.value, ...incoming]
    total.value = incoming.length ? (res.total ?? albums.value.length) : albums.value.length
    page.value = next
  } catch (e) {
    if (seq === loadSeq && token === loadMoreToken) ui.toast(errorMessage(e), 'error')
  } finally {
    if (token === loadMoreToken) loadingMore.value = false
  }
}

onMounted(load)
watch(
  () => libraryStore.loaded,
  (ready) => {
    if (ready && loading.value === false && !albums.value.length) void load()
  },
)
</script>

<template>
  <div class="container photos-page">
    <header class="photos-head">
      <p class="photos-head__eyebrow"><Camera :size="14" /> {{ t('图片') }}</p>
      <h1>{{ t('把走过的风景，') }}<span class="text-gradient">{{ t('装进相册') }}</span></h1>
      <p class="photos-head__desc">
        {{ t('按文件夹自动成册，支持 JPG / PNG / WebP / GIF 以及 HEIC，缩略图按需生成。') }}
        <template v-if="library">{{ albumSummary }}</template>
      </p>
    </header>

    <div v-if="loading" class="album-grid">
      <div v-for="i in 6" :key="i" class="album-skeleton">
        <div class="skeleton album-skeleton__cover"></div>
        <div class="skeleton album-skeleton__line"></div>
      </div>
    </div>

    <div v-else-if="error" class="photos-empty glass">
      <h3>{{ t('加载失败') }}</h3>
      <p>{{ error }}</p>
      <button class="btn btn-primary btn-sm" type="button" @click="load">{{ t('重试') }}</button>
    </div>

    <div v-else-if="!library || !albums.length" class="photos-empty glass">
      <span class="photos-empty__icon"><ImageIcon :size="26" /></span>
      <h3>{{ library ? t('还没有照片') : t('还没有创建图片库') }}</h3>
      <p v-if="library">{{ t('在图片库目录下按相册新建文件夹并放入照片，然后在管理侧点击扫描。') }}</p>
      <p v-else>{{ t('前往管理后台新建一个类型为「图片」的媒体库，按文件夹整理的照片会自动成为相册。') }}</p>
      <a v-if="!library" class="btn btn-primary btn-sm" :href="ADMIN_PATH">{{ t('前往管理后台') }}</a>
    </div>

    <div v-else class="album-grid">
      <router-link v-for="album in albums" :key="album.id" :to="`/item/${album.id}`" class="album-card">
        <div class="album-card__cover">
          <MediaImage :source="album.poster" size="md" :title="album.title" kind="photo" :alt="album.title" />
          <span class="album-card__shade"></span>
          <span v-if="album.extra?.photoCount" class="album-card__count">{{ t('{count} 张', { count: album.extra.photoCount }) }}</span>
        </div>
        <div class="album-card__info">
          <strong class="clamp-1">{{ album.title }}</strong>
          <small>{{ t('相册') }}</small>
        </div>
      </router-link>
    </div>
    <div v-if="!loading && !error && albums.length && hasMore" class="grid-more">
      <button class="btn btn-ghost" type="button" :disabled="loadingMore" @click="loadMore">
        {{ loadingMore ? t('加载中…') : t('加载更多（已显示 {shown} / {total}）', { shown: albums.length, total }) }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.photos-page {
  padding-top: 22px;
  padding-bottom: 40px;
}
.photos-head {
  padding: 6px 0 8px;
}
.photos-head__eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.16em;
  color: var(--sol-mint);
  text-transform: uppercase;
}
.photos-head h1 {
  margin-top: 10px;
  font-size: clamp(26px, 3.2vw, 42px);
  font-weight: 800;
  line-height: 1.2;
}
.photos-head__desc {
  margin-top: 10px;
  max-width: 640px;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--sol-text-2);
}
.album-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(262px, 1fr));
  gap: 22px 18px;
  margin-top: 26px;
}
.album-card {
  display: block;
  border-radius: 20px;
  overflow: hidden;
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
  transition:
    transform 0.4s var(--sol-ease-out),
    border-color 0.3s,
    box-shadow 0.4s var(--sol-ease);
}
.album-card:hover {
  transform: translateY(-5px);
  border-color: var(--sol-border-strong);
  box-shadow: 0 26px 54px -24px rgba(0, 0, 0, 0.9);
}
.album-card__cover {
  position: relative;
  aspect-ratio: 4 / 3;
  overflow: hidden;
  background: #0e1120;
}
.album-card__cover :deep(img) {
  transition: transform 0.7s var(--sol-ease) !important;
}
.album-card:hover .album-card__cover :deep(img) {
  transform: scale(1.06) !important;
}
.album-card__shade {
  position: absolute;
  inset: 0;
  background: linear-gradient(180deg, transparent 55%, rgba(5, 6, 12, 0.55) 100%);
  pointer-events: none;
}
.album-card__count {
  position: absolute;
  right: 12px;
  bottom: 12px;
  height: 26px;
  padding: 0 10px;
  display: inline-flex;
  align-items: center;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  color: #fff;
  background: rgba(7, 8, 16, 0.6);
  border: 1px solid rgba(255, 255, 255, 0.16);
  backdrop-filter: blur(10px);
}
.album-card__info {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 13px 16px 14px;
}
.album-card__info strong {
  font-size: 15px;
  font-weight: 600;
}
.album-card__info small {
  flex-shrink: 0;
  font-size: 11.5px;
  color: var(--sol-text-3);
  letter-spacing: 0.08em;
}
.album-skeleton__cover {
  aspect-ratio: 4 / 3;
  border-radius: 20px;
}
.album-skeleton__line {
  height: 14px;
  width: 55%;
  margin-top: 14px;
  border-radius: 6px;
}
.photos-empty {
  margin-top: 26px;
  padding: 52px 24px;
  border-radius: 24px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  text-align: center;
}
.photos-empty__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 60px;
  height: 60px;
  border-radius: 20px;
  color: var(--sol-mint);
  background: rgba(62, 207, 178, 0.12);
  border: 1px solid rgba(62, 207, 178, 0.26);
  margin-bottom: 6px;
}
.photos-empty h3 {
  font-size: 18px;
}
.photos-empty p {
  max-width: 520px;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--sol-text-2);
  margin-bottom: 8px;
}
.grid-more {
  display: flex;
  justify-content: center;
  margin-top: 20px;
}
@media (max-width: 640px) {
  .album-grid {
    grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
    gap: 14px 10px;
  }
  .album-card {
    border-radius: 16px;
  }
  .album-card__info {
    padding: 10px 12px 11px;
  }
  .album-card__info strong {
    font-size: 13.5px;
  }
}
</style>
