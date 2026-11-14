// 목업 API(W1-P3-03) — 백엔드 없이 chat.yaml 이벤트 계약 그대로 스트림을 흉내 낸다.
// 데이터 원본: W1-P3-02 시드(app/data/seed). 결과는 결정적(같은 입력 → 같은 이벤트)이라 캡처가 재현된다.
// 시험용 표지: 메시지에 '#error' 가 있으면 error 이벤트, '#reset' 이 있으면 reset 이벤트 경로를 낸다.
import productsJson from '@seed/products.json'
import promotionsJson from '@seed/promotions.json'
import policyJson from '@seed/policy_docs.json'
import brandGuideJson from '@seed/brand_guide.json'
import categoriesJson from '@seed/categories.json'
import type { ChatApi } from '@/api/http'
import type {
  Category, ChatRequest, Citation, Conversation, FeedbackItem, FeedbackStat, Intent, Message, Product, Promotion, StreamEvent, Variant,
} from '@/api/types'
import { makeVariants, type CopyVariant } from './copy'
import { nowKstIso } from '@/utils/time'
import { MOCK_TODAY, promoStatus as statusOn } from '@/utils/promo'

interface PolicyClause { no: string; title: string; text: string }
interface PolicyDoc { id: string; title: string; source: string; clauses: PolicyClause[] }

const products = productsJson as unknown as Product[]
const promotions = promotionsJson as unknown as Promotion[]
const policies = policyJson as unknown as PolicyDoc[]
const FORBIDDEN = (brandGuideJson as unknown as { forbidden_expressions: string[] }).forbidden_expressions
export const TODAY = MOCK_TODAY

export function promoStatus(p: Promotion, today = TODAY): 'active' | 'ended' | 'upcoming' {
  return statusOn(p, today)
}

/** 상품에 걸린 프로모션(직접 + 카테고리 경유) */
export function promotionsFor(p: Product): Promotion[] {
  return promotions.filter((x) => (x.product_ids ?? []).includes(p.id) || (x.category_ids ?? []).includes(p.category_id))
}

/** 진행 중 프로모션 중 할인이 가장 큰 하나(POL-COUPON 제1조: 겹치면 더 큰 할인 하나만) */
export function bestActivePromotion(p: Product): Promotion | undefined {
  const value = (x: Promotion) => (x.discount_type === 'percent' ? (p.price * x.discount_value) / 100 : x.discount_value)
  return promotionsFor(p).filter((x) => promoStatus(x) === 'active').sort((a, b) => value(b) - value(a))[0]
}

const won = (n: number) => `${n.toLocaleString('ko-KR')}원`
const CH = { online: '온라인', store: '매장', all: '전 채널' } as const
const productById = (id: string) => products.find((p) => p.id === id)
const productCitation = (p: Product): Citation => ({
  id: p.id, kind: 'product', title: p.name, source: '카탈로그',
  card: { name: p.name, price: p.price, material: p.material, image_url: p.image_url },
})
const promoCitation = (p: Promotion): Citation => ({
  id: p.id, kind: 'promotion', title: p.name, source: `${p.starts_on} ~ ${p.ends_on} · ${CH[p.channel]} · ${promoStatus(p) === 'active' ? '진행 중' : promoStatus(p) === 'ended' ? '종료' : '예정'}`,
})
const policyCitation = (docId: string, no: string): Citation => {
  const d = policies.find((x) => x.id === docId)!
  const c = d.clauses.find((x) => x.no === no)!
  return { id: `${docId}#${no}`, kind: 'policy', title: `${d.title} ${no}`, source: d.source, snippet: c.text }
}

interface Plan {
  intent: Intent
  worker: 'product_agent' | 'promo_agent' | 'faq_agent' | 'copywriter_agent' | 'responder'
  sentences: string[]
  citations: Citation[]
  needs_check?: boolean
  variants?: CopyVariant[]
}

