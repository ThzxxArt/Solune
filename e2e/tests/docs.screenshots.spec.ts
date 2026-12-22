import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test, type Page } from '@playwright/test'
import {
  GUEST,
  apiCall,
  apiLogin,
  findCollection,
  findItemByTitle,
  findLibraryByKind,
  firstEpisode,
  freezeClock,
  freezeVideos,
  loginAdmin,
  loginWeb,
  resetSeededProgress,
} from './helpers'

const DOCS_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../docs/screenshots')

async function settle(page: Page, wait = 600): Promise<void> {
  await page.waitForLoadState('networkidle').catch(() => undefined)
  await page.waitForTimeout(wait)
}

async function prepareFull(page: Page): Promise<void> {
  await settle(page, 400)
  await page.evaluate(async () => {
    const step = Math.max(300, Math.round(window.innerHeight * 0.75))
    for (let y = 0; y < document.body.scrollHeight; y += step) {
      window.scrollTo(0, y)
      await new Promise((resolve) => window.setTimeout(resolve, 90))
    }
    window.scrollTo(0, 0)
    await new Promise((resolve) => window.setTimeout(resolve, 200))
    const images = Array.from(document.querySelectorAll('img'))
    await Promise.all(
      images.map((image) =>
        image.complete
          ? Promise.resolve()
          : new Promise<void>((resolve) => {
              image.addEventListener('load', () => resolve(), { once: true })
              image.addEventListener('error', () => resolve(), { once: true })
              window.setTimeout(resolve, 1200)
            }),
      ),
    )
  })
  await page.waitForTimeout(450)
}

async function snap(page: Page, name: string, options: { fullPage?: boolean } = {}): Promise<void> {
  await page.screenshot({
    path: path.join(DOCS_DIR, name),
    type: 'jpeg',
    quality: 88,
    fullPage: options.fullPage ?? false,
    animations: 'disabled',
    caret: 'hide',
  })
}

async function waitForVideoReady(page: Page): Promise<void> {
  await expect(page.locator('.art-video')).toBeVisible({ timeout: 30_000 })
  await page.waitForFunction(
    () => {
      const video = document.querySelector('video')
      return !!video && video.readyState >= 1 && Number.isFinite(video.duration) && video.duration > 0
    },
    undefined,
    { timeout: 30_000 },
  )
}

async function seekAndPause(page: Page, time: number): Promise<void> {
  await page.evaluate(async (target) => {
    const video = document.querySelector('video') as HTMLVideoElement | null
    if (!video) return
    video.pause()
    await new Promise<void>((resolve) => {
      let done = false
      const finish = () => {
        if (done) return
        done = true
        resolve()
      }
      video.addEventListener('seeked', finish, { once: true })
      try {
        video.currentTime = target
      } catch {
        finish()
      }
      window.setTimeout(finish, 600)
    })
    video.pause()
  }, time)
  await page.waitForTimeout(450)
}

test.beforeEach(async ({ request }) => {
  test.skip(process.env.E2E_DOCS !== '1', 'docs screenshot generation runs with E2E_DOCS=1')
  const session = await apiLogin(request)
  await resetSeededProgress(request, session.accessToken)
})

