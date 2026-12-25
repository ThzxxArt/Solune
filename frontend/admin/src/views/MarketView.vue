<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { NButton, NPopconfirm, NTag } from 'naive-ui'
import { Download, PackageCheck, RefreshCw, ShieldAlert, ShieldCheck, Store, Trash2, UploadCloud } from 'lucide-vue-next'
import { api, errorText } from '@/lib/api'
import { t } from '@/lib/i18n'
import { message } from '@/ui'

const plugins = ref<any[]>([])
const marketName = ref('')
const sources = ref<string[]>([])
const loading = ref(true)
const busy = ref('')
const error = ref('')
const refreshError = ref('')
const loaded = ref(false)

const installedCount = computed(() => plugins.value.filter((plugin) => plugin.installed).length)
const updatesCount = computed(() => plugins.value.filter((plugin) => plugin.updateAvailable).length)

let loadSeq = 0

async function load(refresh = false) {
  const seq = ++loadSeq
  loading.value = true
  error.value = ''
  try {
    const res = await api('/admin/market', { query: refresh ? { refresh: 'true' } : undefined })
    if (seq !== loadSeq) return
    marketName.value = res.name || ''
    sources.value = res.sources || []
    plugins.value = res.plugins || []
    refreshError.value = ''
    loaded.value = true
  } catch (e) {
    if (seq !== loadSeq) return
    const text = errorText(e)
    if (plugins.value.length) refreshError.value = text
    else {
      error.value = text
      loaded.value = true
    }
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

onMounted(() => void load())

async function install(plugin: any) {
  if (busy.value) return
  busy.value = `install:${plugin.id}`
  try {
    const res = await api('/admin/market/install', { method: 'POST', body: { pluginId: plugin.id } })
    if (res.ok) message.success(t('「{name}」v{version} 已安装并启用', { name: plugin.name || plugin.id, version: res.version }))
    else message.warning(t('已安装但启动失败：{error}', { error: res.error || t('未知错误') }))
    await load()
  } catch (e) {
    message.error(errorText(e))
  } finally {
    busy.value = ''
  }
}

async function update(plugin: any) {
  if (busy.value) return
  busy.value = `update:${plugin.id}`
  try {
    const res = await api('/admin/market/update', { method: 'POST', body: { pluginId: plugin.id } })
    if (res.ok) message.success(t('「{name}」已更新到 v{version}', { name: plugin.name || plugin.id, version: res.version }))
    else message.warning(t('已更新但启动失败：{error}', { error: res.error || t('未知错误') }))
    await load()
  } catch (e) {
    message.error(errorText(e))
  } finally {
    busy.value = ''
  }
}

async function uninstall(plugin: any) {
  if (busy.value) return
  busy.value = `uninstall:${plugin.id}`
  try {
    await api('/admin/market/uninstall', { method: 'POST', body: { pluginId: plugin.id } })
    message.success(t('已卸载「{name}」', { name: plugin.name || plugin.id }))
    await load()
  } catch (e) {
    message.error(errorText(e))
  } finally {
    busy.value = ''
  }
}
</script>

<template>
  <div class="admin-page">
    <div class="page-head">
      <div>
        <h1>{{ t('插件市场') }}</h1>
        <p>{{ t('从签名的插件索引发现、安装与更新扩展：校验 Ed25519 签名与 SHA-256，支持镜像回退；所有插件以落盘方式安装，可随时卸载。') }}</p>
      </div>
      <div class="page-head__actions">
        <n-button secondary :loading="loading" @click="load(true)">
          <template #icon><RefreshCw :size="15" /></template>{{ t('刷新索引') }}
        </n-button>
      </div>
    </div>

    <section class="market-meta panel">
      <div class="market-meta__title">
        <span class="market-meta__icon"><Store :size="18" /></span>
        <div>
          <strong>{{ marketName || t('插件市场') }}</strong>
          <small v-if="loading">{{ t('正在读取市场信息…') }}</small>
          <small v-else-if="error">{{ t('索引源不可用') }}</small>
          <small v-else-if="sources.length">{{ t('{sources} 个索引源 · 已安装 {installed} · 可更新 {updates}', { sources: sources.length, installed: installedCount, updates: updatesCount }) }}</small>
          <small v-else>{{ t('尚未配置索引源') }}</small>
        </div>
      </div>
      <div v-if="sources.length" class="market-sources">
        <code v-for="source in sources" :key="source">{{ source }}</code>
      </div>
    </section>

    <div v-if="refreshError" class="refresh-warning" role="status">
      <span>{{ t('刷新失败：{error}', { error: refreshError }) }}</span>
      <button class="link-btn" type="button" @click="load(true)">{{ t('重试') }}</button>
    </div>

    <section v-if="loading && !plugins.length" class="panel market-state">
      <span class="spinner"></span>
      <p>{{ t('正在获取插件市场索引…') }}</p>
    </section>

    <section v-else-if="error" class="panel market-state">
      <ShieldAlert :size="30" />
      <h3>{{ t('暂时无法访问插件市场') }}</h3>
      <p>{{ error }}</p>
      <p class="market-hint">{{ t('可通过环境变量') }} <code>SOLUNE_MARKET_URLS</code>{{ t('、') }}<code>SOLUNE_MARKET_MIRRORS</code> {{ t('与') }} <code>SOLUNE_MARKET_PUBLIC_KEY</code> {{ t('配置签名索引与镜像。') }}</p>
      <n-button type="primary" :loading="loading" @click="load(true)">{{ t('重试') }}</n-button>
    </section>

    <section v-else-if="!plugins.length" class="panel market-state">
      <Store :size="30" />
      <h3>{{ t('市场里还没有插件') }}</h3>
      <p>{{ t('索引源返回了空列表，稍后再来看看。') }}</p>
    </section>

    <div v-else class="market-grid">
      <article v-for="plugin in plugins" :key="plugin.id" class="market-card" :class="{ installed: plugin.installed }">
        <header class="market-card__head">
          <span class="market-card__icon">{{ plugin.icon || '🧩' }}</span>
          <div class="market-card__title">
            <strong>{{ plugin.name || plugin.id }}</strong>
            <small><code>{{ plugin.id }}</code> · v{{ plugin.version }}</small>
          </div>
          <n-tag v-if="plugin.updateAvailable" size="small" type="warning" :bordered="false">{{ t('可更新') }}</n-tag>
          <n-tag v-else-if="plugin.installed" size="small" type="success" :bordered="false">{{ t('已安装') }}</n-tag>
          <n-tag v-else size="small" :bordered="false">{{ t('未安装') }}</n-tag>
        </header>

        <p class="market-card__desc">{{ plugin.description || t('（没有描述）') }}</p>

        <div class="market-card__tags">
          <span v-for="kind in plugin.type || []" :key="kind" class="tag">{{ kind }}</span>
          <span v-if="plugin.authors?.length" class="muted">{{ plugin.authors.join(', ') }}</span>
          <span v-if="plugin.license" class="muted">· {{ plugin.license }}</span>
        </div>

        <div class="market-card__verify" :class="{ ok: plugin.signatureValid, bad: !plugin.signatureValid }">
          <ShieldCheck v-if="plugin.signatureValid" :size="14" />
          <ShieldAlert v-else :size="14" />
          <span v-if="plugin.signatureValid">{{ t('签名校验通过 · SHA-256 校验将在下载后执行') }}</span>
          <span v-else>{{ plugin.signatureError || t('签名无效') }}</span>
        </div>

        <footer class="market-card__foot">
          <div class="market-card__versions">
            <span v-if="plugin.installedVersion">{{ t('已安装 v{version}', { version: plugin.installedVersion }) }}</span>
            <span v-if="plugin.availableVersions?.length > 1" class="muted">{{ t('可选版本：{versions}', { versions: plugin.availableVersions.join(' / ') }) }}</span>
          </div>
          <div class="market-card__actions">
            <n-button
              v-if="!plugin.installed"
              type="primary"
              size="small"
              :disabled="!plugin.signatureValid || (!!busy && busy !== `install:${plugin.id}`)"
              :loading="busy === `install:${plugin.id}`"
              @click="install(plugin)"
            >
              <template #icon><Download :size="14" /></template>{{ t('安装') }}
            </n-button>
            <template v-else>
              <n-button
                v-if="plugin.updateAvailable && plugin.installedSource === 'data-dir'"
                type="primary"
                size="small"
                :disabled="!plugin.signatureValid || (!!busy && busy !== `update:${plugin.id}`)"
                :loading="busy === `update:${plugin.id}`"
                @click="update(plugin)"
              >
                <template #icon><UploadCloud :size="14" /></template>{{ t('更新到 v{version}', { version: plugin.version }) }}
              </n-button>
              <n-button
                v-else
                size="small"
                secondary
                disabled
                :title="plugin.installedSource !== 'data-dir' ? t('内置插件随 Solune 版本更新') : undefined"
              >
                <template #icon><PackageCheck :size="14" /></template>{{ plugin.updateAvailable && plugin.installedSource !== 'data-dir' ? t('内置插件随 Solune 版本更新') : t('已是最新') }}
              </n-button>
              <n-popconfirm @positive-click="uninstall(plugin)">
                <template #trigger>
                  <n-button
                    size="small"
                    quaternary
                    type="error"
                    :loading="busy === `uninstall:${plugin.id}`"
                    :disabled="plugin.installedSource !== 'data-dir' || (!!busy && busy !== `uninstall:${plugin.id}`)"
                    :title="plugin.installedSource !== 'data-dir' ? t('内置插件随 Solune 版本更新') : undefined"
                  >
                    <template #icon><Trash2 :size="14" /></template>{{ t('卸载') }}
                  </n-button>
                </template>
                {{ t('确定卸载「{name}」吗？卸载后可按需重新安装。', { name: plugin.name || plugin.id }) }}
              </n-popconfirm>
            </template>
          </div>
        </footer>
      </article>
    </div>
  </div>
</template>

<style scoped>
.refresh-warning {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
  padding: 10px 14px;
  border-radius: 13px;
  font-size: 12.5px;
  color: #ffd98f;
  background: rgba(246, 182, 75, 0.08);
  border: 1px solid rgba(246, 182, 75, 0.24);
}
.market-meta {
  padding: 16px 18px;
  margin-bottom: 16px;
  display: grid;
  gap: 10px;
}
.market-meta__title {
  display: flex;
  align-items: center;
  gap: 12px;
}
.market-meta__icon {
  width: 42px;
  height: 42px;
  border-radius: 14px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #1a1206;
  background: linear-gradient(135deg, #ffd27a, #f6b64b 55%, #8b6cff);
}
.market-meta__title strong {
  display: block;
  font-size: 15px;
}
.market-meta__title small {
  color: var(--sol-text-3);
  font-size: 12px;
}
.market-sources {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.market-sources code,
.market-card code {
  font-family: inherit;
  font-size: 11.5px;
  padding: 2px 8px;
  border-radius: 7px;
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid rgba(255, 255, 255, 0.08);
  color: var(--sol-gold-soft, #ffd98f);
}
.market-state {
  padding: 40px 24px;
  text-align: center;
  display: grid;
  justify-items: center;
  gap: 10px;
}
.market-state h3 {
  font-size: 17px;
}
.market-state p {
  font-size: 13px;
  color: var(--sol-text-2);
  max-width: 560px;
  line-height: 1.7;
}
.market-hint code {
  color: var(--sol-gold-soft, #ffd98f);
}
.market-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(330px, 1fr));
  gap: 14px;
}
.market-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px;
  border-radius: 18px;
  background: rgba(255, 255, 255, 0.035);
  border: 1px solid rgba(255, 255, 255, 0.09);
}
.market-card.installed {
  border-color: rgba(246, 182, 75, 0.32);
}
.market-card__head {
  display: flex;
  align-items: center;
  gap: 10px;
}
.market-card__icon {
  font-size: 24px;
  width: 42px;
  height: 42px;
  border-radius: 12px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: rgba(255, 255, 255, 0.05);
  flex-shrink: 0;
}
.market-card__title {
  flex: 1;
  min-width: 0;
}
.market-card__title strong {
  display: block;
  font-size: 14.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.market-card__title small {
  font-size: 11.5px;
  color: var(--sol-text-3);
}
.market-card__desc {
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--sol-text-2);
  flex: 1;
}
.market-card__tags {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 11.5px;
}
.market-card .tag {
  padding: 2px 8px;
  border-radius: 999px;
  background: rgba(139, 108, 255, 0.16);
  border: 1px solid rgba(139, 108, 255, 0.3);
  color: #d8ccff;
  font-size: 11px;
}
.market-card__verify {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  padding: 7px 10px;
  border-radius: 10px;
}
.market-card__verify.ok {
  color: #7fe3b6;
  background: rgba(62, 207, 142, 0.1);
}
.market-card__verify.bad {
  color: #ffb0b0;
  background: rgba(242, 109, 109, 0.12);
}
.market-card__foot {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-top: 10px;
  border-top: 1px solid rgba(255, 255, 255, 0.07);
}
.market-card__versions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 11.5px;
  color: var(--sol-text-2);
}
.market-card__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  justify-content: flex-end;
}
.muted {
  color: var(--sol-text-3);
}
.spinner {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  border: 3px solid rgba(255, 255, 255, 0.15);
  border-top-color: var(--sol-gold, #f6b64b);
  animation: spin 0.9s linear infinite;
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
