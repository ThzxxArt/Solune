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
  quiescePlayback,
  resetSeededProgress,
} from './helpers'

async function settle(page: Page, wait = 500): Promise<void> {
  await page.waitForLoadState('networkidle').catch(() => undefined)
  await page.waitForTimeout(wait)
}

/** Scroll through the page to trigger lazy-loaded artwork, then return to the top. */
async function prepareFull(page: Page): Promise<void> {
  await settle(page)
  await page.evaluate(async () => {
    const step = Math.max(300, Math.round(window.innerHeight * 0.75))
    for (let y = 0; y < document.body.scrollHeight; y += step) {
      window.scrollTo(0, y)
      await new Promise((resolve) => window.setTimeout(resolve, 90))
    }
    window.scrollTo(0, 0)
    await new Promise((resolve) => window.setTimeout(resolve, 160))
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
  await page.waitForTimeout(350)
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
  const session = await apiLogin(request)
  await resetSeededProgress(request, session.accessToken)
  await quiescePlayback(request, session.accessToken)
})

test.describe('视觉回归 · 用户侧', () => {
  test('登录页', async ({ page }) => {
    await freezeClock(page)
    await page.goto('/login')
    await settle(page)
    await expect(page).toHaveScreenshot('web-login.png', { fullPage: true })
  })

  test('首页（墨夜）', async ({ page }) => {
    await freezeClock(page)
    await loginWeb(page)
    await expect(page.locator('.hero')).toBeVisible()
    await prepareFull(page)
    await expect(page).toHaveScreenshot('web-home.png', { fullPage: true })
  })

  test('首页（宣纸白浅色主题）', async ({ page }) => {
    await freezeClock(page)
    await page.addInitScript(() => {
      try {
        localStorage.setItem('solune.theme', 'light')
      } catch {
        /* ignore */
      }
    })
    await loginWeb(page)
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    await expect(page.locator('.hero')).toBeVisible()
    await prepareFull(page)
    await expect(page).toHaveScreenshot('web-home-light.png', { fullPage: true })
  })

  test('首页（English）', async ({ page }) => {
    await freezeClock(page)
    await page.addInitScript(() => {
      try {
        localStorage.setItem('solune.locale', 'en')
      } catch {
        /* ignore */
      }
    })
    await loginWeb(page)
    await expect(page.locator('html')).toHaveAttribute('lang', 'en')
    await expect(page.locator('.hero')).toBeVisible()
    await expect(page.locator('.side-nav')).toContainText('Home')
    await expect(page.locator('.topbar__greet')).toContainText('Good evening')
    await prepareFull(page)
    await expect(page).toHaveScreenshot('web-home-en.png', { fullPage: true })
  })

  test('媒体库浏览页', async ({ page, request }) => {
    await freezeClock(page)
    const session = await apiLogin(request)
    const movieLibrary = await findLibraryByKind(request, session.accessToken, 'movie')
    await loginWeb(page)
    await page.goto(`/browse/${movieLibrary.id}`)
    await expect(page.locator('.grid .pcard').first()).toBeVisible()
    await prepareFull(page)
    await expect(page).toHaveScreenshot('web-browse.png', { fullPage: true })
  })

  test('电影详情页', async ({ page, request }) => {
    await freezeClock(page)
    const session = await apiLogin(request)
    const bullet = await findItemByTitle(request, session.accessToken, 'movie', '让子弹飞')
    await loginWeb(page)
    await page.goto(`/item/${bullet.id}`)
    await expect(page.locator('.detail__title')).toHaveText('让子弹飞')
    await prepareFull(page)
    await expect(page).toHaveScreenshot('web-detail-movie.png', { fullPage: true })

    await page.getByRole('button', { name: '分享海报' }).click()
    const posterModal = page.locator('.poster-modal')
    await expect(posterModal).toBeVisible()
    await expect
      .poll(() => posterModal.locator('.poster-preview img').evaluate((el) => (el as HTMLImageElement).naturalWidth), {
        timeout: 10_000,
      })
      .toBeGreaterThan(0)
    await settle(page, 300)
    await expect(page).toHaveScreenshot('web-share-poster.png', { fullPage: false })
    await posterModal.locator('.poster-template').filter({ hasText: '影院银幕' }).click()
    await expect
      .poll(() => posterModal.locator('.poster-preview img').evaluate((el) => (el as HTMLImageElement).naturalWidth))
      .toBeGreaterThan(0)
    await settle(page, 300)
    await expect(page).toHaveScreenshot('web-share-poster-cinema.png', { fullPage: false })
  })

  test('剧集详情页', async ({ page, request }) => {
    await freezeClock(page)
    const session = await apiLogin(request)
    const series = await findItemByTitle(request, session.accessToken, 'series', '漫长的季节')
    await loginWeb(page)
    await page.goto(`/item/${series.id}`)
    await expect(page.locator('.detail__title')).toHaveText('漫长的季节')
    await expect(page.locator('.ep-card').first()).toBeVisible()
    await prepareFull(page)
    await expect(page).toHaveScreenshot('web-detail-series.png', { fullPage: true })
  })

  test('片单列表与片单详情', async ({ page, request }) => {
    await freezeClock(page)
    const session = await apiLogin(request)
    const collection = await findCollection(request, session.accessToken, '周末重温')
    await loginWeb(page)
    await page.goto('/collections')
    await expect(page.locator('.collection-card')).toHaveCount(3)
    await prepareFull(page)
    await expect(page).toHaveScreenshot('web-collections.png', { fullPage: true })
    await page.goto(`/collections/${collection.id}`)
    await expect(page.locator('.collection-item')).toHaveCount(3)
    await prepareFull(page)
    await expect(page).toHaveScreenshot('web-collection-detail.png', { fullPage: true })
  })

  test('设置页（深色与浅色）', async ({ page }) => {
    await freezeClock(page)
    await loginWeb(page)
    await page.goto('/settings')
    await expect(page.locator('.theme-option')).toHaveCount(2)
    await settle(page)
    await expect(page).toHaveScreenshot('web-settings.png', { fullPage: true })

    await page.evaluate(() => {
      localStorage.setItem('solune.theme', 'light')
    })
    await page.reload()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    await expect(page.locator('.theme-option')).toHaveCount(2)
    await settle(page)
    await expect(page).toHaveScreenshot('web-settings-light.png', { fullPage: true })
  })

  test('我的页面', async ({ page }) => {
    await freezeClock(page)
    await loginWeb(page)
    await page.goto('/me')
    await expect(page.locator('.h-card').first()).toBeVisible()
    await prepareFull(page)
    await expect(page).toHaveScreenshot('web-my.png', { fullPage: true })
  })

  test('搜索结果页', async ({ page }) => {
    await freezeClock(page)
    await loginWeb(page)
    await page.goto('/search?q=' + encodeURIComponent('让子弹飞'))
    await expect(page.locator('.search-grid .pcard').first()).toBeVisible()
    await prepareFull(page)
    await expect(page).toHaveScreenshot('web-search.png', { fullPage: true })

    await page.locator('.ai-chip').click()
    const searchInput = page.getByLabel('搜索关键词')
    await searchInput.fill('想找 2019 年之后的科幻电视剧')
    await searchInput.press('Enter')
    await expect(page.locator('.search-ai-result')).toBeVisible()
    await expect(page.locator('.search-grid .pcard').first()).toBeVisible()
    await settle(page, 400)
    await expect(page).toHaveScreenshot('web-search-ai.png', { fullPage: true })
  })

  test('音乐页与专辑详情', async ({ page, request }) => {
    await freezeClock(page)
    const session = await apiLogin(request)
    const album = await findItemByTitle(request, session.accessToken, 'music', '夜航')
    await loginWeb(page)
    await page.goto('/music')
    await expect(page.locator('.music-grid .pcard').first()).toBeVisible()
    await prepareFull(page)
    await expect(page).toHaveScreenshot('web-music.png', { fullPage: true })
    await page.goto(`/item/${album.id}`)
    await expect(page.locator('.tracks .track')).toHaveCount(3)
    await prepareFull(page)
    await expect(page).toHaveScreenshot('web-album.png', { fullPage: true })
  })

  test('图片页、相册详情与灯箱', async ({ page, request }) => {
    await freezeClock(page)
    const session = await apiLogin(request)
    const album = await findItemByTitle(request, session.accessToken, 'photo', '2024 京都之行')
    await loginWeb(page)
    await page.goto('/photos')
    await expect(page.locator('.album-card')).toHaveCount(2)
    await prepareFull(page)
    await expect(page).toHaveScreenshot('web-photos.png', { fullPage: true })
    await page.goto(`/item/${album.id}`)
    await expect(page.locator('.photo-cell')).toHaveCount(6)
    await prepareFull(page)
    await expect(page).toHaveScreenshot('web-photo-album.png', { fullPage: true })

    await page.locator('.photo-cell').first().click()
    await expect(page.getByRole('dialog', { name: '图片查看器' })).toBeVisible()
    await settle(page, 700)
    await expect(page).toHaveScreenshot('web-lightbox.png', { fullPage: false })
  })

  test('短视频页', async ({ page }) => {
    await freezeClock(page)
    await loginWeb(page)
    await page.goto('/shorts')
    await expect(page.locator('.shorts-video')).toBeVisible({ timeout: 20_000 })
    await freezeVideos(page, 0)
    await settle(page, 500)
    await expect(page).toHaveScreenshot('web-shorts.png', {
      fullPage: false,
      mask: [page.locator('.shorts-progress')],
    })
  })

  test('播放器：控制条、播放信息与跳过标记', async ({ page, request }) => {
    await freezeClock(page)
    const session = await apiLogin(request)
    const { episode } = await firstEpisode(request, session.accessToken, '漫长的季节', 1)
    await loginWeb(page)
    await page.goto(`/play/${episode.id}`)
    await waitForVideoReady(page)
    await seekAndPause(page, 2)
    await page.mouse.move(720, 450)
    await expect(page.locator('.player-skip')).toBeVisible({ timeout: 6000 })
    await settle(page, 300)
    await expect(page).toHaveScreenshot('web-player.png', { fullPage: false })

    await page.locator('.player-pill').filter({ hasText: '播放信息' }).click()
    await expect(page.locator('.player-info')).toBeVisible()
    await settle(page, 250)
    await expect(page).toHaveScreenshot('web-player-info.png', { fullPage: false })
    await page.locator('.player-info').getByRole('button', { name: '关闭' }).click()

    await page.locator('.player-pill').filter({ hasText: '跳过' }).click()
    await expect(page.locator('.player-menu--wide')).toBeVisible()
    await settle(page, 250)
    await expect(page).toHaveScreenshot('web-player-skip.png', { fullPage: false })
  })

  test('播放器：一起看放映厅', async ({ page, browser, request, baseURL }) => {
    await freezeClock(page)
    const session = await apiLogin(request)
    const { episode } = await firstEpisode(request, session.accessToken, '漫长的季节', 1)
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

    await hostParty.locator('.party-form input').fill('大家好，准备开看！')
    await hostParty.locator('.party-form input').press('Enter')
    await guestParty.locator('.party-form input').fill('收到，同步成功！')
    await guestParty.locator('.party-form input').press('Enter')
    await expect(hostParty.locator('.party-msg')).toHaveCount(2)

    await page.mouse.move(720, 450)
    await settle(page, 300)
    await expect(page).toHaveScreenshot('web-player-party.png', {
      fullPage: false,
      mask: [page.locator('.party-code'), page.locator('.party-invite__link')],
    })
    await guestContext.close()
  })
})

test.describe('视觉回归 · 管理后台', () => {
  test('登录页', async ({ page }) => {
    await freezeClock(page)
    await page.goto('/admin/login')
    await settle(page)
    await expect(page).toHaveScreenshot('admin-login.png', { fullPage: true })
  })

  test('总览仪表盘', async ({ page }) => {
    await freezeClock(page)
    await loginAdmin(page)
    await expect(page.locator('.stat-grid .stat-card')).toHaveCount(5)
    await expect(page.locator('.lib-bar')).toHaveCount(7)
    await prepareFull(page)
    await expect(page).toHaveScreenshot('admin-dashboard.png', {
      fullPage: true,
      mask: [
        page.locator('.panel__title small').filter({ hasText: '已运行' }),
        page.locator('.health .mono'),
        page.locator('.health__disk'),
        page.locator('.stat-card').filter({ hasText: '媒体占用' }).locator('p'),
      ],
    })
  })

  test('媒体库页', async ({ page }) => {
    await freezeClock(page)
    await loginAdmin(page)
    await page.goto('/admin/libraries')
    await expect(page.locator('.lib-card')).toHaveCount(7)
    await prepareFull(page)
    await expect(page).toHaveScreenshot('admin-libraries.png', {
      fullPage: true,
      mask: [page.locator('.lib-card__paths')],
    })
  })

  test('内容管理页与编辑弹窗', async ({ page }) => {
    await freezeClock(page)
    await loginAdmin(page)
    await page.goto('/admin/items')
    await expect(page.locator('.n-data-table-tr').first()).toBeVisible()
    await prepareFull(page)
    await expect(page).toHaveScreenshot('admin-items.png', {
      fullPage: true,
      mask: [page.locator('td span').filter({ hasText: '…' })],
    })

    await page.getByPlaceholder('按标题或原始标题搜索…').fill('让子弹飞')
    await page.getByRole('button', { name: '搜索', exact: true }).click()
    const row = page.locator('.n-data-table-tr').filter({ hasText: '让子弹飞' }).first()
    await expect(row).toBeVisible()
    await row.getByRole('button', { name: '编辑' }).click()
    await expect(page.locator('.n-modal')).toBeVisible()
    await settle(page, 400)
    await expect(page).toHaveScreenshot('admin-item-edit.png', { fullPage: false })
  })

  test('待确认、用户、插件与配置抽屉', async ({ page }) => {
    await freezeClock(page)
    await loginAdmin(page)

    await page.goto('/admin/review')
    await expect(page.locator('.empty-review')).toBeVisible()
    await prepareFull(page)
    await expect(page).toHaveScreenshot('admin-review.png', { fullPage: true })

    await page.goto('/admin/users')
    await expect(page.locator('.n-data-table-tr').filter({ hasText: '@admin' }).first()).toBeVisible()
    await prepareFull(page)
    await expect(page).toHaveScreenshot('admin-users.png', {
      fullPage: true,
      mask: [page.locator('td').filter({ hasText: /^\d{4}\/\d{1,2}\/\d{1,2}/ })],
    })

    await page.goto('/admin/plugins')
    await expect(page.locator('.plugin-card')).toHaveCount(21)
    await prepareFull(page)
    await expect(page).toHaveScreenshot('admin-plugins.png', { fullPage: true })

    const tmdb = page.locator('.plugin-card').filter({ hasText: 'TMDB' }).first()
    await tmdb.getByRole('button', { name: '配置' }).click()
    await expect(page.locator('.n-drawer')).toBeVisible()
    await settle(page, 450)
    await expect(page).toHaveScreenshot('admin-plugin-drawer.png', { fullPage: false })
  })

  test('存储页', async ({ page }) => {
    await freezeClock(page)
    await loginAdmin(page)
    await page.goto('/admin/storages')
    await expect(page.locator('.storage-card').first()).toBeVisible()
    await expect(page.locator('.storage-card').filter({ hasText: '本地存储' })).toHaveCount(1)
    await prepareFull(page)
    await expect(page).toHaveScreenshot('admin-storages.png', { fullPage: true })
  })

  test('插件市场', async ({ page }) => {
    await freezeClock(page)
    await loginAdmin(page)
    await page.goto('/admin/market')
    await expect(page.locator('.page-head h1')).toHaveText('插件市场')
    await expect(page.locator('.market-state')).toBeVisible()
    await settle(page, 400)
    await expect(page).toHaveScreenshot('admin-market.png', { fullPage: true })
  })

  test('任务中心与系统页', async ({ page }) => {
    await freezeClock(page)
    await loginAdmin(page)

    await page.goto('/admin/jobs')
    await expect(page.locator('.n-data-table-tr').filter({ hasText: 'scan.library' }).first()).toBeVisible()
    await prepareFull(page)
    await expect(page).toHaveScreenshot('admin-jobs.png', {
      fullPage: true,
      mask: [
        page.locator('td').filter({ hasText: /^\d{4}\/\d{1,2}\/\d{1,2}/ }),
        page.locator('.n-data-table-td code + div'),
      ],
    })

    await page.goto('/admin/system')
    await expect(page.locator('.sys-grid')).toBeVisible()
    await expect(page.locator('.points code').first()).toBeVisible()
    await prepareFull(page)
    await expect(page).toHaveScreenshot('admin-system.png', {
      fullPage: true,
      mask: [
        page.locator('.kv div').filter({ hasText: /数据库|数据目录|转码临时目录|转码编码器|图片与缩略图缓存/ }),
        page.locator('.checks li').filter({ hasText: '转码编码器' }).locator('.val'),
        page.locator('.panel__title small').filter({ hasText: '条' }),
        page.locator('.panel').filter({ hasText: '审计日志' }).locator('.n-data-table'),
        page.locator('.panel').filter({ hasText: '审计日志' }).locator('.pager'),
      ],
    })
  })
})

test.describe('视觉回归 · 移动端', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })

  test('移动端首页、短视频与播放器', async ({ page, request }) => {
    await freezeClock(page)
    const session = await apiLogin(request)
    const movie = await findItemByTitle(request, session.accessToken, 'movie', '让子弹飞')
    await loginWeb(page)
    await expect(page.locator('.tabbar')).toBeVisible()
    await prepareFull(page)
    await expect(page).toHaveScreenshot('mobile-home.png', { fullPage: true })

    await page.goto('/shorts')
    await expect(page.locator('.shorts-video')).toBeVisible({ timeout: 20_000 })
    await freezeVideos(page, 0)
    await settle(page, 450)
    await expect(page).toHaveScreenshot('mobile-shorts.png', {
      fullPage: false,
      mask: [page.locator('.shorts-progress')],
    })

    await page.goto(`/play/${movie.id}`)
    await waitForVideoReady(page)
    await seekAndPause(page, 2)
    await page.mouse.move(195, 420)
    await settle(page, 250)
    await expect(page).toHaveScreenshot('mobile-player.png', { fullPage: false })
  })
})
