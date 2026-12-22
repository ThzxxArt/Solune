import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, h } from 'vue'

vi.mock('naive-ui', () => import('./helpers/naive-mock'))
vi.mock('@/ui', () => import('./helpers/ui-mock'))

import App from '@/App.vue'
import { NConfigProvider } from 'naive-ui'
import { darkTheme, themeOverrides } from '@/ui'

const RouterViewStub = defineComponent({
  name: 'RouterView',
  render() {
    return h('div', { class: 'router-view-stub' }, 'routed')
  },
})

describe('App.vue', () => {
  it('wraps router view with Naive UI config and providers', () => {
    const wrapper = mount(App, {
      global: {
        stubs: {
          RouterView: RouterViewStub,
        },
      },
    })

    expect(wrapper.find('.router-view-stub').text()).toBe('routed')
    const provider = wrapper.findComponent(NConfigProvider)
    expect(provider.exists()).toBe(true)
    expect(provider.props('theme')).toBe(darkTheme)
    expect(provider.props('themeOverrides')).toEqual(themeOverrides)
    expect(provider.props('locale')).toBeTruthy()
    expect(provider.props('dateLocale')).toBeTruthy()
    expect(wrapper.find('.n-message-provider').exists()).toBe(true)
    expect(wrapper.find('.n-dialog-provider').exists()).toBe(true)
  })
})
