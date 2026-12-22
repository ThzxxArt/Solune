import { afterEach, describe, expect, it, vi } from 'vitest'

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.resetModules()
})

describe('detectCapabilities', () => {
  it('returns defaults when canPlayType is empty and caches result', async () => {
    vi.resetModules()
    const mod = await import('@/lib/capabilities')
    const caps = mod.detectCapabilities()
    expect(caps.containers).toEqual(['mp4', 'webm'])
    expect(caps.videoCodecs).toEqual(['h264'])
    expect(caps.audioCodecs).toEqual(['aac', 'mp3'])
    expect(caps.hls).toBe(true)
    expect(caps.maxWidth).toBe(3840)
    expect(caps.bandwidthKbps).toBeUndefined()
    expect(mod.detectCapabilities()).toBe(caps)
  })

  it('detects codecs, bandwidth and large screens', async () => {
    vi.resetModules()
    vi.spyOn(HTMLMediaElement.prototype, 'canPlayType').mockImplementation((type: string) => {
      if (type.includes('vp9') || type.includes('vp09')) return 'probably'
      if (type.includes('av01')) return 'maybe'
      if (type.includes('hvc1')) return 'probably'
      if (type.includes('mp4a') || type.startsWith('audio/aac')) return 'probably'
      if (type === 'audio/mpeg' || type === 'audio/mp3') return 'probably'
      if (type.includes('opus')) return 'probably'
      if (type.includes('vorbis')) return 'probably'
      if (type.includes('flac')) return 'probably'
      if (type === 'audio/wav') return 'maybe'
      if (type.includes('avc1')) return ''
      return ''
    })
    const originalHeight = window.screen.height
    Object.defineProperty(window.screen, 'height', { configurable: true, value: 2160 })
    Object.defineProperty(navigator, 'connection', { configurable: true, value: { downlink: 12.345 } })

    const mod = await import('@/lib/capabilities')
    const caps = mod.detectCapabilities()
    expect(caps.videoCodecs).toEqual(['h264', 'vp9', 'av1', 'hevc'])
    expect(caps.audioCodecs).toEqual(['aac', 'mp3', 'opus', 'vorbis', 'flac', 'wav'])
    expect(caps.maxHeight).toBe(2160)
    expect(caps.bandwidthKbps).toBe(12345)

    Object.defineProperty(window.screen, 'height', { configurable: true, value: originalHeight })
    // cleanup connection property
    delete (navigator as any).connection
  })

  it('detects h264 and alternate codec queries', async () => {
    vi.resetModules()
    vi.spyOn(HTMLMediaElement.prototype, 'canPlayType').mockImplementation((type: string) => {
      if (type.includes('avc1.42E01E')) return 'probably'
      if (type.includes('avc1.4D401E')) return ''
      if (type.includes('vp9')) return ''
      if (type.includes('vp09')) return 'probably'
      if (type.includes('av01')) return 'probably'
      if (type.includes('hvc1')) return 'maybe'
      if (type.includes('mp4a')) return 'probably'
      if (type.startsWith('audio/aac')) return ''
      if (type === 'audio/mpeg') return 'probably'
      if (type.includes('opus')) return ''
      if (type.includes('vorbis')) return 'probably'
      if (type === 'audio/flac') return 'probably'
      if (type === 'audio/x-flac') return ''
      if (type === 'audio/wav') return ''
      return ''
    })
    const originalHeight = window.screen.height
    Object.defineProperty(window.screen, 'height', { configurable: true, value: 1080 })
    Object.defineProperty(navigator, 'connection', { configurable: true, value: { downlink: 0 } })

    const mod = await import('@/lib/capabilities')
    const caps = mod.detectCapabilities()
    expect(caps.videoCodecs).toEqual(['h264', 'vp9', 'av1'])
    expect(caps.audioCodecs).toEqual(['aac', 'mp3', 'vorbis', 'flac'])
    expect(caps.maxHeight).toBe(1080)
    expect(caps.bandwidthKbps).toBeUndefined()
    expect(mod.AUDIO_CAPABILITIES.containers).toContain('flac')
    Object.defineProperty(window.screen, 'height', { configurable: true, value: originalHeight })
    delete (navigator as any).connection
  })
})
