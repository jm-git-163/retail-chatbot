// 실연동 빌드(VITE_MOCK=false)에서 '@/mocks/server' 대신 들어가는 자리표시자(vite.config alias).
// 시드 JSON·목업 로직을 운영 번들에서 빼고, Docker 빌드 컨텍스트에 app/data/seed 가 없어도 빌드되게 한다.
import type { ChatApi } from '@/api/http'

const off = () => Promise.reject(new Error('목업이 꺼진 빌드입니다(VITE_MOCK=false)'))

export const server: ChatApi = {
  streamChat: off, listPromotions: off, listProducts: off, listCategories: off, listConversations: off,
  listMessages: off, sendFeedback: off, listFeedback: off, feedbackStats: off,
}
