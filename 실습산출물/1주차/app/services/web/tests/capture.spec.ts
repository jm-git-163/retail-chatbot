import { test, expect, type Page } from '@playwright/test'
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

// W1-P3-03 화면 캡처: 화면 명세(screen_spec.json)의 상태를 만들고 1440×900으로 찍은 뒤,
// 구성요소 testid 의 좌표를 SCR-0n.boxes.json 으로 저장한다(PPT 번호 마커 위치).
const here = dirname(fileURLToPath(import.meta.url))
const screensDir = join(here, '../../../../P3_설계/screens')
interface Comp { no: number; testid: string }
interface Screen { id: string; path: string; components: Comp[] }
const spec = JSON.parse(readFileSync(join(screensDir, 'screen_spec.json'), 'utf-8')) as { screens: Screen[] }

async function prepare(page: Page, id: string) {
  if (id === 'SCR-01') {
    await page.getByTestId('sample-q-1').click()
    await expect(page.getByTestId('feedback')).toBeVisible({ timeout: 20_000 })
  }
  if (id === 'SCR-03') {
    await page.getByTestId('mode-toggle').click()
    await page.getByTestId('nav-SCR-03').click()
    await page.getByTestId('studio-generate').click()
    await expect(page.getByTestId('variant-3-status')).toBeVisible({ timeout: 20_000 })
    await expect(page.getByTestId('studio-citations')).toBeVisible()
  }
  if (id === 'SCR-04') {
    await expect(page.getByTestId('history-message').first()).toBeVisible()
  }
}

mkdirSync(screensDir, { recursive: true })
for (const s of spec.screens) {
  test(`${s.id} 캡처`, async ({ page }) => {
    await page.goto(s.id === 'SCR-03' ? '/chat' : s.path)
    await prepare(page, s.id)
    await page.waitForTimeout(300)
    await page.mouse.move(0, 0)
    const boxes: Record<string, { x: number; y: number; w: number; h: number } | null> = {}
    for (const c of s.components) {
      const loc = page.getByTestId(c.testid).first()
      const b = (await loc.count()) ? await loc.boundingBox() : null
      boxes[c.testid] = b ? { x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.width), h: Math.round(b.height) } : null
      expect(b, `${s.id} testid=${c.testid} 이 화면에 보여야 함`).not.toBeNull()
    }
    await page.screenshot({ path: join(screensDir, `${s.id}.png`) })
    writeFileSync(join(screensDir, `${s.id}.boxes.json`), JSON.stringify({ screen: s.id, viewport: page.viewportSize(), boxes }, null, 2) + '\n')
  })
}
