<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { SCREENS } from '@/router'
import { useAppStore } from '@/stores/app'
import { useChatStore, useStudioStore } from '@/stores/chat'
import { MOCK } from '@/api/client'

const app = useAppStore()
const chat = useChatStore()
const studio = useStudioStore()
const route = useRoute()
const marketer = computed(() => app.userType === 'marketer')

/** 모드를 바꾸면 진행 중 대화가 새로 시작된다 — 대화가 있으면 먼저 확인을 받는다(FR-19). */
function toggleMode() {
  const hasTurns = chat.turns.length > 0 || studio.turns.length > 0
  if (hasTurns && !window.confirm('모드를 바꾸면 지금 대화가 새로 시작돼요. 바꿀까요?')) return
  app.userType = marketer.value ? 'customer' : 'marketer'
  chat.reset()
  studio.reset()
}
</script>

<template>
  <div class="shell">
    <header class="topbar" data-testid="app-header">
      <div class="brand">모아리빙 <span>상담·홍보 챗봇</span></div>
      <nav class="nav" aria-label="화면" data-testid="app-nav">
        <RouterLink
          v-for="s in SCREENS"
          :key="s.name"
          :to="s.path"
          :data-testid="`nav-${s.name}`"
          :class="{ disabled: s.name === 'SCR-03' && !marketer }"
        >{{ s.title }}</RouterLink>
      </nav>
      <div class="right">
        <span v-if="MOCK" class="badge mock" data-testid="mock-badge">목업 모드</span>
        <button
          class="mode"
          :class="{ on: marketer }"
          :aria-pressed="marketer"
          aria-label="마케터 모드 전환"
          data-testid="mode-toggle"
          @click="toggleMode"
        >{{ marketer ? '마케터 모드' : '고객 모드' }}</button>
      </div>
    </header>
    <main class="page" :data-screen="String(route.name ?? '')">
      <RouterView />
    </main>
  </div>
</template>
