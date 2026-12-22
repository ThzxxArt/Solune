import { reactive } from 'vue'
import { vi } from 'vitest'

export const route = reactive<{ name: string; meta: Record<string, any>; params: Record<string, any>; path: string }>({
  name: 'dashboard',
  meta: {},
  params: {},
  path: '/',
})

export const push = vi.fn(async () => undefined)
export const replace = vi.fn(async () => undefined)

export function useRoute() {
  return route
}

export function useRouter() {
  return { push, replace }
}

export function resetRouterMock() {
  route.name = 'dashboard'
  route.meta = {}
  route.params = {}
  route.path = '/'
}
