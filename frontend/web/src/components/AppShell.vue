<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, type Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Clapperboard,
  Film,
  House,
  Image as ImageIcon,
  LayoutGrid,
  ListVideo,
  LogOut,
  Mic,
  Music,
  PlaySquare,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Tv,
  User as UserIcon,
  Zap,
} from 'lucide-vue-next'
import MusicBar from './MusicBar.vue'
import OnboardingTour from './OnboardingTour.vue'
import SearchPalette from './SearchPalette.vue'
import { gradientFor } from '@/lib/media'
import { isEnglish, t } from '@/lib/i18n'
import { ADMIN_PATH, withBase } from '@/lib/runtime'
import type { KindInfo } from '@/lib/types'
import { useAuthStore } from '@/stores/auth'
import { useLibraryStore } from '@/stores/library'
import { usePlayerStore } from '@/stores/player'
import { useUiStore } from '@/stores/ui'

const auth = useAuthStore()
const libraryStore = useLibraryStore()
const ui = useUiStore()
const player = usePlayerStore()
const route = useRoute()
const router = useRouter()

const KIND_ICONS: Record<string, Component> = {
  film: Film,
  tv: Tv,
  mic: Mic,
  zap: Zap,
  clapperboard: Clapperboard,
  music: Music,
  image: ImageIcon,
  library: LayoutGrid,
}

function linkFor(kind: KindInfo, libraryId: string): string {
  if (kind.kind === 'short_video') return '/shorts'
  if (kind.kind === 'music') return '/music'
  if (kind.kind === 'photo') return '/photos'
  return `/browse/${libraryId}`
}

const mediaNav = computed(() =>
  libraryStore.navItems
    .filter((item) => !!item.library)
    .map(({ kind, library }) => ({
      kind,
      library: library!,
      to: linkFor(kind, library!.id),
      icon: KIND_ICONS[kind.icon] || Film,
    })),
)

const cinemaTarget = computed(() => mediaNav.value.find((item) => ['movie', 'series'].includes(item.kind.kind))?.to || '/')

const currentBrowseLibrary = computed(() => libraryStore.libraries.find((lib) => lib.id === route.params.libraryId))
const isCinema = computed(() => {
  if (route.name === 'browse') return ['movie', 'series'].includes(currentBrowseLibrary.value?.kind || '')
  return ['detail', 'search'].includes(String(route.name))
})

const tabs = computed(() => [
  { to: '/', label: t('首页'), icon: House, active: route.name === 'home' },
  { to: cinemaTarget.value, label: t('影视'), icon: Clapperboard, active: isCinema.value },
  { to: '/shorts', label: t('短视频'), icon: PlaySquare, active: route.name === 'shorts' },
  { to: '/music', label: t('音乐'), icon: Music, active: route.name === 'music' },
  { to: '/me', label: t('我的'), icon: UserIcon, active: route.name === 'me' },
])

const greeting = computed(() => {
  const hour = new Date().getHours()
  if (hour < 6) return t('夜深了')
  if (hour < 11) return t('早上好')
  if (hour < 13) return t('中午好')
  if (hour < 18) return t('下午好')
  return t('晚上好')
})
const userName = computed(() => auth.user?.displayName || auth.user?.username || '')
const greetingLine = computed(() => t('{greeting}，{name}', { greeting: greeting.value, name: userName.value }))
const initial = computed(() => (auth.user?.displayName || auth.user?.username || '拾').slice(0, 1))
const avatarBg = computed(() => gradientFor(auth.user?.username || 'solune'))

function isActive(to: string): boolean {
  if (to === '/') return route.name === 'home'
  if (to.startsWith('/browse/')) return route.name === 'browse' && route.params.libraryId === to.split('/').pop()
  return route.path === to || route.path.startsWith(`${to}/`)
}

const libraryFailed = ref(false)
let booting = false

async function boot() {
  if (booting) return
  booting = true
  libraryFailed.value = false
  try {
    await Promise.all([libraryStore.load(), libraryStore.loadPlugins()])
  } catch (error) {
    libraryFailed.value = true
    ui.toast(error instanceof Error ? error.message : t('加载媒体库失败'), 'error')
  } finally {
    booting = false
  }
}

function retryWhenOnline() {
  if (libraryFailed.value && !booting) void boot()
}

onMounted(() => {
  void boot()
  window.addEventListener('online', retryWhenOnline)
})
onBeforeUnmount(() => window.removeEventListener('online', retryWhenOnline))

async function logout() {
  await auth.logout()
  libraryStore.reset()
  void player.close()
  await router.push('/login')
}
</script>

