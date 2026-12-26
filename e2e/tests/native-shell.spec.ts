import fs from 'node:fs'
import http from 'node:http'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test, type BrowserContext, type Page } from '@playwright/test'
import { freezeClock, loginWeb } from './helpers'

const here = path.dirname(fileURLToPath(import.meta.url))
const shellDir = path.resolve(here, '../../native/shell')
const soluneBase = `http://127.0.0.1:${process.env.E2E_PORT || '8123'}`
const soluneBasePath = `http://127.0.0.1:${process.env.E2E_BASEPATH_PORT || '8124'}/solune`

let staticServer: http.Server
let shellBase = ''

test.beforeAll(async () => {
  const mime: Record<string, string> = {
    '.html': 'text/html; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
  }
  staticServer = http.createServer((req, res) => {
    const url = new URL(req.url || '/', 'http://127.0.0.1')
    const file = url.pathname === '/' ? 'index.html' : decodeURIComponent(url.pathname.slice(1))
    if (!/^[a-z0-9-]+\.(?:html|js|css)$/.test(file)) {
      res.statusCode = 404
      res.end('not found')
      return
    }
    const target = path.join(shellDir, file)
    if (!target.startsWith(shellDir) || !fs.existsSync(target)) {
      res.statusCode = 404
      res.end('not found')
      return
    }
    res.setHeader('Content-Type', mime[path.extname(file)] || 'application/octet-stream')
    res.setHeader('Cache-Control', 'no-store')
    res.end(fs.readFileSync(target))
  })
  await new Promise<void>((resolve) => staticServer.listen(0, '127.0.0.1', resolve))
  const address = staticServer.address()
  if (!address || typeof address === 'string') throw new Error('native shell static server did not bind')
  shellBase = `http://127.0.0.1:${address.port}`
})

test.afterAll(async () => {
  staticServer.closeAllConnections?.()
  await new Promise<void>((resolve) => staticServer.close(() => resolve()))
})

async function openSetup(page: Page, query = '?setup=1'): Promise<void> {
  await page.goto(`${shellBase}/index.html${query}`)
  await expect(page.locator('#server-url')).toBeVisible()
}

async function storedServer(context: BrowserContext): Promise<string> {
  const page = await context.newPage()
  await page.goto(`${shellBase}/index.html?setup=1`)
  const value = await page.evaluate(() => localStorage.getItem('solune.serverUrl'))
  await page.close()
  return value || ''
}

