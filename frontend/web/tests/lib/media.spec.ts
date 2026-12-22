import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  KIND_LABEL_FALLBACK,
  formatClock,
  formatDuration,
  formatDurationLong,
  formatSize,
  gradientFor,
  isEpisodeKind,
  isSeasonKind,
  isPhotoPoster,
  itemSubtitle,
  mediaUrl,
  ratingSourceLabel,
  remainingTime,
  subtitleForEpisode,
  timeAgo,
  topKind,
  yearOf,
} from '@/lib/media'
import type { Item } from '@/lib/types'

beforeEach(() => {
  localStorage.clear()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('mediaUrl / isPhotoPoster', () => {
  it('returns an empty string for missing source', () => {
    expect(mediaUrl(null)).toBe('')
    expect(mediaUrl(undefined)).toBe('')
    expect(mediaUrl('')).toBe('')
  })

  it('builds image URLs with token and size', () => {
    localStorage.setItem('solune.access', 'a b')
    expect(mediaUrl('abc123', 'lg')).toBe('/api/v1/media/images/abc123?size=lg&token=a%20b')
    expect(mediaUrl('abc123')).toBe('/api/v1/media/images/abc123?size=md&token=a%20b')
  })

  it('builds photo file URLs', () => {
    expect(mediaUrl('file:img-9', 'orig')).toBe('/api/v1/media/photos/img-9?size=orig&token=')
    expect(isPhotoPoster('file:img-9')).toBe(true)
    expect(isPhotoPoster('hash')).toBe(false)
    expect(isPhotoPoster(null)).toBe(false)
    expect(isPhotoPoster('')).toBe(false)
  })
})

describe('duration formatting', () => {
  it('formatDuration handles empty, short and long values', () => {
    expect(formatDuration()).toBe('')
    expect(formatDuration(null)).toBe('')
    expect(formatDuration(0)).toBe('')
    expect(formatDuration(-10)).toBe('')
    expect(formatDuration(65_000)).toBe('1:05')
    expect(formatDuration(3_725_000)).toBe('1:02:05')
    expect(formatDuration(600)).toBe('0:01')
  })

  it('formatDurationLong handles minutes and hours', () => {
    expect(formatDurationLong()).toBe('')
    expect(formatDurationLong(null)).toBe('')
    expect(formatDurationLong(0)).toBe('')
    expect(formatDurationLong(10_000)).toBe('1 分钟')
    expect(formatDurationLong(125_000)).toBe('2 分钟')
    expect(formatDurationLong(3_600_000)).toBe('1 小时')
    expect(formatDurationLong(5_400_000)).toBe('1 小时 30 分钟')
  })

  it('formatSize handles units', () => {
    expect(formatSize()).toBe('0 B')
    expect(formatSize(null)).toBe('0 B')
    expect(formatSize(0)).toBe('0 B')
    expect(formatSize(-5)).toBe('0 B')
    expect(formatSize(512)).toBe('512 B')
    expect(formatSize(1536)).toBe('1.5 KB')
    expect(formatSize(1024 * 100)).toBe('100 KB')
    expect(formatSize(1024 * 1024 * 2)).toBe('2.0 MB')
    expect(formatSize(1024 ** 4 * 2)).toBe('2.0 TB')
  })

  it('formatClock handles invalid, short and hour values', () => {
    expect(formatClock(Number.NaN)).toBe('0:00')
    expect(formatClock(Number.POSITIVE_INFINITY)).toBe('0:00')
    expect(formatClock(-3)).toBe('0:00')
    expect(formatClock(0)).toBe('0:00')
    expect(formatClock(61.9)).toBe('1:01')
    expect(formatClock(3_661)).toBe('1:01:01')
  })

  it('remainingTime calculates from progress/duration', () => {
    expect(remainingTime(30_000, 150_000)).toBe('2 分钟')
    expect(remainingTime(200_000, 150_000)).toBe('')
    expect(remainingTime(0, 0)).toBe('')
    expect(remainingTime(0, 3_660_000)).toBe('1 小时 1 分钟')
  })
})

describe('labels and kinds', () => {
  it('ratingSourceLabel maps known sources and falls back to uppercase', () => {
    expect(ratingSourceLabel('douban')).toBe('豆瓣')
    expect(ratingSourceLabel('TMDB')).toBe('TMDB')
    expect(ratingSourceLabel('nfo')).toBe('NFO')
    expect(ratingSourceLabel('imdb')).toBe('IMDb')
    expect(ratingSourceLabel('Bangumi')).toBe('Bangumi')
    expect(ratingSourceLabel('trakt')).toBe('TRAKT')
  })

  it('provides kind labels', () => {
    expect(KIND_LABEL_FALLBACK.movie).toBe('电影')
    expect(KIND_LABEL_FALLBACK.short_video).toBe('短视频')
  })

  it('topKind prefers libraryKind and strips suffixes', () => {
    expect(topKind('movie.episode', 'series')).toBe('series')
    expect(topKind('series.episode')).toBe('series')
    expect(topKind('series.season')).toBe('series')
    expect(topKind('music.track')).toBe('music')
    expect(topKind('photo.image')).toBe('photo')
    expect(topKind('movie')).toBe('movie')
    expect(topKind(null)).toBe('')
    expect(topKind(undefined)).toBe('')
  })

  it('isEpisodeKind / isSeasonKind detect suffixes', () => {
    expect(isEpisodeKind('series.episode')).toBe(true)
    expect(isEpisodeKind('movie')).toBe(false)
    expect(isEpisodeKind(null)).toBe(false)
    expect(isSeasonKind('series.season')).toBe(true)
    expect(isSeasonKind('series.episode')).toBe(false)
    expect(isSeasonKind(undefined)).toBe(false)
  })

  it('yearOf returns a string or empty', () => {
    expect(yearOf({ year: 2020 })).toBe('2020')
    expect(yearOf({ year: null })).toBe('')
    expect(yearOf({})).toBe('')
  })
})

describe('gradientFor', () => {
  it('is deterministic and handles empty seed', () => {
    expect(gradientFor('solune')).toBe(gradientFor('solune'))
    expect(gradientFor('solune')).toMatch(/^linear-gradient\(135deg, #[0-9a-f]{6}, #[0-9a-f]{6}\)$/)
    expect(gradientFor('')).toMatch(/^linear-gradient/)
    const set = new Set([gradientFor('a'), gradientFor('b'), gradientFor('c'), gradientFor('d'), gradientFor('e'), gradientFor('f'), gradientFor('g')])
    expect(set.size).toBeGreaterThan(1)
  })
})

describe('timeAgo', () => {
  const base = new Date('2026-06-15T12:00:00Z').getTime()

  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(base)
  })

  it('handles empty and invalid dates', () => {
    expect(timeAgo()).toBe('')
    expect(timeAgo(null)).toBe('')
    expect(timeAgo('not-a-date')).toBe('')
  })

  it('formats minutes, hours, days, months and years', () => {
    expect(timeAgo(new Date(base - 10_000).toISOString())).toBe('刚刚')
    expect(timeAgo(new Date(base - 5 * 60_000).toISOString())).toBe('5 分钟前')
    expect(timeAgo(new Date(base - 3 * 3_600_000).toISOString())).toBe('3 小时前')
    expect(timeAgo(new Date(base - 5 * 86_400_000).toISOString())).toBe('5 天前')
    expect(timeAgo(new Date(base - 65 * 86_400_000).toISOString())).toBe('2 个月前')
    expect(timeAgo(new Date(base - 400 * 86_400_000).toISOString())).toBe('1 年前')
    expect(timeAgo(new Date(base - 700 * 86_400_000).toISOString())).toBe('1 年前')
  })
})

describe('item subtitles', () => {
  it('subtitleForEpisode formats season and episode', () => {
    expect(subtitleForEpisode({ id: '1', kind: 'series.episode', title: 'E', seasonNumber: 2, episodeNumber: 5 })).toBe('第 2 季 · 第 5 集')
    expect(subtitleForEpisode({ id: '1', kind: 'series.episode', title: 'E' })).toBe('')
  })

  it('itemSubtitle handles episodes with episode number, air date or neither', () => {
    expect(itemSubtitle({ id: '1', kind: 'series.episode', title: 'E', seasonNumber: 1, episodeNumber: 3 })).toBe('第 1 季 · 第 3 集')
    expect(itemSubtitle({ id: '1', kind: 'series.episode', title: 'E', episodeNumber: 3 })).toBe('第 3 集')
    expect(itemSubtitle({ id: '1', kind: 'series.episode', title: 'E', airDate: '2024-01-01' })).toBe('2024-01-01')
    expect(itemSubtitle({ id: '1', kind: 'series.episode', title: 'E' })).toBe('')
  })

  it('itemSubtitle handles regular items with year and genres', () => {
    const item: Item = { id: '1', kind: 'movie', title: 'M', year: 2020, genres: ['A', 'B', 'C', 'D'] }
    expect(itemSubtitle(item)).toBe('2020 · A / B / C')
    expect(itemSubtitle({ id: '2', kind: 'movie', title: 'M', year: 2021 })).toBe('2021')
    expect(itemSubtitle({ id: '3', kind: 'movie', title: 'M', genres: ['Drama'] })).toBe('Drama')
    expect(itemSubtitle({ id: '4', kind: 'movie', title: 'M' })).toBe('')
  })
})
