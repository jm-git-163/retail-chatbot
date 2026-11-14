import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api } from '@/api/client'
import { ApiError, buildChatRequest, isAbortError } from '@/api/http'
import type { AgentNode, Channel, Citation, Intent, Length, StreamEvent, TurnError, Variant } from '@/api/types'
import { useAppStore } from './app'

export interface ChatTurn {
  id: string
  role: 'user' | 'assistant'
  text: string
  intent?: Intent
  citations: Citation[]
  variants: Record<number, string>
  variantStatus: Variant[]
  warnings: string[]
  needsCheck: boolean
  messageId?: string
  rating?: 'up' | 'down' | null
  error?: TurnError
  /** X-Request-Id(응답 헤더 값, 없으면 보낸 값) — 오류 화면에 보여 준다 */
  requestId?: string
  /** reset 받은 횟수와 마지막 이유(답변을 다시 쓴 사실을 알린다) */
  resets: number
  resetReason?: string
  feedbackError?: string
  streaming: boolean
  request?: { message: string; channel?: Channel; tone?: string; length?: Length }
}

export const AGENT_LABEL: Record<AgentNode, string> = {
  router: '질문 분류 중', product_agent: '상품 찾는 중', promo_agent: '할인 확인 중', faq_agent: '정책 확인 중',
  copywriter_agent: '문구 작성 중', critic: '근거 검증 중', responder: '답변 정리 중',
}

let localSeq = 0

export function newTurn(role: 'user' | 'assistant', text = ''): ChatTurn {
  return { id: `t${++localSeq}`, role, text, citations: [], variants: {}, variantStatus: [], warnings: [], needsCheck: false, resets: 0, streaming: role === 'assistant' }
}

/** 계약에 없는 새 노드 이름이 와도 칩이 '대기 중'으로 보이지 않게 한다 */
export const agentLabel = (node: string): string => AGENT_LABEL[node as AgentNode] ?? `${node} 진행 중`

/** 예외(ApiError·네트워크·파서) → 화면 오류. 스트림 밖에서 난 실패를 error 이벤트와 같은 모양으로 만든다. */
export function toTurnError(e: unknown, requestId?: string): TurnError {
  if (e instanceof ApiError) return { code: e.code, message: e.message, retryable: e.retryable, request_id: e.requestId ?? requestId, status: e.status }
  if (isAbortError(e)) return { code: 'ABORTED', message: '답변 받기를 중단했어요.', retryable: true, request_id: requestId }
  return { code: 'NETWORK', message: String((e as Error)?.message ?? e), retryable: true, request_id: requestId }
}

/**
 * 스트림 이벤트를 화면 상태로 바꾸는 순수 함수(목업·실연동 공통, chat.yaml 순서 규칙).
 * - done/error 뒤의 이벤트는 무시한다(스트림은 둘 중 하나로 정확히 1회 끝난다).
 * - reset: variant 가 있으면 그 안만, 없으면 답변 전체(본문과 모든 안)를 지운다.
 */
export function applyEvent(turn: ChatTurn, ev: StreamEvent, setAgent: (label: string, node?: string) => void): void {
  if (!turn.streaming) return
  switch (ev.type) {
    case 'agent':
      setAgent(ev.status === 'retry' ? '근거 불일치 — 다시 작성 중' : agentLabel(ev.node), ev.node)
      if (ev.intent) turn.intent = ev.intent
      break
    case 'token':
      if (ev.variant) turn.variants[ev.variant] = (turn.variants[ev.variant] ?? '') + ev.text
      else turn.text += ev.text
      break
    case 'reset':
      if (ev.variant) turn.variants[ev.variant] = ''
      else { turn.text = ''; turn.variants = {} }
      turn.resets++
      turn.resetReason = ev.reason
      break
    case 'citation': {
      const { type: _t, ...c } = ev
      void _t
      if (!turn.citations.some((x) => x.id === c.id)) turn.citations.push(c)
      break
    }
    case 'done':
      turn.intent = ev.intent
      turn.needsCheck = ev.needs_check
      turn.variantStatus = ev.variants ?? []
      turn.warnings = ev.warnings ?? []
      turn.messageId = ev.message_id
      if (ev.request_id) turn.requestId = ev.request_id
      turn.streaming = false
      setAgent('')
      break
    case 'error':
      turn.error = { code: ev.code, message: ev.message, retryable: ev.retryable, request_id: ev.request_id || turn.requestId }
      if (ev.request_id) turn.requestId = ev.request_id
      turn.streaming = false
      setAgent('')
      break
  }
}

