<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch, type Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { NButton, NPopconfirm, NTooltip } from 'naive-ui'
import {
  ExternalLink,
  Film,
  HardDrive,
  LayoutDashboard,
  Library,
  ListChecks,
  ListTodo,
  LogOut,
  Puzzle,
  Settings2,
  Sparkles,
  Store,
  Users,
} from 'lucide-vue-next'
import { api } from '@/lib/api'
import { locale, setLocale, t } from '@/lib/i18n'
import { withBase } from '@/lib/runtime'
import { useAuthStore } from '@/stores/auth'
import logoMark from '@/assets/logo-mark.svg'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const reviewCount = ref(0)
const activeJobs = ref(0)
const collapsed = ref(false)

const NAV = computed<{ to: string; label: string; icon: Component; name: string; badge?: 'review' | 'jobs' }[]>(() => [
  { to: '/', label: t('总览'), icon: LayoutDashboard, name: 'dashboard' },
  { to: '/libraries', label: t('媒体库'), icon: Library, name: 'libraries' },
  { to: '/storages', label: t('存储'), icon: HardDrive, name: 'storages' },
  { to: '/items', label: t('内容'), icon: Film, name: 'items' },
  { to: '/review', label: t('待确认'), icon: ListChecks, name: 'review', badge: 'review' },
  { to: '/users', label: t('用户'), icon: Users, name: 'users' },
  { to: '/plugins', label: t('插件中心'), icon: Puzzle, name: 'plugins' },
  { to: '/market', label: t('插件市场'), icon: Store, name: 'market' },
  { to: '/jobs', label: t('任务中心'), icon: ListTodo, name: 'jobs', badge: 'jobs' },
  { to: '/system', label: t('系统'), icon: Settings2, name: 'system' },
])

const title = computed(() => t(String(route.meta.title || '管理后台')))
const subtitle = computed(() => t(String(route.meta.subtitle || '')))
const initial = computed(() => (auth.user?.displayName || auth.user?.username || 'A').slice(0, 1))

let badgeSeq = 0
let badgeActive = 0

async function refreshBadges(silent = false) {
  if (typeof document !== 'undefined' && document.hidden) return
  if (silent && badgeActive > 0) return
  badgeActive += 1
  const seq = ++badgeSeq
  try {
    const data = await api('/admin/overview')
    if (seq !== badgeSeq) return
    reviewCount.value = data.stats?.reviewPending || 0
    activeJobs.value =
      typeof data.stats?.activeJobs === 'number'
        ? data.stats.activeJobs
        : (data.jobs || []).filter((job: any) => ['pending', 'running'].includes(job.status)).length
  } catch {
    /* ignore */
  } finally {
    badgeActive = Math.max(0, badgeActive - 1)
  }
}

let badgeTimer: number | undefined

function handleUnauthorized() {
  auth.clearSession()
  void router.replace('/login')
}

onMounted(() => {
  void refreshBadges()
  window.addEventListener('solune:admin-unauthorized', handleUnauthorized)
  badgeTimer = window.setInterval(() => void refreshBadges(true), 15000)
})
onBeforeUnmount(() => {
  badgeSeq += 1
  if (badgeTimer) window.clearInterval(badgeTimer)
  badgeTimer = undefined
  window.removeEventListener('solune:admin-unauthorized', handleUnauthorized)
})
watch(
  () => route.name,
  () => void refreshBadges(),
)

async function logout() {
  await auth.logout()
  await router.push('/login')
}

const savingLocale = ref(false)

async function switchLocale() {
  if (savingLocale.value) return
  const previous = locale.value
  const next = previous === 'en' ? 'zh-CN' : 'en'
  savingLocale.value = true
  setLocale(next)
  try {
    await auth.updateProfile({ preferences: { language: next } })
  } catch {
    setLocale(previous)
  } finally {
    savingLocale.value = false
  }
}

function badgeFor(kind?: string): number {
  if (kind === 'review') return reviewCount.value
  if (kind === 'jobs') return activeJobs.value
  return 0
}
</script>

