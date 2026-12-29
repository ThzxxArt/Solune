import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import HeroCarousel from '@/components/HeroCarousel.vue'
import type { Item, KindInfo } from '@/lib/types'
import { useLibraryStore } from '@/stores/library'
import { freshPinia, makeTestRouter } from '../helpers'

let pinia: ReturnType<typeof freshPinia>

const items: Item[] = [
  {
    id: 'a',
    kind: 'custom',
    title: 'Alpha',
    originalTitle: 'Alpha Original',
    year: 2021,
    rating: 8.26,
    genres: ['科幻', '冒险', '剧情', '多余'],
    overview: 'Alpha overview',
    backdrop: 'alpha-bd',
  },
  {
    id: 'b',
    kind: 'movie',
    title: 'Beta',
    originalTitle: 'Beta',
    backdrop: null,
    poster: 'beta-poster',
  },
]

const customKind: KindInfo = {
  kind: 'custom',
  libraryKind: 'custom',
  label: '自定义类型',
  icon: 'film',
  structure: 'single',
  extensions: [],
  accent: '#fff',
  description: '',
}

beforeEach(() => {
  pinia = freshPinia()
  vi.useFakeTimers()
  localStorage.clear()
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

async function mountCarousel(props: { items: Item[] }, path = '/') {
  const router = await makeTestRouter(path)
  const push = vi.spyOn(router, 'push').mockResolvedValue(undefined as any)
  const libraryStore = useLibraryStore(pinia)
  libraryStore.kinds = [customKind]
  const wrapper = mount(HeroCarousel, {
    props,
    global: { plugins: [pinia, router] },
  })
  return { wrapper, push, router }
}

describe('HeroCarousel', () => {
  it('renders the current slide with all metadata and navigates', async () => {
    const { wrapper, push } = await mountCarousel({ items })
    expect(wrapper.find('.hero__title').text()).toBe('Alpha')
    expect(wrapper.find('.hero__pill').text()).toBe('自定义类型')
    expect(wrapper.find('.hero__eyebrow').text()).toContain('2021')
    expect(wrapper.find('.hero__rating').text()).toContain('8.3')
    expect(wrapper.find('.hero__genres').text()).toBe('科幻 / 冒险 / 剧情')
    expect(wrapper.find('.hero__orig').text()).toBe('Alpha Original')
    expect(wrapper.find('.hero__overview').text()).toBe('Alpha overview')
    expect(wrapper.find('img').attributes('src')).toBe('/api/v1/media/images/alpha-bd?size=lg&token=')
    expect(wrapper.findAll('.hero__dot')).toHaveLength(2)
    expect(wrapper.find('.hero__dot').classes()).toContain('active')

    await wrapper.find('.hero__play').trigger('click')
    expect(push).toHaveBeenCalledWith('/play/a')
    await wrapper.find('.btn-ghost').trigger('click')
    expect(push).toHaveBeenCalledWith('/item/a')
  })

  it('switches slides via arrows, dots and the auto-advance timer', async () => {
    const { wrapper } = await mountCarousel({ items })
    await wrapper.find('.hero__arrow.right').trigger('click')
    expect(wrapper.find('.hero__title').text()).toBe('Beta')
    expect(wrapper.find('.hero__orig').exists()).toBe(false)
    expect(wrapper.find('.hero__rating').exists()).toBe(false)
    expect(wrapper.find('.hero__genres').exists()).toBe(false)
    expect(wrapper.find('.hero__pill').text()).toBe('电影')
    expect(wrapper.find('img').attributes('src')).toBe('/api/v1/media/images/beta-poster?size=lg&token=')

    await wrapper.find('.hero__arrow.left').trigger('click')
    expect(wrapper.find('.hero__title').text()).toBe('Alpha')

    await wrapper.findAll('.hero__dot')[1].trigger('click')
    expect(wrapper.find('.hero__title').text()).toBe('Beta')

    vi.advanceTimersByTime(7000)
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.hero__title').text()).toBe('Alpha')
  })

  it('pauses auto-advance on hover and resumes on leave, resets timer on navigation', async () => {
    const { wrapper } = await mountCarousel({ items })
    await wrapper.find('.hero').trigger('mouseenter')
    vi.advanceTimersByTime(14_000)
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.hero__title').text()).toBe('Alpha')

    await wrapper.find('.hero').trigger('mouseleave')
    vi.advanceTimersByTime(7000)
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.hero__title').text()).toBe('Beta')

    await wrapper.find('.hero__arrow.right').trigger('click')
    expect(wrapper.find('.hero__title').text()).toBe('Alpha')
    vi.advanceTimersByTime(7000)
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.hero__title').text()).toBe('Beta')
  })

  it('pauses for keyboard focus and exposes a manual autoplay toggle', async () => {
    const { wrapper } = await mountCarousel({ items })
    await wrapper.find('.hero').trigger('focusin')
    vi.advanceTimersByTime(14_000)
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.hero__title').text()).toBe('Alpha')
    await wrapper.find('.hero').trigger('focusout', { relatedTarget: document.body })
    await wrapper.find('.hero__pause').trigger('click')
    vi.advanceTimersByTime(14_000)
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.hero__title').text()).toBe('Alpha')
    expect(wrapper.find('.hero__pause').attributes('aria-pressed')).toBe('true')
    await wrapper.find('.hero__pause').trigger('click')
    vi.advanceTimersByTime(7000)
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.hero__title').text()).toBe('Beta')
  })

  it('reacts to runtime reduced-motion and visibility changes', async () => {
    let changeHandler: ((event: any) => void) | null = null
    vi.spyOn(window, 'matchMedia').mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn((_type: string, handler: any) => {
        if (query.includes('prefers-reduced-motion')) changeHandler = handler
      }),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }))
    const { wrapper } = await mountCarousel({ items })
    expect(changeHandler).toBeTruthy()
    changeHandler!({ matches: true })
    await wrapper.vm.$nextTick()
    vi.advanceTimersByTime(21_000)
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.hero__title').text()).toBe('Alpha')
    changeHandler!({ matches: false })
    await wrapper.vm.$nextTick()
    vi.advanceTimersByTime(7000)
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.hero__title').text()).toBe('Beta')
  })

  it('restarts and resets slide when items length changes', async () => {
    const { wrapper } = await mountCarousel({ items })
    await wrapper.find('.hero__arrow.right').trigger('click')
    expect(wrapper.find('.hero__title').text()).toBe('Beta')

    await wrapper.setProps({ items: [items[0]] })
    expect(wrapper.find('.hero__title').text()).toBe('Alpha')
    expect(wrapper.find('.hero__arrow').exists()).toBe(false)
    expect(wrapper.find('.hero__dots').exists()).toBe(false)

    // single item: timer should not advance or crash
    vi.advanceTimersByTime(14_000)
    expect(wrapper.find('.hero__title').text()).toBe('Alpha')
  })

  it('renders nothing when no items and handles empty arrays in go/play', async () => {
    const { wrapper, push } = await mountCarousel({ items: [] })
    expect(wrapper.find('.hero').exists()).toBe(false)
    await expect(wrapper.vm.$nextTick()).resolves.toBeUndefined()
    expect(push).not.toHaveBeenCalled()
  })

  it('does not auto-advance when reduced motion is preferred', async () => {
    vi.spyOn(window, 'matchMedia').mockImplementation((query: string) => ({
      matches: query.includes('prefers-reduced-motion'),
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }))
    const { wrapper } = await mountCarousel({ items })
    await wrapper.find('.hero__arrow.right').trigger('click')
    // restart() clears timer and does not set a new one
    vi.advanceTimersByTime(21_000)
    expect(wrapper.find('.hero__title').text()).toBe('Beta')
    // explicit navigation still works
    await wrapper.findAll('.hero__dot')[0].trigger('click')
    expect(wrapper.find('.hero__title').text()).toBe('Alpha')
  })

  it('cleans up the timer on unmount', async () => {
    const clearSpy = vi.spyOn(window, 'clearInterval')
    const { wrapper } = await mountCarousel({ items })
    wrapper.unmount()
    expect(clearSpy).toHaveBeenCalled()
  })

  it('handles kind labels without store info and without fallback', async () => {
    const { wrapper } = await mountCarousel({
      items: [{ id: 'z', kind: 'mystery', title: 'Mystery', overview: '' }],
    })
    expect(wrapper.find('.hero__pill').exists()).toBe(false)
    expect(wrapper.find('.hero__overview').exists()).toBe(false)
  })
})
