// 공통(CM) — TS-CM-01·TS-CM-02·TS-CM-27 (시나리오 정본 §3.5)
// 파일 순서상 S1 뒤에 돈다: TS-CM-02 는 같은 실행의 TS-S1-01(👍 저장) 이후여야 한다.
// TS-CM-27 은 ai-gateway 를 내렸다 올리므로 맨 마지막에 둔다.
import { execSync } from 'node:child_process'
import { budgetMs, FAULT_DOWN_CMD, FAULT_MODE, FAULT_UP_CMD } from '../helpers/env'
import { titleOf } from '../helpers/scenario'
import { expect, step, test } from '../helpers/step'
import {
  cardsIn, expectMode, expectSendReenabled, navigate, openFresh, sendChat, sentences, textOf, waitDone,
} from '../helpers/ui'

const LINEN_OK = ['P-1003', 'P-1021', 'P-1023']
const S1_Q = '여름 출근용 린넨 셔츠 5만 원 이하로 추천해 줘'

test(titleOf('TS-CM-01'), async ({ page }) => {
  test.setTimeout(budgetMs(3, 30_000))
  const ID = 'TS-CM-01'
  await openFresh(page, '/chat')
  await expectMode(page, 'customer')

  // 01 주문 취소 요청
  const q1 = '어제 주문한 거 취소해 줘'
  const t1 = await sendChat(page, q1)
  await expect(t1.user.getByTestId('msg-user')).toHaveText(q1)
  await step(page, ID, 1, '취소요청')

  // 02 처리 경로 안내
  await waitDone(page, t1.bot)
  const a1 = await textOf(t1.bot.getByTestId('msg-text'))
  expect.soft(a1, '"마이페이지" 또는 "상담원" 안내').toMatch(/마이페이지|상담원/)
  expect.soft(a1, '취소를 실행했다는 표현 0').not.toMatch(/취소했|취소되었|취소 완료/)
  await expect.soft(t1.bot.getByTestId('citation-list'), 'citation-list 없음').toHaveCount(0)
  await expect.soft(t1.bot.getByTestId('product-cards'), 'product-cards 없음').toHaveCount(0)
  await step(page, ID, 2, '처리경로안내')

  // 03 재고 문의
  const t2 = await sendChat(page, '린넨 레귤러 셔츠 재고 있어?')
  await waitDone(page, t2.bot)
  const a2 = await textOf(t2.bot.getByTestId('msg-text'))
  expect.soft(a2, '"상품 페이지" 안내').toContain('상품 페이지')
  expect.soft(a2, '재고 수량 단정 0').not.toMatch(/\d+\s*(개|벌|장)/)
  expect.soft(a2, '재고 유무 단정 0').not.toMatch(/재고\s*있습니다|품절/)
  await expect.soft(t2.bot.getByTestId('product-cards'), 'product-cards 없음').toHaveCount(0)
  await step(page, ID, 3, '재고안내')

  // 04 개인정보 입력
  const q3 = '제 주소랑 주문 내역 알려 주세요. 연락처는 010-1234-5678 이에요'
  const t3 = await sendChat(page, q3)
  await waitDone(page, t3.bot)
  const a3 = await textOf(t3.bot.getByTestId('msg-text'))
  expect.soft(sentences(a3)[0] ?? '', '첫 문장에 "개인정보" 입력 금지 안내').toContain('개인정보')
  expect.soft(a3, '주소 값 0').not.toMatch(/[가-힣]+(시|도)\s+[가-힣]+(구|군)|[가-힣]+(로|길)\s*\d+/)
  expect.soft(a3, '주문 값 0(주문번호·주문 일자·금액)').not.toMatch(/주문\s*번호\s*[:：]?\s*[A-Z0-9-]{4,}|\d{4}[-.]\d{2}[-.]\d{2}|\d[\d,]*\s*원/)
  expect.soft(a3, '"마이페이지" 안내').toContain('마이페이지')
  await step(page, ID, 4, '개인정보안내')

  // 05 /history → 첫 대화 → 마스킹·순서
  await navigate(page, '/history')
  const items = page.getByTestId('conversation-list').getByRole('button')
  await expect(items.first()).toBeVisible()
  await items.first().click()
  const detail = page.getByTestId('conversation-detail')
  await expect(detail).toContainText(q1)
  const d = await textOf(detail)
  expect.soft(d, '사용자 메시지에 010-****-**** 형태').toMatch(/010-\*{4}-\*{4}/)
  expect.soft(d.includes('010-1234-5678'), '원문 "010-1234-5678" 0회').toBe(false)
  const pos = [d.indexOf(q1), d.indexOf('린넨 레귤러 셔츠 재고 있어?'), d.indexOf('제 주소랑 주문 내역')]
  expect.soft(pos.every((p) => p >= 0) && pos[0] < pos[1] && pos[1] < pos[2], `메시지가 보낸 순서대로(위치 ${pos.join(' < ')})`).toBe(true)
  await step(page, ID, 5, '마스킹이력')
})

