// 시나리오 정본(P5_테스트/W1-P5-01_테스트시나리오.md)에서 E2E 시나리오와 단계별 캡처 이름을 읽는다.
// 문서 형식 규칙(문서 머리 인용문): `#### <테스트ID> <제목>` + 항목 표(층 …) + 단계 표
//   | 단계 | 조작 | data-testid | 기대 결과 | 캡처 |
// 캡처 이름은 `{테스트ID}_{단계 2자리}_{설명}.png`. 스펙은 이 목록과 정확히 같은 이름으로만 캡처할 수 있다(helpers/step.ts).
import { readFileSync } from 'node:fs'
import { SCENARIO_DOC } from './env'

export interface E2EStep {
  no: number
  /** '01' 형식 */
  noText: string
  op: string
  testids: string[]
  expected: string
  /** 문서의 캡처 파일 이름(백틱 제거) */
  capture: string
  /** 캡처 이름에서 뽑은 설명 부분 */
  desc: string
}
export interface E2EScenario { id: string; title: string; steps: E2EStep[] }

/** 테스트ID_단계2자리_설명.png — 설명은 공백·경로 구분자·Windows 금지 문자 없이 1자 이상 */
export const CAPTURE_RE = /^(TS-(?:S[1-4]|CM)-\d{2})_(\d{2})_([^\s\\/:*?"<>|_][^\s\\/:*?"<>|]*)\.png$/

const untick = (s: string) => s.trim().replace(/^`+|`+$/g, '').trim()

function cells(line: string): string[] {
  const t = line.trim()
  if (!t.startsWith('|')) return []
  return t.replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim())
}

export function parseScenarioDoc(md: string): E2EScenario[] {
  const lines = md.split(/\r?\n/)
  const out: E2EScenario[] = []
  let cur: { id: string; title: string; layer?: string; steps: E2EStep[]; inSteps: boolean } | null = null
  const flush = () => { if (cur && cur.layer === 'E2E') out.push({ id: cur.id, title: cur.title, steps: cur.steps }) }
  for (const line of lines) {
    const h = line.match(/^####\s+(TS-[A-Z0-9]+-\d{2})\s+(.+?)\s*$/)
    if (h) { flush(); cur = { id: h[1], title: h[2], steps: [], inSteps: false }; continue }
    if (/^#{1,3}\s/.test(line)) { flush(); cur = null; continue }
    if (!cur) continue
    const c = cells(line)
    if (!c.length) { cur.inSteps = false; continue }
    if (c[0] === '층' && c.length >= 2) { cur.layer = c[1]; continue }
    if (c[0] === '단계' && c[c.length - 1] === '캡처') { cur.inSteps = true; continue }
    if (cur.inSteps) {
      if (/^-+$/.test(c[0].replace(/:/g, ''))) continue
      if (!/^\d{2}$/.test(c[0])) continue
      const capture = untick(c[c.length - 1])
      const m = capture.match(CAPTURE_RE)
      cur.steps.push({
        no: Number(c[0]), noText: c[0], op: c[1] ?? '',
        testids: [...(c[2] ?? '').matchAll(/`([^`]+)`/g)].map((x) => x[1]),
        expected: c.slice(3, c.length - 1).join(' | '),
        capture, desc: m ? m[3] : '',
      })
    }
  }
  flush()
  return out
}

let cache: E2EScenario[] | null = null
export function loadScenarios(): E2EScenario[] {
  if (!cache) cache = parseScenarioDoc(readFileSync(SCENARIO_DOC, 'utf-8'))
  return cache
}
export function scenario(id: string): E2EScenario {
  const s = loadScenarios().find((x) => x.id === id)
  if (!s) throw new Error(`시나리오 정본에 E2E 시나리오 ${id} 가 없습니다(${SCENARIO_DOC})`)
  return s
}
/** 테스트 제목 = "<테스트ID> <문서 제목>" — -Grep 으로 테스트ID 를 고를 수 있다 */
export const titleOf = (id: string) => `${id} ${scenario(id).title}`

/** 문서 자체 검사: 캡처 이름 형식, 테스트ID·단계 번호 일치, 단계 번호 연속, 이름 중복 없음. 문제 목록을 돌려준다. */
export function lintScenarios(list: E2EScenario[]): string[] {
  const errs: string[] = []
  const seen = new Set<string>()
  for (const s of list) {
    if (!s.steps.length) errs.push(`${s.id}: 단계 표가 없음`)
    s.steps.forEach((st, i) => {
      const m = st.capture.match(CAPTURE_RE)
      if (!m) { errs.push(`${s.id} 단계 ${st.noText}: 캡처 이름 형식 위반 "${st.capture}"`); return }
      if (m[1] !== s.id) errs.push(`${s.id} 단계 ${st.noText}: 캡처 테스트ID 불일치 "${st.capture}"`)
      if (m[2] !== st.noText) errs.push(`${s.id} 단계 ${st.noText}: 캡처 단계 번호 불일치 "${st.capture}"`)
      if (st.no !== i + 1) errs.push(`${s.id}: 단계 번호가 1부터 연속이 아님(${st.noText})`)
      if (seen.has(st.capture)) errs.push(`캡처 이름 중복 "${st.capture}"`)
      seen.add(st.capture)
    })
  }
  return errs
}

/** 문서 §0 요약의 "E2E 단계(= 캡처 파일) 합계: **N**" 값(없으면 null) */
export function declaredStepTotal(md = readFileSync(SCENARIO_DOC, 'utf-8')): number | null {
  const m = md.match(/E2E 단계\(= 캡처 파일\) 합계:\s*\*\*(\d+)\*\*/)
  return m ? Number(m[1]) : null
}
