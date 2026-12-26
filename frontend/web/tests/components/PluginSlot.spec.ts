import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import PluginSlot from '@/components/PluginSlot.vue'
import { pluginUi } from '@/lib/plugins'

const CompA = defineComponent({ name: 'CompA', render: () => h('span', { class: 'slot-a' }, 'A') })
const CompB = defineComponent({ name: 'CompB', render: () => h('span', { class: 'slot-b' }, 'B') })

beforeEach(() => {
  pluginUi.slots = {}
})

describe('PluginSlot', () => {
  it('renders nothing when no plugin registered for the slot', () => {
    const wrapper = mount(PluginSlot, { props: { name: 'home.sections' } })
    expect(wrapper.find('.slot-a').exists()).toBe(false)
    expect(wrapper.text()).toBe('')
  })

  it('renders registered plugin components for the named slot', async () => {
    pluginUi.slots['home.sections'] = [
      { id: 'p:a', order: 1, component: CompA, pluginId: 'p' },
      { id: 'p:b', order: 2, component: CompB, pluginId: 'p' },
    ]
    const wrapper = mount(PluginSlot, { props: { name: 'home.sections' } })
    expect(wrapper.find('.slot-a').text()).toBe('A')
    expect(wrapper.find('.slot-b').text()).toBe('B')

    pluginUi.slots['home.sections'].push({ id: 'p:c', order: 3, component: CompA, pluginId: 'p' })
    await nextTick()
    expect(wrapper.findAll('.slot-a')).toHaveLength(2)

    pluginUi.slots['other'] = [{ id: 'o:a', order: 1, component: CompB, pluginId: 'p' }]
    await wrapper.setProps({ name: 'other' })
    expect(wrapper.find('.slot-b').exists()).toBe(true)
    expect(wrapper.find('.slot-a').exists()).toBe(false)
  })

  it('recovers when a plugin hot-reload replaces a failed component in the same slot id', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    const Broken = defineComponent({
      name: 'Broken',
      setup() {
        throw new Error('plugin render exploded')
      },
    })
    pluginUi.slots['home.sections'] = [
      { id: 'p:entry', order: 1, component: Broken, pluginId: 'p' },
    ]
    const wrapper = mount(PluginSlot, { props: { name: 'home.sections' } })
    await nextTick()
    expect(wrapper.find('.plugin-slot-error').exists()).toBe(true)

    pluginUi.slots['home.sections'] = [
      { id: 'p:entry', order: 1, component: CompA, pluginId: 'p' },
    ]
    await nextTick()
    await nextTick()
    expect(wrapper.find('.plugin-slot-error').exists()).toBe(false)
    expect(wrapper.find('.slot-a').text()).toBe('A')
    warn.mockRestore()
  })

  it('isolates a failing plugin component behind a placeholder', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    const Broken = defineComponent({
      name: 'Broken',
      setup() {
        throw new Error('plugin render exploded')
      },
    })
    pluginUi.slots['home.sections'] = [
      { id: 'p:broken', order: 1, component: Broken, pluginId: 'p' },
      { id: 'p:b', order: 2, component: CompB, pluginId: 'p' },
    ]
    const wrapper = mount(PluginSlot, { props: { name: 'home.sections' } })
    await nextTick()
    expect(wrapper.find('.plugin-slot-error').text()).toContain('插件内容暂不可用')
    expect(wrapper.find('.slot-b').text()).toBe('B')
    expect(warn).toHaveBeenCalled()
    warn.mockRestore()
  })
})
