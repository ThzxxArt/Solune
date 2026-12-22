<script setup lang="ts">
import { h, onMounted, ref } from 'vue'
import { NButton, NDataTable, NTag, type DataTableColumns } from 'naive-ui'
import { CheckCircle2, Database, FolderCog, KeyRound, RefreshCw, ScrollText, Server, XCircle } from 'lucide-vue-next'
import { api, errorText } from '@/lib/api'
import { message } from '@/ui'

const system = ref<any>(null)
const loading = ref(true)
const logs = ref<any[]>([])
const logsTotal = ref(0)
const logsPage = ref(1)
const logsPageSize = 15
const logsLoading = ref(false)

async function loadSystem() {
  loading.value = true
  try {
    system.value = await api('/admin/system')
  } catch (e) {
    message.error(errorText(e))
  } finally {
    loading.value = false
  }
}

async function loadLogs(silent = false) {
  if (!silent) logsLoading.value = true
  try {
    const res = await api('/admin/audit-logs', { query: { page: logsPage.value, page_size: logsPageSize } })
    logs.value = res.items
    logsTotal.value = res.total
  } catch (e) {
    if (!silent) message.error(errorText(e))
  } finally {
    logsLoading.value = false
  }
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
function fmt(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString('zh-CN', { hour12: false })
}

const logColumns: DataTableColumns<any> = [
  { title: '时间', key: 'createdAt', width: 170, render: (row) => fmt(row.createdAt) },
  { title: '操作者', key: 'actorName', width: 120, render: (row) => row.actorName || '—' },
  { title: '动作', key: 'action', width: 170, render: (row) => h('code', row.action) },
  { title: '对象', key: 'target', width: 180, render: (row) => row.target || '—' },
  { title: 'IP', key: 'ip', width: 130, render: (row) => row.ip || '—' },
  { title: '详情', key: 'detail', ellipsis: { tooltip: true }, render: (row) => JSON.stringify(row.detail || {}) },
]
</script>

<template>
  <div class="admin-page">
    <div class="page-head">
      <div>
        <h1>系统</h1>
        <p>运行环境、内核扩展能力与审计日志。系统会话中的每一次管理操作都会留下记录。</p>
      </div>
      <div class="page-head__actions">
        <n-button secondary :loading="loading" @click="loadSystem"><template #icon><RefreshCw :size="15" /></template>刷新</n-button>
      </div>
    </div>

    <div v-if="system" class="sys-grid">
      <section class="panel">
        <div class="panel__title"><span><Server :size="16" /> 版本与运行环境</span></div>
        <dl class="kv">
          <div><dt>Solune</dt><dd>v{{ system.version }}</dd></div>
          <div><dt>插件契约（内核 API）</dt><dd>{{ system.kernelApi }}</dd></div>
          <div><dt>Python</dt><dd>{{ system.python }} · {{ system.platform }}</dd></div>
          <div><dt>数据库</dt><dd>{{ system.dbUrl }}</dd></div>
          <div><dt>数据目录</dt><dd class="mono">{{ system.dataDir }}</dd></div>
          <div><dt>转码临时目录</dt><dd class="mono">{{ system.transcodeDir }}</dd></div>
        </dl>
      </section>

      <section class="panel">
        <div class="panel__title"><span><CheckCircle2 :size="16" /> 能力自检</span></div>
        <ul class="checks">
          <li>
            <span>ffmpeg / ffprobe</span>
            <span v-if="system.ffmpeg" class="ok"><CheckCircle2 :size="15" /> 可用</span>
            <span v-else class="bad"><XCircle :size="15" /> 不可用（探测与转码受限）</span>
          </li>
          <li v-if="system.hardware">
            <span>转码编码器</span>
            <span class="val">
              {{ system.hardware.name }}
              <template v-if="system.hardware.availableEncoders?.length">
                · <span class="muted">已探测 {{ system.hardware.availableEncoders.join('、') }}</span>
              </template>
            </span>
          </li>
          <li><span>运行中的插件</span><span class="val">{{ system.plugins.running }} / {{ system.plugins.total }}</span></li>
          <li><span><Database :size="13" /> 图片与缩略图缓存</span><span class="val">{{ formatSize(system.imageCacheBytes) }}</span></li>
          <li><span><FolderCog :size="13" /> 已注册任务类型</span><span class="val">{{ system.jobTypes.join('、') || '—' }}</span></li>
        </ul>
      </section>

      <section class="panel sys-span-2">
        <div class="panel__title"><span><KeyRound :size="16" /> 内核扩展点</span><small>{{ system.extensionPoints.length }} 个扩展点正在被插件使用</small></div>
        <div class="points">
          <code v-for="point in system.extensionPoints" :key="point">{{ point }}</code>
        </div>
      </section>
    </div>

    <section class="panel" style="padding: 14px 10px 12px">
      <div class="panel__title" style="padding: 0 10px">
        <span><ScrollText :size="16" /> 审计日志</span>
        <small>共 {{ logsTotal }} 条</small>
      </div>
      <n-data-table :columns="logColumns" :data="logs" :loading="logsLoading" :bordered="false" :scroll-x="960" :row-key="(row: any) => row.id" size="small" />
      <div class="pager">
        <n-button size="small" secondary :disabled="logsPage <= 1" @click="logsPage--; loadLogs()">上一页</n-button>
        <span class="muted">第 {{ logsPage }} / {{ Math.max(1, Math.ceil(logsTotal / logsPageSize)) }} 页</span>
        <n-button size="small" secondary :disabled="logsPage >= Math.ceil(logsTotal / logsPageSize)" @click="logsPage++; loadLogs()">下一页</n-button>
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
@media (max-width: 900px) {
  .sys-grid {
    grid-template-columns: 1fr;
  }
  .sys-span-2 {
    grid-column: auto;
  }
}
</style>
