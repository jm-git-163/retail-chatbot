import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { ApiError, buildChatRequest, createHttpApi, type ChatApi } from '@/api/http'
import { resolveMock } from '@/api/mode'
import type { StreamEvent } from '@/api/types'

// W1-P4-05 실연동 클라이언트 — fetch 를 목으로 바꿔 ① 스트림 → 스토어 ② HTTP·네트워크 오류 → 재시도 가능 ③ 요청 본문 계약 을 본다.
// 스토어는 '@/api/client' 의 api 를 쓰므로, 그 자리를 테스트마다 갈아 끼우는 홀더로 바꾼다.
const holder = vi.hoisted(() => ({ api: null as unknown as ChatApi }))
vi.mock('@/api/client', () => ({
  MOCK: false,
  api: new Proxy({}, { get: (_t, k) => (holder.api as unknown as Record<string | symbol, unknown>)[k] }),
}))
const { useChatStore, useStudioStore } = await import('@/stores/chat')
const { useAppStore } = await import('@/stores/app')

const enc = new TextEncoder()

interface FakeOpts {
  status?: number
  headers?: Record<string, string>
  /** 각 조각 사이 대기(ms) */
  gapMs?: number
  /** 조각을 다 보낸 뒤 스트림을 오류로 끊는다(네트워크 끊김) */
  failAfter?: boolean
  /** 조각을 다 보낸 뒤 닫지 않고 멈춘다(무응답) */
  hang?: boolean
}

/** SSE 응답. 조각은 바이트 단위로 쪼갤 수 있게 Uint8Array 로도 받는다. */
function sse(parts: (string | Uint8Array)[], o: FakeOpts = {}): Response {
  let i = 0
  const body = new ReadableStream<Uint8Array>({
    async pull(ctrl) {
      if (o.gapMs) await new Promise((r) => setTimeout(r, o.gapMs))
      if (i < parts.length) {
        const p = parts[i++]
        ctrl.enqueue(typeof p === 'string' ? enc.encode(p) : p)
        return
      }
      if (o.failAfter) ctrl.error(new TypeError('network error'))
      else if (o.hang) await new Promise(() => {})
      else ctrl.close()
    },
  })
  return new Response(body, {
    status: o.status ?? 200,
    headers: { 'Content-Type': 'text/event-stream', 'X-Request-Id': 'gw-req-1', ...o.headers },
  })
}

const frame = (ev: Record<string, unknown> & { type: string }) => {
  const { type, ...data } = ev
  return `event: ${type}\ndata: ${JSON.stringify(data)}\n\n`
}

const S3_STREAM = [
  ': ping\n\n',
  frame({ type: 'agent', node: 'router', status: 'end', intent: 'S3' }),
  frame({ type: 'agent', node: 'faq_agent', status: 'start' }),
  frame({ type: 'token', seq: 0, text: '네, 7일 이내에 ' }),
  frame({ type: 'token', seq: 1, text: '매장 반품이 돼요.' }),
  frame({ type: 'citation', id: 'POL-OMNI#제1조', kind: 'policy', title: '옴니채널 반품 제1조' }),
  frame({ type: 'citation', id: 'FAQ-012', kind: 'faq', title: '매장 반품 준비물' }),
  frame({ type: 'citation', id: 'G-1', kind: 'graph', title: '반품 가능 매장', path: ['P-1023', 'STOCKED_AT', 'S-01'] }),
  frame({ type: 'done', intent: 'S3', citations: ['POL-OMNI#제1조', 'FAQ-012', 'G-1'], needs_check: true, request_id: 'gw-req-1', conversation_id: 'c-77', message_id: 'm-9' }),
]

type FetchMock = ReturnType<typeof vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>>
function useFetch(impl: (url: string, init: RequestInit) => Promise<Response> | Response, extra: Parameters<typeof createHttpApi>[0] = {}): FetchMock {
  const f: FetchMock = vi.fn(async (input, init) => impl(String(input), init ?? {}))
  holder.api = createHttpApi({ fetch: f as unknown as typeof fetch, requestId: () => 'client-req-1', ...extra })
  return f
}
const bodyOf = (f: FetchMock, call = 0) => JSON.parse(String(f.mock.calls[call][1]!.body)) as Record<string, unknown>