<template>
  <div class="admin-shell" :class="{ collapsed }">
    <aside class="admin-side">
      <div class="admin-brand">
        <img :src="logoMark" alt="Solune" />
        <div class="admin-brand__text">
          <strong>Solune</strong>
          <span>{{ t('拾光 · 管理后台') }}</span>
        </div>
      </div>

      <nav class="admin-nav">
        <router-link
          v-for="item in NAV"
          :key="item.name"
          :to="item.to"
          class="admin-nav__item"
          :class="{ active: route.name === item.name }"
          :aria-label="badgeFor(item.badge) ? `${item.label} (${badgeFor(item.badge)})` : item.label"
          :aria-current="route.name === item.name ? 'page' : undefined"
          :title="item.label"
        >
          <component :is="item.icon" :size="18" />
          <span>{{ item.label }}</span>
          <small v-if="badgeFor(item.badge)" class="admin-nav__badge" :class="item.badge">{{ badgeFor(item.badge) }}</small>
        </router-link>
      </nav>

      <div class="admin-side__foot">
        <a :href="withBase('/')" target="_blank" rel="noopener noreferrer" class="admin-side__link"><ExternalLink :size="15" /> {{ t('打开用户侧') }}</a>
        <div class="admin-user">
          <span class="admin-avatar">{{ initial }}</span>
          <div class="admin-user__meta">
            <strong>{{ auth.user?.displayName || auth.user?.username }}</strong>
            <small>{{ t('管理员 · @{username}', { username: auth.user?.username || '' }) }}</small>
          </div>
          <n-popconfirm @positive-click="logout">
            <template #trigger>
              <n-tooltip>
                <template #trigger>
                  <button class="admin-logout" type="button" :aria-label="t('退出登录')"><LogOut :size="16" /></button>
                </template>
                {{ t('退出登录') }}
              </n-tooltip>
            </template>
            {{ t('确定要退出管理后台吗？') }}
          </n-popconfirm>
        </div>
      </div>
    </aside>

    <div class="admin-main">
      <header class="admin-top">
        <div class="admin-top__title">
          <Sparkles :size="15" />
          <h2>{{ title }}</h2>
          <span class="admin-top__sub">{{ subtitle }}</span>
        </div>
        <div class="admin-top__actions">
          <a :href="withBase('/')" class="admin-top__link">{{ t('用户侧') }} <ExternalLink :size="13" /></a>
          <n-button size="small" secondary @click="refreshBadges()">{{ t('刷新状态') }}</n-button>
          <n-button size="small" secondary :disabled="savingLocale" :loading="savingLocale" @click="switchLocale">{{ locale === 'en' ? '中文' : 'EN' }}</n-button>
        </div>
      </header>
      <main class="admin-content">
        <router-view v-slot="{ Component }">
          <transition name="fade" mode="out-in">
            <component :is="Component" />
          </transition>
        </router-view>
      </main>
    </div>
  </div>
</template>

