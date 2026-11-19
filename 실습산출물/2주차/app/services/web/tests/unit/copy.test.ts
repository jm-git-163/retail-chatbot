import { describe, expect, it } from 'vitest'
import productsJson from '@seed/products.json'
import brandGuideJson from '@seed/brand_guide.json'
import { checkCopy, makeVariants } from '@/mocks/copy'
import { bestActivePromotion } from '@/mocks/server'
import type { Channel, Length, Product } from '@/api/types'

const products = productsJson as unknown as Product[]
const forbidden = (brandGuideJson as unknown as { forbidden_expressions: string[] }).forbidden_expressions
const channels: Channel[] = ['instagram', 'web_banner']
const lengths: Length[] = ['short', 'medium', 'long']

/** 마지막 글자 받침 여부. 한글이 아니면 null(판정 불가). */
const hasBatchim = (s: string) => {
  const c = s.charCodeAt(s.length - 1)
  return c >= 0xac00 && c <= 0xd7a3 ? (c - 0xac00) % 28 !== 0 : null
}
// [받침 있을 때, 없을 때] — 긴 조사부터 맞춰 본다
const JOSA: [string, string][] = [['이에요', '예요'], ['으로', '로'], ['은', '는'], ['이', '가'], ['을', '를'], ['과', '와']]
/** words 바로 뒤에 붙은 조사가 받침과 어긋난 곳 목록. 조사 뒤는 공백·문장부호·끝이어야 조사로 본다. */
function josaErrors(text: string, words: string[]): string[] {
  const out: string[] = []
  for (const w of words) {
    const b = hasBatchim(w)
    if (b === null) continue
    for (let i = text.indexOf(w); i >= 0; i = text.indexOf(w, i + 1)) {
      const rest = text.slice(i + w.length)
      const all = JOSA.flat().sort((x, y) => y.length - x.length)
      const m = all.find((j) => new RegExp(`^${j}(?=[\\s.,!?·]|$)`).test(rest))
      if (!m) continue
      const pair = JOSA.find((pr) => pr.includes(m))!
      if (m !== (b ? pair[0] : pair[1])) out.push(`"${w}${m}"`)
    }
  }
  return out
}

