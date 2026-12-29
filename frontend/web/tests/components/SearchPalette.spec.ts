import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import SearchPalette from '@/components/SearchPalette.vue'
import { api } from '@/lib/api'
import { useUiStore } from '@/stores/ui'
import { freshPinia, makeTestRouter } from '../helpers'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn() }
})

const mockedApi = vi.mocked(api)
let pinia: ReturnType<typeof freshPinia>

const results = [
  { id: 'i1', kind: 'movie', title: '让子弹飞', year: 2010, rating: 9.0, poster: 'p1' },
  { id: 'i2', kind: 'custom', title: '未知类型', poster: null },
]

beforeEach(() => {
  vi.useFakeTimers()
  pinia = freshPinia()
  mockedApi.mockReset()
  localStorage.clear()
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

async function mountPalette() {
  const router = await makeTestRouter('/')
  const push = vi.spyOn(router, 'push').mockResolvedValue(undefined as any)
  const wrapper = mount(SearchPalette, {
    global: { plugins: [pinia, router], stubs: { teleport: true } },
  })
  const ui = useUiStore(pinia)
  return { wrapper, ui, push }
}

async function advance(ms = 160) {
  vi.advanceTimersByTime(ms)
  await flushPromises()
  await nextTick()
}

describe('SearchPalette', () => {
  it('opens and closes via keyboard shortcut and focuses the input', async () => {
    const focusSpy = vi.spyOn(HTMLInputElement.prototype, 'focus')
    const selectSpy = vi.spyOn(HTMLInputElement.prototype, 'select')
    const { wrapper, ui } = await mountPalette()
    expect(wrapper.find('.palette').exists()).toBe(false)

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'K', ctrlKey: true }))
    await nextTick()
    await flushPromises()
    await nextTick()
    expect(ui.paletteOpen).toBe(true)
    expect(wrapper.find('.palette').exists()).toBe(true)
    expect(focusSpy).toHaveBeenCalled()
    expect(selectSpy).toHaveBeenCalled()

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'K', metaKey: true }))
    await nextTick()
    expect(ui.paletteOpen).toBe(false)

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', metaKey: true }))
    await nextTick()
    expect(ui.paletteOpen).toBe(true)

    // unrelated key is ignored
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'x', ctrlKey: true }))
    expect(ui.paletteOpen).toBe(true)

    // Escape closes
    await wrapper.find('input').trigger('keydown', { key: 'Escape' })
    expect(ui.paletteOpen).toBe(false)

    // ESC button and overlay click also close
    ui.openPalette()
    await nextTick()
    await wrapper.find('.palette__esc').trigger('click')
    expect(ui.paletteOpen).toBe(false)
    ui.openPalette()
    await nextTick()
    await wrapper.find('.palette-overlay').trigger('mousedown')
    expect(ui.paletteOpen).toBe(false)

    wrapper.unmount()
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true }))
    expect(ui.paletteOpen).toBe(false)
  })

  it('consumes Escape in capture phase so lower overlays do not close too', async () => {
    const blocked = vi.fn()
    window.addEventListener('keydown', blocked)
    try {
      const { wrapper, ui } = await mountPalette()
      ui.openPalette()
      await nextTick()
      await wrapper.find('input').trigger('keydown', { key: 'Escape' })
      expect(ui.paletteOpen).toBe(false)
      expect(blocked).not.toHaveBeenCalled()
      wrapper.unmount()
    } finally {
      window.removeEventListener('keydown', blocked)
    }
  })

  it('renders search hints and submits hint chips with router navigation', async () => {
    const { wrapper, ui, push } = await mountPalette()
    ui.openPalette()
    await nextTick()
    expect(wrapper.find('.palette__label').text()).toBe('试试搜索')
    expect(wrapper.findAll('.chip')).toHaveLength(5)
    expect(wrapper.find('.palette__tips').text()).toContain('拼音首字母')

    await wrapper.findAll('.chip')[1].trigger('click')
    expect(ui.paletteOpen).toBe(false)
    expect(push).toHaveBeenCalledWith({ path: '/search', query: { q: 'rzdf' } })
  })

  it('debounces suggest queries, shows loading skeletons, results and opens items', async () => {
    let resolveFirst!: (value: any) => void
    mockedApi.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveFirst = resolve
        }),
    )
    const { wrapper, ui, push } = await mountPalette()
    ui.openPalette()
    await nextTick()
    const input = wrapper.find('input')

    // whitespace query resets
    await input.setValue('   ')
    expect(wrapper.find('.palette__hints').exists()).toBe(true)

    await input.setValue(' 让子 ')
    expect(wrapper.find('.palette__label').text()).toBe('正在搜索…')
    expect(wrapper.find('.palette__skeletons').exists()).toBe(true)
    vi.advanceTimersByTime(159)
    expect(mockedApi).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1)
    expect(mockedApi).toHaveBeenCalledWith('/search/suggest', { query: { q: '让子', limit: 8 } })
    await nextTick()
    expect(wrapper.find('.palette__skeletons').exists()).toBe(true)

    resolveFirst({ items: results })
    await flushPromises()
    await nextTick()
    expect(wrapper.find('.palette__label').text()).toBe('联想结果')
    expect(wrapper.findAll('.palette__item')).toHaveLength(2)
    expect(wrapper.find('.palette__item').text()).toContain('让子弹飞')
    expect(wrapper.find('.palette__item').text()).toContain('电影')
    expect(wrapper.find('.palette__item').text()).toContain('2010')
    expect(wrapper.find('.palette__item').text()).toContain('★ 9')

    // mouse hover changes active index, click opens item
    await wrapper.findAll('.palette__item')[1].trigger('mouseenter')
    expect(wrapper.findAll('.palette__item')[1].classes()).toContain('active')
    await wrapper.findAll('.palette__item')[1].trigger('click')
    expect(ui.paletteOpen).toBe(false)
    expect(push).toHaveBeenCalledWith('/item/i2')

    // keyboard navigation through results
    ui.openPalette()
    await input.setValue('abc')
    mockedApi.mockResolvedValueOnce({ items: results })
    await advance()
    await input.trigger('keydown', { key: 'ArrowDown' })
    expect(wrapper.findAll('.palette__item')[1].classes()).toContain('active')
    await input.trigger('keydown', { key: 'ArrowDown' })
    expect(wrapper.findAll('.palette__item')[0].classes()).toContain('active')
    await input.trigger('keydown', { key: 'ArrowUp' })
    expect(wrapper.findAll('.palette__item')[1].classes()).toContain('active')
    await input.trigger('keydown', { key: 'Enter' })
    expect(push).toHaveBeenLastCalledWith('/item/i2')
  })

  it('shows empty result state, submits search and handles Enter fallback', async () => {
    const { wrapper, ui, push } = await mountPalette()
    ui.openPalette()
    await nextTick()
    const input = wrapper.find('input')
    await input.setValue('找不到')
    mockedApi.mockResolvedValueOnce({ items: [] })
    await advance()
    expect(wrapper.find('.palette__label').text()).toBe('没有找到相关作品')
    const all = wrapper.find('.palette__all')
    expect(all.text()).toContain('搜索“找不到”的全部结果')
    await all.trigger('click')
    expect(ui.paletteOpen).toBe(false)
    expect(push).toHaveBeenLastCalledWith({ path: '/search', query: { q: '找不到' } })

    // Enter with no results submits current query
    ui.openPalette()
    await input.setValue('无结果')
    mockedApi.mockResolvedValueOnce({ items: [] })
    await advance()
    await input.trigger('keydown', { key: 'Enter' })
    expect(push).toHaveBeenLastCalledWith({ path: '/search', query: { q: '无结果' } })

    // Enter on whitespace-only does nothing
    ui.openPalette()
    await input.setValue('   ')
    await input.trigger('keydown', { key: 'Enter' })
    expect(push).toHaveBeenCalledTimes(2)
    expect(ui.paletteOpen).toBe(true)

    // Arrow keys with empty results do not crash
    await input.trigger('keydown', { key: 'ArrowDown' })
    await input.trigger('keydown', { key: 'ArrowUp' })
  })

  it('ignores IME Enter during composition and handles shortcuts after focus leaves input', async () => {
    const { wrapper, ui, push } = await mountPalette()
    ui.openPalette()
    await nextTick()
    const input = wrapper.find('input')
    await input.setValue('输入法')
    mockedApi.mockResolvedValueOnce({ items: results })
    await advance()

    await input.trigger('keydown', { key: 'Enter', isComposing: true })
    expect(ui.paletteOpen).toBe(true)
    expect(push).not.toHaveBeenCalled()

    // Arrow keys / Escape still work from window focus (e.g. after clicking dialog chrome or a button).
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', cancelable: true }))
    await nextTick()
    expect(wrapper.findAll('.palette__item')[1].classes()).toContain('active')
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', cancelable: true }))
    await nextTick()
    expect(push).toHaveBeenLastCalledWith('/item/i2')
    expect(ui.paletteOpen).toBe(false)

    ui.openPalette()
    await nextTick()
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', cancelable: true }))
    await nextTick()
    expect(ui.paletteOpen).toBe(false)
  })

  it('handles suggest failures and stale responses', async () => {
    const { wrapper, ui } = await mountPalette()
    ui.openPalette()
    await nextTick()
    const input = wrapper.find('input')
    await input.setValue('err')
    mockedApi.mockRejectedValueOnce(new Error('boom'))
    await advance()
    expect(wrapper.find('.palette__label').text()).toBe('没有找到相关作品')
    expect(wrapper.find('.palette__all').exists()).toBe(true)

    // stale response: query changes while request is pending
    let resolveStale!: (v: any) => void
    mockedApi.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveStale = resolve
        }),
    )
    await input.setValue('old')
    vi.advanceTimersByTime(160)
    expect(mockedApi).toHaveBeenCalledTimes(2)
    await input.setValue('new')
    resolveStale({ items: results })
    await flushPromises()
    await nextTick()
    // stale result must be ignored
    expect(wrapper.find('.palette__item').exists()).toBe(false)
    mockedApi.mockResolvedValueOnce({ items: [results[0]] })
    await advance()
    await nextTick()
    expect(wrapper.findAll('.palette__item')).toHaveLength(1)
  })

  it('clears old suggestions while a new query is pending and ignores stale responses', async () => {
    const { wrapper, ui } = await mountPalette()
    ui.openPalette()
    await nextTick()
    const input = wrapper.find('input')
    await input.setValue('first')
    mockedApi.mockResolvedValueOnce({ items: results })
    await advance()
    expect(wrapper.findAll('.palette__item')).toHaveLength(2)

    let resolveNext!: (v: any) => void
    mockedApi.mockImplementationOnce(() => new Promise((resolve) => (resolveNext = resolve)))
    await input.setValue('second')
    expect(wrapper.findAll('.palette__item')).toHaveLength(0)
    expect(wrapper.find('.palette__skeletons').exists()).toBe(true)
    await advance()
    expect(mockedApi).toHaveBeenLastCalledWith('/search/suggest', { query: { q: 'second', limit: 8 } })

    resolveNext({ items: [results[0]] })
    await flushPromises()
    await nextTick()
    expect(wrapper.findAll('.palette__item')).toHaveLength(1)
    expect(wrapper.findAll('.palette__item')[0].text()).toContain('让子弹飞')
  })

  it('clears debounce when query becomes empty before firing', async () => {
    const { wrapper, ui } = await mountPalette()
    ui.openPalette()
    await nextTick()
    const input = wrapper.find('input')
    await input.setValue('abc')
    vi.advanceTimersByTime(100)
    await input.setValue('')
    vi.advanceTimersByTime(200)
    expect(mockedApi).not.toHaveBeenCalled()
    expect(wrapper.find('.palette__hints').exists()).toBe(true)
  })

  it('cancels pending debounce and discards in-flight suggestions after closing the palette', async () => {
    const { wrapper, ui } = await mountPalette()
    ui.openPalette()
    await nextTick()
    const input = wrapper.find('input')

    // Close before the debounce fires: the timer must be cancelled.
    await input.setValue('未发送')
    await nextTick()
    ui.closePalette()
    await nextTick()
    vi.advanceTimersByTime(300)
    await flushPromises()
    expect(mockedApi).not.toHaveBeenCalled()

    // Close while the request is pending: its late response must not mutate the next session.
    ui.openPalette()
    await nextTick()
    const reopenedInput = wrapper.find('input')
    let resolvePending!: (v: any) => void
    mockedApi.mockImplementationOnce(() => new Promise((resolve) => (resolvePending = resolve)))
    await reopenedInput.setValue('延迟')
    vi.advanceTimersByTime(160)
    expect(mockedApi).toHaveBeenCalledWith('/search/suggest', { query: { q: '延迟', limit: 8 } })
    ui.closePalette()
    await nextTick()
    resolvePending({ items: results })
    await flushPromises()
    await nextTick()
    ui.openPalette()
    await nextTick()
    expect(wrapper.findAll('.palette__item')).toHaveLength(0)
    expect(wrapper.find('.palette__label').text()).not.toBe('正在搜索…')
    // Closing reset the interrupted query so the reopened palette shows fresh hints instead of
    // a dead "no results" state.
    expect((wrapper.find('input').element as HTMLInputElement).value).toBe('')
    expect(wrapper.find('.palette__hints').exists()).toBe(true)
  })

  it('does not submit empty values and handles result items without year/rating', async () => {
    const { wrapper, ui, push } = await mountPalette()
    ui.openPalette()
    await nextTick()
    const input = wrapper.find('input')
    await input.setValue('custom')
    mockedApi.mockResolvedValueOnce({ items: [results[1]] })
    await advance()
    expect(wrapper.find('.palette__item').text()).toContain('custom')
    expect(wrapper.find('.palette__item').text()).not.toContain('★')
    await input.setValue('  ')
    await input.trigger('keydown', { key: 'Enter' })
    expect(push).not.toHaveBeenCalled()
  })
})
