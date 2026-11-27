import type { Promotion } from '@/api/types'

/** 목업 기준일(W1-P3-03 캡처 재현용). 실연동은 오늘(KST)을 쓴다. */
export const MOCK_TODAY = import.meta.env.VITE_MOCK_TODAY ?? '2026-11-14'

/** 오늘 날짜(KST) 'YYYY-MM-DD' — 프로모션 기간은 KST 날짜 기준(AC-FR05-1) */
export function todayKst(now = new Date()): string {
  return new Date(now.getTime() + 9 * 3600_000).toISOString().slice(0, 10)
}

/** 시작일 00:00 ~ 종료일 23:59:59(KST)를 날짜 비교로 판정 */
export function promoStatus(p: Promotion, today: string): 'active' | 'ended' | 'upcoming' {
  if (p.ends_on < today) return 'ended'
  if (p.starts_on > today) return 'upcoming'
  return 'active'
}
