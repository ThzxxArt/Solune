/** Dynamic loader for UI plugins: remote ES modules registering components into named slots. */
import { markRaw, reactive, type Component } from 'vue'
import * as Vue from 'vue'
import { api } from './api'
import { withBase } from './runtime'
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

export async function loadUiPlugins(force = false): Promise<void> {
  if (pluginUi.loaded && !force) return
  if (loading) return loading
  loading = (async () => {
    try {
      const manifest = await api<PluginUiManifest>('/plugins/ui')
      pluginUi.manifest = manifest
      window.Solune = { vue: Vue, version: '0.1.0' }
      // Reset slot registry on (re)load.
      for (const key of Object.keys(pluginUi.slots)) delete pluginUi.slots[key]
      for (const plugin of manifest.plugins) {
        for (const href of plugin.styles || []) {
          if (document.querySelector(`link[data-solune-plugin="${plugin.id}"]`)) continue
          const link = document.createElement('link')
          link.rel = 'stylesheet'
          link.href = withBase(href)
          link.dataset.solunePlugin = plugin.id
          document.head.appendChild(link)
        }
        try {
          const mod: any = await import(/* @vite-ignore */ withBase(plugin.entry))
          const activate = mod?.default?.activate
          if (typeof activate !== 'function') continue
          activate({
            pluginId: plugin.id,
            registerSlot(slot: string, entry: { id?: string; order?: number; component: Component }) {
              if (!entry?.component) return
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
          console.warn(`[solune] UI plugin ${plugin.id} failed to load`, error)
        }
      }
      pluginUi.loaded = true
    } catch (error) {
      console.warn('[solune] failed to load UI plugins', error)
    } finally {
      loading = null
    }
  })()
  return loading
}

/** Apply the token bundle of the first enabled theme plugin to the document root. */
export function applyThemeTokens(): void {
  const theme = pluginUi.manifest.themes?.[0]
  if (!theme?.tokens) return
  for (const [key, value] of Object.entries(theme.tokens)) {
    if (key.startsWith('--')) document.documentElement.style.setProperty(key, value)
  }
}
