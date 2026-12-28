<script setup lang="ts">
import { computed, h, onMounted, ref } from 'vue'
import { NButton, NDataTable, NTag, type DataTableColumns } from 'naive-ui'
import { Activity, CheckCircle2, Database, FolderCog, KeyRound, RefreshCw, ScrollText, Server, XCircle } from 'lucide-vue-next'
import { api, errorText } from '@/lib/api'
import { localizedDate, t } from '@/lib/i18n'
import { message } from '@/ui'

const system = ref<any>(null)
const loading = ref(true)
const error = ref('')
const logs = ref<any[]>([])
const logsTotal = ref(0)
const logsPage = ref(1)
const logsPageSize = 15
const logsLoading = ref(false)
const logsError = ref('')
let logsSeq = 0
let systemSeq = 0

async function loadSystem() {
  const seq = ++systemSeq
  loading.value = true
  error.value = ''
  try {
    const data = await api('/admin/system')
    if (seq === systemSeq) system.value = data
  } catch (e) {
    if (seq !== systemSeq) return
    const text = errorText(e)
    if (!system.value) error.value = text
    message.error(text)
  } finally {
    if (seq === systemSeq) loading.value = false
  }
}

async function loadLogs(silent = false, targetPage = logsPage.value) {
  const seq = ++logsSeq
  if (!silent) logsLoading.value = true
  logsError.value = ''
  try {
    const res = await api('/admin/audit-logs', {
      query: { page: targetPage, page_size: logsPageSize },
    })
    if (seq !== logsSeq) return
    logs.value = res.items
    logsTotal.value = res.total
    logsPage.value = targetPage
    logsError.value = ''
  } catch (e) {
    if (seq !== logsSeq) return
    const text = errorText(e)
    logsError.value = text
    if (!silent) message.error(text)
  } finally {
    if (seq === logsSeq) logsLoading.value = false
  }
}

async function refreshAll() {
  await Promise.all([loadSystem(), loadLogs()])
}

onMounted(() => {
  void loadSystem()
  void loadLogs()
})

function formatSize(bytes?: number | null): string {
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  const exp = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)))
  return `${(bytes / 1024 ** exp).toFixed(1)} ${units[exp]}`
}
function sandboxText(info: any): string {
  if (!info) return '—'
  if (info.bubblewrap) return t('Bubblewrap · 命名空间隔离 + 只读只挂载 / 网络按权限开放')
  if (info.rlimit) return t('POSIX 资源限制 + no_new_privs + 最小环境变量')
  return t('最小环境变量（当前平台无 POSIX rlimit）')
}

function fmt(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '—' : localizedDate(date) || '—'
}

const logColumns = computed<DataTableColumns<any>>(() => [
  { title: t('时间'), key: 'createdAt', width: 170, render: (row) => fmt(row.createdAt) },
  { title: t('操作者'), key: 'actorName', width: 120, render: (row) => row.actorName || '—' },
  { title: t('动作'), key: 'action', width: 170, render: (row) => h('code', row.action) },
  { title: t('对象'), key: 'target', width: 180, render: (row) => row.target || '—' },
  { title: 'IP', key: 'ip', width: 130, render: (row) => row.ip || '—' },
  { title: t('详情'), key: 'detail', ellipsis: { tooltip: true }, render: (row) => JSON.stringify(row.detail || {}) },
])
</script>

