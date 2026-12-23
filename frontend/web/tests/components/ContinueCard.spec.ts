import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import ContinueCard from '@/components/ContinueCard.vue'
import type { ContinueEntry } from '@/lib/types'
import { freshPinia, makeTestRouter } from '../helpers'

let pinia: ReturnType<typeof freshPinia>

const baseEntry: ContinueEntry = {
  item: {
    id: 'm1',
    kind: 'movie',
    title: '电影名',
    year: 2020,
    backdrop: 'bd',
    progress: { percent: 0.5, finished: false, positionMs: 50_000, durationMs: 200_000 },
  },
  progress: { percent: 0.5, finished: false, positionMs: 50_000, durationMs: 200_000 },
}

beforeEach(() => {
  pinia = freshPinia()
  localStorage.clear()
})

async function mountCard(entry: ContinueEntry, libraryKind?: string) {
  const router = await makeTestRouter('/')
  const push = vi.spyOn(router, 'push').mockResolvedValue(undefined as any)
  const wrapper = mount(ContinueCard, {
    props: { entry, libraryKind },
    global: { plugins: [pinia, router] },
  })
  return { wrapper, push }
}

describe('ContinueCard', () => {
  it('renders movie entry with fallback kind label, year and remaining time', async () => {
    const { wrapper, push } = await mountCard(baseEntry)
    expect(wrapper.find('h3').text()).toBe('电影名')
    expect(wrapper.find('.ccard__caption p').text()).toBe('电影 · 2020')
    expect(wrapper.find('.ccard__time').text()).toBe('剩余 3 分钟')
    expect(wrapper.find('.ccard__bar span').attributes('style')).toContain('width: 50%')
    const img = wrapper.find('img')
    expect(img.attributes('src')).toBe('/api/v1/media/images/bd?size=md&token=')
    expect(img.attributes('alt')).toBe('电影名')

    await wrapper.trigger('click')
    expect(push).toHaveBeenCalledWith('/play/m1')
    await wrapper.trigger('keydown.enter')
    expect(push).toHaveBeenCalledTimes(2)
  })

  it('renders episode entries with series title and season/episode subtitle', async () => {
    const entry: ContinueEntry = {
      series: { id: 's1', kind: 'series', title: '剧名', poster: 'series-poster' },
      item: {
        id: 'e1',
        kind: 'series.episode',
        title: '第一集',
        seasonNumber: 2,
        episodeNumber: 3,
        backdrop: null,
      },
      progress: { percent: 0, finished: false, positionMs: 0, durationMs: 0 },
    }
    const { wrapper } = await mountCard(entry)
    expect(wrapper.find('h3').text()).toBe('剧名')
    expect(wrapper.find('.ccard__caption p').text()).toBe('第 2 季 · 第 3 集 · 第一集')
    expect(wrapper.find('.ccard__time').text()).toBe('剩余')
    expect(wrapper.find('.ccard__bar span').attributes('style')).toContain('width: 0%')
    expect(wrapper.find('img').attributes('src')).toContain('series-poster')
    expect(wrapper.find('img').attributes('alt')).toBe('剧名')
  })

  it('falls back to item title/backdrop when there is no series and uses libraryKind', async () => {
    const entry: ContinueEntry = {
      item: {
        id: 'sv1',
        kind: 'short_video',
        title: '短视频',
        backdrop: 'sv-backdrop',
      },
      progress: { percent: 0.25, finished: false, positionMs: 25, durationMs: 100 },
    }
    const { wrapper } = await mountCard(entry, 'short_video')
    expect(wrapper.find('h3').text()).toBe('短视频')
    expect(wrapper.find('.ccard__caption p').text()).toBe('短视频')
    expect(wrapper.find('img').attributes('src')).toContain('sv-backdrop')
  })

  it('routes music track entries to the album detail page', async () => {
    const entry: ContinueEntry = {
      series: { id: 'al1', kind: 'music', title: '专辑', poster: 'album-poster' },
      item: { id: 'tr1', kind: 'music.track', title: '曲目一' },
      progress: { percent: 0.3, finished: false, positionMs: 30_000, durationMs: 100_000 },
    }
    const { wrapper, push } = await mountCard(entry)
    await wrapper.trigger('click')
    expect(push).toHaveBeenCalledWith('/item/al1')
  })

  it('falls back to item poster and empty kind label for unknown kinds', async () => {
    const entry: ContinueEntry = {
      item: { id: 'x1', kind: 'weird', title: '未知', poster: 'only-poster' },
      progress: { percent: 1, finished: true, positionMs: 100, durationMs: 100 },
    }
    const { wrapper } = await mountCard(entry)
    expect(wrapper.find('img').attributes('src')).toContain('only-poster')
    expect(wrapper.find('.ccard__caption p').text()).toBe('')
    expect(wrapper.find('.ccard__bar span').attributes('style')).toContain('width: 100%')
  })
})
