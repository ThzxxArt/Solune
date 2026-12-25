import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test } from '@playwright/test'

const here = path.dirname(fileURLToPath(import.meta.url))
const BASE_ROOT = process.env.E2E_BASEPATH_ROOT || `http://127.0.0.1:${process.env.E2E_BASEPATH_PORT || '8124'}`
const demoMovies = path.resolve(here, '../../demo-media/movies')

test.use({ baseURL: BASE_ROOT })

test.describe('子路径部署（SOLUNE_BASE_PATH=/solune）', () => {
  test('真实服务器：重定向、HTML 注入、清单、API、Cookie、深链接与 WebSocket', async ({
    page,
    request,
  }) => {
    test.setTimeout(120_000)
    test.skip(!fs.existsSync(demoMovies), 'demo-media/movies is required (run scripts/seed_demo.py)')

    // --- API works under the prefix; root redirects to it --------------------------------
    const status = await request.get('/solune/api/v1/auth/status')
    expect(status.ok()).toBeTruthy()
    const statusData = await status.json()
    let token = ''
    if (statusData.setupRequired) {
      const setup = await request.post('/solune/api/v1/auth/setup', {
        data: { username: 'admin', password: 'solune-admin-123', displayName: '子路径管理员' },
      })
      expect(setup.ok(), await setup.text()).toBeTruthy()
      token = (await setup.json()).accessToken
    } else {
      const login = await request.post('/solune/api/v1/auth/login', {
        data: { username: 'admin', password: 'solune-admin-123', deviceName: 'basepath-e2e' },
      })
      expect(login.ok(), await login.text()).toBeTruthy()
      token = (await login.json()).accessToken
    }
    const headers = { Authorization: `Bearer ${token}` }
    const rootRedirect = await request.get('/', { maxRedirects: 0 })
    expect(rootRedirect.status()).toBe(307)
    expect(rootRedirect.headers()['location']).toBe('/solune/')
    const adminRedirect = await request.get('/admin', { maxRedirects: 0 })
    expect(adminRedirect.status()).toBe(307)
    expect(adminRedirect.headers()['location']).toBe('/solune/admin/')

    // --- PWA manifest and public assets are rewritten under the prefix ---------------------
    const manifestResp = await request.get('/solune/manifest.webmanifest')
    expect(manifestResp.ok()).toBeTruthy()
    const manifest = await manifestResp.json()
    expect(manifest.start_url).toBe('/solune/')
    expect(manifest.scope).toBe('/solune/')
    expect(manifest.icons[0].src.startsWith('/solune/')).toBe(true)
    const favicon = await request.get('/solune/branding/favicon.svg')
    expect(favicon.ok()).toBeTruthy()
    expect((await favicon.text()).length).toBeGreaterThan(20)

    // --- SPA HTML injection for both apps ---------------------------------------------------
    const webHtml = await (await request.get('/solune/')).text()
    expect(webHtml).toContain('<base href="/solune/" />')
    expect(webHtml).toContain('"basePath": "/solune"')
    expect(webHtml).toContain('"adminPath": "/solune/admin/"')
    // PWA links must stay relative to the injected base so sub-path deployments never hit the root.
    expect(webHtml).toContain('href="./manifest.webmanifest"')
    expect(webHtml).toContain('href="./branding/favicon.svg"')
    expect(webHtml).toContain('href="./branding/icon-192.png"')
    expect(webHtml).not.toContain('href="/manifest.webmanifest"')
    const adminHtml = await (await request.get('/solune/admin/')).text()
    expect(adminHtml).toContain('<base href="/solune/admin/" />')
    expect(adminHtml).toContain('"basePath": "/solune"')

    // --- Create a movie library through prefixed API, scan it --------------------------------
    const libResp = await request.post('/solune/api/v1/admin/libraries', {
      headers,
      data: { name: '子路径电影库', kind: 'movie', paths: [{ rootPath: demoMovies }] },
    })
    expect(libResp.ok(), await libResp.text()).toBeTruthy()
    const library = (await libResp.json()).library
    const scan = await request.post(`/solune/api/v1/admin/libraries/${library.id}/scan`, {
      headers,
      data: { full: false },
    })
    expect(scan.ok(), await scan.text()).toBeTruthy()
    const jobId = (await scan.json()).jobId
    let job: any = null
    for (let i = 0; i < 150; i += 1) {
      const jobResp = await request.get(`/solune/api/v1/admin/jobs/${jobId}`, { headers })
      job = (await jobResp.json()).job
      if (['succeeded', 'failed', 'cancelled'].includes(job.status)) break
      await page.waitForTimeout(200)
    }
    expect(job?.status).toBe('succeeded')
    const itemsResp = await request.get(`/solune/api/v1/libraries/${library.id}/items?page_size=50`, { headers })
    const items = (await itemsResp.json()).items
    expect(items.length).toBeGreaterThan(0)
    const item = items[0]

    // --- Browser: assets/API requests stay under /solune; deep links work ---------------------
    const requests: string[] = []
    const badResponses: string[] = []
    page.on('request', (req) => requests.push(req.url()))
    page.on('response', (resp) => {
      if (resp.status() >= 400 && resp.url().includes('/solune/')) {
        // The login page probes /auth/status and optional refresh; ignore expected auth 401s.
        if (!resp.url().includes('/api/v1/auth/')) badResponses.push(`${resp.status()} ${resp.url()}`)
      }
    })
    await page.goto('/solune/login')
    await expect(page.locator('input[autocomplete="username"]')).toBeVisible()
    await page.locator('input[autocomplete="username"]').fill('admin')
    await page.locator('input[autocomplete="current-password"]').fill('solune-admin-123')
    await page.locator('button.form__submit').click()
    await expect(page.locator('.side-nav')).toContainText('首页')
    // Ignore expected unauthenticated 401 probes made by the login page before authentication.
    badResponses.length = 0

    // Refresh cookie path is scoped to the sub-path.
    const cookies = await page.context().cookies()
    const refresh = cookies.find((cookie) => cookie.name === 'solune_refresh')
    expect(refresh?.path).toBe('/solune/api/v1/auth')
    expect(refresh?.httpOnly).toBe(true)

    await page.goto(`/solune/browse/${library.id}`)
    await expect(page.locator('.browse__title')).toHaveText('子路径电影库')
    await expect(page.locator('.grid .pcard').first()).toBeVisible({ timeout: 15_000 })
    await expect
      .poll(() =>
        page
          .locator('.grid .pcard img')
          .first()
          .evaluate((el) => (el as HTMLImageElement).naturalWidth)
          .catch(() => 0),
      )
      .toBeGreaterThan(0)

    // Direct deep-link reload must load relative assets through the injected <base>.
    await page.goto(`/solune/item/${item.id}`)
    await expect(page.locator('.detail__title')).toContainText(item.title)
    await page.reload()
    await expect(page.locator('.detail__title')).toContainText(item.title)
    await expect(page.locator('.side-nav')).toBeVisible()

    // Admin SPA under sub-path (already authenticated via shared token storage).
    await page.goto('/solune/admin/storages')
    await expect(page.locator('.admin-shell')).toBeVisible()
    await expect(page.locator('.page-head h1')).toHaveText('存储')
    await expect(page.locator('.storage-card').filter({ hasText: '本地存储' })).toHaveCount(1)
    // Links from the admin SPA back to the user app must keep the sub-path prefix.
    const sideUserLink = await page.locator('.admin-side__link').getAttribute('href')
    expect(sideUserLink).toBe('/solune/')
    const topUserLink = await page.locator('.admin-top__link').getAttribute('href')
    expect(topUserLink).toBe('/solune/')
    // Admin login page is reachable in a fresh browser context and its back link is prefixed.
    const freshContext = await page.context().browser()!.newContext({
      baseURL: BASE_ROOT,
      viewport: { width: 1200, height: 800 },
    })
    const freshPage = await freshContext.newPage()
    await freshPage.goto('/solune/admin/login')
    await expect(freshPage.locator('.login-foot a')).toHaveAttribute('href', '/solune/')
    await freshContext.close()

    // Admin content table links to the user-side item page must keep the prefix.
    await page.goto('/solune/admin/items')
    const itemRow = page.locator('.n-data-table-tr').filter({ has: page.locator('a') }).first()
    await expect(itemRow).toBeVisible()
    await expect(itemRow.locator('a')).toHaveAttribute('href', /^\/solune\/item\//)

    expect(badResponses).toEqual([])
    const wrongOrigin = requests.filter((url) => {
      const parsed = new URL(url)
      return parsed.origin === BASE_ROOT && parsed.pathname.startsWith('/api/')
    })
    expect(wrongOrigin, 'API requests must stay under /solune/api').toEqual([])
    const wrongAssets = requests.filter((url) => {
      const parsed = new URL(url)
      return (
        parsed.origin === BASE_ROOT &&
        (parsed.pathname.startsWith('/assets/') ||
          parsed.pathname.startsWith('/admin/assets/') ||
          parsed.pathname.startsWith('/branding/'))
      )
    })
    expect(wrongAssets, 'assets must load under /solune prefix').toEqual([])

    // --- WebSocket sub-path handshake (party room) -------------------------------------------
    const ticketResp = await request.post('/solune/api/v1/ws/ticket', { headers })
    expect(ticketResp.ok()).toBeTruthy()
    const ticket = (await ticketResp.json()).ticket
    const roomResp = await request.post('/solune/api/v1/party', {
      headers,
      data: { itemId: item.id },
    })
    expect(roomResp.ok(), await roomResp.text()).toBeTruthy()
    const room = (await roomResp.json()).room
    const wsResult = await page.evaluate(
      async ({ roomId, wsTicket, prefix }) =>
        new Promise<{ ok: boolean; error?: string; roomId?: string }>((resolve) => {
          const proto = location.protocol === 'https:' ? 'wss' : 'ws'
          const ws = new WebSocket(
            `${proto}://${location.host}${prefix}/api/v1/party/${roomId}/ws?ticket=${encodeURIComponent(wsTicket)}`,
          )
          const timer = window.setTimeout(() => {
            ws.close()
            resolve({ ok: false, error: 'timeout' })
          }, 8000)
          ws.onmessage = (event) => {
            try {
              const message = JSON.parse(event.data)
              if (message.type === 'state') {
                window.clearTimeout(timer)
                ws.close()
                resolve({ ok: true, roomId: message.roomId })
              }
            } catch {
              /* ignore */
            }
          }
          ws.onerror = () => {
            window.clearTimeout(timer)
            resolve({ ok: false, error: 'socket_error' })
          }
        }),
      { roomId: room.roomId, wsTicket: ticket, prefix: '/solune' },
    )
    expect(wsResult).toMatchObject({ ok: true, roomId: room.roomId })
  })
})
