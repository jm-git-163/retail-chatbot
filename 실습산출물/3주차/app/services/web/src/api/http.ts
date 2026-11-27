// 실연동 클라이언트(W1-P4-05) — 같은 출처 /api(운영: Ingress → api-gateway, 개발: Vite proxy → api-gateway).
// 계약: P3_설계/api/chat.yaml · catalog.yaml
import type {
  Category, ChatRequest, Channel, Conversation, FeedbackItem, FeedbackStat, Length, Message, Page, Problem,
  Product, Promotion, StreamEvent, UserType,
} from './types'
import { SseParseError, SseParser } from './sse'

export interface StreamOpenInfo { requestId: string; status: number }

export interface ChatApi {
  /** done 또는 error 이벤트가 오면 끝난다. HTTP·네트워크 실패는 ApiError 로 던진다. 중단은 AbortError. */
  streamChat(
    req: ChatRequest, onEvent: (ev: StreamEvent) => void, signal?: AbortSignal, onOpen?: (info: StreamOpenInfo) => void,
  ): Promise<void>
  listPromotions(): Promise<Promotion[]>
  listProducts(): Promise<Product[]>
  listCategories(): Promise<Category[]>
  listConversations(): Promise<Conversation[]>
  listMessages(conversationId: string): Promise<Message[]>
  sendFeedback(messageId: string, rating: 'up' | 'down'): Promise<void>
  listFeedback(): Promise<FeedbackItem[]>
  feedbackStats(): Promise<FeedbackStat[]>
}

/** 스트림 시작 전·도중의 실패. code 는 TurnError.code 로 그대로 화면에 간다. */
export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly retryable: boolean,
    readonly requestId?: string,
    readonly status?: number,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

export const isAbortError = (e: unknown): boolean => (e as { name?: string } | null)?.name === 'AbortError'

const MESSAGE_MAX = 2000   // chat.yaml ChatRequest.message maxLength
const TONE_MAX = 50        // chat.yaml ChatRequest.tone maxLength

export interface ChatInput {
  conversationId: string | null
  message: string
  userType: UserType
  channel?: Channel
  tone?: string
  length?: Length
}

/**
 * 화면 입력 → ChatRequest(chat.yaml). 계약 밖 필드는 만들지 않는다.
 * - channel·tone·length 는 S4 전용이라 marketer 일 때만 보낸다. 웹 배너는 30자 규격이 우선이라 length 를 보내지 않는다.
 * - 계약 길이 제한(message 1~2000, tone ≤50)을 어기면 보내기 전에 막는다(서버 400 대신 바로 알림).
 */
export function buildChatRequest(input: ChatInput): ChatRequest {
  const message = input.message.trim()
  if (!message) throw new ApiError('BAD_REQUEST', '질문을 입력해 주세요.', false)
  if (message.length > MESSAGE_MAX) throw new ApiError('BAD_REQUEST', `질문은 ${MESSAGE_MAX}자 이하로 입력해 주세요.`, false)
  const req: ChatRequest = { conversation_id: input.conversationId, message, user_type: input.userType }
  if (input.userType === 'marketer' && input.channel) {
    req.channel = input.channel
    if (input.tone) {
      if (input.tone.length > TONE_MAX) throw new ApiError('BAD_REQUEST', `톤은 ${TONE_MAX}자 이하여야 해요.`, false)
      req.tone = input.tone
    }
    if (input.length && input.channel !== 'web_banner') req.length = input.length
  }
  return req
}