describe('SCR-03 목업 문구 — 통과 표시된 안은 규칙(C-2·C-3·C-4, 브랜드 가이드)을 모두 지킨다', () => {
  for (const p of products) {
    for (const channel of channels) {
      for (const length of lengths) {
        it(`${p.id} ${channel} ${length}`, () => {
          const promo = bestActivePromotion(p)
          const ctx = { product: p, promo, channel, length, forbidden }
          const vs = makeVariants(ctx)
          expect(vs).toHaveLength(3)
          for (const v of vs) {
            if (v.status === 'excluded') {
              expect(v.text).toBe('')
              expect(v.reason).toBeTruthy()
            } else {
              expect(checkCopy(v.text, ctx)).toEqual([])
              expect(v.text).toContain(p.name)                 // 다른 상품 문구가 나오지 않는다
            }
          }
          expect(vs[2].status).toBe('excluded')               // 안 3 = 제외 시연
        })
      }
    }
  }

  it('생성기가 전부 제외로 도망가지 않는다 — P-1023 은 모든 채널·길이에서 안 1·2가 통과, 전체 조합의 80% 이상에 통과 안이 있다', () => {
    const p = products.find((x) => x.id === 'P-1023')!
    for (const channel of channels) {
      for (const length of lengths) {
        const vs = makeVariants({ product: p, promo: bestActivePromotion(p), channel, length, forbidden })
        expect([vs[0].status, vs[1].status], `${channel} ${length}`).toEqual(['ok', 'regenerated'])
      }
    }
    let withPass = 0
    let total = 0
    for (const q of products) for (const channel of channels) for (const length of lengths) {
      total++
      if (makeVariants({ product: q, promo: bestActivePromotion(q), channel, length, forbidden }).some((v) => v.status !== 'excluded')) withPass++
    }
    expect(withPass / total).toBeGreaterThanOrEqual(0.8)
  })

  it('진행 중 프로모션이 없는 상품은 할인을 언급하지 않는다(P-1001 + 모든 채널·길이)', () => {
    const p = products.find((x) => x.id === 'P-1001')!
    expect(bestActivePromotion(p)).toBeUndefined()            // 전제: 진행 중 프로모션 없음
    for (const channel of channels) for (const length of lengths) {
      const vs = makeVariants({ product: p, promo: undefined, channel, length, forbidden })
      const passed = vs.filter((x) => x.status !== 'excluded')
      expect(passed.length, `${channel} ${length}`).toBeGreaterThan(0)
      for (const v of passed) {
        expect(v.text).toContain(p.name)
        // 소재 표기(면 100%)의 %는 할인율이 아니므로 빼고 본다
        expect(v.text.split(p.material ?? '\u0000').join(' ')).not.toMatch(/할인|세일|%/)
      }
    }
  })

  it('길게 문구는 다른 상품 정보를 섞지 않고 91~150자다(P-1028 러그 — qc 재현 사례)', () => {
    const p = products.find((x) => x.id === 'P-1028')!
    const vs = makeVariants({ product: p, promo: bestActivePromotion(p), channel: 'instagram', length: 'long', forbidden })
    for (const v of vs.filter((x) => x.status !== 'excluded')) {
      expect(v.text).toContain('워셔블 코튼 러그')
      expect(v.text).not.toContain('린넨')
      expect(v.text.length).toBeGreaterThanOrEqual(91)
      expect(v.text.length).toBeLessThanOrEqual(150)
    }
  })

  it('정액 할인은 금액 뒤에 "할인"이 붙는다(P-1024 짧게·배너, R-7) — 판매가로 오해되는 문구는 통과하지 않는다', () => {
    const p = products.find((x) => x.id === 'P-1024')!
    const promo = bestActivePromotion(p)!
    expect(promo.discount_type).toBe('amount')                // 전제: 정액 프로모션
    const won = `${promo.discount_value.toLocaleString('ko-KR')}원 할인`
    for (const length of lengths) {
      const ctx = { product: p, promo, channel: 'instagram' as Channel, length, forbidden }
      const passed = makeVariants(ctx).filter((x) => x.status !== 'excluded')
      expect(passed.length, `instagram ${length}`).toBeGreaterThan(0)
      for (const v of passed) {
        expect(v.text).toContain(won)
        expect(v.text).not.toMatch(/[\d,]+원(?!\s*할인)/)
      }
    }
    // 배너(30자): 상품명 13자 + 채널·할인액·기간을 다 넣으면 37자 → 줄이면 근거가 빠지므로 전부 제외가 맞다(문구 미노출)
    const banner = makeVariants({ product: p, promo, channel: 'web_banner', length: 'short', forbidden })
    expect(banner.map((v) => v.status)).toEqual(['excluded', 'excluded', 'excluded'])
    for (const v of banner) {
      expect(v.text).toBe('')
      expect(v.reason).toMatch(/길이 초과: \d+자 > 30자/)
    }
    // 모든 정액 프로모션 상품의 모든 통과 문구에도 같은 규칙
    for (const q of products) {
      const qp = bestActivePromotion(q)
      if (qp?.discount_type !== 'amount') continue
      for (const channel of channels) for (const length of lengths) {
        for (const v of makeVariants({ product: q, promo: qp, channel, length, forbidden }).filter((x) => x.status !== 'excluded')) {
          expect(v.text, `${q.id} ${channel} ${length}`).not.toMatch(/[\d,]+원(?!\s*할인)/)
        }
      }
    }
    const ctx = { product: p, promo, channel: 'instagram' as Channel, length: 'short' as Length, forbidden }
    expect(checkCopy(`${p.name} 온라인 ${promo.discount_value.toLocaleString('ko-KR')}원·${Number(promo.ends_on.slice(5, 7))}/${Number(promo.ends_on.slice(8, 10))}까지`, ctx))
      .toContain('정액 할인 금액 뒤에 "할인" 없음(판매가로 오해)')
  })

  it('조사 검사기 자체가 동작한다(음성 시험) — 받침 불일치를 잡고 맞는 조사는 통과시킨다', () => {
    expect([hasBatchim('러그'), hasBatchim('쿠션'), hasBatchim('Cup')]).toEqual([false, true, null])
    expect(josaErrors('린넨 쿠션는 좋아요', ['린넨 쿠션'])).toEqual(['"린넨 쿠션는"'])
    expect(josaErrors('코튼 러그을 만나 보세요', ['코튼 러그'])).toEqual(['"코튼 러그을"'])
    expect(josaErrors('코튼 러그이에요.', ['코튼 러그'])).toEqual(['"코튼 러그이에요"'])
    expect(josaErrors('린넨 쿠션은 좋아요, 코튼 러그를 보세요', ['린넨 쿠션', '코튼 러그'])).toEqual([])
    expect(josaErrors('린넨 쿠션이불', ['린넨 쿠션'])).toEqual([])            // 조사가 아닌 이어진 글자는 무시
  })

  it('조사가 받침과 맞는다 — 모든 상품·채널·길이의 통과 문구에서 상품명·태그 뒤 조사 검사', () => {
    const bad: string[] = []
    let texts = 0
    for (const p of products) for (const channel of channels) for (const length of lengths) {
      const vs = makeVariants({ product: p, promo: bestActivePromotion(p), channel, length, forbidden })
      for (const v of vs.filter((x) => x.status !== 'excluded')) {
        texts++
        for (const e of josaErrors(v.text, [p.name, ...(p.tags ?? [])])) bad.push(`${p.id} ${channel} ${length}: ${e}`)
      }
    }
    expect(bad).toEqual([])
    expect(texts).toBeGreaterThan(100)                          // 30상품 × 6조합 중 통과 문구가 충분히 검사됐다
  })

  it('규칙 검사기는 기간·채널 누락과 금지 표현을 잡는다', () => {
    const p = products.find((x) => x.id === 'P-1023')!
    const promo = bestActivePromotion(p)!
    const ctx = { product: p, promo, channel: 'instagram' as Channel, length: 'short' as Length, forbidden }
    expect(checkCopy(`${p.name} 10% 할인`, ctx)).toEqual(expect.arrayContaining(['채널 표기 없음', '기간 표기 없음']))
    expect(checkCopy(`${p.name} 온라인 10% 최저가 11/30까지`, ctx).some((x) => x.startsWith('금지 표현'))).toBe(true)
    expect(checkCopy(`${p.name} 온라인 20%·11/30까지`, ctx).some((x) => x.startsWith('수치 불일치'))).toBe(true)
  })
})
