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

  it('진행 중 프로모션이 없는 상품은 할인을 언급하지 않는다(P-1028 러그 + 길게 — qc 재현 사례)', () => {
    const p = products.find((x) => x.id === 'P-1028')!
    const promo = bestActivePromotion(p)
    const vs = makeVariants({ product: p, promo, channel: 'instagram', length: 'long', forbidden })
    for (const v of vs.filter((x) => x.status !== 'excluded')) {
      expect(v.text).toContain('워셔블 코튼 러그')
      expect(v.text).not.toContain('린넨')
      expect(v.text.length).toBeGreaterThanOrEqual(91)
      expect(v.text.length).toBeLessThanOrEqual(150)
    }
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
