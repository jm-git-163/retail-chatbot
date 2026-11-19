import { defineConfig, devices } from '@playwright/test'
import { BASE_URL, JUNIT_FILE, PW_OUTPUT_DIR, REPORT_DIR } from './helpers/env'

// W1-P8-01 E2E 설정. 대상 = 배포된 서비스(기본 Traefik Ingress http://localhost:8080, E2E_BASE_URL 로 바꿈).
// 결과(R-5): <E2E_OUT_ROOT 기본 P8_검증/e2e>/<RUN_TS>/
//   ├─ TS-..._NN_설명.png   단계 캡처(helpers/step.ts)
//   ├─ report/              HTML 리포트
//   ├─ junit.xml
//   ├─ expected_captures.json  시나리오 정본에서 뽑은 기대 캡처 목록(전역 준비)
//   └─ test-output/         trace·실패 스크린샷(Playwright outputDir — 실행마다 비워지므로 캡처와 분리)
export default defineConfig({
  testDir: './specs',
  // 시나리오 사이 의존(TS-CM-02 는 TS-S1-01 뒤)과 장애 주입(TS-CM-27)이 있어 한 워커로 파일 이름 순서대로 돈다
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: true,
  // 기본 60초(스트리밍 고려). 채팅 턴이 여러 번인 시나리오는 스펙에서 test.setTimeout(budgetMs(n))으로 늘린다(S4 ≥ 95초, P-6).
  timeout: 60_000,
  expect: { timeout: 10_000 },
  globalSetup: './helpers/global-setup.ts',
  outputDir: PW_OUTPUT_DIR,
  reporter: [
    ['list'],
    ['html', { outputFolder: REPORT_DIR, open: 'never' }],
    ['junit', { outputFile: JUNIT_FILE }],
  ],
  use: {
    ...devices['Desktop Chrome'],
    baseURL: BASE_URL,
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 1,
    locale: 'ko-KR',
    timezoneId: 'Asia/Seoul',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off',
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
  },
  projects: [{ name: 'chromium' }],
})
