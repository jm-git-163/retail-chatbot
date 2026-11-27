// 화면 조작·판정 공통 함수. 요소는 screen_spec(P3_설계/screens/screen_spec.json)의 testid·scope 로 고른다.
// screen_spec 에 testid 가 없는 하위 요소(개별 카드·칩·버튼)는 웹 코드 전용 testid 를 쓰지 않고
// 등재된 testid 범위 안에서 역할(getByRole)·data 속성으로 찾는다(시나리오 §6 G-2, 검사 T9 와 같은 원칙).
import { expect, type Locator, type Page } from '@playwright/test'
import { ALLOW_MOCK, DONE_TIMEOUT_MS } from './env'

export const ROUTE_LINK = {
  '/chat': '고객 채팅',
  '/promotions': '프로모션',
  '/studio': '홍보 문구 스튜디오',
  '/history': '대화 이력·피드백',
} as const
export type Route = keyof typeof ROUTE_LINK

/** 첫 진입은 주소로 연다(새 브라우저 컨텍스트 = 새 대화). */
export async function openFresh(page: Page, route: Route): Promise<void> {
  await page.goto(route)
  await expect(page).toHaveURL(new RegExp(`${route}$`))
  await expect(page.getByTestId('mode-toggle')).toBeVisible()
  // 실배포 판정에서 목업 빌드를 찍고 PASS 로 적지 않게 한다(배지는 App.vue 의 '목업 모드' 문구)
  if (!ALLOW_MOCK) await expect(page.getByText('목업 모드', { exact: true }), '실배포 대상인데 목업 빌드가 떠 있음').toHaveCount(0)
}

/**
 * 같은 테스트 안의 화면 이동은 상단 내비게이션(SPA 라우팅)으로 한다.
 * 모드(고객/마케터)는 메모리 상태(Pinia)라 주소를 다시 열면(page.goto) 고객 모드로 돌아가기 때문이다.
 * 내비게이션 링크 testid(nav-SCR-0n)는 screen_spec 미등재 → 링크 역할 + 화면 이름으로 찾는다.
 */
export async function navigate(page: Page, route: Route): Promise<void> {
  await page.getByRole('link', { name: ROUTE_LINK[route], exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`${route}$`))
}

/** mode-toggle 의 상태: aria-pressed=true → 마케터 */
export async function expectMode(page: Page, mode: 'customer' | 'marketer'): Promise<void> {
  const t = page.getByTestId('mode-toggle')
  await expect(t).toHaveAttribute('aria-pressed', mode === 'marketer' ? 'true' : 'false')
  await expect(t).toHaveText(mode === 'marketer' ? '마케터 모드' : '고객 모드')
}

/** mode-toggle 로 마케터 전환(대화가 있으면 뜨는 확인 창은 수락) */
export async function switchToMarketer(page: Page): Promise<void> {
  page.once('dialog', (d) => void d.accept())
  await page.getByTestId('mode-toggle').click()
  await expectMode(page, 'marketer')
}

export interface SentTurn { user: Locator; bot: Locator; index: number }

/**
 * chat-input 에 입력 → chat-send 클릭. 보낸 턴의 사용자·답변 범위(scope turn-N, screen_spec 등재)를 돌려준다.
 * 진행 칩(agent-chip)이 처음 노드 표시로 바뀐 시각을 기록하는 관찰자를 클릭 전에 건다.
 */
export async function sendChat(page: Page, text: string): Promise<SentTurn> {
  const before = await page.getByTestId('msg-user').count()
  const index = before * 2 + 1
  await page.getByTestId('chat-input').fill(text)
  await expect(page.getByTestId('chat-send')).toBeEnabled()
  await page.evaluate(() => {
    const w = window as unknown as { __chip?: { t0: number; first: number | null; obs?: MutationObserver } }
    w.__chip?.obs?.disconnect()
    const rec = { t0: performance.now(), first: null as number | null, obs: undefined as MutationObserver | undefined }
    const check = () => {
      const el = document.querySelector('[data-testid="agent-chip"]')
      const live = !!el && (!!el.getAttribute('data-node') || (el.textContent ?? '').trim() !== '대기 중')
      if (live && rec.first === null) rec.first = performance.now()
    }
    rec.obs = new MutationObserver(check)
    rec.obs.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true })
    w.__chip = rec
  })
  await page.getByTestId('chat-send').click()
  return { user: page.getByTestId(`turn-${index}`), bot: page.getByTestId(`turn-${index + 1}`), index }
}

