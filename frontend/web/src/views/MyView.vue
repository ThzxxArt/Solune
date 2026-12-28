<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  Bell,
  BellRing,
  ChevronRight,
  Clock3,
  Heart,
  History,
  LogOut,
  ListVideo,
  Play,
  Settings2,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  UserPen,
} from 'lucide-vue-next'
import PosterCard from '@/components/PosterCard.vue'
import { api, errorMessage } from '@/lib/api'
import { t } from '@/lib/i18n'
import { ADMIN_PATH } from '@/lib/runtime'
import { formatDuration, formatDurationLong, gradientFor, itemSubtitle, mediaUrl, topKind } from '@/lib/media'
import type { Item, Paged, Progress, SubscriptionEntry } from '@/lib/types'
import { useAuthStore } from '@/stores/auth'
import { useLibraryStore } from '@/stores/library'
import { usePlayerStore } from '@/stores/player'
import { useUiStore } from '@/stores/ui'

interface HistoryEntry {
  item: Item
  progress: Progress
  series?: Item
}

const auth = useAuthStore()
const libraryStore = useLibraryStore()
const player = usePlayerStore()
const ui = useUiStore()
const router = useRouter()

const tab = ref<'history' | 'favorites' | 'subscriptions'>('history')
const history = ref<HistoryEntry[]>([])
const historyTotal = ref(0)
const historyPage = ref(1)
const historyLoadingMore = ref(false)
const favorites = ref<Item[]>([])
const favoritesTotal = ref(0)
const favoritesPage = ref(1)
const favoritesLoadingMore = ref(false)
const subscriptions = ref<SubscriptionEntry[]>([])
const subscriptionsTotal = ref(0)
const subscriptionsLoading = ref(false)
const subscriptionsError = ref('')
const subscriptionBusy = ref('')
const loading = ref(true)
const error = ref('')

// Bumped on every full reload so stale load-more / subscription responses from the previous
// dataset cannot append to or overwrite the refreshed lists.
let pageEpoch = 0
let subscriptionsSeq = 0

const historyHasMore = computed(() => history.value.length < historyTotal.value)
const favoritesHasMore = computed(() => favorites.value.length < favoritesTotal.value)

const editing = ref(false)
const nameDraft = ref('')
const saving = ref(false)

const initial = computed(() => (auth.user?.displayName || auth.user?.username || t('拾')).slice(0, 1))
const avatarBg = computed(() => gradientFor(auth.user?.username || 'solune'))

async function loadSubscriptions() {
  const seq = ++subscriptionsSeq
  subscriptionsLoading.value = true
  subscriptionsError.value = ''
  try {
    const s = await api<{ items: SubscriptionEntry[]; total: number }>('/me/subscriptions')
    if (seq !== subscriptionsSeq) return
    subscriptions.value = s.items || []
    subscriptionsTotal.value = s.total ?? subscriptions.value.length
  } catch (e) {
    if (seq === subscriptionsSeq) subscriptionsError.value = errorMessage(e)
  } finally {
    if (seq === subscriptionsSeq) subscriptionsLoading.value = false
  }
}

async function load() {
  const epoch = ++pageEpoch
  loading.value = true
  error.value = ''
  historyLoadingMore.value = false
  favoritesLoadingMore.value = false
  void loadSubscriptions()
  try {
    const [h, f] = await Promise.all([
      api<Paged<HistoryEntry>>('/me/history', { query: { page: 1, page_size: 50 } }),
      api<Paged<Item>>('/me/favorites', { query: { page: 1, page_size: 60 } }),
    ])
    if (epoch !== pageEpoch) return
    history.value = h.items
    historyTotal.value = h.total
    historyPage.value = 1
    favorites.value = f.items
    favoritesTotal.value = f.total
    favoritesPage.value = 1
  } catch (e) {
    if (epoch === pageEpoch) error.value = errorMessage(e)
  } finally {
    if (epoch === pageEpoch) loading.value = false
  }
}

onMounted(load)