<template>
  <div class="admin-page">
    <div class="page-head">
      <div>
        <h1>{{ t('系统') }}</h1>
        <p>{{ t('运行环境、内核扩展能力与审计日志。系统会话中的每一次管理操作都会留下记录。') }}</p>
      </div>
      <div class="page-head__actions">
        <n-button secondary :loading="loading" @click="refreshAll"><template #icon><RefreshCw :size="15" /></template>{{ t('刷新') }}</n-button>
      </div>
    </div>

    <div v-if="error && !system" class="panel sys-error" style="text-align: center">
      <p style="margin-bottom: 10px">{{ error }}</p>
      <n-button @click="loadSystem">{{ t('重试') }}</n-button>
    </div>

    <div v-if="system" class="sys-grid">
      <section class="panel">
        <div class="panel__title"><span><Server :size="16" /> {{ t('版本与运行环境') }}</span></div>
        <dl class="kv">
          <div><dt>Solune</dt><dd>v{{ system.version }}</dd></div>
          <div><dt>{{ t('插件契约（内核 API）') }}</dt><dd>{{ system.kernelApi }}</dd></div>
          <div><dt>Python</dt><dd>{{ system.python }} · {{ system.platform }}</dd></div>
          <div><dt>{{ t('数据库') }}</dt><dd>{{ system.dbUrl }}</dd></div>
          <div><dt>{{ t('数据目录') }}</dt><dd class="mono">{{ system.dataDir }}</dd></div>
          <div><dt>{{ t('转码临时目录') }}</dt><dd class="mono">{{ system.transcodeDir }}</dd></div>
        </dl>
      </section>

      <section class="panel">
        <div class="panel__title"><span><CheckCircle2 :size="16" /> {{ t('能力自检') }}</span></div>
        <ul class="checks">
          <li>
            <span>ffmpeg / ffprobe</span>
            <span v-if="system.ffmpeg" class="ok"><CheckCircle2 :size="15" /> {{ t('可用') }}</span>
            <span v-else class="bad"><XCircle :size="15" /> {{ t('不可用（探测与转码受限）') }}</span>
          </li>
          <li v-if="system.hardware">
            <span>{{ t('转码编码器') }}</span>
            <span class="val">
              {{ system.hardware.name }}
              <template v-if="system.hardware.availableEncoders?.length">
                · <span class="muted">{{ t('已探测 {encoders}', { encoders: system.hardware.availableEncoders.join(t('、')) }) }}</span>
              </template>
            </span>
          </li>
          <li v-if="system.pluginSandbox">
            <span>{{ t('插件进程沙箱') }}</span>
            <span class="val">{{ sandboxText(system.pluginSandbox) }}</span>
          </li>
          <li v-if="system.transcode">
            <span>{{ t('转码并发槽位') }}</span>
            <span class="val">{{ t('{active} / {max} 使用中 · 排队 {queued}', { active: system.transcode.active, max: system.transcode.maxConcurrent, queued: system.transcode.queued }) }}</span>
          </li>
          <li><span>{{ t('运行中的插件') }}</span><span class="val">{{ system.plugins.running }} / {{ system.plugins.total }}</span></li>
          <li><span><Database :size="13" /> {{ t('图片与缩略图缓存') }}</span><span class="val">{{ formatSize(system.imageCacheBytes) }}</span></li>
          <li><span><FolderCog :size="13" /> {{ t('已注册任务类型') }}</span><span class="val">{{ system.jobTypes.join(t('、')) || '—' }}</span></li>
        </ul>
      </section>

      <section v-if="system.transcode" class="panel sys-span-2">
        <div class="panel__title">
          <span><Activity :size="16" /> {{ t('实时转码会话与编码器负载') }}</span>
          <small>{{ t('并发上限 {max} · 按会话统计 CPU 时间与分片输出', { max: system.transcode.maxConcurrent }) }}</small>
        </div>
        <div v-if="system.transcode.sessions?.length" class="transcode-sessions">
          <div v-for="session in system.transcode.sessions" :key="session.sessionId" class="transcode-session">
            <span class="transcode-state" :class="session.state">{{ session.state === 'queued' ? t('排队中') : t('转码中') }}</span>
            <div>
              <strong>{{ session.encoder || '—' }} · {{ session.mode }}</strong>
              <small class="mono">{{ session.sessionId.slice(0, 8) }} · {{ session.profileId || 'auto' }}</small>
            </div>
            <dl>
              <div><dt>CPU</dt><dd>{{ session.cpuSeconds == null ? '—' : `${session.cpuSeconds}s` }}</dd></div>
              <div><dt>{{ t('分片') }}</dt><dd>{{ session.segments }}</dd></div>
              <div><dt>{{ t('输出') }}</dt><dd>{{ formatSize(session.bytes) }}</dd></div>
              <div><dt>{{ t('时长') }}</dt><dd>{{ session.elapsedSeconds }}s</dd></div>
            </dl>
          </div>
        </div>
        <p v-else class="muted" style="margin: 0">{{ t('当前没有活跃的转码会话；直链播放不会占用转码槽位。') }}</p>
      </section>

      <section class="panel sys-span-2">
        <div class="panel__title"><span><KeyRound :size="16" /> {{ t('内核扩展点') }}</span><small>{{ t('{count} 个扩展点正在被插件使用', { count: system.extensionPoints.length }) }}</small></div>
        <div class="points">
          <code v-for="point in system.extensionPoints" :key="point">{{ point }}</code>
        </div>
      </section>
    </div>

    <section class="panel" style="padding: 14px 10px 12px">
      <div class="panel__title" style="padding: 0 10px">
        <span><ScrollText :size="16" /> {{ t('审计日志') }}</span>
        <small>{{ t('共 {total} 条', { total: logsTotal }) }}</small>
      </div>
      <div v-if="logsError" class="logs-error" role="alert">
        <span>{{ t('日志加载失败：{error}', { error: logsError }) }}</span>
        <n-button size="tiny" secondary @click="loadLogs()">{{ t('重试') }}</n-button>
      </div>
      <n-data-table :columns="logColumns" :data="logs" :loading="logsLoading" :bordered="false" :scroll-x="960" :row-key="(row: any) => row.id" size="small" />
      <div class="pager">
        <n-button size="small" secondary :disabled="logsLoading || logsPage <= 1" @click="loadLogs(false, logsPage - 1)">{{ t('上一页') }}</n-button>
        <span class="muted">{{ t('第 {page} / {pages} 页', { page: logsPage, pages: Math.max(1, Math.ceil(logsTotal / logsPageSize)) }) }}</span>
        <n-button size="small" secondary :disabled="logsLoading || logsPage >= Math.ceil(logsTotal / logsPageSize)" @click="loadLogs(false, logsPage + 1)">{{ t('下一页') }}</n-button>
      </div>
    </section>
  </div>