beforeEach(() => setActivePinia(createPinia()))

describe('스트림 → 스토어', () => {
  it('token 을 이어 붙이고 citation·needs_check·conversation_id·응답 헤더 요청 ID 를 반영한다', async () => {
    // 한글이 바이트 중간에서 잘리도록 전체를 7바이트씩 쪼갠다(TextDecoder stream 처리 확인)
    const bytes = enc.encode(S3_STREAM.join(''))
    const parts: Uint8Array[] = []
    for (let i = 0; i < bytes.length; i += 7) parts.push(bytes.slice(i, i + 7))
    useFetch(() => sse(parts))
    const chat = useChatStore()
    await chat.send('온라인에서 산 걸 매장에서 반품할 수 있어?')
    const t = chat.turns[1]
    expect(t.text).toBe('네, 7일 이내에 매장 반품이 돼요.')
    expect(t.citations.map((c) => `${c.kind}:${c.id}`)).toEqual(['policy:POL-OMNI#제1조', 'faq:FAQ-012', 'graph:G-1'])
    expect(t.citations[2].path).toEqual(['P-1023', 'STOCKED_AT', 'S-01'])
    expect(t.needsCheck).toBe(true)
    expect(t.intent).toBe('S3')
    expect(t.messageId).toBe('m-9')
    expect(t.requestId).toBe('gw-req-1')
    expect(t.streaming).toBe(false)
    expect(t.error).toBeUndefined()
    expect(chat.conversationId).toBe('c-77')
    expect(chat.busy).toBe(false)
    expect(chat.agentLabel).toBe('')
  })

  it('스트리밍 중에는 agent 노드를 상태 칩 값으로 보여 주고, 다음 질문은 받은 conversation_id 로 보낸다', async () => {
    const seen: string[] = []
    const f = useFetch(() => sse(S3_STREAM, { gapMs: 1 }))
    const chat = useChatStore()
    const stop = chat.$subscribe(() => { if (chat.agentNode) seen.push(`${chat.agentNode}=${chat.agentLabel}`) })
    await chat.send('반품 문의')
    stop()
    expect(seen).toContain('router=질문 분류 중')
    expect(seen).toContain('faq_agent=정책 확인 중')
    await chat.send('교환도 돼?')
    expect(bodyOf(f, 1).conversation_id).toBe('c-77')
  })

  it('reset 은 앞서 받은 본문을 지우고 이유를 남긴다', async () => {
    useFetch(() => sse([
      frame({ type: 'token', seq: 0, text: '틀린 초안' }),
      frame({ type: 'reset', reason: '수치 불일치' }),
      frame({ type: 'token', seq: 1, text: '고친 답' }),
      frame({ type: 'done', intent: 'S2', citations: [], needs_check: false, request_id: 'r' }),
    ]))
    const chat = useChatStore()
    await chat.send('할인 있어?')
    expect(chat.turns[1].text).toBe('고친 답')
    expect(chat.turns[1].resets).toBe(1)
    expect(chat.turns[1].resetReason).toBe('수치 불일치')
  })

  it('error 이벤트(retryable)는 오류로 끝나고 다시 시도하면 같은 요청을 다시 보낸다', async () => {
    let n = 0
    const f = useFetch(() => (n++ === 0
      ? sse([frame({ type: 'error', code: 'LLM_UNAVAILABLE', message: '모델 응답 없음', retryable: true, request_id: 'gw-err' })])
      : sse(S3_STREAM)))
    const chat = useChatStore()
    await chat.send('반품 돼?')
    expect(chat.turns[1].error).toMatchObject({ code: 'LLM_UNAVAILABLE', retryable: true, request_id: 'gw-err' })
    await chat.retry(chat.turns[1])
    expect(f).toHaveBeenCalledTimes(2)
    expect(bodyOf(f, 1)).toEqual(bodyOf(f, 0))
    expect(chat.turns).toHaveLength(2)
    expect(chat.turns[1].error).toBeUndefined()
    expect(chat.turns[1].text).toBe('네, 7일 이내에 매장 반품이 돼요.')
  })

  it('done 뒤에 온 바이트는 반영하지 않는다', async () => {
    useFetch(() => sse([...S3_STREAM, frame({ type: 'token', seq: 99, text: ' 늦은 토큰' })]))
    const chat = useChatStore()
    await chat.send('반품 돼?')
    expect(chat.turns[1].text).toBe('네, 7일 이내에 매장 반품이 돼요.')
  })

  it('클라이언트도 done 에서 멈춘다 — 뒤 이벤트를 넘기지 않고 남은 스트림을 취소한다', async () => {
    let cancelled = false
    const tail = frame({ type: 'token', seq: 99, text: '늦은 토큰' })
    const body = new ReadableStream<Uint8Array>({
      start(c) { c.enqueue(enc.encode(S3_STREAM.join('') + tail)) },   // 닫지 않음 — 취소해야 끝난다
      cancel() { cancelled = true },
    })
    useFetch(() => new Response(body, { headers: { 'Content-Type': 'text/event-stream' } }))
    const got: string[] = []
    await holder.api.streamChat({ conversation_id: null, message: 'q', user_type: 'customer' }, (ev) => got.push(ev.type))
    expect(got.filter((t) => t === 'done')).toHaveLength(1)
    expect(got[got.length - 1]).toBe('done')
    expect(cancelled).toBe(true)
  })

  it('마케터 3안: variant 별 token·done variants·warnings 를 안별로 반영한다', async () => {
    const f = useFetch(() => sse([
      frame({ type: 'token', seq: 0, text: '안1 문구', variant: 1 }),
      frame({ type: 'token', seq: 1, text: '안2 초안', variant: 2 }),
      frame({ type: 'reset', reason: '금지 표현', variant: 2 }),
      frame({ type: 'token', seq: 2, text: '안2 문구', variant: 2 }),
      frame({ type: 'citation', id: 'P-1023', kind: 'product', title: '린넨 레귤러 셔츠', card: { name: '린넨 레귤러 셔츠', price: 45000 } }),
      frame({ type: 'done', intent: 'S4', citations: ['P-1023'], needs_check: false, request_id: 'r',
        variants: [{ variant: 1, status: 'ok' }, { variant: 2, status: 'regenerated' }, { variant: 3, status: 'excluded', reason: '수치 불일치' }],
        warnings: ['안 3 제외 — 수치 불일치'] }),
    ]))
    useAppStore().userType = 'marketer'
    const studio = useStudioStore()
    await studio.send('P-1023 홍보 문구 3안', { channel: 'instagram', tone: '산뜻', length: 'short' })
    const t = studio.turns[1]
    expect(t.variants).toEqual({ 1: '안1 문구', 2: '안2 문구' })
    expect(t.variantStatus.map((v) => v.status)).toEqual(['ok', 'regenerated', 'excluded'])
    expect(t.warnings).toEqual(['안 3 제외 — 수치 불일치'])
    expect(bodyOf(f)).toEqual({ conversation_id: null, message: 'P-1023 홍보 문구 3안', user_type: 'marketer', channel: 'instagram', tone: '산뜻', length: 'short' })
  })
})

