<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch, type Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Bell,
  BellRing,
  Check,
  ChevronDown,
  ChevronLeft,
  Clapperboard,
  Download,
  Film,
  Heart,
  Image as ImageIcon,
  ListPlus,
  Loader2,
  Mic,
  Music,
  Play,
  Plus,
  RefreshCw,
  Share2,
  Star,
  Tv,
  X,
  Zap,
} from 'lucide-vue-next'
import MediaImage from '@/components/MediaImage.vue'
import PhotoLightbox, { type LightboxImage } from '@/components/PhotoLightbox.vue'
import PosterCard from '@/components/PosterCard.vue'
import Row from '@/components/Row.vue'
import { API_BASE, api, errorMessage, tokenRevision, tokenStore } from '@/lib/api'
import { isEnglish, t, te } from '@/lib/i18n'
import { saveBlob } from '@/lib/native'
import {
  KIND_LABEL_FALLBACK,
  formatDuration,
  formatDurationLong,
  gradientFor,
  mediaUrl,
  ratingSourceLabel,
  timeAgo,
  topKind,
} from '@/lib/media'
import type { Collection, Item } from '@/lib/types'
import { useLibraryStore } from '@/stores/library'
import { usePlayerStore, type Track } from '@/stores/player'
import { useUiStore } from '@/stores/ui'

const route = useRoute()
const router = useRouter()
const libraryStore = useLibraryStore()
const player = usePlayerStore()
const ui = useUiStore()

const item = ref<Item | null>(null)
const loading = ref(true)
const error = ref('')
const similar = ref<Item[]>([])
const overviewOpen = ref(false)
const lightbox = ref<number | null>(null)
const subscription = ref(false)
const subscriptionBusy = ref(false)
const posterOpen = ref(false)
const posterTemplates = ref<{ id: string; label: string; description?: string }[]>([
  { id: 'classic', label: '经典流光' },
  { id: 'cinema', label: '影院银幕' },
  { id: 'minimal', label: '留白极简' },
  { id: 'aurora', label: '极光渐变' },
])
const posterTemplate = ref('classic')
const posterAccent = ref('')
const posterDownloadBusy = ref(false)
const POSTER_ACCENTS = ['#F6B64B', '#E8B04A', '#8B6CFF', '#5B8CFF', '#E86A8A', '#3ECF8E']
const canSubscribe = computed(() => {
  const current = item.value
  if (!current) return false
  const info = current.library?.kindInfo
  return !!info && info.structure === 'series' && current.kind === current.library?.kind
})
const posterUrl = computed(() => {
  if (!item.value) return ''
  void tokenRevision.value
  const params = new URLSearchParams({ token: tokenStore.get() })
  if (posterTemplate.value && posterTemplate.value !== 'classic') params.set('template', posterTemplate.value)
  if (posterAccent.value) params.set('accent', posterAccent.value)
  return `${API_BASE}/items/${item.value.id}/share-poster?${params.toString()}`
})

// Collections ("加入片单")
const collectionsOpen = ref(false)
const collections = ref<Collection[]>([])
const collectionsLoading = ref(false)
const newCollectionName = ref('')
const collectionBusy = ref('')

// Series: seasons + episodes
const seasonId = ref('')
const seasonDetail = ref<Item | null>(null)
const seasonLoading = ref(false)
const seasonError = ref('')

const KIND_ICONS: Record<string, Component> = {
  film: Film,
  tv: Tv,
  mic: Mic,
  zap: Zap,
  clapperboard: Clapperboard,
  music: Music,
  image: ImageIcon,
}

const kind = computed(() => topKind(item.value?.kind, item.value?.library?.kind))
const kindInfo = computed(() => item.value?.library?.kindInfo || libraryStore.kindInfoFor(kind.value))
const kindLabel = computed(() => {
  const info = kindInfo.value
  if (isEnglish.value && info?.labelEn) return info.labelEn
  return info?.label || KIND_LABEL_FALLBACK[kind.value] || ''
})
const kindIcon = computed<Component>(() => KIND_ICONS[kindInfo.value?.icon || ''] || Film)
const isTrack = computed(() => !!item.value?.kind.endsWith('.track'))
const isPhotoImage = computed(() => !!item.value?.kind.endsWith('.image'))
const isAlbum = computed(() => !isTrack.value && (kindInfo.value?.structure === 'album' || kind.value === 'music'))
const isPhotoAlbum = computed(() => !isPhotoImage.value && (kindInfo.value?.structure === 'photo_album' || kind.value === 'photo'))
const episodeLabel = computed(() => t(kindInfo.value?.episodeLabel || '集'))
const isDefaultEpisodeLabel = computed(() => !kindInfo.value?.episodeLabel || kindInfo.value.episodeLabel === '集')
const loadingMoreChildren = ref(false)

const childrenOwner = computed<Item | null>(() => {
  const current = item.value
  if (!current) return null
  if (current.kind.endsWith('.season')) return current
  if (seasonChips.value.length && seasonDetail.value) return seasonDetail.value
  return current
})
const hasMoreChildren = computed(() => {
  const owner = childrenOwner.value
  if (!owner) return false
  return Number(owner.childrenTotal || 0) > (owner.children?.length || 0)
})

const ratingEntries = computed<[string, number][]>(() => {
  const ratings = item.value?.ratings || {}
  const order = ['douban', 'tmdb', 'nfo', 'imdb', 'bangumi']
  return (Object.entries(ratings) as [string, number][])
    .filter(([, value]) => value !== null && value !== undefined && Number(value) > 0)
    .sort((a, b) => {
      const ia = order.indexOf(a[0].toLowerCase())
      const ib = order.indexOf(b[0].toLowerCase())
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib)
    })
})

const seasonChips = computed<Item[]>(() => {
  const kids = item.value?.children || []
  return kids.length && kids.every((kid) => kid.kind.endsWith('.season')) ? kids : []
})
const showEpisodes = computed(() => {
  if (!item.value) return false
  return item.value.kind.endsWith('.season') || seasonChips.value.length > 0
})
const episodes = computed<Item[]>(() => {
  if (!item.value) return []
  if (item.value.kind.endsWith('.season')) return item.value.children || []
  return seasonDetail.value?.children || []
})

const trackList = computed<Track[]>(() =>
  (item.value?.children || []).map((track) => ({
    id: track.id,
    title: track.title,
    artist: track.extra?.artist || item.value?.extra?.artist,
    album: item.value?.title,
    durationMs: track.durationMs,
    cover: item.value?.poster || null,
  })),
)

let loadSeq = 0
let seasonSeq = 0
let subscriptionSeq = 0
let favoriteOpSeq = 0
let subscriptionOpSeq = 0
let posterOpSeq = 0
let collectionsSeq = 0
let collectionOpSeq = 0
let childMoreSeq = 0
const favoriteBusy = ref(false)
const photoImages = computed<LightboxImage[]>(() => {
  const current = item.value
  if (!current) return []
  if (isPhotoImage.value) {
    if (!current.poster) return []
    return [
      {
        src: mediaUrl(current.poster, 'orig'),
        thumb: mediaUrl(current.poster, 'md'),
        poster: current.poster,
        title: current.title,
        subtitle: current.extra?.width ? `${current.extra.width} × ${current.extra.height}` : '',
      },
    ]
  }
  return (current.children || [])
    .filter((child) => !!child.poster)
    .map((child) => ({
      src: mediaUrl(child.poster, 'orig'),
      thumb: mediaUrl(child.poster, 'md'),
      poster: child.poster || '',
      title: child.title,
      subtitle: child.extra?.width ? `${child.extra.width} × ${child.extra.height}` : '',
    }))
})

