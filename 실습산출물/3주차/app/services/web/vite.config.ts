import { fileURLToPath, URL } from 'node:url'
import { loadEnv } from 'vite'
import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

const src = fileURLToPath(new URL('./src', import.meta.url))
const seedDir = fileURLToPath(new URL('../../data/seed', import.meta.url))

// 목업 데이터는 W1-P3-02 시드(app/data/seed)를 직접 읽는다(원본 하나).
// 실연동 빌드(VITE_MOCK=false)는 목업 모듈을 자리표시자로 바꿔 시드 없이 빌드된다(Docker 컨텍스트 = services/web 만).
export default defineConfig(({ mode }) => {
  // 세 번째 인자 '' = VITE_ 접두사 없는 값까지 읽음(.env 파일 + 프로세스 환경 변수)
  const env = loadEnv(mode, process.cwd(), '')
  const live = (env.VITE_MOCK ?? '').trim().toLowerCase() === 'false'
  return {
    plugins: [vue()],
    resolve: {
      // 배열 순서대로 검사한다 — 구체적인 목업 경로를 '@' 보다 먼저 둔다
      alias: [
        ...(live ? [{ find: /^@\/mocks\/server$/, replacement: `${src}/mocks/disabled.ts` }] : []),
        { find: '@seed', replacement: seedDir },
        { find: '@', replacement: src },
      ],
    },
    test: { include: ['tests/unit/**/*.test.ts'] },
    server: {
      port: 5173,
      strictPort: true,
      fs: { allow: ['.', seedDir] },
      // 실연동 개발(W1-P4-05): port-forward 된 api-gateway 로 /api 를 보낸다. 운영은 Ingress 가 같은 출처로 처리.
      // SSE 는 프록시가 그대로 흘려보낸다. 확인 필요: Vite(http-proxy) 가 text/event-stream 을 버퍼링하지 않는지 실측(TBD-11 과 함께)
      proxy: { '/api': { target: env.VITE_API_PROXY || 'http://localhost:8080', changeOrigin: true } },
    },
  }
})
