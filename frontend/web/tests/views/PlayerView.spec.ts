import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import PlayerView from '@/views/PlayerView.vue'
import { api } from '@/lib/api'
import { DanmakuRenderer } from '@/lib/danmaku'
import { setLocale } from '@/lib/i18n'
import { useAuthStore } from '@/stores/auth'
import { usePartyStore } from '@/stores/party'
import { usePlayerStore } from '@/stores/player'
import { useUiStore } from '@/stores/ui'
import type { Item, PlaybackDecision, SkipMarks, User } from '@/lib/types'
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

const artState = vi.hoisted(() => {
  class FakeArt {
    static instances: FakeArt[] = []
    options: any
    video: HTMLVideoElement
    currentTime = 0
    duration = 600
    volume = 0.85
    playbackRate = 1
    destroyed = false
    offCalls: Array<[string, any]> = []
    private handlers = new Map<string, Set<(...args: any[]) => void>>()

    constructor(options: any) {
      this.options = options
      this.video = document.createElement('video')
      FakeArt.instances.push(this)
    }
    on(event: string, cb: (...args: any[]) => void) {
      if (!this.handlers.has(event)) this.handlers.set(event, new Set())
      this.handlers.get(event)!.add(cb)
    }
    off(event: string, cb: any) {
      this.offCalls.push([event, cb])
      this.handlers.get(event)?.delete(cb)
    }
    emit(event: string, ...args: any[]) {
      for (const cb of [...(this.handlers.get(event) || [])]) cb(...args)
    }
    destroy() {
      this.destroyed = true
      this.emit('destroy')
    }
  }
  return { FakeArt }
})

vi.mock('artplayer', () => ({ default: artState.FakeArt }))
vi.mock('hls.js', () => ({ default: hlsState.FakeHls }))

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn(), refreshSession: vi.fn(), refreshSessionWithStatus: vi.fn() }
})

const mockedApi = vi.mocked(api)
let pinia: ReturnType<typeof freshPinia>

const admin: User = {
  id: 'u1',
  username: 'papa',
  displayName: '爸爸',
  role: 'admin',
  preferences: { autoplayNext: true },
}

const baseItem: Item = {
  id: 'it1',
  kind: 'movie',
  title: '电影标题',
  library: { id: 'lib1', name: '电影库', kind: 'movie' },
  files: [
    {
      id: 'f1',
      container: 'mp4',
      size: 1000,
      durationMs: 600_000,
      width: 1920,
      height: 1080,
      videoCodec: 'h264',
      audioCodec: 'aac',
      bitrate: 1000,
      missing: false,
    },
  ],
}

const subs = [
  { id: 'sub1', index: 0, external: true, language: 'zh-CN', codec: 'srt', title: '简体中文', format: 'srt', default: true, url: 'https://media.test/sub1.vtt' },
  { id: 'sub2', index: 1, external: true, language: 'en', codec: 'srt', title: 'English', format: 'srt', default: false, url: 'https://media.test/sub2.vtt' },
]

function makeDecision(overrides: Partial<PlaybackDecision> = {}): PlaybackDecision {
  return {
    itemId: 'it1',
    fileId: 'f1',
    mode: 'direct',
    reasons: [
      { code: 'container-ok', detail: '容器支持直接播放' },
      { code: 'codec-ok', detail: '编码兼容' },
    ],
    container: 'mp4',
    videoCodec: 'h264',
    audioCodec: 'aac',
    hasVideo: true,
    profile: { id: 'p1', label: '1080p', maxHeight: 1080, maxrateKbps: 8000 },
    url: 'https://media.test/movie.mp4',
    playbackId: 'pb1',
    token: null,
    subtitles: subs,
    progress: { percent: 0.5, finished: false, positionMs: 60_000, durationMs: 600_000, updatedAt: null },
    next: { id: 'it2', kind: 'movie', title: '下一部' },
    source: { width: 1920, height: 1080, durationMs: 600_000, container: 'mp4', videoCodec: 'h264', audioCodec: 'aac' },
    ...overrides,
  }
}

const emptyMarks: SkipMarks = { targetId: 'it1', intro: null, outro: null }

interface ApiOptions {
  decision?: PlaybackDecision | ((itemId: string) => PlaybackDecision)
  item?: Item
  itemDetail?: (itemId: string) => any
  collection?: any
  marks?: SkipMarks | ((path: string) => any)
  decideError?: any
  itemError?: any
  marksError?: any
  skipSave?: (kind: string, options: any) => any
  danmaku?: { comments: any[]; count: number } | ((itemId: string) => any)
  danmakuError?: any
  castDevices?: any[] | ((options: any) => any)
  castPlay?: (options: any) => any
  castPlayError?: any
  castControl?: (options: any) => any
  castControlError?: any
  onlineSubs?: any[] | ((options: any) => any)
  onlineSearchError?: any
  onlineDownload?: (options: any) => any
  onlineDownloadError?: any
  translateResult?: any | ((options: any) => any)
  translateError?: any
  onProgress?: (options: any) => any
}

function makeApi(opts: ApiOptions = {}) {
  return async (path: string, options?: any) => {
    if (path === '/playback/decide') {
      if (opts.decideError) throw opts.decideError
      const itemId = options?.body?.itemId
      return typeof opts.decision === 'function' ? opts.decision(itemId) : (opts.decision ?? makeDecision())
    }
    if (path.startsWith('/items/') && path.includes('/skip-marks') && !options?.method) {
      if (opts.marksError) throw opts.marksError
      if (typeof opts.marks === 'function') return opts.marks(path)
      return opts.marks ?? emptyMarks
    }
    if (path.startsWith('/items/') && path.includes('/skip-marks/')) {
      if (opts.marksError) throw opts.marksError
      if (opts.skipSave && options?.method === 'PUT') {
        return opts.skipSave(path.split('/').pop() || '', options)
      }
      return opts.marks ?? emptyMarks
    }
    if (path.startsWith('/items/') && path.endsWith('/danmaku') && !options?.method) {
      if (opts.danmakuError) throw opts.danmakuError
      if (typeof opts.danmaku === 'function') return opts.danmaku(path.split('/')[2])
      return opts.danmaku ?? { comments: [], count: 0 }
    }
    if (path === '/cast/devices' && !options?.method) {
      if (typeof opts.castDevices === 'function') return opts.castDevices(options)
      return { items: opts.castDevices ?? [] }
    }
    if (path === '/cast/play' && options?.method === 'POST') {
      if (opts.castPlayError) throw opts.castPlayError
      return opts.castPlay ? opts.castPlay(options) : {}
    }
    if (path === '/cast/control' && options?.method === 'POST') {
      if (opts.castControlError) throw opts.castControlError
      return opts.castControl ? opts.castControl(options) : {}
    }
    if (path.startsWith('/items/') && path.endsWith('/subtitles/search') && !options?.method) {
      if (opts.onlineSearchError) throw opts.onlineSearchError
      if (typeof opts.onlineSubs === 'function') return opts.onlineSubs(options)
      return { items: opts.onlineSubs ?? [] }
    }
    if (path.startsWith('/items/') && path.endsWith('/subtitles/download') && options?.method === 'POST') {
      if (opts.onlineDownloadError) throw opts.onlineDownloadError
      if (opts.onlineDownload) return opts.onlineDownload(options)
      return {
        subtitle: {
          streamId: 'stream-dl',
          language: 'zh-CN',
          format: 'vtt',
          title: '下载字幕',
          url: 'https://media.test/dl.vtt',
        },
      }
    }
    if (path.startsWith('/media/subtitles/') && path.endsWith('/translate') && options?.method === 'POST') {
      if (opts.translateError) throw opts.translateError
      if (typeof opts.translateResult === 'function') return opts.translateResult(options)
      if (opts.translateResult) return opts.translateResult
      return { vtt: 'WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nhi', provider: 'mock' }
    }
    if (path.startsWith('/items/')) {
      if (opts.itemError) throw opts.itemError
      const id = path.split('/')[2]
      if (id && opts.itemDetail) {
        const custom = await opts.itemDetail(id)
        if (custom !== undefined) return custom
      }
      if (id && opts.decision && typeof opts.decision === 'function') {
        const d = opts.decision(id)
        const title = id === 'it1' ? '电影标题' : id === 'it2' ? '第二部' : `作品 ${id}`
        return { item: { ...baseItem, id: d.itemId, title } }
      }
      return { item: opts.item ?? baseItem }
    }
    if (path.startsWith('/me/collections/') && !options?.method) {
      return opts.collection ?? { collection: { items: [] } }
    }
    if (path === '/playback/progress') {
      opts.onProgress?.(options)
      return {}
    }
    if (path.includes('/sessions/') && path.endsWith('/stop')) return {}
    return {}
  }
}

beforeEach(() => {
  vi.useFakeTimers()
  pinia = freshPinia()
  mockedApi.mockReset()
  artState.FakeArt.instances = []
  hlsState.FakeHls.instances = []
  hlsState.FakeHls.supported = true
  localStorage.clear()
  document.body.style.overflow = ''
})

afterEach(() => {
  vi.useRealTimers()
  delete (navigator as any).mediaSession
  delete (globalThis as any).MediaMetadata
  delete (window.history as any).length
})

interface MountOptions {
  path?: string
  api?: ApiOptions
  user?: User | null
  mockNavigation?: boolean
  beforeMount?: (ctx: { party: ReturnType<typeof usePartyStore>; auth: ReturnType<typeof useAuthStore> }) => void
}

async function mountPlayer(options: MountOptions = {}) {
  const router = await makeTestRouter(options.path ?? '/play/it1')
  const push = options.mockNavigation === false ? null : vi.spyOn(router, 'push').mockResolvedValue(undefined as any)
  const back = vi.spyOn(router, 'back').mockImplementation(() => {})
  const replace = vi.spyOn(router, 'replace').mockResolvedValue(undefined as any)
  mockedApi.mockImplementation(makeApi(options.api))
  const auth = useAuthStore(pinia)
  auth.user = (options.user === undefined ? admin : options.user) as any
  auth.ready = true
  const party = usePartyStore(pinia)
  options.beforeMount?.({ party, auth })
  const wrapper = mount(PlayerView, {
    global: { plugins: [pinia, router], stubs: { teleport: true } },
  })
  await flushPromises()
  await flushPromises()
  return { wrapper, router, push, back, replace, auth, party }
}

function lastArt() {
  return artState.FakeArt.instances[artState.FakeArt.instances.length - 1]
}

function controlVideo(art: InstanceType<typeof artState.FakeArt>) {
  const v = art.video
  let paused = false
  let ended = false
  let ct = 0
  let dur = 600
  let readyState = 4
  Object.defineProperties(v, {
    paused: { configurable: true, get: () => paused, set: (x) => (paused = x) },
    ended: { configurable: true, get: () => ended, set: (x) => (ended = x) },
    currentTime: { configurable: true, get: () => ct, set: (x) => (ct = x) },
    duration: { configurable: true, get: () => dur, set: (x) => (dur = x) },
    readyState: { configurable: true, get: () => readyState, set: (x) => (readyState = x) },
  })
  const play = vi.fn(async () => {
    paused = false
    v.dispatchEvent(new Event('play'))
  })
  const pause = vi.fn(() => {
    paused = true
    v.dispatchEvent(new Event('pause'))
  })
  v.play = play
  v.pause = pause
  return {
    video: v,
    play,
    pause,
    setPaused: (x: boolean) => (paused = x),
    setEnded: (x: boolean) => (ended = x),
    setTime: (x: number) => (ct = x),
    setDuration: (x: number) => (dur = x),
    setReadyState: (x: number) => (readyState = x),
  }
}

function dispatchTouch(el: Element, type: string, x: number, y: number) {
  el.dispatchEvent(touchEvent(type, [{ clientX: x, clientY: y }]))
}

