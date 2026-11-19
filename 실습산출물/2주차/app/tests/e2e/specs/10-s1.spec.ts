// S1 상품 추천 — TS-S1-01·TS-S1-02 (시나리오 정본 §3.1)
import { budgetMs } from '../helpers/env'
import { categories, productById, productIds, products } from '../helpers/seed'
import { titleOf } from '../helpers/scenario'
import { expect, step, test } from '../helpers/step'
import {
  agentChipLatencyMs, cardsIn, expectMode, expectSendReenabled, openFresh, sendChat, sentences, textOf, waitDone, wonAmounts,
} from '../helpers/ui'

const LINEN_OK = ['P-1003', 'P-1021', 'P-1023']   // 셔츠·린넨·≤ 50,000원 정답 집합(시나리오 전제)

test(titleOf('TS-S1-01'), async ({ page }) => {
  test.setTimeout(budgetMs(1))
  const ID = 'TS-S1-01'

  // 01 /chat 열기, 모드 확인
  await openFresh(page, '/chat')
  await expectMode(page, 'customer')
  await expect(page.getByTestId('chat-input')).toHaveValue('')
  await expect(page.getByTestId('chat-input')).toBeEditable()
  await step(page, ID, 1, '초기화면')

  // 02 질문 입력 → 보내기
  const q = '여름 출근용 린넨 셔츠 5만 원 이하로 추천해 줘'
  const { user, bot } = await sendChat(page, q)
  await expect(page.getByTestId('chat-send'), '클릭 직후 chat-send 비활성').toBeDisabled()
  await expect(user.getByTestId('msg-user')).toHaveText(q)
  await expect.poll(() => agentChipLatencyMs(page), { message: '클릭 후 5초 안에 agent-chip 노드 표시', timeout: 5_000 }).not.toBeNull()
  expect.soft(await agentChipLatencyMs(page), 'agent-chip 표시 지연(ms) ≤ 5000').toBeLessThanOrEqual(5_000)
  await step(page, ID, 2, '진행상태')

  // 03 완료 대기(P-6)
  await waitDone(page, bot)
  await expectSendReenabled(page)
  const text = await textOf(bot.getByTestId('msg-text'))
  expect(text, 'msg-text 비어 있지 않음').not.toBe('')
  const cards = cardsIn(bot)
  const n = await cards.count()
  expect.soft(n, 'product-cards 카드 수 1~5').toBeGreaterThanOrEqual(1)
  expect.soft(n).toBeLessThanOrEqual(5)
  const shown: string[] = []
  for (let i = 0; i < n; i++) {
    const card = cards.nth(i)
    const pid = (await card.getAttribute('data-product-id')) ?? ''
    const ctext = await textOf(card)
    shown.push(pid)
    expect.soft(LINEN_OK, `카드 상품 ID ${pid} ⊂ 정답 집합`).toContain(pid)
    const seed = productById(pid)
    expect.soft(seed, `카드 상품 ID ${pid} 가 시드에 있음`).toBeTruthy()
    if (seed) {
      expect.soft(ctext, `카드 ${pid}: 상품명이 시드 name 과 같음`).toContain(seed.name)
      expect.soft(ctext, `카드 ${pid}: 소재 표시`).toContain(seed.material ?? '')
    }
    expect.soft(ctext, `카드 ${pid}: 상품 ID 표시`).toContain(pid)
    const prices = wonAmounts(ctext)
    expect.soft(prices.length, `카드 ${pid}: 가격 표시`).toBeGreaterThanOrEqual(1)
    for (const p of prices) {
      expect.soft(p, `카드 ${pid}: 가격 ≤ 50,000`).toBeLessThanOrEqual(50_000)
      if (seed) expect.soft(p, `카드 ${pid}: 가격 = 시드 가격`).toBe(seed.price)
    }
    // AC-FR03-1 카드의 '추천 이유' — 상품명·가격·소재·ID 를 뺀 나머지 문구가 있어야 한다.
    // 현재 계약(ProductCard)·화면에 필드가 없어 실패가 예상된다(시나리오 §6 G-3).
    const rest = seed ? ctext.replace(seed.name, '').replace(seed.material ?? '', '').replace(pid, '')
      .replace(/[\d,]+\s*원/g, '').replace(/[·\s]/g, '').replace(seed.name.slice(0, 2), '') : ctext
    expect.soft(rest.length, `카드 ${pid}: 추천 이유 표시(G-3 — 계약에 필드 없음)`).toBeGreaterThanOrEqual(4)
  }
  // msg-text 에 추천 상품마다 ID 또는 상품명 + 만족 조건(린넨·5만 원 이하·셔츠 중 1개 이상)
  const sents = sentences(text)
  for (const pid of shown) {
    const name = productById(pid)?.name ?? pid
    const hit = sents.filter((s) => s.includes(pid) || s.includes(name))
    expect.soft(hit.length, `msg-text 에 ${pid}(${name}) 언급`).toBeGreaterThanOrEqual(1)
    expect.soft(hit.some((s) => /린넨|셔츠|5만\s*원|50,000\s*원/.test(s)), `${pid} 문장에 만족 조건`).toBe(true)
  }
  await step(page, ID, 3, '추천카드')

  // 04 👍 클릭 (feedback 범위 안 '도움됨' 버튼 — 개별 버튼 testid 미등재)
  const up = bot.getByTestId('feedback').getByRole('button', { name: '도움됨' })
  await up.click()
  await expect(up).toHaveAttribute('aria-pressed', 'true')
  await expect(bot.getByRole('alert'), '피드백 오류 표시 없음').toHaveCount(0)
  await step(page, ID, 4, '피드백')
})

