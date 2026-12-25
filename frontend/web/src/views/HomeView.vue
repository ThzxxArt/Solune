<script setup lang="ts">
import { computed, onMounted, ref, type Component } from 'vue'
import {
  Clapperboard,
  Film,
  Image as ImageIcon,
  Mic,
  Music,
  PlaySquare,
  RefreshCw,
  ShieldCheck,
  Tv,
  Zap,
} from 'lucide-vue-next'
import ContinueCard from '@/components/ContinueCard.vue'
import HeroCarousel from '@/components/HeroCarousel.vue'
import PluginSlot from '@/components/PluginSlot.vue'
import PosterCard from '@/components/PosterCard.vue'
import Row from '@/components/Row.vue'
import { api, errorMessage } from '@/lib/api'
import { isEnglish, t } from '@/lib/i18n'
import { ADMIN_PATH, withBase } from '@/lib/runtime'
import type { HomeData, Item, KindInfo } from '@/lib/types'
import { useAuthStore } from '@/stores/auth'
import { useLibraryStore } from '@/stores/library'

const auth = useAuthStore()
const libraryStore = useLibraryStore()

const data = ref<HomeData | null>(null)
const loading = ref(true)
const error = ref('')

const welcomeKinds = computed(() => [
  t('电影'),
  t('电视剧'),
  t('综艺'),
  t('短剧'),
  t('短视频'),
  t('音乐'),
  t('图片'),
])

const KIND_ICONS: Record<string, Component> = {
  film: Film,
  tv: Tv,
  mic: Mic,
  zap: Zap,
  clapperboard: Clapperboard,
  music: Music,
  image: ImageIcon,
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    data.value = await api<HomeData>('/me/home')
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    loading.value = false
  }
}

onMounted(load)

function linkForKind(kind: KindInfo, libraryId: string): string {
  if (kind.kind === 'short_video') return '/shorts'
  if (kind.kind === 'music') return '/music'
  if (kind.kind === 'photo') return '/photos'
  return `/browse/${libraryId}`
}

const kindTiles = computed(() => {
  const seen = new Set<string>()
  const tiles: { kind: KindInfo; to: string; count: number; icon: Component }[] = []
  for (const library of data.value?.libraries || []) {
    const kind = library.kindInfo || libraryStore.kindInfoFor(library.kind)
    if (!kind || seen.has(kind.kind)) continue
    seen.add(kind.kind)
    tiles.push({
      kind,
      to: linkForKind(kind, library.id),
      count: library.itemCount,
      icon: KIND_ICONS[kind.icon] || Film,
    })
  }
  return tiles
})

const firstLibraryLink = computed(() => {
  const first = data.value?.libraries?.[0]
  if (!first) return undefined
  const kind = first.kindInfo
  return kind ? linkForKind(kind, first.id) : `/browse/${first.id}`
})

function libraryKindFor(item: Item): string {
  return item.libraryId ? libraryStore.libraries.find((lib) => lib.id === item.libraryId)?.kind || '' : ''
}
</script>

