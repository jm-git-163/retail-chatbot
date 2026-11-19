import { test, expect, type Locator, type Page } from '@playwright/test'
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join, resolve } from 'node:path'

// W1-P3-03 화면 캡처: 화면 명세(screen_spec.json)의 상태를 만들고 1440×900으로 찍은 뒤,
// 구성요소의 좌표를 SCR-0n.boxes.json 으로 저장한다(PPT 테두리·지시선 위치).
// 각 구성요소는 (scope 안에서) 정확히 1개, 보이고(visible), 뷰포트 안에 완전히 들어와야 한다.
const here = dirname(fileURLToPath(import.meta.url))
const specDir = join(here, '../../../../P3_설계/screens')
// 출력 위치(W1-P4-05 변경): 기본은 test-results/capture — 검수 A 를 받은 P3_설계/screens 를 회귀 확인 때 덮어쓰지 않는다.
// 화면설계서를 다시 만들 때만 CAPTURE_TO_SPEC=1(→ P3_설계/screens), 또는 CAPTURE_OUT_DIR=<경로>.
const screensDir = process.env.CAPTURE_OUT_DIR
  ? resolve(process.env.CAPTURE_OUT_DIR)
  : process.env.CAPTURE_TO_SPEC === '1' ? specDir : join(here, '../test-results/capture')
interface Comp { no: number; testid: string; scope?: string }
interface Screen { id: string; path: string; components: Comp[] }
const spec = JSON.parse(readFileSync(join(specDir, 'screen_spec.json'), 'utf-8')) as { screens: Screen[]; viewport: [number, number] }
const [VW, VH] = spec.viewport

async function prepare(page: Page, id: string) {
  if (id === 'SCR-01') {
    await page.getByTestId('sample-q-1').click()
    await expect(page.getByTestId('turn-2').getByTestId('feedback')).toBeVisible({ timeout: 20_000 })
    await page.getByTestId('chat-input').fill('온라인에서 산 걸 매장에서 반품할 수 있어?')
    await page.getByTestId('chat-send').click()
    await expect(page.getByTestId('turn-4').getByTestId('feedback')).toBeVisible({ timeout: 20_000 })
    await page.getByTestId('message-list').evaluate((el) => el.scrollTo({ top: 0 }))
  }
  if (id === 'SCR-03') {
    await page.getByTestId('mode-toggle').click()
    await page.getByTestId('nav-SCR-03').click()
    await page.getByTestId('studio-generate').click()
    await expect(page.getByTestId('variant-3-status')).toBeVisible({ timeout: 20_000 })
    await expect(page.getByTestId('studio-citation-list')).toBeVisible()
  }
  if (id === 'SCR-04') {
    await expect(page.getByTestId('history-message').first()).toBeVisible()
  }
}

// 음성 시험 훅: CAPTURE_TAMPER 가 있으면 화면을 일부러 망가뜨리고(캡처 파일은 쓰지 않음) 단언이 실패하는지 본다
const TAMPER = process.env.CAPTURE_TAMPER ?? ''
const TAMPER_CSS: Record<string, string> = {
  'chat-send-offscreen': '[data-testid="chat-send"]{position:fixed!important;top:3000px!important}',
  'agent-chip-hidden': '[data-testid="agent-chip"]{visibility:hidden!important}',
}

function locate(page: Page, c: Comp): Locator {
  return c.scope ? page.getByTestId(c.scope).getByTestId(c.testid) : page.getByTestId(c.testid)
}

mkdirSync(screensDir, { recursive: true })
for (const s of spec.screens) {
  test(`${s.id} 캡처`, async ({ page }) => {
    await page.goto(s.id === 'SCR-03' ? '/chat' : s.path)
    await prepare(page, s.id)
    await page.waitForTimeout(300)
    await page.mouse.move(0, 0)
    if (TAMPER) await page.addStyleTag({ content: TAMPER_CSS[TAMPER] })
    const boxes: Record<string, { x: number; y: number; w: number; h: number }> = {}
    for (const c of s.components) {
      const loc = locate(page, c)
      const key = c.scope ? `${c.scope}>${c.testid}` : c.testid
      await expect(loc, `${s.id} ${key} 는 정확히 1개`).toHaveCount(1)
      await expect(loc, `${s.id} ${key} 가 보여야 함`).toBeVisible()
      await expect(loc, `${s.id} ${key} 가 뷰포트 안에 완전히 있어야 함`).toBeInViewport({ ratio: 1 })
      const b = (await loc.boundingBox())!
      expect(b.x >= 0 && b.y >= 0 && b.x + b.width <= VW && b.y + b.height <= VH, `${s.id} ${key} bbox ${JSON.stringify(b)} 가 ${VW}×${VH} 안`).toBe(true)
      boxes[key] = { x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.width), h: Math.round(b.height) }
    }
    if (TAMPER) return   // 변조 실행에서는 산출물을 덮어쓰지 않는다
    await page.screenshot({ path: join(screensDir, `${s.id}.png`) })
    writeFileSync(join(screensDir, `${s.id}.boxes.json`), JSON.stringify({ screen: s.id, viewport: page.viewportSize(), boxes }, null, 2) + '\n')
  })
}

// 오류·재시도 경로(AC-FR13-3) — 화면설계서 캡처와 별개로, 실제 클릭으로 동작을 확인하고 상태 화면을 남긴다
test('SCR-01 오류 → 다시 시도 경로', async ({ page }) => {
  await page.goto('/chat')
  await page.getByTestId('chat-input').fill('린넨 셔츠 추천해 줘 #error')
  await page.getByTestId('chat-send').click()
  const turn = page.getByTestId('turn-2')
  await expect(turn.getByTestId('stream-error')).toContainText('LLM_UNAVAILABLE')
  await expect(turn.getByTestId('retry-button')).toBeVisible()
  mkdirSync(join(screensDir, 'states'), { recursive: true })
  await page.screenshot({ path: join(screensDir, 'states', 'SCR-01-error.png') })
  await turn.getByTestId('retry-button').click()
  await expect(page.getByTestId('turn-2').getByTestId('stream-error')).toHaveCount(1)   // 같은 요청(#error 포함)이라 다시 오류
  await expect(page.locator('[data-testid^="turn-"]')).toHaveCount(2)                   // 질문·답변 쌍이 늘지 않고 교체됨
})