test.describe('原生壳连接设置页', () => {
  test('校验地址、拒绝无效协议与凭据、归一化子路径地址', async ({ page }) => {
    await openSetup(page)
    await expect(page.locator('#shell-version')).toContainText('v0.1.18')

    const normalized = await page.evaluate(() => {
      const api = (window as any).__soluneShell
      return [
        api.normalizeServerUrl('https://Media.Example.com/solune///'),
        api.normalizeServerUrl('HTTP://Example.com:80/'),
        api.normalizeServerUrl(''),
        api.normalizeServerUrl('javascript:alert(1)'),
        api.normalizeServerUrl('http://user:pass@example.com'),
        api.normalizeServerUrl('not a url'),
        api.normalizeServerUrl('https://Media.Example.com/solune///?x=1#frag'),
        api.normalizeServerUrl('https://example.com/a b'),
      ]
    })
    expect(normalized[0]).toMatchObject({
      ok: true,
      url: 'https://media.example.com/solune',
      origin: 'https://media.example.com',
      basePath: '/solune',
    })
    expect(normalized[1]).toMatchObject({ ok: true, url: 'http://example.com' })
    expect(normalized[2]).toMatchObject({ ok: false, code: 'empty' })
    expect(normalized[3]).toMatchObject({ ok: false, code: 'scheme' })
    expect(normalized[4]).toMatchObject({ ok: false, code: 'credentials' })
    expect(normalized[5]).toMatchObject({ ok: false, code: 'invalid' })
    expect(normalized[6]).toMatchObject({ ok: false, code: 'query' })
    expect(normalized[7]).toMatchObject({ ok: false, code: 'invalid' })

    const boundary = await page.evaluate(() => {
      const api = (window as any).__soluneShell
      return {
        emptyQuery: api.normalizeServerUrl('https://media.example.com/solune?'),
        emptyFragment: api.normalizeServerUrl('https://media.example.com/solune#'),
        newline: api.normalizeServerUrl('https://media.example.com/sol\nune'),
        control: api.normalizeServerUrl('https://media.example.com/sol\u0000une'),
      }
    })
    expect(boundary.emptyQuery).toMatchObject({ ok: false, code: 'query' })
    expect(boundary.emptyFragment).toMatchObject({ ok: false, code: 'query' })
    expect(boundary.newline).toMatchObject({ ok: false, code: 'invalid' })
    expect(boundary.control).toMatchObject({ ok: false, code: 'invalid' })

    const probeOptions = await page.evaluate(async () => {
      const api = (window as any).__soluneShell
      let captured: any = null
      await api.probeServer('https://media.example.com', {
        fetchImpl: async (_url: string, options: any) => {
          captured = options
          return {
            ok: true,
            status: 200,
            url: 'https://media.example.com/healthz',
            json: async () => ({ status: 'ok' }),
          }
        },
      })
      return captured
    })
    expect(probeOptions).toMatchObject({ method: 'GET', credentials: 'omit', cache: 'no-store' })

    const redirected = await page.evaluate(() => {
      const api = (window as any).__soluneShell
      return api.probeServer('http://secure.example.com/solune', {
        fetchImpl: async () => ({
          ok: true,
          status: 200,
          url: 'https://secure.example.com/solune/healthz?probe=1',
          json: async () => ({ status: 'ok', version: '0.1.18' }),
        }),
      })
    })
    expect(redirected).toMatchObject({ ok: true, url: 'https://secure.example.com/solune', version: '0.1.18' })

    await page.locator('#server-url').fill('ftp://example.com')
    await page.locator('#connect-form').evaluate((form) => (form as HTMLFormElement).requestSubmit())
    await expect(page.locator('#connect-status')).toContainText('只支持 http:// 或 https://')
    await expect(page.locator('#server-url')).toHaveAttribute('aria-invalid', 'true')

    await page.locator('#server-url').fill('http://user:pass@example.com')
    await page.locator('#connect-button').click()
    await expect(page.locator('#connect-status')).toContainText('不能包含账号或密码')
    expect(await storedServer(page.context())).toBe('')

    await page.locator('#server-url').fill('')
    await page.locator('#connect-button').click()
    await expect(page.locator('#connect-status')).toContainText('请输入 Solune 服务器地址')

    await page.locator('#server-url').fill('not-a-url')
    await page.locator('#connect-button').click()
    await expect(page.locator('#connect-status')).toContainText('请输入以 http:// 或 https:// 开头的有效服务器地址')
  })

  test('不可达地址探测失败后可重试，且不会保存无效地址', async ({ page }) => {
    await openSetup(page)
    await page.locator('#server-url').fill('http://127.0.0.1:1')
    await page.locator('#connect-button').click()
    await expect(page.locator('#connect-status')).toContainText(/无法连接到服务器|连接超时/, { timeout: 15_000 })
    await expect(page.locator('#retry-button')).toBeVisible()
    await expect(page.locator('#connect-button')).toBeEnabled()
    await expect(page.locator('#server-url')).not.toHaveAttribute('aria-invalid', 'true')
    expect(await storedServer(page.context())).toBe('')
    // Retry repeats the probe and keeps the form editable.
    await page.locator('#retry-button').click()
    await expect(page.locator('#connect-status')).toContainText(/无法连接到服务器|连接超时/, { timeout: 15_000 })
  })

  test('成功探测后保存地址并进入 Solune 应用，重新打开自动连接', async ({ page }) => {
    await openSetup(page)
    await page.locator('#server-url').fill(soluneBase)
    await page.locator('#connect-button').click()
    await page.waitForURL((url) => url.href.startsWith(soluneBase), { timeout: 30_000 })
    await expect(page).toHaveURL(new RegExp(`^${soluneBase.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}/(login|$)`))

    expect(await storedServer(page.context())).toBe(soluneBase)

    // Normal launch (no ?setup=1) auto-probes and enters the saved server.
    await page.goto(`${shellBase}/index.html`)
    await page.waitForURL((url) => url.href.startsWith(soluneBase), { timeout: 30_000 })
  })

  test('?setup=1 不自动连接、清除地址可恢复默认，?url= 可直接进入', async ({ page, context }) => {
    await openSetup(page)
    await page.evaluate((value) => localStorage.setItem('solune.serverUrl', value), soluneBase)

    await openSetup(page)
    await expect(page.locator('#server-url')).toHaveValue(soluneBase)
    await expect(page.locator('#saved-server')).toBeVisible()
    await expect(page.locator('#saved-server-url')).toHaveText(soluneBase)
    await expect(page.locator('#connect-status')).toContainText('正在重新配置服务器')
    await page.waitForTimeout(400)
    expect(page.url().startsWith(shellBase)).toBe(true)

    await page.locator('#clear-button').click()
    await expect(page.locator('#connect-status')).toContainText('已清除保存的服务器地址')
    await expect(page.locator('#saved-server')).toBeHidden()
    expect(await page.locator('#server-url').inputValue()).toMatch(/^http:\/\/(127\.0\.0\.1|10\.0\.2\.2):8000$/)
    expect(await storedServer(context)).toBe('')

    const queryPage = await context.newPage()
    await queryPage.goto(`${shellBase}/index.html?url=${encodeURIComponent(soluneBase)}`)
    await queryPage.waitForURL((url) => url.href.startsWith(soluneBase), { timeout: 30_000 })
    expect(await storedServer(context)).toBe(soluneBase)
    await queryPage.close()
  })

  test('已保存服务器不可达时停留在设置页并可清除/改连，子路径部署探测正确', async ({ page }) => {
    await openSetup(page)
    await page.evaluate(() => localStorage.setItem('solune.serverUrl', 'http://127.0.0.1:1'))
    await page.goto(`${shellBase}/index.html`)
    await expect(page.locator('#connect-status')).toContainText(/无法连接到服务器|连接超时/, { timeout: 15_000 })
    await expect(page.locator('#retry-button')).toBeVisible()
    await expect(page.locator('#saved-server')).toBeVisible()
    await expect(page.locator('#server-url')).toHaveValue('http://127.0.0.1:1')
    expect(page.url().startsWith(shellBase)).toBe(true)

    const probes = await page.evaluate(async (basePath) => {
      const api = (window as any).__soluneShell
      const ok = await api.probeServer(basePath)
      const wrong = await api.probeServer(basePath.replace('/solune', '/missing'))
      const html = await api.probeServer('http://127.0.0.1:9')
      return { ok, wrong, html }
    }, soluneBasePath)
    expect(probes.ok).toMatchObject({ ok: true, version: '0.1.18' })
    expect(probes.wrong.ok).toBe(false)
    expect(probes.html.ok).toBe(false)

    await page.locator('#retry-button').click()
    await expect(page.locator('#connect-status')).toContainText(/无法连接到服务器|连接超时/, { timeout: 15_000 })
    await page.locator('#clear-button').click()
    await expect(page.locator('#server-url')).not.toHaveValue('http://127.0.0.1:1')

    await page.locator('#server-url').fill(`${soluneBasePath}/`)
    await page.locator('#connect-button').click()
    await page.waitForURL((url) => url.href.startsWith(soluneBasePath), { timeout: 30_000 })
  })

  test('损坏的本地地址会回退原生桥有效地址，清除时同步通知原生桥', async ({ page }) => {
    await page.addInitScript(() => {
      ;(window as any).__nativeCalls = []
      ;(window as any).SoluneNative = {
        getLastUrl() {
          return 'https://media.example.com/solune///'
        },
        clearLastUrl() {
          ;(window as any).__nativeCalls.push(['clearLastUrl'])
        },
        openSetup() {},
      }
    })
    await openSetup(page)
    await expect(page.locator('#server-url')).toHaveValue('https://media.example.com/solune')
    await page.evaluate(() => localStorage.setItem('solune.serverUrl', 'ftp://broken-value'))
    await openSetup(page)
    await expect(page.locator('#server-url')).toHaveValue('https://media.example.com/solune')
    await page.locator('#clear-button').click()
    await expect(page.locator('#connect-status')).toContainText('已清除保存的服务器地址')
    expect(await page.evaluate(() => (window as any).__nativeCalls)).toContainEqual(['clearLastUrl'])
    expect(await storedServer(page.context())).toBe('')
  })

  test('探测覆盖 HTTP 错误、非 Solune 响应与超时，清除可中止自动连接', async ({ page }) => {
    await openSetup(page)
    const results = await page.evaluate(async () => {
      const api = (window as any).__soluneShell
      const http = await api.probeServer('https://x.example', {
        fetchImpl: async () => ({ ok: false, status: 503 }),
      })
      const notSolune = await api.probeServer('https://x.example', {
        fetchImpl: async () => ({
          ok: true,
          status: 200,
          url: 'https://x.example/healthz',
          json: async () => ({ status: 'nope' }),
        }),
      })
      const timed = await api.probeServer('https://x.example', {
        timeoutMs: 20,
        fetchImpl: (_url: string, options: any) =>
          new Promise((_, reject) => {
            options.signal.addEventListener('abort', () => {
              const error = new Error('aborted')
              error.name = 'AbortError'
              reject(error)
            })
          }),
      })
      const offlineResult = await (async () => {
        Object.defineProperty(navigator, 'onLine', { configurable: true, value: false })
        try {
          return await api.probeServer('https://x.example', {
            fetchImpl: async () => {
              throw new TypeError('Failed to fetch')
            },
          })
        } finally {
          delete (navigator as any).onLine
        }
      })()
      return { http, notSolune, timed, offline: offlineResult }
    })
    expect(results.http).toMatchObject({ ok: false, code: 'http' })
    expect(results.http.message).toContain('HTTP 503')
    expect(results.notSolune).toMatchObject({ ok: false, code: 'not_solune' })
    expect(results.timed).toMatchObject({ ok: false, code: 'timeout' })
    expect(results.offline).toMatchObject({ ok: false, code: 'offline' })

    await page.evaluate(() => localStorage.setItem('solune.serverUrl', 'https://slow.example'))
    await page.route('**/healthz?probe=*', async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 700))
      await route.fulfill({ status: 200, contentType: 'application/json', body: '{"status":"ok"}' }).catch(() => undefined)
    })
    await page.goto(`${shellBase}/index.html`)
    await expect(page.locator('#connect-button')).toBeDisabled()
    await expect(page.locator('#saved-server')).toBeVisible()
    await page.waitForTimeout(100)
    await page.locator('#clear-button').click()
    await expect(page.locator('#connect-status')).toContainText('已清除保存的服务器地址')
    await expect(page.locator('#connect-button')).toBeEnabled()
    await page.waitForTimeout(900)
    expect(page.url().startsWith(shellBase)).toBe(true)
    expect(await storedServer(page.context())).toBe('')
  })

  test('Android 默认地址与原生壳错误页窄屏可访问性', async ({ page }) => {
    await page.addInitScript(() => {
      Object.defineProperty(navigator, 'userAgent', {
        configurable: true,
        get: () => 'Mozilla/5.0 (Linux; Android 14) SoluneMobile/0.1.18 Android',
      })
    })
    await page.setViewportSize({ width: 360, height: 640 })
    await openSetup(page)
    await expect(page.locator('#server-url')).toHaveValue('http://10.0.2.2:8000')
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
    expect(overflow).toBeLessThanOrEqual(1)

    await page.goto(`${shellBase}/error.html`)
    const errorOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
    expect(errorOverflow).toBeLessThanOrEqual(1)
    await expect(page.locator('#retry-button')).toBeVisible()
    await expect(page.locator('#setup-button')).toBeVisible()
    await expect(page.locator('#error-status')).toHaveAttribute('aria-live', 'polite')
  })

  test('Tauri 注入桥在用户侧设置页显示服务器卡片并触发重配置', async ({ page }) => {
    await freezeClock(page)
    await page.addInitScript(() => {
      ;(window as any).__setupCalls = []
      ;(window as any).__SOLUNE_SHELL__ = {
        platform: 'tauri',
        version: '0.1.18',
        openSetup() {
          ;(window as any).__setupCalls.push('openSetup')
        },
      }
    })
    await loginWeb(page)
    await page.goto('/settings')
    const card = page.locator('[data-testid="native-server-card"]')
    await expect(card).toBeVisible()
    await card.getByRole('button', { name: '切换服务器' }).click()
    expect(await page.evaluate(() => (window as any).__setupCalls)).toEqual(['openSetup'])
  })

  test('原生桥接存在时调用 SoluneNative.connect 而不再进行 WebView 跳转', async ({ page }) => {
    await page.addInitScript(() => {
      ;(window as any).__nativeCalls = []
      ;(window as any).SoluneNative = {
        connect(url: string) {
          ;(window as any).__nativeCalls.push(['connect', url])
        },
        openSetup() {
          ;(window as any).__nativeCalls.push(['openSetup'])
        },
        getLastUrl() {
          return 'http://127.0.0.1:8123'
        },
        clearLastUrl() {
          ;(window as any).__nativeCalls.push(['clearLastUrl'])
        },
      }
    })
    await openSetup(page)
    // Native prefs supply the last URL when localStorage is empty.
    await expect(page.locator('#server-url')).toHaveValue('http://127.0.0.1:8123')
    await page.locator('#server-url').fill(`${soluneBase}/`)
    await page.locator('#connect-button').click()
    await expect(page.locator('#connect-status')).toContainText('正在进入')
    const calls = await page.evaluate(() => (window as any).__nativeCalls)
    expect(calls).toContainEqual(['connect', soluneBase])
    expect(page.url().startsWith(shellBase)).toBe(true)
    expect(await storedServer(page.context())).toBe(soluneBase)
  })
})

