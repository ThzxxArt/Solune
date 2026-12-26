import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { Clapperboard, Music, Sparkles, Tv } from 'lucide-vue-next'
import MediaImage from '@/components/MediaImage.vue'
import { tokenStore } from '@/lib/api'

beforeEach(() => {
  localStorage.clear()
  localStorage.setItem('solune.access', 'tok')
})

describe('MediaImage', () => {
  it('shows a deterministic fallback when no source is provided', () => {
    const wrapper = mount(MediaImage)
    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.find('.fallback').exists()).toBe(true)
    expect(wrapper.find('.fallback-glyph').text()).toBe('拾光')
    expect(wrapper.classes()).toContain('is-fallback')
    expect(wrapper.findComponent(Sparkles).exists()).toBe(true)
    expect(wrapper.find('.fallback-shine').exists()).toBe(true)
  })

  it('renders an eager image, transitions on load and switches to fallback on error', async () => {
    const wrapper = mount(MediaImage, {
      props: { source: 'hash-1', size: 'lg', title: '电影标题', alt: '替代文本', eager: true, kind: 'movie' },
    })
    const img = wrapper.find('img')
    expect(img.exists()).toBe(true)
    expect(img.attributes('src')).toBe('/api/v1/media/images/hash-1?size=lg&token=tok')
    expect(img.attributes('alt')).toBe('替代文本')
    expect(img.attributes('loading')).toBe('eager')
    expect(img.attributes('decoding')).toBe('async')
    expect(wrapper.classes()).not.toContain('is-fallback')
    expect(wrapper.classes()).not.toContain('is-loaded')

    await img.trigger('load')
    expect(wrapper.classes()).toContain('is-loaded')

    await img.trigger('error')
    expect(wrapper.classes()).toContain('is-fallback')
    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.find('.fallback-glyph').text()).toBe('电影')
  })

  it('uses lazy loading by default, title as alt fallback and photo file URLs', async () => {
    const wrapper = mount(MediaImage, {
      props: { source: 'file:photo-7', title: '照片', kind: 'photo' },
    })
    const img = wrapper.find('img')
    expect(img.attributes('src')).toBe('/api/v1/media/photos/photo-7?size=md&token=tok')
    expect(img.attributes('alt')).toBe('照片')
    expect(img.attributes('loading')).toBe('lazy')
  })

  it('resets loaded/failed state when the source changes', async () => {
    const wrapper = mount(MediaImage, { props: { source: 'one', title: 'T' } })
    await wrapper.find('img').trigger('load')
    expect(wrapper.classes()).toContain('is-loaded')

    await wrapper.setProps({ source: 'two' })
    expect(wrapper.classes()).not.toContain('is-loaded')
    expect(wrapper.find('img').attributes('src')).toContain('/media/images/two')
    expect(wrapper.find('.fallback-glyph').exists()).toBe(false)

    await wrapper.find('img').trigger('error')
    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.find('.fallback-glyph').text()).toBe('T')
    // change source again to reset the failed state
    await wrapper.setProps({ source: 'three' })
    expect(wrapper.find('img').exists()).toBe(true)
    expect(wrapper.find('img').attributes('src')).toContain('/media/images/three')
  })

  it('retries the image when the auth token changes after an error', async () => {
    const wrapper = mount(MediaImage, { props: { source: 'hash-9', title: '电影', size: 'md' } })
    await wrapper.find('img').trigger('error')
    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.classes()).toContain('is-fallback')

    tokenStore.set('refreshed-token')
    await wrapper.vm.$nextTick()
    const img = wrapper.find('img')
    expect(img.exists()).toBe(true)
    expect(img.attributes('src')).toBe('/api/v1/media/images/hash-9?size=md&token=refreshed-token')
    expect(wrapper.classes()).not.toContain('is-fallback')
  })

  it('selects fallback icons from icon prop, kind, or default', () => {
    const icon = mount(MediaImage, { props: { icon: 'music' } })
    expect(icon.findComponent(Music).exists()).toBe(true)

    const kind = mount(MediaImage, { props: { kind: 'series' } })
    expect(kind.findComponent(Tv).exists()).toBe(true)

    const short = mount(MediaImage, { props: { kind: 'short_video' } })
    expect(short.findComponent(Clapperboard).exists()).toBe(true)

    const fallback = mount(MediaImage, { props: { kind: 'unknown-kind' } })
    expect(fallback.findComponent(Sparkles).exists()).toBe(true)

    const glyph = mount(MediaImage, { props: { title: '一段很长的标题' } })
    expect(glyph.find('.fallback-glyph').text()).toBe('一段')
  })
})