async function loadMoreHistory() {
  if (historyLoadingMore.value || !historyHasMore.value) return
  const epoch = pageEpoch
  historyLoadingMore.value = true
  try {
    const next = historyPage.value + 1
    const res = await api<Paged<HistoryEntry>>('/me/history', { query: { page: next, page_size: 50 } })
    if (epoch !== pageEpoch) return
    const existing = new Set(history.value.map((entry) => entry.item.id))
    const incoming = (res.items || []).filter((entry) => !existing.has(entry.item.id))
    history.value = [...history.value, ...incoming]
    historyTotal.value = incoming.length ? (res.total ?? history.value.length) : history.value.length
    historyPage.value = next
  } catch (e) {
    if (epoch === pageEpoch) ui.toast(errorMessage(e), 'error')
  } finally {
    if (epoch === pageEpoch) historyLoadingMore.value = false
  }
}

async function loadMoreFavorites() {
  if (favoritesLoadingMore.value || !favoritesHasMore.value) return
  const epoch = pageEpoch
  favoritesLoadingMore.value = true
  try {
    const next = favoritesPage.value + 1
    const res = await api<Paged<Item>>('/me/favorites', { query: { page: next, page_size: 60 } })
    if (epoch !== pageEpoch) return
    const existing = new Set(favorites.value.map((item) => item.id))
    const incoming = (res.items || []).filter((item) => !existing.has(item.id))
    favorites.value = [...favorites.value, ...incoming]
    favoritesTotal.value = incoming.length ? (res.total ?? favorites.value.length) : favorites.value.length
    favoritesPage.value = next
  } catch (e) {
    if (epoch === pageEpoch) ui.toast(errorMessage(e), 'error')
  } finally {
    if (epoch === pageEpoch) favoritesLoadingMore.value = false
  }
}

function historyLink(entry: HistoryEntry): string {
  if (topKind(entry.item.kind) === 'music' || entry.item.kind.endsWith('.track')) {
    return `/item/${entry.series?.id || entry.item.seriesId || entry.item.id}`
  }
  return `/play/${entry.item.id}`
}

function historyPoster(entry: HistoryEntry): string | null {
  return entry.series?.poster || entry.item.poster || null
}

function historyTitle(entry: HistoryEntry): string {
  return entry.series?.title || entry.item.title
}

function historyLine(entry: HistoryEntry): string {
  const position = itemSubtitle(entry.item)
  if (position) return `${position} · ${entry.item.title}`
  return itemSubtitle(entry.item)
}

function percentOf(entry: HistoryEntry): number {
  return Math.round((entry.progress.percent || 0) * 100)
}

function startEdit() {
  nameDraft.value = auth.user?.displayName || ''
  editing.value = true
}

async function saveName() {
  if (saving.value) return
  const value = nameDraft.value.trim()
  if (!value) {
    ui.toast(t('昵称不能为空'), 'info')
    return
  }
  saving.value = true
  try {
    await auth.updateProfile({ displayName: value })
    editing.value = false
    ui.toast(t('昵称已更新'), 'success')
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    saving.value = false
  }
}

async function unsubscribe(seriesId: string) {
  if (subscriptionBusy.value) return
  subscriptionBusy.value = seriesId
  try {
    await api(`/me/subscriptions/${seriesId}`, { method: 'DELETE' })
    // Invalidate any subscription list request started before this removal so it cannot restore
    // the just-unsubscribed entry.
    subscriptionsSeq += 1
    subscriptionsLoading.value = false
    subscriptionsError.value = ''
    subscriptions.value = subscriptions.value.filter((entry) => entry.seriesId !== seriesId)
    subscriptionsTotal.value = Math.max(0, subscriptionsTotal.value - 1)
    ui.toast(t('已取消追更'), 'info', 1600)
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    subscriptionBusy.value = ''
  }
}

async function logout() {
  await auth.logout()
  libraryStore.reset()
  void player.close()
  await router.push('/login')
}
</script>

