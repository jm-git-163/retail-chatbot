// 단계 캡처 헬퍼 step(page, testId, stepNo, desc) + 테스트 픽스처.
// - 파일 이름: <RUN_DIR>/<테스트ID>_<단계 2자리>_<설명>.png (fullPage)
// - 이름 규칙(CAPTURE_RE)과 시나리오 정본의 캡처 이름이 정확히 같은지 검사한 뒤에만 찍는다.
// - 테스트가 끝날 때(픽스처 정리) 그 시나리오의 문서 단계를 모두 찍었는지 확인한다 — 빠뜨린 단계가 있으면 테스트 실패.
import { test as base, expect, type Page } from '@playwright/test'
import { existsSync, mkdirSync } from 'node:fs'
import { join } from 'node:path'
import { RUN_DIR } from './env'
import { CAPTURE_RE, scenario } from './scenario'

const taken = new Map<string, string[]>()   // testId → 이번 테스트에서 찍은 캡처 이름

export function captureName(testId: string, stepNo: number, desc: string): string {
  return `${testId}_${String(stepNo).padStart(2, '0')}_${desc}.png`
}

export async function step(page: Page, testId: string, stepNo: number, desc: string): Promise<string> {
  const name = captureName(testId, stepNo, desc)
  if (!CAPTURE_RE.test(name)) throw new Error(`캡처 이름 규칙 위반: ${name}`)
  const doc = scenario(testId).steps.find((s) => s.no === stepNo)
  if (!doc) throw new Error(`${testId} 에 단계 ${stepNo} 가 시나리오 정본에 없습니다`)
  if (doc.capture !== name) throw new Error(`캡처 이름이 시나리오 정본과 다릅니다: 코드 ${name} ≠ 문서 ${doc.capture}`)
  const list = taken.get(testId) ?? []
  if (list.includes(name)) throw new Error(`같은 단계를 두 번 캡처함: ${name}`)
  mkdirSync(RUN_DIR, { recursive: true })
  const path = join(RUN_DIR, name)
  await test.step(`${name} — ${doc.op.slice(0, 60)}`, async () => {
    await page.screenshot({ path, fullPage: true })
  })
  list.push(name)
  taken.set(testId, list)
  test.info().annotations.push({ type: 'capture', description: path })
  return path
}

/** 테스트 제목 앞의 테스트ID 로 시나리오를 찾는다 */
function testIdOfTitle(title: string): string | null {
  return title.match(/^(TS-(?:S[1-4]|CM)-\d{2})\b/)?.[1] ?? null
}

export const test = base.extend<{ captureGuard: void }>({
  captureGuard: [async ({}, use, testInfo) => {
    const id = testIdOfTitle(testInfo.title)
    if (id) taken.set(id, [])
    await use()
    if (!id) return
    const got = taken.get(id) ?? []
    const want = scenario(id).steps.map((s) => s.capture)
    for (const n of got) expect(existsSync(join(RUN_DIR, n)), `캡처 파일 생성 확인: ${n}`).toBe(true)
    // 테스트가 이미 실패했으면 빠진 캡처는 그 실패의 결과다 — 실패를 두 번 보고하지 않는다
    if (testInfo.status === testInfo.expectedStatus && testInfo.errors.length === 0) {
      const missing = want.filter((n) => !got.includes(n))
      expect(missing, `${id}: 시나리오 정본의 단계 중 캡처하지 않은 것`).toEqual([])
    }
  }, { auto: true }],
})
export { expect }
