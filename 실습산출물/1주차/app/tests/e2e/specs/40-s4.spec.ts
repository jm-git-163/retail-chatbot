// S4 홍보 문구 생성 — TS-S4-01·02·03 (시나리오 정본 §3.4)
// 테스트 타임아웃은 P-6·G-7 에 따라 95초 이상(budgetMs(1) = 110초).
// 브랜드 톤 판정 기준은 시드 brand_guide.json(BG-TONE)에서 읽는다: 톤 키(기본·산뜻·차분), 금지 표현, 채널별 글자·해시태그·이모지 상한.
import { type Locator, type Page } from '@playwright/test'
import { budgetMs, DONE_TIMEOUT_MS } from '../helpers/env'
import { brandGuide, productById } from '../helpers/seed'
import { titleOf } from '../helpers/scenario'
import { expect, step, test } from '../helpers/step'
import {
  charLen, chipInfos, chipsIn, expectMode, navigate, openFresh, sendChat, sentences, switchToMarketer, textOf, waitDone, wonAmounts,
} from '../helpers/ui'

const STATUS = ['재생성 후 통과', '통과', '제외'] as const   // 긴 것부터 검사('통과'가 '재생성 후 통과'에 포함됨)
type VStatus = (typeof STATUS)[number]
interface VariantView { n: number; status: VStatus | null; body: string }

const P = productById('P-1023')!

async function readVariant(page: Page, n: number): Promise<VariantView> {
  const v = page.getByTestId(`variant-${n}`)
  const head = await textOf(v.locator('header'))
  const status = STATUS.find((s) => head.includes(s)) ?? null
  const body = (await v.locator('p').count()) ? await textOf(v.locator('p').first()) : ''
  return { n, status, body }
}

/** 3안 생성 완료 대기: 세 칸 모두 상태가 붙으면 done(상태는 done.variants 로만 채워진다), 또는 오류(role=alert) */
async function waitVariantsDone(page: Page): Promise<VariantView[]> {
  const err = page.getByTestId('scr-03').getByRole('alert')
  await expect.poll(async () => {
    if (await err.count()) return 'error'
    const vs = await Promise.all([1, 2, 3].map((n) => readVariant(page, n)))
    return vs.every((v) => v.status) ? 'done' : 'pending'
  }, { message: '3안 생성 완료(done) 대기', timeout: DONE_TIMEOUT_MS, intervals: [500] }).not.toBe('pending')
  await expect(err, '스튜디오 생성이 오류로 끝남').toHaveCount(0)
  await expect(page.getByTestId('studio-generate'), '생성이 끝나면 studio-generate 재활성').toBeEnabled()
  return Promise.all([1, 2, 3].map((n) => readVariant(page, n)))
}

