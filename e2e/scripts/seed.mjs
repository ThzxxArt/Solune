#!/usr/bin/env node
/**
 * Seeds the E2E server with a rich, deterministic dataset using only the public HTTP API.
 *
 * - generates the synthetic demo media via scripts/seed_demo.py when `demo-media/` is absent
 * - creates the admin account and disables the network-dependent Douban provider
 * - registers all seven libraries and waits for their scans
 * - adds watch progress, favorites, collections, skip marks and a second user for Watch Party
 *
 * Re-running against an already seeded server is a no-op, so local `reuseExistingServer` runs
 * stay fast.
 */
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const repoRoot = path.resolve(here, '../..')
export const MEDIA_ROOT = path.join(repoRoot, 'demo-media')

export const ADMIN = { username: 'admin', password: 'solune-admin-123', displayName: '拾光主人' }
export const GUEST = { username: 'guest', password: 'guest-password-1', displayName: '访客小林' }

export function ensureDemoMedia() {
  if (fs.existsSync(path.join(MEDIA_ROOT, 'movies')) && fs.existsSync(path.join(MEDIA_ROOT, 'series'))) {
    return
  }
  const venvPython = path.join(repoRoot, '.venv', 'bin', 'python')
  const python = fs.existsSync(venvPython) ? venvPython : 'python3'
  console.log(`[seed] demo-media missing — generating with ${python} scripts/seed_demo.py`)
  const result = spawnSync(python, ['scripts/seed_demo.py', '--out', 'demo-media'], {
    cwd: repoRoot,
    stdio: 'inherit',
  })
  if (result.status !== 0) {
    throw new Error('failed to generate demo media')
  }
}

