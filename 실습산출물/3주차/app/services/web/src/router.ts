import { createRouter, createWebHistory } from 'vue-router'
import ChatView from '@/views/ChatView.vue'
import PromotionsView from '@/views/PromotionsView.vue'
import StudioView from '@/views/StudioView.vue'
import HistoryView from '@/views/HistoryView.vue'

export const SCREENS = [
  { path: '/chat', name: 'SCR-01', title: '고객 채팅', component: ChatView },
  { path: '/promotions', name: 'SCR-02', title: '프로모션', component: PromotionsView },
  { path: '/studio', name: 'SCR-03', title: '홍보 문구 스튜디오', component: StudioView },
  { path: '/history', name: 'SCR-04', title: '대화 이력·피드백', component: HistoryView },
] as const

export const router = createRouter({
  history: createWebHistory(),
  routes: [{ path: '/', redirect: '/chat' }, ...SCREENS.map((s) => ({ path: s.path, name: s.name, component: s.component, meta: { title: s.title } }))],
})
