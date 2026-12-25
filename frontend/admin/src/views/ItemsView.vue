<script setup lang="ts">
import { computed, h, onMounted, reactive, ref } from 'vue'
import {
  NButton,
  NCheckbox,
  NCheckboxGroup,
  NDataTable,
  NForm,
  NFormItem,
  NInput,
  NInputNumber,
  NModal,
  NSelect,
  NTag,
  type DataTableColumns,
} from 'naive-ui'
import { ExternalLink, RefreshCw, SearchCheck, SquarePen } from 'lucide-vue-next'
import { api, errorText } from '@/lib/api'
import { t } from '@/lib/i18n'
import { withBase } from '@/lib/runtime'
import { message } from '@/ui'

function kindLabel(kind: string): string {
  return ({ movie: t('电影'), series: t('电视剧'), 'series.season': t('季'), 'series.episode': t('剧集'), variety: t('综艺'), 'variety.episode': t('期'), short_drama: t('短剧'), 'short_drama.episode': t('短剧集'), short_video: t('短视频'), music: t('音乐专辑'), 'music.track': t('曲目'), photo: t('相册'), 'photo.image': t('照片') } as any)[kind] || kind
}
const LOCK_OPTIONS = computed(() => [
  { label: t('标题'), value: 'title' },
  { label: t('原始标题'), value: 'original_title' },
  { label: t('年份'), value: 'year' },
  { label: t('简介'), value: 'overview' },
  { label: t('类型'), value: 'genres' },
  { label: t('标签'), value: 'tags' },
  { label: t('海报'), value: 'poster' },
  { label: t('背景图'), value: 'backdrop' },
  { label: t('评分'), value: 'ratings' },
])