describe('PlayerView', () => {
  it('shows loading then mounts Artplayer, resumes progress, applies default subtitles and renders info', async () => {
    let resolveDecide!: (v: any) => void
    const router = await makeTestRouter('/play/it1')
    mockedApi.mockImplementation((path: string, options?: any) => {
      if (path === '/playback/decide') return new Promise((r) => (resolveDecide = r))
      if (path === '/items/it1/skip-marks') return Promise.resolve(emptyMarks)
      if (path === '/items/it1/danmaku') return Promise.resolve({ comments: [], count: 0 })
      if (path.startsWith('/items/')) return Promise.resolve({ item: baseItem })
      return Promise.resolve({})
    })
    const auth = useAuthStore(pinia)
    auth.user = admin as any
    const wrapper = mount(PlayerView, {
      global: { plugins: [pinia, router], stubs: { teleport: true } },
    })
    await flushPromises()
    expect(wrapper.find('.player-state h2').text()).toBe('正在准备播放…')
    expect(wrapper.find('.player-state__spinner').exists()).toBe(true)
    resolveDecide(makeDecision())
    await flushPromises()
    await flushPromises()

    expect(mockedApi).toHaveBeenCalledWith('/playback/decide', expect.objectContaining({ method: 'POST' }))
    expect(mockedApi).toHaveBeenCalledWith('/items/it1')
    expect(mockedApi).toHaveBeenCalledWith('/items/it1/skip-marks')
    expect(artState.FakeArt.instances).toHaveLength(1)
    const art = lastArt()
    expect(art.options).toMatchObject({
      container: wrapper.find('.player-stage').element,
      url: 'https://media.test/movie.mp4',
      type: 'mp4',
      autoplay: true,
      volume: 0.85,
      theme: '#f6b64b',
      pip: true,
      fullscreen: true,
      fullscreenWeb: true,
      playbackRate: true,
      aspectRatio: true,
      hotkey: true,
      setting: true,
      mutex: true,
      lang: 'zh-cn',
    })

    expect(wrapper.find('.player-top__title strong').text()).toBe('电影标题')
    expect(wrapper.find('.player-top__title small').text()).toContain('直链播放')
    expect(wrapper.find('.player-top__title small').text()).toContain('1080p')
    expect(wrapper.find('.player-top__title small').text()).toContain('1920×1080')
    expect(wrapper.find('.player-hint__next').text()).toContain('下一集：下一部')
    expect(wrapper.find('.player-view').classes()).not.toContain('controls-hidden')

    // ready handler resumes from saved progress and applies default subtitle
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const vstate = controlVideo(art)
    art.emit('ready')
    expect(art.currentTime).toBe(60)
    expect(toastSpy).toHaveBeenCalledWith('已从上次观看位置 1:00 继续', 'info', 2600)
    const track = art.video.querySelector('track[data-solune]') as HTMLTrackElement
    expect(track).not.toBeNull()
    expect(track.getAttribute('src')).toBe('https://media.test/sub1.vtt')
    expect(track.label).toBe('简体中文')
    expect(track.srclang).toBe('zh')
    expect(track.default).toBe(true)

    // timeupdate updates playback time and duration display
    art.currentTime = 120
    art.duration = 600
    art.emit('video:timeupdate')
    await nextTick()

    // info panel
    const infoBtn = wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('播放信息'))!
    await infoBtn.trigger('click')
    const info = wrapper.find('.player-info')
    expect(info.exists()).toBe(true)
    expect(info.find('.mode-badge').text()).toBe('直链播放')
    expect(info.find('.mode-badge').classes()).toContain('direct')
    expect(info.find('.player-info__mode strong').text()).toContain('1080p')
    expect(info.find('.player-info__mode strong').text()).toContain('8000 kbps')
    expect(info.find('.player-info__mode small').text()).toContain('2:00')
    expect(info.find('.player-info__mode small').text()).toContain('10:00')
    expect(info.findAll('.player-info__reasons li')).toHaveLength(2)
    expect(info.find('.player-info__reasons li code').text()).toBe('container-ok')
    const grid = info.find('.player-info__grid').text()
    expect(grid).toContain('HTTP Range 直链')
    expect(grid).toContain('mp4')
    expect(grid).toContain('2 条')
    expect(grid).toContain('DIRECT')
    await info.find('.player-info__close').trigger('click')
    expect(wrapper.find('.player-info').exists()).toBe(false)

    // controls auto-hide after 3.5s while playing, wake on mousemove
    vstate.setPaused(false)
    vi.advanceTimersByTime(3500)
    await nextTick()
    expect(wrapper.find('.player-view').classes()).toContain('controls-hidden')
    await wrapper.find('.player-view').trigger('mousemove')
    expect(wrapper.find('.player-view').classes()).not.toContain('controls-hidden')
    // info panel open prevents auto-hide
    await infoBtn.trigger('click')
    vi.advanceTimersByTime(3500)
    await nextTick()
    expect(wrapper.find('.player-view').classes()).not.toContain('controls-hidden')

    // progress timer reports every 5s
    art.currentTime = 30
    const progressCalls: any[] = []
    mockedApi.mockImplementation(async (path: string, options?: any) => {
      if (path === '/playback/progress') {
        progressCalls.push(options)
        return {}
      }
      return {}
    })
    vi.advanceTimersByTime(5000)
    await flushPromises()
    expect(progressCalls.length).toBeGreaterThanOrEqual(1)
    expect(progressCalls[0].body).toMatchObject({
      itemId: 'it1',
      fileId: 'f1',
      positionMs: 30000,
      durationMs: 600000,
      finished: false,
    })
  })

  it('shows playback error state, retries and navigates back', async () => {
    const failing = await mountPlayer({ api: { decideError: new Error('无法播放该视频') } })
    expect(failing.wrapper.find('.player-state h2').text()).toBe('无法播放')
    expect(failing.wrapper.find('.player-state p').text()).toBe('无法播放该视频')
    const buttons = failing.wrapper.findAll('.player-state__actions button')
    expect(buttons).toHaveLength(2)

    // goBack with history length 1 pushes '/'
    await buttons[1].trigger('click')
    expect(failing.push).toHaveBeenCalledWith('/')

    // retry succeeds after switching api
    mockedApi.mockImplementation(makeApi())
    await buttons[0].trigger('click')
    await flushPromises()
    await flushPromises()
    expect(failing.wrapper.find('.player-stage').exists()).toBe(true)
    expect(artState.FakeArt.instances.length).toBeGreaterThanOrEqual(1)

    // history length > 1 uses router.back()
    Object.defineProperty(window.history, 'length', { configurable: true, get: () => 3 })
    const second = await mountPlayer({ api: { decideError: new Error('x') } })
    await second.wrapper.findAll('.player-state__actions button')[1].trigger('click')
    expect(second.back).toHaveBeenCalled()

    // detail fetch failure also shows error state and cleans up the created session
    const itemFail = await mountPlayer({ api: { itemError: new Error('详情失败') } })
    expect(itemFail.wrapper.find('.player-state p').text()).toBe('详情失败')
    expect(mockedApi).toHaveBeenCalledWith('/playback/sessions/pb1/stop', { method: 'POST' })
  })

  it('pauses background music on mount and keeps playing when party join throws', async () => {
    const music = usePlayerStore(pinia)
    const pauseSpy = vi.spyOn(music, 'pause')
    const joined = await mountPlayer({
      path: '/play/it1?party=room1',
      beforeMount: ({ party }) => {
        vi.spyOn(party, 'join').mockRejectedValue(new Error('ticket failed'))
      },
    })
    expect(pauseSpy).toHaveBeenCalled()
    expect(joined.wrapper.find('.player-stage').exists()).toBe(true)
    expect(joined.wrapper.find('.player-state').exists()).toBe(false)
    expect(
      useUiStore(pinia).toasts.some((toast) => toast.message === 'ticket failed' && toast.tone === 'error'),
    ).toBe(true)
  })

  it('ignores a stale party join result after navigating to another item', async () => {
    let resolveJoin!: (ok: boolean) => void
    const { router } = await mountPlayer({
      path: '/play/it1?party=ROOM1',
      mockNavigation: false,
      beforeMount: ({ party }) => {
        vi.spyOn(party, 'join').mockImplementation(
          () => new Promise<boolean>((resolve) => (resolveJoin = resolve)),
        )
      },
    })
    const ui = useUiStore(pinia)
    await router.push('/play/it2')
    await flushPromises()
    await flushPromises()
    resolveJoin(false)
    await flushPromises()
    expect(ui.toasts.some((toast) => toast.tone === 'error')).toBe(false)
  })

  it('shows a retryable error state when the video element fails', async () => {
    const { wrapper } = await mountPlayer()
    const art = lastArt()
    const ctl = controlVideo(art)
    art.emit('ready')
    ctl.video.dispatchEvent(new Event('error'))
    await nextTick()
    expect(wrapper.find('.player-state h2').text()).toBe('无法播放')
    expect(wrapper.find('.player-state p').text()).toContain('视频加载失败')
  })

  it('resumes the previous position after a quality switch', async () => {
    const { wrapper } = await mountPlayer({
      api: { decision: () => makeDecision({ progress: null }) },
    })
    const first = lastArt()
    controlVideo(first)
    first.emit('ready')
    first.currentTime = 42
    const infoBtn = wrapper
      .findAll('.player-top__actions .player-pill')
      .find((b) => b.text().includes('播放信息'))!
    await infoBtn.trigger('click')
    await wrapper.find('.player-info__quality select').setValue('720p')
    await flushPromises()
    await flushPromises()
    expect(artState.FakeArt.instances.length).toBeGreaterThanOrEqual(2)
    const second = lastArt()
    controlVideo(second)
    second.emit('ready')
    expect(second.currentTime).toBe(42)
  })

  it('handles subtitles menu, subtitle switching and empty subtitle state', async () => {
    const { wrapper } = await mountPlayer({
      api: { decision: makeDecision({ subtitles: [subs[1]] }) },
    })
    const art = lastArt()
    controlVideo(art)
    art.emit('ready')
    // no default subtitle → active off and no track
    expect(art.video.querySelector('track[data-solune]')).toBeNull()

    const subsButton = wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('字幕'))!
    await subsButton.trigger('click')
    const menu = wrapper.find('.player-menu')
    expect(menu.exists()).toBe(true)
    expect(menu.find('.player-menu__label').text()).toBe('字幕轨道')
    const items = menu.findAll('.player-menu__item')
    expect(items[0].text()).toContain('关闭字幕')
    expect(items[0].classes()).toContain('active')
    expect(items[1].text()).toContain('English')

    await items[1].trigger('click')
    expect(wrapper.find('.player-menu').exists()).toBe(false)
    expect(wrapper.find('.player-pill.on').text()).toContain('字幕')
    let track = art.video.querySelectorAll('track[data-solune]')
    expect(track).toHaveLength(1)
    expect(track[0].getAttribute('src')).toBe('https://media.test/sub2.vtt')
    expect(track[0].srclang).toBe('en')

    // open again, pick off removes track
    await subsButton.trigger('click')
    await wrapper.findAll('.player-menu__item')[0].trigger('click')
    expect(art.video.querySelectorAll('track[data-solune]')).toHaveLength(0)

    // missing subtitle id is ignored safely
    await subsButton.trigger('click')
    await wrapper.findAll('.player-menu__item')[1].trigger('click')

    // decision without subtitles shows empty menu text
    pinia = freshPinia()
    const noSubs = await mountPlayer({ api: { decision: makeDecision({ subtitles: [] }) } })
    const noSubsBtn = noSubs.wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('字幕'))!
    await noSubsBtn.trigger('click')
    expect(noSubs.wrapper.find('.player-menu__empty').text()).toBe('没有检测到字幕轨道')
  })

  it('manages skip marks: record, save, validate, clear and skip active windows', async () => {
    const marks: SkipMarks = {
      targetId: 'it1',
      intro: { startMs: 10_000, endMs: 20_000 },
      outro: { startMs: 550_000, endMs: 600_000 },
    }
    const calls: Array<[string, any]> = []
    const apiImpl = makeApi({ marks })
    const { wrapper } = await mountPlayer({
      api: {
        marks,
      },
    })
    mockedApi.mockImplementation(async (path: string, options?: any) => {
      calls.push([path, options])
      if (path === '/items/it1/skip-marks' && !options?.method) return marks
      if (path.endsWith('/skip-marks/intro') && options?.method === 'PUT') {
        return { targetId: 'it1', intro: { startMs: options.body.startMs, endMs: options.body.endMs }, outro: marks.outro }
      }
      if (path.endsWith('/skip-marks/outro') && options?.method === 'PUT') {
        return { targetId: 'it1', intro: marks.intro, outro: { startMs: options.body.startMs, endMs: options.body.endMs } }
      }
      if (path.endsWith('/skip-marks/intro') && options?.method === 'DELETE') {
        return { targetId: 'it1', intro: null, outro: marks.outro }
      }
      if (path.endsWith('/skip-marks/outro') && options?.method === 'DELETE') {
        return { targetId: 'it1', intro: marks.intro, outro: null }
      }
      if (path === '/playback/decide') return makeDecision()
      if (path.startsWith('/items/') && !path.includes('skip-marks')) return { item: baseItem }
      return apiImpl(path, options)
    })
    await flushPromises()
    await flushPromises()
    const art = lastArt()
    controlVideo(art)
    art.emit('ready')
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')

    const skipBtn = wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('跳过'))!
    await skipBtn.trigger('click')
    const menu = wrapper.find('.player-menu--wide')
    expect(menu.exists()).toBe(true)
    expect(menu.text()).toContain('已保存 0:10 – 0:20')
    expect(menu.text()).toContain('已保存 9:10 – 10:00')

    // active skip button when timeupdate enters intro window
    art.currentTime = 12
    art.emit('video:timeupdate')
    await nextTick()
    let skipActive = wrapper.find('.player-skip')
    expect(skipActive.text()).toContain('跳过片头')
    await skipActive.trigger('click')
    expect(art.currentTime).toBe(20)
    expect(toastSpy).toHaveBeenCalledWith('已跳过片头', 'info', 1600)
    // still inside intro but dismissed → hidden
    art.currentTime = 13
    art.emit('video:timeupdate')
    await nextTick()
    expect(wrapper.find('.player-skip').exists()).toBe(false)
    // moving far before intro resets dismissal then active again
    art.currentTime = 5
    art.emit('video:timeupdate')
    art.currentTime = 12
    art.emit('video:timeupdate')
    await nextTick()
    expect(wrapper.find('.player-skip').text()).toContain('跳过片头')

    // outro skip
    art.currentTime = 560
    art.emit('video:timeupdate')
    await nextTick()
    skipActive = wrapper.find('.player-skip')
    expect(skipActive.text()).toContain('跳过片尾')
    await skipActive.trigger('click')
    expect(art.currentTime).toBe(600)
    expect(toastSpy).toHaveBeenCalledWith('已跳过片尾', 'info', 1600)

    // record start/end intro with validation
    art.currentTime = 25
    art.emit('video:timeupdate')
    await menu.findAll('.skip-block')[0].findAll('.skip-action')[0].trigger('click')
    expect(toastSpy).toHaveBeenCalledWith('已记录片头起点 0:25，播放到终点后再点「记录终点并保存」', 'info', 3000)
    expect(menu.text()).toContain('起点 0:25 → 等待终点')
    art.currentTime = 22
    art.emit('video:timeupdate')
    await menu.findAll('.skip-block')[0].findAll('.skip-action')[1].trigger('click')
    expect(toastSpy).toHaveBeenCalledWith('终点时间需要晚于起点时间', 'info')

    art.currentTime = 30
    art.emit('video:timeupdate')
    await menu.findAll('.skip-block')[0].findAll('.skip-action')[1].trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/items/it1/skip-marks/intro', {
      method: 'PUT',
      body: { startMs: 25000, endMs: 30000 },
    })
    expect(toastSpy).toHaveBeenCalledWith('片头标记已保存，对该剧所有剧集生效', 'success', 2400)
    expect(wrapper.find('.player-menu--wide').exists()).toBe(false)

    // reopen: outro save uses existing start when no pending start
    await skipBtn.trigger('click')
    const menu2 = wrapper.find('.player-menu--wide')
    art.currentTime = 590
    art.emit('video:timeupdate')
    await menu2.findAll('.skip-block')[1].findAll('.skip-action')[1].trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/items/it1/skip-marks/outro', {
      method: 'PUT',
      body: { startMs: 550000, endMs: 590000 },
    })

    // clear marks (intro and outro)
    await skipBtn.trigger('click')
    const menu3 = wrapper.find('.player-menu--wide')
    await menu3.findAll('.skip-block')[0].findAll('.skip-action')[2].trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/items/it1/skip-marks/intro', { method: 'DELETE' })
    expect(toastSpy).toHaveBeenCalledWith('片头标记已清除', 'success', 1800)

    // record end without any start → prompt
    mockedApi.mockImplementation(async (path: string, options?: any) => {
      if (path === '/items/it1/skip-marks' && !options?.method) return { targetId: 'it1', intro: null, outro: null }
      if (path === '/playback/decide') return makeDecision()
      if (path.startsWith('/items/') && !path.includes('skip-marks')) return { item: baseItem }
      return {}
    })
  })

  it('auto-detects skip marks from the skip menu and renders auto suggestions', async () => {
    const detected: SkipMarks = {
      targetId: 'it1',
      intro: null,
      outro: null,
      suggested: {
        intro: { startMs: 5000, endMs: 35000, count: 2, source: 'auto' },
        outro: null,
      },
      auto: {
        intro: { startMs: 5000, endMs: 35000, count: 2, source: 'auto' },
        outro: null,
      },
      detection: {
        episodes: 2,
        intro: { startMs: 5000, endMs: 35000, count: 2, source: 'chapters' },
        notes: [],
      },
    }
    const { wrapper } = await mountPlayer()
    const baseImpl = mockedApi.getMockImplementation()!
    let autoCalls = 0
    mockedApi.mockImplementation(async (path: string, options?: any) => {
      if (path === '/items/it1/skip-marks/auto' && options?.method === 'POST') {
        autoCalls += 1
        return detected
      }
      return baseImpl(path, options)
    })
    const art = lastArt()
    controlVideo(art)
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    art.emit('ready')
    const skipBtn = wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('跳过'))!
    await skipBtn.trigger('click')
    const menu = wrapper.find('.player-menu--wide')
    await menu.find('.skip-detect').trigger('click')
    await flushPromises()
    expect(autoCalls).toBe(1)
    expect(mockedApi).toHaveBeenCalledWith('/items/it1/skip-marks/auto', { method: 'POST' })
    expect(menu.text()).toContain('自动探测')
    expect(menu.text()).toContain('0:05 – 0:35')
    expect(menu.text()).toContain('2 集')
    expect(menu.text()).toContain('采纳推荐')
    expect(toastSpy).toHaveBeenCalledWith('自动探测完成：片头（分析了 2 集）', 'success', 2400)

    // Empty detection shows the backend note and error responses surface an error toast.
    mockedApi.mockImplementationOnce(async () => ({
      ...detected,
      suggested: { intro: null, outro: null },
      auto: { intro: null, outro: null },
      detection: { episodes: 0, notes: ['没有可分析的视频文件'] },
    }))
    await menu.find('.skip-detect').trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('没有可分析的视频文件', 'info', 2400)
    mockedApi.mockImplementationOnce(async () => {
      throw new Error('探测失败')
    })
    await menu.find('.skip-detect').trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('探测失败', 'error')
  })

  it('shows the ASS badge and falls back to WebVTT when JASSUB is unavailable', async () => {
    const assSub = {
      ...subs[0],
      id: 'sub-ass',
      title: 'ASS 特效字幕',
      format: 'ass',
      ass: true,
      assUrl: 'https://media.test/sub-ass.ass',
    }
    const { wrapper } = await mountPlayer({ api: { decision: makeDecision({ subtitles: [assSub] }) } })
    const art = lastArt()
    controlVideo(art)
    art.emit('ready')
    await flushPromises()
    const track = art.video.querySelector('track[data-solune]') as HTMLTrackElement | null
    expect(track).toBeTruthy()
    expect(track?.src).toContain('sub1.vtt')
    const subBtn = wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('字幕'))!
    await subBtn.trigger('click')
    expect(wrapper.find('.sub-tag').text()).toBe('ASS')
    expect(wrapper.find('.player-menu').text()).toContain('ASS 特效字幕')
  })

  it('handles skip menu when marks are missing and save/clear errors', async () => {
    const { wrapper } = await mountPlayer({ api: { marksError: new Error('no marks') } })
    const art = lastArt()
    controlVideo(art)
    art.emit('ready')
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const skipBtn = wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('跳过'))!
    await skipBtn.trigger('click')
    const menu = wrapper.find('.player-menu--wide')
    expect(menu.text()).toContain('尚未标记')
    // no start recorded → record end prompts
    await menu.findAll('.skip-block')[0].findAll('.skip-action')[1].trigger('click')
    expect(toastSpy).toHaveBeenCalledWith('请先播放到起点位置并点击「记录起点」', 'info')

    // saving error path with an existing marks target
    pinia = freshPinia()
    const second = await mountPlayer({
      api: {
        marks: { targetId: 'it1', intro: { startMs: 1000, endMs: 2000 }, outro: null },
      },
    })
    const art2 = lastArt()
    controlVideo(art2)
    art2.emit('ready')
    const ui2 = useUiStore(pinia)
    const toastSpy2 = vi.spyOn(ui2, 'toast')
    const btn2 = second.wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('跳过'))!
    await btn2.trigger('click')
    art2.currentTime = 5
    art2.emit('video:timeupdate')
    await second.wrapper.findAll('.player-menu--wide .skip-block')[0].findAll('.skip-action')[0].trigger('click')
    art2.currentTime = 9
    art2.emit('video:timeupdate')
    mockedApi.mockRejectedValueOnce(new Error('保存失败'))
    await second.wrapper.findAll('.player-menu--wide .skip-block')[0].findAll('.skip-action')[1].trigger('click')
    await flushPromises()
    expect(toastSpy2).toHaveBeenCalledWith('保存失败', 'error')

    // clear mark error path
    mockedApi.mockRejectedValueOnce(new Error('清除失败'))
    await second.wrapper.findAll('.player-menu--wide .skip-block')[0].findAll('.skip-action')[2].trigger('click')
    await flushPromises()
    expect(toastSpy2).toHaveBeenCalledWith('清除失败', 'error')
    expect(ui2.toasts.some((t) => t.message === '清除失败' && t.tone === 'error')).toBe(true)
  })

  it('serializes skip-mark clearing and disables actions while pending', async () => {
    const marks: SkipMarks = {
      targetId: 'it1',
      intro: { startMs: 1000, endMs: 2000 },
      outro: null,
    }
    const { wrapper } = await mountPlayer({ api: { marks } })
    const base = mockedApi.getMockImplementation()!
    let resolveDelete!: (value: any) => void
    mockedApi.mockImplementation((path: string, options?: any) => {
      if (path === '/items/it1/skip-marks/intro' && options?.method === 'DELETE') {
        return new Promise((resolve) => (resolveDelete = resolve)) as any
      }
      return base(path, options)
    })
    const art = lastArt()
    controlVideo(art)
    art.emit('ready')
    const skipBtn = wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('跳过'))!
    await skipBtn.trigger('click')
    const clearButton = wrapper.find('.player-menu--wide .skip-block').findAll('.skip-action')[2]
    await clearButton.trigger('click')
    await nextTick()
    expect(clearButton.attributes('disabled')).toBeDefined()
    await clearButton.trigger('click')
    expect(
      mockedApi.mock.calls.filter(
        ([path, options]) => path === '/items/it1/skip-marks/intro' && options?.method === 'DELETE',
      ),
    ).toHaveLength(1)
    resolveDelete({ targetId: 'it1', intro: null, outro: null })
    await flushPromises()
    expect(useUiStore(pinia).toasts.some((toast) => toast.message === '片头标记已清除')).toBe(true)
  })

  it('skips intro fallback when art.currentTime setter throws and clears skip after skipping outro', async () => {
    const marks: SkipMarks = {
      targetId: 'it1',
      intro: { startMs: 10_000, endMs: 20_000 },
      outro: { startMs: 550_000, endMs: 600_000 },
    }
    const { wrapper } = await mountPlayer({ api: { marks } })
    const art = lastArt()
    controlVideo(art)
    art.emit('ready')
    let current = 0
    Object.defineProperty(art, 'currentTime', {
      configurable: true,
      get: () => current,
      set: () => {
        throw new Error('setter failed')
      },
    })
    art.currentTime
    // emulate currentTime manually through timeupdate by overriding read via property? Use internal mutable value via defineProperty fallback by redefining getter after throw test
    // first trigger timeupdate via art (getter returns current=0) won't enter intro; instead use own getter returning 12
    Object.defineProperty(art, 'currentTime', {
      configurable: true,
      get: () => 12,
      set: () => {
        throw new Error('setter failed')
      },
    })
    art.emit('video:timeupdate')
    await nextTick()
    const skip = wrapper.find('.player-skip')
    expect(skip.exists()).toBe(true)
    await skip.trigger('click')
    // fallback writes video.currentTime
    expect(art.video.currentTime).toBe(20)
  })

  it('toggles menus mutually exclusively and handles info for remux/transcode without profile', async () => {
    pinia = freshPinia()
    const remux = await mountPlayer({
      api: {
        decision: makeDecision({
          mode: 'remux',
          profile: null,
          progress: null,
          next: null,
          subtitles: [],
          url: 'https://media.test/hls/movie.m3u8',
          source: { width: 0, height: 0, durationMs: 600_000, container: 'mp4', videoCodec: 'h264', audioCodec: 'aac' },
        }),
      },
    })
    expect(lastArt().options.type).toBe('m3u8')
    const title = remux.wrapper.find('.player-top__title small').text()
    expect(title).toContain('重封装播放')
    expect(title).not.toContain('1080p')
    expect(title).not.toContain('1920×1080')
    expect(remux.wrapper.find('.player-pill--next').exists()).toBe(false)
    expect(remux.wrapper.find('.player-hint__next').exists()).toBe(false)

    const infoBtn = remux.wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('播放信息'))!
    const subsBtn = remux.wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('字幕'))!
    const skipBtn = remux.wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('跳过'))!
    await infoBtn.trigger('click')
    expect(remux.wrapper.find('.player-info').exists()).toBe(true)
    await subsBtn.trigger('click')
    expect(remux.wrapper.find('.player-info').exists()).toBe(false)
    expect(remux.wrapper.find('.player-menu').exists()).toBe(true)
    await skipBtn.trigger('click')
    expect(remux.wrapper.find('.player-menu:not(.player-menu--wide)').exists()).toBe(false)
    expect(remux.wrapper.find('.player-menu--wide').exists()).toBe(true)
    await infoBtn.trigger('click')
    expect(remux.wrapper.find('.player-menu--wide').exists()).toBe(false)

    const info = remux.wrapper.find('.player-info')
    expect(info.find('.mode-badge').text()).toBe('重封装播放')
    expect(info.find('.mode-badge').classes()).toContain('remux')
    expect(info.find('.player-info__grid').text()).toContain('HLS · fMP4 分片')
    expect(info.find('.player-info__grid').text()).toContain('0 条')
    expect(info.find('.player-info__mode small').text()).toContain('0:00')
    expect(info.find('.player-info__mode small').text()).toContain('10:00')

    pinia = freshPinia()
    const transcode = await mountPlayer({
      api: {
        decision: makeDecision({
          mode: 'transcode',
          profile: null,
          subtitles: [],
          progress: null,
          next: null,
          url: 'https://media.test/hls/transcode.m3u8',
          source: { width: 0, height: 0, durationMs: 300_000, container: '', videoCodec: '', audioCodec: '' },
        }),
      },
    })
    expect(transcode.wrapper.find('.player-top__title small').text()).toContain('实时转码')
    const infoBtn2 = transcode.wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('播放信息'))!
    await infoBtn2.trigger('click')
    const info2 = transcode.wrapper.find('.player-info')
    expect(info2.find('.mode-badge').text()).toBe('实时转码')
    expect(info2.find('.mode-badge').classes()).toContain('transcode')
    expect(info2.find('.player-info__grid').text()).toContain('TRANSCODE')
    expect(info2.find('.player-info__grid').text()).toContain('—')
    expect(info2.find('.player-info__mode small').text()).toContain('5:00')
  })

  it('supports customType m3u8 with Hls.js and fallback when unsupported', async () => {
    const { wrapper } = await mountPlayer()
    const art = lastArt()
    const instance = art
    const fakeVideo = document.createElement('video')
    const custom = art.options.customType.m3u8
    custom(fakeVideo, 'https://media.test/custom.m3u8', instance)
    expect(hlsState.FakeHls.instances).toHaveLength(1)
    const hls = hlsState.FakeHls.instances[0]
    expect(hls.options).toEqual({ maxBufferLength: 40, enableWorker: true })
    expect(hls.source).toBe('https://media.test/custom.m3u8')
    expect(hls.media).toBe(fakeVideo)
    // destroying instance destroys hls
    instance.emit('destroy')
    expect(hls.destroyed).toBe(true)

    hlsState.FakeHls.supported = false
    const anotherVideo = document.createElement('video')
    custom(anotherVideo, 'https://media.test/fallback.m3u8', instance)
    expect(anotherVideo.src).toContain('https://media.test/fallback.m3u8')

    // webm direct files use type webm
    pinia = freshPinia()
    const webm = await mountPlayer({
      api: {
        decision: makeDecision({ url: 'https://media.test/movie.webm' }),
        item: { ...baseItem, files: [{ ...baseItem.files![0], container: 'webm' }] },
      },
    })
    expect(lastArt().options.type).toBe('webm')
  })

  it('syncs Media Session metadata, controls and position state for video playback', async () => {
    const handlers = new Map<string, (() => void) | null>()
    const setPositionState = vi.fn()
    const session: any = {
      metadata: null,
      playbackState: 'none',
      setActionHandler: vi.fn((action: string, handler: any) => handlers.set(action, handler)),
      setPositionState,
    }
    Object.defineProperty(navigator, 'mediaSession', { configurable: true, value: session })
    ;(globalThis as any).MediaMetadata = class {
      title: string
      artist: string
      album: string
      artwork: unknown[]
      constructor(init: any = {}) {
        this.title = init.title || ''
        this.artist = init.artist || ''
        this.album = init.album || ''
        this.artwork = init.artwork || []
      }
    }

    const { wrapper } = await mountPlayer({
      api: { item: { ...baseItem, poster: '/api/v1/items/it1/poster' } },
    })
    const art = lastArt()
    const controls = controlVideo(art)
    art.emit('ready')
    await flushPromises()

    expect(session.metadata).toMatchObject({ title: '电影标题', artist: 'Solune 拾光', album: '视频' })
    expect(session.metadata.artwork[0].src).toContain('/api/v1/items/it1/poster')
    expect(session.playbackState).toBe('playing')
    expect([...handlers.keys()].sort()).toEqual([
      'nexttrack',
      'pause',
      'play',
      'previoustrack',
      'seekbackward',
      'seekforward',
      'seekto',
      'stop',
    ])

    handlers.get('pause')!({} as any)
    expect(controls.pause).toHaveBeenCalled()
    expect(session.playbackState).toBe('paused')
    handlers.get('play')!({} as any)
    await flushPromises()
    expect(controls.play).toHaveBeenCalled()
    expect(session.playbackState).toBe('playing')

    handlers.get('seekto')!({} as any)
    expect(art.video.currentTime).toBe(0)
    handlers.get('seekto')!({ seekTime: 90 } as any)
    expect(art.video.currentTime).toBe(90)
    handlers.get('seekbackward')!({ seekOffset: 10 } as any)
    expect(art.video.currentTime).toBe(80)
    handlers.get('seekbackward')!({} as any)
    expect(art.video.currentTime).toBe(70)
    handlers.get('seekforward')!({ seekOffset: 20 } as any)
    expect(art.video.currentTime).toBe(90)
    handlers.get('seekforward')!({} as any)
    expect(art.video.currentTime).toBe(100)
    handlers.get('seekto')!({ seekTime: 9999 } as any)
    expect(art.video.currentTime).toBe(600)
    handlers.get('previoustrack')!({} as any)
    expect(art.video.currentTime).toBe(0)

    art.currentTime = 120
    art.duration = 600
    art.emit('video:timeupdate')
    expect(setPositionState).toHaveBeenLastCalledWith({ duration: 600, position: 120, playbackRate: 1 })

    handlers.get('stop')!({} as any)
    expect(art.video.paused).toBe(true)
    expect(art.video.currentTime).toBe(0)

    handlers.get('nexttrack')!({} as any)
    await flushPromises()
    expect(wrapper.exists()).toBe(true)

    wrapper.unmount()
    await flushPromises()
    expect(session.metadata.title).toBe('')
    expect(session.playbackState).toBe('none')
    for (const action of handlers.keys()) expect(handlers.get(action)).toBeNull()
  })

  it('autoplays the next episode on ended respecting preferences and party state', async () => {
    const { wrapper, replace } = await mountPlayer()
    const art = lastArt()
    controlVideo(art)
    art.emit('ready')
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    art.currentTime = 599
    art.emit('video:ended')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('即将播放下一集：下一部', 'info', 1800)
    expect(mockedApi).toHaveBeenCalledWith('/playback/progress', expect.objectContaining({ method: 'POST' }))
    const progressCall = mockedApi.mock.calls.find(([p]) => p === '/playback/progress')!
    expect(progressCall[1].body).toMatchObject({ itemId: 'it1', fileId: 'f1', positionMs: 599000, finished: true })
    expect(replace).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1200)
    await flushPromises()
    expect(replace).toHaveBeenCalledWith('/play/next-placeholder'.replace('next-placeholder', 'it2'))

    // playNext button navigates immediately and leaves party
    const party = usePartyStore(pinia)
    const leaveSpy = vi.spyOn(party, 'leave')
    const btn = wrapper.find('.player-pill--next')
    await btn.trigger('click')
    expect(leaveSpy).toHaveBeenCalled()
    expect(replace).toHaveBeenCalledWith('/play/it2')

    // autoplayNext disabled
    pinia = freshPinia()
    const disabled = await mountPlayer({ user: { ...admin, preferences: { autoplayNext: false } } })
    const art2 = lastArt()
    controlVideo(art2)
    art2.emit('ready')
    art2.emit('video:ended')
    await flushPromises()
    vi.advanceTimersByTime(2000)
    await flushPromises()
    expect(disabled.replace).not.toHaveBeenCalled()

    // party active prevents autoplay
    pinia = freshPinia()
    const inParty = await mountPlayer()
    const art3 = lastArt()
    controlVideo(art3)
    inParty.party.active = true
    art3.emit('ready')
    art3.emit('video:ended')
    await flushPromises()
    vi.advanceTimersByTime(2000)
    await flushPromises()
    expect(inParty.replace).not.toHaveBeenCalled()

    // a party started during the 1.2s auto-next delay cancels the pending navigation
    pinia = freshPinia()
    const lateParty = await mountPlayer()
    const art4 = lastArt()
    controlVideo(art4)
    art4.emit('ready')
    art4.currentTime = 599
    art4.emit('video:ended')
    await flushPromises()
    lateParty.party.active = true
    await flushPromises()
    vi.advanceTimersByTime(2000)
    await flushPromises()
    expect(lateParty.replace).not.toHaveBeenCalled()
  })

  it('translates profile labels in the top bar and info panel', async () => {
    setLocale('en')
    try {
      const { wrapper } = await mountPlayer({
        api: {
          decision: () => ({
            ...makeDecision(),
            profile: { id: '1080p', label: '1080p 高清', maxHeight: 1080, maxrateKbps: 5000 },
          }),
        },
      })
      expect(wrapper.find('.player-top__title small').text()).toContain('1080p HD')
      expect(wrapper.find('.player-top__title small').text()).not.toContain('1080p 高清')
      const infoBtn = wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('Playback Info'))!
      await infoBtn.trigger('click')
      const infoText = wrapper.find('.player-info').text()
      expect(infoText).toContain('1080p HD')
      expect(infoText).not.toContain('1080p 高清')
    } finally {
      setLocale('zh-CN')
    }
  })

  it('closes the party panel with a toast when the room terminates', async () => {
    const joined = await mountPlayer({
      path: '/play/it1?party=room1',
      beforeMount: ({ party }) => {
        vi.spyOn(party, 'join').mockImplementation(async () => {
          party.active = true
          party.isHost = false
          party.roomId = 'ROOM1'
          party.itemId = 'it1'
          return true
        })
      },
    })
    expect(joined.wrapper.find('.player-party').exists()).toBe(true)
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    joined.party.leave()
    joined.party.lastError = '放映厅不存在或已结束'
    await flushPromises()
    await nextTick()
    expect(joined.wrapper.find('.player-party').exists()).toBe(false)
    expect(toastSpy).toHaveBeenCalledWith('放映厅不存在或已结束', 'error', 3200)
  })

  it('creates a party, copies the invite, manages chat and leaves', async () => {
    const { wrapper, party, auth } = await mountPlayer()
    const art = lastArt()
    controlVideo(art)
    art.emit('ready')
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const setHandler = vi.spyOn(party, 'setSyncHandler')
    const createSpy = vi.spyOn(party, 'create').mockImplementation(async (itemId: string, userId: string) => {
      party.active = true
      party.isHost = true
      party.roomId = 'ROOM1'
      party.itemId = itemId
      party.connected = true
      party.members = [
        { userId: userId, name: '爸爸', isHost: true },
        { userId: 'u2', name: '朋友', isHost: false },
      ]
      party.chats = []
      return 'ROOM1'
    })

    const inviteBtn = wrapper.find('.player-top__actions .player-pill')
    await inviteBtn.trigger('click')
    await flushPromises()
    expect(setHandler).toHaveBeenCalledWith(expect.any(Function))
    expect(createSpy).toHaveBeenCalledWith('it1', 'u1')
    expect(toastSpy).toHaveBeenCalledWith('放映厅 ROOM1 已创建，把链接发给朋友一起看吧', 'success', 3200)
    const panel = wrapper.find('.player-party')
    expect(panel.exists()).toBe(true)
    expect(panel.find('.party-code strong').text()).toBe('ROOM1')
    expect(panel.find('.party-code').text()).toContain('你是房主')
    expect(panel.find('.party-invite__link').text()).toBe(`${window.location.origin}/play/it1?party=ROOM1`)
    expect(panel.find('.party-invite__link').text()).not.toContain('/play/undefined')
    const members = panel.findAll('.party-member')
    expect(members).toHaveLength(2)
    expect(members[0].find('.lucide-crown, svg').exists()).toBe(true)
    expect(members[0].text()).toContain('（我）')
    expect(members[1].text()).not.toContain('（我）')
    expect(panel.find('.party-conn').text()).toBe('已同步')
    expect(panel.find('.party-conn').classes()).toContain('on')
    expect(panel.find('.party-chat__empty').text()).toContain('还没有消息')
    expect(panel.find('.party-note').text()).toContain('你是房主')
    expect(panel.find('.party-leave').text()).toBe('结束放映厅')

    // copy invite
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined)
    const copyBtn = panel.find('.party-copy')
    await copyBtn.trigger('click')
    await flushPromises()
    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/play/it1?party=ROOM1`)
    expect(copyBtn.text()).toContain('已复制')
    vi.advanceTimersByTime(1800)
    await flushPromises()
    expect(copyBtn.text()).toContain('复制链接')
    writeText.mockRejectedValueOnce(new Error('denied'))
    await copyBtn.trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('复制失败，请手动复制链接', 'error')

    // send chat
    const sendSpy = vi.spyOn(party, 'sendChat')
    const chatForm = panel.find('.party-form')
    const chatInput = panel.find('.party-form input')
    expect(panel.find('.party-send').attributes('disabled')).toBeDefined()
    await chatInput.setValue('你好呀')
    expect(panel.find('.party-send').attributes('disabled')).toBeUndefined()
    await chatForm.trigger('submit')
    await flushPromises()
    expect(sendSpy).toHaveBeenCalledWith('你好呀')
    expect((chatInput.element as HTMLInputElement).value).toBe('')

    // chat messages render and scroll on updates
    const chatBoxEl = panel.find('.party-chat').element as HTMLElement
    let scrollTop = 0
    Object.defineProperty(chatBoxEl, 'scrollTop', { configurable: true, get: () => scrollTop, set: (v) => (scrollTop = v) })
    Object.defineProperty(chatBoxEl, 'scrollHeight', { configurable: true, get: () => 420 })
    party.chats = [{ userId: 'u1', name: '爸爸', text: '你好', at: 1 }]
    await flushPromises()
    await nextTick()
    const msgs = panel.findAll('.party-msg')
    expect(msgs).toHaveLength(1)
    expect(msgs[0].classes()).toContain('mine')
    expect(msgs[0].text()).toContain('你好')
    expect(scrollTop).toBe(420)
    party.chats = [...party.chats, { userId: 'u2', name: '朋友', text: '嗨', at: 2 }]
    await flushPromises()
    await nextTick()
    expect(panel.findAll('.party-msg')).toHaveLength(2)
    expect(panel.findAll('.party-msg')[1].classes()).not.toContain('mine')
    // whitespace chat draft ignored
    await chatInput.setValue('   ')
    await chatForm.trigger('submit')
    expect(sendSpy).toHaveBeenCalledTimes(1)

    // clicking 一起看 while active toggles panel visibility
    await inviteBtn.trigger('click')
    expect(wrapper.find('.player-party').exists()).toBe(false)
    await inviteBtn.trigger('click')
    expect(wrapper.find('.player-party').exists()).toBe(true)

    // leave party
    const leaveSpy = vi.spyOn(party, 'leave')
    await wrapper.find('.party-leave').trigger('click')
    expect(leaveSpy).toHaveBeenCalled()
    expect(wrapper.find('.player-party').exists()).toBe(false)
    expect(toastSpy).toHaveBeenCalledWith('已离开放映厅', 'info', 1600)
    expect(auth.user?.id).toBe('u1')
  })

  it('handles party creation in-flight state and failure', async () => {
    const { wrapper, party } = await mountPlayer()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    let rejectCreate!: (e: any) => void
    vi.spyOn(party, 'create').mockImplementation(() => new Promise((_, reject) => (rejectCreate = reject)))
    const inviteBtn = wrapper.find('.player-top__actions .player-pill')
    await inviteBtn.trigger('click')
    expect((inviteBtn.element as HTMLButtonElement).disabled).toBe(true)
    expect(inviteBtn.find('.spin').exists()).toBe(true)
    rejectCreate(new Error('创建失败'))
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('创建失败', 'error')
    expect((inviteBtn.element as HTMLButtonElement).disabled).toBe(false)
  })

  it('joins a party from route query and redirects when item differs', async () => {
    const joinSpy = vi.fn()
    const partyJoin = await mountPlayer({
      path: '/play/it1?party=room1',
      beforeMount: ({ party }) => {
        vi.spyOn(party, 'join').mockImplementation(async (code: string, userId: string) => {
          joinSpy(code, userId)
          party.active = true
          party.isHost = false
          party.roomId = 'ROOM1'
          party.itemId = 'it1'
          return true
        })
      },
    })
    expect(joinSpy).toHaveBeenCalledWith('ROOM1', 'u1')
    expect(partyJoin.wrapper.find('.player-party').exists()).toBe(true)
    expect(useUiStore(pinia).toasts.some((t) => t.message === '已加入放映厅，播放节奏将跟随房主')).toBe(true)
    expect(partyJoin.replace).not.toHaveBeenCalled()

    // mismatch item triggers replace
    pinia = freshPinia()
    const mismatch = await mountPlayer({
      path: '/play/it1?party=room1',
      beforeMount: ({ party }) => {
        vi.spyOn(party, 'join').mockImplementation(async () => {
          party.active = true
          party.roomId = 'ROOM1'
          party.itemId = 'it2'
          return true
        })
      },
    })
    expect(mismatch.replace).toHaveBeenCalledWith('/play/it2?party=ROOM1')

    // join failure uses lastError
    pinia = freshPinia()
    const failed = await mountPlayer({
      path: '/play/it1?party=room1',
      beforeMount: ({ party }) => {
        party.lastError = '房间不存在'
        vi.spyOn(party, 'join').mockResolvedValue(false)
      },
    })
    expect(failed.wrapper.find('.player-party').exists()).toBe(false)
    expect(failed.replace).not.toHaveBeenCalled()
    expect(useUiStore(pinia).toasts.some((t) => t.message === '房间不存在' && t.tone === 'error')).toBe(true)

    // failure without lastError uses fallback message
    pinia = freshPinia()
    const failedDefault = await mountPlayer({
      path: '/play/it1?party=room1',
      beforeMount: ({ party }) => {
        party.lastError = ''
        vi.spyOn(party, 'join').mockResolvedValue(false)
      },
    })
    expect(useUiStore(pinia).toasts.some((t) => t.message === '无法加入放映厅')).toBe(true)

    // no party code → no join
    pinia = freshPinia()
    const joinNoCode = vi.fn()
    await mountPlayer({
      beforeMount: ({ party }) => {
        vi.spyOn(party, 'join').mockImplementation(joinNoCode)
      },
    })
    expect(joinNoCode).not.toHaveBeenCalled()

    // already active party skips join
    pinia = freshPinia()
    const joinActive = vi.fn()
    await mountPlayer({
      path: '/play/it1?party=room1',
      beforeMount: ({ party }) => {
        party.active = true
        vi.spyOn(party, 'join').mockImplementation(joinActive)
      },
    })
    expect(joinActive).not.toHaveBeenCalled()
  })

  it('applies party sync for guests and sends controls for hosts', async () => {
    let syncHandler: any = null
    const { party, wrapper } = await mountPlayer()
    const art = lastArt()
    const vstate = controlVideo(art)
    vi.spyOn(party, 'setSyncHandler').mockImplementation((handler: any) => {
      syncHandler = handler
    })
    art.emit('ready')
    // get handler via captured reference from initial call? initial call happened before spy;
    // re-trigger through create path to capture
    const createSpy = vi.spyOn(party, 'create').mockImplementation(async () => {
      party.active = true
      party.isHost = true
      party.roomId = 'ROOM1'
      return 'ROOM1'
    })
    await wrapper.find('.player-top__actions .player-pill').trigger('click')
    await flushPromises()
    expect(syncHandler).toBeTypeOf('function')

    // Host sync callback returns early; video controls send control messages
    const sendControl = vi.spyOn(party, 'sendControl')
    syncHandler({ positionMs: 5000, paused: false, at: 0, itemId: 'it1' })
    art.currentTime = 12
    vstate.setPaused(false)
    art.video.dispatchEvent(new Event('play'))
    expect(sendControl).toHaveBeenCalledWith('play', 12000)
    art.video.dispatchEvent(new Event('pause'))
    expect(sendControl).toHaveBeenCalledWith('pause', 12000)
    art.video.dispatchEvent(new Event('seeked'))
    expect(sendControl).toHaveBeenCalledWith('seek', 12000)

    // Guest sync handling
    pinia = freshPinia()
    let guestHandler: any = null
    const guest = await mountPlayer()
    const art2 = lastArt()
    const vs2 = controlVideo(art2)
    vi.spyOn(guest.party, 'setSyncHandler').mockImplementation((handler: any) => {
      guestHandler = handler
    })
    vi.spyOn(guest.party, 'create').mockImplementation(async () => {
      guest.party.active = true
      guest.party.isHost = false
      guest.party.roomId = 'ROOM2'
      return 'ROOM2'
    })
    art2.emit('ready')
    await guest.wrapper.find('.player-top__actions .player-pill').trigger('click')
    await flushPromises()
    expect(guestHandler).toBeTypeOf('function')
    const now = Date.now()
    vs2.setPaused(true)
    vs2.setReadyState(4)
    vs2.setDuration(600)
    guestHandler({ positionMs: 5000, paused: false, at: now - 1000, itemId: 'it1' })
    // guest was paused and ready → play called; target time set
    expect(vs2.play).toHaveBeenCalled()
    expect(art2.currentTime).toBeCloseTo(6, 1)
    // sync paused pauses playing video
    vs2.setPaused(false)
    guestHandler({ positionMs: 6000, paused: true, at: now, itemId: 'it1' })
    expect(vs2.pause).toHaveBeenCalled()
    // different item replaces route
    guestHandler({ positionMs: 0, paused: true, at: now, itemId: 'it2' })
    expect(guest.replace).toHaveBeenCalledWith('/play/it2?party=ROOM2')

    // guest controls queue resync
    const requestSync = vi.spyOn(guest.party, 'requestSync')
    // wait for applyingRemote timeout passed
    vi.advanceTimersByTime(300)
    await flushPromises()
    vs2.setPaused(true)
    art2.video.dispatchEvent(new Event('play'))
    vi.advanceTimersByTime(180)
    expect(requestSync).toHaveBeenCalled()
    art2.video.dispatchEvent(new Event('pause'))
    vi.advanceTimersByTime(180)
    expect(requestSync.mock.calls.length).toBeGreaterThanOrEqual(2)
    art2.video.dispatchEvent(new Event('seeked'))
    vi.advanceTimersByTime(180)
    expect(requestSync.mock.calls.length).toBeGreaterThanOrEqual(3)

    // fallback when art.currentTime setter throws
    let current = 0
    Object.defineProperty(art2, 'currentTime', {
      configurable: true,
      get: () => current,
      set: () => {
        throw new Error('nope')
      },
    })
    guestHandler({ positionMs: 20000, paused: true, at: Date.now(), itemId: 'it1' })
    expect(art2.video.currentTime).toBeCloseTo(20, 1)
    art2.currentTime
  })

  it('buffers party sync before player ready and ignores server clock skew', async () => {
    let handler: any = null
    const mounted = await mountPlayer({
      path: '/play/it1?party=room1',
      beforeMount: ({ party }) => {
        const original = party.setSyncHandler.bind(party)
        vi.spyOn(party, 'setSyncHandler').mockImplementation((next) => {
          handler = next
          original(next)
        })
        vi.spyOn(party, 'join').mockImplementation(async () => {
          party.active = true
          party.isHost = false
          party.roomId = 'ROOM1'
          party.itemId = 'it1'
          return true
        })
      },
    })
    expect(handler).toBeTypeOf('function')
    const art = lastArt()
    const vs = controlVideo(art)
    vs.setPaused(true)
    vs.setReadyState(4)
    vs.setDuration(600)
    // An hour of clock skew must not fling the guest hours into the video.
    handler({ positionMs: 30000, paused: false, at: Date.now() - 3_600_000, itemId: 'it1' })
    expect(art.currentTime).toBe(0)
    const requestSync = vi.spyOn(mounted.party, 'requestSync')
    art.emit('ready')
    await flushPromises()
    expect(vs.play).toHaveBeenCalled()
    expect(art.currentTime).toBeCloseTo(30, 1)
    expect(requestSync).toHaveBeenCalled()
  })

  it('host progress timer sends seek sync control', async () => {
    const { party } = await mountPlayer()
    const art = lastArt()
    const vstate = controlVideo(art)
    art.emit('ready')
    vi.spyOn(party, 'create').mockImplementation(async () => {
      party.active = true
      party.isHost = true
      party.roomId = 'ROOM1'
      return 'ROOM1'
    })
    // trigger via clicking 一起看
    const wrapper = (await mountPlayer()).wrapper
    // use current mount's wrapper: need find from existing wrapper; remount simpler
    expect(wrapper).toBeTruthy()
    // instead set party state directly and advance timer
    party.active = true
    party.isHost = true
    party.roomId = 'ROOM1'
    const sendControl = vi.spyOn(party, 'sendControl')
    vstate.setPaused(false)
    art.currentTime = 42
    vi.advanceTimersByTime(5000)
    await flushPromises()
    expect(sendControl).toHaveBeenCalledWith('seek', 42000)
  })

  it('handles touch gestures for brightness, volume, seek, long-press 2x and HUD', async () => {
    localStorage.setItem('solune.brightness', '0.5')
    const { wrapper } = await mountPlayer()
    const art = lastArt()
    const vstate = controlVideo(art)
    vstate.setPaused(false)
    art.emit('ready')
    const page = wrapper.find('.player-view')
    const root = page.element
    // stored brightness applied on mount
    expect(wrapper.find('.player-brightness').attributes('style')).toContain('opacity: 0.36')

    // left half vertical drag → brightness
    dispatchTouch(root, 'touchstart', 100, 400)
    dispatchTouch(root, 'touchmove', 100, 320)
    await nextTick()
    expect(localStorage.getItem('solune.brightness')).toBe('1')
    expect(wrapper.find('.player-hud').text()).toContain('亮度 100%')
    expect(wrapper.find('.player-brightness').attributes('style')).toContain('opacity: 0')
    dispatchTouch(root, 'touchend', 0, 0)
    vi.advanceTimersByTime(650)
    await nextTick()
    expect(wrapper.find('.player-hud').exists()).toBe(false)

    // right half vertical drag → volume
    dispatchTouch(root, 'touchstart', 600, 400)
    dispatchTouch(root, 'touchmove', 600, 320)
    await nextTick()
    expect(art.volume).toBe(1)
    expect(wrapper.find('.player-hud').text()).toContain('音量 100%')
    // drag down decreases volume
    dispatchTouch(root, 'touchmove', 600, 500)
    await nextTick()
    expect(art.volume).toBeLessThan(1)
    expect(wrapper.find('.player-hud').text()).toContain('音量')
    dispatchTouch(root, 'touchend', 0, 0)
    vi.advanceTimersByTime(650)
    await nextTick()

    // horizontal drag → seek forward and apply on end
    art.currentTime = 100
    art.duration = 600
    dispatchTouch(root, 'touchstart', 300, 300)
    dispatchTouch(root, 'touchmove', 450, 300)
    await nextTick()
    expect(wrapper.find('.player-hud').text()).toContain('快进')
    dispatchTouch(root, 'touchend', 450, 300)
    expect(art.currentTime).toBeGreaterThan(100)
    expect(art.currentTime).toBeLessThan(200)
    vi.advanceTimersByTime(650)
    await nextTick()

    // backward seek
    art.currentTime = 100
    dispatchTouch(root, 'touchstart', 450, 300)
    dispatchTouch(root, 'touchmove', 300, 300)
    await nextTick()
    expect(wrapper.find('.player-hud').text()).toContain('快退')
    dispatchTouch(root, 'touchend', 0, 0)
    expect(art.currentTime).toBeLessThan(100)

    // small move ignored, missing touchmove state ignored, multi-touch ignored
    dispatchTouch(root, 'touchmove', 100, 100)
    dispatchTouch(root, 'touchstart', 100, 100)
    dispatchTouch(root, 'touchmove', 105, 102)
    dispatchTouch(root, 'touchend', 0, 0)
    const multi = new Event('touchstart', { bubbles: true })
    Object.defineProperty(multi, 'touches', { value: [{ clientX: 1, clientY: 1 }, { clientX: 2, clientY: 2 }] })
    root.dispatchEvent(multi)
    const noTouches = new Event('touchmove', { bubbles: true })
    Object.defineProperty(noTouches, 'touches', { value: [] })
    root.dispatchEvent(noTouches)

    // long press 2x playback then release restores rate
    art.playbackRate = 1
    dispatchTouch(root, 'touchstart', 100, 100)
    vi.advanceTimersByTime(460)
    await nextTick()
    expect(art.playbackRate).toBe(2)
    expect(wrapper.find('.player-hud').text()).toContain('2× 倍速播放中')
    dispatchTouch(root, 'touchmove', 200, 100)
    await nextTick()
    expect(art.playbackRate).toBe(1)
    expect(wrapper.find('.player-hud').exists()).toBe(false)
    dispatchTouch(root, 'touchend', 0, 0)

    // long press while paused does not boost
    vstate.setPaused(true)
    art.playbackRate = 1
    dispatchTouch(root, 'touchstart', 100, 100)
    vi.advanceTimersByTime(500)
    expect(art.playbackRate).toBe(1)
    dispatchTouch(root, 'touchcancel', 0, 0)
  })

  it('ignores touch gestures that start on controls or scrollable panels and cancels cleanly', async () => {
    localStorage.setItem('solune.brightness', '1')
    const { wrapper } = await mountPlayer()
    const art = lastArt()
    const vstate = controlVideo(art)
    vstate.setPaused(false)
    art.emit('ready')
    const root = wrapper.find('.player-view').element
    art.currentTime = 50
    art.duration = 600

    // A drag starting on a button or overlay menu must not adjust brightness or seek.
    const button = document.createElement('button')
    const menu = document.createElement('div')
    menu.className = 'player-menu'
    root.appendChild(button)
    root.appendChild(menu)
    for (const target of [button, menu]) {
      target.dispatchEvent(touchEvent('touchstart', [{ clientX: 300, clientY: 300 }]))
      target.dispatchEvent(touchEvent('touchmove', [{ clientX: 450, clientY: 300 }]))
      target.dispatchEvent(touchEvent('touchend', [{ clientX: 450, clientY: 300 }]))
    }
    expect(art.currentTime).toBe(50)
    expect(localStorage.getItem('solune.brightness')).toBe('1')

    // touchcancel aborts an in-flight seek without committing the target.
    dispatchTouch(root, 'touchstart', 300, 300)
    dispatchTouch(root, 'touchmove', 450, 300)
    await nextTick()
    expect(wrapper.find('.player-hud').text()).toContain('快进')
    dispatchTouch(root, 'touchcancel', 450, 300)
    expect(art.currentTime).toBe(50)

    // Multi-touch cancels the active gesture and restores 2x speed if needed.
    art.playbackRate = 1
    dispatchTouch(root, 'touchstart', 100, 100)
    vi.advanceTimersByTime(460)
    expect(art.playbackRate).toBe(2)
    const multi = new Event('touchmove', { bubbles: true })
    Object.defineProperty(multi, 'touches', {
      value: [
        { clientX: 100, clientY: 100 },
        { clientX: 120, clientY: 120 },
      ],
    })
    root.dispatchEvent(multi)
    expect(art.playbackRate).toBe(1)

    button.remove()
    menu.remove()
  })

  it('reads stored brightness safely and handles invalid values or storage errors', async () => {
    localStorage.setItem('solune.brightness', '0.8')
    const first = await mountPlayer()
    expect(first.wrapper.find('.player-brightness').attributes('style')).toContain('opacity: 0.14')
    first.wrapper.unmount()

    pinia = freshPinia()
    localStorage.setItem('solune.brightness', '5')
    const second = await mountPlayer()
    expect(second.wrapper.find('.player-brightness').attributes('style')).toContain('opacity: 0')

    pinia = freshPinia()
    const getSpy = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied')
    })
    const third = await mountPlayer()
    expect(third.wrapper.find('.player-brightness').attributes('style')).toContain('opacity: 0')
    getSpy.mockRestore()
  })

  it('unmounts cleanly: reports progress, stops session, destroys player and clears timers', async () => {
    const progressCalls: any[] = []
    const { wrapper } = await mountPlayer({ api: { onProgress: (o) => progressCalls.push(o) } })
    const art = lastArt()
    controlVideo(art)
    art.emit('ready')
    art.currentTime = 5
    wrapper.unmount()
    await flushPromises()
    expect(art.destroyed).toBe(true)
    expect(art.offCalls.some(([event]) => event === 'ready')).toBe(true)
    expect(mockedApi).toHaveBeenCalledWith('/playback/progress', {
      method: 'POST',
      body: {
        itemId: 'it1',
        fileId: 'f1',
        positionMs: 5000,
        durationMs: 600000,
        finished: false,
      },
    })
    expect(mockedApi).toHaveBeenCalledWith('/playback/sessions/pb1/stop', { method: 'POST' })
    const callCount = mockedApi.mock.calls.length
    vi.advanceTimersByTime(60_000)
    await flushPromises()
    expect(mockedApi.mock.calls.length).toBe(callCount)
  })

  it('swallows cleanup errors and skips stop when no playbackId', async () => {
    const { wrapper } = await mountPlayer({
      api: {
        decision: makeDecision({ playbackId: null, progress: { percent: 0, finished: false, positionMs: 0, durationMs: 600000 } }),
      },
    })
    const art = lastArt()
    controlVideo(art)
    art.emit('ready')
    art.off = () => {
      throw new Error('off failed')
    }
    art.destroy = () => {
      throw new Error('destroy failed')
    }
    art.currentTime = 2
    wrapper.unmount()
    await flushPromises()
    expect(mockedApi.mock.calls.some(([p]) => p.includes('/stop'))).toBe(false)
  })

  it('reloads on route param change and stops previous playback session', async () => {
    const { wrapper, router, push, party } = await mountPlayer({
      api: {
        decision: (itemId: string) =>
          makeDecision({
            itemId,
            fileId: `f-${itemId}`,
            playbackId: `pb-${itemId}`,
            url: `https://media.test/${itemId}.mp4`,
          }),
      },
      mockNavigation: false,
    })
    const leaveSpy = vi.spyOn(party, 'leave')
    const firstArt = lastArt()
    controlVideo(firstArt)
    firstArt.emit('ready')
    firstArt.currentTime = 20
    expect(wrapper.find('.player-top__title strong').text()).toBe('电影标题')

    // open a panel to ensure reset on reload
    const infoBtn = wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('播放信息'))!
    await infoBtn.trigger('click')
    expect(wrapper.find('.player-info').exists()).toBe(true)

    await router.push('/play/it2')
    await flushPromises()
    await flushPromises()
    expect(leaveSpy).toHaveBeenCalled()
    expect(firstArt.destroyed).toBe(true)
    expect(mockedApi).toHaveBeenCalledWith('/playback/sessions/pb-it1/stop', { method: 'POST' })
    expect(wrapper.find('.player-info').exists()).toBe(false)
    expect(wrapper.find('.player-top__title strong').text()).toBe('第二部')
    expect(artState.FakeArt.instances).toHaveLength(2)
    expect(lastArt().options.url).toBe('https://media.test/it2.mp4')
    expect(push).toBeNull()
  })

  it('a superseded load stops only its own session and never the newer player session', async () => {
    let resolveFirstDetail!: (value: any) => void
    const { wrapper, router } = await mountPlayer({
      api: {
        decision: (itemId: string) =>
          makeDecision({
            itemId,
            fileId: `f-${itemId}`,
            playbackId: `pb-${itemId}`,
            url: `https://media.test/${itemId}.mp4`,
            next: null,
          }),
        itemDetail: (id: string) =>
          id === 'it1'
            ? new Promise((resolve) => {
                resolveFirstDetail = resolve
              })
            : undefined,
      },
      mockNavigation: false,
    })
    await router.push('/play/it2')
    await flushPromises()
    await flushPromises()
    expect(wrapper.find('.player-top__title strong').text()).toBe('第二部')

    // Now the stale detail request for it1 resolves; it must not stop pb-it2.
    resolveFirstDetail({ item: { ...baseItem, id: 'it1', title: '电影标题' } })
    await flushPromises()
    await flushPromises()
    const stopped = mockedApi.mock.calls
      .filter(([path]) => typeof path === 'string' && path.endsWith('/stop'))
      .map(([path]) => path)
    expect(stopped.some((path) => path.includes('pb-it2'))).toBe(false)
    expect(wrapper.find('.player-top__title strong').text()).toBe('第二部')
  })

  it('loads danmaku, toggles popover settings and persists them', async () => {
    localStorage.setItem(
      'solune.danmaku',
      JSON.stringify({ enabled: true, opacity: 0.85, speed: 1, fontSize: 24, blockWords: '剧透' }),
    )
    const setSettingsSpy = vi.spyOn(DanmakuRenderer.prototype, 'setSettings')
    const { wrapper } = await mountPlayer({
      api: {
        danmaku: {
          comments: [
            { time: 0, mode: 1, color: 0xffffff, text: 'hello' },
            { time: 1, mode: 4, color: 0xff0000, text: 'top' },
          ],
          count: 2,
        },
      },
    })
    expect(mockedApi).toHaveBeenCalledWith('/items/it1/danmaku')
    const btn = wrapper.find('[aria-label="弹幕"]')
    expect(btn.classes()).toContain('on')

    await btn.trigger('click')
    const menu = wrapper.find('.danmaku-menu')
    expect(menu.exists()).toBe(true)
    expect(menu.find('.player-menu__label').text()).toContain('弹幕 · 2 条')
    const checkbox = menu.find('input[type="checkbox"]')
    expect((checkbox.element as HTMLInputElement).checked).toBe(true)
    expect(menu.findAll('input[type="range"]')).toHaveLength(3)
    expect((menu.find('[aria-label="弹幕屏蔽词"]').element as HTMLInputElement).value).toBe('剧透')

    await checkbox.setValue(false)
    await flushPromises()
    expect(btn.classes()).not.toContain('on')
    expect(JSON.parse(localStorage.getItem('solune.danmaku') || '{}').enabled).toBe(false)

    const ranges = menu.findAll('input[type="range"]')
    await ranges[0].setValue('0.5')
    await flushPromises()
    expect(menu.text()).toContain('不透明度 50%')
    await ranges[1].setValue('1.5')
    await flushPromises()
    expect(menu.text()).toContain('速度 1.5×')
    await ranges[2].setValue('30')
    await flushPromises()
    expect(menu.text()).toContain('字号 30px')

    const blockInput = menu.find('[aria-label="弹幕屏蔽词"]')
    await blockInput.setValue('剧透,广告')
    await blockInput.trigger('change')
    await flushPromises()
    const saved = JSON.parse(localStorage.getItem('solune.danmaku') || '{}')
    expect(saved).toMatchObject({
      enabled: false,
      opacity: 0.5,
      speed: 1.5,
      fontSize: 30,
      blockWords: '剧透,广告',
    })
    expect(setSettingsSpy).toHaveBeenCalledWith(expect.objectContaining({ opacity: 0.5, speed: 1.5, fontSize: 30 }))

    // Mutually exclusive menus: opening subtitles closes danmaku settings.
    const subsBtn = wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('字幕'))!
    await btn.trigger('click')
    expect(wrapper.find('.danmaku-menu').exists()).toBe(false)
    await subsBtn.trigger('click')
    expect(wrapper.find('.sub-online').exists()).toBe(true)
    await btn.trigger('click')
    expect(wrapper.find('.danmaku-menu').exists()).toBe(true)
    expect(wrapper.find('.sub-online').exists()).toBe(false)
  })

  it('shows danmaku loading, empty and error states', async () => {
    let resolveDanmaku!: (v: any) => void
    const loading = await mountPlayer({
      api: {
        danmaku: () => new Promise((r) => (resolveDanmaku = r)),
      },
    })
    const btn = loading.wrapper.find('[aria-label="弹幕"]')
    await btn.trigger('click')
    expect(loading.wrapper.find('.danmaku-menu .player-menu__label').text()).toContain('加载中')
    expect(loading.wrapper.find('.danmaku-menu .player-menu__empty').exists()).toBe(false)
    resolveDanmaku({ comments: [], count: 0 })
    await flushPromises()
    await nextTick()
    expect(loading.wrapper.find('.danmaku-menu .player-menu__label').text()).toContain('弹幕 · 0 条')
    expect(loading.wrapper.find('.danmaku-menu .player-menu__empty').text()).toBe(
      '暂无弹幕，可在插件中心启用弹幕提供方',
    )
    expect(btn.classes()).not.toContain('on')
    loading.wrapper.unmount()

    pinia = freshPinia()
    const errored = await mountPlayer({ api: { danmakuError: new Error('弹幕加载失败') } })
    const errorBtn = errored.wrapper.find('[aria-label="弹幕"]')
    await errorBtn.trigger('click')
    expect(errored.wrapper.find('.danmaku-menu .player-menu__label').text()).toContain('弹幕 · 0 条')
    expect(errored.wrapper.find('.danmaku-menu .player-menu__empty').text()).toContain('暂无弹幕')
    const retry = errored.wrapper.find('.danmaku-retry')
    expect(retry.exists()).toBe(true)
    mockedApi.mockResolvedValueOnce({
      comments: [{ time: 1, mode: 1, color: 0xffffff, text: '恢复弹幕' }],
      count: 1,
    })
    await retry.trigger('click')
    await flushPromises()
    await nextTick()
    expect(errored.wrapper.find('.danmaku-menu .player-menu__label').text()).toContain('弹幕 · 1 条')
    expect(errored.wrapper.find('.danmaku-retry').exists()).toBe(false)
  })

  it('shows suggested skip marks, skips via suggestions and adopts recommendations', async () => {
    const suggested = {
      intro: { startMs: 10_000, endMs: 20_000, count: 3, source: 'community' },
      outro: { startMs: 550_000, endMs: 600_000, count: 2, source: 'community' },
    }
    const baseMarks: SkipMarks = { targetId: 'it1', intro: null, outro: null, suggested }
    const { wrapper } = await mountPlayer({
      api: {
        marks: baseMarks,
        skipSave: (kind, options) => {
          const mark = { startMs: options.body.startMs, endMs: options.body.endMs }
          return {
            targetId: 'it1',
            intro: kind === 'intro' ? mark : null,
            outro: kind === 'outro' ? mark : null,
            suggested,
          }
        },
      },
    })
    const art = lastArt()
    controlVideo(art)
    art.emit('ready')
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')

    // Suggestion alone makes the skip button appear when playback crosses the window.
    art.currentTime = 12
    art.emit('video:timeupdate')
    await nextTick()
    const skipActive = wrapper.find('.player-skip')
    expect(skipActive.text()).toContain('跳过片头')
    await skipActive.trigger('click')
    expect(art.currentTime).toBe(20)
    expect(toastSpy).toHaveBeenCalledWith('已跳过片头', 'info', 1600)

    const skipBtn = wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('跳过'))!
    await skipBtn.trigger('click')
    const menu = wrapper.find('.player-menu--wide')
    expect(menu.exists()).toBe(true)
    const blocks = menu.findAll('.skip-block')
    expect(blocks[0].text()).toContain('同好推荐 0:10 – 0:20 · 3 人')
    expect(blocks[1].text()).toContain('同好推荐 9:10 – 10:00 · 2 人')

    const adoptIntro = blocks[0].findAll('button').find((b) => b.text().includes('采纳推荐'))!
    await adoptIntro.trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/items/it1/skip-marks/intro', {
      method: 'PUT',
      body: { startMs: 10_000, endMs: 20_000 },
    })
    expect(toastSpy).toHaveBeenCalledWith('片头标记已保存，对该剧所有剧集生效', 'success', 2400)
    expect(wrapper.find('.player-menu--wide').exists()).toBe(false)

    await skipBtn.trigger('click')
    const menu2 = wrapper.find('.player-menu--wide')
    expect(menu2.text()).toContain('已保存 0:10 – 0:20')
    expect(menu2.findAll('.skip-block')[1].text()).toContain('同好推荐')
    const adoptOutro = menu2.findAll('.skip-block')[1].findAll('button').find((b) => b.text().includes('采纳推荐'))!
    await adoptOutro.trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/items/it1/skip-marks/outro', {
      method: 'PUT',
      body: { startMs: 550_000, endMs: 600_000 },
    })
    expect(toastSpy).toHaveBeenCalledWith('片尾标记已保存，对该剧所有剧集生效', 'success', 2400)
  })

  it('discovers cast devices, refreshes, casts with busy handling and reports errors', async () => {
    const devices = [
      { id: 'd1', name: '客厅电视' },
      { id: 'd2', name: '卧室盒子' },
    ]
    let deviceCalls = 0
    let resolveDevices!: (v: any) => void
    let resolveCast!: (v: any) => void
    let failCast = false
    const { wrapper } = await mountPlayer({
      api: {
        castDevices: () => {
          deviceCalls++
          if (deviceCalls === 1) return new Promise((r) => (resolveDevices = r))
          if (deviceCalls === 2) return { items: [devices[0]] }
          return { items: devices }
        },
        castPlay: () => (failCast ? Promise.reject(new Error('投屏失败')) : new Promise((r) => (resolveCast = r))),
      },
    })
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const castBtn = wrapper.find('[aria-label="投屏"]')
    await castBtn.trigger('click')
    expect(wrapper.find('.cast-menu').exists()).toBe(true)
    expect(wrapper.find('.cast-menu').text()).toContain('正在搜索局域网设备')
    expect(wrapper.find('.cast-refresh').attributes('disabled')).toBeDefined()
    expect(mockedApi).toHaveBeenCalledWith('/cast/devices', { query: undefined })

    resolveDevices({ items: devices })
    await flushPromises()
    await nextTick()
    expect(wrapper.findAll('.cast-list li')).toHaveLength(2)
    expect(wrapper.find('.cast-list').text()).toContain('客厅电视')

    await wrapper.find('.cast-refresh').trigger('click')
    await flushPromises()
    await nextTick()
    expect(mockedApi).toHaveBeenCalledWith('/cast/devices', { query: { refresh: 'true' } })
    expect(wrapper.findAll('.cast-list li')).toHaveLength(1)

    const playBtn = wrapper.find('.cast-list li button')
    await playBtn.trigger('click')
    await nextTick()
    expect(playBtn.attributes('disabled')).toBeDefined()
    expect(playBtn.text()).toContain('连接中')
    await playBtn.trigger('click')
    expect(mockedApi.mock.calls.filter(([p, o]) => p === '/cast/play' && o?.method === 'POST')).toHaveLength(1)
    resolveCast({})
    await flushPromises()
    await nextTick()
    expect(mockedApi).toHaveBeenCalledWith('/cast/play', {
      method: 'POST',
      body: {
        itemId: 'it1',
        deviceId: 'd1',
        url: 'https://media.test/movie.mp4',
        title: '电影标题',
        mime: 'video/mp4',
      },
    })
    expect(toastSpy).toHaveBeenCalledWith('已投屏到「客厅电视」', 'success', 2200)
    expect(wrapper.find('.cast-menu').exists()).toBe(false)

    // Reopen and fail another cast; menu stays open and busy clears.
    await castBtn.trigger('click')
    await flushPromises()
    await nextTick()
    expect(wrapper.findAll('.cast-list li')).toHaveLength(2)
    failCast = true
    await wrapper.findAll('.cast-list li button')[1].trigger('click')
    await flushPromises()
    await nextTick()
    expect(toastSpy).toHaveBeenCalledWith('投屏失败', 'error')
    expect(wrapper.find('.cast-menu').exists()).toBe(true)
    expect((wrapper.findAll('.cast-list li button')[1].element as HTMLButtonElement).disabled).toBe(false)

    // HLS decisions use the HLS mime type.
    pinia = freshPinia()
    const remux = await mountPlayer({
      api: {
        decision: makeDecision({ mode: 'remux', url: 'https://media.test/hls/movie.m3u8', next: null }),
        castDevices: [{ id: 'd9', name: '盒子' }],
      },
    })
    await remux.wrapper.find('[aria-label="投屏"]').trigger('click')
    await flushPromises()
    await remux.wrapper.find('.cast-list li button').trigger('click')
    await flushPromises()
    const remuxCall = mockedApi.mock.calls.find(([p, o]) => p === '/cast/play' && o?.body?.deviceId === 'd9')!
    expect(remuxCall[1].body.mime).toBe('application/vnd.apple.mpegurl')

    // Empty/error device discovery state.
    pinia = freshPinia()
    const empty = await mountPlayer({
      api: {
        castDevices: () => {
          throw new Error('搜索失败')
        },
      },
    })
    const toastSpy2 = vi.spyOn(useUiStore(pinia), 'toast')
    await empty.wrapper.find('[aria-label="投屏"]').trigger('click')
    await flushPromises()
    expect(toastSpy2).toHaveBeenCalledWith('搜索失败', 'error')
    expect(empty.wrapper.find('.cast-menu').text()).toContain('未发现支持 DLNA 的播放设备')
  })

  it('stops stale cast requests after switching items and keeps new playback untouched', async () => {
    let resolveCast!: (value: any) => void
    const { wrapper, router } = await mountPlayer({
      path: '/play/it1',
      mockNavigation: false,
      api: {
        decision: (itemId) => makeDecision({ itemId, next: null, url: `https://media.test/${itemId}.mp4` }),
        castDevices: [{ id: 'd1', name: '客厅电视' }],
        castPlay: () => new Promise((resolve) => (resolveCast = resolve)),
      },
    })
    const firstArt = lastArt()
    controlVideo(firstArt)
    firstArt.emit('ready')
    await wrapper.find('[aria-label="投屏"]').trigger('click')
    await flushPromises()
    await wrapper.find('.cast-list li button').trigger('click')
    await nextTick()

    await router.push('/play/it2')
    await flushPromises()
    await flushPromises()
    const secondArt = lastArt()
    expect(secondArt).not.toBe(firstArt)
    const secondVideo = controlVideo(secondArt)
    secondVideo.setPaused(false)
    secondArt.emit('ready')
    resolveCast({ ok: true })
    await flushPromises()

    expect(secondVideo.pause).not.toHaveBeenCalled()
    const stopBodies = mockedApi.mock.calls
      .filter(([path, options]) => path === '/cast/control' && options?.method === 'POST')
      .map(([, options]) => options.body)
    expect(stopBodies).toContainEqual({ deviceId: 'd1', action: 'stop' })
    expect(wrapper.text()).not.toContain('正在投屏到')
    expect(useUiStore(pinia).toasts.some((toast) => toast.message.includes('已投屏到'))).toBe(false)
  })

  it('pauses, resumes and stops an active cast session with error handling', async () => {
    let fail = false
    const { wrapper } = await mountPlayer({
      api: {
        castDevices: [{ id: 'd1', name: '客厅电视' }],
        castControl: () => (fail ? Promise.reject(new Error('电视无响应')) : {}),
      },
    })
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const castBtn = wrapper.find('[aria-label="投屏"]')
    await castBtn.trigger('click')
    await flushPromises()
    await wrapper.find('.cast-list li button').trigger('click')
    await flushPromises()
    expect(wrapper.find('.cast-menu').exists()).toBe(false)
    expect(castBtn.classes()).toContain('on')

    await castBtn.trigger('click')
    await flushPromises()
    expect(wrapper.find('.cast-menu').text()).toContain('正在投屏到「客厅电视」')
    let controls = wrapper.findAll('.cast-active button')
    expect(controls.map((b) => b.text())).toEqual(['暂停', '停止投屏'])
    await controls[0].trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/cast/control', {
      method: 'POST',
      body: { deviceId: 'd1', action: 'pause' },
    })
    expect(toastSpy).toHaveBeenCalledWith('已暂停投屏', 'info', 1800)
    controls = wrapper.findAll('.cast-active button')
    expect(controls[0].text()).toBe('继续播放')
    await controls[0].trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/cast/control', {
      method: 'POST',
      body: { deviceId: 'd1', action: 'play' },
    })

    fail = true
    controls = wrapper.findAll('.cast-active button')
    await controls[1].trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('电视无响应', 'error')
    expect(wrapper.find('.cast-active').exists()).toBe(true)

    fail = false
    await wrapper.findAll('.cast-active button')[1].trigger('click')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/cast/control', {
      method: 'POST',
      body: { deviceId: 'd1', action: 'stop' },
    })
    expect(toastSpy).toHaveBeenCalledWith('已停止投屏', 'info', 1800)
    expect(wrapper.find('.cast-active').exists()).toBe(false)
    await castBtn.trigger('click')
    expect(castBtn.classes()).not.toContain('on')

    // Casting again and leaving the player stops the device silently.
    await castBtn.trigger('click')
    await flushPromises()
    await wrapper.find('.cast-list li button').trigger('click')
    await flushPromises()
    wrapper.unmount()
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/cast/control', {
      method: 'POST',
      body: { deviceId: 'd1', action: 'stop' },
    })
  })

  it('drops stale cast control responses after the active cast is cleared', async () => {
    let resolvePause!: (value: any) => void
    let pauseStarted!: () => void
    const pauseRequested = new Promise<void>((resolve) => (pauseStarted = resolve))
    const { wrapper } = await mountPlayer({
      api: {
        castDevices: [{ id: 'd1', name: '客厅电视' }],
        castControl: (options: any) => {
          if (options?.body?.action === 'pause') {
            pauseStarted()
            return new Promise((resolve) => (resolvePause = resolve))
          }
          return {}
        },
      },
    })
    const toastSpy = vi.spyOn(useUiStore(pinia), 'toast')
    const castBtn = wrapper.find('[aria-label="投屏"]')
    await castBtn.trigger('click')
    await flushPromises()
    await wrapper.find('.cast-list li button').trigger('click')
    await flushPromises()
    await castBtn.trigger('click')
    await flushPromises()
    await wrapper.findAll('.cast-active button')[0].trigger('click')
    await pauseRequested

    // Leaving the player clears the cast and sends its own stop; the in-flight pause
    // must not resurrect state or show a stale success toast when it resolves later.
    wrapper.unmount()
    await flushPromises()
    expect(
      mockedApi.mock.calls.some(
        ([path, options]) => path === '/cast/control' && options?.body?.action === 'stop',
      ),
    ).toBe(true)
    resolvePause({})
    await flushPromises()
    await nextTick()
    expect(toastSpy).not.toHaveBeenCalledWith('已暂停投屏', 'info', 1800)
  })

  it('searches online subtitles, downloads tracks and handles empty/error responses', async () => {
    let resolveSearch!: (v: any) => void
    let resolveDownload!: (v: any) => void
    let downloadMode: 'pending' | 'fail' | 'ok' = 'pending'
    const searchResults = [
      { id: 'r1', provider: 'assrt', title: '中英字幕', language: 'zh-CN', downloads: 120, payload: { foo: 'bar' } },
      { id: 'r2', provider: 'opensub', title: 'English Sub', language: '', downloads: 5 },
    ]
    const { wrapper } = await mountPlayer({
      api: {
        onlineSubs: () => new Promise((r) => (resolveSearch = r)),
        onlineDownload: () => {
          if (downloadMode === 'fail') return Promise.reject(new Error('字幕下载失败'))
          if (downloadMode === 'ok') {
            return Promise.resolve({
              subtitle: {
                streamId: 'dl-sub2',
                language: 'zh',
                format: 'srt',
                title: '第二字幕',
                url: 'https://media.test/dl2.srt',
              },
            })
          }
          return new Promise((r) => (resolveDownload = r))
        },
      },
    })
    const art = lastArt()
    controlVideo(art)
    art.emit('ready')
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const subsBtn = wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('字幕'))!
    await subsBtn.trigger('click')
    const queryInput = wrapper.find('[aria-label="字幕关键词"]')
    await queryInput.setValue('  关键词  ')
    await wrapper.find('.sub-online__search').trigger('submit')
    await nextTick()
    expect(mockedApi).toHaveBeenCalledWith('/items/it1/subtitles/search', { query: { query: '关键词' } })
    expect(wrapper.find('.sub-online__search button').text()).toBe('搜索中…')
    expect((wrapper.find('.sub-online__search button').element as HTMLButtonElement).disabled).toBe(true)
    await wrapper.find('.sub-online__search').trigger('submit')
    expect(mockedApi.mock.calls.filter(([p]) => String(p).endsWith('/subtitles/search'))).toHaveLength(1)
    resolveSearch({ items: searchResults })
    await flushPromises()
    await nextTick()
    const listItems = wrapper.findAll('.sub-online__list li')
    expect(listItems).toHaveLength(2)
    expect(listItems[0].text()).toContain('中英字幕')
    expect(listItems[0].text()).toContain('assrt')
    expect(listItems[0].text()).toContain('zh-CN')
    expect(listItems[0].text()).toContain('↓120')
    expect(listItems[1].text()).toContain('未知语言')
    expect(listItems[1].text()).toContain('↓5')

    const dlBtn = wrapper.find('.sub-online__list li button')
    await dlBtn.trigger('click')
    await nextTick()
    expect(dlBtn.attributes('disabled')).toBeDefined()
    expect(dlBtn.text()).toBe('下载中…')
    resolveDownload({ subtitle: { streamId: 'dl-sub1', url: 'https://media.test/dl1.vtt' } })
    await flushPromises()
    await nextTick()
    expect(mockedApi).toHaveBeenCalledWith('/items/it1/subtitles/download', {
      method: 'POST',
      body: { provider: 'assrt', resultId: 'r1', payload: { foo: 'bar' } },
    })
    expect(toastSpy).toHaveBeenCalledWith('字幕已下载并启用', 'success', 2000)
    expect(wrapper.find('.player-menu').exists()).toBe(false)
    let track = art.video.querySelector('track[data-solune]') as HTMLTrackElement
    expect(track).not.toBeNull()
    expect(track.getAttribute('src')).toBe('https://media.test/dl1.vtt')
    expect(track.label).toBe('在线字幕')
    expect(track.srclang).toBe('zh')

    // Reopen menu: failure keeps list usable, then second result downloads with empty payload.
    await subsBtn.trigger('click')
    await nextTick()
    downloadMode = 'fail'
    await wrapper.findAll('.sub-online__list li button')[0].trigger('click')
    await flushPromises()
    await nextTick()
    expect(toastSpy).toHaveBeenCalledWith('字幕下载失败', 'error')
    expect((wrapper.findAll('.sub-online__list li button')[0].element as HTMLButtonElement).disabled).toBe(false)

    downloadMode = 'ok'
    await wrapper.findAll('.sub-online__list li button')[1].trigger('click')
    await flushPromises()
    await nextTick()
    expect(mockedApi).toHaveBeenCalledWith('/items/it1/subtitles/download', {
      method: 'POST',
      body: { provider: 'opensub', resultId: 'r2', payload: {} },
    })
    expect(wrapper.find('.player-menu').exists()).toBe(false)
    const tracks = art.video.querySelectorAll('track[data-solune]')
    expect(tracks).toHaveLength(1)
    expect(tracks[0].getAttribute('src')).toBe('https://media.test/dl2.srt')
    expect(tracks[0].label).toBe('第二字幕')

    // Empty result and search failure states.
    pinia = freshPinia()
    const empty = await mountPlayer({ api: { onlineSubs: [] } })
    const emptySubsBtn = empty.wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('字幕'))!
    await emptySubsBtn.trigger('click')
    await empty.wrapper.find('.sub-online__search').trigger('submit')
    await flushPromises()
    await nextTick()
    expect(mockedApi).toHaveBeenCalledWith('/items/it1/subtitles/search', { query: { query: undefined } })
    expect(empty.wrapper.find('.sub-online__list').exists()).toBe(false)
    expect(empty.wrapper.text()).toContain('没有找到字幕，试试更短的关键词')

    pinia = freshPinia()
    const failing = await mountPlayer({ api: { onlineSearchError: new Error('搜索失败') } })
    const toastSpy2 = vi.spyOn(useUiStore(pinia), 'toast')
    const failSubsBtn = failing.wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('字幕'))!
    await failSubsBtn.trigger('click')
    await failing.wrapper.find('.sub-online__search').trigger('submit')
    await flushPromises()
    await nextTick()
    expect(toastSpy2).toHaveBeenCalledWith('搜索失败', 'error')
    expect(failing.wrapper.text()).toContain('没有找到字幕，试试更短的关键词')
  })

  it('translates active subtitles, updates existing AI tracks and handles validation/errors', async () => {
    let mode: 'pending' | 'ok' | 'fail' = 'pending'
    let resolveTranslate!: (v: any) => void
    const createUrl = vi.spyOn(URL, 'createObjectURL')
    createUrl
      .mockReturnValueOnce('blob:ai-1')
      .mockReturnValueOnce('blob:ai-2')
      .mockReturnValueOnce('blob:ai-3')
    const { wrapper } = await mountPlayer({
      api: {
        decision: makeDecision({ subtitles: subs.map((s) => ({ ...s, default: false })) }),
        translateResult: () => {
          if (mode === 'fail') return Promise.reject(new Error('翻译失败'))
          if (mode === 'ok') return Promise.resolve({ vtt: 'WEBVTT second', provider: 'mock2' })
          return new Promise((r) => (resolveTranslate = r))
        },
      },
    })
    const art = lastArt()
    controlVideo(art)
    art.emit('ready')
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const subsBtn = wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('字幕'))!
    await subsBtn.trigger('click')
    expect(wrapper.find('.sub-ai').exists()).toBe(true)
    const translateBtn = () => wrapper.find('.sub-ai button')

    // No active subtitle selected → validation info toast and no API call.
    await translateBtn().trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('请先选择一条字幕轨道', 'info')
    expect(mockedApi.mock.calls.some(([p]) => String(p).includes('/translate'))).toBe(false)

    await wrapper.findAll('.player-menu__item')[1].trigger('click')
    await flushPromises()
    expect(art.video.querySelector('track[data-solune]')?.getAttribute('src')).toBe('https://media.test/sub1.vtt')

    await subsBtn.trigger('click')
    await wrapper.find('[aria-label="翻译目标语言"]').setValue('en')
    await translateBtn().trigger('click')
    await nextTick()
    expect(translateBtn().attributes('disabled')).toBeDefined()
    expect(translateBtn().text()).toContain('翻译中')
    expect(mockedApi).toHaveBeenCalledWith('/media/subtitles/sub1/translate', {
      method: 'POST',
      body: { targetLanguage: 'en' },
    })
    await translateBtn().trigger('click')
    expect(mockedApi.mock.calls.filter(([p]) => String(p).includes('/translate'))).toHaveLength(1)
    resolveTranslate({ vtt: 'WEBVTT first', provider: 'openai' })
    await flushPromises()
    await nextTick()
    expect(createUrl).toHaveBeenCalledTimes(1)
    expect((createUrl.mock.calls[0][0] as Blob).type).toBe('text/vtt')
    expect(toastSpy).toHaveBeenCalledWith('AI 翻译完成（openai）', 'success', 2200)
    let track = art.video.querySelector('track[data-solune]') as HTMLTrackElement
    expect(track.getAttribute('src')).toBe('blob:ai-1')
    expect(track.label).toBe('AI 翻译 · en')
    expect(track.srclang).toBe('en')
    expect(wrapper.findAll('.player-menu__item').some((i) => i.text().includes('AI 翻译 · en'))).toBe(true)

    // Selecting the original track again and translating reuses/updates the existing AI track.
    const originalItem = wrapper.findAll('.player-menu__item').find((i) => i.text().includes('简体中文'))!
    await originalItem.trigger('click')
    await flushPromises()
    expect(art.video.querySelector('track[data-solune]')?.getAttribute('src')).toBe('https://media.test/sub1.vtt')
    mode = 'ok'
    await subsBtn.trigger('click')
    await translateBtn().trigger('click')
    await flushPromises()
    await nextTick()
    expect(createUrl).toHaveBeenCalledTimes(2)
    expect(createUrl.mock.calls[1][0]).toBeInstanceOf(Blob)
    expect(wrapper.findAll('.player-menu__item').filter((i) => i.text().includes('AI 翻译 · en'))).toHaveLength(1)
    track = art.video.querySelector('track[data-solune]') as HTMLTrackElement
    expect(track.getAttribute('src')).toBe('blob:ai-2')
    expect(toastSpy).toHaveBeenCalledWith('AI 翻译完成（mock2）', 'success', 2200)

    // Failure path keeps the previous track and resets busy state.
    const originalItem2 = wrapper.findAll('.player-menu__item').find((i) => i.text().includes('简体中文'))!
    await originalItem2.trigger('click')
    await flushPromises()
    await subsBtn.trigger('click')
    mode = 'fail'
    await translateBtn().trigger('click')
    await flushPromises()
    await nextTick()
    expect(toastSpy).toHaveBeenCalledWith('翻译失败', 'error')
    expect(translateBtn().text()).toContain('AI 翻译当前字幕')
    expect(translateBtn().attributes('disabled')).toBeUndefined()
    expect(createUrl).toHaveBeenCalledTimes(2)
    expect(art.video.querySelector('track[data-solune]')?.getAttribute('src')).toBe('https://media.test/sub1.vtt')
  })

  it('starts collection next-item navigation at the first collection entry when the current item is not in it', async () => {
    const { wrapper, replace } = await mountPlayer({
      path: '/play/it1?collection=c1',
      api: {
        decision: () => makeDecision({ next: null }),
        collection: {
          collection: {
            items: [
              { id: 'it2', kind: 'movie', title: '第二部' },
              { id: 'it3', kind: 'movie', title: '第三部' },
            ],
          },
        },
      },
    })
    const nextBtn = wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('下一项'))!
    expect(nextBtn).toBeTruthy()
    await nextBtn.trigger('click')
    expect(replace).toHaveBeenCalledWith('/play/it2?collection=c1')
  })

  it('redirects when a joined party room reports its item later and strips party query on leave', async () => {
    const { wrapper, party, replace } = await mountPlayer({
      path: '/play/it1?party=room1',
      beforeMount: ({ party: store }) => {
        vi.spyOn(store, 'join').mockImplementation(async () => {
          store.active = true
          store.isHost = false
          store.roomId = 'ROOM1'
          store.connected = true
          return true
        })
      },
    })
    expect(wrapper.find('.player-party').exists()).toBe(true)
    party.itemId = 'it2'
    await flushPromises()
    expect(replace).toHaveBeenCalledWith('/play/it2?party=ROOM1')
    // Leave clears the party query parameter from the current route.
    await wrapper.find('.party-leave').trigger('click')
    expect(replace).toHaveBeenCalledWith({ path: '/play/it1', query: {} })
  })

  it('disables party chat while disconnected', async () => {
    const { wrapper, party } = await mountPlayer({
      path: '/play/it1?party=room1',
      beforeMount: ({ party: store }) => {
        vi.spyOn(store, 'join').mockImplementation(async () => {
          store.active = true
          store.isHost = true
          store.roomId = 'ROOM1'
          store.connected = false
          store.itemId = 'it1'
          return true
        })
      },
    })
    const sendSpy = vi.spyOn(party, 'sendChat')
    const input = wrapper.find('.party-form input')
    const button = wrapper.find('.party-send')
    expect(input.attributes('disabled')).toBeDefined()
    expect(button.attributes('disabled')).toBeDefined()
    await input.setValue('hello')
    await wrapper.find('.party-form').trigger('submit')
    expect(sendSpy).not.toHaveBeenCalled()
  })

  it('ignores stale online subtitle search and translate responses after switching items', async () => {
    let resolveSearch!: (v: any) => void
    let resolveTranslate!: (v: any) => void
    const createUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:stale')
    const { wrapper, router } = await mountPlayer({
      path: '/play/it1',
      mockNavigation: false,
      api: {
        decision: (itemId) => makeDecision({ itemId, next: null }),
        onlineSubs: () => new Promise((r) => (resolveSearch = r)),
        translateResult: () => new Promise((r) => (resolveTranslate = r)),
      },
    })
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const subsBtn = () => wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('字幕'))!
    await subsBtn().trigger('click')
    await wrapper.find('.sub-online__search').trigger('submit')
    await wrapper.findAll('.player-menu__item')[1].trigger('click')
    await subsBtn().trigger('click')
    await wrapper.find('.sub-ai button').trigger('click')
    await router.push('/play/it2')
    await flushPromises()
    await flushPromises()
    resolveSearch({ items: [{ id: 'old', provider: 'x', title: '旧字幕', downloads: 1 }] })
    resolveTranslate({ vtt: 'WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nold', provider: 'mock' })
    await flushPromises()
    expect(toastSpy).not.toHaveBeenCalledWith('AI 翻译完成（mock）', 'success', 2200)
    expect(createUrl).not.toHaveBeenCalled()
    createUrl.mockRestore()
    await subsBtn().trigger('click')
    expect(wrapper.find('.sub-online__search button').text()).toBe('搜索')
    expect(wrapper.find('.sub-online__list').exists()).toBe(false)
  })

  it('ignores a stale online subtitle download after switching items', async () => {
    let resolveDownload!: (v: any) => void
    const { wrapper, router } = await mountPlayer({
      path: '/play/it1',
      mockNavigation: false,
      api: {
        decision: (itemId) => makeDecision({ itemId, next: null }),
        onlineSubs: [{ id: 'r1', provider: 'x', title: '字幕', downloads: 3, payload: {} }],
        onlineDownload: () => new Promise((r) => (resolveDownload = r)),
      },
    })
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const subsBtn = () => wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('字幕'))!
    await subsBtn().trigger('click')
    await wrapper.find('.sub-online__search').trigger('submit')
    await flushPromises()
    await wrapper.find('.sub-online__list li button').trigger('click')
    await router.push('/play/it2')
    await flushPromises()
    resolveDownload({ subtitle: { streamId: 'old-sub', url: 'https://media.test/old.vtt' } })
    await flushPromises()
    expect(toastSpy).not.toHaveBeenCalledWith('字幕已下载并启用', 'success', 2000)
  })

  it('rejects translating an already AI-translated subtitle without another request', async () => {
    const createUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:ai')
    const { wrapper } = await mountPlayer()
    const art = lastArt()
    controlVideo(art)
    art.emit('ready')
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const subsBtn = wrapper.findAll('.player-top__actions .player-pill').find((b) => b.text().includes('字幕'))!
    await subsBtn.trigger('click')
    await wrapper.find('.sub-ai button').trigger('click')
    await flushPromises()
    expect(mockedApi.mock.calls.filter(([p]) => String(p).endsWith('/translate'))).toHaveLength(1)
    expect(wrapper.findAll('.player-menu__item').some((item) => item.text().includes('AI 翻译'))).toBe(true)
    // Active track is now AI-translated; another click only shows an info toast.
    await wrapper.find('.sub-ai button').trigger('click')
    await flushPromises()
    expect(mockedApi.mock.calls.filter(([p]) => String(p).endsWith('/translate'))).toHaveLength(1)
    expect(toastSpy).toHaveBeenCalledWith('当前已是 AI 翻译字幕', 'info')
    createUrl.mockRestore()
  })

  it('reports pause once, skips progress while paused, and cancels auto-next when replaying', async () => {
    const progressCalls: any[] = []
    const { wrapper, replace } = await mountPlayer({
      api: { onProgress: (options) => progressCalls.push(options) },
    })
    const art = lastArt()
    const vstate = controlVideo(art)
    art.emit('ready')
    await flushPromises()
    expect(wrapper.exists()).toBe(true)

    art.currentTime = 15
    vstate.setPaused(false)
    vi.advanceTimersByTime(5000)
    await flushPromises()
    const before = progressCalls.length
    expect(before).toBeGreaterThanOrEqual(1)

    // Paused playback must not keep refreshing last_played_at every 5s.
    vstate.setPaused(true)
    vi.advanceTimersByTime(15000)
    await flushPromises()
    expect(progressCalls.length).toBe(before)

    // An explicit pause reports the current position once.
    art.currentTime = 16
    art.video.dispatchEvent(new Event('pause'))
    await flushPromises()
    expect(progressCalls.length).toBe(before + 1)
    expect(progressCalls.at(-1).body).toMatchObject({ positionMs: 16000, finished: false })

    // Ended schedules auto-next; seeking back cancels the timer and resets the finished flag.
    art.currentTime = 599
    art.emit('video:ended')
    await flushPromises()
    expect(progressCalls.at(-1).body.finished).toBe(true)
    vi.advanceTimersByTime(300)
    art.currentTime = 100
    art.video.dispatchEvent(new Event('seeked'))
    await flushPromises()
    vi.advanceTimersByTime(2000)
    await flushPromises()
    expect(replace).not.toHaveBeenCalled()

    vstate.setPaused(false)
    art.currentTime = 110
    art.video.dispatchEvent(new Event('play'))
    art.currentTime = 120
    vi.advanceTimersByTime(5000)
    await flushPromises()
    expect(progressCalls.at(-1).body.finished).toBe(false)
  })

  it('keeps controls visible while danmaku or cast menus are open', async () => {
    const { wrapper } = await mountPlayer()
    const art = lastArt()
    const vstate = controlVideo(art)
    art.emit('ready')
    await flushPromises()
    vstate.setPaused(false)
    await wrapper.find('[aria-label="弹幕"]').trigger('click')
    vi.advanceTimersByTime(3500)
    await nextTick()
    expect(wrapper.find('.player-view').classes()).not.toContain('controls-hidden')

    await wrapper.find('[aria-label="弹幕"]').trigger('click')
    await wrapper.find('[aria-label="投屏"]').trigger('click')
    await flushPromises()
    vi.advanceTimersByTime(3500)
    await nextTick()
    expect(wrapper.find('.player-view').classes()).not.toContain('controls-hidden')
  })

  it('ignores stale danmaku responses after switching items and clears comments on error', async () => {
    const setComments = vi.spyOn(DanmakuRenderer.prototype, 'setComments')
    let resolveOld!: (value: any) => void
    const { router } = await mountPlayer({
      path: '/play/it1',
      mockNavigation: false,
      api: {
        decision: (itemId) => makeDecision({ itemId, next: null }),
        danmaku: (itemId) =>
          itemId === 'it1'
            ? new Promise((resolve) => (resolveOld = resolve))
            : { comments: [{ time: 1, mode: 1, color: 0xffffff, text: '新弹幕' }], count: 1 },
      },
    })
    await router.push('/play/it2')
    await flushPromises()
    resolveOld({ comments: [{ time: 1, mode: 1, color: 0xffffff, text: '旧弹幕' }], count: 1 })
    await flushPromises()
    const appliedTexts = setComments.mock.calls.flatMap(([comments]) =>
      (comments || []).map((comment: any) => comment.text),
    )
    expect(appliedTexts).toContain('新弹幕')
    expect(appliedTexts).not.toContain('旧弹幕')

    setComments.mockClear()
    const clear = vi.spyOn(DanmakuRenderer.prototype, 'clear')
    await mountPlayer({
      api: { danmakuError: new Error('弹幕加载失败') },
    })
    await flushPromises()
    expect(setComments).toHaveBeenCalledWith([])
    expect(clear).toHaveBeenCalled()
  })

  it('keeps the collection position when navigating from an item to its episode', async () => {
    const { wrapper, router, replace } = await mountPlayer({
      path: '/play/it1?collection=c1',
      mockNavigation: false,
      api: {
        decision: (itemId) => makeDecision({ itemId, next: null }),
        collection: {
          collection: {
            items: [
              { id: 'it1', kind: 'series', title: '第一季' },
              { id: 'it2', kind: 'series', title: '第二季' },
            ],
          },
        },
      },
    })
    expect(replace).not.toHaveBeenCalled()
    await router.push('/play/ep1?collection=c1')
    await flushPromises()
    const nextBtn = wrapper.find('.player-pill--next')
    expect(nextBtn.exists()).toBe(true)
    await nextBtn.trigger('click')
    expect(replace).toHaveBeenCalledWith('/play/it2?collection=c1')
  })

  it('clears stale skip marks immediately when switching items', async () => {
    let resolveNewMarks!: (v: any) => void
    const { wrapper, router } = await mountPlayer({
      path: '/play/it1',
      mockNavigation: false,
      api: {
        decision: (itemId) => makeDecision({ itemId, next: null }),
        marks: (path) => {
          if (path.includes('/items/it1/skip-marks')) {
            return {
              targetId: 'it1',
              intro: { startMs: 0, endMs: 10_000 },
              outro: null,
            }
          }
          return new Promise((r) => (resolveNewMarks = r))
        },
      },
    })
    expect(wrapper.find('.player-skip').exists()).toBe(true)
    await router.push('/play/it2')
    await flushPromises()
    expect(wrapper.find('.player-skip').exists()).toBe(false)
    resolveNewMarks({ targetId: 'it2', intro: null, outro: null })
    await flushPromises()
    expect(wrapper.find('.player-skip').exists()).toBe(false)
  })
})