const primaryLabel = computed(() => {
  const current = item.value
  if (!current) return t('播放')
  if (isPhotoImage.value) return t('查看原图')
  if (isAlbum.value) return t('播放全部')
  if (isPhotoAlbum.value) return t('浏览照片')
  if (current.playable) {
    const p = current.progress
    if (p && !p.finished && p.positionMs > 3000) {
      return t('继续观看 · {time}', { time: formatDuration(p.positionMs) })
    }
    if (p?.finished) return t('再次播放')
    return t('立即播放')
  }
  if (seasonChips.value.length) {
    const watched = seasonChips.value.reduce((sum, s) => sum + Number(s.extra?.watchedCount || 0), 0)
    return watched > 0
      ? t('继续观看')
      : isDefaultEpisodeLabel.value
        ? t('从第 1 集开始')
        : t('从第 1 {label}开始', { label: episodeLabel.value })
  }
  if (episodes.value.length) {
    const p = current.progress
    if (p && !p.finished && p.positionMs > 3000) {
      return t('继续观看 · {time}', { time: formatDuration(p.positionMs) })
    }
    return isDefaultEpisodeLabel.value
      ? t('从第 1 集开始')
      : t('从第 1 {label}开始', { label: episodeLabel.value })
  }
  return t('播放')
})

const showPrimary = computed(() => {
  if (!item.value) return false
  return (
    item.value.playable ||
    seasonChips.value.length > 0 ||
    episodes.value.length > 0 ||
    isAlbum.value ||
    isPhotoAlbum.value ||
    (isPhotoImage.value && !!item.value.poster)
  )
})

function libraryLink(library: NonNullable<Item['library']>): string {
  const k = library.kind
  if (k === 'short_video') return '/shorts'
  if (k === 'music') return '/music'
  if (k === 'photo') return '/photos'
  return `/browse/${library.id}`
}

