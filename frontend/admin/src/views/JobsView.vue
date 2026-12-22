<script setup lang="ts">
import { h, onBeforeUnmount, onMounted, ref } from 'vue'
import { NButton, NDataTable, NProgress, NSelect, NTag, type DataTableColumns } from 'naive-ui'
import { RefreshCw } from 'lucide-vue-next'
import { api, errorText } from '@/lib/api'
import { message } from '@/ui'

const items = ref<any[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const status = ref<string | null>(null)
const type = ref<string | null>(null)
const loading = ref(true)
let timer: number | undefined

const statusOptions = [
  { label: '全部状态', value: '' },
  { label: '排队中', value: 'pending' },
  { label: '运行中', value: 'running' },
  { label: '已完成', value: 'succeeded' },
  { label: '失败', value: 'failed' },
  { label: '已取消', value: 'cancelled' },
]
const typeOptions = [
  { label: '全部类型', value: '' },
  { label: '扫描媒体库 scan.library', value: 'scan.library' },
]

async function load(silent = false) {
  if (!silent) loading.value = true
  try {
    const res = await api('/admin/jobs', {
      query: { status: status.value || undefined, type: type.value || undefined, page: page.value, page_size: pageSize },
    })
    items.value = res.items
    total.value = res.total
  } catch (e) {
    if (!silent) message.error(errorText(e))
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void load()
  timer = window.setInterval(() => void load(true), 2000)
})
onBeforeUnmount(() => {
  if (timer) window.clearInterval(timer)
})

function fmt(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString('zh-CN', { hour12: false })
}
function statusType(value: string): 'success' | 'warning' | 'error' | 'info' | 'default' {
  return ({ succeeded: 'success', failed: 'error', running: 'info', pending: 'warning' } as any)[value] || 'default'
}
function statusLabel(value: string): string {
  return ({ pending: '排队中', running: '运行中', succeeded: '已完成', failed: '失败', cancelled: '已取消' } as any)[value] || value
}

async function cancel(job: any) {
  try {
    await api(`/admin/jobs/${job.id}/cancel`, { method: 'POST' })
    message.success('已请求取消任务')
    await load(true)
  } catch (e) {
    message.error(errorText(e))
  }
}
async function retry(job: any) {
  try {
    await api(`/admin/jobs/${job.id}/retry`, { method: 'POST' })
    message.success('任务已重新排队')
    await load(true)
  } catch (e) {
    message.error(errorText(e))
  }
}

const columns: DataTableColumns<any> = [
  {
    title: '任务',
    key: 'type',
    width: 250,
    render: (row) =>
      h('div', [
        h('code', row.type),
        h('div', { style: 'font-size:11.5px;color:rgba(244,245,248,.45);margin-top:3px' }, JSON.stringify(row.payload || {}).slice(0, 80)),
      ]),
  },
  { title: '状态', key: 'status', width: 96, render: (row) => h(NTag, { size: 'small', bordered: false, type: statusType(row.status) }, { default: () => statusLabel(row.status) }) },
  {
    title: '进度',
    key: 'progress',
    width: 170,
    render: (row) =>
      h('div', { style: 'display:flex;align-items:center;gap:8px' }, [
        h(NProgress, { type: 'line', percentage: Math.round((row.progress || 0) * 100), height: 6, showIndicator: false, color: '#f6b64b', railColor: 'rgba(255,255,255,0.08)', style: 'flex:1' }),
        h('span', { style: 'font-size:12px;color:rgba(244,245,248,.6);width:34px;text-align:right' }, `${Math.round((row.progress || 0) * 100)}%`),
      ]),
  },
  {
    title: '信息',
    key: 'message',
    minWidth: 220,
    render: (row) => {
      const error = row.error
      const result = row.result && Object.keys(row.result).length ? row.result : null
      const text = error ? `错误：${error}` : row.message || (result ? `发现 ${result.found ?? 0} · 新增 ${result.new ?? 0} · 移动 ${result.moved ?? 0} · 缺失 ${result.missing ?? 0}` : '—')
      return h('span', { style: `font-size:12.5px;color:${error ? '#ff9f9f' : 'rgba(244,245,248,.68)'};word-break:break-word` }, text)
    },
  },
  { title: '创建时间', key: 'createdAt', width: 165, render: (row) => fmt(row.createdAt) },
  { title: '开始 / 结束', key: 'startedAt', width: 165, render: (row) => h('div', { style: 'font-size:12px;line-height:1.5;color:rgba(244,245,248,.6)' }, [h('div', fmt(row.startedAt)), h('div', fmt(row.finishedAt))]) },
  {
    title: '操作',
    key: 'actions',
    width: 110,
    render: (row) => {
      if (['pending', 'running'].includes(row.status)) return h(NButton, { size: 'small', secondary: true, type: 'error', onClick: () => cancel(row) }, { default: () => '取消' })
      if (['failed', 'cancelled'].includes(row.status)) return h(NButton, { size: 'small', secondary: true, onClick: () => retry(row) }, { default: () => '重试' })
      return h('span', { style: 'color:rgba(244,245,248,.35)' }, '—')
    },
  },
]
</script>

<template>
  <div class="admin-page">
    <div class="page-head">
      <div>
        <h1>任务中心</h1>
        <p>扫描、刮削与后台作业都通过持久化队列执行：重启可恢复、失败可重试、运行中可取消。每 2 秒自动刷新。</p>
      </div>
      <div class="page-head__actions">
        <n-button secondary :loading="loading" @click="load()"><template #icon><RefreshCw :size="15" /></template>刷新</n-button>
      </div>
    </div>

    <div class="filters">
      <n-select v-model:value="status" :options="statusOptions" style="width: 160px" @update:value="page = 1; load()" />
      <n-select v-model:value="type" :options="typeOptions" style="width: 260px" @update:value="page = 1; load()" />
      <span class="muted" style="font-size: 12.5px; margin-left: auto">共 {{ total }} 个任务</span>
    </div>

    <div class="panel" style="padding: 8px 6px 12px">
      <n-data-table :columns="columns" :data="items" :loading="loading" :bordered="false" :row-key="(row: any) => row.id" :scroll-x="1080" />
      <div class="pager">
        <n-button size="small" secondary :disabled="page <= 1" @click="page--; load()">上一页</n-button>
        <span class="muted">第 {{ page }} / {{ Math.max(1, Math.ceil(total / pageSize)) }} 页</span>
        <n-button size="small" secondary :disabled="page >= Math.ceil(total / pageSize)" @click="page++; load()">下一页</n-button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
.pager {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 12px;
  padding: 12px 10px 0;
  font-size: 12.5px;
}
</style>