describe('오류 → 재시도 가능 상태', () => {
  it('HTTP 503 + Problem: code·status·요청 ID(응답 헤더)를 남기고 retryable', async () => {
    useFetch(() => new Response(JSON.stringify({ code: 'UPSTREAM_TIMEOUT', message: '상위 서비스 지연', request_id: 'body-id' }), {
      status: 503, headers: { 'Content-Type': 'application/json', 'X-Request-Id': 'gw-503' },
    }))
    const chat = useChatStore()
    await chat.send('질문')
    expect(chat.turns[1].error).toEqual({ code: 'UPSTREAM_TIMEOUT', message: '상위 서비스 지연', retryable: true, request_id: 'gw-503', status: 503 })
    expect(chat.turns[1].streaming).toBe(false)
    expect(chat.busy).toBe(false)
  })

  it('HTTP 400 은 같은 요청으로 다시 해도 안 되므로 retryable=false, 본문 없으면 보낸 요청 ID', async () => {
    useFetch(() => new Response('', { status: 400 }))
    const chat = useChatStore()
    await chat.send('질문')
    expect(chat.turns[1].error).toMatchObject({ code: 'HTTP', retryable: false, status: 400, request_id: 'client-req-1' })
  })

  it('fetch 자체 실패(서버 꺼짐)는 NETWORK·retryable, 다시 시도로 회복한다', async () => {
    let n = 0
    useFetch(() => { if (n++ === 0) throw new TypeError('Failed to fetch'); return sse(S3_STREAM) })
    const chat = useChatStore()
    await chat.send('질문')
    expect(chat.turns[1].error).toMatchObject({ code: 'NETWORK', retryable: true, request_id: 'client-req-1' })
    await chat.retry(chat.turns[1])
    expect(chat.turns[1].error).toBeUndefined()
    expect(chat.turns[1].needsCheck).toBe(true)
  })

  it('읽는 중 연결이 끊기면 받은 글자는 두고 NETWORK·retryable', async () => {
    useFetch(() => sse(S3_STREAM.slice(0, 4), { failAfter: true }))
    const chat = useChatStore()
    await chat.send('질문')
    expect(chat.turns[1].text).toBe('네, 7일 이내에 ')
    expect(chat.turns[1].error).toMatchObject({ code: 'NETWORK', retryable: true, request_id: 'gw-req-1' })
  })

  it('done/error 없이 닫히면 INCOMPLETE·retryable', async () => {
    useFetch(() => sse(S3_STREAM.slice(0, 5)))
    const chat = useChatStore()
    await chat.send('질문')
    expect(chat.turns[1].error).toMatchObject({ code: 'INCOMPLETE', retryable: true })
  })

  it('하트비트도 없이 idleMs 동안 조용하면 IDLE_TIMEOUT·retryable', async () => {
    useFetch(() => sse(S3_STREAM.slice(0, 2), { hang: true }), { idleMs: 30 })
    const chat = useChatStore()
    await chat.send('질문')
    expect(chat.turns[1].error).toMatchObject({ code: 'IDLE_TIMEOUT', retryable: true })
  })

  it('하트비트가 계속 오면 idleMs 보다 길게 걸려도 끊지 않는다', async () => {
    const pings = Array.from({ length: 8 }, () => ': ping\n\n')
    useFetch(() => sse([...pings, ...S3_STREAM], { gapMs: 10 }), { idleMs: 40 })
    const chat = useChatStore()
    await chat.send('질문')
    expect(chat.turns[1].error).toBeUndefined()
    expect(chat.turns[1].text).toBe('네, 7일 이내에 매장 반품이 돼요.')
  })

  it('사용자가 중단하면 ABORTED·retryable 로 남고 busy 가 풀린다', async () => {
    useFetch(() => sse(S3_STREAM.slice(0, 4), { hang: true }), { idleMs: 10_000 })
    const chat = useChatStore()
    const p = chat.send('질문')
    await vi.waitFor(() => expect(chat.turns[1].text).toBe('네, 7일 이내에 '))
    chat.stop()
    await p
    expect(chat.turns[1].error).toMatchObject({ code: 'ABORTED', retryable: true })
    expect(chat.turns[1].streaming).toBe(false)
    expect(chat.busy).toBe(false)
  })

  it('SSE 가 아닌 200 응답(예: index.html)은 PROTOCOL', async () => {
    useFetch(() => new Response('<!doctype html>', { status: 200, headers: { 'Content-Type': 'text/html' } }))
    const chat = useChatStore()
    await chat.send('질문')
    expect(chat.turns[1].error).toMatchObject({ code: 'PROTOCOL', retryable: true })
  })

  it('JSON 이 아닌 data 는 PROTOCOL', async () => {
    useFetch(() => sse(['event: token\ndata: not-json\n\n']))
    const chat = useChatStore()
    await chat.send('질문')
    expect(chat.turns[1].error).toMatchObject({ code: 'PROTOCOL' })
  })

  it('피드백 저장 실패는 화면 오류로 남고 rating 은 바뀌지 않는다', async () => {
    let fail = true
    useFetch((url) => (url.endsWith('/feedback')
      ? (fail ? new Response('', { status: 500 }) : new Response('{}', { status: 201 }))
      : sse(S3_STREAM)))
    const chat = useChatStore()
    await chat.send('질문')
    await chat.rate(chat.turns[1], 'up')
    expect(chat.turns[1].rating).toBeUndefined()
    expect(chat.turns[1].feedbackError).toContain('HTTP 500')
    fail = false
    await chat.rate(chat.turns[1], 'up')
    expect(chat.turns[1].rating).toBe('up')
    expect(chat.turns[1].feedbackError).toBeUndefined()
  })
})

