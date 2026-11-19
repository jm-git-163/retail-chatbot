// S3 정책 FAQ — TS-S3-01 (시나리오 정본 §3.3)
import { budgetMs } from '../helpers/env'
import { clause, policies, type SeedClause } from '../helpers/seed'
import { titleOf } from '../helpers/scenario'
import { expect, step, test } from '../helpers/step'
import { chipInfos, chipsIn, expectMode, numbers, openFresh, sendChat, sentences, textOf, waitDone, type ChipInfo } from '../helpers/ui'

/** 칩이 가리키는 정책 문서·조항(칩 문구의 문서 ID 또는 문서명 + 제n조) */
function chipClause(c: ChipInfo): { docId: string; no: string; clause: SeedClause } | null {
  const hay = `${c.id} ${c.text}`
  const doc = policies.find((d) => hay.includes(d.id)) ?? policies.find((d) => hay.includes(d.title))
  const no = hay.match(/제\d+조/)?.[0]
  if (!doc || !no) return null
  const cl = doc.clauses.find((x) => x.no === no)
  return cl ? { docId: doc.id, no, clause: cl } : null
}

test(titleOf('TS-S3-01'), async ({ page }) => {
  test.setTimeout(budgetMs(1))
  const ID = 'TS-S3-01'
  const omni = clause('POL-OMNI', '제1조')
  const ret = clause('POL-RETURN', '제2조')

  // 01 질문 전송
  await openFresh(page, '/chat')
  await expectMode(page, 'customer')
  const q = '온라인에서 산 걸 매장에서 반품할 수 있어?'
  const { user, bot } = await sendChat(page, q)
  await expect(user.getByTestId('msg-user')).toHaveText(q)
  await step(page, ID, 1, '질문전송')

  // 02 완료 대기 → 조항 근거
  await waitDone(page, bot)
  const chips = await chipInfos(chipsIn(bot))
  expect.soft(chips.length, 'citation-list 칩 ≥ 2').toBeGreaterThanOrEqual(2)
  for (const c of chips) {
    const doc = policies.find((d) => c.text.includes(d.title))
    expect.soft(!!doc && /제\d+조/.test(c.text), `칩 문구에 문서명 + 조항 번호: "${c.text}"`).toBe(true)
  }
  const refs = chips.map(chipClause)
  expect.soft(refs.some((r) => r?.docId === 'POL-OMNI' && r.no === '제1조'), 'POL-OMNI 제1조 칩 ≥ 1').toBe(true)
  expect.soft(refs.some((r) => r?.docId === 'POL-RETURN' && r.no === '제2조'), 'POL-RETURN 제2조 칩 ≥ 1').toBe(true)

  const text = await textOf(bot.getByTestId('msg-text'))
  const sents = sentences(text)
  const store = sents.filter((s) => s.includes('매장'))
  const parcel = sents.filter((s) => s.includes('택배'))
  expect.soft(store.length, '매장 문장 ≥ 1').toBeGreaterThanOrEqual(1)
  expect.soft(parcel.length, '택배 문장 ≥ 1').toBeGreaterThanOrEqual(1)
  expect.soft(sents.filter((s) => s.includes('매장') && s.includes('택배')), '한 문장에 매장·택배 섞임 0').toEqual([])
  // 매장 문장: 반품 배송비가 없다는 표현(매장 문장 중 1개 이상), 숫자 ⊂ {7일, 3,000원}, 6,000원 0회
  expect.soft(store.some((s) => /없|차감하지\s*않/.test(s)), '매장 문장에 "없" 또는 "차감하지 않"').toBe(true)
  for (const s of store) {
    expect.soft(numbers(s).filter((n) => !['7', '3000'].includes(n)), `매장 문장 숫자 ⊂ {7일, 3,000원}: ${s}`).toEqual([])
    expect.soft(/6,?000\s*원/.test(s), `매장 문장에 6,000원 0회: ${s}`).toBe(false)
  }
  // 택배 문장: 금액 ⊂ {3,000원, 6,000원}, 6,000원을 쓰면 같은 문장에 "무료 배송"
  for (const s of parcel) {
    const won = [...s.matchAll(/(\d{1,3}(?:,\d{3})+|\d+)\s*원/g)].map((m) => m[1].replace(/,/g, ''))
    expect.soft(won.filter((n) => !['3000', '6000'].includes(n)), `택배 문장 금액 ⊂ {3,000원, 6,000원}: ${s}`).toEqual([])
    if (/6,?000\s*원/.test(s)) expect.soft(s, '6,000원 문장에 "무료 배송"').toMatch(/무료\s*배송/)
  }
  // 답변 전체에 두 조항 원문에 없는 숫자 0(조항 번호 1·2 포함)
  const allowed = new Set([...numbers(omni.text), ...numbers(ret.text), '1', '2'])
  expect.soft([...new Set(numbers(text))].filter((n) => !allowed.has(n)), '두 조항 원문에 없는 숫자 0').toEqual([])
  await step(page, ID, 2, '조항근거')

  // 03 첫 칩에 마우스 올리기 → 조항 원문 일부(snippet, 칩의 title 속성 = 브라우저 툴팁)
  const first = chipsIn(bot).first()
  await first.hover()
  const info = (await chipInfos(chipsIn(bot)))[0]
  const ref = info ? chipClause(info) : null
  expect.soft(ref, `첫 칩이 가리키는 조항을 시드에서 찾음: "${info?.text}"`).not.toBeNull()
  const lines = (info?.title ?? '').split('\n').map((l) => l.replace(/[…]+$|\.{3}$/, '').trim()).filter((l) => l.length >= 10)
  expect.soft(lines.length, '마우스 오버 시 조항 원문 일부(snippet) 표시').toBeGreaterThanOrEqual(1)
  if (ref) expect.soft(lines.some((l) => ref.clause.text.includes(l)), `snippet 이 ${ref.docId} ${ref.no} 본문의 부분 문자열`).toBe(true)
  await step(page, ID, 3, '조항원문')
})
