<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { NButton, NForm, NFormItem, NInput, NModal, NPopconfirm, NProgress, NSelect, NTag } from 'naive-ui'
import { FolderOpen, FolderPlus, Plus, RefreshCw, ScanLine, SquarePen, Trash2, X } from 'lucide-vue-next'
import { api, errorText } from '@/lib/api'
import { isEnglish, t } from '@/lib/i18n'
import { message } from '@/ui'

interface LibraryItem {
  id: string
  name: string
  kind: string
  kindInfo?: { label?: string; labelEn?: string; icon?: string; accent?: string; description?: string } | null
  itemCount: number
  fileCount?: number
  paths?: { id: string; rootPath: string; exclude: string[]; storageId?: string }[]
  scanJob?: any
  updatedAt?: string
  visibility?: string
  allowedUserIds?: string[]
}

const items = ref<LibraryItem[]>([])
const kinds = ref<any[]>([])
const storages = ref<{ id: string; pluginId: string; name: string; enabled: boolean }[]>([])
const users = ref<{ id: string; username: string; displayName?: string; role?: string }[]>([])
const loading = ref(true)
const error = ref('')
const refreshError = ref('')
const modalOpen = ref(false)
const editingId = ref<string | null>(null)
const saving = ref(false)
const form = reactive<{
  name: string
  kind: string
  paths: { rootPath: string; storageId?: string; excludeText: string }[]
  visibility: string
  allowedUserIds: string[]
}>({
  name: '',
  kind: 'movie',
  paths: [{ rootPath: '', storageId: 'local', excludeText: '' }],
  visibility: 'public',
  allowedUserIds: [],
})
let timer: number | undefined

function kindLabel(kind: { label?: string; labelEn?: string } | null | undefined, fallback = ''): string {
  if (!kind) return fallback
  return (isEnglish.value ? kind.labelEn || kind.label : kind.label) || fallback
}

const kindOptions = computed(() =>
  kinds.value.map((k) => ({
    label: `${kindLabel(k, k.kind)} · ${t(k.description || k.kind)}`,
    value: k.kind,
  })),
)
const storageOptions = computed(() =>
  storages.value.map((s) => {
    const base = s.pluginId === 'local' ? t('{name}（本地）', { name: s.name }) : `${s.name} · ${s.pluginId}`
    return {
      label: s.enabled === false ? t('{label}（已停用）', { label: base }) : base,
      value: s.id,
      disabled: s.enabled === false,
    }
  }),
)
const visibilityOptions = computed(() => [
  { label: t('公开 · 所有用户可见'), value: 'public' },
  { label: t('受限 · 仅管理员与白名单用户可见'), value: 'restricted' },
])
const userOptions = computed(() =>
  users.value.map((user) => ({
    label: `${user.displayName || user.username} (@${user.username}) · ${user.id.slice(0, 8)}…`,
    value: user.id,
  })),
)
const modalTitle = computed(() => (editingId.value ? t('编辑媒体库') : t('新建媒体库')))

async function loadUsers() {
  try {
    const res = await api('/admin/users')
    users.value = res?.items || []
  } catch (e) {
    message.error(errorText(e))
  }
}

watch([() => form.visibility, modalOpen], ([value, open]) => {
  if (open && value === 'restricted') void loadUsers()
})

function splitPatterns(text: string): string[] {
  return text
    .split(/[,，\n]/)
    .map((part) => part.trim())
    .filter(Boolean)
}

let loadSeq = 0
let inFlight: Promise<void> | null = null

async function load(silent = false) {
  if (silent && typeof document !== 'undefined' && document.hidden) return
  const seq = ++loadSeq
  if (!silent) loading.value = true
  const promise = (async () => {
    try {
      const res = await api('/admin/libraries')
      if (seq !== loadSeq) return
      items.value = res.items
      kinds.value = res.kinds
      storages.value = res.storages || []
      error.value = ''
      refreshError.value = ''
    } catch (e) {
      if (seq !== loadSeq) return
      const text = errorText(e)
      if (!silent || !items.value.length) error.value = text
      else refreshError.value = text
    } finally {
      if (seq === loadSeq) loading.value = false
    }
  })()
  inFlight = promise
  try {
    await promise
  } finally {
    if (inFlight === promise) inFlight = null
  }
}

onMounted(() => {
  void load()
  timer = window.setInterval(() => {
    if (!inFlight && items.value.some((lib) => lib.scanJob)) void load(true)
  }, 2500)
})
onBeforeUnmount(() => {
  if (timer) window.clearInterval(timer)
})

function openCreate() {
  editingId.value = null
  form.name = ''
  form.kind = kinds.value[0]?.kind || 'movie'
  form.paths = [{ rootPath: '', storageId: 'local', excludeText: '' }]
  form.visibility = 'public'
  form.allowedUserIds = []
  modalOpen.value = true
}

