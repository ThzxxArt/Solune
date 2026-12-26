import { expect, test } from '@playwright/test'
import { GUEST, apiCall, apiLogin, freezeClock, loginAdmin } from './helpers'

async function navTo(page: import('@playwright/test').Page, label: string): Promise<void> {
  await page.locator('.admin-nav__item').filter({ hasText: label }).click()
}

test.describe('管理后台', () => {
  test('管理员登录 → 总览仪表盘与侧边导航', async ({ page }) => {
    await freezeClock(page)
    await loginAdmin(page)
    await expect(page.locator('.admin-top__title h2')).toHaveText('总览')
    await expect(page.locator('.admin-user__meta')).toContainText('拾光主人')

    // Stat cards reflect the seeded dataset.
    await expect(page.locator('.stat-grid .stat-card')).toHaveCount(5)
    await expect(page.locator('.stat-grid')).toContainText('条目总数')
    await expect(page.locator('.stat-grid')).toContainText('注册用户')
    await expect(page.locator('.stat-card').filter({ hasText: '注册用户' })).toContainText('2')
    await expect(page.locator('.stat-card').filter({ hasText: '待确认' })).toContainText('0')

    // Health, library distribution, recent items, jobs and sessions panels.
    await expect(page.locator('.lib-bar')).toHaveCount(7)
    await expect(page.locator('.health')).toContainText('ffmpeg / ffprobe')
    await expect(page.locator('.health')).toContainText(/\d+ 个运行中/)
    await expect(page.locator('.recent-list li').first()).toBeVisible()
    await expect(page.locator('.job-list li').first()).toBeVisible()
    await expect(page.locator('.panel').filter({ hasText: '正在播放' })).toContainText('当前没有正在播放的会话')

    // Quick action buttons navigate.
    await page.locator('.quick').filter({ hasText: '插件中心' }).click()
    await expect(page).toHaveURL(/\/admin\/plugins$/)
    await expect(page.locator('.page-head h1')).toHaveText('插件中心')

    // Logout (with confirmation popover) returns to the login screen; wrong credentials show an inline error.
    await page.locator('.admin-logout').click()
    await page.locator('.n-popconfirm').getByRole('button', { name: /确定|确认/ }).click()
    await expect(page).toHaveURL(/\/admin\/login$/)
    await page.getByPlaceholder('管理员用户名').fill('admin')
    await page.getByPlaceholder('密码', { exact: true }).fill('wrong-password')
    await page.getByRole('button', { name: '登录', exact: true }).click()
    await expect(page.locator('.n-alert')).toContainText(/用户名或密码|错误/)
    await page.getByPlaceholder('密码', { exact: true }).fill('solune-admin-123')
    await page.getByRole('button', { name: '登录', exact: true }).click()
    await expect(page).toHaveURL(/\/admin\/?$/)
    await expect(page.locator('.admin-shell')).toBeVisible()
  })

  test('管理后台登录页：动态版本号与登录前语言切换', async ({ page }) => {
    await freezeClock(page)
    await page.goto('/admin/login')
    await expect(page.locator('.login-foot')).toContainText('v0.1.17')
    await page.locator('.login-lang').click()
    await expect(page.locator('h1')).toHaveText('Sign In to Admin')
    await expect(page.locator('.login-lang')).toHaveText('中文')
    await page.locator('.login-lang').click()
    await expect(page.locator('h1')).toHaveText('登录管理后台')
    await expect(page.locator('.login-lang')).toHaveText('EN')
  })

  test('媒体库：列表、创建弹窗与编辑弹窗', async ({ page }) => {
    await freezeClock(page)
    await loginAdmin(page)
    await navTo(page, '媒体库')
    await expect(page.locator('.page-head h1')).toHaveText('媒体库')
    const cards = page.locator('.lib-card')
    await expect(cards).toHaveCount(7)
    const movieCard = cards.filter({ hasText: '电影' }).first()
    await expect(movieCard).toContainText('部作品')
    await expect(movieCard.locator('.lib-card__paths li').first()).toBeVisible()
    await expect(cards.filter({ hasText: '电视剧' })).toContainText('部作品')

    // Create modal: validation + cancel (does not mutate server state).
    await page.getByRole('button', { name: '新建媒体库' }).click()
    const modal = page.locator('.n-modal')
    await expect(modal).toBeVisible()
    await expect(modal).toContainText('新建媒体库')
    await modal.getByPlaceholder(/例如：我的电影/).fill('E2E 测试库')
    await modal.getByRole('button', { name: '取消' }).click()
    await expect(modal).toBeHidden()
    await expect(cards).toHaveCount(7)

    // Edit modal for an existing library opens prefilled, then cancel.
    await movieCard.getByRole('button', { name: '编辑' }).click()
    await expect(modal).toBeVisible()
    await expect(modal).toContainText('编辑媒体库')
    await expect(modal.locator('input').first()).toHaveValue('电影')
    await modal.getByRole('button', { name: '取消' }).click()
    await expect(modal).toBeHidden()
  })

  test('存储：本地与远程存储后端管理', async ({ page, request }) => {
    await freezeClock(page)
    const session = await apiLogin(request)
    const authHeaders = { Authorization: `Bearer ${session.accessToken}` }
    // Remove leftover test storage from earlier runs.
    const existing = await apiCall<{ items: any[] }>(request, 'GET', '/admin/storages', session.accessToken)
    for (const row of existing.items) {
      if (row.name === 'E2E WebDAV') {
        await request.delete(`/api/v1/admin/storages/${row.id}`, { headers: authHeaders })
      }
    }
    const created = await request.post('/api/v1/admin/storages', {
      headers: authHeaders,
      data: {
        pluginId: 'storage.webdav',
        name: 'E2E WebDAV',
        config: { url: 'https://dav.example.test/media', username: 'demo', password: 'secret' },
        enabled: true,
      },
    })
    expect(created.ok()).toBeTruthy()
    const storageId = (await created.json()).storage.id
    await loginAdmin(page)
    await navTo(page, '存储')
    await expect(page.locator('.page-head h1')).toHaveText('存储')
    const cards = page.locator('.storage-card')
    await expect(cards.filter({ hasText: '本地存储' })).toHaveCount(1)
    const remote = cards.filter({ hasText: 'E2E WebDAV' })
    await expect(remote).toHaveCount(1)
    await expect(remote).toContainText('WebDAV · https://dav.example.test/media')

    // Edit the storage name via the modal.
    await remote.getByRole('button', { name: '编辑' }).click()
    const modal = page.locator('.n-modal')
    await expect(modal).toContainText('编辑存储')
    await expect(modal).toContainText('WebDAV 地址')
    await modal.locator('input').first().fill('E2E WebDAV 已更新')
    await modal.getByRole('button', { name: '保存修改' }).click()
    await expect(modal).toBeHidden()
    await expect(cards.filter({ hasText: 'E2E WebDAV 已更新' })).toHaveCount(1)

    // Create modal exposes plugin-specific fields (cancel without saving).
    await page.getByRole('button', { name: '新增存储' }).click()
    await expect(modal).toContainText('新增存储')
    await expect(modal).toContainText('WebDAV 地址')
    await modal.getByRole('button', { name: '取消' }).click()
    await expect(modal).toBeHidden()

    // Delete the test storage via the UI and verify the API reflects it.
    const updated = cards.filter({ hasText: 'E2E WebDAV 已更新' })
    await updated.getByRole('button', { name: '删除' }).click()
    await page.locator('.n-popconfirm').getByRole('button', { name: /确定|确认/ }).click()
    await expect(cards.filter({ hasText: 'E2E WebDAV 已更新' })).toHaveCount(0)
    const after = await apiCall<{ items: any[] }>(request, 'GET', '/admin/storages', session.accessToken)
    expect(after.items.find((row) => row.id === storageId)).toBeUndefined()
  })

  test('界面语言：英文界面切换与管理侧文案', async ({ page }) => {
    await freezeClock(page)
    await loginAdmin(page)
    const enButton = page.locator('.admin-top__actions button').filter({ hasText: 'EN' })
    await enButton.click()
    await expect(page.locator('.admin-top__title h2')).toHaveText('Overview')
    await expect(page.locator('.admin-nav__item').filter({ hasText: 'Libraries' })).toBeVisible()
    await expect(page.locator('.admin-nav__item').filter({ hasText: 'Storages' })).toBeVisible()
    await page.goto('/admin/storages')
    await expect(page.locator('.page-head h1')).toHaveText('Storages')
    await expect(page.locator('.storage-card').filter({ hasText: 'Local storage' })).toBeVisible()
    await page.locator('.admin-top__actions button').filter({ hasText: '中文' }).click()
    await expect(page.locator('.page-head h1')).toHaveText('存储')
  })

  test('内容管理：搜索、编辑标题并恢复原值', async ({ page, request }) => {
    await freezeClock(page)
    const resetSession = await apiLogin(request)
    const existing = await apiCall<{ items: any[] }>(
      request,
      'GET',
      '/admin/items?q=' + encodeURIComponent('盗梦空间') + '&page_size=50',
      resetSession.accessToken,
    )
    const seededDream = existing.items.find((entry) => entry.title.startsWith('盗梦空间'))
    if (seededDream) {
      await apiCall(request, 'PATCH', `/admin/items/${seededDream.id}`, resetSession.accessToken, {
        title: '盗梦空间',
        locked: [],
      })
    }
    await loginAdmin(page)
    await navTo(page, '内容')
    await expect(page.locator('.page-head h1')).toHaveText('内容管理')

    const query = page.getByPlaceholder('按标题或原始标题搜索…')
    await query.fill('盗梦空间')
    await query.press('Enter')
    const rows = page.locator('.n-data-table-tr')
    const targetRow = rows.filter({ hasText: '盗梦空间' }).first()
    await expect(targetRow).toBeVisible()
    await expect(targetRow).toContainText('电影')

    // Edit the title, save, and verify the table refreshed.
    await targetRow.getByRole('button', { name: '编辑' }).click()
    const modal = page.locator('.n-modal')
    await expect(modal).toBeVisible()
    await expect(modal).toContainText('编辑条目 · 盗梦空间')
    const titleInput = modal.locator('input').first()
    await expect(titleInput).toHaveValue('盗梦空间')
    await titleInput.fill('盗梦空间（E2E）')
    await modal.getByRole('button', { name: '保存修改' }).click()
    await expect(modal).toBeHidden()
    await expect(rows.filter({ hasText: '盗梦空间（E2E）' }).first()).toBeVisible()

    // Lock the title field via the checkbox group (toggle on and off), restore the original title.
    const editedRow = rows.filter({ hasText: '盗梦空间（E2E）' }).first()
    await editedRow.getByRole('button', { name: '编辑' }).click()
    await expect(modal).toBeVisible()
    await modal.locator('input').first().fill('盗梦空间')
    const titleLock = modal.locator('.n-checkbox').first()
    await titleLock.click()
    await expect(titleLock).toHaveClass(/n-checkbox--checked/)
    await titleLock.click()
    await expect(titleLock).not.toHaveClass(/n-checkbox--checked/)
    await modal.getByRole('button', { name: '保存修改' }).click()
    await expect(modal).toBeHidden()
    await expect(rows.filter({ hasText: '盗梦空间' }).first()).toBeVisible()
    await expect(rows.filter({ hasText: '盗梦空间（E2E）' })).toHaveCount(0)

    // Reset filters + pagination controls work; API confirms the title is back to normal.
    await page.getByRole('button', { name: '重置' }).click()
    await expect(rows.first()).toBeVisible()
    await expect(page.locator('.pager')).toContainText('第 1 /')
    const session = await apiLogin(request)
    await apiCall(request, 'PATCH', `/admin/items/${await findDreamId(request, session.accessToken)}`, session.accessToken, {
      title: '盗梦空间',
      locked: [],
    })
  })

  test('插件中心：禁用/启用、配置抽屉与重启', async ({ page, request }) => {
    await freezeClock(page)
    const resetSession = await apiLogin(request)
    const plugins = await apiCall<{ items: any[] }>(request, 'GET', '/admin/plugins', resetSession.accessToken)
    if (!plugins.items.find((entry) => entry.id === 'example.hello-ui')?.enabled) {
      await apiCall(request, 'POST', '/admin/plugins/example.hello-ui/enable', resetSession.accessToken)
    }
    await loginAdmin(page)
    await navTo(page, '插件中心')
    await expect(page.locator('.page-head h1')).toHaveText('插件中心')
    const cards = page.locator('.plugin-card')
    await expect(cards).toHaveCount(21)

    // Toggle the example UI plugin off and on again.
    const helloCard = cards.filter({ hasText: '每日拾光' }).first()
    await expect(helloCard).toBeVisible()
    await expect(helloCard).not.toHaveClass(/disabled/)
    await helloCard.locator('.n-switch').click()
    await expect(helloCard).toHaveClass(/disabled/)
    await expect(page.locator('.n-message').filter({ hasText: '已停用' })).toBeVisible()
    await helloCard.locator('.n-switch').click()
    await expect(helloCard).not.toHaveClass(/disabled/)
    await expect(page.locator('.n-message').filter({ hasText: '已启用' })).toBeVisible()

    // Filter plugins by name/status and clear the filter back to all plugins.
    await page.getByPlaceholder('搜索插件名称、ID 或描述…').fill('TMDB')
    await expect(cards).toHaveCount(1)
    await page.getByPlaceholder('搜索插件名称、ID 或描述…').fill('')
    await expect(cards).toHaveCount(21)

    // Configuration drawer for the TMDB provider.
    const tmdbCard = cards.filter({ hasText: 'TMDB' }).first()
    await expect(tmdbCard).toBeVisible()
    await tmdbCard.getByRole('button', { name: '配置' }).click()
    const drawer = page.locator('.n-drawer')
    await expect(drawer).toBeVisible()
    await expect(drawer).toContainText('配置 ·')
    await expect(drawer.locator('input').first()).toBeVisible()
    await drawer.getByRole('button', { name: '取消' }).click()
    await expect(drawer).toBeHidden()

    // Restart a plugin (hot restart, no state loss).
    await tmdbCard.getByRole('button', { name: '重启' }).click()
    await expect(page.locator('.n-message').filter({ hasText: '已重启' })).toBeVisible()

    // Extension points summary panel is rendered below the cards.
    await expect(page.locator('.panel').filter({ hasText: '扩展点' })).toContainText('metadata.provider')
  })

  test('待确认、用户、任务中心与系统页面', async ({ page, request }) => {
    await freezeClock(page)
    await loginAdmin(page)

    // Review queue: empty state for the seeded dataset.
    await navTo(page, '待确认')
    await expect(page.locator('.page-head h1')).toHaveText('待确认队列')
    await expect(page.locator('.empty-review')).toContainText('没有等待确认的条目')

    // Users table: seeded admin + guest, create/edit modals (cancelled).
    await navTo(page, '用户')
    await expect(page.locator('.page-head h1')).toHaveText('用户管理')
    const userRows = page.locator('.n-data-table-tr')
    await expect(userRows.filter({ hasText: '@admin' }).first()).toContainText('管理员')
    const guestRow = userRows.filter({ hasText: `@${GUEST.username}` }).first()
    await expect(guestRow).toContainText('普通用户')
    await guestRow.getByRole('button', { name: '编辑' }).click()
    const modal = page.locator('.n-modal')
    await expect(modal).toBeVisible()
    await expect(modal).toContainText('编辑用户')
    await modal.getByRole('button', { name: '取消' }).click()
    await expect(modal).toBeHidden()
    await page.getByRole('button', { name: '新建用户' }).click()
    await expect(modal).toBeVisible()
    await expect(modal).toContainText('新建用户')
    await modal.getByRole('button', { name: '取消' }).click()
    await expect(modal).toBeHidden()

    // Jobs center lists the scan jobs.
    await navTo(page, '任务中心')
    await expect(page.locator('.page-head h1')).toHaveText('任务中心')
    await expect(page.locator('.filters')).toContainText(/共 \d+ 个任务/)
    const jobRows = page.locator('.n-data-table-tr')
    await expect(jobRows.filter({ hasText: 'scan.library' }).first()).toBeVisible()
    await expect(jobRows.filter({ hasText: '已完成' }).first()).toBeVisible()

    // Plugin marketplace page renders (no index configured in E2E → friendly error + retry).
    await navTo(page, '插件市场')
    await expect(page.locator('.page-head h1')).toHaveText('插件市场')
    await expect(page.locator('.market-state')).toBeVisible({ timeout: 15_000 })
    await expect(page.locator('.market-state')).toContainText(/无法访问插件市场|市场里还没有插件/)

    // System page: environment, hardware encoder, extension points & audit log.
    await navTo(page, '系统')
    await expect(page.locator('.page-head h1')).toHaveText('系统')
    await expect(page.locator('.sys-grid')).toContainText('版本与运行环境')
    await expect(page.locator('.sys-grid')).toContainText('能力自检')
    await expect(page.locator('.sys-grid')).toContainText('转码编码器')
    await expect(page.locator('.sys-grid')).toContainText('插件进程沙箱')
    await expect(page.locator('.sys-grid')).toContainText('转码并发槽位')
    await expect(page.locator('.panel').filter({ hasText: '实时转码会话' })).toBeVisible()
    await expect(page.locator('.points code').first()).toBeVisible()
    await expect(page.locator('.points code').filter({ hasText: 'metadata.provider' })).toBeVisible()
    await expect(page.locator('.points code').filter({ hasText: 'storage.backend' })).toBeVisible()
    const auditPanel = page.locator('.panel').filter({ hasText: '审计日志' })
    await expect(auditPanel).toContainText(/共 \d+ 条/)
    await expect(auditPanel.locator('.n-data-table-tr').first()).toBeVisible()
    await expect(auditPanel).toContainText(/library\.|auth\.|plugin\./)
    if (await auditPanel.getByRole('button', { name: '下一页' }).isEnabled()) {
      await auditPanel.getByRole('button', { name: '下一页' }).click()
      await expect(auditPanel.locator('.pager')).toContainText('第 2 /')
    }

    // API sanity: the session used by the admin stays valid.
    const session = await apiLogin(request)
    expect(session.user.role).toBe('admin')
  })
})

async function findDreamId(request: import('@playwright/test').APIRequestContext, token: string): Promise<string> {
  const data = await apiCall<{ items: any[] }>(request, 'GET', '/admin/items?q=' + encodeURIComponent('盗梦空间') + '&page_size=20', token)
  const item = data.items.find((entry) => entry.title === '盗梦空间')
  expect(item, '盗梦空间 item exists').toBeTruthy()
  return item.id
}
