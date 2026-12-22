import { describe, expect, it } from 'vitest'
import { darkTheme as naiveDarkTheme, zhCN, dateZhCN } from 'naive-ui'

vi.mock('naive-ui', () => import('./helpers/naive-mock'))

describe('ui theme module', () => {
  it('exposes theme overrides and discrete APIs', async () => {
    const ui = await import('@/ui')
    expect(ui.darkTheme).toBeTruthy()
    expect(ui.darkTheme).not.toBeUndefined()
    expect(ui.themeOverrides.common?.primaryColor).toBe('#f6b64b')
    expect(ui.themeOverrides.common?.bodyColor).toBe('transparent')
    expect(ui.themeOverrides.Card?.borderRadius).toBe('18px')
    expect(ui.themeOverrides.Button?.fontWeight).toBe('600')
    expect(ui.themeOverrides.DataTable?.tdColor).toBe('transparent')
    expect(ui.themeOverrides.Tag?.borderRadius).toBe('8px')
    expect(ui.themeOverrides.Dialog?.color).toBe('#11162b')
    expect(typeof ui.message.success).toBe('function')
    expect(typeof ui.dialog.warning).toBe('function')
    expect(typeof ui.notification.create).toBe('function')
    expect(naiveDarkTheme).toBeTruthy()
    expect(zhCN).toBeTruthy()
    expect(dateZhCN).toBeTruthy()
  })
})