/** 스트림 밖에서 난 실패(HTTP·네트워크·중단·끝 없음)로 진행 중 답변을 끝낸다. 이미 끝난 답변은 건드리지 않는다. */
export function failTurn(turn: ChatTurn, err: TurnError, setAgent: (label: string) => void): void {
  if (!turn.streaming) return
  turn.error = err
  if (err.request_id) turn.requestId = err.request_id
  turn.streaming = false
  setAgent('')
}

/** 대화 상태 스토어 팩토리 — 채팅(SCR-01)과 스튜디오(SCR-03)는 서로 다른 인스턴스를 쓴다. */
function conversationStore(id: string) {
  return defineStore(id, () => {
    const app = useAppStore()
    const conversationId = ref<string | null>(null)
    const turns = ref<ChatTurn[]>([])
    const agentLabel = ref('')
    const agentNode = ref('')
    const busy = ref(false)
    let controller: AbortController | null = null
    const setAgent = (label: string, node?: string) => { agentLabel.value = label; agentNode.value = label ? node ?? '' : '' }

    async function send(message: string, opts: { channel?: Channel; tone?: string; length?: Length } = {}) {
      if (busy.value || !message.trim()) return
      busy.value = true
      turns.value.push(newTurn('user', message))
      const draft = newTurn('assistant')
      draft.request = { message, ...opts }
      turns.value.push(draft)
      const live = turns.value[turns.value.length - 1]
      const ctrl = new AbortController()
      controller = ctrl
      try {
        const req = buildChatRequest({ conversationId: conversationId.value, message, userType: app.userType, ...opts })
        await api.streamChat(
          req,
          (ev) => {
            applyEvent(live, ev, setAgent)
            if (ev.type === 'done' && ev.conversation_id) conversationId.value = ev.conversation_id
          },
          ctrl.signal,
          (info) => { live.requestId = info.requestId },
        )
        failTurn(live, { code: 'INCOMPLETE', message: '스트림이 done/error 없이 끝났어요.', retryable: true, request_id: live.requestId }, setAgent)
      } catch (e) {
        failTurn(live, toTurnError(e, live.requestId), setAgent)
      } finally {
        if (controller === ctrl) {
          busy.value = false
          controller = null
        }
      }
    }

    /** 진행 중 스트림을 멈춘다. 그 답변은 '중단' 오류로 남고 다시 시도할 수 있다. */
    function stop() {
      controller?.abort()
    }

    /** 실패한 답변과 그 질문(바로 앞 user 턴)을 위치로 지우고 같은 요청을 다시 보낸다(AC-FR13-3). */
    async function retry(turn: ChatTurn) {
      if (!turn.request || busy.value) return
      const idx = turns.value.findIndex((t) => t.id === turn.id)
      if (idx < 0) return
      const start = idx > 0 && turns.value[idx - 1].role === 'user' ? idx - 1 : idx
      turns.value.splice(start, idx - start + 1)
      await send(turn.request.message, turn.request)
    }

    async function rate(turn: ChatTurn, rating: 'up' | 'down') {
      if (!turn.messageId) return
      turn.feedbackError = undefined
      try {
        await api.sendFeedback(turn.messageId, rating)
        turn.rating = rating
      } catch (e) {
        turn.feedbackError = toTurnError(e).message
      }
    }

    function reset() {
      controller?.abort()
      controller = null
      turns.value = []
      conversationId.value = null
      setAgent('')
      busy.value = false
    }

    return { conversationId, turns, agentLabel, agentNode, busy, send, stop, retry, rate, reset }
  })
}

export const useChatStore = conversationStore('chat')
export const useStudioStore = conversationStore('studio')
