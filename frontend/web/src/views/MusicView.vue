<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Disc3, Music, Play, Shuffle } from 'lucide-vue-next'
import PosterCard from '@/components/PosterCard.vue'
import { api, errorMessage } from '@/lib/api'
import { t, te } from '@/lib/i18n'
import { ADMIN_PATH } from '@/lib/runtime'
import type { Item, Library } from '@/lib/types'
import { useLibraryStore } from '@/stores/library'
import { usePlayerStore, type Track } from '@/stores/player'
import { useUiStore } from '@/stores/ui'

const libraryStore = useLibraryStore()
const player = usePlayerStore()
const ui = useUiStore()

const library = ref<Library | null>(null)
const albums = ref<Item[]>([])
const total = ref(0)
const page = ref(1)
const loading = ref(true)
const loadingMore = ref(false)
const error = ref('')
const shuffling = ref(false)

const totalTracks = computed(() => albums.value.reduce((sum, album) => sum + Number(album.extra?.trackCount || 0), 0))
const hasMore = computed(() => albums.value.length < total.value)
const albumSummary = computed(() => {
  if (!library.value) return ''
  if (albums.value.length < total.value) {
    return totalTracks.value
      ? t('已加载 {loaded} / {total} 张专辑，共 {tracks} 首曲目。', {
          loaded: albums.value.length,
          total: total.value,
          tracks: totalTracks.value,
        })
      : t('已加载 {loaded} / {total} 张专辑。', { loaded: albums.value.length, total: total.value })
  }
  return totalTracks.value
    ? t('共 {albums} 张专辑 · {tracks} 首曲目。', { albums: total.value, tracks: totalTracks.value })
    : t('共 {count} 张专辑。', { count: total.value })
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
    const lib = libraryStore.byKind['music']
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

function toTracks(album: Item): Track[] {
  return (album.children || []).map((track) => ({
    id: track.id,
    title: track.title,
    artist: track.extra?.artist || album.extra?.artist,
    album: album.title,
    durationMs: track.durationMs,
    cover: album.poster || null,
  }))
}

async function playAlbum(album: Item, fromRandom = false) {
  try {
    const res = await api(`/items/${album.id}`)
    const tracks = toTracks(res.item)
    if (!tracks.length) {
      ui.toast(t('这张专辑还没有曲目'), 'info')
      return
    }
    const start = fromRandom ? Math.floor(Math.random() * tracks.length) : 0
    await player.playQueue(tracks, start)
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  }
}

async function playRandomAlbum() {
  if (!albums.value.length) return
  shuffling.value = true
  try {
    const album = albums.value[Math.floor(Math.random() * albums.value.length)]
    await playAlbum(album, true)
  } finally {
    shuffling.value = false
  }
}
</script>

<template>
  <div class="container music-page">
    <header class="music-head">
      <div class="music-head__icon"><Music :size="30" /></div>
      <div class="music-head__text">
        <p class="music-head__eyebrow"><Disc3 :size="14" /> {{ t('音乐') }}</p>
        <h1><span class="text-gradient">{{ t('用旋律') }}</span>{{ t('，收留一段时光') }}</h1>
        <p class="music-head__desc">
          {{ t('专辑与曲目自动从 ID3 标签整理，点击任意专辑即可播放全部。') }}
          <template v-if="library">{{ albumSummary }}</template>
        </p>
      </div>
      <div class="music-head__actions">
        <button class="btn btn-primary" type="button" :disabled="!albums.length || shuffling" @click="playRandomAlbum">
          <Shuffle :size="17" />
          {{ t('随机播放一张专辑') }}
        </button>
      </div>
    </header>

    <div v-if="loading" class="music-grid">
      <div v-for="i in 8" :key="i" class="music-skeleton">
        <div class="skeleton music-skeleton__art"></div>
        <div class="skeleton music-skeleton__line"></div>
      </div>
    </div>

    <div v-else-if="error" class="music-empty glass">
      <h3>{{ t('加载失败') }}</h3>
      <p>{{ error }}</p>
      <button class="btn btn-primary btn-sm" type="button" @click="load">{{ t('重试') }}</button>
    </div>

    <div v-else-if="!library || !albums.length" class="music-empty glass">
      <span class="music-empty__icon"><Music :size="26" /></span>
      <h3>{{ library ? t('音乐库还是空的') : t('还没有创建音乐库') }}</h3>
      <p v-if="library">{{ t('把专辑文件夹（如') }} <code>{{ t('歌手/专辑/01 歌名.mp3') }}</code>{{ t('）放进') }} <code>{{ library.paths?.[0]?.rootPath || t('音乐库目录') }}</code>{{ t('，然后在管理侧扫描即可。') }}</p>
      <p v-else>{{ t('前往管理后台新建一个类型为「音乐」的媒体库，拾光会自动读取音乐标签并整理专辑。') }}</p>
      <a v-if="!library" class="btn btn-primary btn-sm" :href="ADMIN_PATH">{{ t('前往管理后台') }}</a>
    </div>

    <template v-else>
      <div class="section-head">
        <h2 class="section-title"><span class="accent-bar"></span>{{ t('全部专辑') }}</h2>
        <span class="section-sub">{{ te('{count} 张', '{count} albums', { count: albums.length }) }}</span>
      </div>
      <div class="music-grid">
        <PosterCard v-for="album in albums" :key="album.id" :item="album" library-kind="music" aspect="square" />
      </div>
      <div v-if="hasMore" class="grid-more">
        <button class="btn btn-ghost" type="button" :disabled="loadingMore" @click="loadMore">
          {{ loadingMore ? t('加载中…') : t('加载更多（已显示 {shown} / {total}）', { shown: albums.length, total }) }}
        </button>
      </div>
    </template>
  </div>
</template>

<style scoped>
.music-page {
  padding-top: 22px;
  padding-bottom: 40px;
}
.music-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 20px;
  padding: clamp(20px, 2.8vw, 34px);
  border-radius: 28px;
  background:
    radial-gradient(60% 120% at 0% 0%, rgba(139, 108, 255, 0.24), transparent 62%),
    radial-gradient(50% 120% at 100% 100%, rgba(91, 140, 255, 0.18), transparent 60%),
    linear-gradient(160deg, rgba(22, 26, 48, 0.85), rgba(10, 12, 24, 0.85));
  border: 1px solid rgba(255, 255, 255, 0.09);
  position: relative;
  overflow: hidden;
}
.music-head__icon {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 78px;
  height: 78px;
  border-radius: 26px;
  color: #fff;
  background: linear-gradient(140deg, #8b6cff, #5b8cff 60%, #62d4e8);
  box-shadow:
    inset 0 0 0 1px rgba(255, 255, 255, 0.25),
    0 20px 44px -16px rgba(110, 110, 255, 0.7);
}
.music-head__text {
  flex: 1;
  min-width: 240px;
}
.music-head__eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.16em;
  color: #b9a6ff;
  text-transform: uppercase;
}
.music-head h1 {
  margin-top: 8px;
  font-size: clamp(24px, 2.8vw, 38px);
  font-weight: 800;
  line-height: 1.2;
}
.music-head__desc {
  margin-top: 8px;
  font-size: 13.5px;
  line-height: 1.75;
  color: var(--sol-text-2);
  max-width: 620px;
}
.music-head__actions {
  flex-shrink: 0;
}
.music-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 28px 18px;
  margin-top: 22px;
}
.music-grid :deep(.pcard) {
  width: 100% !important;
}
.music-skeleton__art {
  aspect-ratio: 1 / 1;
  border-radius: 18px;
}
.music-skeleton__line {
  height: 14px;
  width: 70%;
  margin-top: 12px;
  border-radius: 6px;
}
.music-empty {
  margin-top: 26px;
  padding: 52px 24px;
  border-radius: 24px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  text-align: center;
}
.music-empty__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 60px;
  height: 60px;
  border-radius: 20px;
  color: #b9a6ff;
  background: rgba(139, 108, 255, 0.12);
  border: 1px solid rgba(139, 108, 255, 0.26);
  margin-bottom: 6px;
}
.music-empty h3 {
  font-size: 18px;
}
.music-empty p {
  max-width: 540px;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--sol-text-2);
  margin-bottom: 8px;
}
.music-empty code {
  font-family: var(--sol-font-mono);
  font-size: 12px;
  padding: 1px 6px;
  border-radius: 6px;
  background: var(--sol-surface-2);
  color: var(--sol-text);
}
.grid-more {
  display: flex;
  justify-content: center;
  margin-top: 20px;
}
@media (max-width: 640px) {
  .music-head__icon {
    width: 58px;
    height: 58px;
    border-radius: 19px;
  }
  .music-head__actions {
    width: 100%;
  }
  .music-head__actions .btn {
    width: 100%;
  }
  .music-grid {
    grid-template-columns: repeat(auto-fill, minmax(132px, 1fr));
    gap: 22px 12px;
  }
}
</style>
