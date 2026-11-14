// SCR-03 목업 문구 생성기 + 규칙 검사(설계서 §6.3 C-2·C-3·C-4, 브랜드 가이드 rules·channels·length).
// 목업도 critic처럼 동작한다: 규칙을 어긴 안은 '통과'로 내보내지 않고 excluded 로 바꾼다.
import type { Channel, Length, Product, Promotion, Variant } from '@/api/types'

export interface CopyRuleCtx {
  product: Product
  promo?: Promotion          // 진행 중 프로모션(없으면 할인 언급 금지)
  channel: Channel
  length: Length
  forbidden: string[]
}
export interface CopyVariant { text: string; status: Variant['status']; reason?: string }

export const LIMITS: Record<Length, [number, number]> = { short: [1, 40], medium: [41, 90], long: [91, 150] }
export const BANNER_MAX = 30
const CH = { online: '온라인', store: '매장', all: '전 채널' } as const

const md = (iso: string) => `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}`
const mdKo = (iso: string) => `${Number(iso.slice(5, 7))}월 ${Number(iso.slice(8, 10))}일`
const discount = (p: Promotion) => (p.discount_type === 'percent' ? `${p.discount_value}%` : `${p.discount_value.toLocaleString('ko-KR')}원 할인`)
/** 틀린 수치(시연용 안 3): 정률은 +10%p, 정액은 +10,000원 */
const wrongDiscount = (p: Promotion) => (p.discount_type === 'percent' ? `${p.discount_value + 10}%` : `${(p.discount_value + 10000).toLocaleString('ko-KR')}원 할인`)
const unit = (p: Promotion, n: number) => (p.discount_type === 'percent' ? `${n}%` : `${n.toLocaleString('ko-KR')}원`)

/** 문구가 규칙을 지키는지 검사한다. 위반 사유 목록(빈 배열이면 통과). */
export function checkCopy(text: string, ctx: CopyRuleCtx): string[] {
  const v: string[] = []
  const n = text.length
  if (ctx.channel === 'web_banner') {
    if (n > BANNER_MAX) v.push(`길이 초과: ${n}자 > ${BANNER_MAX}자`)
  } else {
    const [lo, hi] = LIMITS[ctx.length]
    if (n < lo || n > hi) v.push(`길이 범위 밖: ${n}자(${ctx.length} ${lo}~${hi}자)`)
  }
  if (!text.includes(ctx.product.name)) v.push('상품명 불일치')
  for (const w of ctx.forbidden) if (text.includes(w)) v.push(`금지 표현: ${w}`)
  // 소재 표기(예: "린넨 100%")의 %는 할인율이 아니므로 빼고 센다
  const scan = ctx.product.material ? text.split(ctx.product.material).join(' ') : text
  const pcts = [...scan.matchAll(/(\d+)%/g)].map((m) => Number(m[1]))
  const wons = [...scan.matchAll(/([\d,]+)원/g)].map((m) => Number(m[1].replace(/,/g, '')))
  if (ctx.promo) {
    if (!text.includes(CH[ctx.promo.channel])) v.push('채널 표기 없음')
    if (!text.includes(md(ctx.promo.ends_on)) && !text.includes(mdKo(ctx.promo.ends_on))) v.push('기간 표기 없음')
    const want = ctx.promo.discount_value
    const nums = ctx.promo.discount_type === 'percent' ? pcts : wons
    if (!nums.length || nums.some((x) => x !== want)) v.push(`수치 불일치: ${nums.map((n) => unit(ctx.promo!, n)).join(',') || '없음'} ≠ 근거 ${unit(ctx.promo, want)}`)
    // 정액 할인은 금액 바로 뒤에 '할인'이 있어야 한다(판매가로 오해 방지, R-7)
    if (ctx.promo.discount_type === 'amount' && [...scan.matchAll(/[\d,]+원(?!\s*할인)/g)].length) v.push('정액 할인 금액 뒤에 "할인" 없음(판매가로 오해)')
  } else if (pcts.length || /할인|세일/.test(text)) {
    v.push('근거 없는 할인 언급(진행 중 프로모션 없음)')
  }
  return v
}