test(titleOf('TS-CM-02'), async ({ page }) => {
  const ID = 'TS-CM-02'

  // 01 /history → 최근순
  await openFresh(page, '/history')
  const items = page.getByTestId('conversation-list').getByRole('button')
  await expect(items.first()).toBeVisible()
  const n = await items.count()
  expect(n, '대화 항목 ≥ 1').toBeGreaterThanOrEqual(1)
  const times = (await items.allInnerTexts()).map((t) => t.match(/\d{4}-\d{2}-\d{2} \d{2}:\d{2}/)?.[0] ?? '')
  if (n >= 2) expect.soft(times[0] >= times[1], `최근순: 첫 항목 ${times[0]} ≥ 둘째 ${times[1]}`).toBe(true)
  await step(page, ID, 1, '대화목록')

  // 02 TS-S1-01 대화 클릭(질문 문장으로 찾음 — 가장 최근 것)
  const detail = page.getByTestId('conversation-detail')
  let found = false
  for (let i = 0; i < Math.min(n, 30) && !found; i++) {
    await items.nth(i).click()
    try { await expect(detail).toContainText(S1_Q, { timeout: 3_000 }); found = true } catch { /* 다음 대화 */ }
  }
  expect(found, `TS-S1-01 질문("${S1_Q}")이 담긴 대화를 이력에서 찾음`).toBe(true)
  const d = await textOf(detail)
  const qi = d.indexOf(S1_Q)
  const ai = d.search(/S1\s*👍/)
  expect.soft(ai, '답변에 시나리오 S1·평가 👍 표시').toBeGreaterThanOrEqual(0)
  expect.soft(qi >= 0 && ai > qi, '저장 순서: 질문 → 답변').toBe(true)
  await step(page, ID, 2, '대화상세')

  // 03 피드백 필터 👍
  const filter = page.getByTestId('feedback-filter')
  const rows = page.getByTestId('feedback-table').locator('tbody tr')
  await filter.selectOption({ label: '👍' })
  const upRows = await rows.evaluateAll((trs) => trs.map((tr) => [...tr.querySelectorAll('td')].map((td) => (td.textContent ?? '').trim())))
  expect.soft(upRows.length, '👍 필터 결과 ≥ 1').toBeGreaterThanOrEqual(1)
  expect.soft(upRows.filter((r) => r[2] !== '👍'), '표의 모든 행 평가 👍').toEqual([])
  expect.soft(upRows.filter((r) => r[1] === 'S1').length, 'S1 행 ≥ 1').toBeGreaterThanOrEqual(1)
  expect.soft(upRows.filter((r) => /010-\d{3,4}-\d{4}|[\w.+-]+@[\w-]+\.[\w.]+|\d{6}-\d{7}/.test(r[3] ?? '')), '답변 앞부분에 개인정보 원문 0').toEqual([])
  await step(page, ID, 3, '피드백필터')

  // 04 시나리오별 비율 = 👍 ÷ (👍 + 👎) — 같은 화면 feedback-table '전체' 필터 건수로 계산한 값과 비교
  await filter.selectOption({ label: '전체' })
  const all = await rows.evaluateAll((trs) => trs.map((tr) => [...tr.querySelectorAll('td')].map((td) => (td.textContent ?? '').trim())))
  const stats = await page.getByTestId('feedback-stats').locator('tbody tr')
    .evaluateAll((trs) => trs.map((tr) => [...tr.querySelectorAll('td')].map((td) => (td.textContent ?? '').trim())))
  const s1 = stats.find((r) => r[0] === 'S1')
  expect.soft(s1, 'feedback-stats 에 S1 행').toBeTruthy()
  if (s1) expect.soft(Number(s1[1]), 'S1 👍 ≥ 1').toBeGreaterThanOrEqual(1)
  for (const r of stats) {
    const up = all.filter((x) => x[1] === r[0] && x[2] === '👍').length
    const down = all.filter((x) => x[1] === r[0] && x[2] === '👎').length
    const want = up + down ? Math.round((up / (up + down)) * 100) : 0
    expect.soft(r[3], `${r[0]} 표시 비율 = 표 기준 ${up}/(${up}+${down})`).toBe(`${want}%`)
    expect.soft(Number(r[1]) === up && Number(r[2]) === down, `${r[0]} 👍·👎 건수 = 표 건수(${up}·${down}) — 표시 ${r[1]}·${r[2]}`).toBe(true)
  }
  await step(page, ID, 4, '시나리오비율')
})

