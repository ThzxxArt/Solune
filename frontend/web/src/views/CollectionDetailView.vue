<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ChevronLeft, ListVideo, Play, Trash2, X } from 'lucide-vue-next'
import PosterCard from '@/components/PosterCard.vue'
import { api, errorMessage } from '@/lib/api'
import { topKind } from '@/lib/media'
import type { Collection } from '@/lib/types'
import { useUiStore } from '@/stores/ui'

const route = useRoute()
const router = useRouter()
const ui = useUiStore()

const collection = ref<Collection | null>(null)
const loading = ref(true)
const error = ref('')
const busy = ref('')

const playableFirst = computed(() => collection.value?.items.find((item) => item.kind !== 'photo' && item.kind !== 'photo.image'))

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res = await api(`/me/collections/${route.params.id}`)
    collection.value = res.collection
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    loading.value = false
  }
}

onMounted(load)

async function removeItem(itemId: string, title: string) {
  if (!collection.value) return
  busy.value = itemId
  try {
    const res = await api(`/me/collections/${collection.value.id}/items/${itemId}`, { method: 'DELETE' })
    collection.value = res.collection
    ui.toast(`已从片单移除「${title}」`, 'success', 1800)
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    busy.value = ''
  }
}

async function removeCollection() {
  const current = collection.value
  if (!current) return
  if (!window.confirm(`确定删除片单「${current.name}」吗？（不会删除作品本身）`)) return
  try {
    await api(`/me/collections/${current.id}`, { method: 'DELETE' })
    ui.toast('片单已删除', 'success')
    await router.push('/collections')
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  }
}

function playAll() {
  if (playableFirst.value) router.push(`/play/${playableFirst.value.id}`)
}
</script>

<template>
  <div class="container collection-detail">
    <button class="back-btn" type="button" @click="router.push('/collections')">
      <ChevronLeft :size="17" /> 我的片单
    </button>

    <div v-if="loading" class="detail-skeleton">
      <div class="skeleton" style="height: 110px; border-radius: 22px"></div>
      <div class="skeleton" style="height: 240px; border-radius: 22px"></div>
    </div>

    <div v-else-if="error || !collection" class="collection-empty glass">
      <h3>片单不存在</h3>
      <p>{{ error || '这个片单可能已被删除。' }}</p>
      <router-link to="/collections" class="btn btn-primary btn-sm">返回我的片单</router-link>
    </div>

    <template v-else>
      <header class="collection-hero glass">
        <span class="collection-hero__icon"><ListVideo :size="28" /></span>
        <div class="collection-hero__text">
          <p class="collection-hero__eyebrow">片单 · {{ collection.itemCount }} 部作品</p>
          <h1>{{ collection.name }}</h1>
          <p class="collection-hero__desc">{{ collection.description || '这个片单还没有描述。' }}</p>
        </div>
        <div class="collection-hero__actions">
          <button v-if="playableFirst" class="btn btn-primary" type="button" @click="playAll">
            <Play :size="17" fill="currentColor" stroke-width="0" /> 播放全部
          </button>
          <button class="btn btn-ghost" type="button" @click="removeCollection">
            <Trash2 :size="16" /> 删除片单
          </button>
        </div>
      </header>

      <div v-if="!collection.items.length" class="collection-empty glass">
        <span class="collection-empty__icon"><ListVideo :size="26" /></span>
        <h3>这个片单还是空的</h3>
        <p>去首页或搜索页找到喜欢的作品，在详情页点击「加入片单」就能把它放进来。</p>
        <router-link to="/" class="btn btn-primary btn-sm">去发现作品</router-link>
      </div>

      <div v-else class="collection-grid">
        <div v-for="entry in collection.items" :key="entry.id" class="collection-item">
          <PosterCard
            :item="entry"
            :library-kind="topKind(entry.kind)"
            :aspect="topKind(entry.kind) === 'music' ? 'square' : topKind(entry.kind) === 'short_video' ? 'tall' : 'poster'"
          />
          <button
            class="collection-item__remove"
            type="button"
            :title="`从片单移除 ${entry.title}`"
            :aria-label="`从片单移除 ${entry.title}`"
            :disabled="busy === entry.id"
            @click="removeItem(entry.id, entry.title)"
          >
            <X :size="13" :stroke-width="2.5" />
          </button>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.collection-detail {
  padding-top: 18px;
  padding-bottom: 40px;
}
.back-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 36px;
  padding: 0 14px 0 8px;
  border-radius: 999px;
  font-size: 13px;
  color: var(--sol-text-2);
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
  transition:
    color 0.2s,
    background 0.2s;
}
.back-btn:hover {
  color: var(--sol-text);
  background: var(--sol-surface-2);
}
.detail-skeleton {
  display: grid;
  gap: 18px;
  margin-top: 18px;
}
.collection-hero {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 18px;
  margin-top: 16px;
  padding: clamp(20px, 2.6vw, 30px);
  border-radius: 24px;
  background:
    radial-gradient(55% 130% at 0% 0%, rgba(246, 182, 75, 0.16), transparent 62%),
    radial-gradient(45% 120% at 100% 100%, rgba(139, 108, 255, 0.14), transparent 60%),
    var(--sol-surface);
}
.collection-hero__icon {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 66px;
  height: 66px;
  border-radius: 22px;
  color: #1a1206;
  background: var(--sol-gold-grad);
  box-shadow: var(--sol-glow-gold);
}
.collection-hero__text {
  flex: 1;
  min-width: 220px;
}
.collection-hero__eyebrow {
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.14em;
  color: var(--sol-gold);
  text-transform: uppercase;
}
.collection-hero h1 {
  margin-top: 6px;
  font-size: clamp(24px, 2.8vw, 36px);
  font-weight: 800;
  line-height: 1.2;
}
.collection-hero__desc {
  margin-top: 6px;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--sol-text-2);
}
.collection-hero__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}
.collection-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: 28px 18px;
  margin-top: 26px;
}
.collection-grid :deep(.pcard) {
  width: 100% !important;
}
.collection-item {
  position: relative;
}
.collection-item__remove {
  position: absolute;
  top: -8px;
  right: -8px;
  z-index: 3;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  color: #fff;
  background: rgba(10, 12, 22, 0.8);
  border: 1px solid rgba(255, 255, 255, 0.22);
  backdrop-filter: blur(8px);
  transition:
    background 0.2s,
    transform 0.2s;
}
.collection-item__remove:hover {
  background: var(--sol-danger);
  transform: scale(1.08);
}
.collection-empty {
  margin-top: 24px;
  padding: 52px 24px;
  border-radius: 24px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  text-align: center;
}
.collection-empty__icon {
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
.collection-empty h3 {
  font-size: 18px;
}
.collection-empty p {
  max-width: 440px;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--sol-text-2);
  margin-bottom: 10px;
}
@media (max-width: 640px) {
  .collection-grid {
    grid-template-columns: repeat(auto-fill, minmax(118px, 1fr));
    gap: 22px 12px;
  }
}
</style>
