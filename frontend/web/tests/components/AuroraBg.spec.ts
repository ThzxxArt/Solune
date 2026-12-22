import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import AuroraBg from '@/components/AuroraBg.vue'

describe('AuroraBg', () => {
  it('renders the animated background layers', () => {
    const wrapper = mount(AuroraBg)
    expect(wrapper.find('.aurora-bg').attributes('aria-hidden')).toBe('true')
    expect(wrapper.findAll('.blob')).toHaveLength(3)
    expect(wrapper.find('.blob-gold').exists()).toBe(true)
    expect(wrapper.find('.blob-violet').exists()).toBe(true)
    expect(wrapper.find('.blob-blue').exists()).toBe(true)
    expect(wrapper.find('.grain').exists()).toBe(true)
  })
})
