import { describe, expect, it } from 'vitest'
import { applyEvent, newTurn } from '@/stores/chat'
import { SseParser } from '@/api/sse'
import type { StreamEvent } from '@/api/types'

const noop = () => {}

describe('applyEvent(chat.yaml 순서 규칙)', () => {
  it('token 을 이어 붙이고 variant 토큰은 안별로 모은다', () => {
    const t = newTurn('assistant')
    applyEvent(t, { type: 'token', seq: 0, text: '안녕' }, noop)
    applyEvent(t, { type: 'token', seq: 1, text: '하세요' }, noop)
    applyEvent(t, { type: 'token', seq: 2, text: '안1', variant: 1 }, noop)
    expect(t.text).toBe('안녕하세요')
    expect(t.variants[1]).toBe('안1')
  })

  it('variant 없는 reset 은 본문과 모든 안을 지운다', () => {
    const t = newTurn('assistant')
    applyEvent(t, { type: 'token', seq: 0, text: '초안' }, noop)
    applyEvent(t, { type: 'token', seq: 1, text: 'A', variant: 1 }, noop)
    applyEvent(t, { type: 'reset', reason: 'x' }, noop)
    expect(t.text).toBe('')
    expect(t.variants).toEqual({})
  })

  it('variant 있는 reset 은 그 안만 지운다', () => {
    const t = newTurn('assistant')
    applyEvent(t, { type: 'token', seq: 0, text: 'A', variant: 1 }, noop)
    applyEvent(t, { type: 'token', seq: 1, text: 'B', variant: 2 }, noop)
    applyEvent(t, { type: 'reset', reason: 'x', variant: 1 }, noop)
    expect(t.variants).toEqual({ 1: '', 2: 'B' })
  })

  it('citation 은 id 기준으로 중복 없이 모은다', () => {
    const t = newTurn('assistant')
    const c: StreamEvent = { type: 'citation', id: 'P-1023', kind: 'product', title: '린넨 레귤러 셔츠' }
    applyEvent(t, c, noop)
    applyEvent(t, c, noop)
    expect(t.citations.map((x) => x.id)).toEqual(['P-1023'])
  })

  it('done 뒤 이벤트는 무시한다', () => {
    const t = newTurn('assistant')
    applyEvent(t, { type: 'done', intent: 'S1', citations: [], needs_check: false, request_id: 'r', message_id: 'm1' }, noop)
    applyEvent(t, { type: 'token', seq: 9, text: '늦은 토큰' }, noop)
    applyEvent(t, { type: 'error', code: 'INTERNAL', message: 'x', retryable: true, request_id: 'r' }, noop)
    expect(t.text).toBe('')
    expect(t.error).toBeUndefined()
    expect(t.messageId).toBe('m1')
  })

  it('error 는 스트림을 끝내고 retryable 을 보존한다', () => {
    const t = newTurn('assistant')
    applyEvent(t, { type: 'error', code: 'LLM_UNAVAILABLE', message: 'x', retryable: true, request_id: 'r' }, noop)
    expect(t.streaming).toBe(false)
    expect(t.error?.retryable).toBe(true)
  })
})

describe('SseParser', () => {
  it('청크 경계와 무관하게 이벤트를 재조립하고 하트비트를 무시한다', () => {
    const p = new SseParser()
    const raw = ': ping\n\nid: 0\nevent: token\ndata: {"seq":0,"text":"가"}\n\nid: 1\nevent: done\ndata: {"intent":"S1","citations":[],"needs_check":false,"request_id":"r"}\n\n'
    const out: StreamEvent[] = []
    for (let i = 0; i < raw.length; i += 7) out.push(...p.push(raw.slice(i, i + 7)))
    expect(out.map((e) => e.type)).toEqual(['token', 'done'])
    expect(out[0]).toMatchObject({ type: 'token', seq: 0, text: '가' })
  })

  it('여러 줄 data 를 줄바꿈으로 잇고 CRLF 를 처리한다', () => {
    const p = new SseParser()
    const out = p.push('event: agent\r\ndata: {"node":"router",\r\ndata: "status":"start"}\r\n\r\n')
    expect(out[0]).toMatchObject({ type: 'agent', node: 'router', status: 'start' })
  })
})