<template>
  <div class="shell" :class="{ 'has-player': !!player.current }">
    <aside class="sidebar">
      <router-link to="/" class="brand">
        <img :src="withBase('/branding/logo-mark.svg')" alt="Solune" class="brand__mark" />
        <span class="brand__name">Solune</span>
        <span class="brand__cn">拾光</span>
      </router-link>

      <nav class="side-nav" :aria-label="t('主导航')" data-tour="nav">
        <p class="side-label">{{ t('发现') }}</p>
        <router-link to="/" class="side-link" :class="{ active: route.name === 'home' }">
          <House :size="18" />
          <span>{{ t('首页') }}</span>
        </router-link>
        <button class="side-link" type="button" :class="{ active: ui.paletteOpen }" @click="ui.openPalette()">
          <Search :size="18" />
          <span>{{ t('搜索') }}</span>
          <kbd>⌘K</kbd>
        </button>

        <p class="side-label">{{ t('媒体库') }}</p>
        <template v-if="mediaNav.length">
          <router-link v-for="item in mediaNav" :key="item.kind.kind" :to="item.to" class="side-link" :class="{ active: isActive(item.to) }">
            <component :is="item.icon" :size="18" />
            <span>{{ isEnglish ? item.kind.labelEn || item.kind.label : item.kind.label }}</span>
            <small v-if="item.library.itemCount" class="side-count">{{ item.library.itemCount }}</small>
          </router-link>
        </template>
        <p v-else class="side-empty">
          <template v-if="libraryFailed">
            {{ t('加载媒体库失败') }}<br />
            <button class="side-retry" type="button" @click="boot">{{ t('重试') }}</button>
          </template>
          <template v-else>
            {{ t('还没有媒体库。') }}<br />
            <a v-if="auth.isAdmin" :href="ADMIN_PATH">{{ t('去管理后台创建 →') }}</a>
            <span v-else>{{ t('请联系管理员创建媒体库。') }}</span>
          </template>
        </p>

        <p class="side-label">{{ t('我的') }}</p>
        <router-link to="/me" class="side-link" :class="{ active: route.name === 'me' }">
          <UserIcon :size="18" />
          <span>{{ t('播放记录与收藏') }}</span>
        </router-link>
        <router-link to="/collections" class="side-link" :class="{ active: route.name === 'collections' || route.name === 'collection' }">
          <ListVideo :size="18" />
          <span>{{ t('我的片单') }}</span>
        </router-link>
        <router-link to="/settings" class="side-link" :class="{ active: route.name === 'settings' }" data-tour="settings">
          <SlidersHorizontal :size="18" />
          <span>{{ t('设置') }}</span>
        </router-link>
        <a v-if="auth.isAdmin" :href="ADMIN_PATH" class="side-link">
          <ShieldCheck :size="18" />
          <span>{{ t('管理后台') }}</span>
        </a>
      </nav>

      <div class="side-user">
        <router-link to="/me" class="side-user__chip">
          <span class="avatar" :style="{ background: avatarBg }">{{ initial }}</span>
          <span class="side-user__meta">
            <strong class="clamp-1">{{ auth.user?.displayName || auth.user?.username }}</strong>
            <small class="clamp-1">{{ auth.isAdmin ? t('管理员') : t('成员') }} · @{{ auth.user?.username }}</small>
          </span>
        </router-link>
        <button class="side-logout" type="button" :title="t('退出登录')" :aria-label="t('退出登录')" @click="logout">
          <LogOut :size="17" />
        </button>
      </div>
    </aside>

    <div class="main">
      <header class="topbar">
        <div class="topbar__inner">
          <router-link to="/" class="topbar__brand">
            <img :src="withBase('/branding/logo-mark.svg')" alt="" />
            <span>拾光</span>
          </router-link>
          <div class="topbar__greet">
            <Sparkles :size="15" />
            <span>{{ greetingLine }}</span>
          </div>
          <div class="topbar__actions">
            <button class="search-trigger" type="button" :aria-label="t('搜索')" data-tour="search" @click="ui.openPalette()">
              <Search :size="16" />
              <span class="search-trigger__text">{{ t('搜索电影、剧集、音乐…') }}</span>
              <kbd>⌘K</kbd>
            </button>
            <router-link to="/me" class="topbar__avatar avatar" :style="{ background: avatarBg }" :aria-label="t('我的')">
              {{ initial }}
            </router-link>
          </div>
        </div>
      </header>
      <main class="content">
        <slot />
      </main>
    </div>

    <nav class="tabbar" :aria-label="t('底部导航')" data-tour="tabbar">
      <router-link v-for="tab in tabs" :key="tab.label" :to="tab.to" class="tab" :class="{ active: tab.active }">
        <component :is="tab.icon" :size="21" :stroke-width="tab.active ? 2.2 : 1.8" />
        <span>{{ tab.label }}</span>
      </router-link>
    </nav>

    <MusicBar />
    <SearchPalette />
    <OnboardingTour />
  </div>