test('生成文档截图 · 用户侧桌面端', async ({ page, request, browser, baseURL }) => {
  const session = await apiLogin(request)
  const movieLibrary = await findLibraryByKind(request, session.accessToken, 'movie')
  const bullet = await findItemByTitle(request, session.accessToken, 'movie', '让子弹飞')
  const album = await findItemByTitle(request, session.accessToken, 'music', '夜航')
  const photoAlbum = await findItemByTitle(request, session.accessToken, 'photo', '2024 京都之行')
  const collection = await findCollection(request, session.accessToken, '周末重温')

  await freezeClock(page)
  await page.goto('/login')
  await settle(page, 700)
  await snap(page, '01-login.jpg')

  await loginWeb(page)
  await expect(page.locator('.hero')).toBeVisible()
  await prepareFull(page)
  await snap(page, '02-home.jpg')
  await snap(page, '02b-home-full.jpg', { fullPage: true })

  await page.goto(`/browse/${movieLibrary.id}`)
  await expect(page.locator('.grid .pcard').first()).toBeVisible()
  await prepareFull(page)
  await snap(page, '03-browse.jpg')

  await page.goto(`/item/${bullet.id}`)
  await expect(page.locator('.detail__title')).toHaveText('让子弹飞')
  await prepareFull(page)
  await snap(page, '04-detail.jpg')
  await snap(page, '04b-detail-full.jpg', { fullPage: true })

  await page.getByRole('button', { name: '加入片单' }).click()
  await expect(page.locator('.modal-card')).toBeVisible()
  await settle(page, 450)
  await snap(page, '23-add-to-collection.jpg')
  await page.getByRole('button', { name: '关闭' }).click()
  await expect(page.locator('.modal-card')).toBeHidden()

  await page.getByRole('button', { name: '分享海报' }).click()
  const posterModal = page.locator('.poster-modal')
  await expect(posterModal).toBeVisible()
  await expect
    .poll(() => posterModal.locator('.poster-preview img').evaluate((el) => (el as HTMLImageElement).naturalWidth))
    .toBeGreaterThan(0)
  await settle(page, 400)
  await snap(page, '26-share-poster.jpg')
  await posterModal.locator('.poster-template').filter({ hasText: '影院银幕' }).click()
  await expect
    .poll(() => posterModal.locator('.poster-preview img').evaluate((el) => (el as HTMLImageElement).naturalWidth))
    .toBeGreaterThan(0)
  await settle(page, 400)
  await snap(page, '29-share-poster-cinema.jpg')
  await posterModal.locator('.poster-actions button').click()
  await expect(posterModal).toBeHidden()

  const { episode } = await firstEpisode(request, session.accessToken, '漫长的季节', 1)
  await page.goto(`/play/${episode.id}`)
  await waitForVideoReady(page)
  await seekAndPause(page, 2)
  await page.mouse.move(720, 450)
  await expect(page.locator('.player-skip')).toBeVisible({ timeout: 6000 })
  await settle(page, 350)
  await snap(page, '05-player.jpg')

  await page.locator('.player-pill').filter({ hasText: '播放信息' }).click()
  await expect(page.locator('.player-info')).toBeVisible()
  await settle(page, 300)
  await snap(page, '06-player-info.jpg')
  await page.locator('.player-info').getByRole('button', { name: '关闭' }).click()

  await page.locator('.player-pill').filter({ hasText: '跳过' }).click()
  await expect(page.locator('.player-menu--wide')).toBeVisible()
  await settle(page, 300)
  await snap(page, '25-player-skip-menu.jpg')
  await page.locator('.player-pill').filter({ hasText: '跳过' }).click()

  await page.goto('/music')
  await expect(page.locator('.music-grid .pcard').first()).toBeVisible()
  await prepareFull(page)
  await snap(page, '07-music.jpg')

  await page.goto(`/item/${album.id}`)
  await expect(page.locator('.tracks .track')).toHaveCount(3)
  await prepareFull(page)
  await snap(page, '08-album.jpg')
  await page.locator('.tracks .track').first().click()
  const bar = page.getByRole('region', { name: '音乐播放器' })
  await expect(bar).toBeVisible()
  await bar.locator('.mbar__btn[title="播放队列"]').click()
  await expect(page.getByRole('dialog', { name: '正在播放' })).toBeVisible()
  await settle(page, 500)
  await snap(page, '09-now-playing.jpg')
  await page.getByRole('dialog', { name: '正在播放' }).getByRole('button', { name: '收起' }).click()
  await bar.getByRole('button', { name: '关闭播放器' }).click()
  await expect(bar).toBeHidden()

  await page.goto('/photos')
  await expect(page.locator('.album-card')).toHaveCount(2)
  await prepareFull(page)
  await snap(page, '10-photos.jpg')

  await page.goto(`/item/${photoAlbum.id}`)
  await expect(page.locator('.photo-cell')).toHaveCount(6)
  await prepareFull(page)
  await snap(page, '10b-photo-album.jpg')
  await page.locator('.photo-cell').first().click()
  await expect(page.getByRole('dialog', { name: '图片查看器' })).toBeVisible()
  await settle(page, 700)
  await snap(page, '11-lightbox.jpg')
  await page.keyboard.press('Escape')

  await page.goto('/shorts')
  await expect(page.locator('.shorts-video')).toBeVisible({ timeout: 20_000 })
  await freezeVideos(page, 0)
  await settle(page, 500)
  await snap(page, '12-shorts.jpg')

  await page.goto('/search?q=' + encodeURIComponent('让子弹飞'))
  await expect(page.locator('.search-grid .pcard').first()).toBeVisible()
  await prepareFull(page)
  await snap(page, '13-search.jpg')

  await page.locator('.ai-chip').click()
  const searchInput = page.getByLabel('搜索关键词')
  await searchInput.fill('想找 2019 年之后的科幻电视剧')
  await searchInput.press('Enter')
  await expect(page.locator('.search-ai-result')).toBeVisible()
  await expect(page.locator('.search-grid .pcard').first()).toBeVisible()
  await settle(page, 500)
  await snap(page, '27-search-ai.jpg')

  await page.goto('/me')
  await expect(page.locator('.h-card').first()).toBeVisible()
  await prepareFull(page)
  await snap(page, '14-my.jpg')

  await page.goto('/collections')
  await expect(page.locator('.collection-card')).toHaveCount(3)
  await prepareFull(page)
  await snap(page, '15-collections.jpg')

  await page.goto(`/collections/${collection.id}`)
  await expect(page.locator('.collection-item')).toHaveCount(3)
  await prepareFull(page)
  await snap(page, '16-collection-detail.jpg')

  // Public shared collection page (anonymous context).
  const shared = await apiCall<{ sharePath: string }>(
    request,
    'POST',
    `/me/collections/${collection.id}/share`,
    session.accessToken,
  )
  const anonContext = await browser.newContext({
    baseURL: baseURL || 'http://127.0.0.1:8123',
    viewport: { width: 1440, height: 900 },
    locale: 'zh-CN',
    reducedMotion: 'reduce',
  })
  const anonPage = await anonContext.newPage()
  await freezeClock(anonPage)
  await anonPage.goto(shared.sharePath)
  await expect(anonPage.locator('.shared-hero h1')).toHaveText('周末重温')
  await expect(anonPage.locator('.shared-grid .pcard')).toHaveCount(3)
  await prepareFull(anonPage)
  await snap(anonPage, '28-shared-collection.jpg')
  await anonContext.close()
  await apiCall(request, 'DELETE', `/me/collections/${collection.id}/share`, session.accessToken)

  await page.goto('/settings')
  await expect(page.locator('.theme-option')).toHaveCount(2)
  await settle(page, 500)
  await snap(page, '17-settings.jpg')

  await page.evaluate(() => localStorage.setItem('solune.theme', 'light'))
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await expect(page.locator('.theme-option')).toHaveCount(2)
  await settle(page, 500)
  await snap(page, '18-settings-light.jpg')

  await page.goto('/')
  await expect(page.locator('.hero')).toBeVisible()
  await prepareFull(page)
  await snap(page, '19-home-light.jpg')

  // English UI showcase (opt-in locale stored in localStorage).
  await page.evaluate(() => localStorage.setItem('solune.locale', 'en'))
  await page.goto('/')
  await expect(page.locator('html')).toHaveAttribute('lang', 'en')
  await expect(page.locator('.side-nav')).toContainText('Home')
  await prepareFull(page)
  await snap(page, '38-home-english.jpg')
  await page.evaluate(() => localStorage.setItem('solune.locale', 'zh-CN'))
})