describe('요청 계약(chat.yaml ChatRequest)', () => {
  it('POST /api/chat/stream · 헤더 · 본문 필드가 계약과 같다(고객 모드엔 S4 필드 없음)', async () => {
    const f = useFetch(() => sse(S3_STREAM))
    useAppStore().userType = 'customer'
    await useChatStore().send('  반품 돼?  ')
    const [url, init] = f.mock.calls[0]
    expect(url).toBe('/api/chat/stream')
    expect(init!.method).toBe('POST')
    expect(init!.headers).toMatchObject({ 'Content-Type': 'application/json', Accept: 'text/event-stream', 'X-Request-Id': 'client-req-1' })
    expect(bodyOf(f)).toEqual({ conversation_id: null, message: '반품 돼?', user_type: 'customer' })
  })

  it('buildChatRequest: 고객은 channel·tone·length 를 빼고, 웹 배너는 length 를 뺀다', () => {
    expect(buildChatRequest({ conversationId: 'c', message: 'm', userType: 'customer', channel: 'instagram', tone: 't', length: 'long' }))
      .toEqual({ conversation_id: 'c', message: 'm', user_type: 'customer' })
    expect(buildChatRequest({ conversationId: null, message: 'm', userType: 'marketer', channel: 'web_banner', tone: '차분', length: 'long' }))
      .toEqual({ conversation_id: null, message: 'm', user_type: 'marketer', channel: 'web_banner', tone: '차분' })
  })

  it('buildChatRequest: 계약 길이 제한을 어기면 보내기 전에 BAD_REQUEST(재시도 불가)', () => {
    const bad = (fn: () => unknown) => { try { fn(); return null } catch (e) { return e as ApiError } }
    expect(bad(() => buildChatRequest({ conversationId: null, message: '   ', userType: 'customer' }))).toMatchObject({ code: 'BAD_REQUEST', retryable: false })
    expect(bad(() => buildChatRequest({ conversationId: null, message: 'a'.repeat(2001), userType: 'customer' }))).toMatchObject({ code: 'BAD_REQUEST' })
    expect(bad(() => buildChatRequest({ conversationId: null, message: 'a'.repeat(2000), userType: 'customer' }))).toBeNull()
    expect(bad(() => buildChatRequest({ conversationId: null, message: 'm', userType: 'marketer', channel: 'instagram', tone: 't'.repeat(51) }))).toMatchObject({ code: 'BAD_REQUEST' })
  })

  it('너무 긴 질문은 fetch 없이 오류로 보여 준다', async () => {
    const f = useFetch(() => sse(S3_STREAM))
    const chat = useChatStore()
    await chat.send('a'.repeat(2001))
    expect(f).not.toHaveBeenCalled()
    expect(chat.turns[1].error).toMatchObject({ code: 'BAD_REQUEST', retryable: false })
  })
})

