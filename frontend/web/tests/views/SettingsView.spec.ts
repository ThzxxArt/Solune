import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { Check } from 'lucide-vue-next'
import SettingsView from '@/views/SettingsView.vue'
import { api, tokenStore } from '@/lib/api'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import type { User } from '@/lib/types'
import { setLocale } from '@/lib/i18n'
import { freshPinia } from '../helpers'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn(), refreshSession: vi.fn(), refreshSessionWithStatus: vi.fn() }
})

const mockedApi = vi.mocked(api)
let pinia: ReturnType<typeof freshPinia>

const admin: User = {
  id: 'u1',
  username: 'papa',
  displayName: '爸爸',
  role: 'admin',
  preferences: { autoplayNext: false, theme: 'dark' },
}

const keys = [
  {
    id: 'k1',
    name: '客厅电视',
    prefix: 'sl_abc',
    createdAt: '2026-01-02T03:04:05Z',
    lastUsedAt: '2026-02-03T04:05:06Z',
  },
  {
    id: 'k2',
    name: '脚本',
    prefix: 'sl_def',
    createdAt: 'not-a-date',
    lastUsedAt: null,
  },
]

function defaultApi(overrides: Record<string, (options?: any) => any> = {}) {
  return async (path: string, options?: any) => {
    if (overrides[path]) return overrides[path](options)
    if (path === '/libraries') return { items: [], kinds: [] }
    if (path === '/auth/me/api-keys' && !options?.method) return { items: keys }
    if (path === '/auth/me/api-keys' && options?.method === 'POST') return { key: 'sl_secret_value' }
    if (path.startsWith('/auth/me/api-keys/') && options?.method === 'DELETE') return {}
    if (path === '/auth/me/password') return { accessToken: 'newtoken' }
    return {}
  }
}

beforeEach(() => {
  pinia = freshPinia()
  mockedApi.mockReset()
  localStorage.clear()
  document.documentElement.dataset.theme = ''
  setLocale('zh-CN')
})

afterEach(() => {
  setLocale('zh-CN')
  vi.useRealTimers()
  delete document.documentElement.dataset.tv
})

async function mountView(apiImpl = defaultApi(), user: User = admin) {
  mockedApi.mockImplementation(apiImpl)
  const auth = useAuthStore(pinia)
  auth.user = { ...user }
  const wrapper = mount(SettingsView, { global: { plugins: [pinia] } })
  await flushPromises()
  return { wrapper, auth }
}

