<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api } from '@/api/client'
import type { Conversation, FeedbackItem, FeedbackStat, Message, TurnError } from '@/api/types'
import { fmtKst } from '@/utils/time'
import { toTurnError } from '@/stores/chat'
import CitationChips from '@/components/CitationChips.vue'
import ErrorBox from '@/components/ErrorBox.vue'

// SCR-04 대화 이력·피드백 관리 — FR-15·16, GET /api/chat/conversations · …/messages · /api/chat/feedback · /stats
const conversations = ref<Conversation[]>([])
const selected = ref<string | null>(null)
const msgs = ref<Message[]>([])
const feedback = ref<FeedbackItem[]>([])
const stats = ref<FeedbackStat[]>([])
const rating = ref<'all' | 'up' | 'down'>('all')
const loadError = ref<TurnError | null>(null)
const msgError = ref<TurnError | null>(null)

async function open(id: string) {
  selected.value = id
  msgError.value = null
  try {
    const list = await api.listMessages(id)
    if (selected.value === id) msgs.value = list   // 빠르게 다른 대화를 누르면 늦게 온 응답은 버린다
  } catch (e) {
    if (selected.value === id) { msgs.value = []; msgError.value = toTurnError(e) }
  }
}
async function load() {
  loadError.value = null
  try {
    ;[conversations.value, feedback.value, stats.value] = await Promise.all([api.listConversations(), api.listFeedback(), api.feedbackStats()])
    if (conversations.value[0]) await open(conversations.value[0].id)
  } catch (e) {
    loadError.value = toTurnError(e)
  }
}
onMounted(load)
const shownFeedback = computed(() => feedback.value.filter((f) => rating.value === 'all' || f.rating === rating.value))
const fmt = (s: string) => fmtKst(s)
</script>

<template>
  <section class="history" data-testid="scr-04">
    <div class="page-head"><h1>대화 이력·피드백</h1></div>
    <ErrorBox v-if="loadError" :error="loadError" title="이력을 불러오지 못했어요" testid="history-error" retry-testid="history-retry" @retry="load" />
    <div class="history-grid">
      <aside class="conv-list" data-testid="conversation-list">
        <button
          v-for="c in conversations"
          :key="c.id"
          :class="{ on: c.id === selected }"
          :data-testid="`conversation-${c.id}`"
          @click="open(c.id)"
        >
          <strong>{{ c.title ?? '(제목 없음)' }}</strong>
          <span class="muted small">{{ fmt(c.updated_at ?? c.created_at) }}<template v-if="c.user_type"> · {{ c.user_type === 'marketer' ? '마케터' : '고객' }}</template></span>
        </button>
      </aside>
      <div class="conv-detail" data-testid="conversation-detail">
        <ErrorBox v-if="msgError" :error="msgError" title="메시지를 불러오지 못했어요" testid="history-msg-error" retry-testid="history-msg-retry" @retry="selected && open(selected)" />
        <div v-for="m in msgs" :key="m.id" class="bubble" :class="m.role === 'user' ? 'user' : 'bot'" data-testid="history-message">
          {{ m.content }}
          <span v-if="m.role === 'assistant'" class="muted small"> · {{ m.intent }} {{ m.rating === 'up' ? '👍' : m.rating === 'down' ? '👎' : '' }}</span>
          <CitationChips v-if="m.citations?.length" :citations="m.citations" testid="history-citation-list" include-products />
        </div>
      </div>
    </div>

    <div class="fb-grid">
      <div data-testid="feedback-table">
        <div class="table-head">
          <h2>피드백</h2>
          <select v-model="rating" aria-label="피드백 평가 필터" data-testid="feedback-filter">
            <option value="all">전체</option><option value="up">👍</option><option value="down">👎</option>
          </select>
        </div>
        <table>
          <thead><tr><th>시각</th><th>시나리오</th><th>평가</th><th>답변 앞부분</th></tr></thead>
          <tbody>
            <tr v-for="f in shownFeedback" :key="f.id" :data-testid="`feedback-row-${f.id}`">
              <td>{{ fmt(f.created_at) }}</td><td>{{ f.intent }}</td><td>{{ f.rating === 'up' ? '👍' : '👎' }}</td><td>{{ f.message_excerpt }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div data-testid="feedback-stats">
        <h2>시나리오별 👍 비율</h2>
        <table>
          <thead><tr><th>시나리오</th><th>👍</th><th>👎</th><th>비율</th></tr></thead>
          <tbody>
            <tr v-for="s in stats" :key="s.intent" :data-testid="`stat-${s.intent}`">
              <td>{{ s.intent }}</td><td>{{ s.up }}</td><td>{{ s.down }}</td><td>{{ Math.round(s.up_ratio * 100) }}%</td>
            </tr>
          </tbody>
        </table>
        <p class="muted small">표본이 적으면 참고 지표로만 봅니다(정본 NFR·서비스정의 §5).</p>
      </div>
    </div>
  </section>
</template>