<template>
  <div class="container me">
    <section class="profile glass">
      <div class="profile__glow"></div>
      <span class="profile__avatar" :style="{ background: avatarBg }">{{ initial }}</span>
      <div class="profile__info">
        <template v-if="!editing">
          <div class="profile__name">
            <h1>{{ auth.user?.displayName || auth.user?.username }}</h1>
            <button class="profile__edit" type="button" :title="t('修改昵称')" :aria-label="t('修改昵称')" @click="startEdit">
              <UserPen :size="15" />
            </button>
          </div>
        </template>
        <form v-else class="profile__form" @submit.prevent="saveName">
          <input v-model="nameDraft" type="text" maxlength="64" :placeholder="t('新的昵称')" :aria-label="t('新的昵称')" autofocus />
          <button class="btn btn-primary btn-sm" type="submit" :disabled="saving">{{ t('保存') }}</button>
          <button class="btn btn-ghost btn-sm" type="button" @click="editing = false">{{ t('取消') }}</button>
        </form>
        <p class="profile__handle">
          @{{ auth.user?.username }}
          <span class="profile__role" :class="{ admin: auth.isAdmin }">
            <ShieldCheck v-if="auth.isAdmin" :size="12" />
            {{ auth.isAdmin ? t('管理员') : t('成员') }}
          </span>
        </p>
        <p class="profile__since">{{ t('加入拾光于 {date}', { date: (auth.user?.createdAt || '').slice(0, 10) || '—' }) }}</p>
      </div>
      <div class="profile__stats">
        <div><strong>{{ historyTotal }}</strong><span>{{ t('观看记录') }}</span></div>
        <div><strong>{{ favoritesTotal }}</strong><span>{{ t('收藏') }}</span></div>
      </div>
      <div class="profile__actions">
        <router-link class="btn btn-ghost btn-sm" to="/collections"><ListVideo :size="15" /> {{ t('我的片单') }}</router-link>
        <router-link class="btn btn-ghost btn-sm" to="/settings"><SlidersHorizontal :size="15" /> {{ t('设置') }}</router-link>
        <a v-if="auth.isAdmin" class="btn btn-ghost btn-sm" :href="ADMIN_PATH"><Settings2 :size="15" /> {{ t('管理后台') }}</a>
        <button class="btn btn-ghost btn-sm" type="button" @click="logout"><LogOut :size="15" /> {{ t('退出登录') }}</button>
      </div>
    </section>

    <div class="tabs">
      <button class="tab-btn" :class="{ active: tab === 'history' }" type="button" @click="tab = 'history'">
        <History :size="17" />
        {{ t('播放历史') }}
        <small>{{ historyTotal }}</small>
      </button>
      <button class="tab-btn" :class="{ active: tab === 'favorites' }" type="button" @click="tab = 'favorites'">
        <Heart :size="17" />
        {{ t('我的收藏') }}
        <small>{{ favoritesTotal }}</small>
      </button>
      <button class="tab-btn" :class="{ active: tab === 'subscriptions' }" type="button" @click="tab = 'subscriptions'">
        <Bell :size="17" />
        {{ t('我的追更') }}
        <small>{{ subscriptionsTotal }}</small>
      </button>
    </div>

    <div v-if="loading" class="me__loading">
      <div v-for="i in 4" :key="i" class="skeleton me__skeleton"></div>
    </div>

    <div v-else-if="error" class="me__empty glass">
      <h3>{{ t('加载失败') }}</h3>
      <p>{{ error }}</p>
      <button class="btn btn-primary btn-sm" type="button" @click="load">{{ t('重试') }}</button>
    </div>

    <!-- History -->
    <template v-else-if="tab === 'history'">
      <div v-if="!history.length" class="me__empty glass">
        <span class="me__empty-icon"><Clock3 :size="26" /></span>
        <h3>{{ t('还没有观看记录') }}</h3>
        <p>{{ t('去首页挑一部喜欢的作品，拾光会帮你记住看到哪里。') }}</p>
        <router-link to="/" class="btn btn-primary btn-sm"><Sparkles :size="15" /> {{ t('去首页看看') }}</router-link>
      </div>
      <div v-else class="history-list">
        <router-link v-for="entry in history" :key="entry.item.id" :to="historyLink(entry)" class="h-card glass">
          <div class="h-card__thumb">
            <img v-if="historyPoster(entry)" class="h-card__thumb-img" :src="mediaUrl(historyPoster(entry), 'sm')" :alt="historyTitle(entry)" />
            <span v-else class="h-card__thumb-inner" :style="{ background: gradientFor(historyTitle(entry)) }">{{ historyTitle(entry).slice(0, 2) }}</span>
            <span class="h-card__play"><Play :size="16" fill="currentColor" stroke-width="0" /></span>
            <span v-if="percentOf(entry) > 0" class="h-card__bar"><i :style="{ width: `${percentOf(entry)}%` }"></i></span>
          </div>
          <div class="h-card__body">
            <h3 class="clamp-1">{{ historyTitle(entry) }}</h3>
            <p class="clamp-1">{{ historyLine(entry) }}</p>
            <div class="h-card__meta">
              <span><Clock3 :size="13" /> {{ t('看到 {position} / {total}', { position: formatDuration(entry.progress.positionMs), total: formatDuration(entry.progress.durationMs) }) }}</span>
              <span v-if="entry.progress.finished" class="done">{{ t('已看完') }}</span>
              <span v-else>{{ t('剩余 {time}', { time: formatDurationLong(Math.max(0, entry.progress.durationMs - entry.progress.positionMs)) }) }}</span>
            </div>
          </div>
          <ChevronRight :size="18" class="h-card__arrow" />
        </router-link>
        <div v-if="historyHasMore" class="me-load-more">
          <button class="btn btn-ghost btn-sm" type="button" :disabled="historyLoadingMore" @click="loadMoreHistory">
            {{ historyLoadingMore ? t('加载中…') : t('加载更多（已显示 {shown} / {total}）', { shown: history.length, total: historyTotal }) }}
          </button>
        </div>
      </div>
    </template>

    <!-- Favorites -->
    <template v-else-if="tab === 'favorites'">
      <div v-if="!favorites.length" class="me__empty glass">
        <span class="me__empty-icon"><Heart :size="26" /></span>
        <h3>{{ t('收藏夹还是空的') }}</h3>
        <p>{{ t('在作品详情页点击心形按钮，把喜欢的电影、剧集与音乐收进来。') }}</p>
        <router-link to="/" class="btn btn-primary btn-sm"><Sparkles :size="15" /> {{ t('去发现作品') }}</router-link>
      </div>
      <div v-else>
        <div class="fav-grid">
          <PosterCard
            v-for="item in favorites"
            :key="item.id"
            :item="item"
            :library-kind="topKind(item.kind)"
            :aspect="topKind(item.kind) === 'music' ? 'square' : 'poster'"
          />
        </div>
        <div v-if="favoritesHasMore" class="me-load-more">
          <button class="btn btn-ghost btn-sm" type="button" :disabled="favoritesLoadingMore" @click="loadMoreFavorites">
            {{ favoritesLoadingMore ? t('加载中…') : t('加载更多（已显示 {shown} / {total}）', { shown: favorites.length, total: favoritesTotal }) }}
          </button>
        </div>
      </div>
    </template>

    <!-- Subscriptions (追更) -->
    <template v-else>
      <div v-if="subscriptionsLoading && !subscriptions.length" class="me__empty glass">
        <span class="me__empty-icon"><BellRing :size="26" /></span>
        <h3>{{ t('加载中…') }}</h3>
      </div>
      <div v-else-if="subscriptionsError" class="me__empty glass">
        <span class="me__empty-icon"><BellRing :size="26" /></span>
        <h3>{{ t('追更列表加载失败') }}</h3>
        <p>{{ subscriptionsError }}</p>
        <button class="btn btn-primary btn-sm" type="button" :disabled="subscriptionsLoading" @click="loadSubscriptions">
          {{ subscriptionsLoading ? t('加载中…') : t('重试') }}
        </button>
      </div>
      <div v-else-if="!subscriptions.length" class="me__empty glass">
        <span class="me__empty-icon"><BellRing :size="26" /></span>
        <h3>{{ t('还没有追更任何剧集') }}</h3>
        <p>{{ t('在剧集详情页点击铃铛按钮追更，新剧集入库时会通过通知渠道提醒你。') }}</p>
        <router-link to="/" class="btn btn-primary btn-sm"><Sparkles :size="15" /> {{ t('去发现剧集') }}</router-link>
      </div>
      <div v-else class="sub-list">
        <article v-for="entry in subscriptions" :key="entry.seriesId" class="sub-card glass">
          <router-link :to="`/item/${entry.seriesId}`" class="sub-card__main">
            <span class="sub-card__thumb" :style="{ background: gradientFor(entry.series.title) }">{{ entry.series.title.slice(0, 2) }}</span>
            <div class="sub-card__text">
              <strong class="clamp-1">{{ entry.series.title }}</strong>
              <small>{{ entry.series.year || t('年份未知') }} · {{ entry.series.genres?.slice(0, 3).join(' / ') || t('剧集') }}</small>
            </div>
          </router-link>
          <button class="btn btn-ghost btn-sm" type="button" :disabled="subscriptionBusy === entry.seriesId" @click="unsubscribe(entry.seriesId)">
            <Bell :size="14" /> {{ t('取消追更') }}
          </button>
        </article>
      </div>
    </template>
  </div>