describe('SettingsView', () => {
  it('renders settings sections, keys list and date formatting', async () => {
    const { wrapper } = await mountView()
    expect(wrapper.find('.settings-head h1').text()).toContain('把拾光')
    expect(wrapper.find('.theme-option.active').text()).toContain('墨夜')
    expect(wrapper.text()).toContain('@papa')
    expect(wrapper.text()).toContain('管理员')
    // autoplay preference false
    expect(wrapper.find('.switch').classes()).not.toContain('on')
    expect(wrapper.find('.switch').attributes('aria-checked')).toBe('false')
    const keyItems = wrapper.findAll('.key-item')
    expect(keyItems).toHaveLength(2)
    expect(keyItems[0].text()).toContain('客厅电视')
    expect(keyItems[0].text()).toContain('sl_abc')
    expect(keyItems[0].text()).not.toContain('从未使用')
    expect(keyItems[1].text()).toContain('从未使用')
    expect(keyItems[1].text()).toContain('创建于 —')
    expect(keyItems[1].text()).toContain('最近使用：从未使用')
    expect(wrapper.find('.created-key').exists()).toBe(false)
  })

  it('switches interface language from Settings and persists the preference', async () => {
    const { wrapper } = await mountView()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    expect(wrapper.findAll('.set-card')[0].text()).toContain('界面语言')
    await wrapper.find('.lang-option:not(.active)').trigger('click')
    await flushPromises()
    expect(document.documentElement.lang).toBe('en')
    expect(localStorage.getItem('solune.locale')).toBe('en')
    expect(wrapper.text()).toContain('Interface Language')
    expect(wrapper.text()).toContain('Appearance')
    expect(wrapper.text()).toContain('Personal API Keys')
    expect(toastSpy).toHaveBeenCalledWith('Interface language switched to English', 'success', 1800)
    expect(mockedApi).toHaveBeenCalledWith('/auth/me', {
      method: 'PATCH',
      body: { preferences: { language: 'en' } },
    })
    // switch back to Chinese
    const chinese = wrapper.findAll('.lang-option')[0]
    await chinese.trigger('click')
    await flushPromises()
    expect(document.documentElement.lang).toBe('zh-CN')
    expect(localStorage.getItem('solune.locale')).toBe('zh-CN')
    expect(wrapper.text()).toContain('外观主题')
    // clicking the already active language is a no-op
    const calls = mockedApi.mock.calls.length
    await chinese.trigger('click')
    expect(mockedApi.mock.calls.length).toBe(calls)
  })

  it('defaults autoplay to on and shows member role without preferences', async () => {
    const { wrapper } = await mountView(defaultApi(), {
      id: 'u2',
      username: 'bob',
      displayName: '',
      role: 'user',
    })
    expect(wrapper.find('.switch').classes()).toContain('on')
    expect(wrapper.text()).toContain('成员')
    expect(wrapper.find('.profile__none')).toBeTruthy()
  })

  it('shows a key load error with retry and recovers instead of claiming there are no keys', async () => {
    let fail = true
    const { wrapper } = await mountView(
      defaultApi({
        '/auth/me/api-keys': () => {
          if (fail) throw new Error('no keys')
          return { items: keys }
        },
      }),
    )
    expect(wrapper.findAll('.key-item')).toHaveLength(0)
    expect(wrapper.find('.keys-error').text()).toContain('密钥加载失败：no keys')
    expect(wrapper.text()).not.toContain('还没有创建任何 API 密钥。')

    fail = false
    await wrapper.find('.keys-error button').trigger('click')
    await flushPromises()
    expect(wrapper.find('.keys-error').exists()).toBe(false)
    expect(wrapper.findAll('.key-item')).toHaveLength(2)
  })

  it('switches themes, persists preference and rolls back on failure', async () => {
    const { wrapper, auth } = await mountView()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const updateSpy = vi.spyOn(auth, 'updateProfile').mockResolvedValue({ ...admin })

    // clicking active theme is a no-op
    await wrapper.findAll('.theme-option')[0].trigger('click')
    expect(updateSpy).not.toHaveBeenCalled()

    await wrapper.findAll('.theme-option')[1].trigger('click')
    await flushPromises()
    expect(ui.theme).toBe('light')
    expect(updateSpy).toHaveBeenCalledWith({ preferences: { theme: 'light' } })
    expect(toastSpy).toHaveBeenCalledWith('已切换到宣纸白主题', 'success', 1800)
    expect(wrapper.findAll('.theme-option')[1].classes()).toContain('active')

    updateSpy.mockResolvedValueOnce({ ...admin })
    await wrapper.findAll('.theme-option')[0].trigger('click')
    await flushPromises()
    expect(ui.theme).toBe('dark')
    expect(toastSpy).toHaveBeenCalledWith('已切换到墨夜主题', 'success', 1800)

    // failure reverts theme via syncPreferences
    updateSpy.mockRejectedValueOnce(new Error('保存失败'))
    await wrapper.findAll('.theme-option')[1].trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('保存失败', 'error')
    expect(ui.theme).toBe('dark')
  })

  it('clears the old key list once a password change succeeds', async () => {
    const { wrapper } = await mountView()
    expect(wrapper.findAll('.key-item')).toHaveLength(2)
    const inputs = wrapper.findAll('.password-form input')
    await inputs[0].setValue('oldpass')
    await inputs[1].setValue('newpassword')
    await inputs[2].setValue('newpassword')
    await wrapper.find('.password-form').trigger('submit')
    await flushPromises()
    expect(wrapper.findAll('.key-item')).toHaveLength(0)
  })

  it('saves autoplay toggle and handles failure', async () => {
    const { wrapper, auth } = await mountView()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const updateSpy = vi.spyOn(auth, 'updateProfile').mockResolvedValue({ ...admin })
    const toggle = wrapper.find('.switch')
    await toggle.trigger('click')
    await flushPromises()
    expect(updateSpy).toHaveBeenCalledWith({ preferences: { autoplayNext: true } })
    expect(toggle.classes()).toContain('on')
    expect(toastSpy).toHaveBeenCalledWith('已开启自动连播下一集', 'success', 1800)
    expect((toggle.element as HTMLButtonElement).disabled).toBe(false)

    updateSpy.mockRejectedValueOnce(new Error('失败'))
    await toggle.trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('失败', 'error')
    // A failed save restores the previous switch state instead of leaving a lie in the UI.
    expect(toggle.classes()).toContain('on')
  })

  it('ignores a second autoplay toggle while the first save is still in flight', async () => {
    const { wrapper, auth } = await mountView()
    let resolveSave!: (value: any) => void
    const updateSpy = vi
      .spyOn(auth, 'updateProfile')
      .mockImplementation(() => new Promise((resolve) => (resolveSave = resolve)))
    const toggle = wrapper.find('.switch')
    await toggle.trigger('click')
    expect(updateSpy).toHaveBeenCalledTimes(1)
    // Even if a second click event arrives before Vue flushes the disabled state, ignore it.
    await toggle.trigger('click')
    expect(updateSpy).toHaveBeenCalledTimes(1)
    resolveSave({ ...admin })
    await flushPromises()
    expect(toggle.classes()).toContain('on')
  })

  it('saves display name with validation and error branch', async () => {
    const { wrapper, auth } = await mountView()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const updateSpy = vi.spyOn(auth, 'updateProfile').mockResolvedValue({ ...admin })
    const input = wrapper.find('.inline-form input')
    expect((input.element as HTMLInputElement).value).toBe('爸爸')

    await input.setValue('   ')
    await wrapper.find('.inline-form').trigger('submit')
    expect(toastSpy).toHaveBeenCalledWith('昵称不能为空', 'info')
    expect(updateSpy).not.toHaveBeenCalled()

    await input.setValue('  新爸爸  ')
    await wrapper.find('.inline-form').trigger('submit')
    await flushPromises()
    expect(updateSpy).toHaveBeenCalledWith({ displayName: '新爸爸' })
    expect(toastSpy).toHaveBeenCalledWith('昵称已更新', 'success')

    updateSpy.mockRejectedValueOnce(new Error('更新失败'))
    await wrapper.find('.inline-form').trigger('submit')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('更新失败', 'error')
  })

  it('validates and updates the password', async () => {
    const { wrapper } = await mountView()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const inputs = wrapper.findAll('.password-form input')

    await wrapper.find('.password-form').trigger('submit')
    expect(toastSpy).toHaveBeenCalledWith('请填写当前密码与新密码', 'info')

    await inputs[0].setValue('oldpass')
    await inputs[1].setValue('short')
    await inputs[2].setValue('short')
    await wrapper.find('.password-form').trigger('submit')
    expect(toastSpy).toHaveBeenCalledWith('新密码至少需要 8 位', 'info')

    await inputs[1].setValue('newpassword')
    await inputs[2].setValue('different')
    await wrapper.find('.password-form').trigger('submit')
    expect(toastSpy).toHaveBeenCalledWith('两次输入的新密码不一致', 'info')

    await inputs[2].setValue('newpassword')
    await wrapper.find('.password-form').trigger('submit')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/auth/me/password', {
      method: 'POST',
      body: { currentPassword: 'oldpass', newPassword: 'newpassword' },
    })
    expect(tokenStore.get()).toBe('newtoken')
    expect(toastSpy).toHaveBeenCalledWith('密码已更新，其他设备上的登录已全部退出', 'success', 3200)
    expect((inputs[0].element as HTMLInputElement).value).toBe('')

    // response without accessToken keeps token
    mockedApi.mockResolvedValueOnce({})
    await inputs[0].setValue('oldpass')
    await inputs[1].setValue('newpassword')
    await inputs[2].setValue('newpassword')
    await wrapper.find('.password-form').trigger('submit')
    await flushPromises()
    expect(tokenStore.get()).toBe('newtoken')

    // error path
    mockedApi.mockRejectedValueOnce(new Error('密码错误'))
    await inputs[0].setValue('oldpass')
    await inputs[1].setValue('newpassword')
    await inputs[2].setValue('newpassword')
    await wrapper.find('.password-form').trigger('submit')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('密码错误', 'error')
  })

  it('clears cached keys and ignores in-flight key loads after changing the password', async () => {
    let resolveKeys!: (value: any) => void
    const apiImpl = defaultApi({
      '/auth/me/api-keys': (options?: any) => {
        if (!options?.method) {
          return new Promise((resolve) => {
            resolveKeys = resolve
          })
        }
        return { items: [] }
      },
    })
    const { wrapper } = await mountView(apiImpl)
    const inputs = wrapper.findAll('.password-form input')
    await inputs[0].setValue('oldpass')
    await inputs[1].setValue('newpassword')
    await inputs[2].setValue('newpassword')
    await wrapper.find('.password-form').trigger('submit')
    await flushPromises()
    expect(tokenStore.get()).toBe('newtoken')
    // A key-list response that was requested before the password change must be discarded.
    resolveKeys({ items: [{ id: 'k1', name: '旧密钥', prefix: 'sl_old' }] })
    await flushPromises()
    expect(wrapper.text()).not.toContain('旧密钥')
    expect(wrapper.findAll('.key-item')).toHaveLength(0)
  })

  it('creates, copies and deletes API keys', async () => {
    vi.useFakeTimers()
    const { wrapper } = await mountView()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const keyForm = wrapper.findAll('.inline-form')[1]

    await keyForm.trigger('submit')
    expect(toastSpy).toHaveBeenCalledWith('请为密钥起一个名字', 'info')

    const nameInput = keyForm.find('input')
    await nameInput.setValue('  新密钥  ')
    await keyForm.trigger('submit')
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/auth/me/api-keys', { method: 'POST', body: { name: '新密钥' } })
    expect(toastSpy).toHaveBeenCalledWith('API 密钥已创建，请立即复制保存', 'success')
    const created = wrapper.find('.created-key')
    expect(created.exists()).toBe(true)
    expect(created.text()).toContain('sl_secret_value')
    expect((nameInput.element as HTMLInputElement).value).toBe('')
    // reload keys called again
    const getCalls = mockedApi.mock.calls.filter(([p, o]) => p === '/auth/me/api-keys' && (!o || !o.method))
    expect(getCalls.length).toBeGreaterThanOrEqual(2)

    // copy key success
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined)
    const copyBtn = created.find('.btn')
    await copyBtn.trigger('click')
    await flushPromises()
    expect(writeText).toHaveBeenCalledWith('sl_secret_value')
    expect(copyBtn.text()).toContain('已复制')
    expect(copyBtn.findComponent(Check).exists()).toBe(true)
    vi.advanceTimersByTime(1600)
    await flushPromises()
    expect(copyBtn.text()).toContain('复制密钥')

    // copy failure
    writeText.mockRejectedValueOnce(new Error('denied'))
    await copyBtn.trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('复制失败，请手动选择密钥文本复制', 'error')

    // delete key success
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true)
    await wrapper.findAll('.key-item__delete')[0].trigger('click')
    await flushPromises()
    expect(confirmSpy).toHaveBeenCalled()
    expect(mockedApi).toHaveBeenCalledWith('/auth/me/api-keys/k1', { method: 'DELETE' })
    expect(toastSpy).toHaveBeenCalledWith('API 密钥已删除', 'success')

    // cancelled confirmation does not call the API
    confirmSpy.mockReturnValueOnce(false)
    const callsBeforeCancel = mockedApi.mock.calls.length
    await wrapper.findAll('.key-item__delete')[0].trigger('click')
    await flushPromises()
    expect(mockedApi.mock.calls.length).toBe(callsBeforeCancel)

    // delete failure
    mockedApi.mockRejectedValueOnce(new Error('删除失败'))
    await wrapper.findAll('.key-item__delete')[0].trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('删除失败', 'error')
    confirmSpy.mockRestore()

    // create failure
    vi.useRealTimers()
    await nameInput.setValue('失败')
    mockedApi.mockRejectedValueOnce(new Error('创建密钥失败'))
    await keyForm.trigger('submit')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('创建密钥失败', 'error')
  })

  it('saves the parental control rating and rolls back on failure', async () => {
    const { wrapper, auth } = await mountView()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const updateSpy = vi.spyOn(auth, 'updateProfile').mockResolvedValue({ ...admin })
    expect(wrapper.findAll('.parental-option')).toHaveLength(5)
    expect(wrapper.findAll('.parental-option')[0].classes()).toContain('active')

    await wrapper.findAll('.parental-option')[2].trigger('click')
    await flushPromises()
    expect(updateSpy).toHaveBeenCalledWith({ preferences: { parentalMaxAge: 12 } })
    expect(wrapper.findAll('.parental-option')[2].classes()).toContain('active')
    expect(toastSpy).toHaveBeenCalledWith('家长控制已设置为 12 岁', 'success', 1800)

    await wrapper.findAll('.parental-option')[4].trigger('click')
    await flushPromises()
    expect(updateSpy).toHaveBeenCalledWith({ preferences: { parentalMaxAge: 18 } })

    await wrapper.findAll('.parental-option')[0].trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('已关闭家长控制', 'success', 1800)
    expect(wrapper.findAll('.parental-option')[0].classes()).toContain('active')

    updateSpy.mockRejectedValueOnce(new Error('保存失败'))
    await wrapper.findAll('.parental-option')[1].trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('保存失败', 'error')
    expect(wrapper.findAll('.parental-option')[0].classes()).toContain('active')
  })

  it('restarts the onboarding tour from Settings', async () => {
    const { wrapper, auth } = await mountView()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const updateSpy = vi.spyOn(auth, 'updateProfile').mockResolvedValue({ ...admin })
    const onRestart = vi.fn()
    window.addEventListener('solune:onboarding', onRestart)
    const onboardingCard = wrapper.findAll('.set-card').at(-1)!
    const button = onboardingCard.get('.set-row button')
    await button.trigger('click')
    await flushPromises()
    expect(updateSpy).toHaveBeenCalledWith({
      preferences: { ...(admin.preferences || {}), onboardingDone: false },
    })
    expect(onRestart).toHaveBeenCalledTimes(1)
    expect(toastSpy).toHaveBeenCalledWith('已重新开启新手引导', 'success', 1800)
    window.removeEventListener('solune:onboarding', onRestart)

    updateSpy.mockRejectedValueOnce(new Error('保存失败'))
    await button.trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('保存失败', 'error')
  })

  it('rolls the interface language back when saving the preference fails', async () => {
    const { wrapper, auth } = await mountView()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    vi.spyOn(auth, 'updateProfile').mockRejectedValueOnce(new Error('保存失败'))
    await wrapper.find('.lang-option:not(.active)').trigger('click')
    await flushPromises()
    expect(document.documentElement.lang).toBe('zh-CN')
    expect(toastSpy).toHaveBeenCalledWith('保存失败', 'error')
  })

  it('hides created key block after reload and handles empty key list', async () => {
    const { wrapper } = await mountView(
      defaultApi({
        '/auth/me/api-keys': () => ({ items: [] }),
      }),
    )
    expect(wrapper.find('.key-list').exists()).toBe(false)
    expect(wrapper.text()).toContain('还没有创建任何 API 密钥。')
  })

  it('shows the native server card in Android and Tauri shells and opens server setup', async () => {
    const { wrapper } = await mountView()
    expect(wrapper.find('[data-testid="native-server-card"]').exists()).toBe(false)

    Object.defineProperty(navigator, 'userAgent', {
      configurable: true,
      value: 'Mozilla/5.0 SoluneMobile/0.1.19 iOS',
    })
    const openSetup = vi.fn()
    ;(window as any).SoluneNative = { openSetup }
    try {
      const native = await mountView()
      const card = native.wrapper.find('[data-testid="native-server-card"]')
      expect(card.exists()).toBe(true)
      expect(card.text()).toContain('客户端服务器')
      expect(card.text()).toContain('切换 Solune 服务器')
      const info = card.find('[data-testid="native-client-info"]')
      expect(info.exists()).toBe(true)
      expect(info.text()).toContain('Android 客户端')
      expect(info.text()).toContain('v0.1.19')
      expect(info.text()).toContain(window.location.origin)
      await card.find('.set-row button').trigger('click')
      expect(openSetup).toHaveBeenCalledTimes(1)
    } finally {
      delete (window as any).SoluneNative
      Object.defineProperty(navigator, 'userAgent', { configurable: true, value: 'Mozilla/5.0 jsdom' })
    }

    const tauriOpen = vi.fn()
    ;(window as any).__SOLUNE_SHELL__ = { platform: 'tauri', version: '0.1.19', openSetup: tauriOpen }
    try {
      const tauri = await mountView()
      const card = tauri.wrapper.find('[data-testid="native-server-card"]')
      expect(card.exists()).toBe(true)
      expect(card.find('[data-testid="native-client-info"]').text()).toContain('桌面客户端')
      expect(card.find('[data-testid="native-client-info"]').text()).toContain('v0.1.19')
      await card.find('.set-row button').trigger('click')
      expect(tauriOpen).toHaveBeenCalledTimes(1)
    } finally {
      delete (window as any).__SOLUNE_SHELL__
    }
  })

  it('toggles TV focus mode, persists the preference and reflects stored state', async () => {
    const { wrapper, auth } = await mountView()
    const ui = useUiStore(pinia)
    const toastSpy = vi.spyOn(ui, 'toast')
    const updateSpy = vi.spyOn(auth, 'updateProfile').mockResolvedValue({ ...admin })
    const tvSwitch = wrapper.find('[aria-label="TV 焦点模式"]')
    expect(tvSwitch.exists()).toBe(true)
    expect(tvSwitch.classes()).not.toContain('on')
    expect(tvSwitch.attributes('aria-checked')).toBe('false')

    await tvSwitch.trigger('click')
    await flushPromises()
    expect(localStorage.getItem('solune.tv')).toBe('1')
    expect(document.documentElement.dataset.tv).toBe('on')
    expect(updateSpy).toHaveBeenCalledWith({ preferences: { tvMode: true } })
    expect(toastSpy).toHaveBeenCalledWith('已开启 TV 焦点模式', 'success', 1800)
    expect(tvSwitch.classes()).toContain('on')
    expect(tvSwitch.attributes('aria-checked')).toBe('true')

    await tvSwitch.trigger('click')
    await flushPromises()
    expect(localStorage.getItem('solune.tv')).toBeNull()
    expect(document.documentElement.dataset.tv).toBeUndefined()
    expect(updateSpy).toHaveBeenCalledWith({ preferences: { tvMode: false } })
    expect(toastSpy).toHaveBeenCalledWith('已关闭 TV 焦点模式', 'success', 1800)
    expect(tvSwitch.classes()).not.toContain('on')
    expect(tvSwitch.attributes('aria-checked')).toBe('false')

    // Persistence failure rolls back the local TV mode and shows an error toast.
    updateSpy.mockRejectedValueOnce(new Error('保存失败'))
    await tvSwitch.trigger('click')
    await flushPromises()
    expect(toastSpy).toHaveBeenCalledWith('保存失败', 'error')
    expect(localStorage.getItem('solune.tv')).toBeNull()
    expect(document.documentElement.dataset.tv).toBeUndefined()
    expect(tvSwitch.classes()).not.toContain('on')
    expect(tvSwitch.attributes('aria-checked')).toBe('false')

    // Stored local preference enables the switch on mount.
    localStorage.clear()
    delete document.documentElement.dataset.tv
    pinia = freshPinia()
    const preset = await mountView()
    expect(preset.wrapper.find('[aria-label="TV 焦点模式"]').classes()).not.toContain('on')
    localStorage.setItem('solune.tv', '1')
    pinia = freshPinia()
    const stored = await mountView()
    const storedSwitch = stored.wrapper.find('[aria-label="TV 焦点模式"]')
    expect(storedSwitch.classes()).toContain('on')
    expect(storedSwitch.attributes('aria-checked')).toBe('true')
  })

  it('serializes preference writes while a save is pending', async () => {
    const { wrapper, auth } = await mountView()
    const ui = useUiStore(pinia)
    const themeBtn = wrapper.find('.theme-option:not(.active)')
    let resolveTheme!: (value: any) => void
    const updateSpy = vi
      .spyOn(auth, 'updateProfile')
      .mockImplementationOnce(() => new Promise((resolve) => (resolveTheme = resolve)))
    const firstThemeClick = themeBtn.trigger('click')
    const secondThemeClick = themeBtn.trigger('click')
    await Promise.all([firstThemeClick, secondThemeClick])
    expect(updateSpy).toHaveBeenCalledTimes(1)
    expect(ui.theme).toBe('light')
    resolveTheme({ ...admin, preferences: { theme: 'light', autoplayNext: false } })
    await flushPromises()

    const langBtn = wrapper.find('.lang-option:not(.active)')
    let resolveLocale!: (value: any) => void
    updateSpy.mockImplementationOnce(() => new Promise((resolve) => (resolveLocale = resolve)))
    const firstLangClick = langBtn.trigger('click')
    const secondLangClick = langBtn.trigger('click')
    await Promise.all([firstLangClick, secondLangClick])
    expect(updateSpy).toHaveBeenCalledTimes(2)
    resolveLocale({ ...admin, preferences: { theme: 'light', language: 'en' } })
    await flushPromises()

    const tvSwitch = wrapper.findAll('.switch')[1]
    let resolveTv!: (value: any) => void
    updateSpy.mockImplementationOnce(() => new Promise((resolve) => (resolveTv = resolve)))
    const firstTvClick = tvSwitch.trigger('click')
    const secondTvClick = tvSwitch.trigger('click')
    await Promise.all([firstTvClick, secondTvClick])
    expect(updateSpy).toHaveBeenCalledTimes(3)
    expect(tvSwitch.classes()).toContain('on')
    resolveTv({ ...admin, preferences: { theme: 'light', language: 'en', tvMode: true } })
    await flushPromises()
  })
})
