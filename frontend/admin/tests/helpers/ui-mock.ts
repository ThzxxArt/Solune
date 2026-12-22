import { vi } from 'vitest'

export const message = {
  success: vi.fn(),
  error: vi.fn(),
  warning: vi.fn(),
  info: vi.fn(),
}

export const dialog = {
  warning: vi.fn(),
  error: vi.fn(),
  info: vi.fn(),
  success: vi.fn(),
}

export const notification = {
  create: vi.fn(),
}

export const themeOverrides = {}

export const darkTheme = {}