async function load(id: string) {
  const seq = ++loadSeq
  loading.value = true
  error.value = ''
  similar.value = []
  overviewOpen.value = false
  posterOpen.value = false
  collectionsSeq += 1
  collectionOpSeq += 1
  collectionsOpen.value = false
  collections.value = []
  collectionBusy.value = ''
  lightbox.value = null
  seasonId.value = ''
  seasonDetail.value = null
  seasonError.value = ''
  loadingMoreChildren.value = false
  favoriteOpSeq += 1
  subscriptionOpSeq += 1
  posterOpSeq += 1
  favoriteBusy.value = false
  subscriptionBusy.value = false
  posterDownloadBusy.value = false
  childMoreSeq += 1
  subscriptionSeq += 1
  subscription.value = false
  try {
    const res = await api(`/items/${id}`)
    if (seq !== loadSeq) return
    if (!res || !res.item) {
      item.value = null
      return
    }
    item.value = res.item
    void loadSubscription(res.item)
    const kids: Item[] = res.item.children || []
    if (kids.length && kids.every((kid) => kid.kind.endsWith('.season'))) {
      const preferred =
        kids.find((s) => {
          const extra = s.extra || {}
          return Number(extra.watchedCount || 0) > 0 && Number(extra.watchedCount || 0) < Number(extra.episodeCount || 0)
        }) || kids[0]
      seasonId.value = preferred.id
      // Render the main item immediately and let the season area show its own local skeleton.
      loading.value = false
      void loadSimilar(res.item)
      await loadSeason(preferred.id)
    } else {
      void loadSimilar(res.item)
    }
  } catch (e) {
    if (seq !== loadSeq) return
    error.value = errorMessage(e)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

async function loadSubscription(current: Item) {
  const seq = ++subscriptionSeq
  subscription.value = false
  const info = current.library?.kindInfo
  if (!info || info.structure !== 'series' || current.kind !== current.library?.kind) return
  try {
    const res = await api<{ subscribed: boolean }>(`/me/subscriptions/${current.id}`)
    if (seq === subscriptionSeq && item.value?.id === current.id) subscription.value = !!res.subscribed
  } catch {
    if (seq === subscriptionSeq && item.value?.id === current.id) subscription.value = false
  }
}

async function toggleSubscription() {
  const current = item.value
  if (!current || subscriptionBusy.value) return
  const op = ++subscriptionOpSeq
  subscriptionBusy.value = true
  // Invalidate an in-flight initial subscription lookup so it cannot overwrite this toggle.
  subscriptionSeq += 1
  const next = !subscription.value
  try {
    if (next) {
      await api('/me/subscriptions', { method: 'POST', body: { seriesId: current.id } })
      if (item.value?.id === current.id) {
        subscription.value = true
        ui.toast(t('已追更，新剧集入库时会通知你'), 'success', 2200)
      }
    } else {
      await api(`/me/subscriptions/${current.id}`, { method: 'DELETE' })
      if (item.value?.id === current.id) {
        subscription.value = false
        ui.toast(t('已取消追更'), 'info', 1600)
      }
    }
  } catch (e) {
    if (item.value?.id === current.id) ui.toast(errorMessage(e), 'error')
  } finally {
    if (op === subscriptionOpSeq) subscriptionBusy.value = false
  }
}

async function openPoster() {
  if (!item.value) return
  posterOpen.value = true
  try {
    const res = await api<{ items: { id: string; label: string; description?: string }[] }>('/posters/templates')
    if (res?.items?.length) posterTemplates.value = res.items
  } catch {
    /* keep built-in defaults */
  }
}

async function downloadPoster() {
  const current = item.value
  if (!current || posterDownloadBusy.value) return
  const op = ++posterOpSeq
  const url = posterUrl.value
  const filename = `solune-${current.title}-poster.jpg`
  posterDownloadBusy.value = true
  try {
    const res = await fetch(url, { credentials: 'include' })
    if (!res.ok) throw new Error(t('下载海报失败'))
    const blob = await res.blob()
    if (op !== posterOpSeq) return
    const result = await saveBlob(filename, 'image/jpeg', blob)
    if (result === 'native') ui.toast(t('已打开保存窗口'), 'success', 1800)
    else if (result === 'cancelled') ui.toast(t('已取消保存'), 'info', 1800)
  } catch (e) {
    if (op === posterOpSeq) ui.toast(errorMessage(e), 'error')
  } finally {
    if (op === posterOpSeq) posterDownloadBusy.value = false
  }
}

async function loadSeason(id: string) {
  const seq = ++seasonSeq
  seasonLoading.value = true
  seasonError.value = ''
  try {
    const res = await api(`/items/${id}`)
    if (seq !== seasonSeq || seasonId.value !== id) return
    seasonDetail.value = res.item
  } catch (e) {
    if (seq === seasonSeq && seasonId.value === id) {
      seasonDetail.value = null
      seasonError.value = errorMessage(e)
    }
  } finally {
    if (seq === seasonSeq) seasonLoading.value = false
  }
}

function selectSeason(id: string, force = false) {
  if (seasonId.value === id && !force && !seasonError.value) return
  seasonId.value = id
  void loadSeason(id)
}

async function loadSimilar(current: Item) {
  if (
    current.kind.endsWith('.season') ||
    current.kind.endsWith('.episode') ||
    current.kind.endsWith('.track') ||
    current.kind.endsWith('.image') ||
    current.kind === 'music' ||
    current.kind === 'photo'
  ) {
    return
  }
  try {
    const res = await api(`/items/${current.id}/similar`, { query: { limit: 12 } })
    if (item.value?.id === current.id) similar.value = res.items || []
  } catch {
    /* recommendations are optional */
  }
}

watch(
  () => route.params.id,
  (id) => {
    if (id) void load(String(id))
  },
  { immediate: true },
)

function primaryPlay() {
  const current = item.value
  if (!current) return
  if (isTrack.value) {
    void player.playSingle({
      id: current.id,
      title: current.title,
      artist: current.extra?.artist,
      album: current.series?.title || current.extra?.album,
      durationMs: current.durationMs,
      cover: current.series?.poster || current.poster || null,
    })
    return
  }
  if (isPhotoImage.value) {
    if (photoImages.value.length) lightbox.value = 0
    return
  }
  if (isAlbum.value) {
    playAll()
    return
  }
  if (isPhotoAlbum.value) {
    if (photoImages.value.length) lightbox.value = 0
    return
  }
  router.push(`/play/${current.id}`)
}

async function loadMoreChildren() {
  const owner = childrenOwner.value
  if (!owner || loadingMoreChildren.value || !hasMoreChildren.value) return
  const seq = loadSeq
  const token = ++childMoreSeq
  loadingMoreChildren.value = true
  try {
    const offset = owner.children?.length || 0
    const res = await api<{ items: Item[]; total: number }>(`/items/${owner.id}/children`, {
      query: { offset, page_size: 100 },
    })
    if (seq !== loadSeq || token !== childMoreSeq || childrenOwner.value !== owner) return
    const existingIds = new Set((owner.children || []).map((child) => child.id))
    const incoming = (res.items || []).filter((child) => !existingIds.has(child.id))
    owner.children = [...(owner.children || []), ...incoming]
    owner.childrenTotal = incoming.length ? (res.total ?? owner.children.length) : owner.children.length
  } catch (e) {
    if (seq === loadSeq && token === childMoreSeq) ui.toast(errorMessage(e), 'error')
  } finally {
    if (token === childMoreSeq) loadingMoreChildren.value = false
  }
}

function playAll() {
  if (trackList.value.length) void player.playQueue(trackList.value, 0)
}
function playTrack(index: number) {
  void player.playQueue(trackList.value, index)
}
function playEpisode(ep: Item) {
  router.push(`/play/${ep.id}`)
}

async function openCollections() {
  const current = item.value
  if (!current) return
  const seq = ++collectionsSeq
  collectionsOpen.value = true
  collectionsLoading.value = true
  collections.value = []
  try {
    const res = await api('/me/collections', { query: { itemId: current.id } })
    if (seq !== collectionsSeq || item.value?.id !== current.id) return
    collections.value = res.items || []
  } catch (e) {
    if (seq !== collectionsSeq) return
    ui.toast(errorMessage(e), 'error')
    collections.value = []
  } finally {
    if (seq === collectionsSeq) collectionsLoading.value = false
  }
}

async function toggleCollection(collection: Collection) {
  const current = item.value
  if (!current || collectionBusy.value) return
  const op = ++collectionOpSeq
  collectionBusy.value = collection.id
  try {
    if (collection.contains) {
      await api(`/me/collections/${collection.id}/items/${current.id}`, { method: 'DELETE' })
      collection.contains = false
      collection.itemCount = Math.max(0, collection.itemCount - 1)
      ui.toast(t('已从「{name}」移除', { name: collection.name }), 'success', 1600)
    } else {
      await api(`/me/collections/${collection.id}/items`, { method: 'POST', body: { itemId: current.id } })
      collection.contains = true
      collection.itemCount += 1
      ui.toast(t('已加入片单「{name}」', { name: collection.name }), 'success', 1600)
    }
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    if (collectionOpSeq === op) collectionBusy.value = ''
  }
}

async function createCollectionAndAdd() {
  const current = item.value
  const name = newCollectionName.value.trim()
  if (!current || !name || collectionBusy.value) return
  const op = ++collectionOpSeq
  collectionBusy.value = 'create'
  try {
    const created = await api('/me/collections', { method: 'POST', body: { name } })
    newCollectionName.value = ''
    try {
      await api(`/me/collections/${created.collection.id}/items`, { method: 'POST', body: { itemId: current.id } })
      ui.toast(t('已创建片单「{name}」并加入', { name }), 'success')
    } catch (e) {
      ui.toast(errorMessage(e), 'error')
    }
    const res = await api('/me/collections', { query: { itemId: current.id } })
    if (item.value?.id === current.id && collectionsOpen.value) collections.value = res.items || []
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    if (collectionOpSeq === op) collectionBusy.value = ''
  }
}

async function toggleFavorite() {
  const current = item.value
  if (!current || favoriteBusy.value) return
  const op = ++favoriteOpSeq
  const next = !current.favorite
  favoriteBusy.value = true
  try {
    await api(`/items/${current.id}/favorite`, { method: next ? 'POST' : 'DELETE' })
    if (item.value?.id === current.id) {
      item.value.favorite = next
      ui.toast(next ? t('已加入收藏') : t('已取消收藏'), 'success', 1800)
    }
  } catch (e) {
    if (item.value?.id === current.id) ui.toast(errorMessage(e), 'error')
  } finally {
    if (op === favoriteOpSeq) favoriteBusy.value = false
  }
}

function roleLabel(role: string): string {
  return role === 'director' ? t('导演') : role === 'writer' ? t('编剧') : t('演员')
}
function seasonTitle(season: Item): string {
  return season.seasonNumber === 0 ? t('特别篇') : t('第 {number} 季', { number: season.seasonNumber ?? '' })
}
function continueInfo(): string {
  const p = item.value?.progress
  if (!p || p.finished) return ''
  const percent = Math.round((p.percent || 0) * 100)
  const position = formatDuration(p.positionMs)
  if (p.updatedAt) {
    return t('已观看 {percent}% · 看到 {time} · {updated}', {
      percent,
      time: position,
      updated: timeAgo(p.updatedAt),
    })
  }
  return t('已观看 {percent}% · 看到 {time}', { percent, time: position })
}

function goBack() {
  if (window.history.length > 1) router.back()
  else router.push('/')
}

function onModalKeydown(event: KeyboardEvent) {
  if (event.key !== 'Escape' || event.defaultPrevented) return
  if (collectionsOpen.value) {
    collectionsOpen.value = false
    event.preventDefault()
    event.stopImmediatePropagation()
  } else if (posterOpen.value) {
    posterOpen.value = false
    event.preventDefault()
    event.stopImmediatePropagation()
  }
}

onMounted(() => window.addEventListener('keydown', onModalKeydown, true))
onBeforeUnmount(() => window.removeEventListener('keydown', onModalKeydown, true))

</script>

<template>
  <div class="detail">
    <!-- loading -->
    <div v-if="loading" class="container detail__loading">
      <div class="skeleton detail__skeleton-hero"></div>
      <div class="detail__skeleton-row">
        <div class="skeleton detail__skeleton-line w40"></div>
        <div class="skeleton detail__skeleton-line w70"></div>
        <div class="skeleton detail__skeleton-line w55"></div>
      </div>
    </div>

    <div v-else-if="error || !item" class="container detail__error glass">
      <h2>{{ t('没有找到这部作品') }}</h2>
      <p>{{ error || t('它可能已经从媒体库中移除。') }}</p>
      <div class="detail__error-actions">
        <button class="btn btn-primary" type="button" @click="load(String(route.params.id))"><RefreshCw :size="16" /> {{ t('重试') }}</button>
        <button class="btn btn-ghost" type="button" @click="goBack"><ChevronLeft :size="16" /> {{ t('返回') }}</button>
      </div>
    </div>

    <template v-else>
      <!-- Ambient backdrop -->
      <div class="detail__bg" aria-hidden="true">
        <MediaImage :source="item.backdrop || item.poster" size="lg" :title="item.title" :kind="kind" :alt="item.title" eager />
        <div class="detail__bg-veil"></div>
      </div>

      <div class="container detail__inner">
        <button class="detail__back" type="button" @click="goBack">
          <ChevronLeft :size="18" />
          {{ t('返回') }}
        </button>

        <header class="detail__head">
          <div class="detail__poster">
            <MediaImage :source="item.poster || item.backdrop" size="md" :title="item.title" :kind="kind" :alt="item.title" eager />
          </div>

          <div class="detail__info">
            <div class="detail__crumbs">
              <span class="pill">
                <component :is="kindIcon" :size="12" />
                {{ kindLabel }}
              </span>
              <template v-if="item.series">
                <router-link :to="`/item/${item.series.id}`" class="crumb-link">{{ item.series.title }}</router-link>
                <span class="sep">/</span>
              </template>
              <template v-if="item.season">
                <span>{{ item.season.title }}</span>
                <span class="sep">/</span>
              </template>
              <router-link v-if="item.library && item.library.name !== kindLabel" :to="libraryLink(item.library)" class="crumb-link">
                {{ item.library.name }}
              </router-link>
            </div>

            <h1 class="detail__title">{{ item.title }}</h1>
            <p v-if="item.originalTitle && item.originalTitle !== item.title" class="detail__orig">{{ item.originalTitle }}</p>
            <p v-if="item.extra?.tagline" class="detail__tagline">「{{ item.extra.tagline }}」</p>

            <div class="detail__meta">
              <span v-if="item.year">{{ item.year }}</span>
              <span v-if="item.airDate">{{ t('播出 {date}', { date: item.airDate }) }}</span>
              <span v-if="item.durationMs">{{ formatDurationLong(item.durationMs) }}</span>
              <span v-if="item.extra?.artist">{{ item.extra.artist }}</span>
              <span v-if="item.extra?.author">@{{ item.extra.author }}</span>
              <span v-if="item.extra?.width && item.extra?.height">{{ item.extra.width }} × {{ item.extra.height }}</span>
            </div>

            <div v-if="ratingEntries.length || item.genres?.length" class="detail__badges">
              <span v-for="[source, value] in ratingEntries" :key="source" class="rating-pill">
                <Star :size="12" fill="currentColor" stroke-width="0" />
                <small>{{ ratingSourceLabel(source) }}</small>
                <strong>{{ Number(value).toFixed(1) }}</strong>
              </span>
              <span v-for="g in item.genres" :key="g" class="tag">{{ g }}</span>
              <span v-for="tag in (item.tags || []).slice(0, 4)" :key="tag" class="tag tag--soft"># {{ tag }}</span>
            </div>

            <template v-if="item.overview">
              <p class="detail__overview" :class="{ 'is-open': overviewOpen }">{{ item.overview }}</p>
              <button v-if="item.overview.length > 96" class="detail__more" type="button" @click="overviewOpen = !overviewOpen">
                {{ overviewOpen ? t('收起') : t('展开全部') }}
                <ChevronDown :size="15" :class="{ rotated: overviewOpen }" />
              </button>
            </template>

            <div class="detail__actions">
              <button v-if="showPrimary" class="btn btn-primary detail__play" type="button" @click="primaryPlay">
                <Play :size="18" fill="currentColor" stroke-width="0" />
                {{ primaryLabel }}
              </button>
              <button
                class="btn-icon detail__fav"
                :class="{ 'is-active': item.favorite }"
                type="button"
                :title="item.favorite ? t('取消收藏') : te('收藏', 'Add to favorites')"
                :aria-label="item.favorite ? t('取消收藏') : te('收藏', 'Add to favorites')"
                @click="toggleFavorite"
              >
                <Heart :size="19" :fill="item.favorite ? 'currentColor' : 'none'" />
              </button>
              <button class="btn-icon detail__fav" type="button" :title="t('加入片单')" :aria-label="t('加入片单')" @click="openCollections">
                <ListPlus :size="19" />
              </button>
              <button
                v-if="canSubscribe"
                class="btn-icon detail__fav"
                :class="{ 'is-active': subscription }"
                type="button"
                :title="subscription ? t('取消追更') : t('追更')"
                :aria-label="subscription ? t('取消追更') : t('追更')"
                :disabled="subscriptionBusy"
                @click="toggleSubscription"
              >
                <BellRing v-if="subscription" :size="19" />
                <Bell v-else :size="19" />
              </button>
              <button class="btn-icon detail__fav" type="button" :title="t('分享海报')" :aria-label="t('分享海报')" @click="openPoster">
                <Share2 :size="19" />
              </button>
            </div>
            <p v-if="continueInfo()" class="detail__resume">{{ continueInfo() }}</p>
          </div>
        </header>

        <!-- Series: seasons + episodes -->
        <section v-if="showEpisodes" class="detail__section">
          <div class="section-head detail__ep-head">
            <h2 class="section-title">
              <span class="accent-bar"></span>
              {{ item.kind.endsWith('.season') ? t('剧集列表') : t('选集') }}
              <small v-if="episodes.length" class="detail__count">{{ episodes.length }} {{ episodeLabel }}</small>
            </h2>
            <div v-if="seasonChips.length" class="season-tabs">
              <button
                v-for="season in seasonChips"
                :key="season.id"
                class="season-tab"
                :class="{ active: seasonId === season.id }"
                type="button"
                @click="selectSeason(season.id)"
              >
                {{ seasonTitle(season) }}
                <small v-if="season.extra?.episodeCount">
                  {{ season.extra.watchedCount || 0 }}/{{ season.extra.episodeCount }}
                </small>
              </button>
            </div>
          </div>

          <div v-if="seasonLoading" class="ep-list">
            <div v-for="i in 4" :key="i" class="skeleton ep-skeleton"></div>
          </div>
          <div v-else-if="seasonError" class="detail__season-error">
            <p>{{ seasonError }}</p>
            <button class="btn btn-ghost btn-sm" type="button" :disabled="seasonLoading" @click="selectSeason(seasonId, true)">
              <RefreshCw :size="14" /> {{ t('重试') }}
            </button>
          </div>
          <div v-else-if="episodes.length" class="ep-list">
            <button v-for="ep in episodes" :key="ep.id" class="ep-card" type="button" @click="playEpisode(ep)">
              <span class="ep-card__thumb">
                <MediaImage :source="ep.backdrop || item.backdrop || item.poster" size="md" :title="ep.title" :kind="kind" />
                <span class="ep-card__play"><Play :size="16" fill="currentColor" stroke-width="0" /></span>
                <span v-if="ep.progress?.finished" class="ep-card__done"><Check :size="13" :stroke-width="3" /></span>
                <span v-if="ep.progress && !ep.progress.finished" class="ep-card__bar">
                  <i :style="{ width: `${Math.round((ep.progress.percent || 0) * 100)}%` }"></i>
                </span>
              </span>
              <span class="ep-card__body">
                <span class="ep-card__no">
                  {{ isDefaultEpisodeLabel ? t('第 {number} 集', { number: ep.episodeNumber ?? '' }) : t('第 {number} {label}', { number: ep.episodeNumber ?? '', label: episodeLabel }) }}
                  <template v-if="ep.airDate"> · {{ ep.airDate }}</template>
                </span>
                <strong class="clamp-1">{{ ep.title }}</strong>
                <small v-if="ep.overview" class="clamp-1 ep-card__desc">{{ ep.overview }}</small>
                <small v-if="ep.durationMs" class="ep-card__meta">{{ formatDuration(ep.durationMs) }}</small>
              </span>
            </button>
          </div>
          <p v-else class="detail__none">{{ t('这一季暂时没有可播放的剧集。') }}</p>
          <div v-if="episodes.length && hasMoreChildren" class="detail__load-more">
            <button class="btn btn-ghost btn-sm" type="button" :disabled="loadingMoreChildren" @click="loadMoreChildren">
              {{ loadingMoreChildren ? t('加载中…') : t('加载更多（已显示 {shown} / {total}）', { shown: episodes.length, total: childrenOwner?.childrenTotal || episodes.length }) }}
            </button>
          </div>
        </section>

        <!-- Music album tracks -->
        <section v-if="isAlbum" class="detail__section">
          <div class="section-head">
            <h2 class="section-title">
              <span class="accent-bar"></span>
              {{ t('曲目') }}
              <small v-if="trackList.length" class="detail__count">{{ t('{count} 首', { count: trackList.length }) }}</small>
            </h2>
            <button v-if="trackList.length" class="btn btn-primary btn-sm" type="button" @click="playAll">
              <Play :size="15" fill="currentColor" stroke-width="0" /> {{ t('播放全部') }}
            </button>
          </div>
          <ol v-if="trackList.length" class="tracks glass">
            <li v-for="(track, index) in item.children || []" :key="track.id">
              <button
                class="track"
                :class="{ active: player.current?.id === track.id }"
                type="button"
                @click="playTrack(index)"
              >
                <span class="track__no">
                  <span v-if="player.current?.id === track.id && player.playing" class="eq"><i></i><i></i><i></i></span>
                  <template v-else>{{ String(index + 1).padStart(2, '0') }}</template>
                </span>
                <span class="track__title">
                  <strong class="clamp-1">{{ track.title }}</strong>
                  <small class="clamp-1">{{ track.extra?.artist || item.extra?.artist || t('未知歌手') }}</small>
                </span>
                <Play v-if="player.current?.id === track.id" class="track__state" :size="15" fill="currentColor" stroke-width="0" />
                <span class="track__dur">{{ formatDuration(track.durationMs) }}</span>
              </button>
            </li>
          </ol>
          <p v-else class="detail__none">{{ t('这张专辑还没有曲目。') }}</p>
          <div v-if="trackList.length && hasMoreChildren" class="detail__load-more">
            <button class="btn btn-ghost btn-sm" type="button" :disabled="loadingMoreChildren" @click="loadMoreChildren">
              {{ loadingMoreChildren ? t('加载中…') : t('加载更多（已显示 {shown} / {total}）', { shown: trackList.length, total: item.childrenTotal || trackList.length }) }}
            </button>
          </div>
        </section>

        <!-- Photo album -->
        <section v-if="isPhotoAlbum" class="detail__section">
          <div class="section-head">
            <h2 class="section-title">
              <span class="accent-bar"></span>
              {{ t('照片') }}
              <small v-if="photoImages.length" class="detail__count">{{ t('{count} 张', { count: item.childrenTotal || photoImages.length }) }}</small>
            </h2>
          </div>
          <div v-if="photoImages.length" class="photo-grid">
            <button v-for="(photo, index) in photoImages" :key="index" class="photo-cell" type="button" @click="lightbox = index">
              <MediaImage :source="photo.poster || photo.src" size="md" :title="photo.title" kind="photo" :alt="photo.title || t('照片')" />
              <span class="photo-cell__shade"></span>
              <span class="photo-cell__title clamp-1">{{ photo.title }}</span>
            </button>
          </div>
          <p v-else class="detail__none">{{ t('这个相册还没有照片。') }}</p>
          <div v-if="photoImages.length && hasMoreChildren" class="detail__load-more">
            <button class="btn btn-ghost btn-sm" type="button" :disabled="loadingMoreChildren" @click="loadMoreChildren">
              {{ loadingMoreChildren ? t('加载中…') : t('加载更多（已显示 {shown} / {total}）', { shown: (item.children || []).length, total: item.childrenTotal || photoImages.length }) }}
            </button>
          </div>
        </section>

        <!-- Cast -->
        <section v-if="item.cast?.length" class="detail__section">
          <div class="section-head">
            <h2 class="section-title"><span class="accent-bar"></span>{{ t('演职员') }}</h2>
          </div>
          <div class="cast-row">
            <div v-for="member in item.cast.slice(0, 18)" :key="`${member.id}-${member.role}`" class="cast-card">
              <img
                v-if="member.avatar"
                class="cast-avatar cast-avatar--photo"
                :src="mediaUrl(member.avatar, 'sm')"
                :alt="member.name"
                loading="lazy"
              />
              <span v-else class="cast-avatar" :style="{ background: gradientFor(member.name) }">{{ member.name.slice(0, 1) }}</span>
              <strong class="clamp-1">{{ member.name }}</strong>
              <small class="clamp-1">{{ member.character || roleLabel(member.role) }}</small>
            </div>
          </div>
        </section>

        <!-- Similar -->
        <Row v-if="similar.length" :title="t('相似推荐')" :subtitle="t('根据类型、标签、年份与评分综合排序')">
          <PosterCard v-for="entry in similar" :key="entry.id" :item="entry" :library-kind="kind" />
        </Row>
      </div>

      <PhotoLightbox
        v-if="lightbox !== null && photoImages.length"
        :images="photoImages"
        :index="lightbox"
        @close="lightbox = null"
        @update:index="lightbox = $event"
      />

      <Teleport to="body">
        <transition name="fade">
          <div v-if="collectionsOpen" class="modal-mask" @mousedown.self="collectionsOpen = false">
            <div class="modal-card glass" role="dialog" aria-modal="true" :aria-label="t('加入片单')">
              <header class="modal-card__head">
                <h3><ListPlus :size="18" /> {{ t('加入片单') }}</h3>
                <button class="btn-icon modal-card__close" type="button" :aria-label="t('关闭')" @click="collectionsOpen = false">
                  <X :size="16" />
                </button>
              </header>
              <p class="modal-card__sub clamp-1">{{ item.title }}</p>

              <div v-if="collectionsLoading" class="modal-card__loading">
                <Loader2 :size="18" class="spin-modal" /> {{ t('正在加载片单…') }}
              </div>
              <ul v-else-if="collections.length" class="collection-options">
                <li v-for="collection in collections" :key="collection.id">
                  <button
                    class="collection-option"
                    :class="{ active: collection.contains }"
                    type="button"
                    :disabled="!!collectionBusy"
                    @click="toggleCollection(collection)"
                  >
                    <span class="collection-option__check">
                      <Check v-if="collection.contains" :size="14" :stroke-width="3" />
                    </span>
                    <span class="collection-option__text">
                      <strong class="clamp-1">{{ collection.name }}</strong>
                      <small>{{ t('{count} 部作品', { count: collection.itemCount }) }}</small>
                    </span>
                    <small class="collection-option__action">{{ collection.contains ? t('已加入') : t('点击加入') }}</small>
                  </button>
                </li>
              </ul>
              <p v-else class="modal-card__empty">{{ t('还没有片单，在下面新建一个吧。') }}</p>

              <form class="collection-create" @submit.prevent="createCollectionAndAdd">
                <input v-model="newCollectionName" type="text" maxlength="120" :placeholder="t('新建片单名称')" :aria-label="t('新建片单名称')" />
                <button class="btn btn-primary btn-sm" type="submit" :disabled="!newCollectionName.trim() || !!collectionBusy">
                  <Plus :size="15" /> {{ t('新建并加入') }}
                </button>
              </form>
            </div>
          </div>
        </transition>
        <transition name="fade">
          <div v-if="posterOpen && item" class="modal-mask" @mousedown.self="posterOpen = false">
            <div class="modal-card poster-modal glass" role="dialog" aria-modal="true" :aria-label="t('分享海报')">
              <header class="modal-card__head">
                <h3><Share2 :size="18" /> {{ t('分享海报') }}</h3>
                <button class="btn-icon modal-card__close" type="button" :aria-label="t('关闭')" @click="posterOpen = false">
                  <X :size="16" />
                </button>
              </header>
              <p class="modal-card__sub clamp-1">{{ item.title }} · 1080 × 1440</p>
              <div class="poster-templates" role="tablist" :aria-label="t('海报模板')">
                <button
                  v-for="tpl in posterTemplates"
                  :key="tpl.id"
                  type="button"
                  class="poster-template"
                  :class="{ active: posterTemplate === tpl.id }"
                  :title="tpl.description ? t(tpl.description) : undefined"
                  @click="posterTemplate = tpl.id"
                >
                  {{ t(tpl.label) }}
                </button>
              </div>
              <div class="poster-accents" :aria-label="t('强调色')">
                <button
                  type="button"
                  class="poster-accent"
                  :class="{ active: posterAccent === '' }"
                  :title="t('模板默认')"
                  @click="posterAccent = ''"
                >
                  A
                </button>
                <button
                  v-for="color in POSTER_ACCENTS"
                  :key="color"
                  type="button"
                  class="poster-accent"
                  :class="{ active: posterAccent === color }"
                  :style="{ background: color }"
                  :title="color"
                  :aria-label="t('强调色 {color}', { color })"
                  @click="posterAccent = color"
                ></button>
              </div>
              <div class="poster-preview">
                <img :src="posterUrl" :alt="t('{title} 分享海报', { title: item.title })" loading="eager" />
              </div>
              <div class="poster-actions">
                <a
                  class="btn btn-primary btn-sm"
                  :href="posterUrl"
                  :download="`solune-${item.title}-poster.jpg`"
                  :aria-busy="posterDownloadBusy ? 'true' : 'false'"
                  @click.prevent="downloadPoster"
                >
                  <Download :size="15" /> {{ posterDownloadBusy ? t('下载中…') : t('下载海报') }}
                </a>
                <button class="btn btn-ghost btn-sm" type="button" @click="posterOpen = false">{{ t('关闭') }}</button>
              </div>
            </div>
          </div>
        </transition>
      </Teleport>
    </template>
  </div>
</template>

<style scoped>
.detail {
  position: relative;
  min-height: 80vh;
  padding-bottom: 30px;
}
.detail__bg {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: min(78vh, 760px);
  overflow: hidden;
  z-index: 0;
  pointer-events: none;
}
.detail__bg :deep(img) {
  object-position: center 28%;
  filter: saturate(1.06);
}
.detail__bg-veil {
  position: absolute;
  inset: 0;
  background:
    linear-gradient(90deg, rgba(7, 8, 16, 0.86) 0%, rgba(7, 8, 16, 0.38) 46%, rgba(7, 8, 16, 0.52) 100%),
    linear-gradient(180deg, rgba(7, 8, 16, 0.5) 0%, rgba(7, 8, 16, 0.18) 30%, rgba(7, 8, 16, 0.78) 70%, var(--sol-bg) 100%);
}
.detail__inner {
  position: relative;
  z-index: 1;
  padding-top: 8px;
}
.detail__back {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 36px;
  padding: 0 14px 0 8px;
  border-radius: 999px;
  font-size: 13px;
  color: var(--sol-text);
  background: rgba(10, 12, 22, 0.45);
  border: 1px solid rgba(255, 255, 255, 0.12);
  backdrop-filter: blur(14px);
  transition:
    background 0.2s,
    transform 0.2s;
}
.detail__back:hover {
  background: rgba(30, 34, 56, 0.7);
  transform: translateX(-2px);
}

.detail__head {
  display: flex;
  gap: clamp(20px, 3vw, 46px);
  align-items: flex-end;
  padding: clamp(26px, 5vh, 64px) 0 clamp(26px, 4vw, 44px);
}
.detail__poster {
  flex: 0 0 auto;
  width: clamp(170px, 16vw, 248px);
  aspect-ratio: 2 / 3;
  border-radius: 22px;
  overflow: hidden;
  box-shadow:
    0 34px 80px -26px rgba(0, 0, 0, 0.92),
    0 0 0 1px rgba(255, 255, 255, 0.12);
  background: #0d1020;
}
.detail__info {
  flex: 1;
  min-width: 0;
  padding-bottom: 4px;
}
.detail__crumbs {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  color: var(--sol-text-3);
}
.pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 26px;
  padding: 0 11px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  color: #1a1206;
  background: var(--sol-gold-grad);
  box-shadow: 0 8px 20px -10px rgba(246, 182, 75, 0.8);
}
.crumb-link {
  color: var(--sol-text-2);
  transition: color 0.2s;
}
.crumb-link:hover {
  color: var(--sol-gold-soft);
}
.sep {
  opacity: 0.45;
}
.detail__title {
  margin-top: 12px;
  font-size: clamp(30px, 4vw, 58px);
  font-weight: 800;
  line-height: 1.1;
  letter-spacing: -0.005em;
  text-shadow: 0 12px 40px rgba(0, 0, 0, 0.5);
  overflow-wrap: anywhere;
}
.detail__orig {
  margin-top: 6px;
  font-family: var(--sol-font-display);
  font-size: clamp(12.5px, 1vw, 14.5px);
  letter-spacing: 0.06em;
  color: var(--sol-text-3);
}
.detail__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 14px;
  margin-top: 12px;
  font-size: 13.5px;
  color: var(--sol-text-2);
}
.detail__meta span:not(:last-child)::after {
  content: '';
}
.detail__badges {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 14px;
}
.rating-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 28px;
  padding: 0 10px;
  border-radius: 9px;
  color: var(--sol-gold-soft);
  background: rgba(246, 182, 75, 0.1);
  border: 1px solid rgba(246, 182, 75, 0.22);
}
.rating-pill small {
  font-size: 11px;
  color: var(--sol-text-2);
  font-weight: 500;
}
.rating-pill strong {
  font-size: 14px;
  font-weight: 800;
}
.tag--soft {
  color: var(--sol-text-3);
  background: transparent;
}
.detail__overview {
  margin-top: 16px;
  max-width: 760px;
  font-size: 14.5px;
  line-height: 1.9;
  color: var(--sol-text-2);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.detail__overview.is-open {
  display: block;
  -webkit-line-clamp: unset;
}
.detail__more {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-top: 6px;
  font-size: 13px;
  color: var(--sol-gold-soft);
}
.detail__more svg {
  transition: transform 0.25s;
}
.detail__more svg.rotated {
  transform: rotate(180deg);
}
.detail__actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  margin-top: 24px;
}
.detail__play {
  height: 48px;
  padding: 0 28px;
  font-size: 15px;
}
.detail__fav {
  width: 48px;
  height: 48px;
}
.detail__resume {
  margin-top: 12px;
  font-size: 12.5px;
  color: var(--sol-text-3);
}

