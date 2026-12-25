import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  DEFAULT_DANMAKU_SETTINGS,
  DanmakuRenderer,
  danmakuColor,
  filterDanmaku,
  loadDanmakuSettings,
  parseBlockWords,
  saveDanmakuSettings,
  type DanmakuComment,
} from '@/lib/danmaku'

interface FakeCtx {
  globalAlpha: number
  fillStyle: string
  strokeStyle: string
  font: string
  textBaseline: string
  lineWidth: number
  clearRect: ReturnType<typeof vi.fn>
  measureText: ReturnType<typeof vi.fn>
  fillText: ReturnType<typeof vi.fn>
  strokeText: ReturnType<typeof vi.fn>
}

function makeCtx(measureWidth?: (text: string) => number): FakeCtx {
  return {
    globalAlpha: 1,
    fillStyle: '#000',
    strokeStyle: '#000',
    font: '',
    textBaseline: 'alphabetic',
    lineWidth: 1,
    clearRect: vi.fn(),
    measureText: vi.fn((text: string) => ({ width: measureWidth ? measureWidth(text) : text.length * 10 })),
    fillText: vi.fn(),
    strokeText: vi.fn(),
  }
}

function makeCanvas(clientWidth = 800, clientHeight = 450, ctx: FakeCtx = makeCtx()) {
  const canvas = document.createElement('canvas')
  Object.defineProperty(canvas, 'clientWidth', { configurable: true, value: clientWidth })
  Object.defineProperty(canvas, 'clientHeight', { configurable: true, value: clientHeight })
  Object.defineProperty(canvas, 'width', { configurable: true, writable: true, value: clientWidth || 800 })
  Object.defineProperty(canvas, 'height', { configurable: true, writable: true, value: clientHeight || 450 })
  Object.defineProperty(canvas, 'getContext', {
    configurable: true,
    value: vi.fn(() => ctx),
  })
  return { canvas, ctx }
}

const sampleComments: DanmakuComment[] = [
  { time: 0, mode: 1, color: 0xff0000, text: 'scroll' },
  { time: 0, mode: 4, color: 0x00ff00, text: 'top' },
  { time: 0, mode: 5, color: 0x0000ff, text: 'bottom' },
  { time: 100, mode: 1, color: 0xffffff, text: 'future' },
  { time: 0, mode: 1, color: 0xffffff, text: 'blocked' },
]