test('生成文档截图 · 一起看放映厅', async ({ page, browser, request, baseURL }) => {
  const session = await apiLogin(request)
  const { episode } = await firstEpisode(request, session.accessToken, '漫长的季节', 1)
  await freezeClock(page)
  await loginWeb(page)
  await page.goto(`/play/${episode.id}`)
  await waitForVideoReady(page)
  await seekAndPause(page, 2)
  await page.mouse.move(720, 450)
  await page.locator('.player-pill').filter({ hasText: '一起看' }).click()
  const hostParty = page.locator('.player-party')
  await expect(hostParty).toBeVisible()
  await expect(hostParty.locator('.party-conn')).toContainText('已同步')
  const inviteLink = (await hostParty.locator('.party-invite__link').innerText()).trim()

  const guestContext = await browser.newContext({
    baseURL: baseURL || 'http://127.0.0.1:8123',
    viewport: { width: 1440, height: 900 },
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
    reducedMotion: 'reduce',
  })
  const guestPage = await guestContext.newPage()
  await freezeClock(guestPage)
  await loginWeb(guestPage, GUEST)
  await guestPage.goto(inviteLink)
  await waitForVideoReady(guestPage)
  const guestParty = guestPage.locator('.player-party')
  await expect(guestParty.locator('.party-member')).toHaveCount(2)
  await expect(guestParty.locator('.party-conn')).toContainText('已同步')

  const hostInput = hostParty.locator('.party-form input')
  await hostInput.fill('大家好，准备开看！')
  await hostInput.press('Enter')
  await expect(hostParty.locator('.party-msg').filter({ hasText: '大家好，准备开看！' })).toBeVisible()
  const guestInput = guestParty.locator('.party-form input')
  await guestInput.fill('收到，同步成功！')
  await guestInput.press('Enter')
  await expect(hostParty.locator('.party-msg')).toHaveCount(2)

  await page.mouse.move(720, 450)
  await settle(page, 350)
  await snap(page, '24-player-party.jpg')
  await guestContext.close()
})