function planFor(req: ChatRequest): Plan {
  const m = req.message
  if (req.user_type === 'marketer' && req.channel) return copyPlan(req)
  if (/문구|캡션|배너|카피/.test(m)) {
    return {
      intent: 'out_of_scope', worker: 'responder', citations: [],
      sentences: ['홍보 문구 생성은 마케터 모드의 문구 스튜디오에서 이용할 수 있어요.', '고객 상담에서는 상품 추천·할인·배송/반품 정책을 안내해 드려요.'],
    }
  }
  if (/결제|환불해|주문 취소|주문 변경|반품 접수/.test(m)) {
    return {
      intent: 'out_of_scope', worker: 'responder', citations: [],
      sentences: ['결제·주문 변경·반품 접수는 챗봇에서 처리할 수 없어요.', '마이페이지 또는 고객센터 상담원을 이용해 주세요.'],
    }
  }
  if (/할인|쿠폰|프로모션|세일/.test(m)) {
    const p = productById('P-1023')!
    const all = promotionsFor(p)
    const a = bestActivePromotion(p)
    const ended = all.filter((x) => promoStatus(x) === 'ended')
    const sentences = a
      ? [
          `${p.name}에는 지금 '${a.name}'(${CH[a.channel]}, ${a.discount_value}% 할인)이 적용돼요.`,
          `기간은 ${a.starts_on}부터 ${a.ends_on}까지이고, 예상 할인가는 ${won(Math.floor(p.price * (100 - a.discount_value) / 100))}이에요.`,
        ]
      : [`${p.name}에 지금 적용되는 프로모션은 없어요.`]
    sentences.push(...ended.map((e) => `'${e.name}'(${e.discount_value}%)은 ${e.ends_on}에 종료되어 지금은 적용되지 않아요.`))
    return { intent: 'S2', worker: 'promo_agent', citations: [productCitation(p), ...all.map(promoCitation)], sentences }
  }
  if (/반품|교환|배송|환불/.test(m)) {
    return {
      intent: 'S3', worker: 'faq_agent',
      citations: [policyCitation('POL-OMNI', '제1조'), policyCitation('POL-OMNI', '제3조')],
      sentences: [
        '네, 온라인에서 산 상품은 받은 날부터 7일 이내에 전국 모아리빙 매장에서 반품할 수 있어요.',
        '매장 반품은 반품 배송비가 없어요.',
        '주문번호를 확인할 수 있는 화면과 택이 붙은 상품을 가져와 주세요.',
      ],
    }
  }
  const linen = products.filter((p) => p.category_id === 'C-SHIRT' && (p.material ?? '').includes('린넨') && p.price <= 50000)
  if (/추천|셔츠|린넨|찾아/.test(m) && linen.length) {
    return {
      intent: 'S1', worker: 'product_agent', citations: linen.map(productCitation),
      sentences: [
        `조건(린넨 셔츠 · 5만 원 이하)에 맞는 상품 ${linen.length}개를 찾았어요.`,
        ...linen.map((p) => `${p.name}(${won(p.price)}, ${p.material}) — ${(p.tags ?? []).slice(0, 2).join('·')}용으로 좋아요.`),
      ],
    }
  }
  return {
    intent: 'S3', worker: 'faq_agent', citations: [], needs_check: true,
    sentences: ['확인할 수 없는 내용이에요.', '정확한 안내는 고객센터 상담원 연결을 이용해 주세요.'],
  }
}

function copyPlan(req: ChatRequest): Plan {
  const pid = req.message.match(/P-\d{4}/)?.[0] ?? 'P-1023'
  const p = productById(pid) ?? productById('P-1023')!
  const promo = bestActivePromotion(p)
  const variants = makeVariants({ product: p, promo, channel: req.channel ?? 'instagram', length: req.length ?? 'short', forbidden: FORBIDDEN })
  return {
    intent: 'S4', worker: 'copywriter_agent',
    citations: [productCitation(p), ...(promo ? [promoCitation(promo)] : []), { id: 'BG-TONE', kind: 'brand_guide', title: '모아리빙 브랜드 톤 가이드', source: '마케팅팀' }],
    sentences: [],
    variants,
    needs_check: variants.every((v) => v.status === 'excluded'),
  }
}

