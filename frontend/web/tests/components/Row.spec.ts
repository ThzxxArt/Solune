import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import Row from '@/components/Row.vue'
import { freshPinia, makeTestRouter } from '../helpers'

let pinia: ReturnType<typeof freshPinia>

beforeEach(() => {
  pinia = freshPinia()
})

describe('Row', () => {
  it('renders title, subtitle, slot and more link', async () => {
    const router = await makeTestRouter('/')
    const wrapper = mount(Row, {
      props: { title: '继续观看', subtitle: '副标题', moreTo: '/me', moreLabel: '全部' },
      slots: { default: '<div class="card">card</div>' },
      global: { plugins: [pinia, router] },
    })
    expect(wrapper.find('.section-title').text()).toContain('继续观看')
    expect(wrapper.find('.section-sub').text()).toBe('副标题')
    expect(wrapper.find('.card').text()).toBe('card')
    const more = wrapper.find('.section-more')
    expect(more.exists()).toBe(true)
    expect(more.text()).toContain('全部')
    expect(more.attributes('href')).toBe('/me')
  })

  it('uses default more label and hides optional elements', async () => {
    const router = await makeTestRouter('/')
    const wrapper = mount(Row, {
      props: { title: '最近入库', moreTo: '/browse/1' },
      global: { plugins: [pinia, router] },
    })
    expect(wrapper.find('.section-sub').exists()).toBe(false)
    expect(wrapper.find('.section-more').text()).toContain('查看全部')
  })

  it('hides the more link when moreTo is not provided', async () => {
    const router = await makeTestRouter('/')
    const wrapper = mount(Row, {
      props: { title: '无链接' },
      global: { plugins: [pinia, router] },
    })
    expect(wrapper.find('.section-more').exists()).toBe(false)
  })

  it('scrolls left/right with a minimum step of 320px', async () => {
    const router = await makeTestRouter('/')
    const wrapper = mount(Row, {
      props: { title: 'Row' },
      global: { plugins: [pinia, router] },
    })
    const scroller = wrapper.find('.row-scroller').element as HTMLElement
    const scrollBy = vi.fn()
    Object.defineProperty(scroller, 'scrollBy', { configurable: true, value: scrollBy })

    // default clientWidth 0 → minimum 320
    await wrapper.find('.row-arrow.right').trigger('click')
    expect(scrollBy).toHaveBeenLastCalledWith({ left: 320, behavior: 'smooth' })
    await wrapper.find('.row-arrow.left').trigger('click')
    expect(scrollBy).toHaveBeenLastCalledWith({ left: -320, behavior: 'smooth' })

    Object.defineProperty(scroller, 'clientWidth', { configurable: true, value: 1000 })
    await wrapper.find('.row-arrow.right').trigger('click')
    expect(scrollBy).toHaveBeenLastCalledWith({ left: 780, behavior: 'smooth' })
    await wrapper.find('.row-arrow.left').trigger('click')
    expect(scrollBy).toHaveBeenLastCalledWith({ left: -780, behavior: 'smooth' })
  })
})
