<script setup lang="ts">
import { computed, h, onMounted, reactive, ref } from 'vue'
import {
  NButton,
  NDataTable,
  NDrawer,
  NDrawerContent,
  NForm,
  NFormItem,
  NInput,
  NInputNumber,
  NSelect,
  NSwitch,
  NTag,
  type DataTableColumns,
} from 'naive-ui'
import { KeyRound, Puzzle, RefreshCw, RotateCw } from 'lucide-vue-next'
import { api, errorText } from '@/lib/api'
import { t } from '@/lib/i18n'
import { message } from '@/ui'

const items = ref<any[]>([])
const extensions = ref<any[]>([])
const kernelApi = ref('')
const loading = ref(true)
const error = ref('')
const refreshError = ref('')
const toggling = ref('')
const search = ref('')
const statusFilter = ref('all')
let loadSeq = 0

const filteredPlugins = computed(() => {
  const needle = search.value.trim().toLowerCase()
  return items.value.filter((plugin) => {
    if (statusFilter.value !== 'all' && plugin.status !== statusFilter.value) return false
    if (!needle) return true
    return [plugin.name, plugin.id, plugin.description]
      .filter(Boolean)
      .some((value) => String(value).toLowerCase().includes(needle))
  })
})

const statusOptions = computed(() => [
  { label: t('全部状态'), value: 'all' },
  { label: t('运行中'), value: 'running' },
  { label: t('已停用'), value: 'disabled' },
  { label: t('异常'), value: 'error' },
])

const drawerOpen = ref(false)
const configPlugin = ref<any>(null)
const configForm = reactive<Record<string, any>>({})
const configRaw = ref('{}')
const useRaw = ref(false)
const savingConfig = ref(false)
const configHomepage = computed(() => {
  const value = configPlugin.value?.homepage
  return typeof value === 'string' && /^https?:\/\//i.test(value) ? value : ''
})

const POINT_LABELS = computed<Record<string, string>>(() => ({
  'media.kind': t('媒体类型'),
  'filename.parser': t('文件名解析'),
  'metadata.provider': t('元数据刮削'),
  'transcode.profile': t('转码档位'),
  theme: t('主题'),
  'ui.slot': t('界面插槽'),
  'recommend.similar': t('推荐打分'),
  'metadata.merger': t('元数据合并'),
  'notification.channel': t('通知渠道'),
  'danmaku.provider': t('弹幕提供方'),
  'subtitle.provider': t('字幕搜索'),
  'subtitle.processor': t('字幕处理'),
  'search.assistant': t('AI 搜索助手'),
  'storage.backend': t('存储后端'),
  'player.enhancement': t('播放器增强'),
  'import.source': t('导入来源'),
  'search.indexer': t('搜索索引'),
  'auth.provider': t('认证提供方'),
  'cast.target': t('投屏目标'),
}))
function pointLabel(point: string): string {
  return POINT_LABELS.value[point] || point
}
function typeLabel(type: string): string {
  return ({ capability: t('能力声明'), code: t('代码'), ui: t('界面'), service: t('服务') } as any)[type] || type
}