</template>

<style scoped>
.sys-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
.sys-span-2 {
  grid-column: span 2;
}
.panel__title span {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.panel__title svg {
  color: var(--sol-gold);
}
.kv {
  display: grid;
  grid-template-columns: 1fr;
  gap: 10px;
  margin: 0;
}
.kv div {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 16px;
  font-size: 13px;
}
.kv dt {
  color: var(--sol-text-3);
  flex-shrink: 0;
}
.kv dd {
  margin: 0;
  text-align: right;
  overflow-wrap: anywhere;
  font-weight: 500;
}
.checks {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 12px;
}
.checks li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 13px;
  color: var(--sol-text-2);
}
.checks li > span:first-child {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--sol-text-3);
  flex-shrink: 0;
}
.checks .ok {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--sol-success);
  font-weight: 600;
}
.checks .bad {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--sol-danger);
}
.checks .val {
  text-align: right;
  overflow-wrap: anywhere;
}
.points {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.points code {
  padding: 4px 10px;
  border-radius: 9px;
  background: rgba(91, 140, 255, 0.1);
  border: 1px solid rgba(91, 140, 255, 0.2);
  color: #a9c4ff;
  font-size: 12px;
}
.pager {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 12px;
  padding: 12px 10px 0;
  font-size: 12.5px;
}
.logs-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin: 0 10px 10px;
  padding: 9px 12px;
  border-radius: 11px;
  font-size: 12.5px;
  color: #ffb3b3;
  background: rgba(242, 109, 109, 0.1);
  border: 1px solid rgba(242, 109, 109, 0.28);
}
.transcode-sessions {
  display: grid;
  gap: 10px;
}
.transcode-session {
  display: grid;
  grid-template-columns: auto minmax(160px, 1fr) auto;
  align-items: center;
  gap: 14px;
  padding: 10px 12px;
  border-radius: 13px;
  background: rgba(255, 255, 255, 0.035);
  border: 1px solid var(--sol-border);
}
.transcode-session strong {
  display: block;
  font-size: 13px;
}
.transcode-session small {
  display: block;
  margin-top: 3px;
  color: var(--sol-text-3);
  font-size: 11px;
}
.transcode-session dl {
  display: flex;
  gap: 16px;
  margin: 0;
}
.transcode-session dt {
  font-size: 10px;
  color: var(--sol-text-3);
  text-transform: uppercase;
}
.transcode-session dd {
  margin: 2px 0 0;
  font-size: 12.5px;
  font-weight: 600;
}
.transcode-state {
  padding: 3px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  color: #8ef0c4;
  background: rgba(62, 207, 142, 0.14);
}
.transcode-state.queued {
  color: #ffd98f;
  background: rgba(246, 182, 75, 0.14);
}
@media (max-width: 900px) {
  .sys-grid {
    grid-template-columns: 1fr;
  }
  .sys-span-2 {
    grid-column: auto;
  }
  .transcode-session {
    grid-template-columns: 1fr;
  }
  .transcode-session dl {
    flex-wrap: wrap;
  }
}
</style>
