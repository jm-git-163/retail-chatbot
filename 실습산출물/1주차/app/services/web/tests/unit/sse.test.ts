import { describe, expect, it } from 'vitest'
import { SseParseError, SseParser } from '@/api/sse'
import type { StreamEvent } from '@/api/types'

// W1-P4-05 스트림 파서 — 각 경우를 "모든 분할 위치"로 돌려 청크 경계 의존을 없앤다.
const RAW = [
  ': ping',
  '',
  'id: 0',
  'event: agent',
  'data: {"node":"router","status":"end","intent":"S1"}',
  '',
  'id: 1',
  'event: token',
  'data: {"seq":0,"text":"린넨 셔츠를 "}',
  '',
  'id: 2',
  'event: token',
  'data: {"seq":1,"text":"찾았어요."}',
  '',
  'event: citation',
  'data: {"id":"POL-OMNI#제1조","kind":"policy","title":"옴니채널 반품 제1조"}',
  '',
  'event: done',
  'data: {"intent":"S1","citations":["POL-OMNI#제1조"],"needs_check":false,"request_id":"r1"}',
  '',
  '',
].join('\n')

const types = (evs: StreamEvent[]) => evs.map((e) => e.type)

function feed(p: SseParser, parts: string[]): StreamEvent[] {
  const out: StreamEvent[] = []
  for (const part of parts) out.push(...p.push(part))
  out.push(...p.flush())
  return out
}

describe('SseParser 청크 경계', () => {
  it('두 조각으로 나누는 모든 위치에서 같은 5개 이벤트를 낸다', () => {
    for (let i = 0; i <= RAW.length; i++) {
      const out = feed(new SseParser(), [RAW.slice(0, i), RAW.slice(i)])
      expect(types(out), `분할 위치 ${i}`).toEqual(['agent', 'token', 'token', 'citation', 'done'])
      expect((out[1] as { text: string }).text + (out[2] as { text: string }).text).toBe('린넨 셔츠를 찾았어요.')
    }
  })

  it('한 글자씩 넣어도 이벤트가 완결될 때만 나온다', () => {
    const p = new SseParser()
    const seen: number[] = []
    let n = 0
    for (const ch of RAW) {
      n += p.push(ch).length
      seen.push(n)
    }
    expect(n).toBe(5)
    // 첫 이벤트는 agent 블록의 빈 줄(두 번째 \n)이 들어온 순간에야 나온다
    const firstAt = seen.findIndex((x) => x === 1)
    const agentEnd = RAW.indexOf('"S1"}\n\n') + '"S1"}\n\n'.length - 1
    expect(firstAt).toBe(agentEnd)
  })

  it('한 청크에 여러 이벤트가 있으면 순서대로 모두 낸다', () => {
    const out = new SseParser().push(RAW)
    expect(types(out)).toEqual(['agent', 'token', 'token', 'citation', 'done'])
    expect(out.map((e) => (e.type === 'token' ? e.seq : -1))).toEqual([-1, 0, 1, -1, -1])
  })
})

