<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Check, ChevronLeft, Copy, Download, Link2, ListVideo, Play, Share2, SquarePen, Trash2, UserPlus, X } from 'lucide-vue-next'
import PosterCard from '@/components/PosterCard.vue'
import { api, errorMessage } from '@/lib/api'
import { copyText } from '@/lib/clipboard'
import { t } from '@/lib/i18n'
import { saveBlob } from '@/lib/native'
import { withBase } from '@/lib/runtime'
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
const shareBusy = ref(false)
const exportBusy = ref(false)
const deleteBusy = ref(false)
const collabName = ref('')
const collabBusy = ref(false)
const copyState = ref(false)
const editingMeta = ref(false)
const metaName = ref('')
const metaDescription = ref('')
const metaSaving = ref(false)

const isOwner = computed(() => (collection.value?.role || 'owner') === 'owner')
const shareLink = computed(() =>
  collection.value?.sharePath && typeof window !== 'undefined'
    ? `${window.location.origin}${withBase(collection.value.sharePath)}`
    : '',
)
const playableFirst = computed(() => collection.value?.items.find((item) => item.kind !== 'photo' && item.kind !== 'photo.image'))

let loadSeq = 0

async function load() {
  const seq = ++loadSeq
  loading.value = true
  error.value = ''
  busy.value = ''
  collabBusy.value = false
  editingMeta.value = false
  collabName.value = ''
  copyState.value = false
  try {
    const id = String(route.params.id || '')
    if (!id) return
    const res = await api(`/me/collections/${id}`)
    if (seq !== loadSeq) return
    collection.value = res.collection
  } catch (e) {
    if (seq !== loadSeq) return
    error.value = errorMessage(e)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

watch(
  () => route.params.id,
  (id) => {
    if (id) void load()
  },
  { immediate: true },
)

function mergeCollection(incoming: Collection) {
  collection.value = { ...(collection.value || {}), ...incoming, role: collection.value?.role || incoming.role }
}

function applyCollection(sourceId: string, incoming: Collection): boolean {
  if (!collection.value || collection.value.id !== sourceId) return false
  mergeCollection(incoming)
  return true
}

async function removeItem(itemId: string, title: string) {
  const current = collection.value
  if (!current || busy.value) return
  const sourceId = current.id
  busy.value = itemId
  try {
    const res = await api(`/me/collections/${sourceId}/items/${itemId}`, { method: 'DELETE' })
    if (!applyCollection(sourceId, res.collection)) return
    ui.toast(t('已从片单移除「{title}」', { title }), 'success', 1800)
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    if (busy.value === itemId && collection.value?.id === sourceId) busy.value = ''
  }
}

async function removeCollection() {
  const current = collection.value
  if (!current || deleteBusy.value) return
  const sourceId = current.id
  if (!window.confirm(t('确定删除片单「{name}」吗？（不会删除作品本身）', { name: current.name }))) return
  deleteBusy.value = true
  try {
    await api(`/me/collections/${sourceId}`, { method: 'DELETE' })
    ui.toast(t('片单已删除'), 'success')
    if (collection.value?.id === sourceId) await router.push('/collections')
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    deleteBusy.value = false
  }
}

function startEditMeta() {
  const current = collection.value
  if (!current) return
  metaName.value = current.name
  metaDescription.value = current.description || ''
  editingMeta.value = true
}

async function saveMeta() {
  const current = collection.value
  if (!current || metaSaving.value) return
  const sourceId = current.id
  const name = metaName.value.trim()
  if (!name) {
    ui.toast(t('片单名称不能为空'), 'info')
    return
  }
  metaSaving.value = true
  try {
    const res = await api(`/me/collections/${sourceId}`, {
      method: 'PATCH',
      body: { name, description: metaDescription.value.trim() },
    })
    if (!applyCollection(sourceId, res.collection)) return
    editingMeta.value = false
    ui.toast(t('片单信息已更新'), 'success')
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    metaSaving.value = false
  }
}

function playAll() {
  const first = playableFirst.value
  if (!first || !collection.value) return
  router.push(`/play/${first.id}?collection=${collection.value.id}`)
}

async function toggleShare() {
  const current = collection.value
  if (!current || shareBusy.value || !isOwner.value) return
  const sourceId = current.id
  const wasShared = current.shared
  shareBusy.value = true
  try {
    const res = wasShared
      ? await api(`/me/collections/${sourceId}/share`, { method: 'DELETE' })
      : await api(`/me/collections/${sourceId}/share`, { method: 'POST' })
    if (!applyCollection(sourceId, res.collection)) return
    ui.toast(t(wasShared ? '已关闭分享链接' : '分享链接已开启，复制发给朋友吧'), 'success', 2200)
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    shareBusy.value = false
  }
}

async function regenerateShare() {
  const current = collection.value
  if (!current || shareBusy.value || !isOwner.value) return
  const sourceId = current.id
  if (!window.confirm(t('重新生成分享链接后，旧链接会立即失效，确定继续吗？'))) return
  shareBusy.value = true
  try {
    const res = await api(`/me/collections/${sourceId}/share`, { method: 'POST' })
    if (!applyCollection(sourceId, res.collection)) return
    ui.toast(t('已重新生成分享链接，旧链接已失效'), 'success', 2200)
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    shareBusy.value = false
  }
}

async function copyShareLink() {
  if (!shareLink.value) return
  if (await copyText(shareLink.value)) {
    copyState.value = true
    window.setTimeout(() => (copyState.value = false), 1800)
    ui.toast(t('分享链接已复制'), 'success', 1600)
  } else {
    ui.toast(t('复制失败，请手动复制链接'), 'error')
  }
}

async function addCollaborator() {
  const current = collection.value
  const username = collabName.value.trim()
  if (!current || !username || collabBusy.value) return
  const sourceId = current.id
  collabBusy.value = true
  try {
    const res = await api(`/me/collections/${sourceId}/collaborators`, {
      method: 'POST',
      body: { username },
    })
    if (!applyCollection(sourceId, res.collection)) return
    collabName.value = ''
    ui.toast(t('已邀请 @{username} 协作', { username }), 'success', 2000)
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    collabBusy.value = false
  }
}

async function removeCollaborator(userId: string) {
  const current = collection.value
  if (!current || collabBusy.value) return
  const sourceId = current.id
  collabBusy.value = true
  try {
    const res = await api(`/me/collections/${sourceId}/collaborators/${userId}`, { method: 'DELETE' })
    if (!applyCollection(sourceId, res.collection)) return
    ui.toast(t('已移除协作者'), 'info', 1600)
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    collabBusy.value = false
  }
}

async function exportCollection() {
  const current = collection.value
  if (!current || exportBusy.value) return
  exportBusy.value = true
  try {
    const data = await api(`/me/collections/${current.id}/export`)
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
    const result = await saveBlob(`${current.name}.solune.json`, 'application/json', blob)
    if (result === 'cancelled') {
      ui.toast(t('已取消保存'), 'info', 2000)
    } else {
      ui.toast(result === 'native' ? t('已打开保存窗口') : t('片单已导出为 JSON'), 'success', 2000)
    }
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    exportBusy.value = false
  }
}
</script>

<template>
  <div class="container collection-detail">
    <button class="back-btn" type="button" @click="router.push('/collections')">
      <ChevronLeft :size="17" /> {{ t('我的片单') }}
    </button>

    <div v-if="loading" class="detail-skeleton">
      <div class="skeleton" style="height: 110px; border-radius: 22px"></div>
      <div class="skeleton" style="height: 240px; border-radius: 22px"></div>
    </div>

    <div v-else-if="error || !collection" class="collection-empty glass">
      <h3>{{ t('片单不存在') }}</h3>
      <p>{{ error || t('这个片单可能已被删除。') }}</p>
      <router-link to="/collections" class="btn btn-primary btn-sm">{{ t('返回我的片单') }}</router-link>
    </div>

    <template v-else>
      <header class="collection-hero glass">
        <span class="collection-hero__icon"><ListVideo :size="28" /></span>
        <div class="collection-hero__text">
          <p class="collection-hero__eyebrow">{{ t('片单 · {count} 部作品', { count: collection.itemCount }) }}</p>
          <h1>{{ collection.name }}</h1>
          <p class="collection-hero__desc">{{ collection.description || t('这个片单还没有描述。') }}</p>
        </div>
        <div class="collection-hero__actions">
          <button v-if="playableFirst" class="btn btn-primary" type="button" @click="playAll">
            <Play :size="17" fill="currentColor" stroke-width="0" /> {{ t('播放全部') }}
          </button>
          <button class="btn btn-ghost" type="button" @click="startEditMeta">
            <SquarePen :size="16" /> {{ t('编辑信息') }}
          </button>
          <button v-if="isOwner" class="btn btn-ghost" type="button" :disabled="shareBusy" @click="toggleShare">
            <Link2 :size="16" /> {{ collection.shared ? t('关闭分享') : t('生成分享链接') }}
          </button>
          <button class="btn btn-ghost" type="button" :disabled="exportBusy" @click="exportCollection">
            <Download :size="16" /> {{ exportBusy ? t('导出中…') : t('导出 JSON') }}
          </button>
          <button v-if="isOwner" class="btn btn-ghost" type="button" :disabled="deleteBusy" @click="removeCollection">
            <Trash2 :size="16" /> {{ deleteBusy ? t('删除中…') : t('删除片单') }}
          </button>
        </div>
      </header>

      <section v-if="editingMeta" class="share-panel glass meta-edit">
        <form class="meta-edit__form" @submit.prevent="saveMeta">
          <label class="meta-edit__field">
            <span>{{ t('片单名称') }}</span>
            <input v-model="metaName" type="text" maxlength="120" :aria-label="t('片单名称')" />
          </label>
          <label class="meta-edit__field meta-edit__field--wide">
            <span>{{ t('一句话描述（可选）') }}</span>
            <input v-model="metaDescription" type="text" maxlength="200" :aria-label="t('一句话描述（可选）')" />
          </label>
          <div class="meta-edit__actions">
            <button class="btn btn-primary btn-sm" type="submit" :disabled="metaSaving">
              {{ metaSaving ? t('保存中…') : t('保存') }}
            </button>
            <button class="btn btn-ghost btn-sm" type="button" @click="editingMeta = false">{{ t('取消') }}</button>
          </div>
        </form>
      </section>

      <section class="share-panel glass">
        <div v-if="collection.shared && shareLink" class="share-row">
          <span class="share-row__label"><Share2 :size="15" /> {{ t('公开分享链接（无需登录即可查看）') }}</span>
          <code class="share-row__link">{{ shareLink }}</code>
          <button class="btn btn-ghost btn-sm" type="button" @click="copyShareLink">
            <Check v-if="copyState" :size="14" /><Copy v-else :size="14" />
            {{ copyState ? t('已复制') : t('复制链接') }}
          </button>
          <button v-if="isOwner" class="btn btn-ghost btn-sm" type="button" :disabled="shareBusy" @click="regenerateShare">
            {{ t('重新生成链接') }}
          </button>
        </div>
        <div v-if="collection.collaborators?.length || isOwner" class="collab-row">
          <span class="share-row__label"><UserPlus :size="15" /> {{ t('协作者') }}</span>
          <div class="collab-chips">
            <span v-for="member in collection.collaborators || []" :key="member.id" class="collab-chip">
              {{ member.displayName || member.username }}
              <button v-if="isOwner" type="button" :disabled="collabBusy" :aria-label="t('移除协作者 {username}', { username: member.username })" @click="removeCollaborator(member.id)">
                <X :size="12" />
              </button>
            </span>
            <span v-if="!collection.collaborators?.length" class="muted">{{ t('还没有协作者，邀请朋友一起维护片单') }}</span>
          </div>
          <form v-if="isOwner" class="collab-form" @submit.prevent="addCollaborator">
            <input v-model="collabName" type="text" :placeholder="t('输入对方用户名')" :aria-label="t('协作者用户名')" maxlength="64" />
            <button class="btn btn-ghost btn-sm" type="submit" :disabled="!collabName.trim() || collabBusy">{{ t('邀请协作') }}</button>
          </form>
        </div>
      </section>

      <div v-if="!collection.items.length" class="collection-empty glass">
        <span class="collection-empty__icon"><ListVideo :size="26" /></span>
        <h3>{{ t('这个片单还是空的') }}</h3>
        <p>{{ t('去首页或搜索页找到喜欢的作品，在详情页点击「加入片单」就能把它放进来。') }}</p>
        <router-link to="/" class="btn btn-primary btn-sm">{{ t('去发现作品') }}</router-link>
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
            :title="t('从片单移除 {title}', { title: entry.title })"
            :aria-label="t('从片单移除 {title}', { title: entry.title })"
            :disabled="!!busy"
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
.share-panel {
  margin-top: 14px;
  padding: 14px 18px;
  border-radius: 18px;
  display: grid;
  gap: 12px;
}
.share-row,
.collab-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.share-row__label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  font-weight: 700;
  color: var(--sol-text-2);
}
.share-row__link {
  flex: 1;
  min-width: 180px;
  padding: 6px 10px;
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.06);
  font-size: 12px;
  color: var(--sol-gold-soft, #ffd98f);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.collab-chips {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  flex: 1;
}
.collab-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 8px;
  border-radius: 999px;
  font-size: 12px;
  background: rgba(139, 108, 255, 0.18);
  border: 1px solid rgba(139, 108, 255, 0.35);
}
.collab-chip button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: none;
  border: none;
  color: inherit;
  cursor: pointer;
  padding: 0;
  opacity: 0.75;
}
.collab-form {
  display: flex;
  gap: 6px;
  align-items: center;
}
.collab-form input {
  width: 150px;
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: rgba(255, 255, 255, 0.05);
  color: inherit;
  font-size: 12px;
}
.muted {
  font-size: 12px;
  color: var(--sol-text-3);
}
.meta-edit__form {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 12px;
}
.meta-edit__field {
  flex: 1;
  min-width: 180px;
  display: grid;
  gap: 6px;
  font-size: 12.5px;
  color: var(--sol-text-2);
}
.meta-edit__field--wide {
  flex: 2;
  min-width: 240px;
}
.meta-edit__field input {
  height: 38px;
  padding: 0 12px;
  border-radius: 10px;
  border: 1px solid var(--sol-border);
  background: var(--sol-surface);
  color: var(--sol-text);
  font-size: 13.5px;
  outline: none;
}
.meta-edit__field input:focus {
  border-color: rgba(246, 182, 75, 0.65);
  box-shadow: 0 0 0 3px rgba(246, 182, 75, 0.12);
}
.meta-edit__actions {
  display: flex;
  gap: 8px;
}
</style>
