import { expect, test } from '@playwright/test'
import {
  GUEST,
  apiCall,
  apiLogin,
  findItemByTitle,
  findLibraryByKind,
  firstEpisode,
  freezeClock,
  loginWeb,
  resetSeededProgress,
} from './helpers'

test.describe('用户侧 Web', () => {
  test('登录 → 首页推荐 → 搜索面板与搜索结果', async ({ page, request }) => {
    await freezeClock(page)
    await loginWeb(page)

    // Greeting uses the fixed evening clock; reduced-motion emulation keeps the hero still.
    await expect(page.locator('.topbar__greet')).toContainText('晚上好')
    await expect(page.locator('.hero')).toBeVisible()
    await expect(page.locator('.hero')).toContainText(/立即播放|查看详情/)
    await expect(page.locator('.hero')).toContainText(/让子弹飞|千与千寻|流浪地球|盗梦空间|漫长的季节|庆余年|三体/)
    const rows = page.locator('.row-section')
    await expect(rows.filter({ hasText: '继续观看' })).toBeVisible()
    await expect(rows.filter({ hasText: '最近入库' })).toBeVisible()
    await expect(rows.filter({ hasText: '我的收藏' })).toBeVisible()
    await expect(page.locator('.kind-tile')).toHaveCount(7)
    await expect(page.locator('.ccard').first()).toBeVisible()
    await expect(page.locator('.side-user__meta')).toContainText('拾光主人')

    // Global search palette: pinyin initials search, keyboard navigation & navigation to detail.
    await page.locator('.search-trigger').click()
    const palette = page.locator('.palette')
    await expect(palette).toBeVisible()
    await expect(palette.locator('.palette__hints .chip').first()).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(palette).toBeHidden()
    await page.locator('.search-trigger').click()
    await palette.locator('input').fill('rzdf')
    await expect(palette.locator('.palette__item').filter({ hasText: '让子弹飞' }).first()).toBeVisible()
    await palette.locator('input').press('ArrowDown')
    await palette.locator('input').press('Enter')
    await expect(page).toHaveURL(/\/item\//)
    await expect(page.locator('.detail__title')).toHaveText('让子弹飞')

    // Full search page: submit from the page itself, kind filters and empty state.
    await page.goto('/search')
    const input = page.getByLabel('搜索关键词')
    await input.fill('庆余年')
    await input.press('Enter')
    await expect(page).toHaveURL(/\/search\?q=/)
    await expect(page.locator('.search-head__title')).toContainText('庆余年')
    await expect(page.locator('.search-grid .pcard').filter({ hasText: '庆余年' }).first()).toBeVisible()
    await expect(page.locator('.search-count')).toBeVisible()

    await input.fill('zzzz-不存在的片名')
    await input.press('Enter')
    await expect(page.locator('.search-empty')).toBeVisible()
    await expect(page.locator('.search-empty')).toContainText('没有找到')
    await page.locator('.search-empty button', { hasText: '搜索示例' }).click()
    await expect(page.locator('.search-grid .pcard').first()).toBeVisible()

    // Ensure the API-backed search result is consistent with the seeded data.
    const session = await apiLogin(request)
    const qyn = await findItemByTitle(request, session.accessToken, 'series', '庆余年')
    expect(qyn.title).toBe('庆余年')
  })

  test('媒体库浏览：筛选、排序与详情页', async ({ page, request }) => {
    await freezeClock(page)
    const session = await apiLogin(request)
    const movieLibrary = await findLibraryByKind(request, session.accessToken, 'movie')
    await resetSeededProgress(request, session.accessToken)
    await loginWeb(page)

    // Sidebar navigation into the movie library.
    await page.locator('.side-nav .side-link').filter({ hasText: '电影' }).click()
    await expect(page).toHaveURL(new RegExp(`/browse/${movieLibrary.id}`))
    await expect(page.locator('.browse__title')).toHaveText('电影')
    await expect(page.locator('.grid .pcard')).toHaveCount(4)
    await expect(page.locator('.grid .pcard').filter({ hasText: '让子弹飞' })).toBeVisible()
    await expect(page.locator('.browse__count')).toContainText('/ 4')

    // Genre filter narrows the grid.
    await page.locator('.toolbar__chips .chip').filter({ hasText: '科幻' }).click()
    await expect(page.locator('.grid .pcard')).toHaveCount(2)
    await expect(page.locator('.grid .pcard').filter({ hasText: '让子弹飞' })).toHaveCount(0)
    await expect(page.locator('.grid .pcard').filter({ hasText: '流浪地球' })).toBeVisible()
    await page.locator('.toolbar__chips .chip').filter({ hasText: '全部类型' }).click()
    await expect(page.locator('.grid .pcard')).toHaveCount(4)

    // Sort by rating puts 千与千寻 / 盗梦空间 (9.4) first, year filter narrows to 2019.
    await page.getByLabel('排序方式').selectOption('rating')
    await expect(page.locator('.grid .pcard').first()).toContainText(/千与千寻|盗梦空间/)
    await page.getByLabel('年份').selectOption('2019')
    await expect(page.locator('.grid .pcard')).toHaveCount(1)
    await expect(page.locator('.grid .pcard').first()).toContainText('流浪地球')
    await page.getByLabel('年份').selectOption('')
    await page.getByLabel('排序方式').selectOption('recent')

    // Open the movie detail page: metadata, cast and actions.
    await page.locator('.grid .pcard').filter({ hasText: '让子弹飞' }).click()
    await expect(page).toHaveURL(/\/item\//)
    await expect(page.locator('.detail__title')).toHaveText('让子弹飞')
    await expect(page.locator('.detail__overview')).toBeVisible()
    await expect(page.locator('body')).toContainText('姜文')
    await expect(page.locator('.detail__play')).toContainText(/继续观看|播放/)
    await expect(page.locator('.detail__badges .tag').filter({ hasText: '剧情' })).toBeVisible()

    // Favorite toggle from the detail page: seeded as favorite, toggle twice to restore.
    const favoriteButton = page.locator('.detail__fav').first()
    await expect(favoriteButton).toHaveAttribute('aria-label', '取消收藏')
    await favoriteButton.click()
    await expect(favoriteButton).toHaveAttribute('aria-label', '收藏')
    await favoriteButton.click()
    await expect(favoriteButton).toHaveAttribute('aria-label', '取消收藏')

    // Series detail: seasons, episode cards, progress indicators & episode navigation.
    const episodeInfo = await firstEpisode(request, session.accessToken, '漫长的季节', 1)
    await page.goto(`/item/${episodeInfo.series.id}`)
    await expect(page.locator('.detail__title')).toHaveText('漫长的季节')
    await expect(page.locator('.ep-card').first()).toBeVisible()
    await expect(page.locator('.ep-card').nth(0)).toContainText('第 1 集')
    await expect(page.locator('.ep-card').nth(0).locator('.ep-card__done')).toBeVisible()
    await expect(page.locator('.ep-card').nth(1)).toContainText('第 2 集')
    await expect(page.locator('.ep-card').nth(1).locator('.ep-card__bar')).toBeVisible()
    await page.locator('.ep-card').nth(1).click()
    await expect(page).toHaveURL(new RegExp(`/play/${episodeInfo.episode.id}`))
    await expect(page.locator('.art-video').or(page.locator('.player-state'))).toBeVisible({ timeout: 25_000 })
  })

  test('加入片单：新建片单、查看详情、移除并删除片单', async ({ page, request }) => {
    await freezeClock(page)
    const session = await apiLogin(request)
    // Remove leftover test collections from an earlier interrupted run.
    const existing = await apiCall<{ items: any[] }>(request, 'GET', '/me/collections', session.accessToken)
    for (const entry of existing.items) {
      if (entry.name === 'Playwright 片单' || entry.name === '临时片单') {
        await apiCall(request, 'DELETE', `/me/collections/${entry.id}`, session.accessToken)
      }
    }
    const bullet = await findItemByTitle(request, session.accessToken, 'movie', '让子弹飞')
    await loginWeb(page)
    await page.goto(`/item/${bullet.id}`)
    await expect(page.locator('.detail__title')).toHaveText('让子弹飞')

    await page.getByRole('button', { name: '加入片单' }).click()
    const modal = page.locator('.modal-card')
    await expect(modal).toBeVisible()
    await expect(modal.locator('.collection-option')).toHaveCount(3)
    await expect(modal.locator('.collection-option').filter({ hasText: '周末重温' })).toHaveClass(/active/)

    // Toggle membership of an existing collection on and off → restored.
    const scifi = modal.locator('.collection-option').filter({ hasText: '科幻宇宙' })
    await expect(scifi).not.toHaveClass(/active/)
    await scifi.click()
    await expect(scifi).toHaveClass(/active/)
    await scifi.click()
    await expect(scifi).not.toHaveClass(/active/)

    // Create a brand new collection from the modal; the item is added automatically.
    await modal.locator('.collection-create input').fill('Playwright 片单')
    await modal.locator('.collection-create button[type="submit"]').click()
    const created = modal.locator('.collection-option').filter({ hasText: 'Playwright 片单' })
    await expect(created).toHaveClass(/active/)
    await expect(created).toContainText('已加入')
    await page.getByRole('button', { name: '关闭' }).click()
    await expect(modal).toBeHidden()

    // Collections list shows the new card, and its detail lists the movie.
    await page.goto('/collections')
    await expect(page.locator('.collection-card')).toHaveCount(4)
    const card = page.locator('.collection-card').filter({ hasText: 'Playwright 片单' })
    await expect(card).toContainText('1 部')
    await card.click()
    await expect(page).toHaveURL(/\/collections\//)
    await expect(page.locator('.collection-hero')).toContainText('Playwright 片单')
    await expect(page.locator('.collection-item')).toHaveCount(1)
    await expect(page.locator('.collection-item')).toContainText('让子弹飞')
    await expect(page.locator('.collection-hero__actions .btn-primary')).toContainText('播放')

    // Remove the movie from the collection (empty state), then delete the collection itself.
    await page.getByRole('button', { name: '从片单移除 让子弹飞' }).click()
    await expect(page.locator('.collection-empty')).toContainText('这个片单还是空的')
    page.once('dialog', (dialog) => dialog.accept())
    await page.getByRole('button', { name: /删除片单/ }).click()
    await expect(page).toHaveURL(/\/collections$/)
    await expect(page.locator('.collection-card')).toHaveCount(3)
    await expect(page.locator('.collection-card').filter({ hasText: 'Playwright 片单' })).toHaveCount(0)

    // Creating a collection from the collections page itself works too (and is deleted again).
    await page.locator('.page-head .btn-primary').click()
    await page.getByPlaceholder(/例如：周末重温/).fill('临时片单')
    await page.getByPlaceholder('这个片单收录些什么？').fill('测试创建与删除')
    await page.locator('.create-card button[type="submit"]').click()
    await expect(page.locator('.collection-card').filter({ hasText: '临时片单' })).toBeVisible()
    page.once('dialog', (dialog) => dialog.accept())
    await page
      .locator('.collection-card')
      .filter({ hasText: '临时片单' })
      .getByRole('button', { name: '删除片单' })
      .click()
    await expect(page.locator('.collection-card')).toHaveCount(3)
  })

  test('设置页：主题切换与持久化、自动连播偏好、API 密钥', async ({ page, request }) => {
    await freezeClock(page)
    await page.context().grantPermissions(['clipboard-read', 'clipboard-write'])
    // Normalize the guest account preferences & API keys so retries start from the same state.
    const guestSession = await apiLogin(request, GUEST)
    await apiCall(request, 'PATCH', '/auth/me', guestSession.accessToken, {
      preferences: { theme: 'dark', autoplayNext: true },
    })
    const existingKeys = await apiCall<{ items: any[] }>(request, 'GET', '/auth/me/api-keys', guestSession.accessToken)
    for (const key of existingKeys.items) {
      await apiCall(request, 'DELETE', `/auth/me/api-keys/${key.id}`, guestSession.accessToken)
    }
    await loginWeb(page, GUEST)
    await page.goto('/settings')
    await expect(page.locator('.settings-head h1')).toContainText('把拾光')
    await expect(page.locator('.theme-option')).toHaveCount(2)
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')

    // Switch to light theme: applied immediately, persisted locally and on the account.
    await page.locator('.theme-option').filter({ hasText: '宣纸白' }).click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    await expect(page.locator('.theme-option').filter({ hasText: '宣纸白' })).toHaveClass(/active/)
    await page.reload()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    await page.goto('/')
    await expect(page.locator('.hero')).toBeVisible()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    await page.goto('/settings')

    // Autoplay-next switch persists the preference.
    const autoplay = page.locator('.switch[role="switch"]')
    await expect(autoplay).toHaveAttribute('aria-checked', 'true')
    await autoplay.click()
    await expect(autoplay).toHaveAttribute('aria-checked', 'false')
    await page.reload()
    await expect(page.locator('.switch[role="switch"]')).toHaveAttribute('aria-checked', 'false')
    await page.locator('.switch[role="switch"]').click()
    await expect(page.locator('.switch[role="switch"]')).toHaveAttribute('aria-checked', 'true')

    // Nickname form validation & cancel flow (does not mutate server data).
    await page.getByPlaceholder('你的昵称').fill('   ')
    await page.getByRole('button', { name: '保存昵称' }).click()
    await expect(page.locator('.toast').filter({ hasText: '昵称不能为空' })).toBeVisible()

    // Password form validation paths (client-side checks, no server mutation).
    await page.locator('.password-form button[type="submit"]').click()
    await expect(page.locator('.toast').filter({ hasText: '请填写当前密码与新密码' })).toBeVisible()
    await page.getByPlaceholder('输入当前密码').fill('guest-password-1')
    await page.getByPlaceholder('至少 8 位').fill('short')
    await page.locator('.password-form button[type="submit"]').click()
    await expect(page.locator('.toast').filter({ hasText: '新密码至少需要 8 位' })).toBeVisible()
    await page.getByPlaceholder('至少 8 位').fill('long-enough-password')
    await page.getByPlaceholder('再输入一次新密码').fill('mismatch-password')
    await page.locator('.password-form button[type="submit"]').click()
    await expect(page.locator('.toast').filter({ hasText: '两次输入的新密码不一致' })).toBeVisible()
    await page.getByPlaceholder('输入当前密码').fill('')
    await page.getByPlaceholder('至少 8 位').fill('')
    await page.getByPlaceholder('再输入一次新密码').fill('')

    // API keys: create, reveal once, copy, list and delete.
    await page.getByPlaceholder('例如：客厅电视、自动化脚本').fill('E2E 测试密钥')
    await page.getByRole('button', { name: '创建密钥' }).click()
    const createdKey = page.locator('.created-key__value')
    await expect(createdKey).toHaveText(/^sl_/)
    await expect(page.locator('.key-item').filter({ hasText: 'E2E 测试密钥' })).toBeVisible()
    await page.locator('.created-key button', { hasText: '复制密钥' }).click()
    await expect(page.locator('.created-key button', { hasText: '已复制' })).toBeVisible({ timeout: 5000 }).catch(async () => {
      // If the clipboard is unavailable in the browser, a toast explains the fallback.
      await expect(page.locator('.toast').filter({ hasText: '复制' })).toBeVisible()
    })
    await page.getByRole('button', { name: '删除密钥 E2E 测试密钥' }).click()
    await expect(page.locator('.key-item')).toHaveCount(0)
    await expect(page.locator('.set-note').filter({ hasText: '还没有创建任何 API 密钥' })).toBeVisible()

    // Restore the default theme for the guest account.
    await page.locator('.theme-option').filter({ hasText: '墨夜' }).click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  })

  test('播放器：一起看入口、跳过片头、字幕与播放信息面板', async ({ page, request }) => {
    await freezeClock(page)
    const session = await apiLogin(request)
    const episodeInfo = await firstEpisode(request, session.accessToken, '漫长的季节', 1)
    await loginWeb(page)
    await page.goto(`/play/${episodeInfo.episode.id}`)
    await expect(page.locator('.art-video')).toBeVisible({ timeout: 30_000 })
    await page.waitForFunction(
      () => {
        const video = document.querySelector('video')
        return !!video && video.readyState >= 1 && Number.isFinite(video.duration) && video.duration > 0
      },
      undefined,
      { timeout: 30_000 },
    )

    // Seek into the intro mark range: the skip button appears and jumps past the intro.
    await page.evaluate(() => {
      const video = document.querySelector('video') as HTMLVideoElement
      video.currentTime = 1.5
    })
    await page.mouse.move(720, 450)
    const skipButton = page.locator('.player-skip')
    await expect(skipButton).toBeVisible({ timeout: 8000 })
    await expect(skipButton).toContainText('跳过片头')
    await skipButton.click()
    await expect
      .poll(async () => page.evaluate(() => (document.querySelector('video') as HTMLVideoElement).currentTime), {
        timeout: 8000,
      })
      .toBeGreaterThan(3.7)

    // Pause after skipping so the auto-advance timer never fires while we inspect the menus.
    await page.evaluate(() => {
      const video = document.querySelector('video') as HTMLVideoElement | null
      if (video) video.pause()
    })

    // Skip settings popover shows the saved intro & outro marks for the series.
    await page.locator('.player-pill').filter({ hasText: '跳过' }).click()
    const skipMenu = page.locator('.player-menu--wide')
    await expect(skipMenu).toBeVisible()
    await expect(skipMenu.locator('.skip-block').nth(0)).toContainText('已保存')
    await expect(skipMenu.locator('.skip-block').nth(0)).toContainText('0:01')
    await expect(skipMenu.locator('.skip-block').nth(1)).toContainText('已保存')
    await page.locator('.player-pill').filter({ hasText: '跳过' }).click()
    await expect(skipMenu).toBeHidden()

    // Subtitles menu: select a track, then turn subtitles off again.
    await page.locator('.player-pill').filter({ hasText: '字幕' }).click()
    const subMenu = page.locator('.player-menu').filter({ hasText: '字幕轨道' })
    await expect(subMenu).toBeVisible()
    await expect(subMenu.locator('.player-menu__item').first()).toContainText('关闭字幕')
    const trackItem = subMenu.locator('.player-menu__item').nth(1)
    await expect(trackItem).toContainText(/简体中文|中文|English|\.srt/)
    await trackItem.click()
    await expect(page.locator('.player-pill').filter({ hasText: '字幕' })).toHaveClass(/on/)
    await page.locator('.player-pill').filter({ hasText: '字幕' }).click()
    await page.locator('.player-menu').filter({ hasText: '字幕轨道' }).locator('.player-menu__item').first().click()
    await expect(page.locator('.player-pill').filter({ hasText: '字幕' })).not.toHaveClass(/on/)

    // Playback explainability panel.
    await page.locator('.player-pill').filter({ hasText: '播放信息' }).click()
    const info = page.locator('.player-info')
    await expect(info).toBeVisible()
    await expect(info.locator('.player-info__mode .mode-badge')).toBeVisible()
    await expect(info.locator('.player-info__reasons li').first()).toBeVisible()
    await info.getByRole('button', { name: '关闭' }).click()
    await expect(info).toBeHidden()

    // Watch party panel can be opened from the player (creating a room), then ended.
    await page.locator('.player-pill').filter({ hasText: '一起看' }).click()
    const party = page.locator('.player-party')
    await expect(party).toBeVisible({ timeout: 10_000 })
    await expect(party.locator('.party-invite__link')).toContainText('?party=')
    await expect(party.locator('.party-member')).toHaveCount(1)
    await expect(party.locator('.party-conn')).toContainText('已同步')
    await party.locator('.party-leave').click()
    await expect(party).toBeHidden()
  })

  test('音乐、图片、短视频与「我的」页面', async ({ page }) => {
    await freezeClock(page)
    await loginWeb(page)

    // Music: album grid → album detail → track playback with the bottom music bar.
    await page.goto('/music')
    await expect(page.locator('.music-head')).toBeVisible()
    const albumCard = page.locator('.music-grid .pcard').filter({ hasText: '夜航' })
    await expect(albumCard).toBeVisible()
    await albumCard.click()
    await expect(page.locator('.detail__title')).toHaveText('夜航')
    await expect(page.locator('.tracks .track')).toHaveCount(3)
    await page.locator('.tracks .track').first().click()
    const bar = page.getByRole('region', { name: '音乐播放器' })
    await expect(bar).toBeVisible()
    await expect(bar).toContainText('夜航星')
    await expect(bar.locator('.mbar__play')).toBeVisible()
    await bar.getByRole('button', { name: '下一首' }).click()
    await expect(bar).toContainText('沿途的光')
    await bar.locator('.mbar__btn[title="播放队列"]').click()
    const nowPlaying = page.getByRole('dialog', { name: '正在播放' })
    await expect(nowPlaying).toBeVisible()
    await expect(nowPlaying).toContainText('沿途的光')
    await nowPlaying.getByRole('button', { name: '收起' }).click()
    await expect(nowPlaying).toBeHidden()
    await bar.getByRole('button', { name: '关闭播放器' }).click()
    await expect(bar).toBeHidden()

    // Photos: album grid → photo album detail → lightbox navigation.
    await page.goto('/photos')
    await expect(page.locator('.photos-head h1')).toContainText('相册')
    await expect(page.locator('.album-card')).toHaveCount(2)
    await page.locator('.album-card').filter({ hasText: '2024 京都之行' }).click()
    await expect(page.locator('.detail__title')).toHaveText('2024 京都之行')
    await expect(page.locator('.photo-cell')).toHaveCount(6)
    await page.locator('.photo-cell').first().click()
    const lightbox = page.getByRole('dialog', { name: '图片查看器' })
    await expect(lightbox).toBeVisible()
    await expect(lightbox).toContainText('哲学之道')
    await lightbox.getByRole('button', { name: '下一张' }).click()
    await expect(lightbox).toContainText('清水寺的黄昏')
    await lightbox.getByRole('button', { name: '上一张' }).click()
    await expect(lightbox).toContainText('哲学之道')
    await page.keyboard.press('Escape')
    await expect(lightbox).toBeHidden()

    // Shorts: vertical feed, next/prev and like/mute actions.
    await page.goto('/shorts')
    const shorts = page.locator('.shorts-page')
    await expect(shorts.locator('.shorts-video')).toBeVisible({ timeout: 20_000 })
    const index = shorts.locator('.shorts-index')
    await expect(index).toContainText('1 /')
    await shorts.getByRole('button', { name: '下一条' }).click()
    await expect(index).toContainText('2 /')
    await shorts.getByRole('button', { name: '上一条' }).click()
    await expect(index).toContainText('1 /')
    const likeButton = shorts.locator('.rail-btn').first()
    const likedBefore = await likeButton.getAttribute('class')
    await likeButton.click()
    await expect(likeButton).not.toHaveAttribute('class', likedBefore || '')
    await likeButton.click()
    await shorts.getByRole('button', { name: '查看详情' }).click()
    await expect(page).toHaveURL(/\/item\//)

    // My page: profile, history/favorites tabs, entries to collections & settings, logout.
    await page.goto('/me')
    await expect(page.locator('.profile__name h1')).toHaveText('拾光主人')
    await expect(page.locator('.tabs .tab-btn').first()).toHaveClass(/active/)
    await expect(page.locator('.h-card').first()).toBeVisible()
    await page.locator('.tabs .tab-btn').filter({ hasText: '我的收藏' }).click()
    await expect(page.locator('.fav-grid .pcard').first()).toBeVisible()
    await expect(page.locator('.profile__actions a[href="/collections"]')).toBeVisible()
    await expect(page.locator('.profile__actions a[href="/settings"]')).toBeVisible()
    await expect(page.locator('.profile__actions a[href="/admin/"]')).toBeVisible()
    await page.locator('.side-logout').click()
    await expect(page).toHaveURL(/\/login/)
    await loginWeb(page)
  })
})
