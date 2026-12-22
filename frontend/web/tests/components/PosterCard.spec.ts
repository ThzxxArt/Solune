import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { flushPromises } from '@vue/test-utils'
import PosterCard from '@/components/PosterCard.vue'
import type { Item } from '@/lib/types'
import { freshPinia, makeTestRouter } from '../helpers'

let pinia: ReturnType<typeof freshPinia>

const baseItem: Item = {
  id: 'it1',
  kind: 'movie',
  title: '测试电影',
  year: 2020,
  genres: ['剧情', '悬疑', '犯罪'],
  rating: 8.26,
  poster: 'poster-hash',
  progress: { percent: 0.5, finished: false, positionMs: 1000, durationMs: 2000 },
}

beforeEach(() => {
  pinia = freshPinia()
  localStorage.clear()
})

async function mountCard(props: Record<string, any>) {
  const router = await makeTestRouter('/')
  const push = vi.spyOn(router, 'push').mockResolvedValue(undefined as any)
  const wrapper = mount(PosterCard, {
    props: { item: baseItem, ...props },
    global: { plugins: [pinia, router] },
  })
  return { wrapper, push, router }
}

describe('PosterCard', () => {
  it('renders poster, rating, progress and caption, and navigates on click/enter', async () => {
    const { wrapper, push } = await mountCard({})
    expect(wrapper.classes()).toContain('pcard--poster')
    expect(wrapper.classes()).toContain('has-caption')
    expect(wrapper.find('.pcard__title').text()).toBe('测试电影')
    expect(wrapper.find('.pcard__sub').text()).toBe('2020 · 剧情')
    expect(wrapper.find('.pcard__rating').text()).toContain('8.3')
    expect(wrapper.find('.pcard__progress span').attributes('style')).toContain('width: 50%')
    expect(wrapper.find('.pcard__corner').exists()).toBe(false)
    const img = wrapper.find('img')
    expect(img.attributes('src')).toBe('/api/v1/media/images/poster-hash?size=md&token=')
    expect(img.attributes('loading')).toBe('lazy')

    await wrapper.trigger('click')
    expect(push).toHaveBeenCalledWith('/item/it1')
    await wrapper.trigger('keydown.enter')
    expect(push).toHaveBeenCalledTimes(2)
  })

  it('respects aspect, width, eager and showCaption props', async () => {
    const { wrapper } = await mountCard({
      aspect: 'square',
      width: '120px',
      eager: true,
      showCaption: false,
      item: { ...baseItem, extra: { artist: '歌手', trackCount: 3 }, kind: 'music', progress: undefined },
    })
    expect(wrapper.classes()).toContain('pcard--square')
    expect(wrapper.classes()).not.toContain('has-caption')
    expect(wrapper.attributes('style')).toContain('width: 120px')
    expect(wrapper.find('.pcard__caption').exists()).toBe(false)
    expect(wrapper.find('.pcard__progress').exists()).toBe(false)
    const img = wrapper.find('img')
    expect(img.attributes('src')).toContain('size=lg')
    expect(img.attributes('loading')).toBe('eager')
    expect(wrapper.find('.pcard__rating').exists()).toBe(true)
  })

  it('renders square item subtitle with artist and track count', async () => {
    const { wrapper } = await mountCard({
      aspect: 'square',
      item: {
        ...baseItem,
        kind: 'music',
        rating: undefined,
        extra: { artist: '歌手', trackCount: 12 },
        genres: ['流行'],
        progress: { percent: 0.756, finished: false, positionMs: 1, durationMs: 2 },
      },
    })
    expect(wrapper.find('.pcard__sub').text()).toBe('歌手 · 12 首')
    expect(wrapper.find('.pcard__rating').exists()).toBe(false)
    expect(wrapper.find('.pcard__progress span').attributes('style')).toContain('width: 76%')
  })

  it('renders square item with track count only', async () => {
    const { wrapper } = await mountCard({
      aspect: 'square',
      item: {
        ...baseItem,
        kind: 'music',
        year: undefined,
        genres: ['流行'],
        progress: undefined,
        extra: { trackCount: 5 },
      },
    })
    expect(wrapper.find('.pcard__sub').text()).toBe('5 首')
  })

  it('renders author for non-poster aspects and genre fallback', async () => {
    const { wrapper } = await mountCard({
      aspect: 'video',
      item: {
        ...baseItem,
        kind: 'short_video',
        year: 2021,
        extra: { author: '作者' },
        genres: ['搞笑'],
        progress: { percent: 0.2, finished: true, positionMs: 1, durationMs: 2 },
      },
    })
    expect(wrapper.classes()).toContain('pcard--video')
    expect(wrapper.find('.pcard__corner').text()).toBe('@作者')
    expect(wrapper.find('.pcard__sub').text()).toBe('作者 · 搞笑')
    expect(wrapper.find('.pcard__progress').exists()).toBe(false)
  })

  it('shows library-kind corner labels for series, variety and short_drama', async () => {
    for (const [libraryKind, label] of [
      ['series', '电视剧'],
      ['variety', '综艺'],
      ['short_drama', '短剧'],
    ] as const) {
      const { wrapper } = await mountCard({
        libraryKind,
        item: { ...baseItem, kind: 'movie.episode', year: 2020, genres: [], progress: undefined },
      })
      expect(wrapper.find('.pcard__corner').text()).toBe(label)
      expect(wrapper.find('.pcard__sub').text()).toBe('2020')
    }
  })

  it('shows author corner for short_video and hidden when absent, and custom corner overrides', async () => {
    const short = await mountCard({
      item: { ...baseItem, kind: 'short_video', extra: { author: '小A' }, genres: undefined, year: undefined },
    })
    expect(short.wrapper.find('.pcard__corner').text()).toBe('@小A')
    expect(short.wrapper.find('.pcard__sub').exists()).toBe(false)

    const shortNoAuthor = await mountCard({
      item: { ...baseItem, kind: 'short_video', extra: {}, genres: undefined },
    })
    expect(shortNoAuthor.wrapper.find('.pcard__corner').exists()).toBe(false)

    const custom = await mountCard({ corner: '4K', item: { ...baseItem, progress: undefined } })
    expect(custom.wrapper.find('.pcard__corner').text()).toBe('4K')
    expect(custom.wrapper.find('.pcard__sub').text()).toBe('2020 · 剧情')
  })

  it('renders tall aspect and falls back to backdrop when poster missing', async () => {
    const { wrapper } = await mountCard({
      aspect: 'tall',
      item: { ...baseItem, poster: null, backdrop: 'backdrop-hash', year: undefined, genres: [], progress: undefined },
    })
    expect(wrapper.classes()).toContain('pcard--tall')
    expect(wrapper.find('img').attributes('src')).toContain('/media/images/backdrop-hash')
    expect(wrapper.find('.pcard__sub').exists()).toBe(false)
    expect(wrapper.find('.pcard__progress').exists()).toBe(false)
  })

  it('uses libraryKind override when item kind has a suffix', async () => {
    const router = await makeTestRouter('/')
    const wrapper = mount(PosterCard, {
      props: { item: baseItem, libraryKind: 'series', aspect: 'poster' },
      global: { plugins: [pinia, router] },
    })
    expect(wrapper.find('.pcard__corner').text()).toBe('电视剧')
    await flushPromises()
  })
})
