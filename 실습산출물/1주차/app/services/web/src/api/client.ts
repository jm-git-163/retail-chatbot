import type {
  ChatRequest, Conversation, FeedbackItem, FeedbackStat, Message, Product, Promotion, StreamEvent,
} from './types'
import { SseParser } from './sse'
import * as mock from '@/mocks/server'

/** 기본은 목업. VITE_MOCK=false 일 때만 같은 출처 /api 로 실연동(W1-P4-05). */
export const MOCK = import.meta.env.VITE_MOCK !== 'false'

export interface ChatApi {
  streamChat(req: ChatRequest, onEvent: (ev: StreamEvent) => void, signal?: AbortSignal): Promise<void>
  listPromotions(): Promise<Promotion[]>
  listProducts(): Promise<Product[]>
  listConversations(): Promise<Conversation[]>
  listMessages(conversationId: string): Promise<Message[]>
  sendFeedback(messageId: string, rating: 'up' | 'down'): Promise<void>
  listFeedback(): Promise<FeedbackItem[]>
  feedbackStats(): Promise<FeedbackStat[]>
}

async function getJson<T>(url: string): Promise<T> {
  const res = await fetch(url, { headers: { Accept: 'application/json' } })
  if (!res.ok) throw new Error(`${res.status} ${url}`)
  return (await res.json()) as T
}

const real: ChatApi = {
  async streamChat(req, onEvent, signal) {
    const res = await fetch('/api/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify(req),
      signal,
    })
    if (!res.ok || !res.body) throw new Error(`stream ${res.status}`)
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
    const parser = new SseParser()
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      parser.push(value).forEach(onEvent)
    }
  },
  listPromotions: () => getJson<{ items: Promotion[] }>('/api/catalog/promotions?size=100').then((r) => r.items),
  listProducts: () => getJson<{ items: Product[] }>('/api/catalog/products?size=100').then((r) => r.items),
  listConversations: () => getJson<{ items: Conversation[] }>('/api/chat/conversations').then((r) => r.items),
  listMessages: (id) => getJson<Message[]>(`/api/chat/conversations/${encodeURIComponent(id)}/messages`),
  async sendFeedback(messageId, rating) {
    const res = await fetch('/api/chat/feedback', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ message_id: messageId, rating }),
    })
    if (!res.ok) throw new Error(`feedback ${res.status}`)
  },
  listFeedback: () => getJson<{ items: FeedbackItem[] }>('/api/chat/feedback').then((r) => r.items),
  feedbackStats: () => getJson<FeedbackStat[]>('/api/chat/feedback/stats'),
}

export const api: ChatApi = MOCK ? mock.server : real
