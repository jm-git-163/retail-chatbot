import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api } from '@/api/client'
import type { AgentNode, Channel, Citation, ErrorEvent, Intent, Length, StreamEvent, UserType, Variant } from '@/api/types'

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

/** 스트림 이벤트를 화면 상태로 바꾸는 순수 함수(목업·실연동 공통, chat.yaml §6.1 순서 규칙) */
export function applyEvent(turn: ChatTurn, ev: StreamEvent, setAgent: (label: string) => void): void {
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
      else turn.text = ''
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

export const useChatStore = defineStore('chat', () => {
  const userType = ref<UserType>('customer')
  const conversationId = ref<string | null>(null)
  const turns = ref<ChatTurn[]>([])
  const agentLabel = ref('')
  const busy = ref(false)
  let controller: AbortController | null = null

  function newTurn(role: 'user' | 'assistant', text = ''): ChatTurn {
    return { id: `t${++localSeq}`, role, text, citations: [], variants: {}, variantStatus: [], warnings: [], needsCheck: false, streaming: role === 'assistant' }
  }

  async function send(message: string, opts: { channel?: Channel; tone?: string; length?: Length } = {}) {
    if (busy.value || !message.trim()) return
    busy.value = true
    turns.value.push(newTurn('user', message))
    const turn = newTurn('assistant')
    turn.request = { message, ...opts }
    turns.value.push(turn)
    const live = turns.value[turns.value.length - 1]
    controller = new AbortController()
    try {
      await api.streamChat(
        { conversation_id: conversationId.value, message, user_type: userType.value, ...opts },
        (ev) => {
          applyEvent(live, ev, (l) => (agentLabel.value = l))
          if (ev.type === 'done' && ev.conversation_id) conversationId.value = ev.conversation_id
        },
        controller.signal,
      )
    } catch (e) {
      if ((e as Error).name !== 'AbortError') {
        applyEvent(live, { type: 'error', code: 'INTERNAL', message: String(e), retryable: true, request_id: '' }, (l) => (agentLabel.value = l))
      }
    } finally {
      busy.value = false
      controller = null
    }
  }

  async function retry(turn: ChatTurn) {
    if (!turn.request) return
    turns.value = turns.value.filter((t) => t !== turn)
    turns.value.pop()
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
  }

  return { userType, conversationId, turns, agentLabel, busy, send, retry, rate, reset }
})
