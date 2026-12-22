/** Client capability detection for explainable playback decisions. */

export interface ClientCapabilities {
  containers: string[]
  videoCodecs: string[]
  audioCodecs: string[]
  hls: boolean
  maxWidth: number
  maxHeight: number
  bandwidthKbps?: number
}

let cached: ClientCapabilities | null = null

export function detectCapabilities(): ClientCapabilities {
  if (cached) return cached
  const video = document.createElement('video')
  const audio = document.createElement('audio')
  const canVideo = (type: string) => video.canPlayType(type) !== ''
  const canAudio = (type: string) => audio.canPlayType(type) !== ''

  const videoCodecs: string[] = []
  if (canVideo('video/mp4; codecs="avc1.42E01E"') || canVideo('video/mp4; codecs="avc1.4D401E"')) videoCodecs.push('h264')
  if (canVideo('video/webm; codecs="vp9"') || canVideo('video/webm; codecs="vp09.00.10.08"')) videoCodecs.push('vp9')
  if (canVideo('video/mp4; codecs="av01.0.05M.08"')) videoCodecs.push('av1')
  if (video.canPlayType('video/mp4; codecs="hvc1.1.6.L93.B0"') === 'probably') videoCodecs.push('hevc')
  if (!videoCodecs.includes('h264')) videoCodecs.unshift('h264')

  const audioCodecs: string[] = []
  if (canAudio('audio/mp4; codecs="mp4a.40.2"') || canAudio('audio/aac')) audioCodecs.push('aac')
  if (canAudio('audio/mpeg')) audioCodecs.push('mp3')
  if (canAudio('audio/webm; codecs="opus"') || canAudio('audio/ogg; codecs="opus"')) audioCodecs.push('opus')
  if (canAudio('audio/webm; codecs="vorbis"') || canAudio('audio/ogg; codecs="vorbis"')) audioCodecs.push('vorbis')
  if (canAudio('audio/flac') || canAudio('audio/x-flac')) audioCodecs.push('flac')
  if (canAudio('audio/wav')) audioCodecs.push('wav')

  const connection = (navigator as any).connection
  const bandwidthKbps = connection?.downlink ? Math.round(connection.downlink * 1000) : undefined

  cached = {
    containers: ['mp4', 'webm'],
    videoCodecs,
    audioCodecs: audioCodecs.length ? audioCodecs : ['aac', 'mp3'],
    hls: true,
    maxWidth: 3840,
    maxHeight: screen.height >= 1800 ? 2160 : 1080,
    bandwidthKbps,
  }
  return cached
}

export const AUDIO_CAPABILITIES: ClientCapabilities = {
  containers: ['mp4', 'webm', 'mp3', 'flac', 'ogg', 'wav', 'm4a', 'aac'],
  videoCodecs: ['h264'],
  audioCodecs: ['aac', 'mp3', 'opus', 'vorbis', 'flac', 'wav'],
  hls: true,
  maxWidth: 1920,
  maxHeight: 1080,
}