beforeEach(() => {
  localStorage.clear()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('danmaku settings helpers', () => {
  it('returns default settings when nothing is stored or storage fails', () => {
    expect(loadDanmakuSettings()).toEqual(DEFAULT_DANMAKU_SETTINGS)
    expect(loadDanmakuSettings()).not.toBe(DEFAULT_DANMAKU_SETTINGS)

    localStorage.setItem('solune.danmaku', '{bad json')
    expect(loadDanmakuSettings()).toEqual(DEFAULT_DANMAKU_SETTINGS)

    localStorage.setItem('solune.danmaku', 'null')
    expect(loadDanmakuSettings()).toEqual(DEFAULT_DANMAKU_SETTINGS)

    localStorage.setItem('solune.danmaku', '42')
    expect(loadDanmakuSettings()).toEqual(DEFAULT_DANMAKU_SETTINGS)

    const getSpy = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied')
    })
    expect(loadDanmakuSettings()).toEqual(DEFAULT_DANMAKU_SETTINGS)
    getSpy.mockRestore()
  })

  it('merges stored settings, clamps numeric ranges and ignores invalid fields', () => {
    localStorage.setItem(
      'solune.danmaku',
      JSON.stringify({
        enabled: false,
        opacity: 0.1,
        speed: 9,
        fontSize: -4,
        blockWords: '剧透',
      }),
    )
    expect(loadDanmakuSettings()).toEqual({
      enabled: false,
      opacity: 0.2,
      speed: 2,
      fontSize: 14,
      blockWords: '剧透',
    })

    localStorage.setItem(
      'solune.danmaku',
      JSON.stringify({
        enabled: true,
        opacity: 'not-a-number',
        speed: 'fast',
        fontSize: null,
        blockWords: 123,
      }),
    )
    expect(loadDanmakuSettings()).toEqual({
      enabled: true,
      opacity: 0.2,
      speed: 0.5,
      fontSize: 24,
      blockWords: '',
    })

    // Missing fields use defaults; `enabled: false` is the only false value.
    localStorage.setItem('solune.danmaku', JSON.stringify({ enabled: false }))
    expect(loadDanmakuSettings()).toEqual({
      ...DEFAULT_DANMAKU_SETTINGS,
      enabled: false,
    })

    localStorage.setItem('solune.danmaku', JSON.stringify({ opacity: 0.65, speed: 0.75, fontSize: 30 }))
    expect(loadDanmakuSettings()).toMatchObject({ opacity: 0.65, speed: 0.75, fontSize: 30 })
  })

  it('saves settings and silently ignores storage failures', () => {
    const settings = { ...DEFAULT_DANMAKU_SETTINGS, opacity: 0.5, blockWords: 'a,b' }
    saveDanmakuSettings(settings)
    expect(JSON.parse(localStorage.getItem('solune.danmaku')!)).toEqual(settings)

    const setSpy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('quota exceeded')
    })
    expect(() => saveDanmakuSettings(settings)).not.toThrow()
    setSpy.mockRestore()
  })

  it('parses block words across separators, lowercases, trims and dedupes', () => {
    expect(parseBlockWords(' 剧透, 广告\nSPOILER，剧透;广告 |  |   ')).toEqual(['剧透', '广告', 'spoiler'])
    expect(parseBlockWords('')).toEqual([])
    expect(parseBlockWords(null as any)).toEqual([])
    expect(parseBlockWords(',,,;;;\n')).toEqual([])
  })

  it('filters comments case-insensitively and tolerates missing text', () => {
    const comments: DanmakuComment[] = [
      { time: 0, mode: 1, color: 0, text: 'Hello World' },
      { time: 1, mode: 1, color: 0, text: 'spoiler INSIDE' },
      { time: 2, mode: 1, color: 0, text: '' },
      { time: 3, mode: 1, color: 0, text: undefined as any },
    ]
    expect(filterDanmaku(comments, [])).toBe(comments)
    expect(filterDanmaku(comments, [''])).toHaveLength(4)
    const filtered = filterDanmaku(comments, ['spoiler', 'hello'])
    expect(filtered.map((c) => c.text)).toEqual(['', undefined])
  })

  it('converts numeric and hex colors with clamping', () => {
    expect(danmakuColor(0xff0000)).toBe('#ff0000')
    expect(danmakuColor(0)).toBe('#000000')
    expect(danmakuColor(15.9)).toBe('#00000f')
    expect(danmakuColor(-100)).toBe('#000000')
    expect(danmakuColor(0x1ffffff)).toBe('#ffffff')
    expect(danmakuColor('#00ff88')).toBe('#00ff88')
    expect(danmakuColor('#fff')).toBe('#ffffff')
    expect(danmakuColor('#f0a')).toBe('#ff00aa')
    expect(danmakuColor('ff')).toBe('#0000ff')
    expect(danmakuColor('zz')).toBe('#ffffff')
    expect(danmakuColor(Number.NaN)).toBe('#ffffff')
    expect(danmakuColor(Number.POSITIVE_INFINITY)).toBe('#ffffff')
    expect(danmakuColor(null)).toBe('#ffffff')
    expect(danmakuColor(undefined)).toBe('#ffffff')
  })
})

