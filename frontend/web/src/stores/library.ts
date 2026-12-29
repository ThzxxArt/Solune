import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api } from '@/lib/api'
import { applyThemeTokens, loadUiPlugins, pluginUi } from '@/lib/plugins'
import type { KindInfo, Library, ThemeInfo } from '@/lib/types'

export const useLibraryStore = defineStore('library', () => {
  const libraries = ref<Library[]>([])
  const kinds = ref<KindInfo[]>([])
  const loaded = ref(false)
  const themes = ref<ThemeInfo[]>([])
  let loadingPromise: Promise<void> | null = null
  let loadEpoch = 0

  async function load(force = false) {
    if (loaded.value && !force) return
    if (loadingPromise) return loadingPromise
    const epoch = loadEpoch
    let promise: Promise<void>
    promise = (async () => {
      const data = await api('/libraries')
      if (epoch !== loadEpoch) return
      libraries.value = data.items
      kinds.value = data.kinds
      loaded.value = true
    })().finally(() => {
      if (loadingPromise === promise) loadingPromise = null
    })
    loadingPromise = promise
    return promise
  }

  async function loadPlugins() {
    await loadUiPlugins()
    themes.value = pluginUi.manifest.themes || []
    applyThemeTokens()
  }

  /** Fetch fresh libraries and swap them in atomically; failures keep the previous navigation data. */
  async function reload() {
    const epoch = ++loadEpoch
    const data = await api('/libraries')
    if (epoch !== loadEpoch) return
    libraries.value = data.items
    kinds.value = data.kinds
    loaded.value = true
  }

  function reset() {
    loadEpoch += 1
    loadingPromise = null
    loaded.value = false
    libraries.value = []
    kinds.value = []
    themes.value = []
  }

  const byKind = computed<Record<string, Library>>(() => {
    const map: Record<string, Library> = {}
    for (const lib of libraries.value) map[lib.kind] = lib
    return map
  })

  /** Navigation entries ordered by the kind registry (the plugin-defined order). */
  const navItems = computed(() => {
    const order = kinds.value.length ? kinds.value : libraries.value.map((lib) => lib.kindInfo).filter(Boolean)
    const items: { kind: KindInfo; library: Library | undefined }[] = []
    const seen = new Set<string>()
    for (const kind of order as KindInfo[]) {
      const library = byKind.value[kind.libraryKind] || byKind.value[kind.kind]
      if (seen.has(kind.kind)) continue
      seen.add(kind.kind)
      items.push({ kind, library })
    }
    return items
  })

  function kindInfoFor(kind?: string | null): KindInfo | null {
    if (!kind) return null
    const top = kind.replace(/\.(episode|season|track|image)$/, '')
    return kinds.value.find((k) => k.kind === top || k.libraryKind === top) || null
  }

  function libraryForKind(kind?: string | null): Library | undefined {
    if (!kind) return undefined
    const top = kind.replace(/\.(episode|season|track|image)$/, '')
    return byKind.value[top]
  }

  return {
    libraries,
    kinds,
    loaded,
    themes,
    byKind,
    navItems,
    load,
    reload,
    loadPlugins,
    reset,
    kindInfoFor,
    libraryForKind,
  }
})

export type LibraryStore = ReturnType<typeof useLibraryStore>