function openEdit(lib: LibraryItem) {
  editingId.value = lib.id
  form.name = lib.name
  form.kind = lib.kind
  form.visibility = lib.visibility || 'public'
  form.allowedUserIds = [...(lib.allowedUserIds || [])]
  form.paths = (lib.paths || []).map((p) => ({
    rootPath: p.rootPath,
    storageId: p.storageId || 'local',
    excludeText: (p.exclude || []).join(', '),
  }))
  if (!form.paths.length) form.paths = [{ rootPath: '', storageId: 'local', excludeText: '' }]
  modalOpen.value = true
}

function addPath() {
  form.paths.push({ rootPath: '', storageId: 'local', excludeText: '' })
}
function removePath(index: number) {
  if (form.paths.length > 1) form.paths.splice(index, 1)
}

async function save() {
  if (saving.value) return
  const name = form.name.trim()
  const paths = form.paths
    .map((p) => {
      const entry: { rootPath: string; storageId?: string; exclude?: string[] } = {
        rootPath: p.rootPath.trim(),
      }
      if (p.storageId && p.storageId !== 'local') entry.storageId = p.storageId
      const exclude = splitPatterns(p.excludeText || '')
      if (exclude.length || editingId.value) entry.exclude = exclude
      return entry
    })
    .filter((p) => p.rootPath)
  if (!name) {
    message.warning(t('请填写媒体库名称'))
    return
  }
  if (!paths.length) {
    message.warning(t('至少填写一个媒体目录（服务器上的绝对路径或远程存储路径）'))
    return
  }
  saving.value = true
  const allowedUserIds = form.visibility === 'restricted' ? [...form.allowedUserIds] : []
  try {
    if (editingId.value) {
      await api(`/admin/libraries/${editingId.value}`, {
        method: 'PATCH',
        body: { name, paths, visibility: form.visibility, allowedUserIds },
      })
      message.success(t('媒体库已更新'))
      modalOpen.value = false
      await load(true)
    } else {
      const res = await api('/admin/libraries', {
        method: 'POST',
        body: { name, kind: form.kind, paths, visibility: form.visibility, allowedUserIds },
      })
      message.success(t('媒体库已创建，正在开始首次扫描'))
      modalOpen.value = false
      await load(true)
      await scan(res.library.id)
    }
  } catch (e) {
    message.error(errorText(e))
  } finally {
    saving.value = false
  }
}

async function scan(id: string) {
  try {
    await api(`/admin/libraries/${id}/scan`, { method: 'POST', body: { full: false } })
    message.success(t('已提交扫描任务'))
    await load(true)
  } catch (e) {
    message.error(errorText(e))
  }
}

async function remove(lib: LibraryItem) {
  try {
    await api(`/admin/libraries/${lib.id}`, { method: 'DELETE' })
    message.success(t('已删除媒体库「{name}」', { name: lib.name }))
    await load(true)
  } catch (e) {
    message.error(errorText(e))
  }
}

function scanPercent(job: any): number {
  return Math.min(100, Math.round((job?.progress || 0) * 100))
}
</script>

