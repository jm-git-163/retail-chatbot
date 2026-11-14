// 기대값의 원본 = W1-P3-02 시드(app/data/seed). 문장 일치가 아니라 ID·수치·이름 집합으로 판정한다(시나리오 P-7).
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { SEED_DIR } from './env'

export interface SeedProduct { id: string; name: string; category_id: string; price: number; material?: string }
export interface SeedPromotion { id: string; name: string; discount_type: 'percent' | 'amount'; discount_value: number; starts_on: string; ends_on: string; channel: string }
export interface SeedClause { no: string; title: string; text: string }
export interface SeedPolicy { id: string; title: string; clauses: SeedClause[] }
export interface SeedCategory { id: string; name: string }
export interface BrandGuide {
  id: string; title: string
  tone: Record<string, string>
  forbidden_expressions: string[]
  rules: string[]
  channels: Record<string, { max_chars: number; hashtags_max: number; emoji_max: number }>
  length: Record<string, string>
}

const read = <T>(f: string): T => JSON.parse(readFileSync(join(SEED_DIR, f), 'utf-8')) as T

export const products = read<SeedProduct[]>('products.json')
export const promotions = read<SeedPromotion[]>('promotions.json')
export const policies = read<SeedPolicy[]>('policy_docs.json')
export const categories = read<SeedCategory[]>('categories.json')
export const brandGuide = read<BrandGuide>('brand_guide.json')

export const productIds = new Set(products.map((p) => p.id))
export const productNames = new Set(products.map((p) => p.name))
export const promotionIds = new Set(promotions.map((p) => p.id))
export const productById = (id: string) => products.find((p) => p.id === id)
export const promotionById = (id: string) => promotions.find((p) => p.id === id)
export function clause(docId: string, no: string): SeedClause {
  const c = policies.find((d) => d.id === docId)?.clauses.find((x) => x.no === no)
  if (!c) throw new Error(`시드에 ${docId} ${no} 가 없습니다`)
  return c
}
