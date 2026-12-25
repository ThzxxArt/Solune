import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig } from '@playwright/test'

const here = path.dirname(fileURLToPath(import.meta.url))
// Chromium cancels downloads when the download folder lives on some mounts (e.g. WSL /mnt/d),
// so always stage browser downloads in the OS temp directory.
const downloadsDir = process.env.E2E_DOWNLOADS_DIR || path.join(os.tmpdir(), 'solune-e2e-downloads')
fs.mkdirSync(downloadsDir, { recursive: true })
const port = process.env.E2E_PORT || '8123'
const baseURL = process.env.E2E_BASE_URL || `http://127.0.0.1:${port}`
const docsMode = process.env.E2E_DOCS === '1'
const basePathPort = process.env.E2E_BASEPATH_PORT || '8124'
const basePathRoot = process.env.E2E_BASEPATH_ROOT || `http://127.0.0.1:${basePathPort}`
const inheritedEnv = Object.fromEntries(
  Object.entries(process.env).filter(([, value]) => value !== undefined),
) as Record<string, string>
const sharedWebServer = {
  command: 'node scripts/start-server.mjs',
  url: `${baseURL}/healthz`,
  reuseExistingServer: !process.env.CI || docsMode,
  timeout: 180_000,
  stdout: 'ignore',
  stderr: 'pipe',
} as const
const basePathWebServer = {
  command: 'node scripts/start-server.mjs',
  url: `${basePathRoot}/solune/healthz`,
  env: {
    ...inheritedEnv,
    E2E_PORT: basePathPort,
    E2E_DATA_DIR: path.join(here, '.data-basepath'),
    E2E_SOLUNE_BASE_PATH: '/solune',
  },
  reuseExistingServer: !process.env.CI,
  timeout: 180_000,
  stdout: 'ignore',
  stderr: 'pipe',
} as const

export default defineConfig({
  testDir: './tests',
  testIgnore: docsMode ? [] : ['**/docs.screenshots.spec.ts'],
  timeout: 120_000,
  expect: {
    timeout: 10_000,
    toHaveScreenshot: {
      maxDiffPixelRatio: 0.02,
      animations: 'disabled',
      caret: 'hide',
    },
  },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  forbidOnly: !!process.env.CI,
  outputDir: 'test-results',
  reporter: process.env.CI
    ? [
        ['list'],
        ['html', { open: 'never', outputFolder: 'playwright-report' }],
        ['junit', { outputFile: 'test-results/junit.xml' }],
      ]
    : [['list']],
  globalSetup: './tests/global-setup.ts',
  use: {
    baseURL,
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
    viewport: { width: 1440, height: 900 },
    reducedMotion: 'reduce',
    colorScheme: 'dark',
    actionTimeout: 20_000,
    navigationTimeout: 45_000,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off',
    launchOptions: {
      args: ['--autoplay-policy=no-user-gesture-required', '--disable-dev-shm-usage', '--no-sandbox'],
      downloadsPath: downloadsDir,
    },
  },
  webServer: docsMode ? sharedWebServer : [sharedWebServer, basePathWebServer],
})
