import { createHttpApi, type ChatApi } from './http'
import { resolveMock } from './mode'
// 실연동 빌드(VITE_MOCK=false)에서는 vite.config 가 이 경로를 mocks/disabled.ts 로 바꿔 시드·목업 코드를 번들에서 뺀다
import { server as mockServer } from '@/mocks/server'

export type { ChatApi, StreamOpenInfo } from './http'

/** 목업 여부 — 규칙은 mode.ts(true·미지정 = 목업, false = 실연동, 그 밖 = 오류) */
export const MOCK = resolveMock(import.meta.env.VITE_MOCK)

export const api: ChatApi = MOCK ? mockServer : createHttpApi()