.detail__section {
  margin-top: clamp(28px, 3.6vw, 46px);
}
.detail__count {
  margin-left: 4px;
  font-size: 12.5px;
  font-weight: 500;
  color: var(--sol-text-3);
}
.detail__none {
  font-size: 13.5px;
  color: var(--sol-text-3);
}
.detail__season-error {
  display: grid;
  justify-items: start;
  gap: 10px;
  padding: 12px 0;
  font-size: 13.5px;
  color: var(--sol-text-2);
}
.detail__ep-head {
  flex-wrap: wrap;
  align-items: center;
}

/* seasons */
.season-tabs {
  display: flex;
  gap: 8px;
  overflow-x: auto;
  max-width: 100%;
  padding-bottom: 2px;
  scrollbar-width: none;
}
.season-tabs::-webkit-scrollbar {
  display: none;
}
.season-tab {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 36px;
  padding: 0 15px;
  border-radius: 12px;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--sol-text-2);
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
  transition: all 0.2s;
}
.season-tab small {
  font-size: 11px;
  font-weight: 500;
  color: var(--sol-text-3);
}
.season-tab:hover {
  color: var(--sol-text);
  border-color: var(--sol-border-strong);
}
.season-tab.active {
  color: #1a1206;
  background: var(--sol-gold-grad);
  border-color: transparent;
  box-shadow: 0 10px 24px -12px rgba(246, 182, 75, 0.75);
}
.season-tab.active small {
  color: rgba(26, 18, 6, 0.7);
}

