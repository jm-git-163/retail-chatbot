// P3_설계/api/chat.yaml · catalog.yaml 스키마와 같은 이름(W1-P3-01 계약)

export type UserType = 'customer' | 'marketer'
export type Intent = 'S1' | 'S2' | 'S3' | 'S4' | 'out_of_scope'
export type Channel = 'instagram' | 'web_banner'
export type Length = 'short' | 'medium' | 'long'

export interface ChatRequest {
  conversation_id: string | null
  message: string
  user_type: UserType
  channel?: Channel
  tone?: string
  length?: Length
}

export interface ProductCard {
  name: string
  price: number
  material?: string
  image_url?: string
}

export interface Citation {
  id: string
  kind: 'product' | 'promotion' | 'policy' | 'faq' | 'brand_guide' | 'graph'
  title: string
  source?: string
  snippet?: string
  card?: ProductCard
  path?: string[]
}

export interface Variant {
  variant: number
  status: 'ok' | 'regenerated' | 'excluded'
  reason?: string
}

export interface Usage {
  model?: string
  prompt_tokens?: number
  completion_tokens?: number
}

export type AgentNode =
  | 'router' | 'product_agent' | 'promo_agent' | 'faq_agent' | 'copywriter_agent' | 'critic' | 'responder'

export interface AgentEvent { type: 'agent'; node: AgentNode; status: 'start' | 'end' | 'retry'; intent?: Intent }
export interface TokenEvent { type: 'token'; seq: number; text: string; variant?: number }
export interface ResetEvent { type: 'reset'; reason: string; variant?: number }
export interface CitationEvent extends Citation { type: 'citation' }
export interface DoneEvent {
  type: 'done'
  intent: Intent
  citations: string[]
  needs_check: boolean
  warnings?: string[]
  variants?: Variant[]
  usage?: Usage
  request_id: string
  conversation_id?: string
  message_id?: string
}
export interface ErrorEvent {
  type: 'error'
  code: 'BAD_REQUEST' | 'LLM_UNAVAILABLE' | 'LLM_STREAM_INTERRUPTED' | 'UPSTREAM_TIMEOUT' | 'INTERNAL'
  message: string
  retryable: boolean
  request_id: string
}
export type StreamEvent = AgentEvent | TokenEvent | ResetEvent | CitationEvent | DoneEvent | ErrorEvent

export interface Conversation {
  id: string
  title?: string
  user_type?: UserType   // chat.yaml Conversation 에서 선택 필드
  created_at: string
  updated_at?: string
}

export interface Message {
  id: string
  role: 'user' | 'assistant'
  content: string
  intent?: Intent
  citations?: Citation[]
  rating?: 'up' | 'down' | null
  created_at: string
}

export interface FeedbackItem {
  id: string
  message_id: string
  rating: 'up' | 'down'
  created_at: string
  conversation_id?: string
  intent?: Intent
  message_excerpt?: string
}

export interface FeedbackStat { intent: Intent; up: number; down: number; up_ratio: number }

export interface Promotion {
  id: string
  name: string
  discount_type: 'percent' | 'amount'
  discount_value: number
  starts_on: string
  ends_on: string
  channel: 'online' | 'store' | 'all'
  stackable: boolean
  conditions?: string
  product_ids?: string[]   // catalog.yaml 에서 선택 필드 — 쓰는 곳은 ?? [] 로 처리
  category_ids?: string[]
  active?: boolean
}

export interface Product {
  id: string
  name: string
  description?: string
  price: number
  category_id: string
  brand_id?: string
  material?: string
  colors?: string[]
  tags?: string[]
  image_url?: string
}

export interface Category { id: string; name: string; parent_id?: string | null }

/** catalog.yaml·chat.yaml 의 *Page 공통 모양 */
export interface Page<T> { items: T[]; page: number; size: number; total: number }

/** 스트림 시작 전 오류 본문(chat.yaml·catalog.yaml Problem) */
export interface Problem { code: string; message: string; request_id?: string }

/** POST /api/chat/feedback 201 응답(chat.yaml Feedback) */
export interface Feedback { id: string; message_id: string; rating: 'up' | 'down'; created_at: string }

/**
 * 화면이 다루는 오류. 서버 error 이벤트 코드에 클라이언트 쪽 원인을 더했다(계약 밖 코드는 웹 내부 전용).
 * - HTTP: 스트림 시작 전 비정상 상태 코드(Problem.code 가 있으면 그 값을 code 로 씀)
 * - NETWORK: fetch 실패·읽는 중 연결 끊김 · IDLE_TIMEOUT: 하트비트(15초)도 없이 너무 오래 조용함
 * - INCOMPLETE: done/error 없이 스트림이 끝남 · PROTOCOL: data 가 JSON 이 아님 · ABORTED: 사용자가 중단
 */
export type ClientErrorCode = 'HTTP' | 'NETWORK' | 'IDLE_TIMEOUT' | 'INCOMPLETE' | 'PROTOCOL' | 'ABORTED'
export interface TurnError {
  code: ErrorEvent['code'] | ClientErrorCode | string
  message: string
  retryable: boolean
  request_id?: string
  status?: number
}
