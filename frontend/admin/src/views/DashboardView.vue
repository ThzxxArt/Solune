<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { NButton, NProgress, NTag } from 'naive-ui'
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  CirclePlay,
  Clock3,
  Film,
  FolderOpen,
  HardDrive,
  ListChecks,
  ListTodo,
  Puzzle,
  Users,
  XCircle,
} from 'lucide-vue-next'
import { api } from '@/lib/api'
import { t } from '@/lib/i18n'
import { kindLabel } from '@/lib/media'
import { ADMIN_PATH } from '@/lib/runtime'
import { message } from '@/ui'

const router = useRouter()
const data = ref<any>(null)
const loading = ref(true)
const failed = ref('')
const refreshError = ref('')
const stopping = ref('')
let timer: number | undefined
let loadSeq = 0
let inFlight: Promise<void> | null = null

async function load(silent = false) {
  if (silent && typeof document !== 'undefined' && document.hidden) return
  const seq = ++loadSeq
  if (!silent) loading.value = true
  const promise = (async () => {
    try {
      const data_ = await api('/admin/overview')
      if (seq !== loadSeq) return
      data.value = data_
      failed.value = ''
      refreshError.value = ''
    } catch (e) {
      if (seq !== loadSeq) return
      const text = e instanceof Error ? e.message : t('加载失败')
      if (silent && data.value) refreshError.value = text
      else failed.value = text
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
    if (!inFlight) void load(true)
  }, 6000)
})
onBeforeUnmount(() => {
  if (timer) window.clearInterval(timer)
})

async function stopSession(session: any) {
  if (!session?.id || stopping.value) return
  stopping.value = session.id
  try {
    await api(`/playback/sessions/${session.id}/stop`, { method: 'POST' })
    message.success(t('已停止播放会话'))
    await load(true)
  } catch (e) {
    message.error(e instanceof Error ? e.message : t('操作失败'))
  } finally {
    stopping.value = ''
  }
}

const stats = computed(() => data.value?.stats || {})
const system = computed(() => data.value?.system || {})
const maxLibraryCount = computed(() =>
  Math.max(1, ...((data.value?.itemsByLibrary || []) as any[]).map((item) => item.count || 0)),
)
const diskPercent = computed(() => {
  const disk = system.value.disk
  if (!disk || !disk.total) return 0
  return Math.round((disk.used / disk.total) * 100)
})

function formatSize(bytes: number | undefined | null): string {
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  const exp = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)))
  const value = bytes / 1024 ** exp
  return `${value >= 100 || exp === 0 ? Math.round(value) : value.toFixed(1)} ${units[exp]}`
}
function formatUptime(seconds: number): string {
  if (!seconds) return t('刚刚启动')
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  return h > 0 ? t('{h} 小时 {m} 分钟', { h, m }) : t('{m} 分钟', { m })
}
function timeAgo(iso?: string): string {
  if (!iso) return ''
  const diff = Date.now() - new Date(iso).getTime()
  const minutes = Math.floor(diff / 60000)
  if (minutes < 1) return t('刚刚')
  if (minutes < 60) return t('{minutes} 分钟前', { minutes })
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return t('{hours} 小时前', { hours })
  return t('{days} 天前', { days: Math.floor(hours / 24) })
}
function jobTagType(status: string): 'success' | 'warning' | 'error' | 'info' | 'default' {
  if (status === 'succeeded') return 'success'
  if (status === 'running') return 'info'
  if (status === 'pending') return 'warning'
  if (status === 'failed') return 'error'
  return 'default'
}
function jobStatusLabel(status: string): string {
  return ({ pending: t('排队中'), running: t('运行中'), succeeded: t('已完成'), failed: t('失败'), cancelled: t('已取消') } as any)[status] || status
}
function modeLabel(mode: string): string {
  return ({ direct: t('直链'), remux: t('重封装'), transcode: t('转码') } as any)[mode] || mode
}
</script>