/* episodes */
.ep-list {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 14px;
}
.ep-skeleton {
  height: 112px;
  border-radius: 16px;
}
.ep-card {
  display: flex;
  gap: 14px;
  padding: 10px;
  border-radius: 16px;
  text-align: left;
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
  transition:
    background 0.25s,
    border-color 0.25s,
    transform 0.3s var(--sol-ease-out);
  align-items: center;
}
.ep-card:hover {
  background: var(--sol-surface-2);
  border-color: var(--sol-border-strong);
  transform: translateY(-2px);
}
.ep-card__thumb {
  position: relative;
  flex: 0 0 auto;
  width: 148px;
  aspect-ratio: 16 / 9;
  border-radius: 11px;
  overflow: hidden;
  background: #0e1120;
}
.ep-card__play {
  position: absolute;
  left: 50%;
  top: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  padding-left: 2px;
  border-radius: 50%;
  color: #1a1206;
  background: var(--sol-gold-grad);
  opacity: 0;
  transform: translate(-50%, -50%) scale(0.8);
  transition:
    opacity 0.25s,
    transform 0.3s var(--sol-ease-spring);
  box-shadow: 0 8px 20px -6px rgba(246, 182, 75, 0.7);
}
.ep-card:hover .ep-card__play {
  opacity: 1;
  transform: translate(-50%, -50%) scale(1);
}
.ep-card__done {
  position: absolute;
  right: 7px;
  top: 7px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  color: #06281c;
  background: var(--sol-success);
  box-shadow: 0 4px 12px -4px rgba(0, 0, 0, 0.6);
}
.ep-card__bar {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 3.5px;
  background: rgba(255, 255, 255, 0.22);
}
.ep-card__bar i {
  display: block;
  height: 100%;
  background: var(--sol-gold-grad);
}
.ep-card__body {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 2px;
}
.ep-card__no {
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--sol-gold);
}
.ep-card__body strong {
  font-size: 14.5px;
  font-weight: 600;
  line-height: 1.4;
}
.ep-card__desc {
  font-size: 12px;
  color: var(--sol-text-3);
  line-height: 1.55;
}
.ep-card__meta {
  font-size: 11.5px;
  color: var(--sol-text-3);
}

