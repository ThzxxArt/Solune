import { describe, expect, it, vi } from 'vitest'

const created = vi.hoisted(() => ({
  use: vi.fn(),
  mount: vi.fn(),
}))

const createAppMock = vi.hoisted(() => vi.fn(() => created))
const routerMock = vi.hoisted(() => ({ install: vi.fn() }))
const piniaMock = vi.hoisted(() => ({ install: vi.fn() }))

vi.mock('vue', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue')>()
  return { ...actual, createApp: createAppMock }
})
vi.mock('pinia', () => ({ createPinia: () => piniaMock }))

vi.mock('@/App.vue', () => ({ default: { name: 'MockApp' } }))
vi.mock('@/router', () => ({ default: routerMock }))
vi.mock('@/style.css', () => ({}))

describe('main.ts', () => {
  it('creates the app, registers pinia and router, and mounts to #app', async () => {
    await import('@/main')

    expect(createAppMock).toHaveBeenCalledTimes(1)
    expect(createAppMock).toHaveBeenCalledWith({ name: 'MockApp' })
    expect(created.use).toHaveBeenCalledTimes(2)
    expect(created.use.mock.calls[0][0]).toBe(piniaMock)
    expect(created.use.mock.calls[1][0]).toBe(routerMock)
    expect(created.mount).toHaveBeenCalledWith('#app')
    expect(created.mount).toHaveBeenCalledTimes(1)
  }, 20000)
})
