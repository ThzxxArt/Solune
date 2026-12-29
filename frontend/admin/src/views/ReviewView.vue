<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import {
  NButton,
  NCheckbox,
  NCheckboxGroup,
  NForm,
  NFormItem,
  NInput,
  NInputNumber,
  NModal,
  NPopconfirm,
  NTag,
} from 'naive-ui'
import { CheckCircle2, EyeOff, RefreshCw, SearchCheck, SquarePen } from 'lucide-vue-next'
import { api, errorText } from '@/lib/api'
import { t } from '@/lib/i18n'
import { kindLabel } from '@/lib/media'
import { message } from '@/ui'

interface Candidate {
  id: string
  provider: string
  externalId: string
  score: number
  title: string
  originalTitle?: string | null
  year?: number | null
  overview?: string
  posterUrl?: string | null
  status: string
}
interface Entry {
  item: any
  files: { id: string; relPath: string; size: number }[]
  candidates: Candidate[]
}

const entries = ref<Entry[]>([])
const total = ref(0)
const loading = ref(true)
const error = ref('')
const loadingMore = ref(false)
const busy = ref<Record<string, boolean>>({})
const hasMore = computed(() => entries.value.length < total.value)
let loadSeq = 0
let reviewOffset = 0

function isBusy(key: string): boolean {
  return !!busy.value[key]
}
function anyBusy(): boolean {
  return Object.keys(busy.value).length > 0
}
function setBusy(key: string, value: boolean): void {
  if (value) busy.value = { ...busy.value, [key]: true }
  else {
    const next = { ...busy.value }
    delete next[key]
    busy.value = next
  }
}

const editOpen = ref(false)
const editId = ref('')
const editForm = reactive({
  title: '',
  originalTitle: '',
  year: null as number | null,
  overview: '',
  genres: '',
  tags: '',
  ageRating: 0,
  locked: [] as string[],
})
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
const saving = ref(false)