<template>
  <div class="admin-page">
    <div v-if="failed" class="panel" style="text-align: center">
      <p style="margin-bottom: 12px">{{ t('加载失败：{error}', { error: failed }) }}</p>
      <n-button type="primary" @click="load()">{{ t('重试') }}</n-button>
    </div>

    <template v-else-if="data">
      <div v-if="refreshError" class="refresh-warning" role="status">
        <span>{{ t('自动刷新失败：{error}', { error: refreshError }) }}</span>
        <button class="link-btn" type="button" @click="load(true)">{{ t('重试') }}</button>
      </div>
      <div v-if="stats.reviewPending > 0" class="review-banner" role="button" tabindex="0" @click="router.push('/review')" @keydown.enter="router.push('/review')" @keydown.space.prevent="router.push('/review')">
        <AlertTriangle :size="18" />
        <p>
          {{ t('有') }} <strong>{{ stats.reviewPending }}</strong> {{ t('个条目因为识别置信度较低正在等待确认，去看看候选结果 →') }}
        </p>
        <ArrowRight :size="16" />
      </div>

      <!-- Stat cards -->
      <section class="stat-grid">
        <article class="stat-card">
          <span class="stat-card__icon gold"><Film :size="20" /></span>
          <div>
            <small>{{ t('条目总数') }}</small>
            <strong>{{ stats.items }}</strong>
            <p>{{ t('跨 {count} 个媒体库', { count: stats.libraries }) }}</p>
          </div>
        </article>
        <article class="stat-card">
          <span class="stat-card__icon blue"><FolderOpen :size="20" /></span>
          <div>
            <small>{{ t('媒体文件') }}</small>
            <strong>{{ stats.files }}</strong>
            <p v-if="stats.missingFiles">{{ t('其中 {count} 个缺失', { count: stats.missingFiles }) }}</p>
            <p v-else>{{ t('全部在线可用') }}</p>
          </div>
        </article>
        <article class="stat-card">
          <span class="stat-card__icon violet"><HardDrive :size="20" /></span>
          <div>
            <small>{{ t('媒体占用') }}</small>
            <strong>{{ formatSize(stats.totalSize) }}</strong>
            <p>{{ t('数据库 {size}', { size: formatSize(system.dbBytes) }) }}</p>
          </div>
        </article>
        <article class="stat-card">
          <span class="stat-card__icon mint"><Users :size="20" /></span>
          <div>
            <small>{{ t('注册用户') }}</small>
            <strong>{{ stats.users }}</strong>
            <p>{{ t('{count} 个活跃播放会话', { count: data.activeSessionsTotal ?? data.activeSessions.length }) }}</p>
          </div>
        </article>
        <article class="stat-card" role="button" tabindex="0" @click="router.push('/review')" @keydown.enter="router.push('/review')" @keydown.space.prevent="router.push('/review')">
          <span class="stat-card__icon rose"><ListChecks :size="20" /></span>
          <div>
            <small>{{ t('待确认') }}</small>
            <strong>{{ stats.reviewPending }}</strong>
            <p>{{ stats.reviewPending ? t('点击去处理') : t('全部已确认') }}</p>
          </div>
        </article>
      </section>

      <div class="dash-grid">
        <!-- Library distribution -->
        <section class="panel">
          <div class="panel__title">
            <span>{{ t('媒体库分布') }}</span>
            <small>{{ t('{count} 个媒体库', { count: stats.libraries }) }}</small>
          </div>
          <div v-if="data.itemsByLibrary.length" class="lib-bars">
            <button v-for="lib in data.itemsByLibrary" :key="lib.libraryId" type="button" class="lib-bar" @click="router.push('/libraries')">
              <span class="lib-bar__name">{{ lib.name }}</span>
              <span class="lib-bar__track">
                <i :style="{ width: `${Math.max(4, Math.round((lib.count / maxLibraryCount) * 100))}%`, background: lib.accent }"></i>
              </span>
              <span class="lib-bar__count">{{ lib.count }} <small>{{ t('部') }}</small></span>
            </button>
          </div>
          <div v-else class="empty-line">{{ t('还没有媒体库，') }}<a :href="`${ADMIN_PATH}libraries`">{{ t('去创建第一个 →') }}</a></div>
        </section>

        <!-- System health -->
        <section class="panel">
          <div class="panel__title">
            <span>{{ t('系统健康') }}</span>
            <small>{{ t('v{version} · 已运行 {uptime}', { version: system.version, uptime: formatUptime(system.uptimeSeconds) }) }}</small>
          </div>
          <ul class="health">
            <li>
              <span class="health__label">ffmpeg / ffprobe</span>
              <span v-if="system.ffmpeg" class="health__ok"><CheckCircle2 :size="15" /> {{ t('可用') }}</span>
              <span v-else class="health__bad"><XCircle :size="15" /> {{ t('未找到，转码与探测不可用') }}</span>
            </li>
            <li>
              <span class="health__label">{{ t('插件') }}</span>
              <span class="health__value">
                {{ t('{count} 个运行中', { count: data.plugins.running }) }}
                <template v-if="data.plugins.error"> · <em class="bad">{{ t('{count} 个异常', { count: data.plugins.error }) }}</em></template>
                · {{ t('{count} 个已停用', { count: data.plugins.disabled }) }}
              </span>
            </li>
            <li>
              <span class="health__label">{{ t('数据目录') }}</span>
              <span class="health__value mono">{{ system.dataDir }}</span>
            </li>
            <li v-if="system.disk">
              <span class="health__label">{{ t('磁盘使用') }}</span>
              <div class="health__disk">
                <n-progress type="line" :percentage="diskPercent" :height="8" :show-indicator="false" color="#f6b64b" rail-color="rgba(255,255,255,0.08)" />
                <span>{{ t('{percent}% · 剩余 {size}', { percent: diskPercent, size: formatSize(system.disk.free) }) }}</span>
              </div>
            </li>
          </ul>
        </section>

        <!-- Recent items -->
        <section class="panel">
          <div class="panel__title">
            <span>{{ t('最近入库') }}</span>
            <button class="link-btn" type="button" @click="router.push('/libraries')">{{ t('管理媒体库') }} <ArrowRight :size="13" /></button>
          </div>
          <ul v-if="data.recentItems.length" class="recent-list">
            <li v-for="item in data.recentItems" :key="item.id">
              <button
                class="recent-item"
                type="button"
                :title="t('在内容管理中编辑「{title}」', { title: item.title })"
                @click="router.push({ path: '/items', query: { q: item.title } })"
              >
                <span class="recent-list__thumb" :class="`k-${item.kind}`">{{ item.title.slice(0, 1) }}</span>
                <span class="recent-list__meta">
                  <strong>{{ item.title }}</strong>
                  <small>{{ item.year || t('年份未知') }} · {{ kindLabel(item.kind) }} · {{ timeAgo(item.createdAt) }}</small>
                </span>
                <n-tag size="small" :bordered="false" :type="item.status === 'needs_review' ? 'warning' : 'success'">
                  {{ item.status === 'needs_review' ? t('待确认') : t('已就绪') }}
                </n-tag>
              </button>
            </li>
          </ul>
          <div v-else class="empty-line">{{ t('暂无最近入库记录') }}</div>
        </section>

        <!-- Jobs -->
        <section class="panel">
          <div class="panel__title">
            <span>{{ t('后台任务') }}</span>
            <button class="link-btn" type="button" @click="router.push('/jobs')">{{ t('任务中心') }} <ArrowRight :size="13" /></button>
          </div>
          <ul v-if="data.jobs.length" class="job-list">
            <li v-for="job in data.jobs" :key="job.id">
              <div class="job-list__top">
                <code>{{ job.type }}</code>
                <n-tag size="small" :bordered="false" :type="jobTagType(job.status)">{{ jobStatusLabel(job.status) }}</n-tag>
              </div>
              <n-progress v-if="['running', 'pending'].includes(job.status)" type="line" :percentage="Math.round((job.progress || 0) * 100)" :height="6" :show-indicator="false" color="#f6b64b" rail-color="rgba(255,255,255,0.08)" />
              <small class="job-list__msg">{{ job.error || job.message || timeAgo(job.createdAt) }}</small>
            </li>
          </ul>
          <div v-else class="empty-line">{{ t('还没有后台任务') }}</div>
        </section>

        <!-- Active sessions -->
        <section class="panel dash-span-2">
          <div class="panel__title">
            <span>{{ t('正在播放') }}</span>
            <small>{{ t('{count} 个活跃会话', { count: data.activeSessionsTotal ?? data.activeSessions.length }) }}</small>
          </div>
          <div v-if="data.activeSessions.length" class="sessions">
            <div v-for="session in data.activeSessions" :key="session.id" class="session">
              <span class="session__icon"><CirclePlay :size="18" /></span>
              <div class="session__meta">
                <strong>{{ session.title || t('未知内容') }}</strong>
                <small>{{ session.userName }} · {{ modeLabel(session.mode) }}<template v-if="session.profileId"> · {{ session.profileId }}</template></small>
              </div>
              <span class="session__time"><Clock3 :size="13" /> {{ t('{time}开始', { time: timeAgo(session.startedAt) }) }}</span>
              <button
                class="session__stop"
                type="button"
                :disabled="stopping === session.id"
                :aria-label="t('停止播放会话：{title}', { title: session.title || t('未知内容') })"
                @click="stopSession(session)"
              >
                {{ stopping === session.id ? t('停止中…') : t('停止') }}
              </button>
            </div>
          </div>
          <div v-else class="empty-line"><Activity :size="14" /> {{ t('当前没有正在播放的会话') }}</div>
        </section>
      </div>

      <section class="quick-row">
        <button class="quick" type="button" @click="router.push('/libraries')"><FolderOpen :size="18" /><span>{{ t('管理媒体库') }}</span></button>
        <button class="quick" type="button" @click="router.push('/plugins')"><Puzzle :size="18" /><span>{{ t('插件中心') }}</span></button>
        <button class="quick" type="button" @click="router.push('/jobs')"><ListTodo :size="18" /><span>{{ t('任务中心') }}</span></button>
        <button class="quick" type="button" @click="router.push('/review')"><ListChecks :size="18" /><span>{{ t('处理待确认') }}</span></button>
      </section>
    </template>

    <div v-else class="panel" style="text-align: center; padding: 40px">
      <n-progress type="line" :percentage="60" :show-indicator="false" color="#f6b64b" rail-color="rgba(255,255,255,0.08)" style="max-width: 240px; margin: 0 auto" />
      <p class="muted" style="margin-top: 10px">{{ t('正在汇总数据…') }}</p>
    </div>
  </div>
