import { defineConfig, devices } from '@playwright/test'

export default defineConfig({
  testDir: './tests/e2e',
  workers: 1,
  timeout: 30_000,
  use: {
    baseURL: process.env.SKU_E2E_URL ?? 'http://localhost:8080',
    ...devices['Desktop Chrome'],
    channel: process.env.SKU_E2E_BROWSER_CHANNEL,
  },
})
