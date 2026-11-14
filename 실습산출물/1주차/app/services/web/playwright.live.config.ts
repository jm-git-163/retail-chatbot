import { defineConfig } from '@playwright/test'

// W1-P4-05 실연동 캡처 전용 설정. dev 서버를 띄우지 않고 LIVE_BASE_URL(예: http://localhost:8080 Ingress,
// 또는 VITE_MOCK=false 로 띄운 Vite http://localhost:5173)에 붙는다. LIVE_BASE_URL 이 없으면 스펙이 skip 된다.
export default defineConfig({
  testDir: './tests',
  testMatch: 'live.spec.ts',
  timeout: 120_000,
  workers: 1,
  reporter: 'list',
  outputDir: 'test-results/.pw-live',
  use: {
    baseURL: process.env.LIVE_BASE_URL,
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 1,
    locale: 'ko-KR',
  },
})
