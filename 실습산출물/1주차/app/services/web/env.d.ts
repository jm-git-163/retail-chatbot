/// <reference types="vite/client" />
declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<object, object, unknown>
  export default component
}
interface ImportMetaEnv {
  /** 'false' 일 때만 실제 API 사용. 기본은 목업(W1-P3-03) */
  readonly VITE_MOCK?: string
  /** 목업 기준일(프로모션 진행 여부 판정). 기본 2026-11-14 */
  readonly VITE_MOCK_TODAY?: string
}
