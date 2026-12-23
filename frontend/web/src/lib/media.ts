import { API_BASE, tokenRevision, tokenStore } from './api'
import { withBase } from './runtime'
import { t } from './i18n'
import type { Item } from './types'

export type ImageSize = 'sm' | 'md' | 'lg' | 'orig'

/** Build an authenticated URL for a poster/backdrop hash or a `file:<id>` photo reference. */
export function mediaUrl(source: string | null | undefined, size: ImageSize = 'md'): string {
  if (!source) return ''
  // Read the revision so Vue computeds using mediaUrl re-render after token refresh/logout.
  void tokenRevision.value
  const token = encodeURIComponent(tokenStore.get())
  if (source.startsWith('file:')) {
    const fileId = source.slice(5)
    return `${API_BASE}/media/photos/${fileId}?size=${size}&token=${token}`
  }
  return `${API_BASE}/media/images/${source}?size=${size}&token=${token}`
}

export function artworkUrl(source: string | null | undefined): string {
  if (!source) return ''
  if (/^(https?:|blob:|data:)/i.test(source)) return source
  if (source.startsWith('/')) return withBase(source)
  return mediaUrl(source, 'md')
}

export function isPhotoPoster(source: string | null | undefined): boolean {
  return !!source && source.startsWith('file:')
}

export function formatDuration(ms?: number | null): string {
  if (!ms || ms <= 0) return ''
  const totalSeconds = Math.round(ms / 1000)
  const hours = Math.floor(totalSeconds / 3600)
  const minutes = Math.floor((totalSeconds % 3600) / 60)
  const seconds = totalSeconds % 60
  if (hours > 0) return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
  return `${minutes}:${String(seconds).padStart(2, '0')}`
}

export function formatDurationLong(ms?: number | null): string {
  if (!ms || ms <= 0) return ''
  const totalMinutes = Math.round(ms / 60000)
  const hours = Math.floor(totalMinutes / 60)
  const minutes = totalMinutes % 60
  if (hours > 0) {
    return minutes > 0
      ? t('{hours} 小时 {minutes} 分钟', { hours, minutes })
      : t('{hours} 小时', { hours })
  }
  return t('{minutes} 分钟', { minutes: Math.max(1, minutes) })
}

export function formatSize(bytes?: number | null): string {
  if (!bytes || bytes <= 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  const exponent = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)))
  const value = bytes / 1024 ** exponent
  return `${value >= 100 || exponent === 0 ? Math.round(value) : value.toFixed(1)} ${units[exponent]}`
}

export function formatClock(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return '0:00'
  const total = Math.floor(seconds)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
  return `${m}:${String(s).padStart(2, '0')}`
}

export function remainingTime(progressMs: number, durationMs: number): string {
  const remaining = Math.max(0, (durationMs || 0) - (progressMs || 0))
  return formatDurationLong(remaining)
}

export function ratingSourceLabel(key: string): string {
  const map: Record<string, string> = {
    douban: t('豆瓣'),
    tmdb: 'TMDB',
    nfo: 'NFO',
    imdb: 'IMDb',
    bangumi: 'Bangumi',
  }
  return map[key.toLowerCase()] || key.toUpperCase()
}

export const KIND_LABEL_FALLBACK: Record<string, string> = {
  get movie() {
    return t('电影')
  },
  get series() {
    return t('电视剧')
  },
  get variety() {
    return t('综艺')
  },
  get short_drama() {
    return t('短剧')
  },
  get short_video() {
    return t('短视频')
  },
  get music() {
    return t('音乐')
  },
  get photo() {
    return t('图片')
  },
}

/** Map a library/item kind to a top-level kind (strip `.episode`, `.season` …). */
export function topKind(kind?: string | null, libraryKind?: string | null): string {
  if (libraryKind) return libraryKind
  if (!kind) return ''
  for (const suffix of ['.episode', '.season', '.track', '.image']) {
    if (kind.endsWith(suffix)) return kind.slice(0, -suffix.length)
  }
  return kind
}

export function isEpisodeKind(kind?: string | null): boolean {
  return !!kind && kind.endsWith('.episode')
}

export function isSeasonKind(kind?: string | null): boolean {
  return !!kind && kind.endsWith('.season')
}

export function yearOf(item: { year?: number | null }): string {
  return item.year ? String(item.year) : ''
}

/** Deterministic gradient pair from a string (used for avatars & placeholders). */
export function gradientFor(seed: string): string {
  let hash = 0
  for (const ch of seed || 'solune') hash = (hash * 31 + ch.codePointAt(0)!) >>> 0
  const palettes = [
    ['#f6b64b', '#f08a4b'],
    ['#5b8cff', '#8b6cff'],
    ['#3ecfb2', '#2b8fc9'],
    ['#e86a8a', '#8b6cff'],
    ['#ffd27a', '#c86dd7'],
    ['#62d4e8', '#5b8cff'],
  ]
  const [a, b] = palettes[hash % palettes.length]
  return `linear-gradient(135deg, ${a}, ${b})`
}

export function timeAgo(iso?: string | null): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const diff = Date.now() - date.getTime()
  const minutes = Math.floor(diff / 60000)
  if (minutes < 1) return t('刚刚')
  if (minutes < 60) return t('{minutes} 分钟前', { minutes })
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return t('{hours} 小时前', { hours })
  const days = Math.floor(hours / 24)
  if (days < 30) return t('{days} 天前', { days })
  const months = Math.floor(days / 30)
  if (months < 12) return t('{months} 个月前', { months })
  return t('{years} 年前', { years: Math.floor(months / 12) })
}

export function subtitleForEpisode(episode: Item): string {
  const parts: string[] = []
  if (episode.seasonNumber) parts.push(t('第 {season} 季', { season: episode.seasonNumber }))
  if (episode.episodeNumber) parts.push(t('第 {episode} 集', { episode: episode.episodeNumber }))
  return parts.join(' · ')
}

/** Short contextual line for an item: episode position, track number, or year / genres. */
export function itemSubtitle(item: Item): string {
  if (isEpisodeKind(item.kind)) {
    if (item.episodeNumber) {
      const parts: string[] = []
      if (item.seasonNumber) parts.push(t('第 {season} 季', { season: item.seasonNumber }))
      parts.push(t('第 {episode} 集', { episode: item.episodeNumber }))
      return parts.join(' · ')
    }
    if (item.airDate) return item.airDate
    return ''
  }
  const bits: string[] = []
  if (item.year) bits.push(String(item.year))
  if (item.genres?.length) bits.push(item.genres.slice(0, 3).join(' / '))
  return bits.join(' · ')
}
