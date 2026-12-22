import { vi } from 'vitest'

export const api = vi.fn()

export class ApiError extends Error {
  status: number
  code: string
  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

export function errorText(error: unknown): string {
  return error instanceof Error ? error.message : '操作失败'
}

let token = ''

export const tokenStore = {
  get: vi.fn(() => token),
  set: vi.fn((value: string) => {
    token = value
  }),
  clear: vi.fn(() => {
    token = ''
  }),
}

export const refreshSession = vi.fn(async () => null)

export const API_BASE = '/api/v1'

export function resetApiMockState() {
  token = ''
}
