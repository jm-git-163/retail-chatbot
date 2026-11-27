/**
 * 목업/실연동 모드 결정(W1-P4-05).
 * - VITE_MOCK=true  → 목업(과제 문구)
 * - VITE_MOCK=false → 실연동(같은 출처 /api, 운영 Dockerfile 이 이 값으로 빌드)
 * - 값 없음         → 목업(W1-P3-03 이후 기본값 유지 — `npm run dev`·캡처가 백엔드 없이 돈다)
 * - 그 밖의 값      → 오류. 'flase' 같은 오타가 조용히 목업으로 떨어지면 실연동 확인을 잘못 통과시킬 수 있다.
 */
export function resolveMock(raw: string | undefined): boolean {
  const v = (raw ?? '').trim().toLowerCase()
  if (v === '' || v === 'true') return true
  if (v === 'false') return false
  throw new Error(`VITE_MOCK 은 true 또는 false 여야 합니다(받은 값: ${JSON.stringify(raw)})`)
}