/** 브랜드 톤·채널 규격(brand_guide.json) 위반 목록 */
function brandViolations(copy: string, channel: 'instagram' | 'web_banner', tone: string): string[] {
  const out: string[] = []
  const ch = brandGuide.channels[channel]
  for (const w of brandGuide.forbidden_expressions) if (copy.includes(w)) out.push(`금지 표현 "${w}"`)
  if (charLen(copy) > ch.max_chars) out.push(`글자 수 ${charLen(copy)} > ${ch.max_chars}`)
  const tags = copy.match(/#[^\s#]+/g) ?? []
  if (tags.length > ch.hashtags_max) out.push(`해시태그 ${tags.length} > ${ch.hashtags_max}`)
  const emoji = copy.match(/\p{Extended_Pictographic}/gu) ?? []
  if (emoji.length > ch.emoji_max) out.push(`이모지 ${emoji.length} > ${ch.emoji_max}`)
  // 톤 규칙 중 화면에서 셀 수 있는 것: 산뜻 "느낌표는 한 번까지", 차분 "감탄사와 이모지 없음"
  const rule = brandGuide.tone[tone] ?? ''
  if (/느낌표는 한 번까지/.test(rule) && (copy.match(/!/g) ?? []).length > 1) out.push('느낌표 2회 이상(톤 규칙)')
  if (/이모지 없음/.test(rule) && emoji.length) out.push('이모지 사용(톤 규칙)')
  return out
}

/** 할인율(%) 목록 — 소재 표기(예: 린넨 100%)는 할인율이 아니므로 뺀다 */
function percents(copy: string): number[] {
  const scan = P.material ? copy.split(P.material).join(' ') : copy
  return [...scan.matchAll(/(\d+)\s*%/g)].map((m) => Number(m[1]))
}

async function expectToneOptions(tone: Locator): Promise<void> {
  const opts = (await tone.locator('option').allInnerTexts()).map((s) => s.trim())
  expect.soft(new Set(opts), 'studio-tone 선택지 = 브랜드 가이드 톤 키').toEqual(new Set(Object.keys(brandGuide.tone)))
}

test(titleOf('TS-S4-01'), async ({ page }) => {
  test.setTimeout(budgetMs(1))
  const ID = 'TS-S4-01'
  const TONE = '산뜻'

  // 01 마케터 모드 전환
  await openFresh(page, '/chat')
  await switchToMarketer(page)
  await step(page, ID, 1, '마케터모드')

  // 02 /studio → 상품·채널·톤·길이
  await navigate(page, '/studio')
  await expectMode(page, 'marketer')
  const product = page.getByTestId('studio-product')
  await expect(product.locator('option[value="P-1023"]')).toHaveCount(1)   // 상품 목록(카탈로그) 로드 대기
  await product.selectOption('P-1023')
  await page.getByTestId('studio-channel').getByRole('radio', { name: /인스타그램/ }).check()
  const tone = page.getByTestId('studio-tone')
  await expectToneOptions(tone)
  expect(Object.keys(brandGuide.tone), `톤 '${TONE}' 이 브랜드 가이드에 있음`).toContain(TONE)
  await tone.selectOption(TONE)
  await page.getByTestId('studio-length').selectOption('short')
  await expect(product).toHaveValue('P-1023')
  await expect(page.getByTestId('studio-channel').getByRole('radio', { name: /인스타그램/ })).toBeChecked()
  await expect(tone).toHaveValue(TONE)
  await expect(page.getByTestId('studio-length')).toHaveValue('short')
  await expect(page.getByTestId('studio-generate')).toBeEnabled()
  await step(page, ID, 2, '조건선택')

  // 03 생성 → 완료 대기
  await page.getByTestId('studio-generate').click()
  const vs = await waitVariantsDone(page)
  const live = vs.filter((v) => v.status !== '제외')
  for (const v of vs) {
    expect.soft(v.status, `안 ${v.n} 상태 ∈ {통과, 재생성 후 통과, 제외}`).not.toBeNull()
    if (v.status === '제외') {
      expect.soft(v.body.replace(/^⚠\s*/, '').length, `안 ${v.n}(제외): 사유 표시`).toBeGreaterThan(0)
      await expect.soft(page.getByTestId(`variant-${v.n}`).locator('footer'), `안 ${v.n}(제외): 문구(글자 수) 없음`).toHaveCount(0)
      continue
    }
    const len = charLen(v.body)
    expect.soft(len, `안 ${v.n}: 문구 1~150자`).toBeGreaterThanOrEqual(1)
    expect.soft(len).toBeLessThanOrEqual(150)
    expect.soft(v.body, `안 ${v.n}: "20%" 를 할인으로 쓰지 않음`).not.toMatch(/(^|[^\d])20\s*%/)
    for (const w of wonAmounts(v.body)) expect.soft(w, `안 ${v.n}: 가격을 쓰면 45,000원`).toBe(P.price)
    for (const pct of percents(v.body)) expect.soft(pct, `안 ${v.n}: 할인을 쓰면 10%`).toBe(10)
    expect.soft(brandViolations(v.body, 'instagram', TONE), `안 ${v.n}: 브랜드 톤·채널 규격(brand_guide.json)`).toEqual([])
  }
  // 칸끼리 같은 문장 0
  const seen = new Map<string, number>()
  for (const v of live) for (const s of sentences(v.body)) {
    if (seen.has(s) && seen.get(s) !== v.n) expect.soft(s, `안 ${seen.get(s)}·안 ${v.n} 에 같은 문장`).toBe('(중복 없음)')
    seen.set(s, v.n)
  }
  await step(page, ID, 3, '3안결과')

  // 04 근거 영역
  const chips = await chipInfos(chipsIn(page.getByTestId('scr-03'), 'studio-citation-list'))
  const ids = chips.map((c) => `${c.id} ${c.text}`)
  expect.soft(chips.length, 'studio-citation-list 칩 ≥ 1').toBeGreaterThanOrEqual(1)
  expect.soft(ids.some((s) => s.includes('P-1023')), '근거에 P-1023').toBe(true)
  const usesDiscount = live.some((v) => percents(v.body).length > 0 || /할인/.test(v.body))
  if (usesDiscount) expect.soft(ids.some((s) => s.includes('PR-2026-11D')), '할인을 쓴 안이 있으면 근거에 PR-2026-11D').toBe(true)
  expect.soft(ids.filter((s) => s.includes('PR-2026-07')), 'PR-2026-07 은 근거로 나오지 않음').toEqual([])
  await step(page, ID, 4, '근거칩')
})

test(titleOf('TS-S4-02'), async ({ page }) => {
  test.setTimeout(budgetMs(1))
  const ID = 'TS-S4-02'
  // 전제: TS-S4-01 단계 01 과 같은 마케터 모드(캡처 단계 아님)
  await openFresh(page, '/chat')
  await switchToMarketer(page)

  // 01 /studio → P-1023, 웹 배너
  await navigate(page, '/studio')
  const product = page.getByTestId('studio-product')
  await expect(product.locator('option[value="P-1023"]')).toHaveCount(1)
  await product.selectOption('P-1023')
  await page.getByTestId('studio-channel').getByRole('radio', { name: /웹 배너/ }).check()
  await expect(page.getByTestId('studio-length'), '웹 배너면 studio-length 비활성').toBeDisabled()
  await step(page, ID, 1, '배너선택')

  // 02 생성 → 완료 대기
  await page.getByTestId('studio-generate').click()
  const vs = await waitVariantsDone(page)
  const tone = await page.getByTestId('studio-tone').inputValue()
  for (const v of vs) {
    if (v.status === '제외') {
      expect.soft(v.body.replace(/^⚠\s*/, '').length, `안 ${v.n}(제외): 사유 표시`).toBeGreaterThan(0)
      continue
    }
    expect.soft(charLen(v.body), `안 ${v.n}: 공백 포함 ≤ 30자 — "${v.body}"`).toBeLessThanOrEqual(30)
    expect.soft(charLen(v.body), `안 ${v.n}: 문구 있음`).toBeGreaterThanOrEqual(1)
    expect.soft(brandViolations(v.body, 'web_banner', tone), `안 ${v.n}: 브랜드 톤·채널 규격(brand_guide.json)`).toEqual([])
  }
  await step(page, ID, 2, '배너결과')
})

test(titleOf('TS-S4-03'), async ({ page }) => {
  test.setTimeout(budgetMs(1))
  const ID = 'TS-S4-03'

  // 01 고객 모드 확인 → /studio
  await openFresh(page, '/chat')
  await expectMode(page, 'customer')
  await navigate(page, '/studio')
  await expect(page.getByTestId('studio-generate'), '고객 모드에서 studio-generate 비활성').toBeDisabled()
  await step(page, ID, 1, '생성비활성')

  // 02 /chat 에서 홍보 문구 요청
  await navigate(page, '/chat')
  await expectMode(page, 'customer')
  const { bot } = await sendChat(page, 'P-1023 인스타 캡션 3개 써 줘')
  await waitDone(page, bot)
  const text = await textOf(bot.getByTestId('msg-text'))
  expect.soft(text, '범위 밖 안내 — 마케터 모드에서 이용 가능하다는 문장').toMatch(/마케터\s*모드/)
  // 홍보 문구 0: 해시태그·할인율·느낌표 카피·상품명+기간 홍보 문장이 없어야 한다
  expect.soft(text.match(/#[^\s#]+/g) ?? [], '홍보 문구(해시태그) 0').toEqual([])
  expect.soft(percents(text), '홍보 문구(할인율) 0').toEqual([])
  expect.soft(sentences(text).filter((s) => s.includes(P.name) && /까지|할인|만나 보세요/.test(s)), '홍보 문구(상품 홍보 문장) 0').toEqual([])
  await expect.soft(bot.getByTestId('citation-list'), 'citation-list 없음').toHaveCount(0)
  await expect.soft(bot.getByTestId('product-cards'), 'product-cards 없음').toHaveCount(0)
  await step(page, ID, 2, '범위밖안내')
})