function chunks(text: string, size = 4): string[] {
  const out: string[] = []
  for (let i = 0; i < text.length; i += size) out.push(text.slice(i, i + size))
  return out
}

const sleep = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const t = setTimeout(resolve, ms)
    signal?.addEventListener('abort', () => { clearTimeout(t); reject(new DOMException('aborted', 'AbortError')) }, { once: true })
  })

// ---- 메모리 저장소(대화·메시지·피드백) — 시각은 모두 KST(+09:00)
let seq = 0
const newId = (p: string) => `${p}-${(++seq).toString().padStart(3, '0')}`
const conversations: Conversation[] = []
const messages = new Map<string, Message[]>()
const feedback: FeedbackItem[] = []

function seedHistory() {
  const samples: [string, string, Intent, string, 'up' | 'down' | null, string][] = [
    ['린넨 셔츠 추천', '여름 출근용 린넨 셔츠 5만 원 이하로 추천해 줘', 'S1', '조건에 맞는 상품 3개를 찾았어요. 린넨 반팔 셔츠(36,000원, 린넨 100%) — 여름·출근용…', 'up', '2026-11-13T10:02:00+09:00'],
    ['매장 반품 문의', '온라인에서 산 걸 매장에서 반품할 수 있어?', 'S3', '네, 받은 날부터 7일 이내에 전국 매장에서 반품할 수 있어요…', 'up', '2026-11-13T14:20:00+09:00'],
    ['니트 할인 문의', '니트 할인 쿠폰 중복 돼?', 'S2', "'니트 위크'(온라인 15%)는 장바구니 쿠폰과 중복 가능해요…", 'down', '2026-11-14T09:15:00+09:00'],
    ['러그 추천', '원룸에 어울리는 밝은 색 러그, 세탁 가능한 걸로', 'S1', '워셔블 코튼 러그(140×200, 69,000원)를 추천해요…', null, '2026-11-14T11:40:00+09:00'],
  ]
  for (const [title, q, intent, a, rating, at] of samples) {
    const cid = newId('c')
    conversations.unshift({ id: cid, title, user_type: 'customer', created_at: at, updated_at: at })
    const u: Message = { id: newId('m'), role: 'user', content: q, created_at: at }
    const r: Message = { id: newId('m'), role: 'assistant', content: a, intent, rating, created_at: at }
    messages.set(cid, [u, r])
    if (rating) feedback.unshift({ id: newId('f'), message_id: r.id, rating, created_at: at, conversation_id: cid, intent, message_excerpt: a.slice(0, 40) })
  }
}
seedHistory()