<template>
  <div class="admin-page">
    <div class="page-head">
      <div>
        <h1>{{ t('媒体库') }}</h1>
        <p>{{ t('媒体库描述「文件放在哪里、属于哪种媒体类型」。类型由插件定义，共 {count} 种可用。', { count: kinds.length }) }}</p>
      </div>
      <div class="page-head__actions">
        <n-button secondary :loading="loading" @click="load()"><template #icon><RefreshCw :size="15" /></template>{{ t('刷新') }}</n-button>
        <n-button type="primary" @click="openCreate"><template #icon><FolderPlus :size="16" /></template>{{ t('新建媒体库') }}</n-button>
      </div>
    </div>

    <div v-if="refreshError" class="refresh-warning" role="status">
      <span>{{ t('自动刷新失败：{error}', { error: refreshError }) }}</span>
      <button class="link-btn" type="button" @click="load(true)">{{ t('重试') }}</button>
    </div>

    <div v-if="error" class="panel" style="text-align: center">
      <p style="margin-bottom: 10px">{{ error }}</p>
      <n-button @click="load()">{{ t('重试') }}</n-button>
    </div>

    <div v-else-if="!loading && !items.length" class="panel empty-libs">
      <span class="empty-libs__icon"><FolderOpen :size="28" /></span>
      <h3>{{ t('还没有媒体库') }}</h3>
      <p>{{ t('选择一个服务器上的媒体目录，并指定它的媒体类型。拾光会自动扫描文件、识别标题并刮削元数据。') }}</p>
      <n-button type="primary" @click="openCreate"><template #icon><Plus :size="16" /></template>{{ t('创建第一个媒体库') }}</n-button>
    </div>

    <div v-else class="lib-grid">
      <article v-for="lib in items" :key="lib.id" class="lib-card">
        <header class="lib-card__head">
          <span class="lib-card__icon" :style="{ color: lib.kindInfo?.accent || '#f6b64b', borderColor: (lib.kindInfo?.accent || '#f6b64b') + '55', background: (lib.kindInfo?.accent || '#f6b64b') + '18' }">
            {{ lib.name.slice(0, 1) }}
          </span>
          <div class="lib-card__title">
            <h3>{{ lib.name }}</h3>
            <div class="lib-card__tags">
              <n-tag size="small" :bordered="false" :color="{ color: 'rgba(246,182,75,0.14)', textColor: '#ffd98f' }">{{ kindLabel(lib.kindInfo, lib.kind) }}</n-tag>
              <span class="muted">{{ t('{count} 部作品 · {files} 个文件', { count: lib.itemCount, files: lib.fileCount || 0 }) }}</span>
            </div>
          </div>
        </header>

        <ul class="lib-card__paths">
          <li v-for="path in lib.paths || []" :key="path.id">
            <FolderOpen :size="13" />
            <code>{{ path.rootPath }}</code>
          </li>
        </ul>

        <div v-if="lib.scanJob" class="lib-card__scan">
          <div class="lib-card__scan-top">
            <span>{{ t('扫描中：{message}', { message: lib.scanJob.message || t('准备中…') }) }}</span>
            <strong>{{ scanPercent(lib.scanJob) }}%</strong>
          </div>
          <n-progress type="line" :percentage="scanPercent(lib.scanJob)" :height="6" :show-indicator="false" color="#f6b64b" rail-color="rgba(255,255,255,0.08)" />
        </div>

        <footer class="lib-card__foot">
          <n-button size="small" type="primary" secondary :disabled="!!lib.scanJob" @click="scan(lib.id)">
            <template #icon><ScanLine :size="15" /></template>{{ lib.scanJob ? t('扫描中…') : t('扫描') }}
          </n-button>
          <n-button size="small" secondary @click="openEdit(lib)"><template #icon><SquarePen :size="14" /></template>{{ t('编辑') }}</n-button>
          <n-popconfirm @positive-click="remove(lib)">
            <template #trigger>
              <n-button size="small" quaternary type="error"><template #icon><Trash2 :size="14" /></template>{{ t('删除') }}</n-button>
            </template>
            {{ t('删除媒体库「{name}」将移除它在拾光中的所有条目与观看进度（不会删除磁盘上的文件）。确定继续吗？', { name: lib.name }) }}
          </n-popconfirm>
        </footer>
      </article>
    </div>

    <n-modal v-model:show="modalOpen" preset="card" :title="modalTitle" style="width: min(600px, 94vw)" :bordered="false">
      <n-form label-placement="top">
        <n-form-item :label="t('名称')">
          <n-input
            v-model:value="form.name"
            :placeholder="t('例如：我的电影、国产剧、演唱会')"
            :input-props="{ 'aria-label': t('名称') }"
            maxlength="120"
          />
        </n-form-item>
        <n-form-item :label="t('媒体类型（由「媒体类型插件」提供）')">
          <n-select
            v-model:value="form.kind"
            :options="kindOptions"
            :disabled="!!editingId"
            :input-props="{ 'aria-label': t('媒体类型') }"
          />
        </n-form-item>
        <n-form-item :label="t('可见性（受控媒体库只会出现在管理员与白名单用户的列表中）')">
          <n-select
            v-model:value="form.visibility"
            :options="visibilityOptions"
            :input-props="{ 'aria-label': t('可见性') }"
          />
        </n-form-item>
        <n-form-item v-if="form.visibility === 'restricted'" :label="t('允许访问的用户（仅管理员与所选用户可见）')">
          <n-select
            v-model:value="form.allowedUserIds"
            multiple
            filterable
            :options="userOptions"
            :placeholder="t('选择允许访问的用户（仅管理员与所选用户可见）')"
            :input-props="{ 'aria-label': t('允许访问的用户') }"
          />
          <p class="muted" style="font-size: 12px; margin: 4px 0 0; width: 100%">
            {{ t('留空表示仅管理员可见。用户列表可在「用户」页管理。') }}
          </p>
        </n-form-item>
        <n-form-item :label="t('媒体目录（服务器上的绝对路径）')">
          <div class="path-editor">
            <div v-for="(path, index) in form.paths" :key="index" class="path-editor__item">
              <div class="path-editor__row">
                <n-select
                  v-if="storages.length > 1"
                  v-model:value="path.storageId"
                  :options="storageOptions"
                  :aria-label="t('存储')"
                  style="width: 190px; flex: 0 0 auto"
                  size="small"
                />
                <n-input
                  v-model:value="path.rootPath"
                  :placeholder="path.storageId && path.storageId !== 'local' ? t('/Movies 或 电影/2024') : t('/mnt/media/movies 或 D:\\Media\\Movies')"
                  :input-props="{ 'aria-label': t('媒体目录') }"
                />
                <n-button
                  quaternary
                  circle
                  :disabled="form.paths.length <= 1"
                  :aria-label="t('移除目录')"
                  @click="removePath(index)"
                >
                  <template #icon><X :size="15" /></template>
                </n-button>
              </div>
              <n-input
                v-model:value="path.excludeText"
                size="small"
                class="path-editor__exclude"
                :placeholder="t('排除目录（逗号分隔），例如 cache, @eaDir, *.tmp')"
                :input-props="{ 'aria-label': t('排除目录（逗号分隔）') }"
              />
            </div>
            <n-button dashed size="small" @click="addPath"><template #icon><Plus :size="14" /></template>{{ t('添加目录') }}</n-button>
          </div>
        </n-form-item>
        <p class="muted" style="font-size: 12.5px; margin-bottom: 8px">
          {{ t('创建后会自动提交一次扫描任务。电影/剧集目录示例：') }}<code>{{ t('让子弹飞 (2010)/movie.nfo') }}</code>{{ t('、') }}<code>{{ t('庆余年/Season 1/庆余年.S01E01.mkv') }}</code>{{ t('。') }}
        </p>
      </n-form>
      <template #footer>
        <div style="display: flex; justify-content: flex-end; gap: 8px">
          <n-button @click="modalOpen = false">{{ t('取消') }}</n-button>
          <n-button type="primary" :loading="saving" @click="save">{{ editingId ? t('保存修改') : t('创建并扫描') }}</n-button>
        </div>
      </template>
    </n-modal>
  </div>