describe('SseParser 줄 끝·필드', () => {
  it('CRLF 스트림을 모든 위치에서 나눠도(CR|LF 사이 포함) 같은 결과', () => {
    const crlf = RAW.replace(/\n/g, '\r\n')
    for (let i = 0; i <= crlf.length; i++) {
      const out = feed(new SseParser(), [crlf.slice(0, i), crlf.slice(i)])
      expect(types(out), `CRLF 분할 위치 ${i}`).toEqual(['agent', 'token', 'token', 'citation', 'done'])
    }
  })

  it('CR 단독 줄 끝도 줄 끝으로 본다', () => {
    const p = new SseParser()
    // 조각 끝의 CR 은 다음 LF 와 짝일 수 있어 보류된다 → 다음 조각이 오면 확정
    const first = p.push('event: token\rdata: {"seq":0,"text":"가"}\r\r')
    const second = p.push('event: token\rdata: {"seq":1,"text":"나"}\r\rx')
    expect([...first, ...second]).toEqual([{ type: 'token', seq: 0, text: '가' }, { type: 'token', seq: 1, text: '나' }])
  })

  it('CR 로 끝난 조각 다음 조각이 LF 로 시작하면 빈 줄이 두 번 생기지 않는다', () => {
    const p = new SseParser()
    // "\r" | "\n" 이 한 줄 끝인데, 따로 처리하면 data 두 줄 사이에 가짜 이벤트 경계가 생긴다
    expect(p.push('data: {"type":"token","seq":0,\r')).toEqual([])
    expect(p.push('\ndata: "text":"가"}\r\n\r\n')).toEqual([{ type: 'token', seq: 0, text: '가' }])
  })

  it('여러 줄 data 를 줄바꿈으로 이어 하나의 JSON 으로 읽는다', () => {
    const out = new SseParser().push('event: citation\ndata: {"id":"G-1","kind":"graph",\ndata: "title":"함께 사는 상품",\ndata: "path":["P-1023","PAIRS_WITH","P-1031"]}\n\n')
    expect(out).toEqual([{ type: 'citation', id: 'G-1', kind: 'graph', title: '함께 사는 상품', path: ['P-1023', 'PAIRS_WITH', 'P-1031'] }])
  })

  it('하트비트 주석만 있는 블록은 이벤트가 아니고, 이벤트 안의 주석 줄도 무시한다', () => {
    const p = new SseParser()
    expect(p.push(': ping\n\n: ping\n\n')).toEqual([])
    expect(p.push(': ping\nevent: agent\n: 중간 주석\ndata: {"node":"critic","status":"start"}\n\n')).toEqual([
      { type: 'agent', node: 'critic', status: 'start' },
    ])
  })

  it('data 에 type 이 있으면 그 값을, 없으면 event 이름을 type 으로 쓴다', () => {
    const out = new SseParser().push('data: {"type":"reset","reason":"r"}\n\nevent: reset\ndata: {"reason":"s","variant":2}\n\n')
    expect(out).toEqual([{ type: 'reset', reason: 'r' }, { type: 'reset', reason: 's', variant: 2 }])
  })

  it('계약에 없는 이벤트·type 없는 data 는 버린다', () => {
    const out = new SseParser().push('event: progress\ndata: {"pct":10}\n\ndata: {"x":1}\n\nevent: token\ndata: {"seq":0,"text":"ok"}\n\n')
    expect(out).toEqual([{ type: 'token', seq: 0, text: 'ok' }])
  })

  it('완결된 이벤트의 data 가 JSON 이 아니면 SseParseError', () => {
    expect(() => new SseParser().push('event: token\ndata: {"seq":0,\n\n')).toThrow(SseParseError)
  })
})

describe('SseParser.flush(마지막 이벤트)', () => {
  it('마지막 빈 줄 없이 끝난 done 을 flush 로 꺼낸다', () => {
    const p = new SseParser()
    expect(p.push('event: done\ndata: {"intent":"S3","citations":[],"needs_check":true,"request_id":"r"}')).toEqual([])
    expect(p.flush()).toEqual([{ type: 'done', intent: 'S3', citations: [], needs_check: true, request_id: 'r' }])
    expect(p.flush()).toEqual([])   // 두 번 꺼내지 않는다
  })

  it('줄바꿈 하나(\\n 또는 \\r)로 끝나도 꺼낸다', () => {
    const a = new SseParser()
    a.push('event: token\ndata: {"seq":3,"text":"끝"}\n')
    expect(a.flush()).toEqual([{ type: 'token', seq: 3, text: '끝' }])
    const b = new SseParser()
    b.push('event: token\r\ndata: {"seq":4,"text":"끝"}\r')
    expect(b.flush()).toEqual([{ type: 'token', seq: 4, text: '끝' }])
  })

  it('전송 중 잘린 JSON 은 예외 없이 버린다(WHATWG: 미완결 이벤트 폐기)', () => {
    const p = new SseParser()
    p.push('event: done\ndata: {"intent":"S1","citat')
    expect(p.flush()).toEqual([])
  })

  it('하트비트만 남았으면 아무것도 내지 않는다', () => {
    const p = new SseParser()
    p.push(': ping\n')
    expect(p.flush()).toEqual([])
  })
})
