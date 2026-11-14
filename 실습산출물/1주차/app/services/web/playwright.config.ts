import { defineConfig } from '@playwright/test'

// W1-P3-03 화면 캡처 전용 설정: dev 서버(목업)를 띄우고 1440×900으로 4개 화면을 찍는다.
export default defineConfig({
  testDir: './tests',
  testMatch: 'capture.spec.ts',   // tests/unit 은 Vitest 담당
  timeout: 60_000,
  workers: 1,
  reporter: 'list',
  use: {
    baseURL: 'http://localhost:5173',
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 1,
    locale: 'ko-KR',
  },
  webServer: {
    command: 'npm run dev',
    url: 'http://localhost:5173',
    reuseExistingServer: false,
    timeout: 60_000,
  },
})
