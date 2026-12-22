import { expect, test, type Page } from '@playwright/test'
import {
  apiLogin,
  findCollection,
  findItemByTitle,
  findLibraryByKind,
  firstEpisode,
  freezeClock,
  loginAdmin,
  loginWeb,
} from './helpers'

async function settle(page: Page): Promise<void> {
  await page.waitForLoadState('networkidle').catch(() => undefined)
  await page.waitForTimeout(180)
}

async function visibleUnnamedControls(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const visible = (el: Element) => {
      const rect = el.getBoundingClientRect()
      const style = getComputedStyle(el)
      return rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none'
    }
    return Array.from(document.querySelectorAll('button, a[href], [role="button"]'))
      .filter(visible)
      .filter(
        (el) =>
          !(el.textContent || '').trim() &&
          !el.getAttribute('aria-label') &&
          !el.getAttribute('title') &&
          !el.getAttribute('aria-labelledby'),
      )
      .map((el) => el.outerHTML.slice(0, 140))
  })
}

async function horizontalOverflow(page: Page): Promise<number> {
  return page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
}

test.describe('全页面质量巡检', () => {
  test('用户侧与管理侧全部页面：无运行时错误、无横向溢出、交互控件具备可访问名称', async ({
    page,
    request,
  }) => {
    test.setTimeout(120_000)
    await freezeClock(page)
    const session = await apiLogin(request)
    const library = await findLibraryByKind(request, session.accessToken, 'movie')
    const movie = await findItemByTitle(request, session.accessToken, 'movie', '让子弹飞')
    const series = await findItemByTitle(request, session.accessToken, 'series', '漫长的季节')
    const album = await findItemByTitle(request, session.accessToken, 'music', '夜航')
    const photo = await findItemByTitle(request, session.accessToken, 'photo', '2024 京都之行')
    const collection = await findCollection(request, session.accessToken, '周末重温')
    const { episode } = await firstEpisode(request, session.accessToken, '漫长的季节', 1)

    const errors: string[] = []
    page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`))

    await loginWeb(page)
    const webRoutes = [
      '/',
      `/browse/${library.id}`,
      `/item/${movie.id}`,
      `/item/${series.id}`,
      `/item/${album.id}`,
      `/item/${photo.id}`,
      '/search?q=' + encodeURIComponent('让子弹飞'),
      '/music',
      '/photos',
      '/shorts',
      '/collections',
      `/collections/${collection.id}`,
      '/settings',
      '/me',
    ]
    for (const route of webRoutes) {
      await page.goto(route)
      await settle(page)
      await expect(page.locator('.shell, .player-view').first(), `shell on ${route}`).toBeVisible({
        timeout: 15_000,
      })
      expect((await page.locator('body').innerText()).trim().length, `content on ${route}`).toBeGreaterThan(20)
      expect(await horizontalOverflow(page), `overflow on ${route}`).toBeLessThanOrEqual(2)
      expect(await visibleUnnamedControls(page), `unnamed controls on ${route}`).toEqual([])
    }

    // Player route (uses HLS/transcode pipeline as needed) should render without page errors.
    await page.goto(`/play/${episode.id}`)
    await expect(page.locator('.art-video, .player-state').first()).toBeVisible({ timeout: 30_000 })
    expect(await visibleUnnamedControls(page), 'unnamed controls on player').toEqual([])

    // Admin: visit every section and check headings + accessibility basics.
    // Clear both the local token and refresh cookie so the admin login screen is shown.
    await page.context().clearCookies()
    await page.evaluate(() => localStorage.removeItem('solune.access'))
    await loginAdmin(page)
    const adminRoutes = [
      ['', '总览'],
      ['libraries', '媒体库'],
      ['storages', '存储'],
      ['items', '内容管理'],
      ['market', '插件市场'],
      ['review', '待确认队列'],
      ['users', '用户管理'],
      ['plugins', '插件中心'],
      ['jobs', '任务中心'],
      ['system', '系统'],
    ] as const
    for (const [path, title] of adminRoutes) {
      await page.goto(path ? `/admin/${path}` : '/admin/')
      await settle(page)
      await expect(page.locator('.admin-shell'), `admin shell on /admin/${path}`).toBeVisible()
      if (!path) {
        await expect(page.locator('.admin-top__title h2'), 'heading on dashboard').toHaveText(title)
      } else {
        await expect(page.locator('.page-head h1'), `heading on /admin/${path}`).toHaveText(title)
      }
      expect(await horizontalOverflow(page), `overflow on /admin/${path}`).toBeLessThanOrEqual(2)
      expect(await visibleUnnamedControls(page), `unnamed controls on /admin/${path}`).toEqual([])
    }
    expect(errors).toEqual([])
  })

  test('移动端全部页面（390×844）：无横向溢出、内容完整', async ({ page, request }) => {
    test.setTimeout(90_000)
    await page.setViewportSize({ width: 390, height: 844 })
    await freezeClock(page)
    const session = await apiLogin(request)
    const collection = await findCollection(request, session.accessToken, '周末重温')
    await loginWeb(page)
    const routes = [
      '/',
      '/search?q=' + encodeURIComponent('让子弹飞'),
      '/music',
      '/photos',
      '/shorts',
      '/collections',
      `/collections/${collection.id}`,
      '/settings',
      '/me',
    ]
    for (const route of routes) {
      await page.goto(route)
      await settle(page)
      expect((await page.locator('body').innerText()).trim().length, `content on ${route}`).toBeGreaterThan(20)
      expect(await horizontalOverflow(page), `mobile overflow on ${route}`).toBeLessThanOrEqual(2)
    }
  })
})