</template>

<style scoped>
.me {
  padding-top: 22px;
  padding-bottom: 40px;
}
.profile {
  position: relative;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 20px;
  padding: clamp(20px, 2.6vw, 30px);
  border-radius: 26px;
  overflow: hidden;
  background: linear-gradient(120deg, rgba(246, 182, 75, 0.1), rgba(255, 255, 255, 0.035) 40%, rgba(91, 140, 255, 0.1));
}
.profile__glow {
  position: absolute;
  width: 260px;
  height: 260px;
  left: -80px;
  top: -120px;
  border-radius: 50%;
  background: var(--sol-gold);
  filter: blur(90px);
  opacity: 0.24;
  pointer-events: none;
}
.profile__avatar {
  position: relative;
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 76px;
  height: 76px;
  border-radius: 26px;
  font-size: 30px;
  font-weight: 800;
  color: #17110a;
  box-shadow:
    inset 0 0 0 1px rgba(255, 255, 255, 0.3),
    0 18px 40px -16px rgba(0, 0, 0, 0.65);
}
.profile__info {
  position: relative;
  flex: 1;
  min-width: 200px;
}
.profile__name {
  display: flex;
  align-items: center;
  gap: 10px;
}
.profile__name h1 {
  font-size: clamp(22px, 2.2vw, 28px);
  font-weight: 800;
  line-height: 1.2;
}
.profile__edit {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border-radius: 9px;
  color: var(--sol-text-3);
  transition:
    color 0.2s,
    background 0.2s;
}
.profile__edit:hover {
  color: var(--sol-gold);
  background: var(--sol-surface-2);
}
.profile__form {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.profile__form input {
  height: 36px;
  padding: 0 12px;
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.07);
  border: 1px solid var(--sol-border-strong);
  outline: none;
  min-width: 180px;
}
.profile__handle {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 6px;
  font-size: 13.5px;
  color: var(--sol-text-2);
}
.profile__role {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 22px;
  padding: 0 9px;
  border-radius: 999px;
  font-size: 11.5px;
  color: var(--sol-text-2);
  background: var(--sol-surface-2);
  border: 1px solid var(--sol-border);
}
.profile__role.admin {
  color: var(--sol-gold-soft);
  background: rgba(246, 182, 75, 0.12);
  border-color: rgba(246, 182, 75, 0.28);
}
.profile__since {
  margin-top: 4px;
  font-size: 12px;
  color: var(--sol-text-3);
}
.profile__stats {
  position: relative;
  display: flex;
  gap: 26px;
  padding-left: 26px;
  border-left: 1px solid var(--sol-border);
}
.profile__stats div {
  display: grid;
  gap: 1px;
}
.profile__stats strong {
  font-family: var(--sol-font-display);
  font-size: 26px;
  font-weight: 800;
  line-height: 1.1;
  color: var(--sol-gold-soft);
}
.profile__stats span {
  font-size: 12px;
  color: var(--sol-text-3);
}
.profile__actions {
  position: relative;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-left: auto;
}