const initialQuery = typeof window !== 'undefined' ? new URLSearchParams(window.location.search).get('q') || '' : ''
const items = ref<any[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(15)
const query = ref(initialQuery)
const status = ref<string | null>(null)
const loading = ref(true)
const error = ref('')
const busy = ref('')
let loadSeq = 0

const editOpen = ref(false)
const editing = ref<any>(null)
const saving = ref(false)
const form = reactive({
  title: '',
  originalTitle: '',
  year: null as number | null,
  overview: '',
  genres: '',
  tags: '',
  locked: [] as string[],
  ageRating: 0,
})

const statusOptions = computed(() => [
  { label: t('全部状态'), value: '' },
  { label: t('已就绪'), value: 'ready' },
  { label: t('待确认'), value: 'needs_review' },
  { label: t('已发现'), value: 'discovered' },
  { label: t('已匹配'), value: 'matched' },
])

async function load() {
  const seq = ++loadSeq
  loading.value = true
  error.value = ''
  try {
    const res = await api('/admin/items', {
      query: {
        q: query.value.trim() || undefined,
        status: status.value || undefined,
        page: page.value,
        page_size: pageSize.value,
      },
    })
    if (seq !== loadSeq) return
    items.value = res.items
    total.value = res.total
  } catch (e) {
    if (seq !== loadSeq) return
    const text = errorText(e)
    if (!items.value.length) error.value = text
    message.error(text)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

onMounted(() => void load())

function search() {
  page.value = 1
  void load()
}

function resetFilters() {
  query.value = ''
  status.value = null
  page.value = 1
  void load()
}

function openEdit(item: any) {
  editing.value = item
  form.title = item.title || ''
  form.originalTitle = item.originalTitle || ''
  form.year = item.year || null
  form.overview = item.overview || ''
  form.genres = (item.genres || []).join(t('，'))
  form.tags = (item.tags || []).join(t('，'))
  form.locked = Array.isArray(item.locked) ? [...item.locked] : []
  form.ageRating = Number(item.ageRating || 0)
  editOpen.value = true
}

function splitList(value: string): string[] {
  return value
    .split(/[,，]/)
    .map((part) => part.trim())
    .filter(Boolean)
}

async function saveEdit() {
  const current = editing.value
  if (!current) return
  if (!form.title.trim()) {
    message.warning(t('标题不能为空'))
    return
  }
  saving.value = true
  try {
    await api(`/admin/items/${current.id}`, {
      method: 'PATCH',
      body: {
        title: form.title.trim(),
        originalTitle: form.originalTitle.trim(),
        year: form.year || null,
        overview: form.overview,
        genres: splitList(form.genres),
        tags: splitList(form.tags),
        locked: form.locked,
        ageRating: Number(form.ageRating || 0),
      },
    })
    message.success(t('条目信息已更新，搜索索引已同步'))
    editOpen.value = false
    await load()
  } catch (e) {
    message.error(errorText(e))
  } finally {
    saving.value = false
  }
}

async function enrich(item: any) {
  busy.value = `enrich:${item.id}`
  try {
    const res = await api(`/admin/items/${item.id}/enrich`, { method: 'POST' })
    const label =
      res.outcome === 'applied'
        ? t('已重新刮削并应用最佳候选')
        : res.outcome === 'needs_review'
          ? t('重新刮削完成，置信度不足，已送入待确认队列')
          : res.outcome === 'no_provider'
            ? t('当前没有可用的刮削源')
            : t('没有找到新的候选')
    message.success(label)
    await load()
  } catch (e) {
    message.error(errorText(e))
  } finally {
    busy.value = ''
  }
}

function statusTag(item: any): 'success' | 'warning' | 'default' {
  if (item.status === 'needs_review') return 'warning'
  if (item.status === 'ready') return 'success'
  return 'default'
}
function statusText(item: any): string {
  return ({ needs_review: t('待确认'), ready: t('已就绪'), discovered: t('已发现'), matched: t('已匹配'), pending: t('处理中') } as any)[item.status] || item.status
}

const columns = computed<DataTableColumns<any>>(() => [
  {
    title: t('条目'),
    key: 'title',
    minWidth: 280,
    render: (row) =>
      h('div', { style: 'display:flex;align-items:center;gap:10px;min-width:0' }, [
        h(
          'span',
          {
            style:
              'flex-shrink:0;display:inline-flex;align-items:center;justify-content:center;width:34px;height:46px;border-radius:8px;font-weight:800;font-size:14px;color:rgba(255,255,255,.92);background:linear-gradient(150deg,#1c2a5e,#5a3aa6)',
          },
          (row.title || '?').slice(0, 1),
        ),
        h('div', { style: 'min-width:0' }, [
          h('strong', { style: 'display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:320px' }, row.title),
          h('span', { style: 'font-size:11.5px;color:rgba(244,245,248,.45)' }, `${row.id.slice(0, 8)}…${row.originalTitle ? ' · ' + row.originalTitle : ''}`),
        ]),
      ]),
  },
  { title: t('类型'), key: 'kind', width: 110, render: (row) => h(NTag, { size: 'small', bordered: false }, { default: () => kindLabel(row.kind) }) },
  { title: t('年份'), key: 'year', width: 74, render: (row) => row.year || '—' },
  { title: t('评分'), key: 'rating', width: 74, render: (row) => (row.rating ? `★ ${Number(row.rating).toFixed(1)}` : '—') },
  { title: t('状态'), key: 'status', width: 92, render: (row) => h(NTag, { size: 'small', bordered: false, type: statusTag(row) }, { default: () => statusText(row) }) },
  {
    title: t('操作'),
    key: 'actions',
    width: 250,
    render: (row) =>
      h('div', { style: 'display:flex;gap:4px;align-items:center' }, [
        h(NButton, { size: 'small', secondary: true, onClick: () => openEdit(row) }, { icon: () => h(SquarePen, { size: 14 }), default: () => t('编辑') }),
        h(NButton, { size: 'small', quaternary: true, loading: busy.value === `enrich:${row.id}`, onClick: () => enrich(row) }, { icon: () => h(SearchCheck, { size: 14 }), default: () => t('重新刮削') }),
        h('a', { href: withBase(`/item/${row.id}`), target: '_blank', rel: 'noreferrer', style: 'display:inline-flex;align-items:center;gap:4px;font-size:12.5px;color:#ffd98f;padding:0 6px' }, [t('用户侧'), h(ExternalLink, { size: 12 })]),
      ]),
  },
])
</script>

<template>
  <div class="admin-page">
    <div class="page-head">
      <div>
        <h1>{{ t('内容管理') }}</h1>
        <p>{{ t('检索所有已入库的条目，修正标题、简介、类型与标签，或重新触发刮削。带') }} <code>locked</code> {{ t('锁的字段不会被后续刮削覆盖。') }}</p>
      </div>
      <div class="page-head__actions">
        <n-button secondary :loading="loading" @click="load"><template #icon><RefreshCw :size="15" /></template>{{ t('刷新') }}</n-button>
      </div>
    </div>

    <div v-if="error" class="panel" style="text-align: center">
      <p style="margin-bottom: 10px">{{ error }}</p>
      <n-button @click="load">{{ t('重试') }}</n-button>
    </div>

    <template v-else>
      <div class="filters panel">
        <n-input
          v-model:value="query"
          :placeholder="t('按标题或原始标题搜索…')"
          :input-props="{ 'aria-label': t('按标题或原始标题搜索…') }"
          clearable
          style="max-width: 320px"
          @keyup.enter="search"
        />
        <n-select
          v-model:value="status"
          :options="statusOptions"
          style="width: 150px"
          :input-props="{ 'aria-label': t('状态') }"
          @update:value="search"
        />
        <n-button type="primary" @click="search">{{ t('搜索') }}</n-button>
        <n-button quaternary @click="resetFilters">{{ t('重置') }}</n-button>
        <span class="muted" style="margin-left: auto; font-size: 12.5px">{{ t('共 {total} 个条目', { total }) }}</span>
      </div>

      <div class="panel" style="padding: 8px 6px 12px">
        <n-data-table :columns="columns" :data="items" :loading="loading" :bordered="false" :row-key="(row: any) => row.id" :scroll-x="900" />
        <div class="pager">
          <n-button size="small" secondary :disabled="page <= 1" @click="page--; load()">{{ t('上一页') }}</n-button>
          <span class="muted">{{ t('第 {page} / {pages} 页', { page, pages: Math.max(1, Math.ceil(total / pageSize)) }) }}</span>
          <n-button size="small" secondary :disabled="page >= Math.ceil(total / pageSize)" @click="page++; load()">{{ t('下一页') }}</n-button>
        </div>
      </div>
    </template>

    <n-modal v-model:show="editOpen" preset="card" :title="t('编辑条目 · {title}', { title: editing?.title || '' })" style="width: min(600px, 94vw)" :bordered="false">
      <n-form label-placement="top">
        <n-form-item :label="t('标题')">
          <n-input v-model:value="form.title" :input-props="{ 'aria-label': t('标题') }" maxlength="512" />
        </n-form-item>
        <div style="display: grid; grid-template-columns: 1fr 120px; gap: 12px">
          <n-form-item :label="t('原始标题')">
            <n-input v-model:value="form.originalTitle" :input-props="{ 'aria-label': t('原始标题') }" maxlength="512" />
          </n-form-item>
          <n-form-item :label="t('年份')">
            <n-input-number
              v-model:value="form.year"
              :min="1800"
              :max="2200"
              :show-button="false"
              :input-props="{ 'aria-label': t('年份') }"
              style="width: 100%"
            />
          </n-form-item>
        </div>
        <n-form-item :label="t('简介')">
          <n-input
            v-model:value="form.overview"
            type="textarea"
            :autosize="{ minRows: 3, maxRows: 7 }"
            :input-props="{ 'aria-label': t('简介') }"
          />
        </n-form-item>
        <n-form-item :label="t('类型（逗号分隔）')">
          <n-input
            v-model:value="form.genres"
            :placeholder="t('剧情，喜剧，动作')"
            :input-props="{ 'aria-label': t('类型（逗号分隔）') }"
          />
        </n-form-item>
        <n-form-item :label="t('标签（逗号分隔）')">
          <n-input
            v-model:value="form.tags"
            :placeholder="t('治愈，公路，经典')"
            :input-props="{ 'aria-label': t('标签（逗号分隔）') }"
          />
        </n-form-item>
        <n-form-item :label="t('年龄分级（0 = 未分级，6 / 12 / 16 / 18 用于家长控制）')">
          <n-input-number
            v-model:value="form.ageRating"
            :min="0"
            :max="21"
            :show-button="false"
            :input-props="{ 'aria-label': t('年龄分级') }"
            style="width: 160px"
          />
        </n-form-item>
        <n-form-item :label="t('字段锁（勾选后，自动刮削不会覆盖这些字段）')">
          <n-checkbox-group v-model:value="form.locked">
            <div style="display: flex; flex-wrap: wrap; gap: 6px 16px">
              <n-checkbox v-for="option in LOCK_OPTIONS" :key="option.value" :value="option.value" :label="option.label" />
            </div>
          </n-checkbox-group>
        </n-form-item>
      </n-form>
      <template #footer>
        <div style="display: flex; justify-content: flex-end; gap: 8px">
          <n-button @click="editOpen = false">{{ t('取消') }}</n-button>
          <n-button type="primary" :loading="saving" @click="saveEdit">{{ t('保存修改') }}</n-button>
        </div>
      </template>
    </n-modal>
  </div>
</template>

<style scoped>
.filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  padding: 14px 16px;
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
