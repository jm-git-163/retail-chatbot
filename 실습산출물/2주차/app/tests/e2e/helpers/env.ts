// 실행 환경 값(W1-P8-01). 설정(playwright.config.ts)·전역 준비·스펙이 모두 이 모듈 하나에서 읽는다.
//
// 환경 변수
//   E2E_BASE_URL     대상 주소(기본 http://localhost:8080 — Traefik Ingress)
//   E2E_RUN_TS       실행 시각 yyMMddHHmm(10자리, CLAUDE.md R-5). 없으면 설정을 처음 읽을 때 KST 현재 시각으로 한 번 정한다.
//   E2E_OUT_ROOT     결과 루트(기본 <1주차>/P8_검증/e2e). 리허설은 스크래치 폴더로 바꾼다.
//   E2E_SCENARIO_DOC 시나리오 정본(기본 <1주차>/P5_테스트/W1-P5-01_테스트시나리오.md)
//   E2E_SEED_DIR     시드 폴더(기본 <1주차>/app/data/seed)
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
/** app/tests/e2e */
export const E2E_ROOT = resolve(here, '..')
/** 실습산출물/1주차 */
export const WEEK_DIR = resolve(E2E_ROOT, '../../..')

export const DEFAULT_BASE_URL = 'http://localhost:8080'
export const BASE_URL = (process.env.E2E_BASE_URL ?? '').trim() || DEFAULT_BASE_URL

export const RUN_TS_RE = /^\d{10}$/

/** KST 현재 시각 → yyMMddHHmm */
export function kstRunTs(now = new Date()): string {
  const k = new Date(now.getTime() + 9 * 3600_000).toISOString()
  return k.slice(2, 4) + k.slice(5, 7) + k.slice(8, 10) + k.slice(11, 13) + k.slice(14, 16)
}

/** yyMMddHHmm 10자리 + 달력상 가능한 값인지 검사. 틀리면 예외(시작 시 오류). */
export function validateRunTs(v: string): string {
  if (!RUN_TS_RE.test(v)) throw new Error(`E2E_RUN_TS 는 yyMMddHHmm 10자리 숫자여야 합니다(받은 값: ${JSON.stringify(v)})`)
  const mo = Number(v.slice(2, 4)), d = Number(v.slice(4, 6)), h = Number(v.slice(6, 8)), mi = Number(v.slice(8, 10))
  if (mo < 1 || mo > 12 || d < 1 || d > 31 || h > 23 || mi > 59) {
    throw new Error(`E2E_RUN_TS 의 월·일·시·분이 범위를 벗어났습니다(받은 값: ${v})`)
  }
  return v
}

/**
 * RUN_TS 는 실행마다 한 번만 정한다. 설정 파일은 러너와 워커가 각각 읽으므로, 값이 없으면 처음 읽을 때
 * process.env 에 써 두어 워커가 같은 값을 물려받게 한다(워커는 러너의 환경 변수를 상속).
 */
export function resolveRunTs(): string {
  const raw = process.env.E2E_RUN_TS
  if (raw === undefined || raw.trim() === '') process.env.E2E_RUN_TS = kstRunTs()
  return validateRunTs((process.env.E2E_RUN_TS ?? '').trim())
}

export const RUN_TS = resolveRunTs()
export const OUT_ROOT = resolve((process.env.E2E_OUT_ROOT ?? '').trim() || join(WEEK_DIR, 'P8_검증', 'e2e'))
/** 캡처가 쌓이는 폴더 = <OUT_ROOT>/<RUN_TS> */
export const RUN_DIR = join(OUT_ROOT, RUN_TS)
/** Playwright outputDir(trace·실패 스크린샷). 실행마다 비워지므로 캡처 폴더와 분리한다. */
export const PW_OUTPUT_DIR = join(RUN_DIR, 'test-output')
export const REPORT_DIR = join(RUN_DIR, 'report')
export const JUNIT_FILE = join(RUN_DIR, 'junit.xml')
/** 전역 준비가 문서에서 뽑은 E2E 단계 목록(요약 스크립트가 대조에 쓴다) */
export const EXPECTED_FILE = join(RUN_DIR, 'expected_captures.json')

export const SCENARIO_DOC = resolve((process.env.E2E_SCENARIO_DOC ?? '').trim() || join(WEEK_DIR, 'P5_테스트', 'W1-P5-01_테스트시나리오.md'))
export const SEED_DIR = resolve((process.env.E2E_SEED_DIR ?? '').trim() || join(WEEK_DIR, 'app', 'data', 'seed'))

/**
 * TS-CM-27 장애 주입 방식
 *   kubectl(기본) — ai-gateway 를 0 → 1 레플리카로(E2E_FAULT_DOWN_CMD / E2E_FAULT_UP_CMD 로 바꿀 수 있음)
 *   mock-marker  — 목업 리허설 전용. 질문 끝에 '#error' 를 붙여 목업이 error 이벤트를 내게 한다(복구 단계는 목업 한계로 실패)
 *   none         — 주입하지 않는다(오류가 나지 않으므로 단계 02 가 실패한다)
 */
export const FAULT_MODE = ((process.env.E2E_FAULT_MODE ?? '').trim() || 'kubectl') as 'kubectl' | 'mock-marker' | 'none'
if (!['kubectl', 'mock-marker', 'none'].includes(FAULT_MODE)) {
  throw new Error(`E2E_FAULT_MODE 는 kubectl·mock-marker·none 중 하나여야 합니다(받은 값: ${FAULT_MODE})`)
}
// 배포 이름 근거: app/platform/k8s/base/litellm.yaml (Deployment ai-gateway, namespace ai, replicas 1)
export const FAULT_DOWN_CMD = (process.env.E2E_FAULT_DOWN_CMD ?? '').trim() || 'kubectl scale deploy/ai-gateway -n ai --replicas=0'
export const FAULT_UP_CMD = (process.env.E2E_FAULT_UP_CMD ?? '').trim()
  || 'kubectl scale deploy/ai-gateway -n ai --replicas=1 && kubectl rollout status deploy/ai-gateway -n ai --timeout=180s'

/**
 * 목업 화면 허용 여부. 기본(0)은 실배포 판정이라 '목업 모드' 배지가 보이면 실패한다.
 * 목업 리허설에서만 E2E_ALLOW_MOCK=1 로 둔다(그 결과는 PASS 근거가 아니다).
 */
export const ALLOW_MOCK = (process.env.E2E_ALLOW_MOCK ?? '').trim() === '1'

/** 종단 마감(W1-P3-01 §4.2 ①). 완료 대기 상한. */
export const DONE_TIMEOUT_MS = 90_000
/**
 * 채팅 턴 수에 맞춘 테스트 타임아웃. 기본 60초(W1-P8-01)를 하한으로 두고, 턴마다 종단 마감 90초 + 여유 5초를 준다.
 * S4 는 시나리오 P-6·G-7 에 따라 95초 이상이어야 한다.
 */
export function budgetMs(turns: number, extraMs = 15_000): number {
  return Math.max(60_000, turns * (DONE_TIMEOUT_MS + 5_000) + extraMs)
}
