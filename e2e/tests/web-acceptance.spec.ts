import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test, type APIRequestContext } from '@playwright/test'
import {
  GUEST,
  apiCall,
  apiLogin,
  findItemByTitle,
  firstEpisode,
  freezeClock,
  itemDetail,
  loginAdmin,
  loginWeb,
  quiescePlayback,
} from './helpers'

const here = path.dirname(fileURLToPath(import.meta.url))
const demoMovies = path.resolve(here, '../../demo-media/movies')

async function cleanupByName(
  request: APIRequestContext,
  token: string,
  listPath: string,
  listKey: string,
  deletePath: (entry: any) => string,
  predicate: (entry: any) => boolean,
): Promise<void> {
  const headers = { Authorization: `Bearer ${token}` }
  const response = await request.get(`/api/v1${listPath}`, { headers })
  if (!response.ok()) return
  const data = await response.json()
  for (const entry of data[listKey] || []) {
    if (predicate(entry)) {
      await request.delete(`/api/v1${deletePath(entry)}`, { headers })
    }
  }
}

async function cleanupAcceptanceData(request: APIRequestContext, token: string) {
  await cleanupByName(
    request,
    token,
    '/me/collections',
    'items',
    (entry) => `/me/collections/${entry.id}`,
    (entry) => String(entry.name || '').startsWith('E2E 验收片单') || String(entry.name || '') === 'E2E 导入片单',
  )
  await cleanupByName(
    request,
    token,
    '/admin/libraries',
    'items',
    (entry) => `/admin/libraries/${entry.id}`,
    (entry) =>
      ['E2E UI 媒体库', 'E2E 受限媒体库'].includes(String(entry.name || '')),
  )
  await cleanupByName(
    request,
    token,
    '/admin/storages',
    'items',
    (entry) => `/admin/storages/${entry.id}`,
    (entry) => String(entry.name || '') === 'E2E UI 存储',
  )
  await cleanupByName(
    request,
    token,
    '/admin/users',
    'items',
    (entry) => `/admin/users/${entry.id}`,
    (entry) => ['e2eui', 'onboarde2e'].includes(String(entry.username || '')),
  )
}

