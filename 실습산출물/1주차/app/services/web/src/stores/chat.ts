import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api } from '@/api/client'
import type { AgentNode, Channel, Citation, ErrorEvent, Intent, Length, StreamEvent, Variant } from '@/api/types'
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
  error?: ErrorEvent
  streaming: boolean
  request?: { message: string; channel?: Channel; tone?: string; length?: Length }
}

const AGENT_LABEL: Record<AgentNode, string> = {
  router: '질문 분류 중', product_agent: '상품 찾는 중', promo_agent: '할인 확인 중', faq_agent: '정책 확인 중',
  copywriter_agent: '문구 작성 중', critic: '근거 검증 중', responder: '답변 정리 중',
}

let localSeq = 0

export function newTurn(role: 'user' | 'assistant', text = ''): ChatTurn {
  return { id: `t${++localSeq}`, role, text, citations: [], variants: {}, variantStatus: [], warnings: [], needsCheck: false, streaming: role === 'assistant' }
}

/**
 * 스트림 이벤트를 화면 상태로 바꾸는 순수 함수(목업·실연동 공통, chat.yaml 순서 규칙).
 * - done/error 뒤의 이벤트는 무시한다(스트림은 둘 중 하나로 정확히 1회 끝난다).
 * - reset: variant 가 있으면 그 안만, 없으면 답변 전체(본문과 모든 안)를 지운다.
 */
export function applyEvent(turn: ChatTurn, ev: StreamEvent, setAgent: (label: string) => void): void {
  if (!turn.streaming) return
  switch (ev.type) {
    case 'agent':
      setAgent(ev.status === 'retry' ? '근거 불일치 — 다시 작성 중' : AGENT_LABEL[ev.node])
      if (ev.intent) turn.intent = ev.intent
      break
    case 'token':
      if (ev.variant) turn.variants[ev.variant] = (turn.variants[ev.variant] ?? '') + ev.text
      else turn.text += ev.text
      break
    case 'reset':
      if (ev.variant) turn.variants[ev.variant] = ''
      else { turn.text = ''; turn.variants = {} }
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
      turn.streaming = false
      setAgent('')
      break
    case 'error':
      turn.error = ev
      turn.streaming = false
      setAgent('')
      break
  }
}

/** 대화 상태 스토어 팩토리 — 채팅(SCR-01)과 스튜디오(SCR-03)는 서로 다른 인스턴스를 쓴다. */
function conversationStore(id: string) {
  return defineStore(id, () => {
    const app = useAppStore()
    const conversationId = ref<string | null>(null)
    const turns = ref<ChatTurn[]>([])
    const agentLabel = ref('')
    const busy = ref(false)
    let controller: AbortController | null = null

    async function send(message: string, opts: { channel?: Channel; tone?: string; length?: Length } = {}) {
      if (busy.value || !message.trim()) return
      busy.value = true
      turns.value.push(newTurn('user', message))
      const draft = newTurn('assistant')
      draft.request = { message, ...opts }
      turns.value.push(draft)
      const live = turns.value[turns.value.length - 1]
      controller = new AbortController()
      try {
        await api.streamChat(
          { conversation_id: conversationId.value, message, user_type: app.userType, ...opts },
          (ev) => {
            applyEvent(live, ev, (l) => (agentLabel.value = l))
            if (ev.type === 'done' && ev.conversation_id) conversationId.value = ev.conversation_id
          },
          controller.signal,
        )
        if (live.streaming) {
          applyEvent(live, { type: 'error', code: 'INTERNAL', message: '스트림이 done/error 없이 끝남', retryable: true, request_id: '' }, (l) => (agentLabel.value = l))
        }
      } catch (e) {
        if ((e as Error).name !== 'AbortError') {
          applyEvent(live, { type: 'error', code: 'INTERNAL', message: String(e), retryable: true, request_id: '' }, (l) => (agentLabel.value = l))
        }
      } finally {
        busy.value = false
        controller = null
      }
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
      await api.sendFeedback(turn.messageId, rating)
      turn.rating = rating
    }

    function reset() {
      controller?.abort()
      turns.value = []
      conversationId.value = null
      agentLabel.value = ''
      busy.value = false
    }

    return { conversationId, turns, agentLabel, busy, send, retry, rate, reset }
  })
}

export const useChatStore = conversationStore('chat')
export const useStudioStore = conversationStore('studio')
