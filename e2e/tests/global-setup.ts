import { seed } from '../scripts/seed.mjs'

export default async function globalSetup() {
  const baseURL = process.env.E2E_BASE_URL || `http://127.0.0.1:${process.env.E2E_PORT || 8123}`
  // The webServer is already healthy when globalSetup runs; seeding uses the public API only.
  // @ts-expect-error -- plain ESM module without type declarations
  await seed(baseURL)
}
