import { expect, test, type Page, type APIRequestContext } from '@playwright/test'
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

async function accessibilityIssues(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const visible = (el: Element) => {
      const rect = el.getBoundingClientRect()
      const style = getComputedStyle(el)
      return rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none'
    }
    const accessibleName = (el: Element): string => {
      const aria = el.getAttribute('aria-label')
      if (aria && aria.trim()) return aria.trim()
      const labelledBy = el.getAttribute('aria-labelledby')
      if (labelledBy) {
        const text = labelledBy
          .split(/\s+/)
          .map((id) => document.getElementById(id)?.textContent || '')
          .join(' ')
          .trim()
        if (text) return text
      }
      const title = el.getAttribute('title')
      if (title && title.trim()) return title.trim()
      const text = (el.textContent || '').trim()
      if (text) return text
      const imgAlt = el.querySelector('img[alt]')?.getAttribute('alt') || ''
      return imgAlt.trim()
    }
    const issues: string[] = []
    for (const el of Array.from(
      document.querySelectorAll('button, a[href], [role="button"], [role="link"], [role="tab"], [role="switch"]'),
    )) {
      if (!visible(el)) continue
      if (!accessibleName(el)) {
        issues.push(`unnamed interactive control: ${el.outerHTML.slice(0, 140)}`)
      }
    }
    for (const img of Array.from(document.querySelectorAll('img'))) {
      if (!visible(img)) continue
      if (!img.hasAttribute('alt')) {
        issues.push(`image missing alt: ${img.outerHTML.slice(0, 140)}`)
      }
    }
    for (const field of Array.from(
      document.querySelectorAll('input:not([type="hidden"]):not([type="range"]), select, textarea'),
    )) {
      if (!visible(field)) continue
      const input = field as HTMLInputElement
      const hasAria = !!(field.getAttribute('aria-label') || field.getAttribute('aria-labelledby'))
      const hasTitle = !!field.getAttribute('title')
      const labels = input.labels && input.labels.length > 0
      const wrapped = !!field.closest('label')
      if (!hasAria && !hasTitle && !labels && !wrapped) {
        issues.push(`form field missing label: ${field.outerHTML.slice(0, 140)}`)
      }
    }
    return issues
  })
}

async function horizontalOverflow(page: Page): Promise<number> {
  return page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
}

async function checkRoute(page: Page, route: string, issues: string[], label = ''): Promise<void> {
  await page.goto(route)
  await settle(page)
  await expect(page.locator('.shell, .player-view, .admin-shell').first(), `shell on ${route}`).toBeVisible({
    timeout: 15_000,
  })
  expect((await page.locator('body').innerText()).trim().length, `content on ${route}`).toBeGreaterThan(20)
  const overflow = await horizontalOverflow(page)
  if (overflow > 2) issues.push(`horizontal overflow ${overflow}px${label} on ${route}`)
  for (const item of await accessibilityIssues(page)) {
    issues.push(`${item}${label} on ${route}`)
  }
}

interface Fixtures {
  library: any
  movie: any
  series: any
  album: any
  photo: any
  collection: any
  episode: any
}

async function loadFixtures(request: APIRequestContext): Promise<Fixtures> {
  const session = await apiLogin(request)
  const library = await findLibraryByKind(request, session.accessToken, 'movie')
  const movie = await findItemByTitle(request, session.accessToken, 'movie', '让子弹飞')
  const series = await findItemByTitle(request, session.accessToken, 'series', '漫长的季节')
  const album = await findItemByTitle(request, session.accessToken, 'music', '夜航')
  const photo = await findItemByTitle(request, session.accessToken, 'photo', '2024 京都之行')
  const collection = await findCollection(request, session.accessToken, '周末重温')
  const { episode } = await firstEpisode(request, session.accessToken, '漫长的季节', 1)
  return { library, movie, series, album, photo, collection, episode }
}

function webRoutes(f: Fixtures): string[] {
  return [
    '/',
    `/browse/${f.library.id}`,
    `/item/${f.movie.id}`,
    `/item/${f.series.id}`,
    `/item/${f.album.id}`,
    `/item/${f.photo.id}`,
    '/search?q=' + encodeURIComponent('让子弹飞'),
    '/music',
    '/photos',
    '/shorts',
    '/collections',
    `/collections/${f.collection.id}`,
    '/settings',
    '/me',
  ]
}

