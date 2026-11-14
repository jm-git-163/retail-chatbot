import type { StreamEvent } from './types'

/**
 * SSE 텍스트 조각을 이벤트로 바꾸는 증분 파서(fetch 스트림용).
 * - 이벤트는 빈 줄로 끝난다. `data:` 가 여러 줄이면 줄바꿈으로 잇는다.
 * - `:` 로 시작하는 줄(하트비트 `: ping`)은 무시한다.
 * - data 는 chat.yaml StreamEvent JSON 한 줄. event 이름을 type 으로 보충한다.
 */
export class SseParser {
  private buffer = ''

  push(chunk: string): StreamEvent[] {
    this.buffer += chunk.replace(/\r\n/g, '\n')
    const out: StreamEvent[] = []
    let idx: number
    while ((idx = this.buffer.indexOf('\n\n')) >= 0) {
      const block = this.buffer.slice(0, idx)
      this.buffer = this.buffer.slice(idx + 2)
      const ev = parseBlock(block)
      if (ev) out.push(ev)
    }
    return out
  }
}

function parseBlock(block: string): StreamEvent | null {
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
  const parsed = JSON.parse(data.join('\n')) as Record<string, unknown>
  if (!parsed.type && event) parsed.type = event
  return parsed as unknown as StreamEvent
}
