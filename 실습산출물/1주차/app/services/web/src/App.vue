<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { SCREENS } from '@/router'
import { useChatStore } from '@/stores/chat'
import { MOCK } from '@/api/client'

const chat = useChatStore()
const route = useRoute()
const marketer = computed(() => chat.userType === 'marketer')
function toggleMode() {
  chat.userType = marketer.value ? 'customer' : 'marketer'
  chat.reset()
}
</script>

<template>
  <div class="shell">
    <header class="topbar" data-testid="app-header">
      <div class="brand">모아리빙 <span>상담·홍보 챗봇</span></div>
      <nav class="nav" data-testid="app-nav">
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
        <button class="mode" :class="{ on: marketer }" data-testid="mode-toggle" @click="toggleMode">
          {{ marketer ? '마케터 모드' : '고객 모드' }}
        </button>
      </div>
    </header>
    <main class="page" :data-screen="String(route.name ?? '')">
      <RouterView />
    </main>
  </div>
</template>