<template>
  <div class="container home">
    <!-- Loading skeleton -->
    <template v-if="loading">
      <div class="skeleton home__hero-skeleton"></div>
      <div class="home__row-skeleton">
        <div v-for="i in 6" :key="i" class="skeleton home__card-skeleton"></div>
      </div>
    </template>

    <div v-else-if="error" class="home__error glass">
      <h2>{{ t('暂时没能加载首页') }}</h2>
      <p>{{ error }}</p>
      <button class="btn btn-primary" type="button" @click="load"><RefreshCw :size="16" /> {{ t('重新加载') }}</button>
    </div>

    <template v-else-if="data">
      <!-- No libraries yet -->
      <section v-if="!data.libraries.length" class="welcome glass">
        <img :src="withBase('/branding/logo-mark.svg')" alt="Solune" class="welcome__mark" />
        <span class="welcome__badge">Solune · 拾光</span>
        <h1>{{ t('把') }}<span class="text-gradient">{{ t('光影与旋律') }}</span>{{ t('，收进一个家') }}</h1>
        <p>{{ t('你的媒体库还是空的。') }}{{ auth.isAdmin ? t('前往管理后台创建第一个媒体库，拾光会自动扫描、识别并刮削元数据。') : t('请联系管理员在管理后台创建媒体库。') }}</p>
        <div class="welcome__actions">
          <a v-if="auth.isAdmin" class="btn btn-primary" :href="ADMIN_PATH"><ShieldCheck :size="17" /> {{ t('前往管理后台') }}</a>
          <button class="btn btn-ghost" type="button" @click="load"><RefreshCw :size="16" /> {{ t('刷新') }}</button>
        </div>
        <div class="welcome__kinds">
          <span v-for="label in welcomeKinds" :key="label" class="chip">{{ label }}</span>
        </div>
      </section>

      <template v-else>
        <div class="fade-up">
          <HeroCarousel v-if="data.hero.length" :items="data.hero" />
        </div>

        <Row
          v-if="data.continueWatching.length"
          :title="t('继续观看')"
          :subtitle="t('上次的故事还没讲完 · {count} 部作品', { count: data.continueWatching.length })"
        >
          <ContinueCard
            v-for="entry in data.continueWatching"
            :key="entry.item.id"
            :entry="entry"
            :library-kind="entry.series ? libraryKindFor(entry.series) : libraryKindFor(entry.item)"
          />
        </Row>

        <section class="kinds-section" data-tour="kinds">
          <div class="section-head">
            <div>
              <h2 class="section-title"><span class="accent-bar"></span>{{ t('探索分类') }}</h2>
              <p class="section-sub">{{ t('七种媒体类型，全部由「媒体类型插件」声明') }}</p>
            </div>
          </div>
          <div class="kind-grid">
            <router-link
              v-for="(tile, index) in kindTiles"
              :key="tile.kind.kind"
              :to="tile.to"
              class="kind-tile"
              :style="{ '--accent': tile.kind.accent, '--delay': `${index * 45}ms` }"
            >
              <span class="kind-tile__icon"><component :is="tile.icon" :size="22" /></span>
              <span class="kind-tile__text">
                <strong>{{ isEnglish ? tile.kind.labelEn || tile.kind.label : tile.kind.label }}</strong>
                <small>{{ tile.kind.labelEn }} · {{ t('{count} 部', { count: tile.count }) }}</small>
              </span>
              <span class="kind-tile__glow"></span>
            </router-link>
          </div>
        </section>

        <Row
          v-if="data.recentlyAdded.length"
          :title="t('最近入库')"
          :subtitle="t('刚刚来到拾光的新作品')"
          :more-to="firstLibraryLink"
          :more-label="t('浏览媒体库')"
        >
          <PosterCard
            v-for="item in data.recentlyAdded"
            :key="item.id"
            :item="item"
            :library-kind="libraryKindFor(item)"
            :aspect="libraryKindFor(item) === 'music' ? 'square' : 'poster'"
          />
        </Row>

        <Row v-if="data.favorites.length" :title="t('我的收藏')" :subtitle="t('你珍藏的光影与旋律')" more-to="/me" :more-label="t('查看全部')">
          <PosterCard
            v-for="item in data.favorites"
            :key="item.id"
            :item="item"
            :library-kind="libraryKindFor(item)"
            :aspect="libraryKindFor(item) === 'music' ? 'square' : 'poster'"
          />
        </Row>

        <!-- UI plugin slot: components registered by remote ES modules -->
        <PluginSlot name="home.sections" />
      </template>
    </template>
  </div>
</template>

<style scoped>
.home {
  padding-bottom: 24px;
}
.home__hero-skeleton {
  height: clamp(440px, 60vh, 640px);
  border-radius: 28px;
  margin-top: 6px;
}
.home__row-skeleton {
  display: flex;
  gap: 18px;
  margin-top: 40px;
  overflow: hidden;
}
.home__card-skeleton {
  flex: 0 0 auto;
  width: 176px;
  aspect-ratio: 2 / 3;
  border-radius: 16px;
}
.home__error {
  margin-top: 40px;
  padding: 46px 28px;
  border-radius: 24px;
  text-align: center;
  display: grid;
  justify-items: center;
  gap: 10px;
}
.home__error h2 {
  font-size: 20px;
}
.home__error p {
  color: var(--sol-text-2);
  font-size: 13.5px;
  margin-bottom: 8px;
}