describe('조회 API(catalog·chat)', () => {
  it('프로모션은 total 까지 페이지를 모은다(page·size 쿼리)', async () => {
    const f = useFetch((url) => {
      const page = Number(new URL(url, 'http://x').searchParams.get('page'))
      const items = page === 0 ? Array.from({ length: 100 }, (_, i) => ({ id: `PR-${i}` })) : [{ id: 'PR-100' }]
      return new Response(JSON.stringify({ items, page, size: 100, total: 101 }), { headers: { 'Content-Type': 'application/json' } })
    })
    const list = await holder.api.listPromotions()
    expect(list).toHaveLength(101)
    expect(f.mock.calls.map((c) => c[0])).toEqual(['/api/catalog/promotions?page=0&size=100', '/api/catalog/promotions?page=1&size=100'])
  })

  it('대화 목록·피드백은 Page.items, 메시지·통계는 배열, 대화 ID 는 경로 인코딩', async () => {
    const f = useFetch((url) => {
      const json = url.startsWith('/api/chat/conversations?') ? { items: [{ id: 'c 1', created_at: 'x' }], page: 0, size: 100, total: 1 }
        : url.startsWith('/api/chat/feedback?') ? { items: [{ id: 'f1', message_id: 'm', rating: 'up', created_at: 'x' }], page: 0, size: 100, total: 1 }
          : url.endsWith('/stats') ? [{ intent: 'S1', up: 1, down: 0, up_ratio: 1 }]
            : [{ id: 'm1', role: 'user', content: 'q', created_at: 'x' }]
      return new Response(JSON.stringify(json), { headers: { 'Content-Type': 'application/json' } })
    })
    expect((await holder.api.listConversations())[0].id).toBe('c 1')
    expect((await holder.api.listFeedback())[0].id).toBe('f1')
    expect((await holder.api.feedbackStats())[0].intent).toBe('S1')
    expect((await holder.api.listMessages('c 1'))[0].id).toBe('m1')
    expect(f.mock.calls.map((c) => c[0])).toContain('/api/chat/conversations/c%201/messages')
  })

  it('피드백 POST 본문은 FeedbackRequest(message_id·rating)만', async () => {
    const f = useFetch(() => new Response('{"id":"f","message_id":"m-9","rating":"down","created_at":"x"}', { status: 201 }))
    await holder.api.sendFeedback('m-9', 'down')
    expect(f.mock.calls[0][0]).toBe('/api/chat/feedback')
    expect(bodyOf(f)).toEqual({ message_id: 'm-9', rating: 'down' })
  })

  it('조회 HTTP 오류는 ApiError(status·요청 ID)로 던진다', async () => {
    useFetch(() => new Response('{"code":"NOT_FOUND","message":"없음"}', { status: 404, headers: { 'X-Request-Id': 'gw-404' } }))
    await expect(holder.api.listMessages('nope')).rejects.toMatchObject({ name: 'ApiError', code: 'NOT_FOUND', status: 404, requestId: 'gw-404', retryable: false })
  })
})

describe('VITE_MOCK 규칙', () => {
  it('true·미지정 = 목업, false = 실연동, 오타 = 오류', () => {
    expect(resolveMock(undefined)).toBe(true)
    expect(resolveMock('')).toBe(true)
    expect(resolveMock('true')).toBe(true)
    expect(resolveMock(' TRUE ')).toBe(true)
    expect(resolveMock('false')).toBe(false)
    expect(resolveMock('False')).toBe(false)
    expect(() => resolveMock('flase')).toThrow(/VITE_MOCK/)
    expect(() => resolveMock('0')).toThrow(/VITE_MOCK/)
  })
})

// 타입만 쓰는 import 가 사라지지 않게(StreamEvent 를 프레임 생성 검증에 사용)
const _typecheck: StreamEvent = { type: 'token', seq: 0, text: '' }
void _typecheck