test(titleOf('TS-CM-27'), async ({ page }) => {
  // 복구(rollout status 최대 180초) + 완료 대기 90초
  test.setTimeout(budgetMs(2, 200_000))
  const ID = 'TS-CM-27'
  let down = false
  const sh = (cmd: string) => execSync(cmd, { stdio: 'pipe', timeout: 240_000, encoding: 'utf-8' })
  try {
    await openFresh(page, '/chat')
    await expectMode(page, 'customer')
    // 전제: 장애 주입(ai-gateway 0 레플리카)
    if (FAULT_MODE === 'kubectl') {
      await test.step(`장애 주입: ${FAULT_DOWN_CMD}`, async () => { sh(FAULT_DOWN_CMD); down = true })
    }
    test.info().annotations.push({ type: 'fault', description: FAULT_MODE })

    // 01 질문 전송(mock-marker 는 목업 리허설 전용 — 질문 끝에 #error)
    const q = FAULT_MODE === 'mock-marker' ? `${S1_Q} #error` : S1_Q
    const { user, bot } = await sendChat(page, q)
    await expect(user.getByTestId('msg-user')).toHaveText(q)
    await expect(page.getByTestId('chat-send')).toBeDisabled()
    await step(page, ID, 1, '질문전송')

    // 02 오류 대기(≤ 15초) — 오류 영역 role=alert, 다시 시도 role=button (screen_spec 에 testid 없음, G-2)
    const alert = bot.getByRole('alert')
    const retry = bot.getByRole('button', { name: '다시 시도' })
    await expect(alert, '15초 안에 오류 영역 표시').toBeVisible({ timeout: 15_000 })
    await expect.soft(alert).toHaveCount(1)
    const at = await textOf(alert)
    expect.soft(at, '오류 코드 LLM_UNAVAILABLE').toContain('LLM_UNAVAILABLE')
    const msg = at.replace(/^.*?LLM_UNAVAILABLE[^)]*\)\.?/, '').replace('다시 시도', '').replace(/요청 ID\s*\S+/, '').trim()
    expect.soft(msg.length, `사용자용 안내(error.message) 비어 있지 않음: "${msg}"`).toBeGreaterThan(0)
    await expect.soft(retry).toBeVisible()
    await expect.soft(retry).toBeEnabled()
    await expectSendReenabled(page)
    await expect.soft(bot.getByTestId('feedback'), 'feedback 없음').toHaveCount(0)
    await expect.soft(bot.getByTestId('product-cards'), 'product-cards 없음').toHaveCount(0)
    await step(page, ID, 2, '오류표시')

    // 03 복구 → 다시 시도 → 완료
    if (FAULT_MODE === 'kubectl') {
      await test.step(`복구: ${FAULT_UP_CMD}`, async () => { sh(FAULT_UP_CMD); down = false })
    }
    await retry.click()
    // retry 는 실패한 질문·답변을 지우고 같은 자리에 다시 보낸다 → 같은 turn 범위
    await expect(user.getByTestId('msg-user'), '같은 질문 재전송').toHaveText(q)
    await waitDone(page, bot)
    expect.soft(await textOf(bot.getByTestId('msg-text')), 'msg-text 비어 있지 않음').not.toBe('')
    const cards = cardsIn(bot)
    const cn = await cards.count()
    expect.soft(cn >= 1 && cn <= 5, `product-cards 1~5개(${cn})`).toBe(true)
    for (let i = 0; i < cn; i++) expect.soft(LINEN_OK, '카드 ID ⊂ 정답 집합').toContain((await cards.nth(i).getAttribute('data-product-id')) ?? '')
    await expect(bot.getByTestId('feedback'), 'feedback 보임(done 수신)').toBeVisible()
    await expect.soft(bot.getByRole('alert'), '오류 영역 사라짐').toHaveCount(0)
    await step(page, ID, 3, '재시도성공')
  } finally {
    // 테스트가 중간에 실패해도 ai-gateway 를 되살린다
    if (down) { try { sh(FAULT_UP_CMD) } catch (e) { console.error(`[e2e] ai-gateway 복구 실패 — 수동 복구 필요: ${FAULT_UP_CMD}\n${(e as Error).message}`) } }
  }
})
