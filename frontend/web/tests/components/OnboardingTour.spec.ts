import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import OnboardingTour from '@/components/OnboardingTour.vue'
import { useAuthStore } from '@/stores/auth'
import type { User } from '@/lib/types'
import { freshPinia } from '../helpers'

const user: User = {
  id: 'u1',
  username: 'papa',
  displayName: '爸爸',
  role: 'admin',
  preferences: {},
}

let pinia: ReturnType<typeof freshPinia>

beforeEach(() => {
  pinia = freshPinia()
  document.body.innerHTML = ''
})

afterEach(() => {
  document.body.innerHTML = ''
  vi.restoreAllMocks()
})

function mountTour() {
  const auth = useAuthStore(pinia)
  auth.user = { ...user, preferences: { ...(user.preferences || {}) } }
  const updateSpy = vi.spyOn(auth, 'updateProfile').mockImplementation(async (payload: any) => {
    auth.user = { ...auth.user!, preferences: { ...(auth.user?.preferences || {}), ...(payload.preferences || {}) } }
    return auth.user
  })
  const wrapper = mount(OnboardingTour, {
    global: { plugins: [pinia], stubs: { teleport: true } },
    attachTo: document.body,
  })
  return { auth, wrapper, updateSpy }
}

function card(): HTMLElement | null {
  return document.body.querySelector('[data-testid="onboarding-tour"]')
}

describe('OnboardingTour', () => {
  it('shows the guided steps, navigates forward/back and highlights targets', async () => {
    const target = document.createElement('button')
    target.dataset.tour = 'search'
    target.textContent = 'Search'
    Object.defineProperty(target, 'getBoundingClientRect', {
      configurable: true,
      value: () => ({ width: 120, height: 40, top: 10, left: 10, right: 130, bottom: 50, x: 10, y: 10, toJSON: () => ({}) }),
    })
    document.body.appendChild(target)
    const { wrapper } = mountTour()
    await flushPromises()
    await new Promise((resolve) => setTimeout(resolve, 160))
    expect(card()).not.toBeNull()
    expect(card()?.textContent).toContain('欢迎来到拾光')
    expect(card()?.textContent).toContain('1 / 4')
    expect(target.classList.contains('solune-tour-target')).toBe(true)

    await wrapper.find('.tour__nav .btn-primary').trigger('click')
    await nextTick()
    expect(card()?.textContent).toContain('七种媒体，一个家')
    expect(card()?.textContent).toContain('2 / 4')

    await wrapper.find('.tour__nav .btn-ghost').trigger('click')
    await nextTick()
    expect(card()?.textContent).toContain('欢迎来到拾光')

    // Jump to the last step and finish the tour.
    for (let i = 0; i < 3; i += 1) await wrapper.find('.tour__nav .btn-primary').trigger('click')
    expect(card()?.textContent).toContain('完成引导')
    await wrapper.find('.tour__nav .btn-primary').trigger('click')
    await flushPromises()
    expect(card()).toBeNull()
    expect(document.body.querySelector('.solune-tour-target')).toBeNull()
    wrapper.unmount()
  })

  it('dismisses via skip button, Escape key and persists onboardingDone', async () => {
    const { wrapper, auth, updateSpy } = mountTour()
    await flushPromises()
    await wrapper.find('.tour__skip').trigger('click')
    await flushPromises()
    expect(card()).toBeNull()
    expect(updateSpy).toHaveBeenLastCalledWith({ preferences: { onboardingDone: true } })

    // Reopen via Settings event (after the server preference is reset), then dismiss with Escape.
    auth.user = { ...auth.user!, preferences: { onboardingDone: false } }
    window.dispatchEvent(new Event('solune:onboarding'))
    await flushPromises()
    expect(card()).not.toBeNull()
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await flushPromises()
    expect(card()).toBeNull()

    // Reopen, then make the server update fail: still dismissed locally.
    auth.user = { ...auth.user!, preferences: { onboardingDone: false } }
    window.dispatchEvent(new Event('solune:onboarding'))
    await flushPromises()
    updateSpy.mockRejectedValueOnce(new Error('offline'))
    await wrapper.find('.tour__skip').trigger('click')
    await flushPromises()
    expect(card()).toBeNull()
    wrapper.unmount()
  })

  it('restarts when the account preference flips back to incomplete and hides when completed', async () => {
    const { wrapper, auth } = mountTour()
    auth.user = { ...auth.user!, preferences: { onboardingDone: true } }
    await nextTick()
    expect(card()).toBeNull()
    auth.user = { ...auth.user!, preferences: { onboardingDone: false } }
    await flushPromises()
    expect(card()).not.toBeNull()
    window.dispatchEvent(new Event('solune:onboarding'))
    await flushPromises()
    expect(card()?.textContent).toContain('1 / 4')
    await wrapper.find('.tour__nav .btn-primary').trigger('click')
    await flushPromises()
    expect(card()?.textContent).toContain('2 / 4')
    wrapper.unmount()
  })
})
