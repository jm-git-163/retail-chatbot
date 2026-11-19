import { test, expect } from '@playwright/test'
import { mkdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join, resolve } from 'node:path'

// W1-P4-05 실연동 캡처: 실제 api-gateway → chat-service → agent-orchestrator 로 SCR-01 질문 1회.
// 실행: LIVE_BASE_URL=http://localhost:8080 npm run capture:live
//   - LIVE_OUT_DIR   저장 위치(기본 app/services/web/test-results/live)
//   - LIVE_QUESTION  질문(기본 = 샘플 질문 3, 정책 근거가 출처 칩으로 나오는 S3 질문)
// LIVE_BASE_URL 이 없으면 skip — 백엔드가 없을 때 실행하지 않았다는 사실이 결과에 'skipped' 로 남는다.
const here = dirname(fileURLToPath(import.meta.url))
const BASE = process.env.LIVE_BASE_URL
const OUT = process.env.LIVE_OUT_DIR ? resolve(process.env.LIVE_OUT_DIR) : join(here, '../test-results/live')
const QUESTION = process.env.LIVE_QUESTION ?? '온라인에서 산 걸 매장에서 반품할 수 있어?'

/** 실행 시작 때 한 번 정하는 RUN_TS(YYMMDDhhmm, KST) — CLAUDE.md R-5 */
function runTs(now = new Date()): string {
  const k = new Date(now.getTime() + 9 * 3600_000).toISOString()
  return k.slice(2, 4) + k.slice(5, 7) + k.slice(8, 10) + k.slice(11, 13) + k.slice(14, 16)
}
const RUN_TS = runTs()

test.skip(!BASE, 'LIVE_BASE_URL 이 없어 실연동 캡처를 건너뜀(백엔드 미준비)')

test('SCR-01 실연동: token 스트림 이어 붙이기 + 출처 칩 1개 이상', async ({ page }) => {
  await page.goto('/chat')
  // 실연동 빌드인지 먼저 확인 — 목업 화면을 찍고 실연동이라고 하지 않게
  await expect(page.getByTestId('mock-badge')).toHaveCount(0)

  // 같은 출처 /api/chat/stream 이 실제로 SSE 로 응답하는지(응답 헤더) 기록
  const streamResp = page.waitForResponse((r) => r.url().endsWith('/api/chat/stream') && r.request().method() === 'POST')

  // 답변 본문 길이를 변경될 때마다 기록 — 길이가 여러 번 늘어났으면 스트림이 이어 붙은 것
  await page.evaluate(() => {
    const w = window as unknown as { __lens: number[] }
    w.__lens = []
    new MutationObserver(() => {
      const el = document.querySelector('[data-testid="turn-2"] [data-testid="msg-text"]')
      const n = el?.textContent?.replace('▍', '').length ?? 0
      if (n && n !== w.__lens[w.__lens.length - 1]) w.__lens.push(n)
    }).observe(document.body, { subtree: true, childList: true, characterData: true })
  })

  await page.getByTestId('chat-input').fill(QUESTION)
  await page.getByTestId('chat-send').click()
  const resp = await streamResp
  expect(resp.status()).toBe(200)
  expect(resp.headers()['content-type'] ?? '').toContain('text/event-stream')

  const turn = page.getByTestId('turn-2')
  // done(피드백 버튼) 또는 error 중 하나로 끝날 때까지
  await expect(turn.getByTestId('feedback').or(turn.getByTestId('stream-error'))).toBeVisible({ timeout: 100_000 })
  await expect(turn.getByTestId('stream-error'), '실연동 답변이 오류로 끝남').toHaveCount(0)

  const lens = await page.evaluate(() => (window as unknown as { __lens: number[] }).__lens)
  expect(lens.length, `본문 길이 변화 ${JSON.stringify(lens)} — token 이 2번 이상 이어 붙어야 함`).toBeGreaterThanOrEqual(2)
  for (let i = 1; i < lens.length; i++) expect(lens[i], '본문은 줄지 않고 늘어남(reset 없을 때)').toBeGreaterThan(lens[i - 1])
  await expect(turn.getByTestId('msg-text')).not.toHaveText('')

  const chips = turn.getByTestId('citation-chip')
  expect(await chips.count(), '출처 칩 1개 이상').toBeGreaterThanOrEqual(1)
  await expect(chips.first().getByTestId('citation-id')).not.toHaveText('')
  await expect(chips.first().getByTestId('citation-title')).not.toHaveText('')

  mkdirSync(OUT, { recursive: true })
  const file = join(OUT, `SCR-01-live-${RUN_TS}.png`)
  await page.screenshot({ path: file })
  test.info().annotations.push({ type: 'capture', description: file })
  test.info().annotations.push({ type: 'x-request-id', description: resp.headers()['x-request-id'] ?? '(없음)' })
})