<style scoped>
.admin-shell {
  display: flex;
  min-height: 100dvh;
}
.admin-side {
  position: fixed;
  left: 0;
  top: 0;
  bottom: 0;
  z-index: 20;
  width: 228px;
  display: flex;
  flex-direction: column;
  padding: 20px 12px 14px;
  background: linear-gradient(180deg, rgba(15, 18, 34, 0.94), rgba(8, 10, 19, 0.94));
  border-right: 1px solid var(--sol-border);
  backdrop-filter: blur(22px);
}
.admin-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 2px 8px 20px;
}
.admin-brand img {
  width: 36px;
  height: 36px;
  border-radius: 11px;
  box-shadow: 0 8px 20px -8px rgba(246, 182, 75, 0.6);
}
.admin-brand strong {
  display: block;
  font-family: var(--sol-font-display);
  font-size: 18px;
  font-weight: 800;
  line-height: 1.15;
  background: linear-gradient(135deg, #fff 10%, #ffe7b8 62%, #f6b64b 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.admin-brand span {
  font-size: 10.5px;
  letter-spacing: 0.08em;
  color: var(--sol-text-3);
}
.admin-nav {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 3px;
  overflow-y: auto;
}
.admin-nav__item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 11px;
  height: 42px;
  padding: 0 12px;
  border-radius: 12px;
  font-size: 14px;
  color: var(--sol-text-2);
  transition:
    background 0.2s,
    color 0.2s;
}
.admin-nav__item span {
  flex: 1;
}
.admin-nav__item:hover {
  color: var(--sol-text);
  background: rgba(255, 255, 255, 0.05);
}
.admin-nav__item.active {
  color: #fff;
  background: linear-gradient(90deg, rgba(246, 182, 75, 0.2), rgba(246, 182, 75, 0.04) 70%, transparent);
}
.admin-nav__item.active::before {
  content: '';
  position: absolute;
  left: 0;
  top: 10px;
  bottom: 10px;
  width: 3px;
  border-radius: 3px;
  background: var(--sol-gold-grad);
  box-shadow: 0 0 12px rgba(246, 182, 75, 0.8);
}
.admin-nav__item.active svg {
  color: var(--sol-gold);
}
.admin-nav__badge {
  min-width: 20px;
  height: 20px;
  padding: 0 6px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #1a1206;
  background: var(--sol-gold-grad);
}
.admin-nav__badge.jobs {
  color: #fff;
  background: linear-gradient(135deg, #5b8cff, #8b6cff);
}
.admin-side__foot {
  padding-top: 12px;
  border-top: 1px solid var(--sol-border);
}
.admin-side__link {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border-radius: 10px;
  font-size: 13px;
  color: var(--sol-text-2);
  transition: background 0.2s;
}
.admin-side__link:hover {
  background: rgba(255, 255, 255, 0.05);
  color: var(--sol-gold-soft);
}
.admin-user {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 10px 8px 0;
}
.admin-avatar {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 50%;
  font-weight: 800;
  font-size: 14px;
  color: #1a1206;
  background: linear-gradient(135deg, #ffd27a, #f6b64b 50%, #5b8cff);
}
.admin-user__meta {
  flex: 1;
  min-width: 0;
  display: grid;
  line-height: 1.35;
}
.admin-user__meta strong {
  font-size: 13px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.admin-user__meta small {
  font-size: 11px;
  color: var(--sol-text-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.admin-logout {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border: 0;
  border-radius: 10px;
  color: var(--sol-text-3);
  background: transparent;
  cursor: pointer;
  transition: all 0.2s;
}
.admin-logout:hover {
  color: var(--sol-danger);
  background: rgba(242, 109, 109, 0.12);
}

.admin-main {
  flex: 1;
  min-width: 0;
  margin-left: 228px;
}
.admin-top {
  position: sticky;
  top: 0;
  z-index: 15;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  height: 66px;
  padding: 0 28px;
  background: rgba(7, 8, 16, 0.72);
  border-bottom: 1px solid var(--sol-border);
  backdrop-filter: blur(18px);
}
.admin-top__title {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
}
.admin-top__title svg {
  color: var(--sol-gold);
  flex-shrink: 0;
}
.admin-top__title h2 {
  font-size: 17px;
  font-weight: 700;
  white-space: nowrap;
}
.admin-top__sub {
  font-size: 12.5px;
  color: var(--sol-text-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.admin-top__actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
}
.admin-top__link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12.5px;
  color: var(--sol-text-2);
}
.admin-top__link:hover {
  color: var(--sol-gold-soft);
}
.admin-content {
  padding: 22px 28px 40px;
  max-width: 1480px;
  min-width: 0;
  overflow-x: clip;
}
@media (max-width: 900px) {
  .admin-side {
    width: 64px;
    padding: 16px 8px 12px;
  }
  .admin-brand div,
  .admin-brand__text,
  .admin-nav__item span,
  .admin-nav__badge,
  .admin-side__link,
  .admin-user__meta {
    display: none;
  }
  .admin-nav__item {
    justify-content: center;
    padding: 0;
  }
  .admin-user {
    justify-content: center;
  }
  .admin-main {
    margin-left: 64px;
  }
  .admin-top {
    padding: 0 16px;
  }
  .admin-top__sub {
    display: none;
  }
  .admin-content {
    padding: 16px 14px 30px;
  }
}
</style>
