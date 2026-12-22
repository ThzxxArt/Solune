import { defineStore } from 'pinia'
import { ref } from 'vue'

export type ToastTone = 'info' | 'success' | 'error'

export interface Toast {
  id: number
  message: string
  tone: ToastTone
}

export const useUiStore = defineStore('ui', () => {
  const toasts = ref<Toast[]>([])
  const paletteOpen = ref(false)
  let seq = 0

  function toast(message: string, tone: ToastTone = 'info', duration = 3000) {
    const id = ++seq
    toasts.value.push({ id, message, tone })
    window.setTimeout(() => dismiss(id), duration)
  }

  function dismiss(id: number) {
    toasts.value = toasts.value.filter((item) => item.id !== id)
  }

  function openPalette() {
    paletteOpen.value = true
  }

  function closePalette() {
    paletteOpen.value = false
  }

  return { toasts, paletteOpen, toast, dismiss, openPalette, closePalette }
})