/* tracks */
.tracks {
  border-radius: 20px;
  padding: 8px;
  display: grid;
  gap: 2px;
}
.track {
  display: flex;
  align-items: center;
  gap: 14px;
  width: 100%;
  padding: 10px 14px;
  border-radius: 13px;
  text-align: left;
  transition: background 0.2s;
}
.track:hover {
  background: var(--sol-surface-2);
}
.track.active {
  background: rgba(246, 182, 75, 0.1);
}
.track__no {
  flex: 0 0 28px;
  text-align: center;
  font-size: 13px;
  color: var(--sol-text-3);
  font-variant-numeric: tabular-nums;
}
.track.active .track__no {
  color: var(--sol-gold);
}
.track__title {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 1px;
}
.track__title strong {
  font-size: 14.5px;
  font-weight: 600;
}
.track.active .track__title strong {
  color: var(--sol-gold-soft);
}
.track__title small {
  font-size: 12px;
  color: var(--sol-text-3);
}
.track__state {
  color: var(--sol-gold);
  flex-shrink: 0;
}
.track__dur {
  font-size: 12.5px;
  color: var(--sol-text-3);
  font-variant-numeric: tabular-nums;
}
.eq {
  display: inline-flex;
  align-items: flex-end;
  gap: 2px;
  height: 13px;
}
.eq i {
  width: 3px;
  height: 100%;
  border-radius: 2px;
  background: var(--sol-gold);
  transform-origin: bottom;
  animation: eq-bounce 0.9s ease-in-out infinite;
}
.eq i:nth-child(2) {
  animation-delay: 0.25s;
}
.eq i:nth-child(3) {
  animation-delay: 0.5s;
}
@keyframes eq-bounce {
  0%,
  100% {
    transform: scaleY(0.35);
  }
  50% {
    transform: scaleY(1);
  }
}

