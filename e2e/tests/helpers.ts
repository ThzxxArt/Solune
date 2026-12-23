import { expect, type APIRequestContext, type Locator, type Page } from '@playwright/test'

export const ADMIN = { username: 'admin', password: 'solune-admin-123', displayName: '拾光主人' }
export const GUEST = { username: 'guest', password: 'guest-password-1', displayName: '访客小林' }

/** A fixed evening instant so greetings ("晚上好") and relative times are deterministic. */
export const FIXED_TIME = new Date('2026-06-18T20:00:00+08:00')

export interface Session {
  accessToken: string
  refreshToken: string
  user: { id: string; username: string; role: string; displayName?: string }
}

export interface ItemSummary {
  id: string
  title: string
  kind: string
  year?: number | null
  poster?: string | null
  backdrop?: string | null
  [key: string]: unknown
}

/** Fix `Date.now()` / `new Date()` on the page while leaving timers running normally. */
export async function freezeClock(page: Page): Promise<void> {
  await page.clock.setFixedTime(FIXED_TIME)
}

export async function loginWeb(page: Page, user: { username: string; password: string } = ADMIN): Promise<void> {
  await page.goto('/login')
  await page.locator('input[autocomplete="username"]').fill(user.username)
  await page.locator('input[autocomplete="current-password"]').fill(user.password)
  await page.locator('button.form__submit').click()
  await expect(page).toHaveURL(/\/$/)
  await expect(page.locator('.hero, .welcome').first()).toBeVisible()
  const tour = page.locator('[data-testid="onboarding-tour"]')
  if (await tour.isVisible().catch(() => false)) {
    await tour.locator('.tour__skip').click()
    await expect(tour).toBeHidden()
  }
}

