import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ShortsView from '@/views/ShortsView.vue'
import { api } from '@/lib/api'
import { useLibraryStore } from '@/stores/library'
import { useUiStore } from '@/stores/ui'
import type { Item, KindInfo, Library, PlaybackDecision } from '@/lib/types'
import { freshPinia, makeTestRouter, touchEvent } from '../helpers'

const hlsState = vi.hoisted(() => {
  class FakeHls {
    static supported = true
    static instances: FakeHls[] = []
    static isSupported() {
      return FakeHls.supported
    }
    options: any
    source = ''
    media: any = null
    destroyed = false
    constructor(options: any) {
      this.options = options
      FakeHls.instances.push(this)
    }
    loadSource(url: string) {
      this.source = url
    }
    attachMedia(media: any) {
      this.media = media
    }
    destroy() {
      this.destroyed = true
    }
  }
  return { FakeHls }
})

vi.mock('hls.js', () => ({ default: hlsState.FakeHls }))

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn() }
})

const mockedApi = vi.mocked(api)
let pinia: ReturnType<typeof freshPinia>

const shortKind: KindInfo = {
  kind: 'short_video',
  libraryKind: 'short_video',
  label: '短视频',
  icon: 'clapperboard',
  structure: 'single',
  extensions: [],
  accent: '#f00',
  description: '',
}
const shortLib: Library = { id: 'sv', name: '短视频库', kind: 'short_video', itemCount: 2 }

const shorts: Item[] = [
  { id: 's1', kind: 'short_video', title: '短视频一', overview: '第一条简介', extra: { author: '作者A' } },
  { id: 's2', kind: 'short_video', title: '短视频二' },
]

function decision(itemId: string, overrides: Partial<PlaybackDecision> = {}): PlaybackDecision {
  return {
    itemId,
    fileId: `file-${itemId}`,
    mode: 'direct',
    reasons: [],
    container: 'mp4',
    videoCodec: 'h264',
    audioCodec: 'aac',
    hasVideo: true,
    url: `https://media.test/${itemId}.mp4`,
    playbackId: `pb-${itemId}`,
    token: null,
    subtitles: [],
    progress: null,
    next: null,
    source: { width: 1080, height: 1920, durationMs: 60_000, container: 'mp4', videoCodec: 'h264', audioCodec: 'aac' },
    ...overrides,
  }
}

function defaultApi(overrides: {
  items?: () => any
  decide?: (itemId: string) => any
  favorite?: (method: string) => any
} = {}) {
  return async (path: string, options?: any) => {
    if (path === '/libraries') return { items: [shortLib], kinds: [shortKind] }
    if (path === '/libraries/sv/items') {
      return overrides.items ? overrides.items() : { items: shorts }
    }
    if (path === '/playback/decide') {
      const itemId = options?.body?.itemId
      return overrides.decide ? overrides.decide(itemId) : decision(itemId)
    }
    if (path.startsWith('/items/') && path.includes('/favorite')) {
      return overrides.favorite ? overrides.favorite(options?.method) : {}
    }
    return {}
  }
}

beforeEach(() => {
  pinia = freshPinia()
  mockedApi.mockReset()
  hlsState.FakeHls.instances = []
  hlsState.FakeHls.supported = true
  localStorage.clear()
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  delete (navigator as any).mediaSession
})

async function mountView(apiImpl = defaultApi(), opts: { loadedStore?: boolean; libs?: Library[] } = {}) {
  const router = await makeTestRouter('/shorts')
  const push = vi.spyOn(router, 'push').mockResolvedValue(undefined as any)
  mockedApi.mockImplementation(apiImpl)
  const libraryStore = useLibraryStore(pinia)
  if (opts.loadedStore) {
    libraryStore.loaded = true
    libraryStore.libraries = opts.libs ?? [shortLib]
    libraryStore.kinds = [shortKind]
  }
  const wrapper = mount(ShortsView, { global: { plugins: [pinia, router] } })
  return { wrapper, router, push, libraryStore }
}