/* Welcome / empty */
.welcome {
  margin-top: 24px;
  padding: clamp(34px, 6vw, 80px) clamp(22px, 4vw, 60px);
  border-radius: 30px;
  text-align: center;
  display: flex;
  flex-direction: column;
  align-items: center;
  background:
    radial-gradient(60% 70% at 50% 0%, rgba(246, 182, 75, 0.14), transparent 65%),
    linear-gradient(180deg, rgba(22, 26, 46, 0.7), rgba(11, 13, 24, 0.75));
  position: relative;
  overflow: hidden;
}
.welcome__mark {
  width: 86px;
  height: 86px;
  border-radius: 26px;
  box-shadow: 0 24px 60px -18px rgba(246, 182, 75, 0.65);
  margin-bottom: 18px;
}
.welcome__badge {
  font-family: var(--sol-font-display);
  font-size: 12px;
  letter-spacing: 0.28em;
  color: var(--sol-gold);
  text-transform: uppercase;
}
.welcome h1 {
  margin-top: 12px;
  font-size: clamp(28px, 4vw, 48px);
  font-weight: 800;
  line-height: 1.2;
}
.welcome p {
  margin-top: 16px;
  max-width: 560px;
  color: var(--sol-text-2);
  font-size: 14.5px;
  line-height: 1.85;
}
.welcome__actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 12px;
  margin-top: 26px;
}
.welcome__kinds {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 34px;
}

/* Kinds wall */
.kinds-section {
  margin-top: clamp(30px, 3.6vw, 48px);
}
.kind-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(196px, 1fr));
  gap: 12px;
}
.kind-tile {
  position: relative;
  display: flex;
  align-items: center;
  gap: 13px;
  padding: 16px 16px;
  border-radius: 18px;
  overflow: hidden;
  background: linear-gradient(135deg, color-mix(in srgb, var(--accent) 20%, transparent), rgba(255, 255, 255, 0.028) 62%);
  border: 1px solid rgba(255, 255, 255, 0.08);
  transition:
    transform 0.35s var(--sol-ease-out),
    border-color 0.3s,
    box-shadow 0.35s var(--sol-ease);
  animation: sol-fade-up 0.5s var(--sol-ease-out) both;
  animation-delay: var(--delay, 0ms);
}
.kind-tile:hover {
  transform: translateY(-4px);
  border-color: color-mix(in srgb, var(--accent) 55%, transparent);
  box-shadow: 0 20px 44px -22px color-mix(in srgb, var(--accent) 70%, transparent);
}
.kind-tile__icon {
  position: relative;
  z-index: 1;
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  border-radius: 13px;
  color: var(--accent);
  background: rgba(8, 10, 18, 0.42);
  border: 1px solid rgba(255, 255, 255, 0.1);
  box-shadow: inset 0 0 18px color-mix(in srgb, var(--accent) 25%, transparent);
}
.kind-tile__text {
  position: relative;
  z-index: 1;
  display: grid;
  gap: 1px;
  min-width: 0;
}
.kind-tile__text strong {
  font-size: 15.5px;
  font-weight: 700;
  letter-spacing: 0.01em;
}
.kind-tile__text small {
  font-size: 11.5px;
  letter-spacing: 0.02em;
  color: var(--sol-text-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.kind-tile__glow {
  position: absolute;
  right: -30px;
  top: -40px;
  width: 120px;
  height: 120px;
  border-radius: 50%;
  background: var(--accent);
  filter: blur(46px);
  opacity: 0.22;
  transition: opacity 0.35s;
}
.kind-tile:hover .kind-tile__glow {
  opacity: 0.42;
}

@media (max-width: 640px) {
  .home__hero-skeleton {
    height: 64vh;
    border-radius: 22px;
  }
  .kind-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }
  .kind-tile {
    padding: 13px 12px;
    gap: 10px;
    border-radius: 16px;
  }
  .kind-tile__icon {
    width: 36px;
    height: 36px;
    border-radius: 11px;
  }
  .kind-tile__text strong {
    font-size: 14px;
  }
  .kind-tile__text small {
    font-size: 10.5px;
  }
}
</style>