/** 요청 ID(NFR-05). 보내 두면 게이트웨이가 그대로 쓰고, 응답 전에 끊겨도 화면에 같은 ID 를 보여 줄 수 있다. */
export function newRequestId(): string {
  const c = globalThis.crypto as Crypto | undefined
  // randomUUID 는 보안 컨텍스트(https·localhost)에서만 있다 — 그 밖에선 getRandomValues 로 v4 형식을 만든다
  if (c?.randomUUID) return c.randomUUID()
  const b = new Uint8Array(16)
  if (c?.getRandomValues) c.getRandomValues(b)
  else for (let i = 0; i < 16; i++) b[i] = Math.floor(Math.random() * 256)
  b[6] = (b[6] & 0x0f) | 0x40
  b[8] = (b[8] & 0x3f) | 0x80
  const h = [...b].map((x) => x.toString(16).padStart(2, '0')).join('')
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`
}

/** 5xx·408·429 는 다시 시도하면 될 수 있다. 400·404 는 같은 요청으로는 다시 안 된다. */
const retryableStatus = (s: number) => s >= 500 || s === 408 || s === 429

async function problemOf(res: Response): Promise<Partial<Problem>> {
  try {
    const body = (await res.json()) as Partial<Problem>
    return body && typeof body === 'object' ? body : {}
  } catch {
    return {}
  }
}

async function httpError(res: Response, sentId: string, what: string): Promise<ApiError> {
  const p = await problemOf(res)
  const rid = res.headers.get('X-Request-Id') ?? p.request_id ?? sentId
  return new ApiError(p.code || 'HTTP', p.message || `${what} 실패(HTTP ${res.status})`, retryableStatus(res.status), rid, res.status)
}

export interface HttpApiOptions {
  fetch?: typeof fetch
  /** 기본 '' = 같은 출처. 실연동 캡처 등에서 다른 출처를 쓸 때만 바꾼다(그때는 게이트웨이 CORS 허용 필요). */
  baseUrl?: string
  /**
   * 바이트가 하나도 안 오는 시간 상한(ms). 서버는 15초마다 `: ping` 을 보내므로(chat.yaml)
   * 이보다 오래 조용하면 연결이 끊긴 것으로 본다(TCP 가 끊김을 알리지 않는 경우 대비).
   */
  idleMs?: number
  requestId?: () => string
}

export function createHttpApi(opts: HttpApiOptions = {}): ChatApi {
  const doFetch = opts.fetch ?? ((input: RequestInfo | URL, init?: RequestInit) => globalThis.fetch(input, init))
  const base = opts.baseUrl ?? ''
  const idleMs = opts.idleMs ?? 45_000
  const rid = opts.requestId ?? newRequestId

  async function getJson<T>(path: string, what: string): Promise<T> {
    const id = rid()
    let res: Response
    try {
      res = await doFetch(base + path, { headers: { Accept: 'application/json', 'X-Request-Id': id } })
    } catch (e) {
      throw new ApiError('NETWORK', `${what}: 서버에 연결하지 못했어요(${(e as Error).message})`, true, id)
    }
    if (!res.ok) throw await httpError(res, id, what)
    return (await res.json()) as T
  }

  /** *Page 응답을 total 까지 모은다. 무한 반복을 막기 위해 maxPages 에서 멈춘다. */
  async function allPages<T>(path: string, what: string, maxPages = 10): Promise<T[]> {
    const items: T[] = []
    const sep = path.includes('?') ? '&' : '?'
    for (let page = 0; page < maxPages; page++) {
      const r = await getJson<Page<T>>(`${path}${sep}page=${page}&size=100`, what)
      items.push(...(r.items ?? []))
      if (!r.items?.length || items.length >= (r.total ?? items.length)) break
    }
    return items
  }

  return {
    async streamChat(req, onEvent, signal, onOpen) {
      const sentId = rid()
      if (signal?.aborted) throw new DOMException('aborted', 'AbortError')
      // 사용자 중단(signal)과 무응답 감시(idle)를 한 컨트롤러로 묶는다
      const inner = new AbortController()
      let idleFired = false
      let timer: ReturnType<typeof setTimeout> | undefined
      const arm = () => {
        clearTimeout(timer)
        timer = setTimeout(() => { idleFired = true; inner.abort() }, idleMs)
      }
      const onUserAbort = () => inner.abort()
      signal?.addEventListener('abort', onUserAbort, { once: true })
      const failure = (e: unknown, requestId: string): unknown => {
        if (signal?.aborted) return new DOMException('aborted', 'AbortError')
        if (idleFired) return new ApiError('IDLE_TIMEOUT', `${Math.round(idleMs / 1000)}초 동안 응답이 없어 연결을 끊었어요.`, true, requestId)
        if (e instanceof ApiError) return e
        if (e instanceof SseParseError) return new ApiError('PROTOCOL', '서버 응답 형식이 올바르지 않아요.', true, requestId)
        return new ApiError('NETWORK', `연결이 끊겼어요(${(e as Error)?.message ?? e}).`, true, requestId)
      }

      let requestId = sentId
      try {
        arm()
        let res: Response
        try {
          res = await doFetch(base + '/api/chat/stream', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream', 'X-Request-Id': sentId },
            body: JSON.stringify(req),
            signal: inner.signal,
            cache: 'no-store',
          })
        } catch (e) {
          throw failure(e, requestId)
        }
        requestId = res.headers.get('X-Request-Id') ?? sentId
        if (!res.ok) throw await httpError(res, sentId, '답변 요청')
        const ctype = res.headers.get('Content-Type') ?? ''
        if (!res.body || !ctype.includes('text/event-stream')) {
          // 예: Ingress 오설정으로 nginx 의 index.html 이 200 으로 옴
          throw new ApiError('PROTOCOL', `스트림이 아닌 응답이에요(Content-Type: ${ctype || '없음'}).`, true, requestId, res.status)
        }
        onOpen?.({ requestId, status: res.status })

        const reader = res.body.getReader()
        // 목 fetch 나 일부 런타임은 fetch 중단을 body 로 전하지 않으므로 직접 reader 를 취소한다
        const cancel = () => { void reader.cancel().catch(() => {}) }
        inner.signal.addEventListener('abort', cancel, { once: true })
        const decoder = new TextDecoder()
        const parser = new SseParser()
        let ended = false
        const emit = (evs: StreamEvent[]) => {
          for (const ev of evs) {
            if (ended) return
            onEvent(ev)
            if (ev.type === 'done' || ev.type === 'error') ended = true
          }
        }
        try {
          while (!ended) {
            const { value, done } = await reader.read()
            if (inner.signal.aborted) throw new DOMException('aborted', 'AbortError')
            if (done) {
              emit(parser.push(decoder.decode()))
              emit(parser.flush())
              break
            }
            arm()
            emit(parser.push(decoder.decode(value, { stream: true })))
          }
        } catch (e) {
          throw failure(e, requestId)
        } finally {
          inner.signal.removeEventListener('abort', cancel)
          if (ended) cancel()   // done/error 뒤 남은 바이트는 읽지 않는다(chat.yaml ⑤ 정확히 1회로 끝남)
        }
        if (!ended) throw new ApiError('INCOMPLETE', '답변이 끝나기 전에 연결이 닫혔어요.', true, requestId)
      } finally {
        clearTimeout(timer)
        signal?.removeEventListener('abort', onUserAbort)
      }
    },
    listPromotions: () => allPages<Promotion>('/api/catalog/promotions', '프로모션 조회'),
    listProducts: () => allPages<Product>('/api/catalog/products', '상품 조회'),
    listCategories: () => getJson<Category[]>('/api/catalog/categories', '카테고리 조회'),
    // 이력·피드백은 최근 100건(첫 페이지)만 본다 — SCR-04 는 관리 화면이고 1주차는 소량 데이터
    listConversations: () => getJson<Page<Conversation>>('/api/chat/conversations?page=0&size=100', '대화 목록 조회').then((r) => r.items ?? []),
    listMessages: (id) => getJson<Message[]>(`/api/chat/conversations/${encodeURIComponent(id)}/messages`, '메시지 조회'),
    async sendFeedback(messageId, rating) {
      const id = rid()
      let res: Response
      try {
        res = await doFetch(base + '/api/chat/feedback', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-Request-Id': id },
          body: JSON.stringify({ message_id: messageId, rating }),
        })
      } catch (e) {
        throw new ApiError('NETWORK', `피드백 저장: 서버에 연결하지 못했어요(${(e as Error).message})`, true, id)
      }
      if (!res.ok) throw await httpError(res, id, '피드백 저장')   // 201 본문(Feedback)은 화면에서 쓰지 않는다
    },
    listFeedback: () => getJson<Page<FeedbackItem>>('/api/chat/feedback?page=0&size=100', '피드백 조회').then((r) => r.items ?? []),
    feedbackStats: () => getJson<FeedbackStat[]>('/api/chat/feedback/stats', '피드백 통계 조회'),
  }
}