.tabs {
  display: flex;
  gap: 8px;
  margin-top: 26px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--sol-border);
}
.tab-btn {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 40px;
  padding: 0 16px;
  border-radius: 12px;
  font-size: 14px;
  font-weight: 600;
  color: var(--sol-text-2);
  transition:
    background 0.2s,
    color 0.2s;
}
.tab-btn small {
  font-size: 11.5px;
  font-weight: 500;
  color: var(--sol-text-3);
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--sol-surface);
}
.tab-btn:hover {
  color: var(--sol-text);
  background: var(--sol-surface);
}
.tab-btn.active {
  color: var(--sol-gold-soft);
  background: rgba(246, 182, 75, 0.12);
}
.tab-btn.active small {
  color: var(--sol-gold-soft);
  background: rgba(246, 182, 75, 0.14);
}

.me__loading {
  display: grid;
  gap: 12px;
  margin-top: 22px;
}
.me__skeleton {
  height: 96px;
  border-radius: 18px;
}
.me__empty {
  margin-top: 26px;
  padding: 52px 24px;
  border-radius: 24px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  text-align: center;
}
.me__empty-icon {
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
.me__empty h3 {
  font-size: 18px;
}
.me__empty p {
  max-width: 420px;
  font-size: 13.5px;
  color: var(--sol-text-2);
  margin-bottom: 10px;
}

.history-list {
  display: grid;
  gap: 12px;
  margin-top: 22px;
}
.h-card {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 12px 16px 12px 12px;
  border-radius: 18px;
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
  transition:
    background 0.25s,
    border-color 0.25s,
    transform 0.3s var(--sol-ease-out);
}
.h-card:hover {
  background: var(--sol-surface-2);
  border-color: var(--sol-border-strong);
  transform: translateX(4px);
}
.h-card__thumb {
  position: relative;
  flex: 0 0 auto;
  width: 132px;
  aspect-ratio: 16 / 9;
  border-radius: 12px;
  overflow: hidden;
  background: #0e1120;
}
.h-card__thumb-inner {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 24px;
  font-weight: 800;
  letter-spacing: 0.06em;
  color: rgba(255, 255, 255, 0.92);
  text-shadow: 0 4px 18px rgba(0, 0, 0, 0.35);
}
.h-card__thumb-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.me-load-more {
  display: flex;
  justify-content: center;
  padding: 8px 0 4px;
}
.h-card__play {
  position: absolute;
  left: 50%;
  top: 50%;
  transform: translate(-50%, -50%);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border-radius: 50%;
  color: #1a1206;
  background: var(--sol-gold-grad);
  padding-left: 2px;
  box-shadow: 0 8px 20px -6px rgba(246, 182, 75, 0.7);
}
.h-card__bar {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 3.5px;
  background: rgba(255, 255, 255, 0.2);
}
.h-card__bar i {
  display: block;
  height: 100%;
  background: var(--sol-gold-grad);
}
.h-card__body {
  flex: 1;
  min-width: 0;
}
.h-card__body h3 {
  font-size: 16px;
  font-weight: 700;
}
.h-card__body p {
  margin-top: 2px;
  font-size: 13px;
  color: var(--sol-text-2);
}
.h-card__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  margin-top: 8px;
  font-size: 12px;
  color: var(--sol-text-3);
}
.h-card__meta span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.h-card__meta .done {
  color: var(--sol-success);
}
.h-card__arrow {
  flex-shrink: 0;
  color: var(--sol-text-3);
  transition: transform 0.25s;
}
.h-card:hover .h-card__arrow {
  transform: translateX(3px);
  color: var(--sol-gold);
}

