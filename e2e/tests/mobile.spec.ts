import { expect, test } from '@playwright/test'
import {
  apiLogin,
  expectNoHorizontalOverflow,
  findItemByTitle,
  firstEpisode,
  freezeClock,
  loginWeb,
} from './helpers'

test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })

test.describe('移动端', () => {
  test('底部导航、首页、短视频与音乐页面无横向溢出', async ({ page, request }) => {
    await freezeClock(page)
    await loginWeb(page)
    await expectNoHorizontalOverflow(page)

    const tabbar = page.locator('.tabbar')
    await expect(tabbar).toBeVisible()
    await expect(tabbar.locator('.tab')).toHaveCount(5)
    await expect(tabbar.locator('.tab').filter({ hasText: '首页' })).toHaveClass(/active/)

    // Tab bar navigation: shorts → music → me → home.
    await tabbar.locator('.tab').filter({ hasText: '短视频' }).click()
    await expect(page).toHaveURL(/\/shorts$/)
    await expect(page.locator('.shorts-video')).toBeVisible({ timeout: 20_000 })
    await expectNoHorizontalOverflow(page)
    await tabbar.locator('.tab').filter({ hasText: '音乐' }).click()
    await expect(page).toHaveURL(/\/music$/)
    await expect(page.locator('.music-grid .pcard').first()).toBeVisible()
    await expectNoHorizontalOverflow(page)
    await tabbar.locator('.tab').filter({ hasText: '我的' }).click()
    await expect(page).toHaveURL(/\/me$/)
    await expect(page.locator('.profile__name')).toBeVisible()
    await expectNoHorizontalOverflow(page)

    // Mobile topbar search entry opens the global palette.
    await tabbar.locator('.tab').filter({ hasText: '首页' }).click()
    await expect(page.locator('.hero')).toBeVisible()
    await page.locator('.topbar .search-trigger, .search-trigger').first().click()
    await expect(page.locator('.palette')).toBeVisible()
    await page.locator('.palette input').fill('漫长的季节')
    await expect(page.locator('.palette__item').filter({ hasText: '漫长的季节' }).first()).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(page.locator('.palette')).toBeHidden()

    // Grid browsing on a phone keeps its layout without horizontal scrolling.
    const session = await apiLogin(request)
    const movieLibrary = await (await request.get('/api/v1/libraries', { headers: { Authorization: `Bearer ${session.accessToken}` } })).json()
    const movie = movieLibrary.items.find((library: any) => library.kind === 'movie')
    await page.goto(`/browse/${movie.id}`)
    await expect(page.locator('.grid .pcard').first()).toBeVisible()
    await expectNoHorizontalOverflow(page)
  })

  test('播放器触摸手势：右半屏音量、左半屏亮度、长按 2× 倍速、横滑快进', async ({ page, context, request }) => {
    await freezeClock(page)
    const session = await apiLogin(request)
    const movie = await findItemByTitle(request, session.accessToken, 'movie', '让子弹飞')
    await loginWeb(page)

    await page.goto(`/play/${movie.id}`)
    await expect(page.locator('.art-video')).toBeVisible({ timeout: 30_000 })
    await page.waitForFunction(
      () => {
        const video = document.querySelector('video')
        return !!video && video.readyState >= 1 && Number.isFinite(video.duration) && video.duration > 0
      },
      undefined,
      { timeout: 30_000 },
    )
    const client = await context.newCDPSession(page)

    async function touch(type: 'touchStart' | 'touchMove' | 'touchEnd', x = 0, y = 0): Promise<void> {
      await client.send('Input.dispatchTouchEvent', {
        type,
        touchPoints: type === 'touchEnd' ? [] : [{ x, y, id: 1 }],
      })
    }

    async function drag(x: number, fromY: number, toY: number, steps = 6): Promise<void> {
      await touch('touchStart', x, fromY)
      for (let index = 1; index <= steps; index += 1) {
        const y = fromY + ((toY - fromY) * index) / steps
        await touch('touchMove', x, y)
        await page.waitForTimeout(20)
      }
    }

    await page.mouse.move(195, 420)
    await expect(page.locator('.player-top__title strong')).toBeVisible()
    const titleBox = await page.locator('.player-top__title strong').boundingBox()
    expect(titleBox?.width || 0).toBeGreaterThan(40)
    const actionsBox = await page.locator('.player-top__actions').boundingBox()
    expect(actionsBox?.x || 0).toBeGreaterThanOrEqual(0)
    expect((actionsBox?.x || 0) + (actionsBox?.width || 0)).toBeLessThanOrEqual(390.5)
    expect(await page.locator('.player-top__actions .player-pill').count()).toBeGreaterThanOrEqual(6)

    // Right half, swipe up → volume HUD.
    await drag(320, 540, 360)
    const hud = page.locator('.player-hud')
    await expect(hud).toBeVisible({ timeout: 4000 })
    await expect(hud).toContainText('音量')
    await expect(hud).toContainText(/%/)
    const volumeAfter = await page.evaluate(() => (document.querySelector('video') as HTMLVideoElement).volume)
    expect(volumeAfter).toBeGreaterThan(0.06)
    await touch('touchEnd')
    await expect(hud).toBeHidden({ timeout: 3000 })

    // Left half, swipe down → brightness HUD.
    await drag(70, 360, 540)
    await expect(hud).toBeVisible({ timeout: 4000 })
    await expect(hud).toContainText('亮度')
    const brightness = await page.evaluate(() => localStorage.getItem('solune.brightness'))
    expect(brightness).not.toBeNull()
    expect(Number(brightness)).toBeLessThan(1)
    await touch('touchEnd')
    await expect(hud).toBeHidden({ timeout: 3000 })

    // Long press (no movement) while playing → 2× speed boost, released on touch end.
    await page.evaluate(() => {
      const video = document.querySelector('video') as HTMLVideoElement
      void video.play()
    })
    await page.waitForTimeout(200)
    await touch('touchStart', 195, 420)
    await expect(hud).toContainText('2× 倍速播放中', { timeout: 4000 })
    expect(await page.evaluate(() => (document.querySelector('video') as HTMLVideoElement).playbackRate)).toBe(2)
    await touch('touchEnd')
    await expect
      .poll(async () => page.evaluate(() => (document.querySelector('video') as HTMLVideoElement).playbackRate), {
        timeout: 3000,
      })
      .toBe(1)

    // Horizontal swipe on a paused video → seek HUD and jump forward on release.
    await page.evaluate(() => {
      const video = document.querySelector('video') as HTMLVideoElement
      video.pause()
      video.currentTime = 1
    })
    await page.waitForTimeout(300)
    await touch('touchStart', 140, 420)
    for (const x of [160, 190, 220, 250]) {
      await touch('touchMove', x, 420)
      await page.waitForTimeout(20)
    }
    await expect(hud).toContainText(/快进|快退/)
    await touch('touchEnd')
    await expect
      .poll(async () => page.evaluate(() => (document.querySelector('video') as HTMLVideoElement).currentTime), {
        timeout: 4000,
      })
      .toBeGreaterThan(1.5)

    // Playback info / party controls remain reachable on a small screen.
    await page.mouse.move(195, 420)
    await expect(page.locator('.player-pill').filter({ hasText: '播放信息' })).toBeVisible()
    const episodes = await firstEpisode(request, session.accessToken, '漫长的季节', 1)
    expect(episodes.episode.id).toBeTruthy()
  })
})