export async function loginAdmin(page: Page, user: { username: string; password: string } = ADMIN): Promise<void> {
  await page.goto('/admin/login')
  await page.getByPlaceholder('管理员用户名').fill(user.username)
  await page.getByPlaceholder('密码', { exact: true }).fill(user.password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(/\/admin\/?$/)
  await expect(page.locator('.admin-shell')).toBeVisible()
}

export async function apiLogin(request: APIRequestContext, user: { username: string; password: string } = ADMIN): Promise<Session> {
  const response = await request.post('/api/v1/auth/login', {
    data: { username: user.username, password: user.password, deviceName: 'Playwright E2E' },
  })
  expect(response.ok(), await response.text()).toBeTruthy()
  return (await response.json()) as Session
}

export async function apiCall<T = any>(
  request: APIRequestContext,
  method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE',
  path: string,
  token: string,
  data?: unknown,
): Promise<T> {
  const response = await request.fetch(`/api/v1${path}`, {
    method,
    headers: { Authorization: `Bearer ${token}`, Accept: 'application/json' },
    data: data === undefined ? undefined : data,
  })
  expect(response.ok(), `${method} ${path} → ${response.status()}: ${await response.text()}`).toBeTruthy()
  return (await response.json()) as T
}

export async function libraries(request: APIRequestContext, token: string): Promise<any[]> {
  const data = await apiCall<{ items: any[] }>(request, 'GET', '/libraries', token)
  return data.items
}

export async function findLibraryByKind(request: APIRequestContext, token: string, kind: string): Promise<any> {
  const all = await libraries(request, token)
  const library = all.find((entry) => entry.kind === kind)
  expect(library, `library of kind ${kind}`).toBeTruthy()
  return library
}

export async function libraryItems(
  request: APIRequestContext,
  token: string,
  libraryId: string,
  params: Record<string, string | number> = {},
): Promise<any[]> {
  const query = new URLSearchParams({ page_size: '100', ...Object.fromEntries(Object.entries(params).map(([k, v]) => [k, String(v)])) })
  const data = await apiCall<{ items: any[] }>(request, 'GET', `/libraries/${libraryId}/items?${query.toString()}`, token)
  return data.items
}

export async function findItemByTitle(
  request: APIRequestContext,
  token: string,
  libraryKind: string,
  title: string,
): Promise<ItemSummary> {
  const library = await findLibraryByKind(request, token, libraryKind)
  const items = await libraryItems(request, token, library.id)
  const found = items.find((item) => item.title === title)
  expect(found, `item ${libraryKind}/${title}`).toBeTruthy()
  return found as ItemSummary
}

export async function itemDetail(request: APIRequestContext, token: string, itemId: string): Promise<any> {
  const data = await apiCall<{ item: any }>(request, 'GET', `/items/${itemId}`, token)
  return data.item
}

/** First episode of the first season of a series (by series title). */
export async function firstEpisode(
  request: APIRequestContext,
  token: string,
  seriesTitle: string,
  episodeIndex = 0,
): Promise<{ series: any; season: any; episode: any }> {
  const series = await findItemByTitle(request, token, 'series', seriesTitle)
  const detail = await itemDetail(request, token, series.id)
  const season = detail.children[0]
  const seasonDetail = await itemDetail(request, token, season.id)
  return { series, season: seasonDetail, episode: seasonDetail.children[episodeIndex] }
}

/** Restore the canonical seeded watch progress (player tests may finish videos as a side effect). */
export async function resetSeededProgress(
  request: APIRequestContext,
  token: string,
): Promise<void> {
  const long = await firstEpisode(request, token, '漫长的季节', 0)
  const longEpisodes = long.season.children
  await apiCall(request, 'POST', '/playback/progress', token, {
    itemId: longEpisodes[0].id,
    positionMs: 2_640_000,
    durationMs: 2_640_000,
    finished: true,
  })
  await apiCall(request, 'POST', '/playback/progress', token, {
    itemId: longEpisodes[1].id,
    positionMs: 1_108_800,
    durationMs: 2_640_000,
    finished: false,
  })
  const qyn = await firstEpisode(request, token, '庆余年', 0)
  await apiCall(request, 'POST', '/playback/progress', token, {
    itemId: qyn.season.children[0].id,
    positionMs: 1_728_000,
    durationMs: 2_700_000,
    finished: false,
  })
  const bullet = await findItemByTitle(request, token, 'movie', '让子弹飞')
  await apiCall(request, 'POST', '/playback/progress', token, {
    itemId: bullet.id,
    positionMs: 5_600_000,
    durationMs: 7_920_000,
    finished: false,
  })
}

/** Stop every active playback session so admin overview screenshots stay deterministic. */
export async function quiescePlayback(request: APIRequestContext, token: string): Promise<void> {
  const overview = await apiCall<{ activeSessions: any[] }>(request, 'GET', '/admin/overview', token)
  for (const session of overview.activeSessions || []) {
    await request.post(`/api/v1/playback/sessions/${session.id}/stop`, {
      headers: { Authorization: `Bearer ${token}` },
    })
  }
}

export async function findCollection(
  request: APIRequestContext,
  token: string,
  name: string,
): Promise<any> {
  const data = await apiCall<{ items: any[] }>(request, 'GET', '/me/collections', token)
  const collection = data.items.find((entry) => entry.name === name)
  expect(collection, `collection ${name}`).toBeTruthy()
  return collection
}

/** Wait for Vue to settle pending route data by waiting for network idle. */
export async function gotoApp(page: Page, path: string): Promise<void> {
  await page.goto(path, { waitUntil: 'domcontentloaded' })
  await page.waitForLoadState('networkidle').catch(() => undefined)
}

/** Pause every <video> on the page and optionally seek to a fixed timestamp for stable frames. */
export async function freezeVideos(page: Page, time = 0): Promise<void> {
  await page.evaluate(async (targetTime) => {
    const videos = Array.from(document.querySelectorAll('video')) as HTMLVideoElement[]
    await Promise.all(
      videos.map(
        (video) =>
          new Promise<void>((resolve) => {
            try {
              video.pause()
            } catch {
              /* ignore */
            }
            if (!Number.isFinite(targetTime)) {
              resolve()
              return
            }
            let settled = false
            const done = () => {
              if (settled) return
              settled = true
              resolve()
            }
            video.addEventListener('seeked', done, { once: true })
            try {
              video.currentTime = targetTime
            } catch {
              done()
            }
            window.setTimeout(done, 700)
          }),
      ),
    )
  }, time)
}

/** Mask date/time cells (e.g. admin tables) whose absolute timestamps change on every run. */
export function dateCells(page: Page): Locator[] {
  return [page.locator('td').filter({ hasText: /^\d{4}\/\d{1,2}\/\d{1,2}/ })]
}

export async function expectNoHorizontalOverflow(page: Page): Promise<void> {
  const overflow = await page.evaluate(() => {
    const doc = document.documentElement
    return { scrollWidth: doc.scrollWidth, clientWidth: doc.clientWidth }
  })
  expect(overflow.scrollWidth, 'page should not overflow horizontally').toBeLessThanOrEqual(overflow.clientWidth + 1)
}