async function runZhAudit(page: Page, f: Fixtures, issues: string[]): Promise<void> {
  await loginWeb(page)
  // Search palette is a dialog layer not present in the static route pass.
  await page.locator('.search-trigger').click()
  await expect(page.locator('.palette')).toBeVisible()
  for (const item of await accessibilityIssues(page)) issues.push(`${item} on search palette`)
  const paletteOverflow = await horizontalOverflow(page)
  if (paletteOverflow > 2) issues.push(`horizontal overflow ${paletteOverflow}px on search palette`)
  await page.keyboard.press('Escape')
  await expect(page.locator('.palette')).toBeHidden()
  for (const route of webRoutes(f)) await checkRoute(page, route, issues)
  await page.goto(`/play/${f.episode.id}`)
  await expect(page.locator('.art-video, .player-state').first()).toBeVisible({ timeout: 30_000 })
  for (const item of await accessibilityIssues(page)) issues.push(`${item} on player`)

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
    const route = path ? `/admin/${path}` : '/admin/'
    await checkRoute(page, route, issues)
    if (!path) {
      await expect(page.locator('.admin-top__title h2'), 'heading on dashboard').toHaveText(title)
    } else {
      await expect(page.locator('.page-head h1'), `heading on ${route}`).toHaveText(title)
    }
  }
}

