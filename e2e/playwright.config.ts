import { defineConfig } from '@playwright/test'

const port = process.env.E2E_PORT || '8123'
const baseURL = process.env.E2E_BASE_URL || `http://127.0.0.1:${port}`
const docsMode = process.env.E2E_DOCS === '1'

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
    },
  },
  webServer: {
    command: 'node scripts/start-server.mjs',
    url: `${baseURL}/healthz`,
    reuseExistingServer: !process.env.CI || docsMode,
    timeout: 180_000,
    stdout: 'ignore',
    stderr: 'pipe',
  },
})
