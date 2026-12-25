/** Danmaku (弹幕) canvas renderer and preference helpers. */

export interface DanmakuComment {
  time: number
  mode: number
  color: number
  text: string
}

export interface DanmakuSettings {
  enabled: boolean
  opacity: number
  speed: number
  fontSize: number
  blockWords: string
}

const STORAGE_KEY = 'solune.danmaku'

export const DEFAULT_DANMAKU_SETTINGS: DanmakuSettings = {
  enabled: true,
  opacity: 0.85,
  speed: 1,
  fontSize: 24,
  blockWords: '',
}

function clamp(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return min
  return Math.min(max, Math.max(min, value))
}

export function loadDanmakuSettings(): DanmakuSettings {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return { ...DEFAULT_DANMAKU_SETTINGS }
    const data = JSON.parse(raw)
    if (!data || typeof data !== 'object') return { ...DEFAULT_DANMAKU_SETTINGS }
    return {
      enabled: data.enabled !== false,
      opacity: clamp(Number(data.opacity ?? 0.85), 0.2, 1),
      speed: clamp(Number(data.speed ?? 1), 0.5, 2),
      fontSize: clamp(Number(data.fontSize ?? 24), 14, 40),
      blockWords: typeof data.blockWords === 'string' ? data.blockWords : '',
    }
  } catch {
    return { ...DEFAULT_DANMAKU_SETTINGS }
  }
}

export function saveDanmakuSettings(settings: DanmakuSettings): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(settings))
  } catch {
    /* ignore storage errors */
  }
}

export function parseBlockWords(input: string): string[] {
  return Array.from(
    new Set(
      (input || '')
        .split(/[\n,，;；|]+/)
        .map((part) => part.trim().toLowerCase())
        .filter(Boolean),
    ),
  )
}

export function filterDanmaku(comments: DanmakuComment[], blockWords: string[]): DanmakuComment[] {
  if (!blockWords.length) return comments
  return comments.filter((comment) => {
    const text = (comment.text || '').toLowerCase()
    return !blockWords.some((word) => word && text.includes(word))
  })
}

