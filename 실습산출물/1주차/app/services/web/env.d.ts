/// <reference types="vite/client" />
declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<object, object, unknown>
  export default component
}
interface ImportMetaEnv {
  /** 'true'·미지정 = 목업, 'false' = 실연동, 그 밖 = 시작 오류(src/api/mode.ts) */
  readonly VITE_MOCK?: string
  /** 목업 기준일(프로모션 진행 여부 판정). 기본 2026-11-14 */
  readonly VITE_MOCK_TODAY?: string
}
