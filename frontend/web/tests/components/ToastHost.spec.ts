import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import ToastHost from '@/components/ToastHost.vue'
import { useUiStore } from '@/stores/ui'
import { freshPinia } from '../helpers'

let pinia: ReturnType<typeof freshPinia>

beforeEach(() => {
  pinia = freshPinia()
  vi.useFakeTimers()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('ToastHost', () => {
  it('renders toasts for each tone and dismisses on click', async () => {
    const wrapper = mount(ToastHost, {
      global: { plugins: [pinia], stubs: { teleport: true } },
    })
    const ui = useUiStore(pinia)
    expect(wrapper.find('.toast').exists()).toBe(false)

    ui.toast('info message')
    ui.toast('success message', 'success')
    ui.toast('error message', 'error')
    await nextTick()

    const toasts = wrapper.findAll('.toast')
    expect(toasts).toHaveLength(3)
    expect(wrapper.find('.toast--info').text()).toContain('info message')
    expect(wrapper.find('.toast--success').text()).toContain('success message')
    expect(wrapper.find('.toast--error').text()).toContain('error message')
    expect(wrapper.find('.toast-host').attributes('aria-live')).toBe('polite')

    await toasts[1].trigger('click')
    expect(wrapper.findAll('.toast')).toHaveLength(2)
    expect(wrapper.find('.toast--success').exists()).toBe(false)

    vi.advanceTimersByTime(3000)
    await nextTick()
    expect(wrapper.findAll('.toast')).toHaveLength(0)
  })

  it('renders an action button that runs without dismissing via the toast click handler', async () => {
    const wrapper = mount(ToastHost, {
      global: { plugins: [pinia], stubs: { teleport: true } },
    })
    const ui = useUiStore(pinia)
    const onAction = vi.fn()
    ui.toast('new version', 'info', 12000, { label: 'Reload now', onAction })
    await nextTick()
    const button = wrapper.find('.toast__action')
    expect(button.exists()).toBe(true)
    expect(button.text()).toBe('Reload now')
    await button.trigger('click')
    expect(onAction).toHaveBeenCalledTimes(1)
    expect(ui.toasts).toHaveLength(0)
    expect(wrapper.find('.toast').exists()).toBe(false)

    // Clicking a normal toast still dismisses it directly.
    ui.toast('plain')
    await nextTick()
    await wrapper.find('.toast').trigger('click')
    expect(ui.toasts).toHaveLength(0)
  })
})