</template>

<style scoped>
.shell {
  min-height: 100dvh;
}

/* ---- Sidebar ------------------------------------------------------------- */
.sidebar {
  position: fixed;
  left: 0;
  top: 0;
  bottom: 0;
  z-index: 50;
  display: flex;
  flex-direction: column;
  width: var(--sol-sidebar-w);
  padding: calc(22px + env(safe-area-inset-top)) 14px calc(16px + env(safe-area-inset-bottom))
    max(14px, env(safe-area-inset-left));
  background: linear-gradient(180deg, rgba(14, 17, 32, 0.94), rgba(8, 10, 19, 0.92));
  border-right: 1px solid var(--sol-border);
  backdrop-filter: blur(24px);
  -webkit-backdrop-filter: blur(24px);
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 4px 10px 22px;
}
.brand__mark {
  width: 36px;
  height: 36px;
  border-radius: 11px;
  box-shadow: 0 8px 22px -8px rgba(246, 182, 75, 0.6);
}
.brand__name {
  font-family: var(--sol-font-display);
  font-size: 21px;
  font-weight: 800;
  letter-spacing: 0.01em;
  background: linear-gradient(135deg, #ffffff 10%, #ffe7b8 62%, #f6b64b 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.brand__cn {
  margin-left: 1px;
  padding-top: 3px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.16em;
  color: var(--sol-gold);
}

.side-nav {
  flex: 1;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 0 2px;
}
.side-label {
  margin: 18px 10px 7px;
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.18em;
  color: var(--sol-text-3);
}
.side-label:first-child {
  margin-top: 2px;
}
.side-link {
  position: relative;
  display: flex;
  align-items: center;
  gap: 11px;
  width: 100%;
  height: 42px;
  padding: 0 12px;
  border-radius: 12px;
  font-size: 14px;
  color: var(--sol-text-2);
  text-align: left;
  transition:
    background 0.2s,
    color 0.2s;
}
.side-link:hover {
  color: var(--sol-text);
  background: var(--sol-surface);
}
.side-link svg {
  flex-shrink: 0;
  opacity: 0.82;
}
.side-link span {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.side-link kbd {
  font-family: var(--sol-font-mono);
  font-size: 10px;
  padding: 2px 6px;
  border-radius: 6px;
  color: var(--sol-text-3);
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
}
.side-link.active {
  color: #fff;
  background: linear-gradient(90deg, rgba(246, 182, 75, 0.18), rgba(246, 182, 75, 0.04) 62%, transparent);
}
.side-link.active::before {
  content: '';
  position: absolute;
  left: 0;
  top: 10px;
  bottom: 10px;
  width: 3px;
  border-radius: 3px;
  background: var(--sol-gold-grad);
  box-shadow: 0 0 12px rgba(246, 182, 75, 0.85);
}
.side-link.active svg {
  color: var(--sol-gold);
  opacity: 1;
}
.side-count {
  flex: 0 0 auto;
  font-size: 11.5px;
  color: var(--sol-text-3);
  font-weight: 500;
}
.side-empty {
  margin: 4px 10px;
  font-size: 12.5px;
  line-height: 1.75;
  color: var(--sol-text-3);
}
.side-empty a {
  color: var(--sol-gold);
}

.side-user {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--sol-border);
}
.side-user__chip {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 8px;
  border-radius: 12px;
  transition: background 0.2s;
}
.side-user__chip:hover {
  background: var(--sol-surface);
}
.avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  width: 34px;
  height: 34px;
  border-radius: 50%;
  font-size: 14px;
  font-weight: 800;
  color: #17110a;
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.28);
}
.side-user__meta {
  display: grid;
  min-width: 0;
}
.side-user__meta strong {
  font-size: 13px;
  font-weight: 600;
}
.side-user__meta small {
  font-size: 11px;
  color: var(--sol-text-3);
}
.side-logout {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 10px;
  color: var(--sol-text-3);
  transition:
    color 0.2s,
    background 0.2s;
}
.side-logout:hover {
  color: var(--sol-danger);
  background: rgba(242, 109, 109, 0.1);
}

