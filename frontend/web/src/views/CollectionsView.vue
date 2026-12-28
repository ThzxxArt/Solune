<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Film, ListVideo, Plus, Trash2, Upload, X } from 'lucide-vue-next'
import MediaImage from '@/components/MediaImage.vue'
import { api, errorMessage } from '@/lib/api'
import { t } from '@/lib/i18n'
import type { Collection } from '@/lib/types'
import { gradientFor } from '@/lib/media'
import { useUiStore } from '@/stores/ui'

const router = useRouter()
const ui = useUiStore()

const items = ref<Collection[]>([])
const loading = ref(true)
const error = ref('')
const creating = ref(false)
const newName = ref('')
const newDesc = ref('')
const saving = ref(false)
const removingId = ref('')
const importing = ref(false)
const importInput = ref<HTMLInputElement | null>(null)
const MAX_IMPORT_BYTES = 5 * 1024 * 1024

let loadSeq = 0

function invalidateLoad() {
  // Any still-pending initial list response must not overwrite a newer local mutation.
  loadSeq += 1
  loading.value = false
  error.value = ''
}

async function load() {
  const seq = ++loadSeq
  loading.value = true
  error.value = ''
  try {
    const res = await api<{ items: Collection[] }>('/me/collections')
    if (seq !== loadSeq) return
    items.value = res.items || []
  } catch (e) {
    if (seq === loadSeq) error.value = errorMessage(e)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

onMounted(load)

async function create() {
  if (saving.value) return
  const name = newName.value.trim()
  if (!name) {
    ui.toast(t('请填写片单名称'), 'info')
    return
  }
  saving.value = true
  try {
    const res = await api('/me/collections', {
      method: 'POST',
      body: { name, description: newDesc.value.trim() },
    })
    invalidateLoad()
    items.value = [res.collection, ...items.value]
    newName.value = ''
    newDesc.value = ''
    creating.value = false
    ui.toast(t('片单已创建'), 'success')
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    saving.value = false
  }
}

async function remove(collection: Collection) {
  if (removingId.value) return
  if (!window.confirm(t('确定删除片单「{name}」吗？（不会删除作品本身）', { name: collection.name }))) return
  removingId.value = collection.id
  try {
    await api(`/me/collections/${collection.id}`, { method: 'DELETE' })
    invalidateLoad()
    items.value = items.value.filter((entry) => entry.id !== collection.id)
    ui.toast(t('片单已删除'), 'success')
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    removingId.value = ''
  }
}

function openCollection(collection: Collection) {
  router.push(`/collections/${collection.id}`)
}

function pickImportFile() {
  if (importing.value) return
  importInput.value?.click()
}

async function onImportFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (Number(file.size || 0) > MAX_IMPORT_BYTES) {
    ui.toast(t('片单文件不能超过 5 MB'), 'error')
    return
  }
  importing.value = true
  try {
    let payload: any
    try {
      payload = JSON.parse(await file.text())
    } catch {
      ui.toast(t('无法解析片单文件，请选择由拾光导出的 JSON'), 'error')
      return
    }
    if (
      !payload ||
      typeof payload !== 'object' ||
      Array.isArray(payload) ||
      (payload.items !== undefined && !Array.isArray(payload.items)) ||
      (payload.name !== undefined && typeof payload.name !== 'string') ||
      (payload.description !== undefined && typeof payload.description !== 'string')
    ) {
      ui.toast(t('无法解析片单文件，请选择由拾光导出的 JSON'), 'error')
      return
    }
    const res = await api<{ collection: Collection; matched: number; itemsTotal: number }>('/me/collections/import', {
      method: 'POST',
      body: {
        name: payload.name || file.name.replace(/\.json$/i, ''),
        description: payload.description || '',
        items: payload.items || [],
      },
    })
    invalidateLoad()
    items.value = [res.collection, ...items.value]
    ui.toast(
      t('已导入片单「{name}」，匹配 {matched}/{total} 部作品', {
        name: res.collection.name,
        matched: res.matched,
        total: res.itemsTotal,
      }),
      'success',
      2600,
    )
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    importing.value = false
  }
}
</script>

<template>
  <div class="container collections">
    <header class="page-head">
      <div>
        <p class="page-head__eyebrow"><ListVideo :size="14" /> {{ t('我的片单') }}</p>
        <h1>{{ t('把喜欢的作品，') }}<span class="text-gradient">{{ t('收进自己的片单') }}</span></h1>
        <p class="page-head__desc">{{ t('按主题、心情或片单场合整理电影、剧集、综艺、音乐与相册；在任意详情页点击「加入片单」即可收藏进来。') }}</p>
      </div>
      <div class="page-head__actions">
        <input ref="importInput" type="file" accept="application/json,.json" class="import-input" :aria-label="t('选择片单文件')" @change="onImportFile" />
        <button class="btn btn-ghost" type="button" :disabled="importing" @click="pickImportFile">
          <Upload :size="16" /> {{ importing ? t('导入中…') : t('导入片单') }}
        </button>
        <button class="btn btn-primary" type="button" @click="creating = !creating">
          <X v-if="creating" :size="17" />
          <Plus v-else :size="17" />
          {{ creating ? t('取消') : t('新建片单') }}
        </button>
      </div>
    </header>

    <transition name="fade">
      <form v-if="creating" class="create-card glass" @submit.prevent="create">
        <div class="create-card__fields">
          <label class="field-input">
            <span>{{ t('片单名称') }}</span>
            <input v-model="newName" type="text" maxlength="120" :placeholder="t('例如：周末重温、华语悬疑、治愈系动画')" autofocus />
          </label>
          <label class="field-input">
            <span>{{ t('一句话描述（可选）') }}</span>
            <input v-model="newDesc" type="text" maxlength="200" :placeholder="t('这个片单收录些什么？')" />
          </label>
        </div>
        <button class="btn btn-primary" type="submit" :disabled="saving">
          <Plus :size="16" /> {{ t('创建片单') }}
        </button>
      </form>
    </transition>

    <div v-if="loading" class="collection-grid">
      <div v-for="i in 4" :key="i" class="skeleton collection-skeleton"></div>
    </div>

    <div v-else-if="error" class="collections-empty glass">
      <h3>{{ t('加载失败') }}</h3>
      <p>{{ error }}</p>
      <button class="btn btn-primary btn-sm" type="button" @click="load">{{ t('重试') }}</button>
    </div>

    <div v-else-if="!items.length" class="collections-empty glass">
      <span class="collections-empty__icon"><ListVideo :size="28" /></span>
      <h3>{{ t('还没有片单') }}</h3>
      <p>{{ t('创建一个片单，然后在任意作品详情页点击「加入片单」把作品放进来。') }}</p>
      <button class="btn btn-primary btn-sm" type="button" @click="creating = true"><Plus :size="15" /> {{ t('创建第一个片单') }}</button>
    </div>

    <div v-else class="collection-grid">
      <article v-for="collection in items" :key="collection.id" class="collection-card" role="link" tabindex="0" @click="openCollection(collection)" @keydown.enter.self="openCollection(collection)">
        <div class="collection-card__cover" :style="!collection.cover ? { background: gradientFor(collection.name) } : undefined">
          <MediaImage v-if="collection.cover" :source="collection.cover" size="md" :title="collection.name" alt="" />
          <span v-else class="collection-card__glyph">{{ collection.name.slice(0, 2) }}</span>
          <span class="collection-card__shade"></span>
          <span class="collection-card__count">{{ t('{count} 部', { count: collection.itemCount }) }}</span>
          <span v-if="collection.role === 'editor'" class="collection-card__badge">{{ t('协作') }}</span>
          <span v-else-if="collection.shared" class="collection-card__badge">{{ t('已分享') }}</span>
        </div>
        <div class="collection-card__body">
          <strong class="clamp-1">{{ collection.name }}</strong>
          <p class="clamp-1">{{ collection.description || t('还没有写描述') }}</p>
        </div>
        <button
          v-if="collection.role !== 'editor'"
          class="collection-card__delete"
          type="button"
          :title="t('删除片单')"
          :aria-label="t('删除片单')"
          :disabled="!!removingId"
          @click.stop="remove(collection)"
        >
          <Trash2 :size="15" />
        </button>
      </article>
    </div>
  </div>
</template>

<style scoped>
.collections {
  padding-top: 22px;
  padding-bottom: 40px;
}
.page-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
}
.page-head__eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.16em;
  color: var(--sol-gold);
  text-transform: uppercase;
}
.page-head h1 {
  margin-top: 10px;
  font-size: clamp(26px, 3.2vw, 42px);
  font-weight: 800;
  line-height: 1.2;
}
.page-head__desc {
  margin-top: 10px;
  max-width: 640px;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--sol-text-2);
}
.create-card {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 16px;
  margin-top: 22px;
  padding: 18px 20px;
  border-radius: 20px;
}
.create-card__fields {
  flex: 1;
  min-width: 240px;
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 14px;
}
.field-input {
  display: grid;
  gap: 6px;
  font-size: 12.5px;
  color: var(--sol-text-2);
}
.field-input input {
  height: 42px;
  padding: 0 14px;
  border-radius: 12px;
  font-size: 14px;
  color: var(--sol-text);
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
  outline: none;
  transition:
    border-color 0.2s,
    box-shadow 0.2s;
}
.field-input input:focus {
  border-color: rgba(246, 182, 75, 0.65);
  box-shadow: 0 0 0 4px rgba(246, 182, 75, 0.12);
}
.field-input input::placeholder {
  color: var(--sol-text-3);
}
.collection-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 18px;
  margin-top: 26px;
}
.collection-skeleton {
  aspect-ratio: 4 / 3.6;
  border-radius: 20px;
}
.collection-card {
  position: relative;
  display: flex;
  flex-direction: column;
  border-radius: 20px;
  overflow: hidden;
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
  cursor: pointer;
  transition:
    transform 0.35s var(--sol-ease-out),
    border-color 0.25s,
    box-shadow 0.35s var(--sol-ease);
}
.collection-card:hover {
  transform: translateY(-5px);
  border-color: var(--sol-border-strong);
  box-shadow: var(--sol-shadow);
}
.collection-card__cover {
  position: relative;
  display: grid;
  place-items: center;
  aspect-ratio: 16 / 10;
  overflow: hidden;
  background: #121628;
}
.collection-card__cover :deep(.media-image) {
  position: absolute;
  inset: 0;
}
.collection-card__glyph {
  position: relative;
  z-index: 1;
  font-size: 40px;
  font-weight: 800;
  color: rgba(255, 255, 255, 0.92);
  letter-spacing: 0.08em;
  text-shadow: 0 8px 26px rgba(0, 0, 0, 0.35);
}
.collection-card__shade {
  position: absolute;
  inset: 0;
  z-index: 2;
  background: linear-gradient(180deg, transparent 50%, rgba(5, 6, 12, 0.6) 100%);
  pointer-events: none;
}
.collection-card__count {
  position: absolute;
  z-index: 3;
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
.collection-card__body {
  padding: 14px 16px 16px;
  display: grid;
  gap: 4px;
}
.collection-card__body strong {
  font-size: 16px;
  font-weight: 700;
}
.collection-card__body p {
  font-size: 12.5px;
  color: var(--sol-text-3);
}
.collection-card__delete {
  position: absolute;
  top: 12px;
  right: 12px;
  z-index: 4;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 50%;
  color: #fff;
  background: rgba(7, 8, 16, 0.55);
  border: 1px solid rgba(255, 255, 255, 0.16);
  backdrop-filter: blur(10px);
  opacity: 0;
  transition:
    opacity 0.2s,
    background 0.2s,
    color 0.2s;
}
.collection-card:hover .collection-card__delete,
.collection-card:focus-within .collection-card__delete {
  opacity: 1;
}
.collection-card__delete:hover {
  background: rgba(242, 109, 109, 0.85);
}
.collections-empty {
  margin-top: 26px;
  padding: 52px 24px;
  border-radius: 24px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  text-align: center;
}
.collections-empty__icon {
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
.collections-empty h3 {
  font-size: 18px;
}
.collections-empty p {
  max-width: 440px;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--sol-text-2);
  margin-bottom: 10px;
}
@media (max-width: 640px) {
  .collection-grid {
    grid-template-columns: repeat(auto-fill, minmax(158px, 1fr));
    gap: 12px;
  }
  .collection-card {
    border-radius: 16px;
  }
  .collection-card__delete {
    opacity: 1;
  }
  .collection-card__body {
    padding: 11px 12px 13px;
  }
  .collection-card__body strong {
    font-size: 14px;
  }
}
.page-head__actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.import-input {
  display: none;
}
.collection-card__badge {
  position: absolute;
  right: 12px;
  top: 12px;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  color: #1a1206;
  background: rgba(246, 182, 75, 0.94);
}
</style>
