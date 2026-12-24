/** Dynamic loader for UI plugins: remote ES modules registering components into named slots. */
import { markRaw, reactive, type Component } from 'vue'
import * as Vue from 'vue'
import { api } from './api'
import { APP_VERSION, withBase } from './runtime'
import type { PluginUiManifest } from './types'

export interface SlotEntry {
  id: string
  order: number
  component: Component
  pluginId: string
}

export interface PluginUiState {
  manifest: PluginUiManifest
  slots: Record<string, SlotEntry[]>
  loaded: boolean
}

export const pluginUi: PluginUiState = reactive({
  manifest: { plugins: [], themes: [] },
  slots: {},
  loaded: false,
})

declare global {
  interface Window {
    Solune?: { vue: typeof Vue; version: string }
  }
}

let loading: Promise<void> | null = null
let loadEpoch = 0
const appliedThemeTokens = new Set<string>()

function removePluginStyles(): void {
  document.head
    .querySelectorAll('link[data-solune-plugin], style[data-solune-plugin-style]')
    .forEach((node) => node.remove())
}

function clearThemeTokens(): void {
  for (const key of appliedThemeTokens) {
    document.documentElement.style.removeProperty(key)
  }
  appliedThemeTokens.clear()
}

/** Remove all plugin UI artifacts (used on logout/account switch). */
export function resetPluginUi(): void {
  loadEpoch += 1
  loading = null
  for (const key of Object.keys(pluginUi.slots)) delete pluginUi.slots[key]
  pluginUi.slots = {}
  pluginUi.manifest = { plugins: [], themes: [] }
  pluginUi.loaded = false
  removePluginStyles()
  clearThemeTokens()
  if (typeof window !== 'undefined' && window.Solune) delete window.Solune
}

function importUrl(entry: string, force: boolean, version: string): string {
  const resolved = withBase(entry)
  if (!force || !/^(?:https?:)?\//.test(resolved)) return resolved
  return `${resolved}${resolved.includes('?') ? '&' : '?'}v=${encodeURIComponent(version || 'reload')}`
}

export async function loadUiPlugins(force = false): Promise<void> {
  if (pluginUi.loaded && !force) return
  if (loading) return loading
  const epoch = loadEpoch
  let request: Promise<void> | null = null
  request = (async () => {
    try {
      const manifest = await api<PluginUiManifest>('/plugins/ui')
      if (epoch !== loadEpoch) return
      if (force) {
        removePluginStyles()
        clearThemeTokens()
      }
      pluginUi.manifest = manifest
      window.Solune = { vue: Vue, version: APP_VERSION }
      // Reset slot registry on (re)load.
      for (const key of Object.keys(pluginUi.slots)) delete pluginUi.slots[key]
      for (const plugin of manifest.plugins) {
        if (epoch !== loadEpoch) return
        for (const href of plugin.styles || []) {
          const resolved = withBase(href)
          const exists = Array.from(document.head.querySelectorAll('link[data-solune-plugin]')).some(
            (node) =>
              node.getAttribute('data-solune-plugin') === plugin.id &&
              (node.getAttribute('href') === href || node.getAttribute('href') === resolved),
          )
          if (exists) continue
          const link = document.createElement('link')
          link.rel = 'stylesheet'
          link.href = resolved
          link.dataset.solunePlugin = plugin.id
          document.head.appendChild(link)
        }
        const stylesBefore = new Set(Array.from(document.head.querySelectorAll('style')))
        try {
          const mod: any = await import(
            /* @vite-ignore */ importUrl(plugin.entry, force, String(plugin.version || ''))
          )
          if (epoch !== loadEpoch) return
          const activate = mod?.default?.activate
          if (typeof activate !== 'function') continue
          activate({
            pluginId: plugin.id,
            registerSlot(slot: string, entry: { id?: string; order?: number; component: Component }) {
              if (epoch !== loadEpoch || !entry?.component) return
              const list = pluginUi.slots[slot] || (pluginUi.slots[slot] = [])
              const id = `${plugin.id}:${entry.id || list.length}`
              const filtered = list.filter((item) => item.id !== id)
              filtered.push({
                id,
                order: entry.order ?? 50,
                component: markRaw(entry.component),
                pluginId: plugin.id,
              })
              filtered.sort((a, b) => a.order - b.order)
              pluginUi.slots[slot] = filtered
            },
          })
        } catch (error) {
          if (epoch === loadEpoch) console.warn(`[solune] UI plugin ${plugin.id} failed to load`, error)
        } finally {
          for (const node of Array.from(document.head.querySelectorAll('style'))) {
            if (!stylesBefore.has(node)) {
              ;(node as HTMLStyleElement).dataset.solunePluginStyle = plugin.id
            }
          }
        }
      }
      if (epoch !== loadEpoch) return
      pluginUi.loaded = true
    } catch (error) {
      if (epoch === loadEpoch) console.warn('[solune] failed to load UI plugins', error)
    } finally {
      if (loading === request) loading = null
    }
  })()
  loading = request
  return request as Promise<void>
}

/** Apply the token bundle of the first enabled theme plugin to the document root. */
export function applyThemeTokens(): void {
  clearThemeTokens()
  // The bundled light theme owns its palette; don't let dark plugin inline tokens override it.
  if (typeof document !== 'undefined' && document.documentElement.dataset.theme === 'light') return
  const theme = pluginUi.manifest.themes?.[0]
  if (!theme?.tokens) return
  for (const [key, value] of Object.entries(theme.tokens)) {
    if (key.startsWith('--')) {
      document.documentElement.style.setProperty(key, value)
      appliedThemeTokens.add(key)
    }
  }
}
