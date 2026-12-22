import { describe, expect, it, vi } from 'vitest'

const constructed: any[] = []
class FakeJassub {
  opts: any
  ready: Promise<void>
  destroy = vi.fn(async () => undefined)

  constructor(opts: any) {
    this.opts = opts
    constructed.push(opts)
    this.ready = Promise.resolve()
  }
}

vi.mock('jassub', () => ({ default: FakeJassub }))

import { canUseAss, createAssRenderer } from '@/lib/ass'

describe('ass.ts (JASSUB integration)', () => {
  it('detects browser support for Worker and OffscreenCanvas', () => {
    expect(canUseAss({ Worker: function () {}, OffscreenCanvas: function () {} })).toBe(true)
    expect(canUseAss({ Worker: function () {} })).toBe(false)
    expect(canUseAss({ OffscreenCanvas: function () {} })).toBe(false)
    expect(canUseAss({})).toBe(false)
  })

  it('creates a JASSUB renderer with bundled worker/wasm urls and destroys it', async () => {
    constructed.length = 0
    const video = {} as HTMLVideoElement
    const handle = await createAssRenderer(video, { subUrl: '/api/v1/media/subtitles/s1?format=ass' })
    expect(constructed).toHaveLength(1)
    const opts = constructed[0]
    expect(opts.video).toBe(video)
    expect(opts.subUrl).toBe('/api/v1/media/subtitles/s1?format=ass')
    expect(opts.workerUrl).toBeTruthy()
    expect(opts.wasmUrl).toBeTruthy()
    expect(opts.wasmWorkerUrl).toBeTruthy()
    expect(opts.modernWasmUrl).toBeTruthy()
    expect(opts.modernWasmWorkerUrl).toBeTruthy()
    await handle.destroy()
    expect(handle.renderer.destroy).toHaveBeenCalledTimes(1)
  })

  it('supports injected renderer classes, content and tolerant destroy', async () => {
    const instances: any[] = []
    class Custom {
      opts: any
      ready = Promise.resolve()
      destroy() {
        instances.push(this)
        throw new Error('already gone')
      }
      constructor(opts: any) {
        this.opts = opts
      }
    }
    const handle = await createAssRenderer({} as HTMLVideoElement, {
      subContent: '[Script Info]',
      timeOffset: 2.5,
      rendererClass: Custom,
    })
    expect(handle.renderer.opts.subContent).toBe('[Script Info]')
    expect(handle.renderer.opts.timeOffset).toBe(2.5)
    await expect(handle.destroy()).resolves.toBeUndefined()
    expect(instances).toHaveLength(1)
  })
})
