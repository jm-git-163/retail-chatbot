import type { StreamEvent } from './types'

/** 계약(chat.yaml StreamEvent)에 있는 이벤트 이름. 모르는 이벤트는 버린다(앞으로 추가될 이벤트에 안전). */
const KNOWN = new Set(['agent', 'token', 'reset', 'citation', 'done', 'error'])

/** 완결된 이벤트의 data 가 JSON 이 아닐 때 — 서버 계약 위반이라 조용히 버리지 않고 알린다. */
export class SseParseError extends Error {
  constructor(readonly raw: string) {
    super(`SSE data 가 JSON 이 아님: ${raw.slice(0, 80)}`)
    this.name = 'SseParseError'
  }
}

/**
 * SSE 텍스트 조각을 이벤트로 바꾸는 증분 파서(fetch 스트림용, WHATWG HTML §9.2 이벤트 스트림 해석 규칙).
 * - 줄 끝은 CRLF·LF·CR 모두 허용한다. 조각이 CR 로 끝나면 다음 조각의 LF 와 한 줄 끝일 수 있어 보류한다.
 * - 이벤트는 빈 줄로 끝난다. `data:` 가 여러 줄이면 줄바꿈으로 잇는다.
 * - `:` 로 시작하는 줄(하트비트 `: ping`)과 id·retry 필드는 화면에 쓰지 않으므로 무시한다.
 * - data 는 StreamEvent JSON. 계약 예시처럼 data 에 type 이 없으면 event 이름으로 보충한다.
 */
export class SseParser {
  private buffer = ''
  private pendingCR = false

  push(chunk: string): StreamEvent[] {
    let text = chunk
    if (this.pendingCR) {
      text = '\r' + text
      this.pendingCR = false
    }
    if (text.endsWith('\r')) {
      this.pendingCR = true
      text = text.slice(0, -1)
    }
    this.buffer += text.replace(/\r\n?/g, '\n')
    const out: StreamEvent[] = []
    let idx: number
    while ((idx = this.buffer.indexOf('\n\n')) >= 0) {
      const block = this.buffer.slice(0, idx)
      this.buffer = this.buffer.slice(idx + 2)
      const ev = parseBlock(block, true)
      if (ev) out.push(ev)
    }
    return out
  }

  /**
   * 스트림이 끝났을 때 남은 마지막 이벤트를 꺼낸다.
   * WHATWG 규칙은 빈 줄 없이 끝난 이벤트를 버리지만, 서버가 마지막 빈 줄 없이 연결을 닫아도 done 을 잃지 않도록
   * data 가 온전한 JSON 이면 내보낸다. JSON 이 잘려 있으면(전송 중 끊김) 규칙대로 버린다.
   */
  flush(): StreamEvent[] {
    const rest = this.buffer + (this.pendingCR ? '\n' : '')
    this.buffer = ''
    this.pendingCR = false
    const ev = rest.trim() ? parseBlock(rest.replace(/\n+$/, ''), false) : null
    return ev ? [ev] : []
  }
}

function parseBlock(block: string, strict: boolean): StreamEvent | null {
  let event = ''
  const data: string[] = []
  for (const line of block.split('\n')) {
    if (!line || line.startsWith(':')) continue
    const colon = line.indexOf(':')
    const field = colon < 0 ? line : line.slice(0, colon)
    const value = colon < 0 ? '' : line.slice(colon + 1).replace(/^ /, '')
    if (field === 'event') event = value
    else if (field === 'data') data.push(value)
  }
  if (!data.length) return null
  const raw = data.join('\n')
  let parsed: Record<string, unknown>
  try {
    parsed = JSON.parse(raw) as Record<string, unknown>
  } catch {
    if (strict) throw new SseParseError(raw)
    return null
  }
  if (!parsed || typeof parsed !== 'object') return null
  if (!parsed.type && event) parsed.type = event
  if (typeof parsed.type !== 'string' || !KNOWN.has(parsed.type)) return null
  return parsed as unknown as StreamEvent
}