function controlVideo(video: HTMLVideoElement) {
  let paused = true
  let time = 0
  let dur = 60
  Object.defineProperty(video, 'paused', { configurable: true, get: () => paused, set: (v) => (paused = v) })
  Object.defineProperty(video, 'currentTime', { configurable: true, get: () => time, set: (v) => (time = v) })
  Object.defineProperty(video, 'duration', { configurable: true, get: () => dur, set: (v) => (dur = v) })
  const play = vi.fn(async () => {
    paused = false
    video.dispatchEvent(new Event('play'))
  })
  const pause = vi.fn(() => {
    paused = true
    video.dispatchEvent(new Event('pause'))
  })
  video.play = play
  video.pause = pause
  return {
    play,
    pause,
    setTime: (v: number) => (time = v),
    setDuration: (v: number) => (dur = v),
    setPaused: (v: boolean) => (paused = v),
  }
}

describe('ShortsView', () => {
  it('shows loading spinner then plays the first short via direct link', async () => {
    let resolveItems!: (v: any) => void
    const apiImpl = defaultApi({ items: () => new Promise((r) => (resolveItems = r)) })
    const { wrapper, push } = await mountView(apiImpl)
    expect(wrapper.find('.shorts-state .spinner').exists()).toBe(true)
    await flushPromises()
    expect(wrapper.text()).toContain('正在准备短视频流')
    resolveItems({ items: shorts })
    await flushPromises()
    await flushPromises()

    expect(mockedApi).toHaveBeenCalledWith('/libraries')
    expect(mockedApi).toHaveBeenCalledWith('/libraries/sv/items', { query: { sort: 'recent', page_size: 60 } })
    expect(mockedApi).toHaveBeenCalledWith('/playback/decide', expect.objectContaining({ method: 'POST' }))
    const video = wrapper.find('video').element as HTMLVideoElement
    expect(video.src).toContain('https://media.test/s1.mp4')
    expect(video.muted).toBe(true)
    expect(wrapper.find('.shorts-index').text()).toBe('1 / 2')
    expect(wrapper.find('.shorts-author').text()).toBe('@作者A')
    expect(wrapper.find('.shorts-title').text()).toBe('短视频一')
    expect(wrapper.find('.shorts-meta p').text()).toBe('第一条简介')
    expect(wrapper.find('.shorts-progress span').attributes('style')).toContain('width: 0%')
    expect(wrapper.find('.shorts-bigplay').exists()).toBe(false)
    expect(wrapper.find('.shorts-nav button').attributes('disabled')).toBeDefined()

    await wrapper.find('.rail-btn[aria-label="查看详情"]').trigger('click')
    expect(push).toHaveBeenCalledWith('/item/s1')
  })

  it('hydrates favorite state and loads the next page when advancing past the end', async () => {
    const extra: Item = { id: 's3', kind: 'short_video', title: '短视频三', extra: { author: '作者C' } }
    let itemCalls = 0
    const { wrapper } = await mountView(async (path: string, options?: any) => {
      if (path === '/libraries') return { items: [shortLib], kinds: [shortKind] }
      if (path === '/libraries/sv/items') {
        itemCalls += 1
        if (itemCalls === 1) return { items: shorts, total: 3 }
        expect(options.query).toEqual({ sort: 'recent', page: 2, page_size: 60 })
        return { items: [extra], total: 3 }
      }
      if (path === '/me/favorites') return { items: [{ ...shorts[0], favorite: true }] }
      if (path === '/playback/decide') return decision(options?.body?.itemId)
      return {}
    })
    await flushPromises()
    await flushPromises()
    expect(wrapper.find('.shorts-index').text()).toBe('1 / 2')
    expect(wrapper.findAll('.rail-btn')[0].classes()).toContain('on')
    expect(wrapper.findAll('.rail-btn')[0].attributes('aria-label')).toBe('取消收藏')

    await wrapper.get('[aria-label="下一条"]').trigger('click')
    await flushPromises()
    await flushPromises()
    expect(wrapper.find('.shorts-index').text()).toBe('2 / 2')

    await wrapper.get('[aria-label="下一条"]').trigger('click')
    await flushPromises()
    await flushPromises()
    await flushPromises()
    expect(itemCalls).toBe(2)
    expect(mockedApi).toHaveBeenCalledWith('/libraries/sv/items', {
      query: { sort: 'recent', page: 2, page_size: 60 },
    })
    expect(wrapper.find('.shorts-index').text()).toBe('3 / 3')
  })

  it('does not start playback when unmounted while loading items', async () => {
    let resolveItems!: (value: any) => void
    const { wrapper } = await mountView(defaultApi({ items: () => new Promise((r) => (resolveItems = r)) }))
    await flushPromises()
    expect(resolveItems).toBeTypeOf('function')
    wrapper.unmount()
    resolveItems({ items: shorts })
    await flushPromises()
    await flushPromises()
    expect(mockedApi).not.toHaveBeenCalledWith('/playback/decide', expect.anything())
  })

  it('falls back for missing author/overview and defaults progress styles', async () => {
    const single: Item = { id: 'only', kind: 'short_video', title: '唯一', extra: {} }
    const { wrapper } = await mountView(
      defaultApi({
        items: () => ({ items: [single] }),
        decide: (id) => decision(id, { mode: 'direct' }),
      }),
    )
    await flushPromises()
    await flushPromises()
    expect(wrapper.find('.shorts-author').text()).toBe('@拾光')
    expect(wrapper.find('.shorts-meta p').exists()).toBe(false)
    expect(wrapper.findAll('.shorts-nav button')[0].attributes('disabled')).toBeDefined()
    expect(wrapper.findAll('.shorts-nav button')[1].attributes('disabled')).toBeDefined()
  })

  it('uses hls.js for remux decisions and falls back to direct src when unsupported', async () => {
    const { wrapper } = await mountView(
      defaultApi({
        decide: (id) => decision(id, { mode: 'remux', url: `https://media.test/hls/${id}.m3u8` }),
      }),
    )
    await flushPromises()
    await flushPromises()
    expect(hlsState.FakeHls.instances).toHaveLength(1)
    const hls = hlsState.FakeHls.instances[0]
    expect(hls.options).toEqual({ maxBufferLength: 20 })
    expect(hls.source).toBe('https://media.test/hls/s1.m3u8')
    expect(hls.media).toBe(wrapper.find('video').element)
    expect(wrapper.find('video').element.src).toBe('')

    // unsupported HLS sets src directly
    hlsState.FakeHls.supported = false
    pinia = freshPinia()
    const second = await mountView(
      defaultApi({
        decide: (id) => decision(id, { mode: 'remux', url: `https://media.test/hls2/${id}.m3u8` }),
      }),
    )
    await flushPromises()
    await flushPromises()
    expect(hlsState.FakeHls.instances).toHaveLength(1)
    expect(second.wrapper.find('video').element.src).toContain('https://media.test/hls2/s1.m3u8')
  })

  it('pauses when autoplay is rejected and resumes on play events/toggle', async () => {
    let resolveDecide!: (v: any) => void
    const apiImpl = defaultApi({
      decide: () => new Promise((r) => (resolveDecide = r)),
    })
    const { wrapper } = await mountView(apiImpl)
    await flushPromises()
    // video rendered while decision pending
    const video = wrapper.find('video').element as HTMLVideoElement
    const ctl = controlVideo(video)
    ctl.play.mockRejectedValueOnce(new Error('blocked'))
    resolveDecide(decision('s1'))
    await flushPromises()
    await flushPromises()
    expect(wrapper.find('.shorts-bigplay').exists()).toBe(true)

    // big play button triggers play, play event clears paused state
    ctl.play.mockImplementation(async () => {
      ctl.setPaused(false)
      video.dispatchEvent(new Event('play'))
    })
    await wrapper.find('.shorts-bigplay').trigger('click')
    await flushPromises()
    expect(ctl.play).toHaveBeenCalled()
    expect(wrapper.find('.shorts-bigplay').exists()).toBe(false)

    // click video pauses (not paused → pause)
    ctl.setPaused(false)
    await wrapper.find('video').trigger('click')
    expect(ctl.pause).toHaveBeenCalled()
    expect(wrapper.find('.shorts-bigplay').exists()).toBe(true)

    // clicking video while paused plays
    ctl.setPaused(true)
    await wrapper.find('video').trigger('click')
    await flushPromises()
    expect(ctl.play.mock.calls.length).toBeGreaterThan(1)

    // pause event updates state
    ctl.setPaused(false)
    await wrapper.find('video').trigger('pause')
    expect(wrapper.find('.shorts-bigplay').exists()).toBe(true)
  })

  it('shows an overlay when playback activation fails and retries successfully', async () => {
    let failDecide = true
    const { wrapper } = await mountView(
      defaultApi({
        decide: (itemId) => {
          if (failDecide) {
            failDecide = false
            return Promise.reject(new Error('决策失败'))
          }
          return decision(itemId)
        },
      }),
    )
    await flushPromises()
    await flushPromises()
    expect(wrapper.find('.shorts-play-error').text()).toContain('决策失败')
    await wrapper.find('.shorts-play-error button').trigger('click')
    await flushPromises()
    await flushPromises()
    expect(wrapper.find('.shorts-play-error').exists()).toBe(false)
    expect(wrapper.find('.shorts-title').text()).toBe('短视频一')
  })

  it('shows the retry overlay when the video element reports an error', async () => {
    const { wrapper } = await mountView()
    await flushPromises()
    await flushPromises()
    await wrapper.find('video').trigger('error')
    expect(wrapper.find('.shorts-play-error').exists()).toBe(true)
    expect(wrapper.find('.shorts-play-error').text()).toContain('视频加载失败')
    await wrapper.find('.shorts-play-error button').trigger('click')
    await flushPromises()
    await flushPromises()
    expect(wrapper.find('.shorts-play-error').exists()).toBe(false)
  })

  it('ignores duplicate favorite requests while a toggle is pending', async () => {
    let resolveFavorite!: (v: any) => void
    let calls = 0
    const { wrapper } = await mountView(
      defaultApi({
        favorite: () => {
          calls += 1
          return new Promise((resolve) => (resolveFavorite = resolve))
        },
      }),
    )
    await flushPromises()
    await flushPromises()
    const likeBtn = wrapper.find('.rail-btn[aria-label="收藏"]')
    await likeBtn.trigger('click')
    await likeBtn.trigger('click')
    expect(calls).toBe(1)
    resolveFavorite({})
    await flushPromises()
    expect(calls).toBe(1)
    expect(wrapper.find('.rail-btn[aria-label="取消收藏"]').exists()).toBe(true)
  })

  it('handles decide errors, load errors, retry and missing library states', async () => {
    const { wrapper } = await mountView(
      defaultApi({
        decide: () => Promise.reject(new Error('决策失败')),
      }),
    )
    await flushPromises()
    await flushPromises()
    const ui = useUiStore(pinia)
    expect(ui.toasts.some((t) => t.tone === 'error' && t.message === '决策失败')).toBe(true)
    expect(wrapper.find('.shorts-stage').exists()).toBe(true)

    // load error + retry
    pinia = freshPinia()
    let fail = true
    const errorCase = await mountView(
      defaultApi({
        items: () => {
          if (fail) {
            fail = false
            throw new Error('列表失败')
          }
          return { items: shorts }
        },
      }),
    )
    await flushPromises()
    expect(errorCase.wrapper.find('.shorts-state h2').text()).toBe('加载失败')
    expect(errorCase.wrapper.text()).toContain('列表失败')
    await errorCase.wrapper.find('.shorts-state button').trigger('click')
    await flushPromises()
    await flushPromises()
    expect(errorCase.wrapper.find('.shorts-stage').exists()).toBe(true)

    // no short library from the start: shows the empty "no library" state instead of spinning forever
    pinia = freshPinia()
    const noLib = await mountView(
      defaultApi({
        items: () => ({ items: [] }),
      }),
      { loadedStore: true, libs: [] },
    )
    await flushPromises()
    expect(noLib.wrapper.find('.shorts-state .spinner').exists()).toBe(false)
    expect(noLib.wrapper.find('.shorts-state h2').text()).toBe('还没有短视频库')
    expect(noLib.wrapper.find('.shorts-state a').attributes('href')).toBe('/admin/')

    // library exists but empty: empty state; removing library shows no-library state
    pinia = freshPinia()
    const empty = await mountView(defaultApi({ items: () => ({ items: [] }) }))
    await flushPromises()
    expect(empty.wrapper.find('.shorts-state h2').text()).toBe('短视频库还是空的')
    expect(empty.wrapper.find('.shorts-state button').text()).toBe('刷新')
    expect(empty.wrapper.find('.shorts-state a').exists()).toBe(false)
    empty.libraryStore.libraries = []
    await flushPromises()
    expect(empty.wrapper.find('.shorts-state h2').text()).toBe('还没有短视频库')
    expect(empty.wrapper.find('.shorts-state a').attributes('href')).toBe('/admin/')
  })

  it('navigates with nav buttons, ended events, wheel, keyboard and touch', async () => {
    let now = 1000
    vi.spyOn(Date, 'now').mockImplementation(() => now)
    const { wrapper } = await mountView()
    await flushPromises()
    await flushPromises()
    const video = wrapper.find('video').element as HTMLVideoElement
    const ctl = controlVideo(video)

    // next button
    await wrapper.findAll('.shorts-nav button')[1].trigger('click')
    await flushPromises()
    expect(wrapper.find('.shorts-title').text()).toBe('短视频二')
    expect(wrapper.find('.shorts-index').text()).toBe('2 / 2')
    expect(wrapper.findAll('.shorts-nav button')[1].attributes('disabled')).toBeDefined()

    // prev button
    await wrapper.findAll('.shorts-nav button')[0].trigger('click')
    await flushPromises()
    expect(wrapper.find('.shorts-title').text()).toBe('短视频一')

    // ended advances; ended on last wraps to first
    await wrapper.find('video').trigger('ended')
    await flushPromises()
    expect(wrapper.find('.shorts-title').text()).toBe('短视频二')
    await wrapper.find('video').trigger('ended')
    await flushPromises()
    expect(wrapper.find('.shorts-title').text()).toBe('短视频一')

    // wheel: small delta ignored, forward then cooldown then back
    const page = wrapper.find('.shorts-page')
    await page.trigger('wheel', { deltaY: 10 })
    expect(wrapper.find('.shorts-title').text()).toBe('短视频一')
    now = 2000
    await page.trigger('wheel', { deltaY: 40 })
    await flushPromises()
    expect(wrapper.find('.shorts-title').text()).toBe('短视频二')
    now = 2100 // inside 650ms cooldown
    await page.trigger('wheel', { deltaY: -40 })
    await flushPromises()
    expect(wrapper.find('.shorts-title').text()).toBe('短视频二')
    now = 3000
    await page.trigger('wheel', { deltaY: -40 })
    await flushPromises()
    expect(wrapper.find('.shorts-title').text()).toBe('短视频一')

    // keyboard
    const press = async (key: string) => {
      const event = new KeyboardEvent('keydown', { key, cancelable: true })
      window.dispatchEvent(event)
      await flushPromises()
      return event
    }
    await press('ArrowDown')
    expect(wrapper.find('.shorts-title').text()).toBe('短视频二')
    await press('ArrowUp')
    expect(wrapper.find('.shorts-title').text()).toBe('短视频一')
    await press('x')

    // mute via keyboard and rail button
    expect(wrapper.find('.shorts-video').element.muted).toBe(true)
    await press('m')
    expect(wrapper.find('.shorts-video').element.muted).toBe(false)
    expect(wrapper.find('.rail-btn[aria-label="静音"]').exists()).toBe(true)
    await wrapper.find('.rail-btn[aria-label="静音"]').trigger('click')
    expect(wrapper.find('.shorts-video').element.muted).toBe(true)
    expect(wrapper.find('.rail-btn[aria-label="取消静音"]').exists()).toBe(true)

    // space on a focused button must keep native button activation
    ctl.setPaused(true)
    const playCallsBefore = ctl.play.mock.calls.length
    const railButton = wrapper.find('.rail-btn').element as HTMLButtonElement
    const buttonSpace = new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true })
    railButton.dispatchEvent(buttonSpace)
    await flushPromises()
    expect(buttonSpace.defaultPrevented).toBe(false)
    expect(ctl.play).toHaveBeenCalledTimes(playCallsBefore)

    // space toggles play/pause on the page
    const space = await press(' ')
    expect(space.defaultPrevented).toBe(true)
    await flushPromises()
    expect(ctl.play).toHaveBeenCalled()
    ctl.setPaused(false)
    await press(' ')
    expect(ctl.pause).toHaveBeenCalled()

    // timeupdate progress
    ctl.setDuration(100)
    ctl.setTime(25)
    await wrapper.find('video').trigger('timeupdate')
    expect(wrapper.find('.shorts-progress span').attributes('style')).toContain('width: 25%')
    ctl.setDuration(0)
    await wrapper.find('video').trigger('timeupdate')
    expect(wrapper.find('.shorts-progress span').attributes('style')).toContain('width: 25%')

    // touch swipe up/down and tap handling
    const root = page.element
    const start = (x: number, y: number) => root.dispatchEvent(touchEvent('touchstart', [{ clientX: x, clientY: y }]))
    const end = (x: number, y: number) => root.dispatchEvent(touchEvent('touchend', [{ clientX: x, clientY: y }]))
    start(100, 300)
    end(100, 150) // swipe up → next
    await flushPromises()
    expect(wrapper.find('.shorts-title').text()).toBe('短视频二')
    start(100, 150)
    end(100, 320) // swipe down → prev
    await flushPromises()
    expect(wrapper.find('.shorts-title').text()).toBe('短视频一')
    // horizontal move ignored
    start(100, 100)
    end(160, 100)
    await flushPromises()
    expect(wrapper.find('.shorts-title').text()).toBe('短视频一')
  })

  it('likes via rail, double click and double tap', async () => {
    let now = 1000
    vi.spyOn(Date, 'now').mockImplementation(() => now)
    const { wrapper } = await mountView()
    await flushPromises()
    await flushPromises()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')

    const likeBtn = wrapper.find('.rail-btn[aria-label="收藏"]')
    await likeBtn.trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/items/s1/favorite', { method: 'POST' })
    expect(toastSpy).toHaveBeenCalledWith('已收藏', 'success', 1600)
    expect(wrapper.find('.rail-btn[aria-label="取消收藏"]').classes()).toContain('on')
    expect(wrapper.find('.rail-btn[aria-label="取消收藏"]').text()).toContain('已收藏')

    await wrapper.find('.rail-btn[aria-label="取消收藏"]').trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/items/s1/favorite', { method: 'DELETE' })
    expect(toastSpy).toHaveBeenCalledWith('已取消收藏', 'success', 1600)

    // like failure
    mockedApi.mockRejectedValueOnce(new Error('收藏失败'))
    await wrapper.find('.rail-btn[aria-label="收藏"]').trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('收藏失败', 'error')

    // double click on video
    await wrapper.find('video').trigger('dblclick')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/items/s1/favorite', { method: 'POST' })

    // double tap (two taps within 320ms)
    const root = wrapper.find('.shorts-page').element
    const tap = () => {
      root.dispatchEvent(touchEvent('touchstart', [{ clientX: 50, clientY: 50 }]))
      root.dispatchEvent(touchEvent('touchend', [{ clientX: 52, clientY: 51 }]))
    }
    now = 5000
    tap()
    now = 5100
    const callsBefore = mockedApi.mock.calls.length
    tap()
    await flushPromises()
    expect(mockedApi.mock.calls.length).toBeGreaterThan(callsBefore)

    // single tap after long gap only records; missing changedTouches ignored
    now = 9000
    const endMissing = new Event('touchend')
    Object.defineProperty(endMissing, 'changedTouches', { value: [] })
    root.dispatchEvent(endMissing)
    await flushPromises()
  })

  it('ignores touch taps on controls and does not double-like from touch followed by dblclick', async () => {
    let now = 8000
    vi.spyOn(Date, 'now').mockImplementation(() => now)
    const { wrapper } = await mountView()
    await flushPromises()
    await flushPromises()
    mockedApi.mockClear()
    const root = wrapper.find('.shorts-page').element
    const button = wrapper.find('.rail-btn').element
    // Touching a real control must not enter the swipe/double-tap state machine.
    button.dispatchEvent(touchEvent('touchstart', [{ clientX: 10, clientY: 10 }]))
    button.dispatchEvent(touchEvent('touchend', [{ clientX: 10, clientY: 10 }]))
    button.dispatchEvent(touchEvent('touchstart', [{ clientX: 10, clientY: 10 }]))
    button.dispatchEvent(touchEvent('touchend', [{ clientX: 10, clientY: 10 }]))
    expect(mockedApi).not.toHaveBeenCalled()

    // Double tap on the video likes once; the synthetic dblclick immediately after is ignored.
    const tap = () => {
      root.dispatchEvent(touchEvent('touchstart', [{ clientX: 50, clientY: 50 }]))
      root.dispatchEvent(touchEvent('touchend', [{ clientX: 52, clientY: 51 }]))
    }
    tap()
    now += 100
    tap()
    await flushPromises()
    const favorites = () => mockedApi.mock.calls.filter(([path]) => String(path).includes('/favorite'))
    expect(favorites()).toHaveLength(1)
    await wrapper.find('video').trigger('dblclick')
    await flushPromises()
    expect(favorites()).toHaveLength(1)

    // A later mouse double-click (not part of a touch sequence) still likes.
    now += 1000
    await wrapper.find('video').trigger('dblclick')
    await flushPromises()
    expect(favorites()).toHaveLength(2)
  })

  it('reports progress, stops session and destroys media on unmount', async () => {
    const pauseProto = vi.spyOn(HTMLMediaElement.prototype, 'pause')
    const { wrapper } = await mountView(
      defaultApi({
        decide: (id) => decision(id, { mode: 'remux', playbackId: 'pb-stop', url: `https://media.test/hls/${id}.m3u8` }),
      }),
    )
    await flushPromises()
    await flushPromises()
    const video = wrapper.find('video').element as HTMLVideoElement
    controlVideo(video).setTime(12.5)
    const hls = hlsState.FakeHls.instances[0]
    const removeSpy = vi.spyOn(video, 'removeAttribute')
    const loadSpy = vi.spyOn(video, 'load')

    wrapper.unmount()
    await flushPromises()
    expect(hls.destroyed).toBe(true)
    expect(removeSpy).toHaveBeenCalledWith('src')
    expect(loadSpy).toHaveBeenCalled()
    expect(pauseProto).toHaveBeenCalled()
    expect(mockedApi).toHaveBeenCalledWith('/playback/progress', {
      method: 'POST',
      body: {
        itemId: 's1',
        fileId: 'file-s1',
        positionMs: 12500,
        durationMs: 60000,
        finished: false,
      },
    })
    expect(mockedApi).toHaveBeenCalledWith('/playback/sessions/pb-stop/stop', { method: 'POST' })
  })

  it('skips progress and stop on unmount when no playbackId and position is small', async () => {
    const { wrapper } = await mountView(
      defaultApi({
        decide: (id) => decision(id, { playbackId: null }),
      }),
    )
    await flushPromises()
    await flushPromises()
    const video = wrapper.find('video').element as HTMLVideoElement
    controlVideo(video).setTime(0.2)
    const apiCallsBefore = mockedApi.mock.calls.filter(([p]) => p === '/playback/progress' || p.includes('/stop')).length
    wrapper.unmount()
    await flushPromises()
    const apiCallsAfter = mockedApi.mock.calls.filter(([p]) => p === '/playback/progress' || p.includes('/stop')).length
    expect(apiCallsAfter).toBe(apiCallsBefore)
  })

  it('stops the previous playback session and reports progress when swiping to the next short', async () => {
    const { wrapper } = await mountView(
      defaultApi({
        decide: (id) => decision(id, { playbackId: `pb-${id}` }),
      }),
    )
    await flushPromises()
    await flushPromises()
    const video = wrapper.find('video').element as HTMLVideoElement
    controlVideo(video).setTime(3.5)
    await wrapper.findAll('.shorts-nav button')[1].trigger('click')
    await flushPromises()
    await flushPromises()
    expect(wrapper.find('.shorts-title').text()).toBe('短视频二')
    expect(mockedApi).toHaveBeenCalledWith('/playback/progress', {
      method: 'POST',
      body: {
        itemId: 's1',
        fileId: 'file-s1',
        positionMs: 3500,
        durationMs: 60000,
        finished: false,
      },
    })
    expect(mockedApi).toHaveBeenCalledWith('/playback/sessions/pb-s1/stop', { method: 'POST' })
    expect(mockedApi).not.toHaveBeenCalledWith('/playback/sessions/pb-s2/stop', { method: 'POST' })
  })

  it('ignores held arrow-key repeats and duplicate video error events', async () => {
    const { wrapper } = await mountView()
    await flushPromises()
    await flushPromises()
    const decideCalls = () => mockedApi.mock.calls.filter(([p]) => p === '/playback/decide').length
    const before = decideCalls()
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', repeat: true }))
    await flushPromises()
    expect(decideCalls()).toBe(before)

    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const video = wrapper.find('video')
    await video.trigger('error')
    await video.trigger('error')
    expect(wrapper.find('.shorts-play-error').exists()).toBe(true)
    expect(toastSpy.mock.calls.filter(([message]) => message === '视频加载失败，请检查媒体文件后重试')).toHaveLength(1)
  })

  it('stops the playback session on unmount even for short positions', async () => {
    const { wrapper } = await mountView(
      defaultApi({
        decide: (id) => decision(id, { playbackId: 'pb-small' }),
      }),
    )
    await flushPromises()
    await flushPromises()
    const video = wrapper.find('video').element as HTMLVideoElement
    controlVideo(video).setTime(0.2)
    wrapper.unmount()
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/playback/sessions/pb-small/stop', { method: 'POST' })
    expect(
      mockedApi.mock.calls.some(([p]) => p === '/playback/progress'),
    ).toBe(false)
  })

  it('publishes shorts metadata and media-session actions, then cleans up on unmount', async () => {
    const handlers = new Map<string, (details?: any) => void>()
    const session = {
      metadata: null as any,
      playbackState: 'none',
      setPositionState: vi.fn(),
      setActionHandler: vi.fn((action: string, handler: ((details?: any) => void) | null) => {
        if (handler) handlers.set(action, handler)
        else handlers.delete(action)
      }),
    }
    class FakeMetadata {
      title = ''
      artist = ''
      album = ''
      artwork: any[] = []
      constructor(init: any) {
        Object.assign(this, init)
      }
    }
    vi.stubGlobal('MediaMetadata', FakeMetadata)
    Object.defineProperty(navigator, 'mediaSession', { configurable: true, value: session })

    const { wrapper } = await mountView()
    await flushPromises()
    await flushPromises()
    expect(session.metadata).toMatchObject({ title: '短视频一', artist: '作者A', album: '短视频' })
    expect(handlers.has('play')).toBe(true)
    expect(handlers.has('pause')).toBe(true)
    expect(handlers.has('nexttrack')).toBe(true)
    expect(handlers.has('previoustrack')).toBe(true)
    expect(handlers.has('seekto')).toBe(true)
    expect(handlers.has('seekbackward')).toBe(true)
    expect(handlers.has('seekforward')).toBe(true)

    const video = wrapper.find('video').element as HTMLVideoElement
    const ctl = controlVideo(video)
    ctl.setDuration(120)
    ctl.setTime(30)
    await wrapper.find('video').trigger('timeupdate')
    expect(session.setPositionState).toHaveBeenCalledWith({ duration: 120, position: 30, playbackRate: 1 })

    handlers.get('seekto')?.({ seekTime: 999 })
    expect(video.currentTime).toBe(120)
    handlers.get('seekbackward')?.({ seekOffset: 15 })
    expect(video.currentTime).toBe(105)
    handlers.get('seekforward')?.({})
    expect(video.currentTime).toBe(115)

    handlers.get('nexttrack')?.()
    await flushPromises()
    await flushPromises()
    expect(wrapper.find('.shorts-title').text()).toBe('短视频二')
    expect(session.metadata).toMatchObject({ title: '短视频二', album: '短视频' })
    expect(session.metadata.artist).toBe('拾光')

    handlers.get('play')?.()
    expect(ctl.play).toHaveBeenCalled()
    handlers.get('stop')?.()
    expect(ctl.pause).toHaveBeenCalled()
    expect(video.currentTime).toBe(0)

    wrapper.unmount()
    await flushPromises()
    expect(session.metadata).toMatchObject({ title: '', artist: '', album: '' })
    expect(session.playbackState).toBe('none')
    expect(handlers.size).toBe(0)
  })
})