export async function seed(baseURL = process.env.E2E_BASE_URL || `http://127.0.0.1:${process.env.E2E_PORT || 8123}`) {
  ensureDemoMedia()
  const apiRoot = `${baseURL}/api/v1`

  async function call(method, route, { token, body, expectStatus } = {}) {
    const headers = { Accept: 'application/json' }
    if (token) headers.Authorization = `Bearer ${token}`
    if (body !== undefined) headers['Content-Type'] = 'application/json'
    const response = await fetch(apiRoot + route, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    })
    const text = await response.text()
    let data
    try {
      data = text ? JSON.parse(text) : null
    } catch {
      data = text
    }
    if (expectStatus !== undefined) {
      if (response.status !== expectStatus) {
        throw new Error(`${method} ${route} → ${response.status} (expected ${expectStatus}): ${text.slice(0, 300)}`)
      }
    } else if (!response.ok) {
      throw new Error(`${method} ${route} → ${response.status}: ${text.slice(0, 300)}`)
    }
    return data
  }

  const status = await call('GET', '/auth/status')
  const auth = status.setupRequired
    ? await call('POST', '/auth/setup', { body: ADMIN })
    : await call('POST', '/auth/login', { body: { username: ADMIN.username, password: ADMIN.password } })
  const token = auth.accessToken

  // Offline & deterministic: never hit Douban from E2E runs.
  await call('PUT', '/admin/plugins/metadata.douban/config', {
    token,
    body: { config: { enabled: false } },
  })
  // Seeded accounts should not see the first-login onboarding tour during unrelated assertions.
  await call('PATCH', '/auth/me', {
    token,
    body: { preferences: { onboardingDone: true } },
  })

  const existing = await call('GET', '/admin/libraries', { token })
  if (existing.items.length > 0) {
    await ensureGuestUser()
    console.log(`[seed] server already seeded (${existing.items.length} libraries)`)
    return { seeded: false }
  }

  // ---------------------------------------------------------------------------------------
  // Libraries + scans
  // ---------------------------------------------------------------------------------------
  const librarySpecs = [
    { name: '电影', kind: 'movie', dir: 'movies' },
    { name: '电视剧', kind: 'series', dir: 'series' },
    { name: '综艺', kind: 'variety', dir: 'variety' },
    { name: '短剧', kind: 'short_drama', dir: 'short-dramas' },
    { name: '短视频', kind: 'short_video', dir: 'short-videos' },
    { name: '音乐', kind: 'music', dir: 'music' },
    { name: '图片', kind: 'photo', dir: 'photos' },
  ]
  const jobs = []
  for (const spec of librarySpecs) {
    const created = await call('POST', '/admin/libraries', {
      token,
      body: {
        name: spec.name,
        kind: spec.kind,
        paths: [{ rootPath: path.join(MEDIA_ROOT, spec.dir) }],
      },
    })
    const started = await call('POST', `/admin/libraries/${created.library.id}/scan`, {
      token,
      body: { full: false },
    })
    jobs.push({ name: spec.name, id: started.jobId })
  }

  async function waitJob(jobId, timeoutMs = 180_000) {
    const deadline = Date.now() + timeoutMs
    let last = null
    while (Date.now() < deadline) {
      const data = await call('GET', `/admin/jobs/${jobId}`, { token })
      last = data.job
      if (['succeeded', 'failed', 'cancelled'].includes(last.status)) return last
      await new Promise((resolve) => setTimeout(resolve, 400))
    }
    throw new Error(`job ${jobId} did not finish in time (last status: ${last && last.status})`)
  }

  for (const job of jobs) {
    const result = await waitJob(job.id)
    if (result.status !== 'succeeded') {
      throw new Error(`scan job for ${job.name} ended with ${result.status}: ${result.error || ''}`)
    }
    const stats = result.result || {}
    console.log(
      `[seed] scanned ${job.name}: new=${stats.new ?? 0} enriched=${stats.enriched ?? 0} files=${stats.files ?? stats.total ?? '?'}`,
    )
  }

  const libs = await call('GET', '/libraries', { token })
  const libraryByName = Object.fromEntries(libs.items.map((library) => [library.name, library]))
  for (const library of libs.items) {
    if (!library.itemCount) throw new Error(`library ${library.name} has no items after scan`)
  }

  async function itemsOf(libraryName) {
    const library = libraryByName[libraryName]
    const data = await call('GET', `/libraries/${library.id}/items?page_size=100`, { token })
    return data.items
  }
  async function findItem(libraryName, title) {
    const items = await itemsOf(libraryName)
    const found = items.find((item) => item.title === title)
    if (!found) throw new Error(`item not found: ${libraryName} / ${title}`)
    return found
  }
  async function detail(itemId) {
    return (await call('GET', `/items/${itemId}`, { token })).item
  }

  // ---------------------------------------------------------------------------------------
  // Watch progress & favorites (drives the home page rows)
  // ---------------------------------------------------------------------------------------
  async function episodesOf(libraryName, seriesTitle) {
    const series = await findItem(libraryName, seriesTitle)
    const seriesDetail = await detail(series.id)
    const seasonId = seriesDetail.children[0].id
    const seasonDetail = await detail(seasonId)
    return seasonDetail.children
  }

  const longSeasonEpisodes = await episodesOf('电视剧', '漫长的季节')
  await call('POST', '/playback/progress', {
    token,
    body: { itemId: longSeasonEpisodes[0].id, positionMs: 2_640_000, durationMs: 2_640_000, finished: true },
  })
  await call('POST', '/playback/progress', {
    token,
    body: { itemId: longSeasonEpisodes[1].id, positionMs: 1_108_800, durationMs: 2_640_000 },
  })

  const qynEpisodes = await episodesOf('电视剧', '庆余年')
  await call('POST', '/playback/progress', {
    token,
    body: { itemId: qynEpisodes[0].id, positionMs: 1_728_000, durationMs: 2_700_000 },
  })

  const bullet = await findItem('电影', '让子弹飞')
  await call('POST', '/playback/progress', {
    token,
    body: { itemId: bullet.id, positionMs: 5_600_000, durationMs: 7_920_000 },
  })

  for (const [libraryName, title] of [
    ['电影', '让子弹飞'],
    ['电影', '千与千寻'],
    ['电影', '流浪地球'],
    ['电视剧', '三体'],
    ['电视剧', '漫长的季节'],
  ]) {
    const item = await findItem(libraryName, title)
    await call('POST', `/items/${item.id}/favorite`, { token })
  }

  // ---------------------------------------------------------------------------------------
  // Collections (片单)
  // ---------------------------------------------------------------------------------------
  const collectionSpecs = [
    {
      name: '周末重温',
      description: '经典华语电影与剧集，适合周末一口气重温。',
      entries: [
        ['电影', '让子弹飞'],
        ['电影', '千与千寻'],
        ['电视剧', '漫长的季节'],
      ],
    },
    {
      name: '科幻宇宙',
      description: '从行星发动机到三体文明，关于星辰与未来的想象。',
      entries: [
        ['电影', '流浪地球'],
        ['电影', '盗梦空间'],
        ['电视剧', '三体'],
      ],
    },
    {
      name: '深夜治愈',
      description: '夜色里的一点温柔：动画、古装与轻音乐。',
      entries: [
        ['电影', '千与千寻'],
        ['电视剧', '庆余年'],
        ['音乐', '夜航'],
      ],
    },
  ]
  for (const spec of collectionSpecs) {
    const created = await call('POST', '/me/collections', {
      token,
      body: { name: spec.name, description: spec.description },
    })
    for (const [libraryName, title] of spec.entries) {
      const item = await findItem(libraryName, title)
      await call('POST', `/me/collections/${created.collection.id}/items`, {
        token,
        body: { itemId: item.id },
      })
    }
  }

  // ---------------------------------------------------------------------------------------
  // Skip marks on a series (episodes inherit marks from their series)
  // ---------------------------------------------------------------------------------------
  await call('PUT', `/items/${longSeasonEpisodes[1].id}/skip-marks/intro`, {
    token,
    body: { startMs: 1000, endMs: 4000 },
  })
  await call('PUT', `/items/${longSeasonEpisodes[1].id}/skip-marks/outro`, {
    token,
    body: { startMs: 6300, endMs: 7700 },
  })

  await ensureGuestUser()
  console.log('[seed] done')

  async function ensureGuestUser() {
    const users = await call('GET', '/admin/users', { token })
    if (!users.items.some((user) => user.username === GUEST.username)) {
      await call('POST', '/admin/users', { token, body: GUEST })
    }
    const guestLogin = await call('POST', '/auth/login', {
      body: { username: GUEST.username, password: GUEST.password, deviceName: 'seed' },
    })
    await call('PATCH', '/auth/me', {
      token: guestLogin.accessToken,
      body: { preferences: { onboardingDone: true } },
    })
  }

  return { seeded: true }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  seed().catch((error) => {
    console.error('[seed] failed:', error)
    process.exit(1)
  })
}