/* ---- Main & topbar -------------------------------------------------------- */
.main {
  display: flex;
  flex-direction: column;
  min-height: 100dvh;
  margin-left: var(--sol-sidebar-w);
}
.topbar {
  position: sticky;
  top: 0;
  z-index: 40;
  padding-top: env(safe-area-inset-top);
  background: linear-gradient(180deg, rgba(7, 8, 16, 0.92) 0%, rgba(7, 8, 16, 0.62) 68%, rgba(7, 8, 16, 0) 100%);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
}
.topbar__inner {
  display: flex;
  align-items: center;
  gap: 16px;
  height: var(--sol-topbar-h);
  width: 100%;
  max-width: var(--sol-page-max);
  margin-inline: auto;
  padding-inline: clamp(16px, 3vw, 44px);
}
.topbar__brand {
  display: none;
  align-items: center;
  gap: 8px;
  font-family: var(--sol-font-display);
  font-size: 19px;
  font-weight: 800;
}
.topbar__brand img {
  width: 30px;
  height: 30px;
  border-radius: 9px;
}
.topbar__greet {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  font-weight: 500;
  color: var(--sol-text-2);
}
.topbar__greet svg {
  color: var(--sol-gold);
}
.topbar__actions {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-left: auto;
}
.search-trigger {
  display: flex;
  align-items: center;
  gap: 9px;
  height: 38px;
  min-width: 280px;
  padding: 0 9px 0 14px;
  border-radius: var(--sol-radius-pill);
  font-size: 13px;
  color: var(--sol-text-3);
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
  transition:
    background 0.2s,
    border-color 0.2s,
    color 0.2s;
}
.search-trigger:hover {
  color: var(--sol-text-2);
  background: var(--sol-surface-2);
  border-color: var(--sol-border-strong);
}
.search-trigger svg {
  color: var(--sol-text-2);
  flex-shrink: 0;
}
.search-trigger__text {
  flex: 1;
  text-align: left;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.search-trigger kbd {
  font-family: var(--sol-font-mono);
  font-size: 10.5px;
  padding: 2px 7px;
  border-radius: 7px;
  color: var(--sol-text-3);
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid var(--sol-border);
}
.topbar__avatar {
  width: 36px;
  height: 36px;
  transition: transform 0.2s var(--sol-ease-spring);
}
.topbar__avatar:hover {
  transform: scale(1.06);
}

.content {
  flex: 1;
  padding-top: 6px;
  padding-bottom: 56px;
}
@media (min-width: 1024px) {
  .has-player .content {
    padding-bottom: 122px;
  }
}

/* ---- Mobile tab bar ------------------------------------------------------- */
.tabbar {
  display: none;
}

@media (max-width: 1023px) {
  .sidebar {
    display: none;
  }
  .main {
    margin-left: 0;
  }
  .topbar__brand {
    display: flex;
  }
  .topbar__greet {
    display: none;
  }
  .search-trigger {
    min-width: 0;
    width: 38px;
    height: 38px;
    padding: 0;
    justify-content: center;
  }
  .search-trigger__text,
  .search-trigger kbd {
    display: none;
  }
  .tabbar {
    position: fixed;
    left: 0;
    right: 0;
    bottom: 0;
    z-index: 55;
    display: flex;
    align-items: stretch;
    justify-content: space-around;
    height: calc(var(--sol-tabbar-h) + env(safe-area-inset-bottom));
    padding-bottom: env(safe-area-inset-bottom);
    background: rgba(9, 11, 21, 0.94);
    border-top: 1px solid var(--sol-border);
    backdrop-filter: blur(26px) saturate(140%);
    -webkit-backdrop-filter: blur(26px) saturate(140%);
  }
  .tab {
    position: relative;
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 3px;
    font-size: 11px;
    color: var(--sol-text-3);
    transition: color 0.2s;
  }
  .tab.active {
    color: var(--sol-gold-soft);
  }
  .tab.active::before {
    content: '';
    position: absolute;
    top: 0;
    width: 22px;
    height: 2.5px;
    border-radius: 0 0 3px 3px;
    background: var(--sol-gold-grad);
    box-shadow: 0 0 12px rgba(246, 182, 75, 0.8);
  }
  .content {
    padding-top: 0;
    padding-bottom: calc(var(--sol-tabbar-h) + 26px + env(safe-area-inset-bottom));
  }
  .has-player .content {
    padding-bottom: calc(var(--sol-tabbar-h) + 108px + env(safe-area-inset-bottom));
  }
}
</style>