/* photos */
.photo-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 12px;
}
.photo-cell {
  position: relative;
  aspect-ratio: 4 / 3;
  border-radius: 14px;
  overflow: hidden;
  background: #0e1120;
  border: 1px solid rgba(255, 255, 255, 0.06);
  cursor: zoom-in;
}
.photo-cell :deep(img) {
  transition: transform 0.6s var(--sol-ease) !important;
}
.photo-cell:hover :deep(img) {
  transform: scale(1.06) !important;
}
.photo-cell__shade {
  position: absolute;
  inset: 0;
  background: linear-gradient(180deg, transparent 50%, rgba(5, 6, 12, 0.75) 100%);
  opacity: 0;
  transition: opacity 0.3s;
}
.photo-cell__title {
  position: absolute;
  left: 12px;
  right: 12px;
  bottom: 10px;
  font-size: 13px;
  font-weight: 600;
  color: #fff;
  opacity: 0;
  transform: translateY(6px);
  transition:
    opacity 0.3s,
    transform 0.3s;
}
.photo-cell:hover .photo-cell__shade,
.photo-cell:hover .photo-cell__title {
  opacity: 1;
  transform: translateY(0);
}

/* cast */
.cast-row {
  display: flex;
  gap: 22px;
  overflow-x: auto;
  padding: 4px 2px 10px;
  scrollbar-width: none;
}
.cast-row::-webkit-scrollbar {
  display: none;
}
.cast-card {
  flex: 0 0 auto;
  width: 92px;
  display: grid;
  justify-items: center;
  gap: 6px;
  text-align: center;
}
.cast-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 64px;
  height: 64px;
  border-radius: 50%;
  font-size: 22px;
  font-weight: 800;
  color: rgba(20, 14, 6, 0.85);
  box-shadow:
    inset 0 0 0 2px rgba(255, 255, 255, 0.25),
    0 12px 26px -12px rgba(0, 0, 0, 0.7);
}
.cast-avatar--photo {
  object-fit: cover;
  background: rgba(255, 255, 255, 0.08);
}
.detail__tagline {
  margin: 6px 0 0;
  font-size: 14px;
  color: var(--sol-gold-soft);
  letter-spacing: 0.01em;
}
.cast-card strong {
  max-width: 100%;
  font-size: 13px;
  font-weight: 600;
}
.cast-card small {
  max-width: 100%;
  font-size: 11.5px;
  color: var(--sol-text-3);
}