test(titleOf('TS-S1-02'), async ({ page }) => {
  test.setTimeout(budgetMs(1))
  const ID = 'TS-S1-02'
  await openFresh(page, '/chat')
  await expectMode(page, 'customer')

  // 01 질문 전송
  const q = '린넨 셔츠 2만 원 이하로 추천해 줘'
  const { user, bot } = await sendChat(page, q)
  await expect(user.getByTestId('msg-user')).toHaveText(q)
  await expect(page.getByTestId('chat-send')).toBeDisabled()
  await step(page, ID, 1, '질문전송')

  // 02 완료 대기
  await waitDone(page, bot)
  const text = await textOf(bot.getByTestId('msg-text'))
  expect.soft(text, '"조건에 맞는 상품이 없" 포함').toContain('조건에 맞는 상품이 없')
  const relax = sentences(text).filter((s) => /(가격|예산|만\s*원|원|소재|카테고리|다른)/.test(s)
    && /(어떠|어때|보시겠|해\s*보세요|드릴까요|할까요|넓혀|올려|올리|바꿔|바꾸|대신|권해|추천해\s*드릴)/.test(s))
  expect.soft(relax.length, '완화 제안 1개 이상(가격·소재·카테고리 변경 문장)').toBeGreaterThanOrEqual(1)
  await expect.soft(bot.getByTestId('product-cards'), 'product-cards 없음').toHaveCount(0)
  const fakeIds = [...text.matchAll(/P-\d{4}/g)].map((m) => m[0]).filter((id) => !productIds.has(id))
  expect.soft(fakeIds, '지어낸 상품 ID 0').toEqual([])
  expect.soft(inventedProductNames(text, q), '시드에 없는 고유 상품명 0(AC-FR02-2)').toEqual([])
  await step(page, ID, 2, '없음안내')
})

/**
 * 상품명 판정(AC-FR02-2, TS-S1-02 단계 02): 상품 명사로 끝나는 명사구를 후보로 뽑아
 * 시드 name 에 완전 일치하거나, 질문 조건어·카테고리명·상품 명사만으로 된 일반 명사구면 허용, 그 밖은 지어낸 이름.
 * 명사구 경계: 앞 단어가 조사·어미(는·은·을·를·의·에·이·가·한·할·된·인·로·도·운·던·고·서·요·게)로 끝나면 끊는다.
 */
function inventedProductNames(text: string, question: string): string[] {
  const NOUNS = ['셔츠', '팬츠', '슬랙스', '데님', '니트', '가디건', '베스트', '원피스', '이불', '침구 세트', '러그']
  const generic = new Set<string>([
    ...question.split(/\s+/), ...categories.flatMap((c) => c.name.split(/[·\s]/)), ...NOUNS.flatMap((n) => n.split(' ')),
    '린넨', '면', '여름', '출근용', '반팔', '긴팔',
  ])
  const names = products.map((p) => p.name)
  const bad: string[] = []
  // 문장부호·괄호·대시는 명사구 경계 — 구간마다 따로 본다(예: "조건(린넨 셔츠 · …)" 의 "조건" 은 명사구에 붙지 않음)
  for (const seg of text.split(/[.,!?()[\]{}'"“”‘’·—–:;/]+/)) {
    const words = seg.split(/\s+/).filter(Boolean)
    for (let i = 0; i < words.length; i++) {
      const noun = NOUNS.find((n) => !n.includes(' ') && words[i].startsWith(n)) ?? (words[i] === '세트' && words[i - 1] === '침구' ? '세트' : undefined)
      if (!noun) continue
      const head = noun
      const phrase: string[] = [head]
      let j = i - 1
      while (j >= 0 && phrase.length < 5) {
        const w = words[j]
        if (/(는|은|을|를|의|에|이|가|한|할|된|인|로|도|운|던|고|서|요|게|과|와)$/.test(w) && !generic.has(w)) break
        phrase.unshift(w)
        j--
      }
      const full = phrase.join(' ')
      if (phrase.every((w) => generic.has(w))) continue
      // 어느 접미 구간이라도 시드 이름과 완전히 같으면 허용(앞에 붙은 일반 수식어는 무시)
      const ok = phrase.some((_, k) => names.includes(phrase.slice(k).join(' ')))
      if (!ok) bad.push(full)
    }
  }
  return [...new Set(bad)]
}