test('生成文档截图 · 移动端', async ({ browser, baseURL }) => {
  const context = await browser.newContext({
    baseURL: baseURL || 'http://127.0.0.1:8123',
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
    reducedMotion: 'reduce',
  })
  const page = await context.newPage()
  await freezeClock(page)
  await loginWeb(page)
  await expect(page.locator('.tabbar')).toBeVisible()
  await prepareFull(page)
  await snap(page, '20-mobile-home.jpg')

  await page.goto('/shorts')
  await expect(page.locator('.shorts-video')).toBeVisible({ timeout: 20_000 })
  await freezeVideos(page, 0)
  await settle(page, 500)
  await snap(page, '21-mobile-shorts.jpg')

  await page.goto('/music')
  await expect(page.locator('.music-grid .pcard').first()).toBeVisible()
  await prepareFull(page)
  await snap(page, '22-mobile-music.jpg')
  await context.close()
})

test('生成文档截图 · 管理后台', async ({ page, request }) => {
  await freezeClock(page)
  await loginAdmin(page)
  await expect(page.locator('.stat-grid .stat-card')).toHaveCount(5)
  await prepareFull(page)
  await snap(page, '30-admin-dashboard.jpg')

  await page.goto('/admin/libraries')
  await expect(page.locator('.lib-card')).toHaveCount(7)
  await prepareFull(page)
  await snap(page, '31-admin-libraries.jpg')

  await page.goto('/admin/storages')
  await expect(page.locator('.storage-card').filter({ hasText: '本地存储' })).toHaveCount(1)
  await prepareFull(page)
  await snap(page, '39-admin-storages.jpg')

  await page.goto('/admin/plugins')
  await expect(page.locator('.plugin-card')).toHaveCount(21)
  await prepareFull(page)
  await snap(page, '32-admin-plugins.jpg')

  const tmdb = page.locator('.plugin-card').filter({ hasText: 'TMDB' }).first()
  await tmdb.getByRole('button', { name: '配置' }).click()
  await expect(page.locator('.n-drawer')).toBeVisible()
  await settle(page, 450)
  await snap(page, '32b-admin-plugin-config.jpg')
  await page.locator('.n-drawer').getByRole('button', { name: '取消' }).click()

  await page.goto('/admin/jobs')
  await expect(page.locator('.n-data-table-tr').filter({ hasText: 'scan.library' }).first()).toBeVisible()
  await prepareFull(page)
  await snap(page, '33-admin-jobs.jpg')

  await page.goto('/admin/users')
  await expect(page.locator('.n-data-table-tr').filter({ hasText: '@admin' }).first()).toBeVisible()
  await prepareFull(page)
  await snap(page, '34-admin-users.jpg')

  await page.goto('/admin/system')
  await expect(page.locator('.sys-grid')).toBeVisible()
  await settle(page, 600)
  await snap(page, '35-admin-system.jpg')

  await page.goto('/admin/items')
  await expect(page.locator('.n-data-table-tr').first()).toBeVisible()
  await prepareFull(page)
  await snap(page, '36-admin-items.jpg')

  await page.getByPlaceholder('按标题或原始标题搜索…').fill('让子弹飞')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  const row = page.locator('.n-data-table-tr').filter({ hasText: '让子弹飞' }).first()
  await expect(row).toBeVisible()
  await row.getByRole('button', { name: '编辑' }).click()
  await expect(page.locator('.n-modal')).toBeVisible()
  await settle(page, 450)
  await snap(page, '37-admin-item-edit.jpg')
})