</template>

<style scoped>
.refresh-warning {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
  padding: 9px 14px;
  border-radius: 13px;
  font-size: 12.5px;
  color: #ffd98f;
  background: rgba(246, 182, 75, 0.08);
  border: 1px solid rgba(246, 182, 75, 0.24);
}
.link-btn {
  border: 0;
  background: none;
  color: var(--sol-gold-soft);
  font-size: 12.5px;
  cursor: pointer;
}
.empty-libs {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 54px 24px;
  text-align: center;
}
.empty-libs__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 62px;
  height: 62px;
  border-radius: 20px;
  color: var(--sol-gold);
  background: rgba(246, 182, 75, 0.1);
  border: 1px solid rgba(246, 182, 75, 0.22);
  margin-bottom: 6px;
}
.empty-libs h3 {
  font-size: 18px;
}
.empty-libs p {
  max-width: 480px;
  font-size: 13px;
  line-height: 1.75;
  color: var(--sol-text-2);
  margin-bottom: 10px;
}
.lib-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(360px, 1fr));
  gap: 16px;
}
.lib-card {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 18px;
  border-radius: 18px;
  background: rgba(255, 255, 255, 0.035);
  border: 1px solid var(--sol-border);
  transition: border-color 0.2s, transform 0.25s var(--sol-ease-out);
}
.lib-card:hover {
  border-color: var(--sol-border-strong);
  transform: translateY(-2px);
}
.lib-card__head {
  display: flex;
  align-items: center;
  gap: 12px;
}
.lib-card__icon {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 46px;
  height: 46px;
  border-radius: 14px;
  font-size: 19px;
  font-weight: 800;
  border: 1px solid;
}
.lib-card__title {
  flex: 1;
  min-width: 0;
}
.lib-card__title h3 {
  font-size: 16px;
  font-weight: 700;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.lib-card__tags {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 4px;
  font-size: 12px;
}
.lib-card__paths {
  list-style: none;
  margin: 0;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgba(0, 0, 0, 0.22);
  display: grid;
  gap: 6px;
}
.lib-card__paths li {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--sol-text-3);
  min-width: 0;
}
.lib-card__paths code {
  background: none;
  padding: 0;
  color: var(--sol-text-2);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  direction: rtl;
  text-align: left;
}
.lib-card__scan {
  display: grid;
  gap: 6px;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgba(246, 182, 75, 0.08);
  border: 1px solid rgba(246, 182, 75, 0.2);
}
.lib-card__scan-top {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  font-size: 12.5px;
  color: var(--sol-text-2);
}
.lib-card__scan-top span {
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.lib-card__scan-top strong {
  color: var(--sol-gold-soft);
}
.lib-card__foot {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: auto;
}
.path-editor {
  width: 100%;
  display: grid;
  gap: 10px;
}
.path-editor__item {
  display: grid;
  gap: 5px;
}
.path-editor__row {
  display: flex;
  align-items: center;
  gap: 6px;
}
.path-editor__exclude {
  width: 100%;
}
@media (max-width: 640px) {
  .lib-grid {
    grid-template-columns: 1fr;
  }
}
</style>
