/**
 * JASSUB (libass compiled to WASM) integration for ASS/SSA effect subtitles.
 * Worker/WASM assets are bundled by Vite via `?url` imports so sub-path deployments work.
 */
import workerUrl from 'jassub/dist/worker/worker.js?url'
import wasmUrl from 'jassub/dist/wasm/jassub-worker.wasm?url'
import wasmWorkerUrl from 'jassub/dist/wasm/jassub-worker.js?url'
import modernWasmUrl from 'jassub/dist/wasm/jassub-worker-modern.wasm?url'
import modernWasmWorkerUrl from 'jassub/dist/wasm/jassub-worker-modern.js?url'

export interface AssRendererHandle {
  renderer: any
  destroy: () => Promise<void>
}

interface AssEnvironment {
  Worker?: unknown
  OffscreenCanvas?: unknown
}

/** Whether the browser has the Worker + OffscreenCanvas APIs required by JASSUB. */
export function canUseAss(env?: AssEnvironment): boolean {
  const scope: AssEnvironment =
    env || (typeof globalThis !== 'undefined' ? (globalThis as unknown as AssEnvironment) : {})
  return typeof scope.Worker !== 'undefined' && typeof scope.OffscreenCanvas !== 'undefined'
}

export interface CreateAssOptions {
  subUrl?: string
  subContent?: string
  timeOffset?: number
  /** Test seam / advanced override for injecting a custom JASSUB constructor. */
  rendererClass?: any
}

export async function createAssRenderer(
  video: HTMLVideoElement,
  options: CreateAssOptions,
): Promise<AssRendererHandle> {
  const JASSUB =
    options.rendererClass || (await import('jassub')).default
  const instance = new JASSUB({
    video,
    subUrl: options.subUrl,
    subContent: options.subContent,
    timeOffset: options.timeOffset ?? 0,
    workerUrl,
    wasmUrl,
    wasmWorkerUrl,
    modernWasmUrl,
    modernWasmWorkerUrl,
    queryFonts: 'local',
  })
  await instance.ready
  return {
    renderer: instance,
    destroy: async () => {
      try {
        await instance.destroy()
      } catch {
        /* already destroyed */
      }
    },
  }
}
