<script setup lang="ts">
import { computed, h, onBeforeUnmount, onMounted, ref } from 'vue'
import { NButton, NDataTable, NProgress, NSelect, NTag, type DataTableColumns } from 'naive-ui'
import { RefreshCw } from 'lucide-vue-next'
import { api, errorText } from '@/lib/api'
import { localizedDate, t, te } from '@/lib/i18n'
import { message } from '@/ui'

const items = ref<any[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const status = ref<string | null>(null)
const type = ref<string | null>(null)
const jobTypes = ref<string[]>(['scan.library'])
const loading = ref(true)
const error = ref('')
const refreshError = ref('')
const actionBusy = ref('')
let pollTimer: number | undefined
let loadSeq = 0
let disposed = false

const statusOptions = computed(() => [
  { label: t('全部状态'), value: '' },
  { label: t('排队中'), value: 'pending' },
  { label: t('运行中'), value: 'running' },
  { label: t('已完成'), value: 'succeeded' },
  { label: t('失败'), value: 'failed' },
  { label: t('已取消'), value: 'cancelled' },
])
const typeOptions = computed(() => [
  { label: t('全部类型'), value: '' },
  ...jobTypes.value.map((jobType) => ({
    label: jobType === 'scan.library' ? t('扫描媒体库 scan.library') : jobType,
    value: jobType,
  })),
])

async function load(silent = false, targetPage = page.value) {
  const seq = ++loadSeq
  if (!silent) loading.value = true
  try {
    const res = await api('/admin/jobs', {
      query: { status: status.value || undefined, type: type.value || undefined, page: targetPage, page_size: pageSize },
    })
    if (seq !== loadSeq) return
    items.value = res.items
    total.value = res.total
    page.value = targetPage
    error.value = ''
    refreshError.value = ''
    if (Array.isArray(res.types) && res.types.length) jobTypes.value = res.types
  } catch (e) {
    if (seq !== loadSeq) return
    const text = errorText(e)
    if (!items.value.length) error.value = text
    else refreshError.value = text
    if (!silent) message.error(text)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

function hasActiveJobs(): boolean {
  return items.value.some((job) => ['pending', 'running'].includes(job.status))
}

function schedulePoll() {
  if (disposed) return
  if (pollTimer) window.clearTimeout(pollTimer)
  pollTimer = window.setTimeout(async () => {
    pollTimer = undefined
    if (disposed) return
    await load(true)
    if (!disposed) schedulePoll()
  }, hasActiveJobs() ? 2000 : 10000)
}

onMounted(() => {
  disposed = false
  void load().finally(schedulePoll)
})
onBeforeUnmount(() => {
  disposed = true
  if (pollTimer) window.clearTimeout(pollTimer)
  pollTimer = undefined
})

function fmt(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return localizedDate(date) || '—'
}
function statusType(value: string): 'success' | 'warning' | 'error' | 'info' | 'default' {
  return ({ succeeded: 'success', failed: 'error', running: 'info', pending: 'warning' } as any)[value] || 'default'
}
function statusLabel(value: string): string {
  return ({ pending: t('排队中'), running: t('运行中'), succeeded: t('已完成'), failed: t('失败'), cancelled: t('已取消') } as any)[value] || value
}

async function cancel(job: any) {
  if (actionBusy.value) return
  actionBusy.value = `cancel:${job.id}`
  try {
    await api(`/admin/jobs/${job.id}/cancel`, { method: 'POST' })
    message.success(t('已请求取消任务'))
    await load(true)
  } catch (e) {
    message.error(errorText(e))
  } finally {
    actionBusy.value = ''
  }
}
async function retry(job: any) {
  if (actionBusy.value) return
  actionBusy.value = `retry:${job.id}`
  try {
    await api(`/admin/jobs/${job.id}/retry`, { method: 'POST' })
    message.success(t('任务已重新排队'))
    await load(true)
  } catch (e) {
    message.error(errorText(e))
  } finally {
    actionBusy.value = ''
  }
}

const columns = computed<DataTableColumns<any>>(() => [
  {
    title: t('任务'),
    key: 'type',
    width: 250,
    render: (row) =>
      h('div', [
        h('code', row.type),
        h('div', { style: 'font-size:11.5px;color:rgba(244,245,248,.45);margin-top:3px' }, JSON.stringify(row.payload || {}).slice(0, 80)),
      ]),
  },
  { title: t('状态'), key: 'status', width: 96, render: (row) => h(NTag, { size: 'small', bordered: false, type: statusType(row.status) }, { default: () => statusLabel(row.status) }) },
  {
    title: t('进度'),
    key: 'progress',
    width: 170,
    render: (row) =>
      h('div', { style: 'display:flex;align-items:center;gap:8px' }, [
        h(NProgress, { type: 'line', percentage: Math.round((row.progress || 0) * 100), height: 6, showIndicator: false, color: '#f6b64b', railColor: 'rgba(255,255,255,0.08)', style: 'flex:1' }),
        h('span', { style: 'font-size:12px;color:rgba(244,245,248,.6);width:34px;text-align:right' }, `${Math.round((row.progress || 0) * 100)}%`),
      ]),
  },
  {
    title: t('信息'),
    key: 'message',
    minWidth: 220,
    render: (row) => {
      const error = row.error
      const result = row.result && Object.keys(row.result).length ? row.result : null
      const scanResult =
        result &&
        ['found', 'new', 'moved', 'missing'].some((key) => Object.prototype.hasOwnProperty.call(result, key))
      const text = error
        ? t('错误：{error}', { error })
        : row.message ||
          (result
            ? scanResult
              ? t('发现 {found} · 新增 {new} · 移动 {moved} · 缺失 {missing}', {
                  found: result.found ?? 0,
                  new: result.new ?? 0,
                  moved: result.moved ?? 0,
                  missing: result.missing ?? 0,
                })
              : JSON.stringify(result).slice(0, 180)
            : '—')
      return h('span', { style: `font-size:12.5px;color:${error ? '#ff9f9f' : 'rgba(244,245,248,.68)'};word-break:break-word` }, text)
    },
  },
  { title: t('创建时间'), key: 'createdAt', width: 165, render: (row) => fmt(row.createdAt) },
  { title: t('开始 / 结束'), key: 'startedAt', width: 165, render: (row) => h('div', { style: 'font-size:12px;line-height:1.5;color:rgba(244,245,248,.6)' }, [h('div', fmt(row.startedAt)), h('div', fmt(row.finishedAt))]) },
  {
    title: t('操作'),
    key: 'actions',
    width: 110,
    render: (row) => {
      if (['pending', 'running'].includes(row.status))
        return h(
          NButton,
          {
            size: 'small',
            secondary: true,
            type: 'error',
            loading: actionBusy.value === `cancel:${row.id}`,
            disabled: !!actionBusy.value && actionBusy.value !== `cancel:${row.id}`,
            onClick: () => cancel(row),
          },
          { default: () => t('取消') },
        )
      if (['failed', 'cancelled'].includes(row.status))
        return h(
          NButton,
          {
            size: 'small',
            secondary: true,
            loading: actionBusy.value === `retry:${row.id}`,
            disabled: !!actionBusy.value && actionBusy.value !== `retry:${row.id}`,
            onClick: () => retry(row),
          },
          { default: () => t('重试') },
        )
      return h('span', { style: 'color:rgba(244,245,248,.35)' }, '—')
    },
  },
])
</script>

<template>
  <div class="admin-page">
    <div class="page-head">
      <div>
        <h1>{{ t('任务中心') }}</h1>
        <p>{{ t('扫描、刮削与后台作业都通过持久化队列执行：重启可恢复、失败可重试、运行中可取消。活跃任务每 2 秒自动刷新，空闲时降低刷新频率。') }}</p>
      </div>
      <div class="page-head__actions">
        <n-button secondary :loading="loading" @click="load()"><template #icon><RefreshCw :size="15" /></template>{{ t('刷新') }}</n-button>
      </div>
    </div>

    <div v-if="error && !items.length" class="panel" style="text-align: center">
      <p style="margin-bottom: 10px">{{ error }}</p>
      <n-button @click="load()">{{ t('重试') }}</n-button>
    </div>

    <template v-else>
      <div class="filters">
        <n-select
          v-model:value="status"
          :options="statusOptions"
          style="width: 160px"
          :input-props="{ 'aria-label': t('状态') }"
          @update:value="page = 1; load()"
        />
        <n-select
          v-model:value="type"
          :options="typeOptions"
          style="width: 260px"
          :input-props="{ 'aria-label': te('类型', 'Type') }"
          @update:value="page = 1; load()"
        />
        <span class="muted" style="font-size: 12.5px; margin-left: auto">{{ t('共 {total} 个任务', { total }) }}</span>
      </div>

      <div v-if="refreshError" class="refresh-warning" role="status">
        <span>{{ t('刷新失败：{error}', { error: refreshError }) }}</span>
        <button class="link-btn" type="button" @click="load()">{{ t('重试') }}</button>
      </div>

      <div class="panel" style="padding: 8px 6px 12px">
        <n-data-table :columns="columns" :data="items" :loading="loading" :bordered="false" :row-key="(row: any) => row.id" :scroll-x="1080" />
        <div class="pager">
          <n-button size="small" secondary :disabled="loading || page <= 1" @click="load(false, page - 1)">{{ t('上一页') }}</n-button>
          <span class="muted">{{ t('第 {page} / {pages} 页', { page, pages: Math.max(1, Math.ceil(total / pageSize)) }) }}</span>
          <n-button size="small" secondary :disabled="loading || page >= Math.ceil(total / pageSize)" @click="load(false, page + 1)">{{ t('下一页') }}</n-button>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.refresh-warning {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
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
