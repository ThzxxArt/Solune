import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { Loader2 } from 'lucide-vue-next'
import LoginView from '@/views/LoginView.vue'
import { api } from '@/lib/api'
import { useAuthStore } from '@/stores/auth'
import { useLibraryStore } from '@/stores/library'
import { useUiStore } from '@/stores/ui'
import { freshPinia, makeTestRouter } from '../helpers'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, api: vi.fn(), refreshSession: vi.fn(), refreshSessionWithStatus: vi.fn() }
})

const mockedApi = vi.mocked(api)
let pinia: ReturnType<typeof freshPinia>

beforeEach(() => {
  pinia = freshPinia()
  mockedApi.mockReset()
  localStorage.clear()
})

async function mountLogin(path = '/login', status: any = { setupRequired: false, version: '1.2.3', siteName: '拾光家' }) {
  const router = await makeTestRouter(path)
  mockedApi.mockImplementation(async (apiPath: string) => {
    if (apiPath === '/auth/status') return status
    return {}
  })
  const push = vi.spyOn(router, 'push').mockResolvedValue(undefined as any)
  const wrapper = mount(LoginView, { global: { plugins: [pinia, router] } })
  await flushPromises()
  return { wrapper, router, push }
}

describe('LoginView', () => {
  it('shows checking state then the login form with server metadata', async () => {
    let resolveStatus!: (v: any) => void
    const router = await makeTestRouter('/login')
    mockedApi.mockImplementationOnce(() => new Promise((r) => (resolveStatus = r)))
    const wrapper = mount(LoginView, { global: { plugins: [pinia, router] } })
    expect(wrapper.find('.panel__checking').exists()).toBe(true)
    expect(wrapper.find('form').exists()).toBe(false)
    resolveStatus({ setupRequired: false, version: '1.2.3', siteName: '拾光家' })
    await flushPromises()
    expect(mockedApi).toHaveBeenCalledWith('/auth/status', { auth: false })
    expect(wrapper.find('.panel__checking').exists()).toBe(false)
    expect(wrapper.find('.panel__head h2').text()).toBe('欢迎回来')
    expect(wrapper.find('.panel__head p').text()).toContain('拾光家')
    expect(wrapper.find('.panel__badge').text()).toContain('登录')
    expect(wrapper.find('.showcase__foot').text()).toContain('v1.2.3')
    expect(wrapper.findAll('.showcase__features li')).toHaveLength(4)
    // login form has no setup-only fields
    expect(wrapper.findAll('form input')).toHaveLength(2)
    expect(wrapper.find('.form__hint').text()).toContain('solune create-admin')
    expect(wrapper.find('.form__submit').text()).toContain('进入拾光')

    // password visibility toggle
    const passwordInput = wrapper.find('input[type="password"]')
    expect(passwordInput.exists()).toBe(true)
    await wrapper.find('.field__eye').trigger('click')
    expect(wrapper.find('input[type="text"]').exists()).toBe(true)
    expect(wrapper.find('.field__eye').attributes('aria-label')).toBe('隐藏密码')
    await wrapper.find('.field__eye').trigger('click')
    expect(wrapper.find('input[type="password"]').exists()).toBe(true)
  })

  it('shows status errors and falls back to default metadata', async () => {
    mockedApi.mockRejectedValueOnce(new Error('服务未启动'))
    const router = await makeTestRouter('/login')
    const wrapper = mount(LoginView, { global: { plugins: [pinia, router] } })
    await flushPromises()
    expect(wrapper.find('.form__error').text()).toBe('服务未启动')
    expect(wrapper.find('.showcase__foot').text()).toContain('v0.1.19')
    expect(wrapper.find('.form').exists()).toBe(true)
    expect(wrapper.find('.form__status .form__retry').exists()).toBe(true)
    expect((wrapper.find('.form__submit').element as HTMLButtonElement).disabled).toBe(true)
  })

  it('retries the server status check and re-enables login after recovery', async () => {
    let attempts = 0
    mockedApi.mockImplementation(async (apiPath: string) => {
      if (apiPath === '/auth/status') {
        attempts += 1
        if (attempts === 1) throw new Error('服务未启动')
        return { setupRequired: false, version: '1.2.3', siteName: '拾光家' }
      }
      return {}
    })
    const router = await makeTestRouter('/login')
    const wrapper = mount(LoginView, { global: { plugins: [pinia, router] } })
    await flushPromises()
    expect(wrapper.find('.form__error').text()).toBe('服务未启动')
    await wrapper.find('.form__retry').trigger('click')
    await flushPromises()
    expect(attempts).toBe(2)
    expect(wrapper.find('.form__status').exists()).toBe(false)
    expect(wrapper.find('.form__error').exists()).toBe(false)
    expect((wrapper.find('.form__submit').element as HTMLButtonElement).disabled).toBe(false)
  })

  it('redirects a restored session to the safe redirect target', async () => {
    const { wrapper, router } = await mountLogin('/login?redirect=/settings')
    const replace = vi.spyOn(router, 'replace').mockResolvedValue(undefined as any)
    const auth = useAuthStore(pinia)
    auth.user = { id: 'u1', username: 'papa', role: 'user' } as any
    window.dispatchEvent(new Event('solune:session-restored'))
    await flushPromises()
    expect(replace).toHaveBeenCalledWith('/settings')
    wrapper.unmount()

    const unsafe = await mountLogin('/login?redirect=//evil.test')
    const replaceUnsafe = vi.spyOn(unsafe.router, 'replace').mockResolvedValue(undefined as any)
    const auth2 = useAuthStore(pinia)
    auth2.user = { id: 'u1', username: 'papa', role: 'user' } as any
    window.dispatchEvent(new Event('solune:session-restored'))
    await flushPromises()
    expect(replaceUnsafe).toHaveBeenCalledWith('/')
    unsafe.wrapper.unmount()
  })

  it('toggles the interface language on the login screen before signing in', async () => {
    const { wrapper } = await mountLogin()
    expect(wrapper.find('.login__lang').text()).toBe('EN')
    await wrapper.find('.login__lang').trigger('click')
    expect(document.documentElement.lang).toBe('en')
    expect(wrapper.find('.panel__head h2').text()).toBe('Welcome back')
    expect(wrapper.find('.login__lang').text()).toBe('中文')
    await wrapper.find('.login__lang').trigger('click')
    expect(document.documentElement.lang).toBe('zh-CN')
  })

  it('logs in with validation, toast, store reset and redirect handling', async () => {
    const { wrapper, push } = await mountLogin()
    const auth = useAuthStore(pinia)
    const ui = useUiStore(pinia)
    const libraryStore = useLibraryStore(pinia)
    const loginSpy = vi.spyOn(auth, 'login').mockResolvedValue({} as any)
    const resetSpy = vi.spyOn(libraryStore, 'reset')
    const toastSpy = vi.spyOn(ui, 'toast')

    await wrapper.find('form').trigger('submit')
    expect(wrapper.find('.form__error').text()).toBe('请填写用户名和密码')
    expect(loginSpy).not.toHaveBeenCalled()

    const inputs = wrapper.findAll('form input')
    await inputs[0].setValue('  papa  ')
    await inputs[1].setValue('secret')
    await wrapper.find('form').trigger('submit')
    await flushPromises()
    expect(loginSpy).toHaveBeenCalledWith('papa', 'secret')
    expect(toastSpy).toHaveBeenCalledWith('登录成功', 'success')
    expect(resetSpy).toHaveBeenCalled()
    expect(push).toHaveBeenCalledWith('/')

    // redirect query starting with / is honored
    push.mockClear()
    const redirectCase = await mountLogin('/login?redirect=/settings')
    const auth2 = useAuthStore(pinia)
    const loginSpy2 = vi.spyOn(auth2, 'login').mockResolvedValue({} as any)
    const inputs2 = redirectCase.wrapper.findAll('form input')
    await inputs2[0].setValue('papa')
    await inputs2[1].setValue('secret')
    await redirectCase.wrapper.find('form').trigger('submit')
    await flushPromises()
    expect(loginSpy2).toHaveBeenCalled()
    expect(redirectCase.push).toHaveBeenCalledWith('/settings')

    // unsafe redirect falls back to /
    const unsafe = await mountLogin('/login?redirect=https://evil.test')
    const auth3 = useAuthStore(pinia)
    vi.spyOn(auth3, 'login').mockResolvedValue({} as any)
    const inputs3 = unsafe.wrapper.findAll('form input')
    await inputs3[0].setValue('papa')
    await inputs3[1].setValue('secret')
    await unsafe.wrapper.find('form').trigger('submit')
    await flushPromises()
    expect(unsafe.push).toHaveBeenCalledWith('/')
  })

  it('shows registration mode only when the server allows self-registration', async () => {
    const { wrapper } = await mountLogin('/login', {
      setupRequired: false,
      allowRegistration: true,
      version: '1.2.3',
      siteName: '拾光家',
    })
    const auth = useAuthStore(pinia)
    const ui = useUiStore(pinia)
    const registerSpy = vi.spyOn(auth, 'register').mockResolvedValue({} as any)
    const toastSpy = vi.spyOn(ui, 'toast')
    const toggle = wrapper.find('.auth-switch__btn')
    expect(toggle.exists()).toBe(true)
    expect(wrapper.find('.panel__head h2').text()).toBe('欢迎回来')
    expect(wrapper.findAll('form input')).toHaveLength(2)

    await toggle.trigger('click')
    expect(wrapper.find('.panel__head h2').text()).toBe('创建一个新账号')
    expect(wrapper.find('.panel__badge').text()).toContain('注册')
    expect(wrapper.findAll('form input')).toHaveLength(4)
    const inputs = wrapper.findAll('form input')
    await inputs[1].setValue('ab')
    await inputs[2].setValue('register-pass-1')
    await inputs[3].setValue('register-pass-1')
    await wrapper.find('form').trigger('submit')
    expect(wrapper.find('.form__error').text()).toContain('用户名需为 3–32 位')

    await inputs[0].setValue('新成员')
    await inputs[1].setValue('newbie')
    await wrapper.find('form').trigger('submit')
    await flushPromises()
    expect(registerSpy).toHaveBeenCalledWith('newbie', 'register-pass-1', '新成员')
    expect(toastSpy).toHaveBeenCalledWith('注册成功，欢迎来到拾光', 'success')
    expect(wrapper.find('.panel__head h2').text()).toBe('创建一个新账号')

    await wrapper.find('.auth-switch__btn').trigger('click')
    expect(wrapper.find('.panel__head h2').text()).toBe('欢迎回来')
    expect(wrapper.findAll('form input')).toHaveLength(2)
  })

  it('hides the registration switch when self-registration is disabled', async () => {
    vi.mocked(api).mockImplementation(async (apiPath: string) => {
      if (apiPath === '/auth/status') return { setupRequired: false, allowRegistration: false }
      return {}
    })
    const router = await makeTestRouter('/login')
    const wrapper = mount(LoginView, { global: { plugins: [pinia, router] } })
    await flushPromises()
    expect(wrapper.find('.auth-switch').exists()).toBe(false)
  })

  it('shows login failure errors and submitting state', async () => {
    const { wrapper } = await mountLogin()
    const auth = useAuthStore(pinia)
    let rejectLogin!: (e: any) => void
    const loginSpy = vi
      .spyOn(auth, 'login')
      .mockImplementationOnce(() => new Promise((_, reject) => (rejectLogin = reject)))
    const inputs = wrapper.findAll('form input')
    await inputs[0].setValue('papa')
    await inputs[1].setValue('secret')
    const submitPromise = wrapper.find('form').trigger('submit')
    await flushPromises()
    expect((wrapper.find('.form__submit').element as HTMLButtonElement).disabled).toBe(true)
    expect(wrapper.findComponent(Loader2).exists()).toBe(true)
    rejectLogin(new Error('账号或密码错误'))
    await submitPromise
    await flushPromises()
    expect(wrapper.find('.form__error').text()).toBe('账号或密码错误')
    expect((wrapper.find('.form__submit').element as HTMLButtonElement).disabled).toBe(false)

    // unknown error object
    loginSpy.mockRejectedValueOnce('oops')
    await wrapper.find('form').trigger('submit')
    await flushPromises()
    expect(wrapper.find('.form__error').text()).toBe('发生了未知错误')
  })

  it('runs the first-admin setup flow with validation', async () => {
    const { wrapper, push } = await mountLogin('/login', { setupRequired: true })
    const auth = useAuthStore(pinia)
    const ui = useUiStore(pinia)
    const setupSpy = vi.spyOn(auth, 'setup').mockResolvedValue({} as any)
    const toastSpy = vi.spyOn(ui, 'toast')

    expect(wrapper.find('.panel__head h2').text()).toBe('欢迎回家，先创建一个管理员')
    expect(wrapper.find('.panel__badge').text()).toContain('初次设置')
    expect(wrapper.findAll('form input')).toHaveLength(4)
    expect(wrapper.find('form__hint')).toBeTruthy()
    expect(wrapper.find('.form__hint').text()).toContain('所有数据都保存在你自己的服务器上')

    const [displayName, username, password, confirm] = wrapper.findAll('form input')
    await username.setValue('admin')
    await password.setValue('short')
    await confirm.setValue('short')
    await wrapper.find('form').trigger('submit')
    expect(wrapper.find('.form__error').text()).toBe('密码至少需要 8 位')

    await password.setValue('longpassword')
    await confirm.setValue('different')
    await wrapper.find('form').trigger('submit')
    expect(wrapper.find('.form__error').text()).toBe('两次输入的密码不一致')

    await confirm.setValue('longpassword')
    await displayName.setValue('  大老板  ')
    await wrapper.find('form').trigger('submit')
    await flushPromises()
    expect(setupSpy).toHaveBeenCalledWith('admin', 'longpassword', '大老板')
    expect(toastSpy).toHaveBeenCalledWith('初始化完成，欢迎来到拾光', 'success')
    expect(push).toHaveBeenCalledWith('/')

    // blank display name falls back to username
    setupSpy.mockClear()
    await displayName.setValue('   ')
    await wrapper.find('form').trigger('submit')
    await flushPromises()
    expect(setupSpy).toHaveBeenCalledWith('admin', 'longpassword', 'admin')

    // setup failure
    setupSpy.mockRejectedValueOnce(new Error('创建失败'))
    await wrapper.find('form').trigger('submit')
    await flushPromises()
    expect(wrapper.find('.form__error').text()).toBe('创建失败')
  })
})
