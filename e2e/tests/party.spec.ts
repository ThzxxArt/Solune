import { expect, test } from '@playwright/test'
import { GUEST, apiLogin, firstEpisode, freezeClock, loginWeb } from './helpers'

async function waitForPlayableVideo(page: import('@playwright/test').Page): Promise<void> {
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

test('一起看：房主创建放映厅，访客通过邀请链接加入并同步播放与聊天', async ({ page, browser, request, baseURL }) => {
  const session = await apiLogin(request)
  const { episode } = await firstEpisode(request, session.accessToken, '漫长的季节', 1)

  // ---- Host creates the room -------------------------------------------------
  await freezeClock(page)
  await loginWeb(page)
  await page.goto(`/play/${episode.id}`)
  await waitForPlayableVideo(page)
  await page.mouse.move(720, 450)
  await page.locator('.player-pill').filter({ hasText: '一起看' }).click()
  const hostParty = page.locator('.player-party')
  await expect(hostParty).toBeVisible()
  await expect(hostParty.locator('.party-head')).toContainText('你是房主')
  await expect(hostParty.locator('.party-conn')).toContainText('已同步')
  const inviteLink = (await hostParty.locator('.party-invite__link').innerText()).trim()
  expect(inviteLink).toMatch(/\/play\/[^?]+\?party=[A-Z0-9]{4,}/)

  // ---- Guest logs in with a second account and joins via the invite link -----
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
  await waitForPlayableVideo(guestPage)
  const guestParty = guestPage.locator('.player-party')
  await expect(guestParty).toBeVisible({ timeout: 12_000 })
  await expect(guestParty.locator('.party-head')).toContainText('跟随房主播放')
  await expect(guestParty.locator('.party-conn')).toContainText('已同步')
  await expect(guestParty.locator('.party-member')).toHaveCount(2)
  await expect(hostParty.locator('.party-member')).toHaveCount(2)
  await expect(hostParty.locator('.party-member').filter({ hasText: '访客小林' })).toHaveCount(1)
  await expect(guestParty.locator('.party-member').filter({ hasText: '拾光主人' })).toHaveCount(1)

  // ---- Chat is broadcast in both directions ----------------------------------
  const hostInput = hostParty.locator('.party-form input')
  await hostInput.fill('大家好，准备开看！')
  await hostInput.press('Enter')
  await expect(hostParty.locator('.party-msg').filter({ hasText: '大家好，准备开看！' })).toBeVisible()
  await expect(guestParty.locator('.party-msg').filter({ hasText: '大家好，准备开看！' })).toBeVisible()

  const guestInput = guestParty.locator('.party-form input')
  await guestInput.fill('收到，同步成功！')
  await guestInput.press('Enter')
  await expect(guestParty.locator('.party-msg').filter({ hasText: '收到，同步成功！' })).toBeVisible()
  await expect(hostParty.locator('.party-msg').filter({ hasText: '收到，同步成功！' })).toBeVisible()
  await expect(guestParty.locator('.party-msg.mine')).toContainText('收到，同步成功！')

  // ---- Host pause is mirrored by the guest ------------------------------------
  await page.evaluate(() => {
    const video = document.querySelector('video') as HTMLVideoElement
    video.pause()
  })
  await expect
    .poll(async () => guestPage.evaluate(() => (document.querySelector('video') as HTMLVideoElement).paused), {
      timeout: 8000,
    })
    .toBe(true)

  // ---- Host seek + play: the guest follows both position and play state -------
  await page.evaluate(() => {
    const video = document.querySelector('video') as HTMLVideoElement
    video.currentTime = 2.6
    void video.play()
  })
  await expect
    .poll(
      async () =>
        guestPage.evaluate(() => {
          const video = document.querySelector('video') as HTMLVideoElement
          return Number(video.currentTime.toFixed(1))
        }),
      { timeout: 8000 },
    )
    .toBeGreaterThan(1.8)
  await expect
    .poll(async () => guestPage.evaluate(() => (document.querySelector('video') as HTMLVideoElement).paused), {
      timeout: 8000,
    })
    .toBe(false)

  // Pause again before the short demo clip reaches its end (avoids end-of-video states).
  await page.evaluate(() => {
    const video = document.querySelector('video') as HTMLVideoElement
    video.pause()
  })
  await expect
    .poll(async () => guestPage.evaluate(() => (document.querySelector('video') as HTMLVideoElement).paused), {
      timeout: 8000,
    })
    .toBe(true)

  // ---- Copy invite link uses the clipboard & shows feedback -------------------
  await page.context().grantPermissions(['clipboard-read', 'clipboard-write'])
  await hostParty.locator('.party-copy').click()
  await expect(hostParty.locator('.party-copy')).toContainText('已复制')
  const copied = await page.evaluate(() => navigator.clipboard.readText())
  expect(copied).toBe(inviteLink)

  // ---- Host ends the room; guest leaves cleanly -------------------------------
  await hostParty.locator('.party-leave').click()
  await expect(hostParty).toBeHidden()
  await expect(page.locator('.player-pill').filter({ hasText: '一起看' })).not.toHaveClass(/on/)
  if (await guestParty.isVisible().catch(() => false)) {
    await guestParty.locator('.party-leave').click().catch(() => undefined)
  }
  await guestContext.close()
})