test.describe('原生壳离线错误页', () => {
  test('展示当前服务器、重试进入、切换服务器返回设置页', async ({ page }) => {
    await openSetup(page)
    await page.evaluate((value) => localStorage.setItem('solune.serverUrl', value), soluneBase)
    await page.goto(`${shellBase}/error.html`)
    await expect(page.locator('#saved-url')).toHaveText(soluneBase)
    await page.locator('#retry-button').click()
    await page.waitForURL((url) => url.href.startsWith(soluneBase), { timeout: 30_000 })

    await openSetup(page)
    await page.goto(`${shellBase}/error.html`)
    await page.locator('#setup-button').click()
    await expect(page).toHaveURL(`${shellBase}/index.html?setup=1`)
    await expect(page.locator('#server-url')).toHaveValue(soluneBase)
  })

  test('没有可重试地址时提示错误，原生桥接存在时调用 openSetup', async ({ page }) => {
    await page.goto(`${shellBase}/error.html`)
    await expect(page.locator('#saved')).toBeHidden()
    await page.locator('#retry-button').click()
    await expect(page.locator('#error-status')).toContainText('没有可重试的服务器地址')

    await page.addInitScript(() => {
      ;(window as any).__nativeCalls = []
      ;(window as any).SoluneNative = {
        connect(url: string) {
          ;(window as any).__nativeCalls.push(['connect', url])
        },
        openSetup() {
          ;(window as any).__nativeCalls.push(['openSetup'])
        },
        getLastUrl() {
          return 'https://media.example.com'
        },
      }
    })
    await page.goto(`${shellBase}/error.html`)
    await expect(page.locator('#saved-url')).toHaveText('https://media.example.com')
    await page.locator('#setup-button').click()
    expect(await page.evaluate(() => (window as any).__nativeCalls)).toContainEqual(['openSetup'])
    await page.locator('#retry-button').click()
    expect(await page.evaluate(() => (window as any).__nativeCalls)).toContainEqual([
      'connect',
      'https://media.example.com',
    ])
    expect(page.url().startsWith(shellBase)).toBe(true)
  })

  test('错误页拒绝查询串 / 片段 / 空格地址并回退原生桥有效地址', async ({ page }) => {
    await openSetup(page)
    await page.evaluate(() => localStorage.setItem('solune.serverUrl', 'https://media.example.com/solune?x=1#frag'))
    await page.addInitScript(() => {
      ;(window as any).SoluneNative = {
        getLastUrl() {
          return 'https://native.example.com/solune///'
        },
      }
    })
    await page.goto(`${shellBase}/error.html`)
    await expect(page.locator('#saved-url')).toHaveText('https://native.example.com/solune')
    await page.evaluate(() => localStorage.setItem('solune.serverUrl', 'https://media.example.com/sol une'))
    await page.reload()
    await expect(page.locator('#saved-url')).toHaveText('https://native.example.com/solune')
  })

  test('移动端窄屏无横向溢出，按钮与输入框具备可访问名称', async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 640 })
    await openSetup(page)
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
    expect(overflow).toBeLessThanOrEqual(1)
    await expect(page.locator('input#server-url')).toHaveAttribute('aria-describedby', 'connect-status')
    await expect(page.locator('button#connect-button')).toBeVisible()
    // Body uses safe-area aware padding and overflow-safe saved row.
    const padding = await page.evaluate(() => getComputedStyle(document.body).paddingLeft)
    expect(parseFloat(padding)).toBeGreaterThanOrEqual(20)
  })
})