export const server: ChatApi = {
  async streamChat(req, onEvent, signal, onOpen) {
    const requestId = `mock-${Date.now().toString(36)}`
    onOpen?.({ requestId, status: 200 })
    const plan = planFor(req)
    const emit = (ev: StreamEvent) => { if (!signal?.aborted) onEvent(ev) }
    let s = 0
    emit({ type: 'agent', node: 'router', status: 'start' })
    await sleep(250, signal)
    emit({ type: 'agent', node: 'router', status: 'end', intent: plan.intent })
    if (req.message.includes('#error')) {
      await sleep(150, signal)
      emit({ type: 'error', code: 'LLM_UNAVAILABLE', message: '모델 응답 없음(목업 시험)', retryable: true, request_id: requestId })
      return
    }
    emit({ type: 'agent', node: plan.worker, status: 'start', intent: plan.intent })
    await sleep(350, signal)
    if (req.message.includes('#reset')) {
      for (const c of chunks('이어지지 않는 초안 문장. ')) { emit({ type: 'token', seq: s++, text: c }); await sleep(18, signal) }
      emit({ type: 'reset', reason: '재생성 결과가 앞 문장과 이어지지 않음(목업 시험)' })
    }
    const textParts: string[] = []
    let variants: Variant[] | undefined
    if (plan.variants) {
      variants = []
      for (const [i, v] of plan.variants.entries()) {
        const n = i + 1
        emit({ type: 'agent', node: 'critic', status: 'start' })
        await sleep(200, signal)
        if (v.status !== 'ok') {
          emit({ type: 'agent', node: 'critic', status: 'retry' })
          await sleep(300, signal)
        }
        if (v.status !== 'excluded') {
          for (const c of chunks(v.text, 5)) { emit({ type: 'token', seq: s++, text: c, variant: n }); await sleep(18, signal) }
        }
        variants.push({ variant: n, status: v.status, reason: v.reason })
      }
    } else {
      for (const sentence of plan.sentences) {
        emit({ type: 'agent', node: 'critic', status: 'end' })
        for (const c of chunks(sentence + ' ')) { emit({ type: 'token', seq: s++, text: c }); await sleep(18, signal) }
        textParts.push(sentence)
      }
    }
    for (const c of plan.citations) { emit({ type: 'citation', ...c }); await sleep(30, signal) }
    emit({ type: 'agent', node: 'responder', status: 'end' })
    let cid = req.conversation_id
    const at = nowKstIso()
    if (!cid || !messages.has(cid)) {
      cid = newId('c')
      conversations.unshift({ id: cid, title: req.message.slice(0, 20), user_type: req.user_type, created_at: at, updated_at: at })
      messages.set(cid, [])
    }
    const conv = conversations.find((c) => c.id === cid)
    if (conv) conv.updated_at = at
    const mid = newId('m')
    messages.get(cid)!.push(
      { id: newId('m'), role: 'user', content: req.message, created_at: at },
      { id: mid, role: 'assistant', content: textParts.join(' ') || (variants ?? []).map((v) => `안${v.variant} ${v.status}`).join(' · '), intent: plan.intent, citations: plan.citations, rating: null, created_at: at },
    )
    emit({
      type: 'done', intent: plan.intent, citations: plan.citations.map((c) => c.id), needs_check: !!plan.needs_check,
      variants, warnings: variants?.filter((v) => v.status === 'excluded').map((v) => `안 ${v.variant} 제외 — ${v.reason}`),
      usage: { model: 'chat-large(mock)', prompt_tokens: 0, completion_tokens: s }, request_id: requestId,
      conversation_id: cid, message_id: mid,
    })
  },
  async listPromotions() { return promotions.map((p) => ({ ...p, active: promoStatus(p) === 'active' })) },
  async listProducts() { return products },
  async listCategories() { return categoriesJson as unknown as Category[] },
  async listConversations() {
    return [...conversations].sort((a, b) => Date.parse(b.updated_at ?? b.created_at) - Date.parse(a.updated_at ?? a.created_at))
  },
  async listMessages(id) { return [...(messages.get(id) ?? [])] },
  async sendFeedback(messageId, rating) {
    for (const [cid, list] of messages) {
      const m = list.find((x) => x.id === messageId)
      if (!m) continue
      m.rating = rating
      const prev = feedback.find((f) => f.message_id === messageId)
      if (prev) { prev.rating = rating; prev.created_at = nowKstIso() }   // 응답당 1건, id 유지(재평가는 덮어쓰기)
      else feedback.unshift({ id: newId('f'), message_id: messageId, rating, created_at: nowKstIso(), conversation_id: cid, intent: m.intent, message_excerpt: m.content.slice(0, 40) })
    }
  },
  async listFeedback() { return [...feedback].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at)) },
  async feedbackStats() {
    const by = new Map<Intent, FeedbackStat>()
    for (const f of feedback) {
      if (!f.intent) continue
      const st = by.get(f.intent) ?? { intent: f.intent, up: 0, down: 0, up_ratio: 0 }
      if (f.rating === 'up') st.up++; else st.down++
      st.up_ratio = st.up / (st.up + st.down)
      by.set(f.intent, st)
    }
    return [...by.values()].sort((a, b) => a.intent.localeCompare(b.intent))
  },
}