/** 클릭 후 agent-chip 이 노드 표시로 바뀌기까지 걸린 ms(아직 안 바뀌었으면 null) */
export async function agentChipLatencyMs(page: Page): Promise<number | null> {
  return page.evaluate(() => {
    const r = (window as unknown as { __chip?: { t0: number; first: number | null } }).__chip
    return r && r.first !== null ? Math.round(r.first - r.t0) : null
  })
}

/**
 * 스트림 완료 대기(시나리오 P-6). 웹 코드 기준 판정:
 *  - done 수신 → 그 답변 턴에 `feedback` 이 나타남(ChatView: !streaming && !error && messageId)
 *  - error 수신 → 그 턴에 role=alert(ErrorBox)
 *  - 스트림이 끝나면 busy=false → chat-input 이 다시 입력 가능
 * 둘 중 하나가 보일 때까지 기다린 뒤, allowError 가 아니면 오류 0 · feedback 보임을 단언한다.
 */
export async function waitDone(page: Page, bot: Locator, opts: { allowError?: boolean } = {}): Promise<'done' | 'error'> {
  const fb = bot.getByTestId('feedback')
  const alert = bot.getByRole('alert')
  await expect(fb.or(alert).first(), '스트림 종료(done 또는 error) 대기').toBeVisible({ timeout: DONE_TIMEOUT_MS })
  await expect(page.getByTestId('chat-input'), '스트림이 끝나면 입력창이 다시 활성').toBeEnabled()
  const errored = (await alert.count()) > 0
  if (!opts.allowError) {
    await expect(alert, `답변이 오류로 끝남: ${errored ? await alert.first().innerText() : ''}`).toHaveCount(0)
    await expect(fb).toBeVisible()
  }
  return errored ? 'error' : 'done'
}

/**
 * chat-send 재활성 확인. 웹 코드는 `disabled = busy || !input.trim()` 이라 입력창이 비면 done 뒤에도 비활성이다.
 * 그래서 탐침 문자 1개를 넣어 활성인지 본 뒤 지운다(보내지는 않는다).
 */
export async function expectSendReenabled(page: Page): Promise<void> {
  const input = page.getByTestId('chat-input')
  await input.fill('확인')
  await expect(page.getByTestId('chat-send'), 'done 뒤 chat-send 재활성(입력이 있을 때)').toBeEnabled()
  await input.fill('')
}

export async function textOf(l: Locator): Promise<string> {
  return ((await l.innerText()) ?? '').replace(/▍/g, '').trim()
}

/** 출처 칩 목록(citation-list 범위 안의 칩 요소 — 칩 testid 는 screen_spec 미등재라 data 속성으로 찾는다) */
export function chipsIn(scope: Locator, listTestId = 'citation-list'): Locator {
  return scope.getByTestId(listTestId).locator('[data-citation-id]')
}
export interface ChipInfo { id: string; kind: string; text: string; title: string }
export async function chipInfos(chips: Locator): Promise<ChipInfo[]> {
  return chips.evaluateAll((els) => els.map((e) => ({
    id: e.getAttribute('data-citation-id') ?? '',
    kind: e.getAttribute('data-kind') ?? '',
    text: (e.textContent ?? '').replace(/\s+/g, ' ').trim(),
    title: e.getAttribute('title') ?? '',
  })))
}

/** 추천 카드(product-cards 범위 안 — 개별 카드 testid 미등재, data-product-id 속성으로 찾는다) */
export function cardsIn(scope: Locator): Locator {
  return scope.getByTestId('product-cards').locator('[data-product-id]')
}

// ---- 텍스트 판정 도우미
/** 문장 분리: 마침표·물음표·느낌표 뒤 공백 또는 줄바꿈 */
export function sentences(text: string): string[] {
  return text.split(/(?<=[.!?。])\s+|\n+/).map((s) => s.trim()).filter(Boolean)
}
/** 숫자 토큰(천 단위 쉼표 포함) → 정규화 문자열 */
export function numbers(text: string): string[] {
  return [...text.matchAll(/\d{1,3}(?:,\d{3})+|\d+/g)].map((m) => m[0].replace(/,/g, ''))
}
/** 금액(원) 목록 */
export function wonAmounts(text: string): number[] {
  return [...text.matchAll(/(\d{1,3}(?:,\d{3})+|\d+)\s*원/g)].map((m) => Number(m[1].replace(/,/g, '')))
}
export const intOf = (s: string) => Number((s.match(/\d+/) ?? ['NaN'])[0])
/** JS 코드 포인트 단위 글자 수(시나리오 TS-S4-02: [...text].length) */
export const charLen = (s: string) => [...s].length