async function load() {
  const seq = ++loadSeq
  loading.value = true
  loadingMore.value = false
  error.value = ''
  try {
    const res = await api('/admin/review', { query: { limit: 50 } })
    if (seq !== loadSeq) return
    entries.value = res.items
    total.value = res.total
    reviewOffset = entries.value.length
    error.value = ''
  } catch (e) {
    if (seq !== loadSeq) return
    const text = errorText(e)
    if (!entries.value.length) error.value = text
    message.error(text)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}
onMounted(load)

/** Refresh while keeping already-loaded pages instead of collapsing back to the first 50 rows. */
async function refreshKeeping() {
  const seq = ++loadSeq
  loading.value = false
  loadingMore.value = false
  const target = Math.max(50, entries.value.length)
  try {
    const collected: Entry[] = []
    const seen = new Set<string>()
    let offset = 0
    let nextTotal = total.value
    while (collected.length < target) {
      const res = await api('/admin/review', { query: { limit: 100, offset } })
      if (seq !== loadSeq) return
      const batch: Entry[] = Array.isArray(res.items) ? res.items : []
      nextTotal = typeof res.total === 'number' ? res.total : nextTotal
      for (const entry of batch) {
        if (!entry?.item?.id || seen.has(entry.item.id)) continue
        seen.add(entry.item.id)
        collected.push(entry)
      }
      offset += batch.length
      if (!batch.length || collected.length >= nextTotal) break
    }
    entries.value = collected
    total.value = nextTotal
    reviewOffset = offset
  } catch (e) {
    if (seq === loadSeq) message.error(errorText(e))
  } finally {
    if (seq === loadSeq) {
      loading.value = false
      loadingMore.value = false
    }
  }
}

async function loadMore() {
  if (loadingMore.value || !hasMore.value) return
  const seq = ++loadSeq
  loadingMore.value = true
  try {
    let offset = reviewOffset
    for (let attempt = 0; attempt < 4; attempt += 1) {
      const res = await api('/admin/review', { query: { limit: 50, offset } })
      if (seq !== loadSeq) return
      const batch: Entry[] = Array.isArray(res.items) ? res.items : []
      const serverTotal = typeof res.total === 'number' ? res.total : total.value
      total.value = serverTotal
      offset += batch.length
      reviewOffset = offset
      if (!batch.length) {
        total.value = entries.value.length
        break
      }
      const existing = new Set(entries.value.map((entry) => entry.item.id))
      const incoming = batch.filter((entry) => entry.item && !existing.has(entry.item.id))
      if (incoming.length) {
        entries.value = [...entries.value, ...incoming]
        break
      }
      if (offset >= serverTotal) {
        total.value = entries.value.length
        break
      }
    }
  } catch (e) {
    if (seq === loadSeq) message.error(errorText(e))
  } finally {
    if (seq === loadSeq) loadingMore.value = false
  }
}

function providerLabel(provider: string): string {
  return ({ nfo: t('本地 NFO'), tmdb: 'TMDB', douban: t('豆瓣'), bangumi: 'Bangumi' } as any)[provider] || provider
}

async function apply(itemId: string, candidate: Candidate) {
  const key = `apply:${candidate.id}`
  if (isBusy(key)) return
  setBusy(key, true)
  try {
    const res = await api(`/admin/items/${itemId}/match`, { method: 'POST', body: { candidateId: candidate.id } })
    message.success(res.outcome === 'applied' ? t('已应用候选元数据') : t('应用完成（{outcome}）', { outcome: res.outcome }))
    await refreshKeeping()
  } catch (e) {
    message.error(errorText(e))
  } finally {
    setBusy(key, false)
  }
}

async function ignore(itemId: string) {
  const key = `ignore:${itemId}`
  if (isBusy(key)) return
  setBusy(key, true)
  try {
    await api(`/admin/items/${itemId}/ignore`, { method: 'POST' })
    message.success(t('已忽略，条目将使用文件名信息'))
    await refreshKeeping()
  } catch (e) {
    message.error(errorText(e))
  } finally {
    setBusy(key, false)
  }
}

async function enrich(itemId: string) {
  const key = `enrich:${itemId}`
  if (isBusy(key)) return
  setBusy(key, true)
  try {
    const res = await api(`/admin/items/${itemId}/enrich`, { method: 'POST' })
    const label =
      res.outcome === 'applied'
        ? t('已重新刮削并自动应用')
        : res.outcome === 'needs_review'
          ? t('重新刮削完成，仍需你确认')
          : res.outcome === 'no_provider'
            ? t('当前没有可用的刮削源')
            : t('没有找到新的候选')
    message.success(label)
    await refreshKeeping()
  } catch (e) {
    message.error(errorText(e))
  } finally {
    setBusy(key, false)
  }
}

function openEdit(item: any) {
  editId.value = item.id
  editForm.title = item.title || ''
  editForm.originalTitle = item.originalTitle || ''
  editForm.year = item.year || null
  editForm.overview = item.overview || ''
  editForm.genres = (item.genres || []).join(t('，'))
  editForm.tags = (item.tags || []).join(t('，'))
  editForm.ageRating = Number(item.ageRating || 0)
  editForm.locked = Array.isArray(item.locked) ? [...item.locked] : []
  editOpen.value = true
}

async function saveEdit() {
  if (saving.value) return
  if (!editForm.title.trim()) {
    message.warning(t('标题不能为空'))
    return
  }
  saving.value = true
  try {
    await api(`/admin/items/${editId.value}`, {
      method: 'PATCH',
      body: {
        title: editForm.title.trim(),
        originalTitle: editForm.originalTitle.trim(),
        year: editForm.year || null,
        overview: editForm.overview,
        genres: editForm.genres.split(/[,，]/).map((g) => g.trim()).filter(Boolean),
        tags: editForm.tags.split(/[,，]/).map((g) => g.trim()).filter(Boolean),
        ageRating: Number(editForm.ageRating || 0),
        locked: editForm.locked,
      },
    })
    message.success(t('条目信息已更新'))
    editOpen.value = false
    await refreshKeeping()
  } catch (e) {
    message.error(errorText(e))
  } finally {
    saving.value = false
  }
}

function scoreTag(score: number): 'success' | 'warning' | 'error' {
  if (score >= 0.75) return 'success'
  if (score >= 0.45) return 'warning'
  return 'error'
}
</script>

<template>
  <div class="admin-page">
    <div class="page-head">
      <div>
        <h1>{{ t('待确认队列') }}</h1>
        <p>{{ t('当自动匹配的置信度不足时，条目会停在这里。选择一个候选，或手动修正——每条记录都会留痕。') }}</p>
      </div>
      <div class="page-head__actions">
        <n-button secondary :loading="loading" @click="load"><template #icon><RefreshCw :size="15" /></template>{{ t('刷新') }}</n-button>
      </div>
    </div>

    <div v-if="error && !entries.length" class="panel" style="text-align: center">
      <p style="margin-bottom: 10px">{{ error }}</p>
      <n-button @click="load">{{ t('重试') }}</n-button>
    </div>

    <div v-else-if="!loading && !entries.length" class="panel empty-review">
      <span class="empty-review__icon"><CheckCircle2 :size="28" /></span>
      <h3>{{ t('太棒了，没有等待确认的条目') }}</h3>
      <p>{{ t('所有作品都已自动匹配完成。新的低置信度结果会出现在这里。') }}</p>
    </div>

    <template v-else-if="entries.length">
      <div class="review-list">
        <article v-for="entry in entries" :key="entry.item.id" class="review-card">
        <header class="review-card__head">
          <div class="review-card__title">
            <h3>{{ entry.item.title }}</h3>
            <div class="review-card__meta">
              <n-tag size="small" :bordered="false" type="warning">{{ t('待确认') }}</n-tag>
              <span class="muted">{{ kindLabel(entry.item.kind) }}<template v-if="entry.item.year"> · {{ entry.item.year }}</template></span>
            </div>
            <ul class="review-card__files">
              <li v-for="file in entry.files" :key="file.id"><code>{{ file.relPath }}</code></li>
            </ul>
          </div>
          <div class="review-card__actions">
            <n-button size="small" secondary :loading="isBusy(`enrich:${entry.item.id}`)" :disabled="anyBusy() && !isBusy(`enrich:${entry.item.id}`)" @click="enrich(entry.item.id)">
              <template #icon><SearchCheck :size="15" /></template>{{ t('重新刮削') }}
            </n-button>
            <n-button size="small" secondary @click="openEdit(entry.item)">
              <template #icon><SquarePen :size="14" /></template>{{ t('手动编辑') }}
            </n-button>
            <n-popconfirm @positive-click="ignore(entry.item.id)">
              <template #trigger>
                <n-button size="small" quaternary :loading="isBusy(`ignore:${entry.item.id}`)" :disabled="anyBusy() && !isBusy(`ignore:${entry.item.id}`)">
                  <template #icon><EyeOff :size="14" /></template>{{ t('忽略') }}
                </n-button>
              </template>
              {{ t('忽略后条目将直接使用文件名信息，不再出现在待确认队列。确定吗？') }}
            </n-popconfirm>
          </div>
        </header>

        <div v-if="entry.candidates.length" class="cand-grid">
          <div v-for="cand in entry.candidates" :key="cand.id" class="cand" :class="{ applied: cand.status === 'applied' }">
            <div class="cand__poster">
              <img v-if="cand.posterUrl" :src="cand.posterUrl" :alt="cand.title" loading="lazy" referrerpolicy="no-referrer" @error="(e: any) => (e.target.style.display = 'none')" />
              <span class="cand__glyph">{{ (cand.title || '?').slice(0, 2) }}</span>
            </div>
            <div class="cand__body">
              <div class="cand__top">
                <strong class="clamp-1">{{ cand.title || t('未命名候选') }}</strong>
                <n-tag size="tiny" :bordered="false" :type="scoreTag(cand.score)">{{ Math.round(cand.score * 100) }}%</n-tag>
              </div>
              <p class="cand__sub">
                {{ providerLabel(cand.provider) }}
                <template v-if="cand.year"> · {{ cand.year }}</template>
                <template v-if="cand.originalTitle && cand.originalTitle !== cand.title"> · {{ cand.originalTitle }}</template>
              </p>
              <p class="cand__overview clamp-3">{{ cand.overview || t('（没有简介）') }}</p>
              <n-button size="small" type="primary" :loading="isBusy(`apply:${cand.id}`)" :disabled="cand.status === 'applied' || (anyBusy() && !isBusy(`apply:${cand.id}`))" @click="apply(entry.item.id, cand)">
                {{ cand.status === 'applied' ? t('已应用') : t('应用此候选') }}
              </n-button>
            </div>
          </div>
        </div>
          <p v-else class="muted" style="font-size: 13px">{{ t('没有找到候选。可以「重新刮削」，或在插件中心配置 TMDB API Key / 启用豆瓣刮削后再试。') }}</p>
        </article>
      </div>
      <div v-if="hasMore" class="review-more">
        <n-button secondary :loading="loadingMore" @click="loadMore">{{ t('加载更多（已显示 {shown} / {total}）', { shown: entries.length, total }) }}</n-button>
      </div>
    </template>
    <div v-else class="panel" style="text-align: center; padding: 30px">
      <p class="muted">{{ t('正在加载…') }}</p>
    </div>

    <n-modal v-model:show="editOpen" preset="card" :title="t('手动编辑条目')" style="width: min(560px, 94vw)" :bordered="false">
      <n-form label-placement="top">
        <n-form-item :label="t('标题')">
          <n-input v-model:value="editForm.title" :input-props="{ 'aria-label': t('标题') }" maxlength="512" />
        </n-form-item>
        <div style="display: grid; grid-template-columns: 1fr 120px; gap: 12px">
          <n-form-item :label="t('原始标题')">
            <n-input
              v-model:value="editForm.originalTitle"
              :input-props="{ 'aria-label': t('原始标题') }"
              maxlength="512"
            />
          </n-form-item>
          <n-form-item :label="t('年份')">
            <n-input-number
              v-model:value="editForm.year"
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
            v-model:value="editForm.overview"
            type="textarea"
            :autosize="{ minRows: 3, maxRows: 6 }"
            :input-props="{ 'aria-label': t('简介') }"
          />
        </n-form-item>
        <n-form-item :label="t('类型（用逗号分隔）')">
          <n-input
            v-model:value="editForm.genres"
            :placeholder="t('剧情，喜剧，动作')"
            :input-props="{ 'aria-label': t('类型（用逗号分隔）') }"
          />
        </n-form-item>
        <n-form-item :label="t('标签（逗号分隔）')">
          <n-input
            v-model:value="editForm.tags"
            :placeholder="t('治愈，公路，经典')"
            :input-props="{ 'aria-label': t('标签（逗号分隔）') }"
          />
        </n-form-item>
        <n-form-item :label="t('年龄分级（0 = 未分级，6 / 12 / 16 / 18 用于家长控制）')">
          <n-input-number
            v-model:value="editForm.ageRating"
            :min="0"
            :max="21"
            :show-button="false"
            :input-props="{ 'aria-label': t('年龄分级') }"
            style="width: 160px"
          />
        </n-form-item>
        <n-form-item :label="t('字段锁（勾选后，自动刮削不会覆盖这些字段）')">
          <n-checkbox-group v-model:value="editForm.locked">
            <div style="display: flex; flex-wrap: wrap; gap: 6px 16px">
              <n-checkbox v-for="option in LOCK_OPTIONS" :key="option.value" :value="option.value" :label="option.label" />
            </div>
          </n-checkbox-group>
        </n-form-item>
      </n-form>
      <template #footer>
        <div style="display: flex; justify-content: flex-end; gap: 8px">
          <n-button @click="editOpen = false">{{ t('取消') }}</n-button>
          <n-button type="primary" :loading="saving" @click="saveEdit">{{ t('保存') }}</n-button>
        </div>
      </template>
    </n-modal>
  </div>
</template>

<style scoped>
.empty-review {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 54px 24px;
  text-align: center;
}
.empty-review__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 62px;
  height: 62px;
  border-radius: 20px;
  color: var(--sol-success);
  background: rgba(62, 207, 142, 0.1);
  border: 1px solid rgba(62, 207, 142, 0.24);
  margin-bottom: 6px;
}
.empty-review h3 {
  font-size: 18px;
}
.empty-review p {
  color: var(--sol-text-2);
  font-size: 13px;
}
.review-list {
  display: grid;
  gap: 16px;
}
.review-more {
  display: flex;
  justify-content: center;
  margin-top: 16px;
}
.review-card {
  padding: 18px 20px;
  border-radius: 18px;
  background: rgba(255, 255, 255, 0.035);
  border: 1px solid var(--sol-border);
}
.review-card__head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  margin-bottom: 14px;
}
.review-card__title h3 {
  font-size: 17px;
  font-weight: 700;
}
.review-card__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 5px;
  font-size: 12.5px;
}
.review-card__files {
  list-style: none;
  margin: 8px 0 0;
  padding: 0;
  display: grid;
  gap: 4px;
}
.review-card__files code {
  background: rgba(0, 0, 0, 0.25);
  color: var(--sol-text-3);
  font-size: 11.5px;
  word-break: break-all;
}
.review-card__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.cand-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(330px, 1fr));
  gap: 12px;
}
.cand {
  display: flex;
  gap: 13px;
  padding: 12px;
  border-radius: 14px;
  background: rgba(8, 10, 20, 0.5);
  border: 1px solid var(--sol-border);
  transition: border-color 0.2s, transform 0.2s;
}
.cand:hover {
  border-color: rgba(246, 182, 75, 0.4);
  transform: translateY(-1px);
}
.cand.applied {
  opacity: 0.72;
  border-color: rgba(62, 207, 142, 0.35);
}
.cand__poster {
  position: relative;
  flex: 0 0 76px;
  height: 108px;
  border-radius: 10px;
  overflow: hidden;
  background: linear-gradient(150deg, #1c2a5e, #5a3aa6);
}
.cand__poster img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.cand__glyph {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 800;
  font-size: 18px;
  color: rgba(255, 255, 255, 0.85);
}
.cand__body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.cand__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.cand__top strong {
  font-size: 14px;
  font-weight: 600;
}
.cand__sub {
  font-size: 11.5px;
  color: var(--sol-text-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.cand__overview {
  font-size: 12px;
  line-height: 1.6;
  color: var(--sol-text-2);
  flex: 1;
}
.clamp-1,
.clamp-3 {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.clamp-1 {
  -webkit-line-clamp: 1;
}
.clamp-3 {
  -webkit-line-clamp: 3;
}
.cand .n-button {
  align-self: flex-start;
}
</style>