</template>

<style scoped>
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
.review-banner {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 18px;
  border-radius: 16px;
  font-size: 13.5px;
  color: #ffe2a6;
  background: linear-gradient(90deg, rgba(246, 182, 75, 0.16), rgba(246, 182, 75, 0.04));
  border: 1px solid rgba(246, 182, 75, 0.3);
  cursor: pointer;
  transition: border-color 0.2s, transform 0.2s;
}
.review-banner:hover {
  border-color: rgba(246, 182, 75, 0.55);
  transform: translateY(-1px);
}
.review-banner p {
  flex: 1;
}
.review-banner strong {
  color: #fff;
}

.stat-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 14px;
}
.stat-card {
  display: flex;
  align-items: flex-start;
  gap: 13px;
  padding: 18px 16px;
  border-radius: 18px;
  background: rgba(255, 255, 255, 0.035);
  border: 1px solid var(--sol-border);
  transition: transform 0.25s var(--sol-ease-out), border-color 0.2s;
}
.stat-card[role='button'] {
  cursor: pointer;
}
.stat-card:hover {
  transform: translateY(-2px);
  border-color: var(--sol-border-strong);
}
.stat-card__icon {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 12px;
  color: #1a1206;
}
.stat-card__icon.gold {
  background: linear-gradient(135deg, #ffe0a0, #f6b64b);
}
.stat-card__icon.blue {
  background: linear-gradient(135deg, #a9c4ff, #5b8cff);
}
.stat-card__icon.violet {
  background: linear-gradient(135deg, #cbb8ff, #8b6cff);
}
.stat-card__icon.mint {
  background: linear-gradient(135deg, #a5f0dd, #3ecfb2);
}
.stat-card__icon.rose {
  background: linear-gradient(135deg, #ffc0cf, #e86a8a);
}
.stat-card small {
  font-size: 12px;
  color: var(--sol-text-3);
  letter-spacing: 0.04em;
}
.stat-card strong {
  display: block;
  margin-top: 2px;
  font-family: var(--sol-font-display);
  font-size: 24px;
  font-weight: 800;
  line-height: 1.15;
  letter-spacing: 0.01em;
}
.stat-card p {
  margin-top: 3px;
  font-size: 11.5px;
  color: var(--sol-text-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.dash-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px;
}
.dash-span-2 {
  grid-column: span 2;
}
.empty-line {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--sol-text-3);
  padding: 8px 0;
}
.empty-line a {
  color: var(--sol-gold-soft);
}
.link-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: 0;
  background: none;
  font-size: 12.5px;
  color: var(--sol-text-2);
  cursor: pointer;
}
.link-btn:hover {
  color: var(--sol-gold-soft);
}

/* Library bars */
.lib-bars {
  display: grid;
  gap: 12px;
}
.lib-bar {
  display: grid;
  grid-template-columns: 96px 1fr 54px;
  align-items: center;
  gap: 12px;
  width: 100%;
  border: 0;
  background: none;
  color: inherit;
  cursor: pointer;
  text-align: left;
}
.lib-bar__name {
  font-size: 13px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.lib-bar__track {
  height: 10px;
  border-radius: 6px;
  background: rgba(255, 255, 255, 0.06);
  overflow: hidden;
}
.lib-bar__track i {
  display: block;
  height: 100%;
  border-radius: 6px;
  opacity: 0.9;
  transition: width 0.6s var(--sol-ease-out);
}
.lib-bar__count {
  text-align: right;
  font-weight: 700;
  font-size: 14px;
}
.lib-bar__count small {
  font-weight: 400;
  font-size: 11px;
  color: var(--sol-text-3);
}
.lib-bar:hover .lib-bar__name {
  color: var(--sol-gold-soft);
}

/* Health */
.health {
  display: grid;
  gap: 13px;
  list-style: none;
  margin: 0;
  padding: 0;
}
.health li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  font-size: 13px;
  min-height: 24px;
}
.health__label {
  color: var(--sol-text-3);
  flex-shrink: 0;
}
.health__ok {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--sol-success);
  font-weight: 600;
}
.health__bad {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--sol-danger);
}
.health__value {
  text-align: right;
  min-width: 0;
  overflow-wrap: anywhere;
}
.health__value .bad {
  color: var(--sol-danger);
  font-style: normal;
}
.health__disk {
  display: flex;
  align-items: center;
  gap: 10px;
  flex: 1;
  max-width: 280px;
  font-size: 12px;
  color: var(--sol-text-2);
  white-space: nowrap;
}

/* Recent */
.recent-list,
.job-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 10px;
}
.recent-list li {
  display: flex;
  align-items: center;
}
.recent-item {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  padding: 3px 4px;
  border: 0;
  border-radius: 10px;
  background: none;
  color: inherit;
  text-align: left;
  cursor: pointer;
  transition: background 0.2s;
}
.recent-item:hover {
  background: rgba(255, 255, 255, 0.045);
}
.recent-list__thumb {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 48px;
  border-radius: 9px;
  font-weight: 800;
  font-size: 15px;
  color: rgba(255, 255, 255, 0.94);
  background: linear-gradient(150deg, #1c2a5e, #5a3aa6);
}
.recent-list__meta {
  flex: 1;
  min-width: 0;
  display: grid;
  line-height: 1.4;
}
.recent-list__meta strong {
  font-size: 13.5px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.recent-list__meta small {
  font-size: 11.5px;
  color: var(--sol-text-3);
}

.job-list li {
  display: grid;
  gap: 6px;
  padding-bottom: 10px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.05);
}
.job-list li:last-child {
  border-bottom: 0;
  padding-bottom: 0;
}
.job-list__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.job-list__msg {
  font-size: 12px;
  color: var(--sol-text-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* Sessions */
.sessions {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: 10px;
}
.session {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 11px 13px;
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid var(--sol-border);
}
.session__icon {
  display: inline-flex;
  color: var(--sol-gold);
}
.session__meta {
  flex: 1;
  min-width: 0;
  display: grid;
  line-height: 1.4;
}
.session__meta strong {
  font-size: 13.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.session__meta small {
  font-size: 11.5px;
  color: var(--sol-text-3);
}
.session__time {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11.5px;
  color: var(--sol-text-3);
  white-space: nowrap;
}
.session__stop {
  flex-shrink: 0;
  padding: 4px 9px;
  border-radius: 8px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: rgba(255, 255, 255, 0.05);
  color: var(--sol-text-2);
  font-size: 11.5px;
  cursor: pointer;
}
.session__stop:hover:not(:disabled) {
  color: #ffb4b4;
  border-color: rgba(242, 109, 109, 0.4);
  background: rgba(242, 109, 109, 0.12);
}
.session__stop:disabled {
  opacity: 0.55;
  cursor: wait;
}

/* Quick */
.quick-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.quick {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  height: 48px;
  border-radius: 14px;
  border: 1px solid var(--sol-border);
  background: rgba(255, 255, 255, 0.03);
  color: var(--sol-text-2);
  font-size: 13.5px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s;
}
.quick:hover {
  color: var(--sol-gold-soft);
  border-color: rgba(246, 182, 75, 0.35);
  background: rgba(246, 182, 75, 0.07);
  transform: translateY(-1px);
}

@media (max-width: 1280px) {
  .stat-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@media (max-width: 900px) {
  .dash-grid {
    grid-template-columns: 1fr;
  }
  .dash-span-2 {
    grid-column: auto;
  }
  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .quick-row {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .health__disk {
    max-width: 200px;
  }
}
</style>
