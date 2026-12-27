<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import {
  NButton,
  NForm,
  NFormItem,
  NInput,
  NInputNumber,
  NModal,
  NPopconfirm,
  NSelect,
  NSwitch,
  NTag,
} from 'naive-ui'
import { Cloud, Database, HardDrive, Plus, RefreshCw, SquarePen, Trash2 } from 'lucide-vue-next'
import { api, errorText } from '@/lib/api'
import { t } from '@/lib/i18n'
import { message } from '@/ui'

interface StorageItem {
  id: string
  pluginId: string
  name: string
  config: Record<string, any>
  enabled: boolean
  builtin?: boolean
}

interface PluginOption {
  pluginId: string
  label?: string
}

interface FieldDef {
  key: string
  label: string
  placeholder?: string
  type?: 'text' | 'password' | 'number' | 'boolean' | 'select'
  options?: { label: string; value: string }[]
  required?: boolean
  default?: any
}

const FIELD_DEFS = computed<Record<string, FieldDef[]>>(() => ({
  'storage.webdav': [
    { key: 'url', label: t('WebDAV 地址'), placeholder: 'https://dav.example.com/remote.php/dav/files/user', required: true },
    { key: 'username', label: t('用户名'), placeholder: t('可留空（匿名或 Token）') },
    { key: 'password', label: t('密码 / 应用密码'), type: 'password' },
    { key: 'verify_tls', label: t('校验 TLS 证书'), type: 'boolean', default: true },
    { key: 'timeout_seconds', label: t('超时时间（秒）'), type: 'number' },
  ],
  'storage.smb': [
    { key: 'server', label: t('服务器'), placeholder: t('192.168.1.10 或 nas.local'), required: true },
    { key: 'share', label: t('共享名'), placeholder: 'media', required: true },
    { key: 'username', label: t('用户名') },
    { key: 'password', label: t('密码'), type: 'password' },
    { key: 'port', label: t('端口'), type: 'number', default: 445 },
  ],
  'storage.cloud': [
    {
      key: 'provider',
      label: t('云盘类型'),
      type: 'select',
      required: true,
      default: 'aliyun',
      options: [
        { label: t('阿里云盘'), value: 'aliyun' },
        { label: t('115 网盘'), value: '115' },
        { label: t('夸克网盘'), value: 'quark' },
      ],
    },
    { key: 'refresh_token', label: t('refresh_token（阿里云盘）'), type: 'password', placeholder: t('使用自有账号凭据') },
    { key: 'drive_id', label: t('drive_id（阿里云盘）') },
    { key: 'cookie', label: t('Cookie（115 / 夸克）'), type: 'password' },
    { key: 'base_url', label: t('自定义 API 地址（可选）') },
    { key: 'client_id', label: t('client_id（阿里云盘）') },
    { key: 'auth_url', label: t('auth_url（阿里云盘）') },
    { key: 'access_token', label: t('access_token（阿里云盘，可选）'), type: 'password' },
    { key: 'timeout_seconds', label: t('超时时间（秒）'), type: 'number' },
  ],
}))

const items = ref<StorageItem[]>([])
const availablePlugins = ref<PluginOption[]>([])
const loading = ref(true)
const error = ref('')
const refreshError = ref('')
const modalOpen = ref(false)
const editingId = ref<string | null>(null)
const editingBuiltin = ref(false)
const saving = ref(false)
const busy = ref('')

const form = reactive<{ name: string; pluginId: string; config: Record<string, any>; rawConfig: string }>({
  name: '',
  pluginId: '',
  config: {},
  rawConfig: '{}',
})
const originalConfig = ref<Record<string, any>>({})

const pluginOptions = computed(() =>
  availablePlugins.value.map((plugin) => ({
    label: plugin.label || plugin.pluginId,
    value: plugin.pluginId,
  })),
)
const editPluginOptions = computed(() => pluginOptions.value)
const fieldDefs = computed<FieldDef[]>(() => {
  if (FIELD_DEFS.value[form.pluginId]) return FIELD_DEFS.value[form.pluginId]
  return []
})
const useRawJson = computed(() => !FIELD_DEFS.value[form.pluginId])
const isLocal = computed(() => form.pluginId === 'local')
const modalTitle = computed(() => (editingId.value ? t('编辑存储') : t('新增存储')))

function pluginLabel(pluginId: string): string {
  if (pluginId === 'local') return t('本地存储')
  return availablePlugins.value.find((plugin) => plugin.pluginId === pluginId)?.label || pluginId
}

