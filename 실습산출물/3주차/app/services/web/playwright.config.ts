import { defineConfig } from '@playwright/test'

// W1-P3-03 화면 캡처 전용 설정: dev 서버(목업)를 띄우고 1440×900으로 4개 화면을 찍는다.
export default defineConfig({
  testDir: './tests',
  testMatch: 'capture.spec.ts',   // tests/unit 은 Vitest 담당
  timeout: 60_000,
  workers: 1,
  reporter: 'list',
  // Playwright 는 실행마다 outputDir 을 비운다 — test-results/live·캡처 비교 결과가 지워지지 않게 하위 폴더로 둔다
  outputDir: 'test-results/.pw-capture',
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