export function danmakuColor(value: number | string | null | undefined): string {
  let numeric = 0xffffff
  if (typeof value === 'string') {
    const raw = value.trim().replace(/^#/, '')
    const expanded = /^[0-9a-f]{3}$/i.test(raw) ? raw.split('').map((part) => part + part).join('') : raw
    const parsed = parseInt(expanded, 16)
    if (Number.isFinite(parsed)) numeric = parsed
  } else if (typeof value === 'number' && Number.isFinite(value)) {
    numeric = value
  }
  numeric = Math.max(0, Math.min(0xffffff, Math.floor(numeric)))
  const hex = numeric.toString(16).padStart(6, '0')
  return `#${hex}`
}

interface RenderedComment {
  comment: DanmakuComment
  lane: number
  width: number
  duration: number
}

/** Draws scrolling/top/bottom danmaku on a transparent canvas layered over the video. */
export class DanmakuRenderer {
  private canvas: HTMLCanvasElement | null = null
  private ctx: CanvasRenderingContext2D | null = null
  private comments: DanmakuComment[] = []
  private settings: DanmakuSettings = { ...DEFAULT_DANMAKU_SETTINGS }
  private active: RenderedComment[] = []
  private cache = new WeakMap<DanmakuComment, RenderedComment>()
  private raf: number | null = null
  private currentTime = 0
  private running = false

  constructor(canvas: HTMLCanvasElement | null, comments: DanmakuComment[] = [], settings?: Partial<DanmakuSettings>) {
    this.canvas = canvas
    this.ctx = canvas ? canvas.getContext('2d') : null
    this.comments = comments
    if (settings) this.settings = { ...this.settings, ...settings }
  }

  /** Attach a canvas created after async player setup. */
  attach(canvas: HTMLCanvasElement | null): void {
    this.canvas = canvas
    this.ctx = canvas ? canvas.getContext('2d') : null
    if (canvas) this.resize()
  }

  setComments(comments: DanmakuComment[]): void {
    this.comments = Array.isArray(comments) ? comments : []
    this.active = []
    this.cache = new WeakMap()
  }

  setSettings(settings: Partial<DanmakuSettings>): void {
    this.settings = { ...this.settings, ...settings }
    // Font size / speed changes affect cached widths & durations; recompute on next draw.
    this.cache = new WeakMap()
    this.active = []
    if (!this.settings.enabled) this.clear()
  }

  resize(): void {
    if (!this.canvas) return
    const width = this.canvas.clientWidth || this.canvas.parentElement?.clientWidth || 1280
    const height = this.canvas.clientHeight || this.canvas.parentElement?.clientHeight || 720
    if (this.canvas.width !== width) this.canvas.width = width
    if (this.canvas.height !== height) this.canvas.height = Math.max(1, height)
  }

  setTime(seconds: number): void {
    this.currentTime = Number.isFinite(seconds) ? seconds : 0
  }

  start(): void {
    if (this.running) return
    this.running = true
    this.resize()
    const tick = () => {
      if (!this.running) return
      this.draw(this.currentTime)
      if (typeof requestAnimationFrame === 'function') {
        this.raf = requestAnimationFrame(tick)
      }
    }
    if (typeof requestAnimationFrame === 'function') {
      this.raf = requestAnimationFrame(tick)
    } else {
      this.draw(this.currentTime)
    }
  }

  stop(): void {
    this.running = false
    if (this.raf !== null && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(this.raf)
    }
    this.raf = null
  }

  clear(): void {
    if (!this.ctx || !this.canvas) return
    this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height)
  }

  /** Draw one frame at ``time`` seconds; exported as a method so tests can call it directly. */
  draw(time: number): void {
    if (!this.ctx || !this.canvas) return
    this.currentTime = time
    if (!this.settings.enabled) {
      this.clear()
      return
    }
    const width = this.canvas.width
    const height = this.canvas.height
    this.ctx.clearRect(0, 0, width, height)
    this.ctx.globalAlpha = clamp(this.settings.opacity, 0.2, 1)
    this.ctx.font = `600 ${this.settings.fontSize}px "PingFang SC", "Noto Sans SC", sans-serif`
    this.ctx.textBaseline = 'top'
    this.ctx.lineWidth = Math.max(2, this.settings.fontSize * 0.12)
    this.ctx.strokeStyle = 'rgba(0,0,0,0.72)'
    const laneHeight = Math.round(this.settings.fontSize * 1.45)
    const scrollLanes = Math.max(1, Math.floor((height - laneHeight * 2) / laneHeight))
    const blockWords = parseBlockWords(this.settings.blockWords)
    const visible = filterDanmaku(this.comments, blockWords)
    const speedFactor = clamp(this.settings.speed, 0.5, 2)

    for (const comment of visible) {
      const mode = comment.mode || 1
      const duration = mode >= 4 ? 4 : 8 / speedFactor
      if (comment.time > time || time > comment.time + duration + 0.05) continue
      let rendered = this.cache.get(comment)
      if (!rendered) {
        const measured = this.ctx.measureText(comment.text).width || comment.text.length * this.settings.fontSize
        const laneIndex = Math.abs(Math.round(comment.time * 1000)) % scrollLanes
        rendered = {
          comment,
          lane: laneIndex,
          width: measured,
          duration,
        }
        this.cache.set(comment, rendered)
      }
      const elapsed = time - comment.time
      let x: number
      let y: number
      if (mode >= 4) {
        // Top (4) or bottom (5/6) fixed comments.
        x = Math.max(0, (width - rendered.width) / 2)
        y = mode === 4 ? 12 + rendered.lane * laneHeight : Math.max(laneHeight * 2, height - laneHeight * 2 - rendered.lane * laneHeight)
      } else {
        const distance = width + rendered.width
        x = width - (elapsed / duration) * distance
        y = 12 + rendered.lane * laneHeight
      }
      this.ctx.strokeText(comment.text, x, y)
      this.ctx.fillStyle = danmakuColor(comment.color)
      this.ctx.fillText(comment.text, x, y)
    }
    this.ctx.globalAlpha = 1
  }
}