function configSummary(item: StorageItem): string {
  const config = item.config || {}
  if (item.pluginId === 'local') return t('服务器本地磁盘 / 已挂载文件系统')
  if (item.pluginId === 'storage.webdav') return config.url ? t('WebDAV · {url}', { url: config.url }) : t('WebDAV · 未配置地址')
  if (item.pluginId === 'storage.smb') {
    return config.server ? `SMB · \\\\${config.server}\\${config.share || ''}` : t('SMB · 未配置服务器')
  }
  if (item.pluginId === 'storage.cloud') {
    const provider = String(config.provider || 'aliyun')
    return t('云盘 · {provider}', { provider: provider === 'aliyun' ? t('阿里云盘') : provider === '115' ? t('115 网盘') : t('夸克网盘') })
  }
  const keys = Object.keys(config)
  return keys.length ? keys.join(', ') : t('无配置项')
}

let loadSeq = 0

async function load(silent = false) {
  const seq = ++loadSeq
  if (!silent) loading.value = true
  try {
    const res = await api('/admin/storages')
    if (seq !== loadSeq) return
    items.value = res.items || []
    availablePlugins.value = res.availablePlugins || []
    error.value = ''
    refreshError.value = ''
  } catch (e) {
    if (seq !== loadSeq) return
    const text = errorText(e)
    if (items.value.length) refreshError.value = text
    else error.value = text
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

onMounted(() => void load())

function resetConfig(pluginId: string, seed: Record<string, any> = {}) {
  form.config = { ...seed }
  for (const field of FIELD_DEFS.value[pluginId] || []) {
    if (field.key in form.config) continue
    if (field.default !== undefined) form.config[field.key] = field.default
    else if (field.type === 'boolean') form.config[field.key] = false
  }
  form.rawConfig = JSON.stringify(seed, null, 2)
}

function openCreate() {
  editingId.value = null
  form.pluginId = availablePlugins.value.find((plugin) => plugin.pluginId !== 'local')?.pluginId || 'storage.webdav'
  const option = availablePlugins.value.find((plugin) => plugin.pluginId === form.pluginId)
  form.name = option?.label || ''
  originalConfig.value = {}
  resetConfig(form.pluginId)
  modalOpen.value = true
}

function onPluginChange(value: string) {
  const previous = availablePlugins.value.find((plugin) => plugin.pluginId === form.pluginId)?.label
  const next = availablePlugins.value.find((plugin) => plugin.pluginId === value)
  form.pluginId = value
  if (!form.name.trim() || (previous && form.name.trim() === previous)) {
    form.name = next?.label || ''
  }
  resetConfig(value)
}

function openEdit(item: StorageItem) {
  editingId.value = item.id
  form.pluginId = item.pluginId
  form.name = item.name
  originalConfig.value = { ...(item.config || {}) }
  resetConfig(item.pluginId, item.config || {})
  modalOpen.value = true
}

function buildConfig(): Record<string, any> | null {
  if (useRawJson.value) {
    try {
      const parsed = JSON.parse(form.rawConfig || '{}')
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('bad')
      return parsed
    } catch {
      message.warning(t('配置必须是合法的 JSON 对象'))
      return null
    }
  }
  const out: Record<string, any> = { ...(editingId.value ? originalConfig.value : {}) }
  for (const field of fieldDefs.value) {
    const value = form.config[field.key]
    if (field.type === 'boolean') {
      out[field.key] = value === undefined ? field.default !== false : Boolean(value)
      continue
    }
    if (field.type === 'number') {
      if (value === undefined || value === null || value === '') {
        delete out[field.key]
        continue
      }
      const numeric = Number(value)
      if (!Number.isFinite(numeric)) {
        message.warning(t('「{label}」必须是有效数字', { label: field.label }))
        return null
      }
      if (field.key === 'port' && (!Number.isInteger(numeric) || numeric < 1 || numeric > 65535)) {
        message.warning(t('「{label}」必须是 {min}–{max} 的整数', { label: field.label, min: 1, max: 65535 }))
        return null
      }
      if (field.key === 'timeout_seconds' && (numeric < 1 || numeric > 300)) {
        message.warning(t('「{label}」必须在 {min}–{max} 之间', { label: field.label, min: 1, max: 300 }))
        return null
      }
      out[field.key] = numeric
      continue
    }
    if (value === undefined || value === null || value === '') {
      if (field.required) {
        message.warning(t('请填写「{label}」', { label: field.label }))
        return null
      }
      delete out[field.key]
      continue
    }
    if (field.type === 'password') {
      out[field.key] = String(value)
      continue
    }
    const trimmed = String(value).trim()
    if (!trimmed) {
      if (field.required) {
        message.warning(t('请填写「{label}」', { label: field.label }))
        return null
      }
      delete out[field.key]
      continue
    }
    out[field.key] = trimmed
  }
  return out
}

async function save() {
  if (saving.value) return
  const name = form.name.trim()
  if (!name) {
    message.warning(t('请填写存储名称'))
    return
  }
  const config = buildConfig()
  if (config === null) return
  saving.value = true
  try {
    if (editingId.value) {
      await api(`/admin/storages/${editingId.value}`, {
        method: 'PATCH',
        body: { name, config },
      })
      message.success(t('存储已更新'))
    } else {
      await api('/admin/storages', {
        method: 'POST',
        body: { pluginId: form.pluginId, name, config, enabled: true },
      })
      message.success(t('存储已创建，可在媒体库路径中选择它'))
    }
    modalOpen.value = false
    await load(true)
  } catch (e) {
    message.error(errorText(e))
  } finally {
    saving.value = false
  }
}

async function toggle(item: StorageItem) {
  if (busy.value) return
  busy.value = item.id
  try {
    await api(`/admin/storages/${item.id}`, { method: 'PATCH', body: { enabled: !item.enabled } })
    message.success(item.enabled ? t('已停用「{name}」', { name: item.name }) : t('已启用「{name}」', { name: item.name }))
    await load(true)
  } catch (e) {
    message.error(errorText(e))
  } finally {
    if (busy.value === item.id) busy.value = ''
  }
}

async function remove(item: StorageItem) {
  if (busy.value) return
  busy.value = item.id
  try {
    await api(`/admin/storages/${item.id}`, { method: 'DELETE' })
    message.success(t('已删除「{name}」', { name: item.name }))
    await load(true)
  } catch (e) {
    message.error(errorText(e))
  } finally {
    if (busy.value === item.id) busy.value = ''
  }
}
</script>

<template>
  <div class="admin-page">
    <div class="page-head">
      <div>
        <h1>{{ t('存储') }}</h1>
        <p>{{ t('本地磁盘与远程存储后端（WebDAV / SMB / 阿里云盘 / 115 / 夸克）。远程文件按需下载到本地缓存后再探测、刮削与播放。') }}</p>
      </div>
      <div class="page-head__actions">
        <n-button secondary :loading="loading" @click="load()"><template #icon><RefreshCw :size="15" /></template>{{ t('刷新') }}</n-button>
        <n-button type="primary" @click="openCreate"><template #icon><Plus :size="16" /></template>{{ t('新增存储') }}</n-button>
      </div>
    </div>

    <div v-if="refreshError" class="refresh-warning" role="status">
      <span>{{ t('刷新失败：{error}', { error: refreshError }) }}</span>
      <button class="link-btn" type="button" @click="load()">{{ t('重试') }}</button>
    </div>

    <div v-if="error" class="panel" style="text-align: center">
      <p style="margin-bottom: 10px">{{ error }}</p>
      <n-button @click="load()">{{ t('重试') }}</n-button>
    </div>

    <div v-else class="storage-grid">
      <article v-for="item in items" :key="item.id" class="storage-card">
        <header class="storage-card__head">
          <span class="storage-card__icon">
            <Database v-if="item.pluginId === 'local'" :size="21" />
            <Cloud v-else-if="item.pluginId === 'storage.cloud'" :size="21" />
            <HardDrive v-else :size="21" />
          </span>
          <div class="storage-card__title">
            <h3>{{ item.name }}</h3>
            <div class="storage-card__tags">
              <n-tag size="small" :bordered="false" :color="{ color: 'rgba(246,182,75,0.14)', textColor: '#ffd98f' }">
                {{ pluginLabel(item.pluginId) }}
              </n-tag>
              <n-tag v-if="item.builtin" size="small" :bordered="false" :color="{ color: 'rgba(91,140,255,0.14)', textColor: '#b9cdff' }">
                {{ t('内置') }}
              </n-tag>
              <n-tag size="small" :bordered="false" :color="item.enabled ? { color: 'rgba(62,207,142,0.14)', textColor: '#8ef0c4' } : { color: 'rgba(255,255,255,0.08)', textColor: '#9aa4b8' }">
                {{ item.enabled ? t('已启用') : t('已停用') }}
              </n-tag>
            </div>
          </div>
        </header>
        <p class="storage-card__summary mono">{{ configSummary(item) }}</p>
        <footer class="storage-card__foot">
          <n-button v-if="!item.builtin" size="small" secondary :loading="busy === item.id" @click="toggle(item)">
            {{ item.enabled ? t('停用') : t('启用') }}
          </n-button>
          <n-button size="small" secondary @click="openEdit(item)"><template #icon><SquarePen :size="14" /></template>{{ t('编辑') }}</n-button>
          <n-popconfirm v-if="!item.builtin" @positive-click="remove(item)">
            <template #trigger>
              <n-button size="small" quaternary type="error"><template #icon><Trash2 :size="14" /></template>{{ t('删除') }}</n-button>
            </template>
            {{ t('删除存储「{name}」？仅当没有媒体库路径或媒体文件引用时可删除，本地缓存文件不会被删除。', { name: item.name }) }}
          </n-popconfirm>
        </footer>
      </article>
    </div>

    <p class="storage-hint">
      <span>{{ t('远程存储凭据仅保存在本地数据库的存储配置中；SMB 支持 SMB2/3（smbprotocol），云盘需要填写你自有账号的 refresh_token / cookie。') }}</span>
    </p>

    <n-modal v-model:show="modalOpen" preset="card" :title="modalTitle" style="width: min(620px, 94vw)" :bordered="false">
      <n-form label-placement="top">
        <n-form-item :label="t('显示名称')">
          <n-input
            v-model:value="form.name"
            :placeholder="t('例如：家庭 NAS、阿里云盘电影')"
            :input-props="{ 'aria-label': t('显示名称') }"
            maxlength="120"
          />
        </n-form-item>
        <n-form-item :label="t('存储插件')">
          <n-select
            :value="form.pluginId"
            :options="editingId ? editPluginOptions : pluginOptions"
            :disabled="!!editingId"
            :input-props="{ 'aria-label': t('存储插件') }"
            @update:value="onPluginChange"
          />
        </n-form-item>
        <template v-if="!isLocal && !useRawJson">
          <n-form-item v-for="field in fieldDefs" :key="field.key" :label="field.label">
            <n-switch
              v-if="field.type === 'boolean'"
              v-model:value="form.config[field.key]"
              :aria-label="field.label"
            />
            <n-input-number
              v-else-if="field.type === 'number'"
              v-model:value="form.config[field.key]"
              style="width: 100%"
              :show-button="false"
              :input-props="{ 'aria-label': field.label }"
              :placeholder="field.placeholder"
            />
            <n-select
              v-else-if="field.type === 'select'"
              v-model:value="form.config[field.key]"
              :options="field.options || []"
              :input-props="{ 'aria-label': field.label }"
            />
            <n-input
              v-else
              v-model:value="form.config[field.key]"
              :type="field.type === 'password' ? 'password' : 'text'"
              show-password-on="click"
              :input-props="{ 'aria-label': field.label }"
              :placeholder="field.placeholder"
            />
          </n-form-item>
        </template>
        <n-form-item v-else-if="!isLocal" :label="t('配置（JSON）')">
          <n-input
            v-model:value="form.rawConfig"
            type="textarea"
            :autosize="{ minRows: 4, maxRows: 10 }"
            :input-props="{ 'aria-label': t('配置（JSON）') }"
            placeholder="{}"
          />
        </n-form-item>
        <p class="muted" style="font-size: 12.5px; margin-bottom: 4px">
          {{ t('创建后可在「媒体库」的目录路径中通过存储下拉框选择这个存储。远程路径填写相对于存储根目录的路径，例如') }} <code>/Movies</code> {{ t('或') }} <code>{{ t('电视剧') }}</code>{{ t('。') }}
        </p>
      </n-form>
      <template #footer>
        <div style="display: flex; justify-content: flex-end; gap: 8px">
          <n-button @click="modalOpen = false">{{ t('取消') }}</n-button>
          <n-button type="primary" :loading="saving" @click="save">{{ editingId ? t('保存修改') : t('创建存储') }}</n-button>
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
.storage-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(340px, 1fr));
  gap: 16px;
}
.storage-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 18px;
  border-radius: 18px;
  background: rgba(255, 255, 255, 0.035);
  border: 1px solid var(--sol-border);
  transition: border-color 0.2s, transform 0.25s var(--sol-ease-out);
}
.storage-card:hover {
  border-color: var(--sol-border-strong);
  transform: translateY(-2px);
}
.storage-card__head {
  display: flex;
  align-items: center;
  gap: 12px;
}
.storage-card__icon {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 46px;
  height: 46px;
  border-radius: 14px;
  color: var(--sol-gold);
  background: rgba(246, 182, 75, 0.1);
  border: 1px solid rgba(246, 182, 75, 0.22);
}
.storage-card__title h3 {
  font-size: 16px;
  font-weight: 700;
}
.storage-card__tags {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 5px;
}
.storage-card__summary {
  margin: 0;
  padding: 9px 12px;
  border-radius: 11px;
  background: rgba(0, 0, 0, 0.22);
  color: var(--sol-text-2);
  font-size: 12.5px;
  word-break: break-all;
}
.storage-card__foot {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: auto;
}
.storage-hint {
  margin-top: 18px;
  font-size: 12.5px;
  color: var(--sol-text-3);
  line-height: 1.7;
}
@media (max-width: 640px) {
  .storage-grid {
    grid-template-columns: 1fr;
  }
}
</style>