test.describe('专业验收测试', () => {
  test.afterEach(async ({ request }) => {
    // Playback tests open real transcode sessions; stop them so later admin pages see a clean state.
    const session = await apiLogin(request)
    await quiescePlayback(request, session.accessToken)
  })

  test('新用户首次引导、重看引导与账号语言 / TV / 主题偏好跨设备同步', async ({
    browser,
    request,
    baseURL,
  }) => {
    test.setTimeout(120_000)
    const session = await apiLogin(request)
    const headers = { Authorization: `Bearer ${session.accessToken}` }
    await cleanupAcceptanceData(request, session.accessToken)
    const created = await apiCall<{ user: any }>(request, 'POST', '/admin/users', session.accessToken, {
      username: 'onboarde2e',
      password: 'onboard-pass-123',
      displayName: '引导测试员',
      role: 'admin',
    })
    const userId = created.user.id
    const root = baseURL || 'http://127.0.0.1:8123'

    try {
      const context = await browser.newContext({
        baseURL: root,
        viewport: { width: 1440, height: 900 },
        locale: 'zh-CN',
        reducedMotion: 'reduce',
      })
      const page = await context.newPage()
      await page.clock.setFixedTime(new Date('2026-06-18T20:00:00+08:00'))
      await page.goto('/login')
      await page.locator('input[autocomplete="username"]').fill('onboarde2e')
      await page.locator('input[autocomplete="current-password"]').fill('onboard-pass-123')
      await page.locator('button.form__submit').click()
      await expect(page).toHaveURL(/\/$/)
      await expect(page.locator('.hero, .welcome').first()).toBeVisible()

      // First login shows the 4-step interactive onboarding tour with a highlighted target.
      const tour = page.locator('[data-testid="onboarding-tour"]')
      await expect(tour).toBeVisible()
      await expect(tour).toContainText('欢迎来到拾光')
      await expect(tour).toContainText('1 / 4')
      await expect(page.locator('.solune-tour-target')).toHaveCount(1, { timeout: 4000 })
      await tour.locator('.tour__nav .btn-primary').click()
      await expect(tour).toContainText('七种媒体，一个家')
      await expect(tour).toContainText('2 / 4')
      await tour.locator('.tour__nav .btn-primary').click()
      await expect(tour).toContainText('片单与设置')
      await tour.locator('.tour__nav .btn-primary').click()
      await expect(tour).toContainText('完成引导')
      await tour.locator('.tour__nav .btn-primary').click()
      await expect(tour).toBeHidden()

      const userLogin = await request.post('/api/v1/auth/login', {
        data: { username: 'onboarde2e', password: 'onboard-pass-123', deviceName: 'acceptance' },
      })
      expect(userLogin.ok(), await userLogin.text()).toBeTruthy()
      const userToken = (await userLogin.json()).accessToken
      const me = await apiCall<{ user: any }>(request, 'GET', '/auth/me', userToken)
      expect(me.user.preferences?.onboardingDone).toBe(true)

      // Settings can replay the tour at any time, and dismissing it keeps the preference.
      await page.goto('/settings')
      await page.getByRole('button', { name: '重新查看新手引导' }).click()
      await expect(tour).toBeVisible()
      await page.keyboard.press('Escape')
      await expect(tour).toBeHidden()
      const meAfterReplay = await apiCall<{ user: any }>(request, 'GET', '/auth/me', userToken)
      expect(meAfterReplay.user.preferences?.onboardingDone).toBe(true)

      // Change account preferences, then simulate a brand-new device (empty localStorage).
      await apiCall(request, 'PATCH', '/auth/me', userToken, {
        preferences: { language: 'en', tvMode: true, theme: 'light', onboardingDone: true },
      })
      const freshContext = await browser.newContext({
        baseURL: root,
        viewport: { width: 1440, height: 900 },
        locale: 'zh-CN',
        reducedMotion: 'reduce',
      })
      const freshPage = await freshContext.newPage()
      await freshPage.clock.setFixedTime(new Date('2026-06-18T20:00:00+08:00'))
      await freshPage.goto('/login')
      await freshPage.locator('input[autocomplete="username"]').fill('onboarde2e')
      await freshPage.locator('input[autocomplete="current-password"]').fill('onboard-pass-123')
      await freshPage.locator('button.form__submit').click()
      await expect(freshPage).toHaveURL(/\/$/)
      await expect(freshPage.locator('.hero, .welcome').first()).toBeVisible()
      await expect(freshPage.locator('html')).toHaveAttribute('lang', 'en')
      await expect(freshPage.locator('html')).toHaveAttribute('data-theme', 'light')
      await expect(freshPage.locator('html')).toHaveAttribute('data-tv', 'on')
      await expect(freshPage.locator('.side-nav')).toContainText('Discover')
      await expect(freshPage.locator('.side-nav')).toContainText('History & Favorites')
      await expect(freshPage.locator('.tabbar')).toContainText('Home')
      await freshContext.close()

      // Admin console applies the same account language preference on a fresh device.
      const adminContext = await browser.newContext({
        baseURL: root,
        viewport: { width: 1440, height: 900 },
        locale: 'zh-CN',
        reducedMotion: 'reduce',
      })
      const adminPage = await adminContext.newPage()
      await adminPage.goto('/admin/login')
      await adminPage.getByPlaceholder('管理员用户名').fill('onboarde2e')
      await adminPage.getByPlaceholder('密码', { exact: true }).fill('onboard-pass-123')
      await adminPage.getByRole('button', { name: '登录', exact: true }).click()
      await expect(adminPage).toHaveURL(/\/admin\/?$/)
      await expect(adminPage.locator('.admin-shell')).toBeVisible()
      await expect(adminPage.locator('html')).toHaveAttribute('lang', 'en')
      await expect(adminPage.locator('.admin-top__title h2')).toHaveText('Overview')
      await expect(adminPage.locator('.admin-nav')).toContainText('Libraries')
      // Admin language toggle persists a new preference to the account.
      await adminPage.locator('.admin-top__actions button').filter({ hasText: '中文' }).click()
      await expect(adminPage.locator('.admin-top__title h2')).toHaveText('总览')
      await expect(adminPage.locator('html')).toHaveAttribute('lang', 'zh-CN')
      await adminContext.close()

      await context.close()
    } finally {
      await request.delete(`/api/v1/admin/users/${userId}`, { headers }).catch(() => undefined)
      await cleanupAcceptanceData(request, session.accessToken)
    }
  })

  test('家长控制：用户侧设置年龄分级后，超龄条目从搜索与详情链路隐藏', async ({ page, request }) => {
    test.setTimeout(120_000)
    await freezeClock(page)
    const adminSession = await apiLogin(request)
    const guestSession = await apiLogin(request, GUEST)
    const bullet = await findItemByTitle(request, adminSession.accessToken, 'movie', '让子弹飞')
    await apiCall(request, 'PATCH', `/admin/items/${bullet.id}`, adminSession.accessToken, { ageRating: 18 })
    try {
      await loginWeb(page, GUEST)
      await page.goto('/settings')
      await expect(page.locator('.parental-options')).toBeVisible()
      await expect(page.locator('.parental-option')).toHaveCount(5)
      await page.locator('.parental-option').filter({ hasText: '12 岁及以上' }).click()
      await expect(page.locator('.parental-option').filter({ hasText: '12 岁及以上' })).toHaveClass(/active/)
      const me = await apiCall<{ user: any }>(request, 'GET', '/auth/me', guestSession.accessToken)
      expect(me.user.preferences?.parentalMaxAge).toBe(12)

      await page.goto('/search?q=' + encodeURIComponent('让子弹飞'))
      await expect(page.locator('.search-head__title')).toContainText('让子弹飞')
      await expect(page.locator('.search-grid .pcard').filter({ hasText: '让子弹飞' })).toHaveCount(0)
      await page.goto(`/item/${bullet.id}`)
      await expect(page.locator('.detail__error')).toBeVisible()
      await expect(page.locator('.detail__error')).toContainText('没有找到这部作品')

      await page.goto('/settings')
      await page.locator('.parental-option').filter({ hasText: '不限制' }).click()
      await expect(page.locator('.parental-option').filter({ hasText: '不限制' })).toHaveClass(/active/)
      const meAfter = await apiCall<{ user: any }>(request, 'GET', '/auth/me', guestSession.accessToken)
      expect(meAfter.user.preferences?.parentalMaxAge).toBe(0)
    } finally {
      await apiCall(request, 'PATCH', `/admin/items/${bullet.id}`, adminSession.accessToken, { ageRating: 0 })
      await apiCall(request, 'PATCH', '/auth/me', guestSession.accessToken, { preferences: { parentalMaxAge: 0 } })
    }
  })

  test('曲目 / 照片详情与投屏暂停、恢复、停止闭环', async ({ page, request }) => {
    test.setTimeout(180_000)
    await freezeClock(page)
    const session = await apiLogin(request)
    const album = await findItemByTitle(request, session.accessToken, 'music', '夜航')
    const albumDetail = await itemDetail(request, session.accessToken, album.id)
    const track = albumDetail.children[0]
    const photoAlbum = await findItemByTitle(request, session.accessToken, 'photo', '2024 京都之行')
    const photoDetail = await itemDetail(request, session.accessToken, photoAlbum.id)
    const photo = photoDetail.children.find((child: any) => child.poster) || photoDetail.children[0]
    const bullet = await findItemByTitle(request, session.accessToken, 'movie', '让子弹飞')
    const castActions: any[] = []
    await page.route(/\/api\/v1\/cast\/devices/, (route) =>
      route.fulfill({ json: { items: [{ id: 'fake-tv', name: '客厅电视' }], total: 1 } }),
    )
    await page.route(/\/api\/v1\/cast\/play$/, (route) => route.fulfill({ json: { ok: true } }))
    await page.route(/\/api\/v1\/cast\/control$/, (route) => {
      castActions.push(JSON.parse(route.request().postData() || '{}'))
      return route.fulfill({ json: { ok: true } })
    })

    await loginWeb(page)
    await page.goto(`/item/${track.id}`)
    await expect(page.locator('.detail__title')).toHaveText(track.title)
    await expect(page.locator('.detail__play')).toBeVisible()
    await expect(page.locator('body')).not.toContainText('这张专辑还没有曲目')
    await page.locator('.detail__play').click()
    await expect(page.locator('.mbar')).toContainText(track.title)
    await page.getByRole('button', { name: '关闭播放器' }).first().click()

    await page.goto(`/item/${photo.id}`)
    await expect(page.locator('.detail__play')).toContainText('查看原图')
    await expect(page.locator('.photo-grid')).toHaveCount(0)
    await page.locator('.detail__play').click()
    await expect(page.locator('.lightbox')).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(page.locator('.lightbox')).toBeHidden()

    await page.goto(`/play/${bullet.id}`)
    await expect(page.locator('.art-video')).toBeVisible({ timeout: 30_000 })
    await page.evaluate(() => {
      const video = document.querySelector('video') as HTMLVideoElement | null
      video?.pause()
    })
    await page.mouse.move(720, 450)
    await page.locator('[aria-label="投屏"]').click()
    await expect(page.locator('.cast-list li').filter({ hasText: '客厅电视' })).toBeVisible()
    await page.locator('.cast-list li button').click()
    await expect(page.locator('.toast').filter({ hasText: '已投屏到「客厅电视」' })).toBeVisible()
    await page.locator('[aria-label="投屏"]').click()
    await expect(page.locator('.cast-menu')).toContainText('正在投屏到「客厅电视」')
    await page.locator('.cast-active button').filter({ hasText: '暂停' }).click()
    await expect(page.locator('.cast-active button').filter({ hasText: '继续播放' })).toBeVisible()
    await page.locator('.cast-active button').filter({ hasText: '继续播放' }).click()
    await page.locator('.cast-active button').filter({ hasText: '停止投屏' }).click()
    await expect(page.locator('.cast-active')).toHaveCount(0)
    expect(castActions).toEqual([
      { deviceId: 'fake-tv', action: 'pause' },
      { deviceId: 'fake-tv', action: 'play' },
      { deviceId: 'fake-tv', action: 'stop' },
    ])
  })

  test('片单完整链路：编辑信息、播放队列、导出 / 导入、分享海报模板与导出文件', async ({
    page,
    request,
  }) => {
    test.setTimeout(120_000)
    await freezeClock(page)
    const session = await apiLogin(request)
    const headers = { Authorization: `Bearer ${session.accessToken}` }
    await cleanupAcceptanceData(request, session.accessToken)
    const bullet = await findItemByTitle(request, session.accessToken, 'movie', '让子弹飞')
    const spirited = await findItemByTitle(request, session.accessToken, 'movie', '千与千寻')
    const created = await apiCall<{ collection: any }>(request, 'POST', '/me/collections', session.accessToken, {
      name: 'E2E 验收片单',
      description: '验收片单初始描述',
    })
    const collectionId = created.collection.id
    for (const item of [bullet, spirited]) {
      await apiCall(request, 'POST', `/me/collections/${collectionId}/items`, session.accessToken, {
        itemId: item.id,
      })
    }

    try {
      await loginWeb(page)
      await page.goto(`/collections/${collectionId}`)
      await expect(page.locator('.collection-hero h1')).toHaveText('E2E 验收片单')

      // Edit name and description inline.
      await page.getByRole('button', { name: '编辑信息' }).click()
      const form = page.locator('.meta-edit__form')
      await expect(form).toBeVisible()
      await form.locator('input').nth(0).fill('E2E 验收片单·已编辑')
      await form.locator('input').nth(1).fill('验收片单更新后的描述')
      await form.getByRole('button', { name: '保存' }).click()
      await expect(page.locator('.collection-hero h1')).toHaveText('E2E 验收片单·已编辑')
      await expect(page.locator('.collection-hero__desc')).toHaveText('验收片单更新后的描述')
      await page.reload()
      await expect(page.locator('.collection-hero h1')).toHaveText('E2E 验收片单·已编辑')

      // Play all starts a real collection queue; "next item" advances to the second movie.
      await page.locator('.collection-hero__actions .btn-primary').click()
      await expect(page).toHaveURL(new RegExp(`/play/${bullet.id}\\?collection=${collectionId}`))
      await expect(page.locator('.art-video')).toBeVisible({ timeout: 30_000 })
      await page.evaluate(() => {
        const video = document.querySelector('video') as HTMLVideoElement | null
        video?.pause()
      })
      await page.mouse.move(720, 450)
      const nextButton = page.locator('.player-pill--next')
      await expect(nextButton).toBeVisible()
      await expect(nextButton).toHaveAttribute('aria-label', '下一项')
      await expect(page.locator('.player-hint__next')).toContainText('下一项：千与千寻')
      await nextButton.click()
      await expect(page).toHaveURL(new RegExp(`/play/${spirited.id}\\?collection=${collectionId}`))
      await expect(page.locator('.art-video')).toBeVisible({ timeout: 30_000 })
      await page.evaluate(() => {
        const video = document.querySelector('video') as HTMLVideoElement | null
        video?.pause()
      })

      // Share poster: switch template + accent and verify the generated image URL.
      await page.goto(`/item/${bullet.id}`)
      await page.getByRole('button', { name: '分享海报' }).click()
      const posterModal = page.locator('.poster-modal')
      await expect(posterModal).toBeVisible()
      await expect(posterModal.locator('.poster-template')).toHaveCount(4)
      await posterModal.getByRole('button', { name: '极光渐变' }).click()
      await posterModal.getByRole('button', { name: '强调色 #5B8CFF' }).click()
      const posterImg = posterModal.locator('.poster-preview img')
      await expect(posterImg).toHaveAttribute('src', /template=aurora/)
      await expect(posterImg).toHaveAttribute('src', /accent=%235B8CFF/)
      await expect
        .poll(() => posterImg.evaluate((el) => (el as HTMLImageElement).naturalWidth))
        .toBeGreaterThan(0)
      await posterModal.locator('.poster-actions button').click()
      await expect(posterModal).toBeHidden()

      // Export downloads a JSON file with the portable format.
      await page.goto(`/collections/${collectionId}`)
      const downloadPromise = page.waitForEvent('download')
      await page.getByRole('button', { name: '导出 JSON' }).click()
      const download = await downloadPromise
      expect(download.suggestedFilename()).toContain('E2E 验收片单·已编辑')
      expect(download.suggestedFilename().endsWith('.solune.json')).toBeTruthy()
      const downloadPath = test.info().outputPath('exported.solune.json')
      await download.saveAs(downloadPath)
      const exported = JSON.parse(fs.readFileSync(downloadPath, 'utf8'))
      expect(exported.format).toBe('solune.collection')
      expect(exported.items.map((entry: any) => entry.title)).toEqual(['让子弹飞', '千与千寻'])

      // Import a collection from a JSON file using the real file input.
      await page.goto('/collections')
      const payload = JSON.stringify({
        format: 'solune.collection',
        version: 1,
        name: 'E2E 导入片单',
        description: '通过上传文件导入',
        items: [{ title: '让子弹飞', kind: 'movie', year: 2010 }],
      })
      await page.locator('input[type="file"]').setInputFiles({
        name: 'e2e-import.solune.json',
        mimeType: 'application/json',
        buffer: Buffer.from(payload, 'utf8'),
      })
      await expect(page.locator('.toast').filter({ hasText: '已导入片单' })).toBeVisible()
      const importedCard = page.locator('.collection-card').filter({ hasText: 'E2E 导入片单' })
      await expect(importedCard).toBeVisible()
      await expect(importedCard).toContainText('1 部')
      await expect(importedCard).toContainText('通过上传文件导入')
    } finally {
      await cleanupAcceptanceData(request, session.accessToken)
    }
  })

  test('播放器：画质档位切换与 TV 遥控器媒体键映射', async ({ page, request }) => {
    test.setTimeout(120_000)
    await freezeClock(page)
    const session = await apiLogin(request)
    const { season } = await firstEpisode(request, session.accessToken, '漫长的季节', 1)
    const episode1 = season.children[0]
    const episode2 = season.children[1]
    await loginWeb(page)

    await page.goto(`/play/${episode1.id}`)
    await expect(page.locator('.art-video')).toBeVisible({ timeout: 30_000 })
    await page.evaluate(() => {
      const video = document.querySelector('video') as HTMLVideoElement | null
      video?.pause()
    })
    await page.mouse.move(720, 450)

    // Quality selector lists backend profiles and reloads playback with the chosen profile.
    await page.locator('.player-pill').filter({ hasText: '播放信息' }).click()
    const info = page.locator('.player-info')
    await expect(info).toBeVisible()
    const quality = info.getByLabel('转码画质')
    await expect(quality.locator('option')).toHaveCount(4)
    const decideWithQuality = page.waitForRequest(
      (req) =>
        req.url().includes('/api/v1/playback/decide') &&
        (req.postData() || '').includes('"quality":"720p"'),
    )
    await quality.selectOption('720p')
    await decideWithQuality
    await expect(page.locator('.art-video')).toBeVisible({ timeout: 30_000 })
    await page.evaluate(() => {
      const video = document.querySelector('video') as HTMLVideoElement | null
      video?.pause()
    })

    // TV remote standard keys: play/pause toggles playback and next advances episodes.
    await page.goto(`/play/${episode1.id}?tv=1`)
    await expect(page.locator('html')).toHaveAttribute('data-tv', 'on')
    await expect(page.locator('.art-video')).toBeVisible({ timeout: 30_000 })
    await page.waitForFunction(() => {
      const video = document.querySelector('video')
      return !!video && video.readyState >= 1 && Number.isFinite(video.duration) && video.duration > 0
    })
    await page.evaluate(() => {
      const video = document.querySelector('video') as HTMLVideoElement
      video.pause()
    })
    await page.evaluate(() => {
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'MediaPlayPause', bubbles: true }))
    })
    await expect
      .poll(() => page.evaluate(() => (document.querySelector('video') as HTMLVideoElement).paused))
      .toBe(false)
    await page.evaluate(() => {
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'MediaPlayPause', bubbles: true }))
    })
    await expect
      .poll(() => page.evaluate(() => (document.querySelector('video') as HTMLVideoElement).paused))
      .toBe(true)
    await page.evaluate(() => {
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'MediaTrackNext', bubbles: true }))
    })
    await expect(page).toHaveURL(new RegExp(`/play/${episode2.id}`))
    await expect(page.locator('.art-video')).toBeVisible({ timeout: 30_000 })
  })

  test('管理后台：媒体库 / 存储 / 用户 / 插件配置的真实创建、编辑与删除', async ({
    page,
    request,
  }) => {
    test.setTimeout(180_000)
    await freezeClock(page)
    const session = await apiLogin(request)
    const guestSession = await apiLogin(request, GUEST)
    await cleanupAcceptanceData(request, session.accessToken)
    const pluginsBefore = await apiCall<{ items: any[] }>(request, 'GET', '/admin/plugins', session.accessToken)
    const bangumiBefore = pluginsBefore.items.find((entry) => entry.id === 'metadata.bangumi')?.config || {}

    try {
      await loginAdmin(page)

      // ---- Libraries: create + auto scan + delete -----------------------------------------
      await page.locator('.admin-nav__item').filter({ hasText: '媒体库' }).click()
      await page.getByRole('button', { name: '新建媒体库' }).click()
      const libraryModal = page.locator('.n-modal')
      await expect(libraryModal).toContainText('新建媒体库')
      await libraryModal.locator('input').nth(0).fill('E2E UI 媒体库')
      await libraryModal.getByPlaceholder(/mnt\/media\/movies/).fill(demoMovies)
      await libraryModal.getByPlaceholder(/排除目录/).fill('cache, @eaDir')
      await libraryModal.getByRole('button', { name: '创建并扫描' }).click()
      await expect(page.locator('.n-message').filter({ hasText: '媒体库已创建' }).last()).toBeVisible()
      await expect(libraryModal).toBeHidden()
      const libraryCard = page.locator('.lib-card').filter({ hasText: 'E2E UI 媒体库' })
      await expect(libraryCard).toBeVisible()
      const createdLibraries = await apiCall<{ items: any[] }>(request, 'GET', '/admin/libraries', session.accessToken)
      const createdLibrary = createdLibraries.items.find((entry) => entry.name === 'E2E UI 媒体库')
      expect(createdLibrary?.paths?.[0]?.exclude).toEqual(['cache', '@eaDir'])
      // Wait for the automatic first scan to finish before deleting.
      await expect(libraryCard.locator('.lib-card__scan')).toHaveCount(0, { timeout: 60_000 })
      await libraryCard.getByRole('button', { name: '删除' }).click()
      await page.locator('.n-popconfirm').getByRole('button', { name: /确定|确认/ }).click()
      await expect(libraryCard).toHaveCount(0)

      // ---- Restricted library: pick a whitelist user from the real user list ----------
      await page.getByRole('button', { name: '新建媒体库' }).click()
      const restrictedModal = page.locator('.n-modal')
      await expect(restrictedModal).toContainText('新建媒体库')
      await restrictedModal.locator('input').nth(0).fill('E2E 受限媒体库')
      await restrictedModal.locator('.n-select').nth(1).click()
      await page.locator('.n-base-select-option').filter({ hasText: '受限' }).click()
      const allowedSelect = restrictedModal.locator('.n-select').nth(2)
      await allowedSelect.click()
      const guestOption = page.locator('.n-base-select-option').filter({ hasText: '访客小林' }).first()
      await expect(guestOption).toBeVisible()
      await guestOption.click()
      await restrictedModal.locator('.n-card-header').click()
      await restrictedModal.getByPlaceholder(/mnt\/media\/movies/).fill(demoMovies)
      await restrictedModal.getByRole('button', { name: '创建并扫描' }).click()
      await expect(page.locator('.n-message').filter({ hasText: '媒体库已创建' }).last()).toBeVisible()
      await expect(restrictedModal).toBeHidden()
      const restrictedCard = page.locator('.lib-card').filter({ hasText: 'E2E 受限媒体库' })
      await expect(restrictedCard).toBeVisible()
      await expect(restrictedCard.locator('.lib-card__scan')).toHaveCount(0, { timeout: 60_000 })
      const adminLibraries = await apiCall<{ items: any[] }>(
        request,
        'GET',
        '/admin/libraries',
        session.accessToken,
      )
      const restrictedLibrary = adminLibraries.items.find((entry) => entry.name === 'E2E 受限媒体库')
      expect(restrictedLibrary?.visibility).toBe('restricted')
      expect(restrictedLibrary?.allowedUserIds).toContain(guestSession.user.id)
      await restrictedCard.getByRole('button', { name: '删除' }).click()
      await page.locator('.n-popconfirm').getByRole('button', { name: /确定|确认/ }).click()
      await expect(restrictedCard).toHaveCount(0)

      // ---- Storages: create WebDAV via UI + delete ----------------------------------------
      await page.locator('.admin-nav__item').filter({ hasText: '存储' }).click()
      await page.getByRole('button', { name: '新增存储' }).click()
      const storageModal = page.locator('.n-modal')
      await expect(storageModal).toContainText('新增存储')
      await storageModal.locator('input').nth(0).fill('E2E UI 存储')
      await expect(storageModal).toContainText('WebDAV 地址')
      await storageModal.getByPlaceholder(/https:\/\/dav\.example\.com/).fill('https://dav.example.test/ui')
      await storageModal.getByRole('button', { name: '创建存储' }).click()
      await expect(page.locator('.n-message').filter({ hasText: '存储已创建' })).toBeVisible()
      await expect(storageModal).toBeHidden()
      const storageCard = page.locator('.storage-card').filter({ hasText: 'E2E UI 存储' })
      await expect(storageCard).toBeVisible()
      await expect(storageCard).toContainText('https://dav.example.test/ui')
      await storageCard.getByRole('button', { name: '删除' }).click()
      await page.locator('.n-popconfirm').getByRole('button', { name: /确定|确认/ }).click()
      await expect(storageCard).toHaveCount(0)

      // ---- Users: create, edit/reset/disable, verify login rejection, delete --------------
      await page.locator('.admin-nav__item').filter({ hasText: '用户' }).click()
      await page.getByRole('button', { name: '新建用户' }).click()
      const userModal = page.locator('.n-modal')
      await userModal.getByPlaceholder('3–32 位字母、数字、下划线').fill('e2eui')
      await userModal.getByPlaceholder('可选').fill('界面测试用户')
      await userModal.getByPlaceholder('至少 8 位').fill('e2e-pass-12345')
      await userModal.getByRole('button', { name: '创建用户' }).click()
      await expect(userModal).toBeHidden()
      const userRow = page.locator('.n-data-table-tr').filter({ hasText: '@e2eui' })
      await expect(userRow).toBeVisible()
      await userRow.getByRole('button', { name: '编辑' }).click()
      await expect(userModal).toContainText('编辑用户')
      await userModal.getByPlaceholder('可选').fill('界面测试用户2')
      await userModal.getByPlaceholder('至少 8 位').fill('e2e-new-pass-12345')
      await userModal.locator('.n-switch').click()
      await userModal.getByRole('button', { name: '保存修改' }).click()
      await expect(userModal).toBeHidden()
      await expect(userRow).toContainText('界面测试用户2')
      await expect(userRow).toContainText('已禁用')
      const disabledLogin = await request.post('/api/v1/auth/login', {
        data: { username: 'e2eui', password: 'e2e-new-pass-12345' },
      })
      expect(disabledLogin.status()).toBe(403)
      await userRow.getByRole('button', { name: '编辑' }).click()
      await userModal.locator('.n-switch').click()
      await userModal.getByRole('button', { name: '保存修改' }).click()
      await expect(userModal).toBeHidden()
      await expect(userRow).toContainText('正常')
      const enabledLogin = await request.post('/api/v1/auth/login', {
        data: { username: 'e2eui', password: 'e2e-new-pass-12345' },
      })
      expect(enabledLogin.ok(), await enabledLogin.text()).toBeTruthy()
      await userRow.getByRole('button', { name: '删除' }).click()
      await page.locator('.n-popconfirm').getByRole('button', { name: /确定|确认/ }).click()
      await expect(userRow).toHaveCount(0)

      // ---- Plugins: save configuration via drawer, verify hot restart + API state ---------
      await page.locator('.admin-nav__item').filter({ hasText: '插件中心' }).click()
      const bangumiCard = page.locator('.plugin-card').filter({ hasText: 'Bangumi' }).first()
      await expect(bangumiCard).toBeVisible()
      const openDrawer = async () => {
        await bangumiCard.getByRole('button', { name: '配置' }).click()
        const drawer = page.locator('.n-drawer')
        await expect(drawer).toBeVisible()
        return drawer
      }
      let drawer = await openDrawer()
      await expect(drawer.locator('.n-switch')).not.toHaveClass(/n-switch--active/)
      await drawer.locator('.n-switch').click()
      await expect(drawer.locator('.n-switch')).toHaveClass(/n-switch--active/)
      await drawer.getByRole('button', { name: '保存配置' }).click()
      await expect(page.locator('.n-message').filter({ hasText: '配置已保存' })).toBeVisible()
      await expect(drawer).toBeHidden()
      const pluginsAfter = await apiCall<{ items: any[] }>(request, 'GET', '/admin/plugins', session.accessToken)
      expect(pluginsAfter.items.find((entry) => entry.id === 'metadata.bangumi')?.config?.enabled).toBe(true)
      drawer = await openDrawer()
      await drawer.locator('.n-switch').click()
      await drawer.getByRole('button', { name: '保存配置' }).click()
      await expect(drawer).toBeHidden()
      const pluginsRestored = await apiCall<{ items: any[] }>(
        request,
        'GET',
        '/admin/plugins',
        session.accessToken,
      )
      expect(pluginsRestored.items.find((entry) => entry.id === 'metadata.bangumi')?.config?.enabled).toBe(false)
    } finally {
      await request.put(`/api/v1/admin/plugins/metadata.bangumi/config`, {
        headers: { Authorization: `Bearer ${session.accessToken}` },
        data: { config: bangumiBefore },
      })
      await cleanupAcceptanceData(request, session.accessToken)
    }
  })
})
