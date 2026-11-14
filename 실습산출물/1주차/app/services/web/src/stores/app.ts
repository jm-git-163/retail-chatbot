import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { UserType } from '@/api/types'

/** 화면 모드(고객/마케터) — FR-19. 채팅·스튜디오 대화 상태와 분리한다. */
export const useAppStore = defineStore('app', () => {
  const userType = ref<UserType>('customer')
  return { userType }
})