.fav-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: 26px 18px;
  margin-top: 24px;
}
.fav-grid :deep(.pcard) {
  width: 100% !important;
}

@media (max-width: 720px) {
  .profile {
    gap: 14px;
  }
  .profile__avatar {
    width: 62px;
    height: 62px;
    border-radius: 20px;
    font-size: 24px;
  }
  .profile__stats {
    order: 4;
    width: 100%;
    padding-left: 0;
    padding-top: 14px;
    border-left: 0;
    border-top: 1px solid var(--sol-border);
  }
  .profile__actions {
    order: 5;
    margin-left: 0;
    width: 100%;
  }
  .h-card {
    gap: 12px;
    padding: 10px;
  }
  .h-card__thumb {
    width: 104px;
  }
  .h-card__body h3 {
    font-size: 14.5px;
  }
  .h-card__arrow {
    display: none;
  }
  .fav-grid {
    grid-template-columns: repeat(auto-fill, minmax(118px, 1fr));
    gap: 20px 12px;
  }
}
.sub-list {
  display: grid;
  gap: 10px;
}
.sub-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 12px 16px;
  border-radius: 16px;
}
.sub-card__main {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  color: inherit;
  text-decoration: none;
}
.sub-card__thumb {
  width: 46px;
  height: 60px;
  border-radius: 10px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-weight: 800;
  font-size: 13px;
  color: #fff;
  flex-shrink: 0;
}
.sub-card__text {
  display: grid;
  gap: 3px;
  min-width: 0;
}
.sub-card__text strong {
  font-size: 14px;
}
.sub-card__text small {
  font-size: 12px;
  color: var(--sol-text-3);
}
</style>