test.describe('全页面质量巡检', () => {
  test('中文默认界面：用户侧与管理侧全部页面无运行时错误、横向溢出与可访问性问题', async ({
    page,
    request,
  }) => {
    test.setTimeout(120_000)
    await freezeClock(page)
    const f = await loadFixtures(request)
    const errors: string[] = []
    page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`))
    const issues: string[] = []
    await runZhAudit(page, f, issues)
    expect(issues).toEqual([])
    expect(errors).toEqual([])
  })

  test('English 界面：全页面文案切换、无运行时错误与布局问题', async ({ page, request }) => {
    test.setTimeout(120_000)
    await freezeClock(page)
    await page.addInitScript(() => {
      try {
        localStorage.setItem('solune.locale', 'en')
      } catch {
        /* ignore */
      }
    })
    const f = await loadFixtures(request)
    const errors: string[] = []
    const issues: string[] = []
    page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`))

    await loginWeb(page)
    await expect(page.locator('html')).toHaveAttribute('lang', 'en')
    await expect(page.locator('.topbar__greet')).toContainText('Good evening')
    await expect(page.locator('.side-nav')).toContainText('Discover')
    await expect(page.locator('.side-nav')).toContainText('History & Favorites')
    await expect(page.locator('.side-nav')).toContainText('My Collections')
    await expect(page.locator('.tabbar')).toContainText('Home')
    await expect(page.locator('.tabbar')).toContainText('Shorts')
    await expect(page.locator('.tabbar')).toContainText('Music')

    for (const route of webRoutes(f)) await checkRoute(page, route, issues, ' [en]')
    await page.goto('/settings')
    await expect(page.locator('body')).toContainText('Interface Language')
    await expect(page.locator('body')).toContainText('Appearance')
    await expect(page.locator('body')).toContainText('Playback Preferences')
    await expect(page.locator('body')).toContainText('Personal API Keys')
    await page.goto('/search?q=' + encodeURIComponent('让子弹飞'))
    await expect(page.getByLabel('Search keywords')).toBeVisible()
    await page.goto('/collections')
    await expect(page.locator('body')).toContainText('My Collections')

    // Admin pages reuse the same persisted English locale (the admin session is already active).
    const adminRoutes: [string, string][] = [
      ['/admin/', 'Overview'],
      ['/admin/libraries', 'Libraries'],
      ['/admin/storages', 'Storages'],
      ['/admin/items', 'Content'],
      ['/admin/market', 'Plugin Market'],
      ['/admin/review', 'Review Queue'],
      ['/admin/users', 'User Management'],
      ['/admin/plugins', 'Plugins'],
      ['/admin/jobs', 'Jobs'],
      ['/admin/system', 'System'],
    ]
    for (const [route, title] of adminRoutes) {
      await checkRoute(page, route, issues, ' [en]')
      if (route === '/admin/') {
        await expect(page.locator('.admin-top__title h2')).toHaveText(title)
      } else {
        await expect(page.locator('.page-head h1')).toHaveText(title)
      }
      await expect(page.locator('.admin-nav')).toContainText('Libraries')
      await expect(page.locator('.admin-nav')).toContainText('Storages')
      await expect(page.locator('.admin-top__actions button').filter({ hasText: '中文' })).toBeVisible()
    }
    expect(issues).toEqual([])
    expect(errors).toEqual([])
  })

  test('平板 768×1024：主要页面无横向溢出且内容完整', async ({ page, request }) => {
    test.setTimeout(90_000)
    await page.setViewportSize({ width: 768, height: 1024 })
    await freezeClock(page)
    const f = await loadFixtures(request)
    await loginWeb(page)
    const routes = ['/', `/browse/${f.library.id}`, `/item/${f.movie.id}`, '/search?q=' + encodeURIComponent('让子弹飞'), '/music', '/photos', '/collections', `/collections/${f.collection.id}`, '/settings', '/me']
    for (const route of routes) {
      await page.goto(route)
      await settle(page)
      expect((await page.locator('body').innerText()).trim().length, `content on ${route}`).toBeGreaterThan(20)
      expect(await horizontalOverflow(page), `tablet overflow on ${route}`).toBeLessThanOrEqual(2)
    }
  })

  test('管理后台弹窗与抽屉：无运行时错误、溢出与可访问性问题', async ({ page }) => {
    test.setTimeout(120_000)
    await freezeClock(page)
    const errors: string[] = []
    page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`))
    const issues: string[] = []
    const auditLayer = async (label: string) => {
      for (const item of await accessibilityIssues(page)) issues.push(`${item} on ${label}`)
      const overflow = await horizontalOverflow(page)
      if (overflow > 2) issues.push(`horizontal overflow ${overflow}px on ${label}`)
    }

    await loginAdmin(page)
    await page.goto('/admin/libraries')
    await expect(page.locator('.lib-card').first()).toBeVisible()
    await page.getByRole('button', { name: '新建媒体库' }).click()
    await expect(page.locator('.n-modal')).toBeVisible()
    await auditLayer('admin/libraries modal')
    await page.locator('.n-modal').getByRole('button', { name: '取消' }).click()

    await page.goto('/admin/storages')
    await expect(page.locator('.storage-card').first()).toBeVisible()
    await page.getByRole('button', { name: '新增存储' }).click()
    await expect(page.locator('.n-modal')).toBeVisible()
    await auditLayer('admin/storages modal')
    await page.locator('.n-modal').getByRole('button', { name: '取消' }).click()

    await page.goto('/admin/items')
    const editRow = page
      .locator('.n-data-table-tr')
      .filter({ has: page.getByRole('button', { name: '编辑' }) })
      .first()
    await expect(editRow).toBeVisible()
    await editRow.getByRole('button', { name: '编辑' }).click()
    await expect(page.locator('.n-modal')).toBeVisible()
    await auditLayer('admin/items edit modal')
    await page.locator('.n-modal').getByRole('button', { name: '取消' }).click()

    await page.goto('/admin/users')
    await expect(page.locator('.n-data-table-tr').first()).toBeVisible()
    await page.getByRole('button', { name: '新建用户' }).click()
    await expect(page.locator('.n-modal')).toBeVisible()
    await auditLayer('admin/users modal')
    await page.locator('.n-modal').getByRole('button', { name: '取消' }).click()

    await page.goto('/admin/plugins')
    const tmdb = page.locator('.plugin-card').filter({ hasText: 'TMDB' }).first()
    await expect(tmdb).toBeVisible()
    await tmdb.getByRole('button', { name: '配置' }).click()
    await expect(page.locator('.n-drawer')).toBeVisible()
    await auditLayer('admin/plugin config drawer')
    await page.locator('.n-drawer').getByRole('button', { name: '取消' }).click()
    await expect(page.locator('.n-drawer')).toBeHidden()

    expect(issues).toEqual([])
    expect(errors).toEqual([])
  })

  test('移动端播放器：控制按钮可访问、无横向溢出与运行时错误', async ({ page, request }) => {
    test.setTimeout(90_000)
    await page.setViewportSize({ width: 390, height: 844 })
    await freezeClock(page)
    const session = await apiLogin(request)
    const { episode } = await firstEpisode(request, session.accessToken, '漫长的季节', 1)
    const errors: string[] = []
    page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`))
    await loginWeb(page)
    await page.goto(`/play/${episode.id}`)
    await expect(page.locator('.art-video, .player-state').first()).toBeVisible({ timeout: 30_000 })
    await page.mouse.move(195, 400)
    for (const item of await accessibilityIssues(page)) {
      expect(item, 'mobile player accessibility').toBe('')
    }
    expect(await horizontalOverflow(page), 'mobile player overflow').toBeLessThanOrEqual(2)
    // Menus opened on the small viewport keep accessible controls too.
    await page.getByRole('button', { name: '弹幕', exact: true }).click()
    await expect(page.locator('.danmaku-menu')).toBeVisible()
    for (const item of await accessibilityIssues(page)) {
      expect(item, 'mobile player menu accessibility').toBe('')
    }
    expect(errors).toEqual([])
  })

  test('移动端 390×844：全部页面无横向溢出、内容完整', async ({ page, request }) => {
    test.setTimeout(90_000)
    await page.setViewportSize({ width: 390, height: 844 })
    await freezeClock(page)
    const f = await loadFixtures(request)
    await loginWeb(page)
    const routes = [
      '/',
      '/search?q=' + encodeURIComponent('让子弹飞'),
      '/music',
      '/photos',
      '/shorts',
      '/collections',
      `/collections/${f.collection.id}`,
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