describe('DanmakuRenderer', () => {
  it('draws scrolling, top and bottom comments and filters blocked/future ones', () => {
    const { canvas, ctx } = makeCanvas()
    const renderer = new DanmakuRenderer(canvas, sampleComments, {
      fontSize: 20,
      opacity: 0.7,
      speed: 1,
      blockWords: 'blocked',
    })
    renderer.draw(0)

    expect(ctx.globalAlpha).toBe(1)
    expect(ctx.font).toContain('600 20px')
    expect(ctx.textBaseline).toBe('top')
    expect(ctx.lineWidth).toBeCloseTo(2.4)
    expect(ctx.strokeStyle).toBe('rgba(0,0,0,0.72)')
    expect(ctx.clearRect).toHaveBeenCalledWith(0, 0, 800, 450)
    expect(ctx.measureText).toHaveBeenCalledTimes(3)
    expect(ctx.measureText).not.toHaveBeenCalledWith('blocked')

    // scroll starts at right edge, lane 0 → y = 12
    expect(ctx.fillText.mock.calls[0]).toEqual(['scroll', 800, 12])
    // top comment is centered horizontally at lane 0
    expect(ctx.fillText.mock.calls[1]).toEqual(['top', 385, 12])
    // bottom comment is anchored near the bottom
    expect(ctx.fillText.mock.calls[2]).toEqual(['bottom', 370, 392])
    expect(ctx.strokeText).toHaveBeenCalledTimes(3)

    // fill styles are set just before each fillText
    expect(ctx.strokeText.mock.calls[0]).toEqual(['scroll', 800, 12])
    expect(ctx.fillStyle).toBe('#0000ff')

    // Cache hit on a later frame skips measureText but still draws.
    renderer.draw(1)
    expect(ctx.measureText).toHaveBeenCalledTimes(3)
    expect(ctx.fillText).toHaveBeenCalledTimes(6)
    expect(ctx.fillText.mock.calls[3]).toEqual(['scroll', 692.5, 12])
  })

  it('uses fallback widths, supports fixed bottom modes and expires old comments', () => {
    const { canvas, ctx } = makeCanvas(400, 200, makeCtx(() => 0))
    const comments: DanmakuComment[] = [
      { time: 0, mode: 0, color: 0x123456, text: 'abcdef' },
      { time: 0, mode: 6, color: 0xffffff, text: 'bot' },
      { time: 0, mode: 1, color: 0xffffff, text: 'old' },
    ]
    const renderer = new DanmakuRenderer(canvas, comments, { fontSize: 10, speed: 2 })
    renderer.draw(8.1)
    // mode 6 is fixed (duration 4) → expired; mode 0/1 duration 8/2 = 4 → expired too
    expect(ctx.fillText).not.toHaveBeenCalled()

    renderer.draw(0)
    // fallback width uses text.length * fontSize: 6*10=60, 3*10=30
    expect(ctx.fillText.mock.calls[0]).toEqual(['abcdef', 400, 12])
    // mode 6 treated like bottom, width fallback 3*10=30 → x = (400-30)/2
    expect(ctx.fillText.mock.calls[1][0]).toBe('bot')
    expect(ctx.fillText.mock.calls[1][1]).toBe(185)

    ctx.fillText.mockClear()
    const expired = new DanmakuRenderer(canvas, [{ time: 0, mode: 1, color: 0, text: 'x' }])
    const freshCtx = (expired as any).ctx as FakeCtx
    expired.draw(9)
    expect(freshCtx.fillText).not.toHaveBeenCalled()
  })

  it('handles missing canvas/context safely and attaches later', () => {
    const renderer = new DanmakuRenderer(null, sampleComments)
    expect(() => {
      renderer.resize()
      renderer.draw(0)
      renderer.clear()
      renderer.attach(null)
      renderer.setComments(null as any)
      renderer.setSettings({ enabled: false })
    }).not.toThrow()

    const { canvas, ctx } = makeCanvas(640, 360)
    renderer.attach(canvas)
    expect(canvas.width).toBe(640)
    expect(canvas.height).toBe(360)

    renderer.setComments([{ time: 0, mode: 4, color: 0xff0000, text: 'hi' }])
    renderer.setSettings({ enabled: true, opacity: 2, fontSize: 24 })
    renderer.setTime(0)
    renderer.draw(0)
    expect(ctx.fillText).toHaveBeenCalledWith('hi', 310, 12)
    expect(ctx.globalAlpha).toBe(1)

    // Disabled settings clear the canvas on draw and on setSettings.
    ctx.clearRect.mockClear()
    renderer.setSettings({ enabled: false })
    expect(ctx.clearRect).toHaveBeenCalledTimes(1)
    ctx.clearRect.mockClear()
    renderer.draw(0)
    expect(ctx.clearRect).toHaveBeenCalledWith(0, 0, 640, 360)
    expect(ctx.fillText).toHaveBeenCalledTimes(1)

    // detaching drops the ctx
    renderer.attach(null)
    renderer.setSettings({ enabled: true })
    renderer.draw(0)
    expect(ctx.fillText).toHaveBeenCalledTimes(1)
  })

  it('resizes using parent dimensions and defaults', () => {
    const parent = document.createElement('div')
    const { canvas } = makeCanvas(0, 0)
    Object.defineProperty(parent, 'clientWidth', { configurable: true, value: 500 })
    Object.defineProperty(parent, 'clientHeight', { configurable: true, value: 280 })
    parent.appendChild(canvas)
    document.body.appendChild(parent)

    const renderer = new DanmakuRenderer(canvas)
    renderer.resize()
    expect(canvas.width).toBe(500)
    expect(canvas.height).toBe(280)

    // same size is a no-op assignment path
    renderer.resize()
    expect(canvas.width).toBe(500)

    parent.removeChild(canvas)
    renderer.resize()
    expect(canvas.width).toBe(1280)
    expect(canvas.height).toBe(720)
    parent.remove()
  })

  it('sets time defensively and runs/stops animation frames', () => {
    const { canvas, ctx } = makeCanvas()
    const frames: Array<FrameRequestCallback> = []
    const raf = vi.fn((cb: FrameRequestCallback) => {
      frames.push(cb)
      return frames.length
    })
    const caf = vi.fn()
    vi.stubGlobal('requestAnimationFrame', raf)
    vi.stubGlobal('cancelAnimationFrame', caf)

    const renderer = new DanmakuRenderer(canvas, [{ time: 0, mode: 1, color: 0xffffff, text: 'tick' }])
    renderer.setTime(Number.NaN)
    renderer.draw(0)
    ctx.fillText.mockClear()
    renderer.setTime(2)
    renderer.start()
    expect(raf).toHaveBeenCalledTimes(1)
    renderer.start() // already running → no duplicate frame request
    expect(raf).toHaveBeenCalledTimes(1)

    frames[0](16)
    expect(ctx.fillText).toHaveBeenCalledWith('tick', expect.any(Number), 12)
    expect(raf).toHaveBeenCalledTimes(2)

    renderer.stop()
    expect(caf).toHaveBeenCalledWith(2)
    renderer.stop()
    expect(caf).toHaveBeenCalledTimes(1)

    // a stale frame callback after stop does nothing
    ctx.fillText.mockClear()
    frames[1](32)
    expect(ctx.fillText).not.toHaveBeenCalled()
  })

  it('draws once on start when requestAnimationFrame is unavailable', () => {
    const { canvas, ctx } = makeCanvas()
    vi.stubGlobal('requestAnimationFrame', undefined)
    vi.stubGlobal('cancelAnimationFrame', undefined)
    const renderer = new DanmakuRenderer(canvas, [{ time: 0, mode: 1, color: 0xffffff, text: 'once' }])
    renderer.start()
    expect(ctx.fillText).toHaveBeenCalledTimes(1)
    expect(() => renderer.stop()).not.toThrow()
  })
})
