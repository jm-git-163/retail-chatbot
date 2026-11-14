import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

const seedDir = fileURLToPath(new URL('../../data/seed', import.meta.url))

// 목업 데이터는 W1-P3-02 시드(app/data/seed)를 직접 읽는다(원본 하나).
export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
      '@seed': seedDir,
    },
  },
  test: { include: ['tests/unit/**/*.test.ts'] },
  server: {
    port: 5173,
    strictPort: true,
    fs: { allow: ['.', seedDir] },
    // 실연동(W1-P4-05): VITE_MOCK=false 일 때 port-forward 된 api-gateway 로 보낸다
    proxy: { '/api': { target: 'http://localhost:18080', changeOrigin: true } },
  },
})