/* loading & error */
.detail__loading {
  padding-top: 20px;
}
.detail__skeleton-hero {
  height: clamp(240px, 40vh, 380px);
  border-radius: 26px;
}
.detail__skeleton-row {
  display: grid;
  gap: 12px;
  margin-top: 26px;
}
.detail__skeleton-line {
  height: 20px;
  border-radius: 8px;
}
.w40 {
  width: 40%;
}
.w55 {
  width: 55%;
}
.w70 {
  width: 72%;
}
.detail__error {
  margin-top: 40px;
  padding: 48px 24px;
  border-radius: 24px;
  text-align: center;
  display: grid;
  justify-items: center;
  gap: 8px;
}
.detail__error h2 {
  font-size: 20px;
}
.detail__error p {
  color: var(--sol-text-2);
  font-size: 13.5px;
  margin-bottom: 10px;
}
.detail__error-actions {
  display: flex;
  gap: 10px;
}

/* collections modal */
.modal-mask {
  position: fixed;
  inset: 0;
  z-index: 130;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 18px;
  background: rgba(4, 5, 11, 0.66);
  backdrop-filter: blur(8px);
}
.modal-card {
  width: min(440px, 100%);
  max-height: min(78vh, 620px);
  overflow-y: auto;
  padding: 22px;
  border-radius: 22px;
  background: linear-gradient(180deg, rgba(22, 26, 46, 0.96), rgba(11, 13, 24, 0.97));
  border: 1px solid rgba(255, 255, 255, 0.13);
  box-shadow: 0 40px 100px -30px rgba(0, 0, 0, 0.95);
  color: var(--sol-text);
}
.modal-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.modal-card__head h3 {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 17px;
  font-weight: 700;
}
.modal-card__head h3 svg {
  color: var(--sol-gold);
}
.modal-card__close {
  width: 34px;
  height: 34px;
}
.modal-card__sub {
  margin-top: 4px;
  font-size: 12.5px;
  color: var(--sol-text-3);
}
.modal-card__loading {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 24px 4px;
  font-size: 13px;
  color: var(--sol-text-2);
}
.spin-modal {
  animation: sol-spin 1s linear infinite;
}
.collection-options {
  display: grid;
  gap: 8px;
  margin-top: 16px;
}
.collection-option {
  display: flex;
  align-items: center;
  gap: 11px;
  width: 100%;
  padding: 10px 12px;
  border-radius: 13px;
  text-align: left;
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
  transition:
    border-color 0.2s,
    background 0.2s;
}
.collection-option:hover {
  border-color: var(--sol-border-strong);
  background: var(--sol-surface-2);
}
.collection-option.active {
  border-color: rgba(246, 182, 75, 0.5);
  background: rgba(246, 182, 75, 0.09);
}
.collection-option__check {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 7px;
  color: #1a1206;
  background: transparent;
  border: 1.5px solid var(--sol-border-strong);
  transition: all 0.2s;
}
.collection-option.active .collection-option__check {
  background: var(--sol-gold-grad);
  border-color: transparent;
}
.collection-option__text {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 1px;
}
.collection-option__text strong {
  font-size: 14px;
  font-weight: 600;
}
.collection-option__text small {
  font-size: 11.5px;
  color: var(--sol-text-3);
}
.collection-option__action {
  flex-shrink: 0;
  font-size: 11.5px;
  color: var(--sol-text-3);
}
.collection-option.active .collection-option__action {
  color: var(--sol-gold-soft);
}
.modal-card__empty {
  padding: 20px 4px 4px;
  font-size: 13px;
  color: var(--sol-text-3);
}
.collection-create {
  display: flex;
  gap: 8px;
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--sol-border);
}
.collection-create input {
  flex: 1;
  min-width: 0;
  height: 36px;
  padding: 0 12px;
  border-radius: 11px;
  font-size: 13.5px;
  color: var(--sol-text);
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
  outline: none;
}
.collection-create input:focus {
  border-color: rgba(246, 182, 75, 0.6);
}
.collection-create input::placeholder {
  color: var(--sol-text-3);
}

@media (max-width: 760px) {
  .detail__head {
    flex-direction: column;
    align-items: flex-start;
    gap: 18px;
    padding-top: 18px;
  }
  .detail__poster {
    width: 124px;
    border-radius: 16px;
  }
  .detail__title {
    font-size: clamp(26px, 7.4vw, 36px);
  }
  .detail__overview {
    font-size: 13.5px;
    line-height: 1.8;
  }
  .detail__play {
    height: 44px;
    padding: 0 22px;
  }
  .detail__fav {
    width: 44px;
    height: 44px;
  }
  .ep-list {
    grid-template-columns: 1fr;
  }
  .ep-card__thumb {
    width: 116px;
  }
  .photo-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
  }
  .photo-cell {
    border-radius: 11px;
  }
  .tracks {
    padding: 6px;
  }
  .track {
    padding: 10px 8px;
    gap: 8px;
  }
  .cast-avatar {
    width: 54px;
    height: 54px;
    font-size: 19px;
  }
}
.poster-modal {
  width: min(560px, 94vw);
}
.poster-preview {
  margin: 8px 0 14px;
  border-radius: 16px;
  overflow: hidden;
  background: rgba(255, 255, 255, 0.04);
  max-height: 52vh;
  display: flex;
  justify-content: center;
}
.poster-templates {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}
.poster-template {
  padding: 6px 11px;
  border-radius: 999px;
  border: 1px solid var(--sol-border);
  background: rgba(255, 255, 255, 0.04);
  color: var(--sol-text-2);
  font-size: 12px;
  cursor: pointer;
}
.poster-template.active {
  color: #1b1408;
  border-color: transparent;
  background: var(--sol-gold);
  font-weight: 700;
}
.poster-accents {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-top: 9px;
}
.poster-accent {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  border: 2px solid transparent;
  background: rgba(255, 255, 255, 0.1);
  color: var(--sol-text-2);
  font-size: 10px;
  font-weight: 700;
  cursor: pointer;
}
.poster-accent.active {
  border-color: #fff;
  box-shadow: 0 0 0 2px rgba(246, 182, 75, 0.35);
}
.poster-preview img {
  max-height: 58vh;
  max-width: 100%;
  object-fit: contain;
  display: block;
}
.poster-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
.detail__load-more {
  display: flex;
  justify-content: center;
  margin-top: 14px;
}
</style>
