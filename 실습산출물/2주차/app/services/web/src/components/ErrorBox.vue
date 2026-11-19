<script setup lang="ts">
import type { TurnError } from '@/api/types'

// 오류 표시 + 다시 시도(AC-FR13-3). 요청 ID(X-Request-Id)를 보여 줘 서버 로그(requestId)와 맞춰 볼 수 있게 한다(NFR-05).
defineProps<{ error: TurnError; title: string; testid: string; retryTestid: string }>()
defineEmits<{ retry: [] }>()
</script>

<template>
  <div class="error" role="alert" :data-testid="testid" :data-code="error.code">
    {{ title }}({{ error.code }}<template v-if="error.status"> · HTTP {{ error.status }}</template>).
    <span class="err-msg" data-testid="error-message">{{ error.message }}</span>
    <button v-if="error.retryable" :data-testid="retryTestid" @click="$emit('retry')">다시 시도</button>
    <div v-if="error.request_id" class="muted small" data-testid="error-request-id">요청 ID {{ error.request_id }}</div>
  </div>
</template>
