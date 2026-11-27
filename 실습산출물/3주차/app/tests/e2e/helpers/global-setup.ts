// 전역 준비(테스트 시작 전 1회, 러너 프로세스):
//  1) 시나리오 정본에서 E2E 시나리오·단계·캡처 이름을 읽고 형식을 검사한다(틀리면 시작 시 오류).
//  2) §0 요약의 단계 합계(34)와 실제 단계 수 합계를 대조한다.
//  3) specs/ 에 문서의 E2E 시나리오가 모두 구현돼 있는지 확인한다.
//  4) 문서의 data-testid ↔ screen_spec ↔ 웹 코드 data-testid 를 대조해 결과를 기록한다(불일치는 경고로 보고).
//  5) 결과 폴더에 이미 캡처가 있으면 멈춘다(같은 RUN_TS 재사용 시 섞임 방지).
//  6) 대상 주소가 응답하는지 확인한다.
//  7) 기대 캡처 목록을 expected_captures.json 으로 남긴다(e2e.ps1 요약이 읽는다).
import { existsSync, mkdirSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import {
  BASE_URL, E2E_ROOT, EXPECTED_FILE, FAULT_MODE, OUT_ROOT, RUN_DIR, RUN_TS, SCENARIO_DOC, SEED_DIR, WEEK_DIR,
} from './env'
import { declaredStepTotal, lintScenarios, loadScenarios } from './scenario'

const SCREEN_SPEC = join(WEEK_DIR, 'P3_설계', 'screens', 'screen_spec.json')
const WEB_SRC = join(WEEK_DIR, 'app', 'services', 'web', 'src')

function walk(dir: string, ext: RegExp, out: string[] = []): string[] {
  if (!existsSync(dir)) return out
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) walk(p, ext, out)
    else if (ext.test(n)) out.push(p)
  }
  return out
}

/** 웹 코드의 testid: 정적 값 + 템플릿 리터럴(`promo-card-${p.id}`)을 정규식으로 */
function webTestIds(): { fixed: Set<string>; patterns: RegExp[] } {
  const fixed = new Set<string>()
  const patterns: RegExp[] = []
  for (const f of walk(WEB_SRC, /\.(vue|ts)$/)) {
    const src = readFileSync(f, 'utf-8')
    for (const m of src.matchAll(/(?:data-testid|\btestid|retry-testid)="([^"`{}$]+)"/g)) fixed.add(m[1])
    for (const m of src.matchAll(/:(?:data-testid|testid)="`([^`]+)`"/g)) {
      const esc = m[1].split(/\$\{[^}]+\}/).map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('.+')
      patterns.push(new RegExp(`^${esc}$`))
    }
  }
  return { fixed, patterns }
}

export default async function globalSetup(): Promise<void> {
  // 1) 문서 파싱·형식 검사
  if (!existsSync(SCENARIO_DOC)) throw new Error(`시나리오 정본이 없습니다: ${SCENARIO_DOC}`)
  if (!existsSync(SEED_DIR)) throw new Error(`시드 폴더가 없습니다: ${SEED_DIR}`)
  const list = loadScenarios()
  const errs = lintScenarios(list)
  if (errs.length) throw new Error(`시나리오 정본 형식 오류:\n- ${errs.join('\n- ')}`)

  // 2) 단계 합계
  const total = list.reduce((a, s) => a + s.steps.length, 0)
  const declared = declaredStepTotal()
  if (declared !== null && declared !== total) {
    throw new Error(`시나리오 정본 §0 의 E2E 단계 합계(${declared}) ≠ §3 단계 수 합계(${total})`)
  }

  // 3) 스펙 구현 범위
  const specSrc = walk(join(E2E_ROOT, 'specs'), /\.spec\.ts$/).map((f) => readFileSync(f, 'utf-8')).join('\n')
  const unimplemented = list.filter((s) => !specSrc.includes(`'${s.id}'`)).map((s) => s.id)
  if (unimplemented.length) throw new Error(`specs/ 에 구현되지 않은 E2E 시나리오: ${unimplemented.join(', ')}`)

  // 4) testid 대조
  const spec = JSON.parse(readFileSync(SCREEN_SPEC, 'utf-8')) as { screens: { components: { testid: string; scope?: string }[] }[] }
  const specIds = new Set<string>()
  for (const s of spec.screens) for (const c of s.components) { specIds.add(c.testid); if (c.scope) specIds.add(c.scope) }
  const web = webTestIds()
  const inWeb = (id: string) => web.fixed.has(id) || web.patterns.some((r) => r.test(id))
  const docIds = new Set<string>()
  for (const s of list) for (const st of s.steps) for (const t of st.testids) if (!t.startsWith('role=')) docIds.add(t)
  const testidCheck = {
    doc_not_in_screen_spec: [...docIds].filter((t) => !specIds.has(t)).sort(),
    doc_not_in_web_code: [...docIds].filter((t) => !inWeb(t)).sort(),
    screen_spec_not_in_web_code: [...specIds].filter((t) => !inWeb(t)).sort(),
  }
  for (const [k, v] of Object.entries(testidCheck)) if (v.length) console.warn(`[e2e] testid 불일치 ${k}: ${v.join(', ')}`)

  // 5) 결과 폴더
  mkdirSync(RUN_DIR, { recursive: true })
  const stale = readdirSync(RUN_DIR).filter((n) => n.endsWith('.png'))
  if (stale.length && process.env.E2E_ALLOW_EXISTING !== '1') {
    throw new Error(`결과 폴더에 이미 캡처 ${stale.length}개가 있습니다: ${RUN_DIR}\n새 RUN_TS 로 실행하세요(같은 분에 다시 돌렸다면 1분 뒤 재실행).`)
  }

  // 6) 대상 주소 응답 확인
  try {
    const ctl = AbortSignal.timeout(15_000)
    const r = await fetch(BASE_URL, { signal: ctl, redirect: 'follow' })
    if (r.status >= 500) throw new Error(`HTTP ${r.status}`)
  } catch (e) {
    throw new Error(`대상 주소가 응답하지 않습니다: ${BASE_URL} (${(e as Error).message}). E2E_BASE_URL 을 확인하세요.`)
  }

  // 7) 기대 캡처 목록
  writeFileSync(EXPECTED_FILE, JSON.stringify({
    run_ts: RUN_TS, base_url: BASE_URL, out_root: OUT_ROOT, scenario_doc: SCENARIO_DOC, fault_mode: FAULT_MODE,
    scenario_count: list.length, step_total: total, declared_step_total: declared,
    scenarios: list.map((s) => ({ id: s.id, title: s.title, steps: s.steps.map((st) => st.capture) })),
    testid_check: testidCheck,
  }, null, 2) + '\n', 'utf-8')
  console.log(`[e2e] RUN_TS=${RUN_TS} 대상=${BASE_URL} 시나리오 ${list.length}건·단계 ${total}개 → ${RUN_DIR}`)
}
