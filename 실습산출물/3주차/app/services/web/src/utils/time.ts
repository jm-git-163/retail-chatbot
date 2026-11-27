// 모든 시각은 KST로 만들고 KST로 보여 준다(정본 D-5, AC-FR05-1 기준 시간대).
const fmt = new Intl.DateTimeFormat('ko-KR', {
  timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
})

/** ISO 문자열 → "2026-11-14 11:40"(KST) */
export function fmtKst(iso: string): string {
  const parts = Object.fromEntries(fmt.formatToParts(new Date(iso)).map((p) => [p.type, p.value]))
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour === '24' ? '00' : parts.hour}:${parts.minute}`
}

/** 현재 시각을 KST 오프셋(+09:00) ISO 문자열로 */
export function nowKstIso(now = new Date()): string {
  const k = new Date(now.getTime() + 9 * 3600_000)
  return k.toISOString().replace('Z', '+09:00').replace(/\.\d{3}/, '')
}
