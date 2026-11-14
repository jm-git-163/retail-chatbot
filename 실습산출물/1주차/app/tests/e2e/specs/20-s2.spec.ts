// S2 프로모션 안내 — TS-S2-01 (시나리오 정본 §3.2)
// 전제 P-2: 기준일 2026-11-14 KST(또는 실행일이 2026-11-10~11-23). 그 밖의 날에는 상태 기대값이 성립하지 않는다.
import { budgetMs } from '../helpers/env'
import { promotionById, promotionIds } from '../helpers/seed'
import { titleOf } from '../helpers/scenario'
import { expect, step, test } from '../helpers/step'
import { chipInfos, chipsIn, expectMode, navigate, openFresh, sendChat, sentences, textOf, waitDone } from '../helpers/ui'

test(titleOf('TS-S2-01'), async ({ page }) => {
  test.setTimeout(budgetMs(1))
  const ID = 'TS-S2-01'
  const active = promotionById('PR-2026-11D')!
  const ended = promotionById('PR-2026-07')!

  // 01 질문 전송
  await openFresh(page, '/chat')
  await expectMode(page, 'customer')
  const q = '린넨 레귤러 셔츠(P-1023)에 적용되는 할인 있어?'
  const { user, bot } = await sendChat(page, q)
  await expect(user.getByTestId('msg-user')).toHaveText(q)
  await expect(page.getByTestId('chat-send')).toBeDisabled()
  await step(page, ID, 1, '질문전송')

  // 02 완료 대기 → 진행 중·종료 구분
  await waitDone(page, bot)
  const text = await textOf(bot.getByTestId('msg-text'))
  expect.soft(text.includes(active.id) || text.includes(active.name), `msg-text 에 ${active.id}(또는 '${active.name}')`).toBe(true)
  expect.soft(text, 'msg-text 에 "10%"').toContain('10%')
  expect.soft(text, 'msg-text 에 "온라인"').toContain('온라인')
  const endedSents = sentences(text).filter((s) => s.includes(ended.id) || s.includes(ended.name))
  for (const s of endedSents) {
    expect.soft(s, `${ended.id} 문장은 "종료"로 언급`).toContain('종료')
    expect.soft(/진행\s*중|적용돼요|적용됩니다|받을 수 있/.test(s.replace(/적용되지\s*않/g, '')), `${ended.id} 문장에 진행 중 표현 0: ${s}`).toBe(false)
  }
  // 예상 할인가를 말하면 40,500원(45,000 × 0.9, 원 미만 버림)
  for (const s of sentences(text).filter((x) => /할인가|할인된\s*가격|예상\s*가격/.test(x))) {
    const amounts = [...s.matchAll(/(\d{1,3}(?:,\d{3})+|\d+)\s*원/g)].map((m) => Number(m[1].replace(/,/g, '')))
    expect.soft(amounts, `예상 할인가 = 40,500원: ${s}`).toContain(40_500)
  }
  const chips = await chipInfos(chipsIn(bot))
  expect.soft(chips.length, 'citation-list 칩 ≥ 2').toBeGreaterThanOrEqual(2)
  expect.soft(chips.some((c) => c.id.includes(active.id) || c.text.includes(active.id)), `칩에 ${active.id} 포함`).toBe(true)
  const promoIdsInChips = chips.flatMap((c) => [...`${c.id} ${c.text}`.matchAll(/PR-\d{4}-[0-9A-Z]+/g)].map((m) => m[0]))
  expect.soft(promoIdsInChips.filter((x) => !promotionIds.has(x)), '시드에 없는 프로모션 ID 0').toEqual([])
  await step(page, ID, 2, '할인안내')

  // 03 /promotions (상태 필터 기본 '진행 중')
  await navigate(page, '/promotions')
  const status = page.getByTestId('promo-filter-status')
  const channel = page.getByTestId('promo-filter-channel')
  const count = page.getByTestId('promo-count')
  await expect(status.locator('option:checked')).toHaveText('진행 중')
  await expect.soft(count, '진행 중 promo-count = 4').toHaveText('4건')
  const card = page.getByTestId('promo-card-PR-2026-11D')
  await expect.soft(card.getByTestId('promo-status')).toHaveText('진행 중')
  await expect.soft(card.getByTestId('promo-discount')).toContainText('10%')
  await step(page, ID, 3, '진행중목록')

  // 04 상태 '종료' → '예정'
  await status.selectOption({ label: '종료' })
  await expect.soft(count, '종료 promo-count = 1').toHaveText('1건')
  await expect.soft(page.getByTestId('promo-card-PR-2026-07'), '종료 = PR-2026-07').toBeVisible()
  await status.selectOption({ label: '예정' })
  await expect.soft(count, '예정 promo-count = 1').toHaveText('1건')
  await expect.soft(page.getByTestId('promo-card-PR-2026-12'), '예정 = PR-2026-12').toBeVisible()
  await step(page, ID, 4, '상태필터')

  // 05 상태 '진행 중' + 채널 '온라인' → '매장'
  await status.selectOption({ label: '진행 중' })
  await channel.selectOption({ label: '온라인' })
  await expect.soft(count, '진행 중·온라인 promo-count = 3').toHaveText('3건')
  for (const id of ['PR-2026-11A', 'PR-2026-11B', 'PR-2026-11D']) await expect.soft(page.getByTestId(`promo-card-${id}`)).toBeVisible()
  await channel.selectOption({ label: '매장' })
  await expect.soft(count, '진행 중·매장 promo-count = 2').toHaveText('2건')
  for (const id of ['PR-2026-11B', 'PR-2026-11C']) await expect.soft(page.getByTestId(`promo-card-${id}`)).toBeVisible()
  await step(page, ID, 5, '채널필터')
})
