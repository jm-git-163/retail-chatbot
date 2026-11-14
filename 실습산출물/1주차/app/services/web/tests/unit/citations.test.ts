// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import CitationChips from '@/components/CitationChips.vue'
import ErrorBox from '@/components/ErrorBox.vue'
import type { Citation } from '@/api/types'

// W1-P4-05 출처 칩 — chat.yaml Citation.kind 6종, 근거 ID·제목, 그래프 경로, 중복 제거, 상품 카드와의 구분
const ALL: Citation[] = [
  { id: 'P-1023', kind: 'product', title: '린넨 레귤러 셔츠', card: { name: '린넨 레귤러 셔츠', price: 45000 } },
  { id: 'P-2001', kind: 'product', title: '카드 없는 상품 근거' },
  { id: 'PR-2026-11D', kind: 'promotion', title: '11월 온라인 할인' },
  { id: 'POL-OMNI#제1조', kind: 'policy', title: '옴니채널 반품 제1조', source: '고객센터 정책', snippet: '7일 이내 매장 반품' },
  { id: 'FAQ-012', kind: 'faq', title: '배송은 얼마나 걸리나요?' },
  { id: 'BG-TONE', kind: 'brand_guide', title: '모아리빙 브랜드 톤 가이드' },
  { id: 'G-P1023-P1031', kind: 'graph', title: '함께 코디하는 상품', path: ['P-1023', 'PAIRS_WITH', 'P-1031'] },
]

const chips = (w: ReturnType<typeof mount>) => w.findAll('[data-testid="citation-chip"]')

describe('CitationChips', () => {
  it('카드 있는 상품은 칩에서 빼고(카드로 그림) 나머지 kind 는 모두 칩으로 보인다', () => {
    const w = mount(CitationChips, { props: { citations: ALL, testid: 'citation-list' } })
    expect(w.find('[data-testid="citation-list"]').exists()).toBe(true)
    expect(chips(w).map((c) => c.attributes('data-citation-id'))).toEqual([
      'P-2001', 'PR-2026-11D', 'POL-OMNI#제1조', 'FAQ-012', 'BG-TONE', 'G-P1023-P1031',
    ])
  })

  it('kind 별 라벨·근거 ID·제목이 화면 글자로 보인다', () => {
    const w = mount(CitationChips, { props: { citations: ALL, testid: 'x', includeProducts: true } })
    const byId = (id: string) => chips(w).find((c) => c.attributes('data-citation-id') === id)!
    const expected: [string, string, string][] = [
      ['P-1023', '상품', '린넨 레귤러 셔츠'],
      ['PR-2026-11D', '프로모션', '11월 온라인 할인'],
      ['POL-OMNI#제1조', '정책', '옴니채널 반품 제1조'],
      ['FAQ-012', 'FAQ', '배송은 얼마나 걸리나요?'],
      ['BG-TONE', '브랜드 가이드', '모아리빙 브랜드 톤 가이드'],
      ['G-P1023-P1031', '관계', '함께 코디하는 상품'],
    ]
    for (const [id, kind, title] of expected) {
      const c = byId(id)
      expect(c.find('.ck').text(), id).toBe(kind)
      expect(c.find('[data-testid="citation-id"]').text(), id).toBe(id)
      expect(c.find('[data-testid="citation-title"]').text(), id).toBe(title)
      expect(c.attributes('data-kind')).toBe(ALL.find((x) => x.id === id)!.kind)
    }
  })

  it('그래프 근거는 facts 경로를 화살표로 잇고, 경로 없는 근거에는 경로 줄이 없다', () => {
    const w = mount(CitationChips, { props: { citations: ALL, testid: 'x' } })
    const paths = w.findAll('[data-testid="citation-path"]')
    expect(paths).toHaveLength(1)
    expect(paths[0].text()).toBe('P-1023 → PAIRS_WITH → P-1031')
    expect(paths[0].element.closest('[data-citation-id]')!.getAttribute('data-citation-id')).toBe('G-P1023-P1031')
  })

  it('같은 id 는 한 번만(처음 온 것) 보인다', () => {
    const dup: Citation[] = [
      { id: 'FAQ-012', kind: 'faq', title: '첫 제목' },
      { id: 'POL-OMNI#제1조', kind: 'policy', title: '조항' },
      { id: 'FAQ-012', kind: 'faq', title: '두 번째 제목' },
    ]
    const w = mount(CitationChips, { props: { citations: dup, testid: 'x' } })
    expect(chips(w).map((c) => c.attributes('data-citation-id'))).toEqual(['FAQ-012', 'POL-OMNI#제1조'])
    expect(chips(w)[0].find('[data-testid="citation-title"]').text()).toBe('첫 제목')
  })

  it('마우스 오버 설명(title)에 출처·원문 일부가 들어간다', () => {
    const w = mount(CitationChips, { props: { citations: ALL, testid: 'x' } })
    const pol = chips(w).find((c) => c.attributes('data-citation-id') === 'POL-OMNI#제1조')!
    expect(pol.attributes('title')).toBe('고객센터 정책\n7일 이내 매장 반품')
  })

  it('보일 칩이 없으면 컨테이너도 그리지 않는다(카드 상품만 있는 답변)', () => {
    const w = mount(CitationChips, { props: { citations: [ALL[0]], testid: 'citation-list' } })
    expect(w.find('[data-testid="citation-list"]').exists()).toBe(false)
  })
})

describe('ErrorBox', () => {
  it('코드·HTTP 상태·메시지·요청 ID 를 보이고, retryable 일 때만 다시 시도 버튼이 있다', async () => {
    const w = mount(ErrorBox, {
      props: { error: { code: 'UPSTREAM_TIMEOUT', message: '응답 지연', retryable: true, request_id: 'req-9', status: 504 }, title: '실패', testid: 'e', retryTestid: 'r' },
    })
    expect(w.text()).toContain('실패(UPSTREAM_TIMEOUT · HTTP 504)')
    expect(w.find('[data-testid="error-message"]').text()).toBe('응답 지연')
    expect(w.find('[data-testid="error-request-id"]').text()).toBe('요청 ID req-9')
    await w.find('[data-testid="r"]').trigger('click')
    expect(w.emitted('retry')).toHaveLength(1)

    const n = mount(ErrorBox, { props: { error: { code: 'BAD_REQUEST', message: 'x', retryable: false }, title: '실패', testid: 'e', retryTestid: 'r' } })
    expect(n.find('[data-testid="r"]').exists()).toBe(false)
    expect(n.find('[data-testid="error-request-id"]').exists()).toBe(false)
  })
})