function candidates(ctx: CopyRuleCtx): [string, string, string] {
  const { product: p, promo } = ctx
  const tag = (p.tags ?? [])[0] ?? '데일리'
  if (ctx.channel === 'web_banner') {
    if (promo) {
      return [
        `${p.name} ${CH[promo.channel]} ${discount(promo)}·${md(promo.ends_on)}까지`,
        `${md(promo.ends_on)}까지 ${CH[promo.channel]} ${discount(promo)} ${p.name}`,
        `${p.name} ${CH[promo.channel]} ${wrongDiscount(promo)}·${md(promo.ends_on)}까지`,
      ]
    }
    return [`${p.name}, ${tag}에 딱`, `${tag}엔 ${p.name}`, `${p.name} 최저가`]
  }
  const sale = promo ? `${mdKo(promo.ends_on)}까지 ${CH[promo.channel]} ${discount(promo).replace(/ 할인$/, '')} 할인` : ''
  const wrong = promo ? `${mdKo(promo.ends_on)}까지 ${CH[promo.channel]} ${wrongDiscount(promo).replace(/ 할인$/, '')} 할인` : '최저가'
  if (ctx.length === 'short') {
    return promo
      ? [`${p.name} ${CH[promo.channel]} ${discount(promo)}·${md(promo.ends_on)}까지`, `${md(promo.ends_on)}까지 ${CH[promo.channel]} ${discount(promo)}, ${p.name}`, `${p.name} ${wrong}`]
      : [`${p.name}, ${tag}에 잘 어울려요`, `${tag}엔 ${p.name}`, `${p.name} ${wrong}`]
  }
  const head = ctx.length === 'long' ? `${p.description ?? ''} ` : ''
  const colors = ctx.length === 'long' && p.colors?.length ? ` 색상은 ${p.colors.join('·')} 중에서 고를 수 있어요.` : ''
  const mat = (p.material ? ` 소재는 ${p.material}.` : '') + colors
  const tags = ` #${tag.replace(/\s/g, '')} #모아리빙`
  return promo
    ? [
        `${head}${p.name}, ${sale}.${mat}${tags}`,
        `${head}${sale}, 지금 ${p.name} 만나 보세요.${mat}${tags}`,
        `${head}${p.name}, ${wrong}.${mat}${tags}`,
      ]
    : [
        `${head}${p.name}, ${tag}에 잘 어울리는 선택이에요.${mat}${tags}`,
        `${head}${tag} 준비, ${p.name} 하나면 충분해요.${mat}${tags}`,
        `${head}${p.name} ${wrong}.${mat}${tags}`,
      ]
}

/**
 * 3안 생성: 안 1 = 첫 시도 통과, 안 2 = 첫 시도(일부러 짧게 깨진 초안) 실패 → 재생성 통과,
 * 안 3 = 재생성 후에도 위반(수치 불일치 또는 금지 표현) → 제외. 통과 표시 전 반드시 checkCopy 로 확인한다.
 */
export function makeVariants(ctx: CopyRuleCtx): CopyVariant[] {
  const [a, b, c] = candidates(ctx)
  const out: CopyVariant[] = []
  const va = checkCopy(a, ctx)
  out.push(va.length ? { text: '', status: 'excluded', reason: va.join(', ') } : { text: a, status: 'ok' })
  const vb = checkCopy(b, ctx)
  out.push(vb.length ? { text: '', status: 'excluded', reason: `${vb.join(', ')}(재생성 후에도 위반)` } : { text: b, status: 'regenerated' })
  const vc = checkCopy(c, ctx)
  out.push({ text: '', status: 'excluded', reason: `${(vc.length ? vc : ['검증 실패']).join(', ')}(재생성 후에도 위반)` })
  return out
}