async function load(silent = false) {
  const seq = ++loadSeq
  if (!silent) loading.value = true
  try {
    const res = await api('/admin/plugins')
    if (seq !== loadSeq) return
    items.value = res.items
    extensions.value = res.extensions
    kernelApi.value = res.kernelApi
    error.value = ''
    refreshError.value = ''
  } catch (e) {
    if (seq !== loadSeq) return
    const text = errorText(e)
    if (items.value.length) refreshError.value = text
    else error.value = text
    message.error(text)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}
onMounted(() => void load())

async function reloadPlugins() {
  if (loading.value || toggling.value) return
  const seq = ++loadSeq
  loading.value = true
  try {
    const res = await api('/admin/plugins/reload', { method: 'POST' })
    if (seq !== loadSeq) return
    items.value = res.items
    extensions.value = res.extensions
    error.value = ''
    refreshError.value = ''
    message.success(t('已重新扫描插件源'))
  } catch (e) {
    if (seq !== loadSeq) return
    const text = errorText(e)
    if (items.value.length) refreshError.value = text
    else error.value = text
    message.error(text)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

async function toggle(plugin: any) {
  if (toggling.value || loading.value) return
  toggling.value = plugin.id
  try {
    const action = plugin.enabled ? 'disable' : 'enable'
    const res = await api(`/admin/plugins/${plugin.id}/${action}`, { method: 'POST' })
    if (res.item?.status === 'error') message.error(t('插件启用失败：{error}', { error: res.item.error || t('未知错误') }))
    else message.success(plugin.enabled ? t('已停用「{name}」', { name: plugin.name }) : t('已启用「{name}」', { name: plugin.name }))
    await load(true)
  } catch (e) {
    message.error(errorText(e))
  } finally {
    toggling.value = ''
  }
}

async function restart(plugin: any) {
  if (toggling.value || loading.value) return
  toggling.value = plugin.id
  try {
    const res = await api(`/admin/plugins/${plugin.id}/restart`, { method: 'POST' })
    if (res?.item?.status === 'error') {
      message.error(t('插件重启失败：{error}', { error: res.item.error || t('未知错误') }))
    } else {
      message.success(t('已重启「{name}」', { name: plugin.name }))
    }
    await load(true)
  } catch (e) {
    message.error(errorText(e))
  } finally {
    toggling.value = ''
  }
}

const configFields = computed(() => {
  const plugin = configPlugin.value
  if (!plugin) return []
  const schema = plugin.configSchema || {}
  const keys = Array.from(new Set([...Object.keys(schema), ...Object.keys(plugin.config || {})]))
  return keys.map((key) => ({ key, label: schema[key]?.label || key, type: schema[key]?.type || 'text', placeholder: schema[key]?.placeholder || '' }))
})

function openConfig(plugin: any) {
  configPlugin.value = plugin
  const schema = plugin.configSchema || {}
  const keys = Array.from(new Set([...Object.keys(schema), ...Object.keys(plugin.config || {})]))
  for (const key of Object.keys(configForm)) delete configForm[key]
  for (const key of keys) {
    const type = schema[key]?.type
    const value = plugin.config?.[key]
    configForm[key] =
      value !== undefined && value !== null
        ? value
        : type === 'number'
          ? null
          : (schema[key]?.default ?? (type === 'boolean' ? false : ''))
  }
  useRaw.value = Object.keys(schema).length === 0
  configRaw.value = JSON.stringify(plugin.config || {}, null, 2)
  drawerOpen.value = true
}

async function saveConfig() {
  if (savingConfig.value) return
  const plugin = configPlugin.value
  if (!plugin) return
  let config: Record<string, any>
  if (useRaw.value) {
    let parsed: any
    try {
      parsed = JSON.parse(configRaw.value || '{}')
    } catch {
      message.error(t('JSON 格式不正确'))
      return
    }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      message.error(t('配置必须是合法的 JSON 对象'))
      return
    }
    config = parsed
  } else {
    config = {}
    for (const field of configFields.value) {
      const value = configForm[field.key]
      if (value === undefined) continue
      if (
        field.type === 'number' &&
        (value === '' || value === null || value === undefined || Number.isNaN(value))
      ) {
        continue
      }
      config[field.key] = value
    }
  }
  savingConfig.value = true
  try {
    const res = await api(`/admin/plugins/${plugin.id}/config`, { method: 'PUT', body: { config } })
    if (res.item?.status === 'error') {
      message.error(
        t('配置已保存，但插件重启失败：{error}', { error: res.item.error || t('未知错误') }),
      )
    } else {
      message.success(res.item?.status === 'running' ? t('配置已保存，插件已热重启') : t('配置已保存'))
    }
    drawerOpen.value = false
    await load(true)
  } catch (e) {
    message.error(errorText(e))
  } finally {
    savingConfig.value = false
  }
}

function statusType(plugin: any): 'success' | 'warning' | 'error' | 'default' {
  if (plugin.status === 'running') return 'success'
  if (plugin.status === 'error') return 'error'
  if (plugin.status === 'disabled') return 'default'
  return 'warning'
}
function statusLabel(plugin: any): string {
  return ({ running: t('运行中'), disabled: t('已停用'), error: t('异常') } as any)[plugin.status] || plugin.status
}
function permList(plugin: any): string[] {
  const out: string[] = []
  for (const [key, value] of Object.entries(plugin.permissions || {})) {
    const text = Array.isArray(value) ? value.join(', ') : String(value)
    out.push(`${key}: ${text}`)
  }
  return out
}

const extColumns = computed<DataTableColumns<any>>(() => [
  { title: t('扩展点'), key: 'point', width: 190, render: (row) => h('div', [h('strong', pointLabel(row.point)), h('div', { style: 'font-size:11.5px;color:rgba(244,245,248,.45)' }, row.point)]) },
  { title: t('名称'), key: 'name', width: 170 },
  { title: t('提供插件'), key: 'pluginId', width: 170, render: (row) => h('code', row.pluginId) },
  { title: t('优先级'), key: 'priority', width: 80 },
  { title: t('实现'), key: 'hasImpl', width: 90, render: (row) => h(NTag, { size: 'small', bordered: false, type: row.hasImpl ? 'success' : 'default' }, { default: () => (row.hasImpl ? t('代码') : t('声明')) }) },
  { title: t('元数据'), key: 'meta', ellipsis: { tooltip: true }, render: (row) => JSON.stringify(row.meta) },
])
</script>

<template>
  <div class="admin-page">
    <div class="page-head">
      <div>
        <h1>{{ t('插件中心') }}</h1>
        <p>{{ t('内核 API') }} <code>{{ kernelApi || '1.0' }}</code> {{ t('· 每个官方功能也是插件：媒体类型、刮削源、转码档位、主题与首页模块。当前共 {count} 个扩展实现。', { count: extensions.length }) }}</p>
      </div>
      <div class="page-head__actions">
        <n-button secondary :loading="loading" @click="load()"><template #icon><RefreshCw :size="15" /></template>{{ t('刷新') }}</n-button>
        <n-button secondary @click="reloadPlugins"><template #icon><RotateCw :size="15" /></template>{{ t('重新扫描插件源') }}</n-button>
      </div>
    </div>

    <div v-if="error && !items.length" class="panel plugins-error">
      <p>{{ t('加载失败：{error}', { error }) }}</p>
      <n-button type="primary" @click="load()">{{ t('重试') }}</n-button>
    </div>

    <template v-else>
      <div v-if="refreshError" class="refresh-warning" role="status">
        <span>{{ t('刷新失败：{error}', { error: refreshError }) }}</span>
        <button class="link-btn" type="button" @click="load()">{{ t('重试') }}</button>
      </div>

      <div v-if="loading && !items.length" class="panel plugins-loading" role="status">
        <span class="spinner"></span>
        <p class="muted">{{ t('正在加载…') }}</p>
      </div>

      <template v-if="!loading || items.length">
        <div class="filters panel">
          <n-input
            v-model:value="search"
            :placeholder="t('搜索插件名称、ID 或描述…')"
            :input-props="{ 'aria-label': t('搜索插件名称、ID 或描述…') }"
            clearable
            style="max-width: 300px"
          />
          <n-select
            v-model:value="statusFilter"
            :options="statusOptions"
            style="width: 150px"
            :input-props="{ 'aria-label': t('状态') }"
          />
          <span class="muted" style="margin-left: auto; font-size: 12.5px">{{ t('显示 {shown} / {total} 个插件', { shown: filteredPlugins.length, total: items.length }) }}</span>
        </div>

        <div v-if="!filteredPlugins.length && items.length" class="panel" style="text-align: center; padding: 34px">
          <p class="muted">{{ t('没有匹配的插件') }}</p>
        </div>

        <div class="plugin-grid">
          <article v-for="plugin in filteredPlugins" :key="plugin.id" class="plugin-card" :class="{ error: plugin.status === 'error', disabled: !plugin.enabled }">
        <header class="plugin-card__head">
          <span class="plugin-card__icon">{{ plugin.icon || '🧩' }}</span>
          <div class="plugin-card__title">
            <h3>{{ plugin.name }}</h3>
            <p>
              <code>{{ plugin.id }}</code>
              <span class="dot">·</span> v{{ plugin.version }}
              <span class="dot">·</span> {{ plugin.source === 'builtin' ? t('官方预装') : t('落盘插件') }}
            </p>
          </div>
          <n-switch
            :value="plugin.enabled"
            :loading="toggling === plugin.id"
            :disabled="!!toggling && toggling !== plugin.id"
            :aria-label="t('插件开关：{name}', { name: plugin.name })"
            size="small"
            @update:value="toggle(plugin)"
          />
        </header>

        <p class="plugin-card__desc">{{ plugin.description || t('（没有描述）') }}</p>

        <div class="plugin-card__tags">
          <n-tag size="small" :bordered="false" :type="statusType(plugin)">{{ statusLabel(plugin) }}</n-tag>
          <n-tag v-for="cap in plugin.capabilities" :key="`${cap.point}:${cap.name}`" size="small" :bordered="false" type="info">
            {{ pointLabel(cap.point) }} · {{ cap.name }}
          </n-tag>
          <n-tag v-for="type in plugin.type" :key="type" size="small" :bordered="false">{{ typeLabel(type) }}</n-tag>
        </div>

        <div v-if="plugin.error" class="plugin-card__error">{{ plugin.error }}</div>

        <div v-if="permList(plugin).length" class="plugin-card__perms">
          <span class="plugin-card__perms-title"><KeyRound :size="12" /> {{ t('权限声明') }}</span>
          <code v-for="perm in permList(plugin)" :key="perm">{{ perm }}</code>
        </div>

        <footer class="plugin-card__foot">
          <n-button size="small" secondary @click="openConfig(plugin)"><template #icon><Puzzle :size="14" /></template>{{ t('配置') }}</n-button>
          <n-button size="small" quaternary :disabled="!plugin.enabled || (!!toggling && toggling !== plugin.id)" :loading="toggling === plugin.id" @click="restart(plugin)">{{ t('重启') }}</n-button>
          <span class="plugin-card__authors">{{ (plugin.authors || []).join(', ') }} · {{ plugin.license }}</span>
        </footer>
      </article>
    </div>

      <section class="panel" style="padding: 14px 10px 8px">
        <div class="panel__title" style="padding: 0 10px">
          <span>{{ t('扩展点注册表') }}</span>
          <small>{{ t('内核通过扩展点认识所有能力，插件之间从不直接依赖') }}</small>
        </div>
        <n-data-table :columns="extColumns" :data="extensions" :bordered="false" :max-height="420" :row-key="(row: any) => `${row.point}:${row.name}:${row.pluginId}`" size="small" />
      </section>
      </template>
    </template>

    <n-drawer v-model:show="drawerOpen" :width="460" placement="right">
      <n-drawer-content :title="t('配置 · {name}', { name: configPlugin?.name || '' })" closable>
        <template v-if="configPlugin">
          <p class="muted" style="font-size: 12.5px; margin-bottom: 14px">
            {{ t('保存后插件会被热重启，无需重启 Solune 服务。敏感字段仅保存在本地数据库中。') }}
          </p>
          <n-form v-if="!useRaw" label-placement="top">
            <n-form-item v-for="field in configFields" :key="field.key" :label="field.label">
              <n-switch
                v-if="field.type === 'boolean'"
                v-model:value="configForm[field.key]"
                :aria-label="field.label"
              />
              <n-input-number
                v-else-if="field.type === 'number'"
                v-model:value="configForm[field.key]"
                :show-button="false"
                :input-props="{ 'aria-label': field.label }"
                style="width: 100%"
              />
              <n-input
                v-else
                v-model:value="configForm[field.key]"
                :type="field.type === 'password' ? 'password' : 'text'"
                :show-password-on="field.type === 'password' ? 'click' : undefined"
                :input-props="{ 'aria-label': field.label }"
                :placeholder="field.placeholder"
              />
            </n-form-item>
          </n-form>
          <template v-else>
            <p class="muted" style="font-size: 12.5px; margin-bottom: 8px">{{ t('该插件没有声明配置 Schema，可直接编辑 JSON 配置：') }}</p>
            <n-input
              v-model:value="configRaw"
              type="textarea"
              :autosize="{ minRows: 8, maxRows: 18 }"
              :input-props="{ 'aria-label': t('JSON 配置') }"
              class="mono"
            />
          </template>
          <div v-if="configHomepage" style="margin-top: 16px; font-size: 12.5px">
            <span class="muted">{{ t('主页：') }}</span><a :href="configHomepage" target="_blank" rel="noreferrer" style="color: var(--sol-gold-soft)">{{ configHomepage }}</a>
          </div>
        </template>
        <template #footer>
          <div style="display: flex; gap: 8px; justify-content: flex-end; width: 100%">
            <n-button @click="drawerOpen = false">{{ t('取消') }}</n-button>
            <n-button type="primary" :loading="savingConfig" @click="saveConfig">{{ t('保存配置') }}</n-button>
          </div>
        </template>
      </n-drawer-content>
    </n-drawer>
  </div>
</template>

<style scoped>
.plugins-error {
  display: grid;
  justify-items: center;
  gap: 10px;
  padding: 30px 20px;
  text-align: center;
}
.plugins-loading {
  display: grid;
  justify-items: center;
  gap: 10px;
  padding: 34px 20px;
  text-align: center;
}
.spinner {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  border: 3px solid rgba(255, 255, 255, 0.15);
  border-top-color: var(--sol-gold, #f6b64b);
  animation: plugins-spin 0.9s linear infinite;
}
@keyframes plugins-spin {
  to {
    transform: rotate(360deg);
  }
}
.refresh-warning {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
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
.filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  padding: 14px 16px;
}
.plugin-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(380px, 1fr));
  gap: 14px;
}
.plugin-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 18px;
  border-radius: 18px;
  background: rgba(255, 255, 255, 0.035);
  border: 1px solid var(--sol-border);
  transition: border-color 0.2s, transform 0.25s var(--sol-ease-out);
}
.plugin-card:hover {
  border-color: var(--sol-border-strong);
  transform: translateY(-2px);
}
.plugin-card.disabled {
  opacity: 0.72;
}
.plugin-card.error {
  border-color: rgba(242, 109, 109, 0.45);
}
.plugin-card__head {
  display: flex;
  align-items: center;
  gap: 12px;
}
.plugin-card__icon {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  border-radius: 13px;
  font-size: 21px;
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid var(--sol-border);
}
.plugin-card__title {
  flex: 1;
  min-width: 0;
}
.plugin-card__title h3 {
  font-size: 15.5px;
  font-weight: 700;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.plugin-card__title p {
  margin-top: 2px;
  font-size: 11.5px;
  color: var(--sol-text-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.plugin-card__title code {
  background: rgba(255, 255, 255, 0.06);
  color: var(--sol-text-2);
  font-size: 11px;
  padding: 1px 5px;
}
.plugin-card__desc {
  font-size: 13px;
  line-height: 1.72;
  color: var(--sol-text-2);
  min-height: 44px;
}
.plugin-card__tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.plugin-card__error {
  padding: 9px 11px;
  border-radius: 10px;
  font-size: 12px;
  line-height: 1.6;
  color: #ffb3b3;
  background: rgba(242, 109, 109, 0.1);
  border: 1px solid rgba(242, 109, 109, 0.28);
  word-break: break-word;
}
.plugin-card__perms {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.plugin-card__perms-title {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11.5px;
  color: var(--sol-text-3);
}
.plugin-card__perms code {
  font-size: 11px;
  background: rgba(0, 0, 0, 0.24);
  color: var(--sol-text-3);
}
.plugin-card__foot {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: auto;
  padding-top: 10px;
  border-top: 1px solid rgba(255, 255, 255, 0.06);
}
.plugin-card__authors {
  margin-left: auto;
  font-size: 11.5px;
  color: var(--sol-text-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
@media (max-width: 640px) {
  .plugin-grid {
    grid-template-columns: 1fr;
  }
}
</style>
