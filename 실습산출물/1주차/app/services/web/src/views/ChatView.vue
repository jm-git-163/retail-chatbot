<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useChatStore } from '@/stores/chat'
import type { ChatTurn } from '@/stores/chat'

// SCR-01 고객 채팅 — FR-01·03·13·14·15·16·17, AC-FR13-3(재시도)
const chat = useChatStore()
const input = ref('')
const list = ref<HTMLElement | null>(null)
const SAMPLES = ['여름 출근용 린넨 셔츠 5만 원 이하로 추천해 줘', '이 셔츠에 적용되는 할인 있어?', '온라인에서 산 걸 매장에서 반품할 수 있어?']

const products = (t: ChatTurn) => t.citations.filter((c) => c.kind === 'product' && c.card)
const sources = (t: ChatTurn) => t.citations.filter((c) => c.kind !== 'product')
const won = (n: number) => `${n.toLocaleString('ko-KR')}원`
const empty = computed(() => chat.turns.length === 0)

async function submit(text = input.value) {
  if (!text.trim()) return
  input.value = ''
  await chat.send(text)
}
watch(() => chat.turns.map((t) => t.text.length + t.citations.length).join(), async () => {
  await nextTick()
  list.value?.scrollTo({ top: list.value.scrollHeight })
})
</script>

<template>
  <section class="chat" data-testid="scr-01">
    <div class="chat-head">
      <h1>고객 채팅</h1>
      <span class="agent-chip" :class="{ live: chat.agentLabel }" role="status" data-testid="agent-chip">{{ chat.agentLabel || '대기 중' }}</span>
      <button class="ghost" data-testid="chat-new" @click="chat.reset()">새 대화</button>
    </div>

    <div ref="list" class="messages" aria-live="polite" aria-label="대화" data-testid="message-list">
      <div v-if="empty" class="empty" data-testid="sample-questions">
        <p>무엇을 도와드릴까요? 아래 예시를 눌러 보세요.</p>
        <button v-for="(q, i) in SAMPLES" :key="q" class="sample" :data-testid="`sample-q-${i + 1}`" @click="submit(q)">{{ q }}</button>
      </div>

      <div v-for="(t, i) in chat.turns" :key="t.id" class="turn" :class="t.role" :data-testid="`turn-${i + 1}`">
        <div v-if="t.role === 'user'" class="bubble user" data-testid="msg-user">{{ t.text }}</div>
        <div v-else class="bubble bot" data-testid="msg-assistant">
          <div class="text" data-testid="msg-text">{{ t.text }}<span v-if="t.streaming" class="caret" aria-hidden="true">▍</span></div>
          <div v-if="t.needsCheck" class="badge warn" data-testid="needs-check">확인 필요 · 상담원 연결 안내</div>

          <div v-if="products(t).length" class="cards" data-testid="product-cards">
            <article v-for="c in products(t)" :key="c.id" class="card" data-testid="product-card" :data-product-id="c.id">
              <div class="thumb" aria-hidden="true">{{ c.card!.name.slice(0, 2) }}</div>
              <div>
                <div class="name">{{ c.card!.name }}</div>
                <div class="meta">{{ won(c.card!.price) }} · {{ c.card!.material }}</div>
                <div class="pid">{{ c.id }}</div>
              </div>
            </article>
          </div>

          <div v-if="sources(t).length" class="chips" data-testid="citation-list">
            <span v-for="c in sources(t)" :key="c.id" class="chip" :title="c.snippet ?? c.source" data-testid="citation-chip" :data-citation-id="c.id">
              출처 · {{ c.title }}
            </span>
          </div>

          <div v-if="t.error" class="error" role="alert" data-testid="stream-error">
            답변을 받지 못했어요({{ t.error.code }}).
            <button v-if="t.error.retryable" data-testid="retry-button" @click="chat.retry(t)">다시 시도</button>
          </div>

          <div v-if="!t.streaming && !t.error && t.messageId" class="feedback" data-testid="feedback">
            <button :class="{ on: t.rating === 'up' }" :aria-pressed="t.rating === 'up'" aria-label="도움됨" data-testid="feedback-up" @click="chat.rate(t, 'up')">👍</button>
            <button :class="{ on: t.rating === 'down' }" :aria-pressed="t.rating === 'down'" aria-label="도움 안 됨" data-testid="feedback-down" @click="chat.rate(t, 'down')">👎</button>
            <span class="intent" data-testid="msg-intent">{{ t.intent }}</span>
          </div>
        </div>
      </div>
    </div>

    <form class="composer" data-testid="composer" @submit.prevent="submit()">
      <input
        v-model="input"
        :disabled="chat.busy"
        aria-label="질문 입력"
        placeholder="상품·할인·배송/반품을 물어보세요 (개인정보는 입력하지 마세요)"
        data-testid="chat-input"
      />
      <button type="submit" :disabled="chat.busy || !input.trim()" data-testid="chat-send">보내기</button>
    </form>
  </section>
</template>
