<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, ListVideo, Sparkles } from 'lucide-vue-next'
import PosterCard from '@/components/PosterCard.vue'
import { api, errorMessage } from '@/lib/api'
import { t } from '@/lib/i18n'
import { topKind } from '@/lib/media'
import { withBase } from '@/lib/runtime'
import type { Collection } from '@/lib/types'

const route = useRoute()
const router = useRouter()
const collection = ref<Collection | null>(null)
const loading = ref(true)
const error = ref('')

let requestSeq = 0

async function load() {
  const seq = ++requestSeq
  loading.value = true
  error.value = ''
  try {
    const token = String(route.params.token || '')
    const res = await api<{ collection: Collection }>(`/shared/collections/${encodeURIComponent(token)}`, {
      auth: false,
    })
    if (seq !== requestSeq) return
    collection.value = res.collection
  } catch (e) {
    if (seq !== requestSeq) return
    collection.value = null
    error.value = errorMessage(e)
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}

watch(
  () => route.params.token,
  () => void load(),
  { immediate: true },
)
</script>

<template>
  <div class="shared-page">
    <div class="shared-bg" aria-hidden="true"></div>
    <header class="shared-top">
      <router-link to="/" class="shared-brand">
        <img :src="withBase('/branding/logo-mark.svg')" alt="Solune" />
        <span>{{ t('Solune · 拾光') }}</span>
      </router-link>
      <router-link to="/" class="btn btn-ghost btn-sm"><ArrowLeft :size="15" /> {{ t('前往首页') }}</router-link>
    </header>

    <main class="container shared-main">
      <div v-if="loading" class="shared-state glass">
        <span class="spinner"></span>
        <p>{{ t('正在加载分享的片单…') }}</p>
      </div>
      <div v-else-if="error || !collection" class="shared-state glass">
        <ListVideo :size="30" />
        <h2>{{ t('这个分享链接不可用') }}</h2>
        <p>{{ error || t('片单不存在或分享已被关闭。') }}</p>
        <router-link to="/" class="btn btn-primary btn-sm"><Sparkles :size="15" /> {{ t('去拾光看看') }}</router-link>
      </div>
      <template v-else>
        <section class="shared-hero glass">
          <span class="shared-hero__icon"><ListVideo :size="28" /></span>
          <div class="shared-hero__text">
            <p class="shared-hero__eyebrow">{{ t('公开分享的片单 · {count} 部作品', { count: collection.itemCount }) }}</p>
            <h1>{{ collection.name }}</h1>
            <p class="shared-hero__desc">{{ collection.description || t('这个片单还没有描述。') }}</p>
            <p v-if="collection.owner" class="shared-hero__owner">
              {{ t('由') }} <strong>{{ collection.owner.displayName || collection.owner.username }}</strong> {{ t('整理') }}
            </p>
          </div>
        </section>

        <div v-if="!collection.items.length" class="shared-state glass">
          <ListVideo :size="28" />
          <h2>{{ t('这个片单暂时是空的') }}</h2>
          <p>{{ t('等片单主人添加作品后再来看看吧。') }}</p>
        </div>
        <div v-else class="shared-grid">
          <PosterCard
            v-for="item in collection.items"
            :key="item.id"
            :item="item"
            :library-kind="topKind(item.kind)"
            :aspect="topKind(item.kind) === 'music' ? 'square' : topKind(item.kind) === 'short_video' ? 'tall' : 'poster'"
          />
        </div>
      </template>
    </main>
  </div>
</template>

<style scoped>
.shared-page {
  position: relative;
  min-height: 100dvh;
  padding-bottom: 40px;
}
.shared-bg {
  position: fixed;
  inset: 0;
  z-index: -1;
  background:
    radial-gradient(60% 45% at 15% 0%, rgba(246, 182, 75, 0.18), transparent 70%),
    radial-gradient(50% 45% at 90% 10%, rgba(139, 108, 255, 0.22), transparent 70%),
    #070810;
}
.shared-top {
  max-width: 1180px;
  margin: 0 auto;
  padding: 18px 22px;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.shared-brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  color: #fff;
  text-decoration: none;
  font-weight: 800;
}
.shared-brand img {
  width: 34px;
  height: 34px;
}
.shared-main {
  padding-top: 18px;
}
.shared-hero {
  display: flex;
  gap: 18px;
  align-items: center;
  padding: 26px;
  border-radius: 24px;
}
.shared-hero__icon {
  width: 64px;
  height: 64px;
  border-radius: 20px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  background: linear-gradient(140deg, #f6b64b, #8b6cff);
  flex-shrink: 0;
}
.shared-hero__eyebrow {
  font-size: 12px;
  letter-spacing: 0.12em;
  color: var(--sol-gold, #f6b64b);
}
.shared-hero__text h1 {
  font-size: clamp(24px, 3.4vw, 38px);
  margin: 6px 0;
}
.shared-hero__desc {
  color: var(--sol-text-2);
  line-height: 1.7;
  font-size: 14px;
}
.shared-hero__owner {
  margin-top: 8px;
  font-size: 12.5px;
  color: var(--sol-text-3);
}
.shared-grid {
  margin-top: 24px;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
  gap: 24px 18px;
}
.shared-state {
  margin-top: 24px;
  padding: 46px 24px;
  border-radius: 22px;
  text-align: center;
  display: grid;
  justify-items: center;
  gap: 10px;
}
.shared-state h2 {
  font-size: 20px;
}
.shared-state p {
  color: var(--sol-text-2);
  font-size: 13.5px;
}
</style>
