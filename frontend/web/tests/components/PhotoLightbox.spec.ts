import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import PhotoLightbox from '@/components/PhotoLightbox.vue'

function touch(type: string, x: number, y: number) {
  return { clientX: x, clientY: y }
}

describe('PhotoLightbox', () => {
  beforeEach(() => {
    document.body.style.overflow = ''
  })

  afterEach(() => {
    document.body.style.overflow = ''
  })

  function mountBox(images: any[], index = 0, attach = false) {
    return mount(PhotoLightbox, {
      props: { images, index },
      global: { stubs: { teleport: true } },
      attachTo: attach ? document.body : undefined,
    })
  }

  const images = [
    { src: 'https://img/1.jpg', title: '第一张', subtitle: '1920 × 1080' },
    { src: 'https://img/2.jpg' },
    { src: 'https://img/3.jpg', title: '第三张' },
  ]

  it('renders metadata, image, loader and locks body scroll', async () => {
    const wrapper = mountBox(images, 0)
    expect(document.body.style.overflow).toBe('hidden')
    expect(wrapper.find('.lightbox__meta strong').text()).toBe('第一张')
    expect(wrapper.find('.lightbox__meta small').text()).toContain('1 / 3')
    expect(wrapper.find('.lightbox__meta small').text()).toContain('1920 × 1080')
    expect(wrapper.find('.lightbox__frame img').attributes('src')).toBe('https://img/1.jpg')
    expect(wrapper.find('.lightbox__frame img').attributes('alt')).toBe('第一张')
    expect(wrapper.find('.lightbox__loader').exists()).toBe(true)
    expect(wrapper.findAll('.lightbox__nav')).toHaveLength(2)

    await wrapper.find('.lightbox__frame img').trigger('load')
    expect(wrapper.find('.lightbox__loader').exists()).toBe(false)

    wrapper.unmount()
    expect(document.body.style.overflow).toBe('')
  })

  it('emits update:index via nav buttons and keyboard, wrapping around', async () => {
    const wrapper = mountBox(images, 0)
    const navs = wrapper.findAll('.lightbox__nav')
    await navs[0].trigger('click')
    expect(wrapper.emitted('update:index')?.at(-1)).toEqual([2])
    await navs[1].trigger('click')
    expect(wrapper.emitted('update:index')?.at(-1)).toEqual([1])

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }))
    expect(wrapper.emitted('update:index')?.at(-1)).toEqual([1])
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft' }))
    expect(wrapper.emitted('update:index')?.at(-1)).toEqual([2])
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'a' }))
    expect(wrapper.emitted('update:index')).toHaveLength(4)

    const escape = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true })
    window.dispatchEvent(escape)
    expect(escape.defaultPrevented).toBe(true)
    expect(wrapper.emitted('close')).toBeTruthy()
  })

  it('focuses the close button on open and prevents default for handled keys', async () => {
    const trigger = document.createElement('button')
    document.body.appendChild(trigger)
    trigger.focus()
    const wrapper = mountBox(images, 0, true)
    expect(document.activeElement).toBe(wrapper.find('.lightbox__btn').element)
    const arrow = new KeyboardEvent('keydown', { key: 'ArrowRight', cancelable: true })
    window.dispatchEvent(arrow)
    expect(arrow.defaultPrevented).toBe(true)
    const ignored = new KeyboardEvent('keydown', { key: 'a', cancelable: true })
    window.dispatchEvent(ignored)
    expect(ignored.defaultPrevented).toBe(false)
    wrapper.unmount()
    expect(document.activeElement).toBe(trigger)
    trigger.remove()
  })

  it('resets loader state when the index prop changes', async () => {
    const wrapper = mountBox(images, 0)
    await wrapper.find('.lightbox__frame img').trigger('load')
    expect(wrapper.find('.lightbox__loader').exists()).toBe(false)
    await wrapper.setProps({ index: 1 })
    expect(wrapper.find('.lightbox__loader').exists()).toBe(true)
    expect(wrapper.find('.lightbox__meta strong').text()).toBe('照片')
    expect(wrapper.find('.lightbox__frame img').attributes('alt')).toBe('照片')
    expect(wrapper.find('.lightbox__meta small').text()).toBe('2 / 3')
  })

  it('emits close via overlay, stage, close button and image click stops propagation', async () => {
    const wrapper = mountBox(images, 0)
    await wrapper.find('.lightbox__btn').trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(1)
    await wrapper.find('.lightbox').trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(2)
    await wrapper.find('.lightbox__stage').trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(3)
    await wrapper.find('.lightbox__frame img').trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(3)
    await wrapper.find('.lightbox__frame').trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(3)
  })

  it('handles touch swipe gestures and double tap areas', async () => {
    const wrapper = mountBox(images, 0)
    const root = wrapper.find('.lightbox').element

    const dispatch = (type: string, touches: Array<{ clientX: number; clientY: number }>, changed?: any[]) => {
      const event = new Event(type, { bubbles: true, cancelable: true })
      Object.defineProperty(event, 'touches', { value: touches, configurable: true })
      Object.defineProperty(event, 'changedTouches', { value: changed ?? touches, configurable: true })
      root.dispatchEvent(event)
    }

    // swipe right → previous
    dispatch('touchstart', [touch(1, 100, 100)])
    dispatch('touchend', [], [touch(1, 220, 105)])
    expect(wrapper.emitted('update:index')?.at(-1)).toEqual([2])

    // swipe left → next
    dispatch('touchstart', [touch(1, 220, 100)])
    dispatch('touchend', [], [touch(1, 100, 105)])
    expect(wrapper.emitted('update:index')?.at(-1)).toEqual([1])

    // swipe down → close
    dispatch('touchstart', [touch(1, 100, 100)])
    dispatch('touchend', [], [touch(1, 105, 260)])
    expect(wrapper.emitted('close')).toHaveLength(1)

    // diagonal/dominant x ignored for close, small movement ignored
    dispatch('touchstart', [touch(1, 100, 100)])
    dispatch('touchend', [], [touch(1, 110, 150)])
    dispatch('touchend', [], [])
    expect(wrapper.emitted('close')).toHaveLength(1)
    wrapper.unmount()
  })

  it('supports missing touches and single/empty image lists', async () => {
    const single = mountBox([{ src: 'only.jpg' }], 0)
    expect(single.findAll('.lightbox__nav')).toHaveLength(0)
    const root = single.find('.lightbox').element
    const event = new Event('touchstart', { bubbles: true })
    Object.defineProperty(event, 'touches', { value: [], configurable: true })
    root.dispatchEvent(event)
    const end = new Event('touchend', { bubbles: true })
    Object.defineProperty(end, 'changedTouches', { value: [], configurable: true })
    root.dispatchEvent(end)
    single.unmount()

    const empty = mountBox([], 0)
    expect(empty.find('.lightbox__frame').exists()).toBe(false)
    expect(empty.find('.lightbox__meta strong').text()).toBe('照片')
    expect(empty.find('.lightbox__meta small').text()).toBe('1 / 0')
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }))
    expect(empty.emitted('update:index')).toBeFalsy()
    // duplicate: clicking self closes still works for empty list
    await empty.find('.lightbox__btn').trigger('click')
    expect(empty.emitted('close')).toHaveLength(1)
    empty.unmount()
  })
})
