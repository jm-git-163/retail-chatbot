<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api } from '@/api/client'
import { useAppStore } from '@/stores/app'
import { useStudioStore } from '@/stores/chat'
import type { Channel, Length, Product } from '@/api/types'
import CitationChips from '@/components/CitationChips.vue'
import ErrorBox from '@/components/ErrorBox.vue'
import { toTurnError } from '@/stores/chat'
import type { TurnError } from '@/api/types'

// SCR-03 마케터 홍보 문구 스튜디오 — FR-09·10·11·19, AC-FR09-2(근거 ID)·10-2·11-1·11-2(제외 사실 표시)·13-3(재시도)
// 스튜디오 대화 상태는 채팅(SCR-01)과 분리된 스토어를 쓴다.
const app = useAppStore()
const studio = useStudioStore()
const products = ref<Product[]>([])
const productId = ref('P-1023')
const channel = ref<Channel>('instagram')
const tone = ref('산뜻')
const length = ref<Length>('short')
const extra = ref('11월 온라인 할인 강조')

const loadError = ref<TurnError | null>(null)
async function load() {
  loadError.value = null
  try { products.value = await api.listProducts() } catch (e) { loadError.value = toTurnError(e) }
}
onMounted(load)
const marketer = computed(() => app.userType === 'marketer')
const banner = computed(() => channel.value === 'web_banner')
const last = computed(() => [...studio.turns].reverse().find((t) => t.role === 'assistant'))
const STATUS = { ok: '통과', regenerated: '재생성 후 통과', excluded: '제외' } as const
const statusOf = (n: number) => last.value?.variantStatus.find((v) => v.variant === n)

async function generate() {
  studio.reset()
  const p = products.value.find((x) => x.id === productId.value)
  await studio.send(`${p?.name ?? productId.value}(${productId.value}) 홍보 문구 3안. ${extra.value}`, {
    channel: channel.value, tone: tone.value, length: banner.value ? undefined : length.value,
  })
}
</script>

<template>
  <section class="studio" data-testid="scr-03">
    <div class="page-head">
      <h1>홍보 문구 스튜디오</h1>
      <span class="agent-chip" :class="{ live: studio.agentLabel }" role="status" data-testid="agent-chip" :data-node="studio.agentNode || undefined" :title="studio.agentNode || undefined">{{ studio.agentLabel || '대기 중' }}</span>
      <button v-if="studio.busy" class="ghost" data-testid="studio-stop" @click="studio.stop()">중단</button>
    </div>
    <ErrorBox v-if="loadError" :error="loadError" title="상품 목록을 불러오지 못했어요" testid="studio-load-error" retry-testid="studio-load-retry" @retry="load" />

    <div v-if="!marketer" class="notice" data-testid="mode-required">
      홍보 문구 생성은 마케터 모드에서만 쓸 수 있어요.
      <button data-testid="switch-marketer" @click="app.userType = 'marketer'">마케터 모드로 전환</button>
    </div>

    <form class="studio-form" data-testid="studio-form" @submit.prevent="generate">
      <label>상품
        <select v-model="productId" data-testid="studio-product">
          <option v-for="p in products" :key="p.id" :value="p.id">{{ p.id }} {{ p.name }}</option>
        </select>
      </label>
      <fieldset data-testid="studio-channel">
        <legend>채널</legend>
        <label><input v-model="channel" type="radio" value="instagram" data-testid="channel-instagram" /> 인스타그램 캡션</label>
        <label><input v-model="channel" type="radio" value="web_banner" data-testid="channel-web_banner" /> 웹 배너(30자)</label>
      </fieldset>
      <label>톤
        <select v-model="tone" data-testid="studio-tone"><option>기본</option><option>산뜻</option><option>차분</option></select>
      </label>
      <label>길이
        <select v-model="length" :disabled="banner" data-testid="studio-length">
          <option value="short">짧게(40자 이내)</option><option value="medium">보통(41~90자)</option><option value="long">길게(91~150자)</option>
        </select>
        <span v-if="banner" class="muted small" data-testid="length-note">배너는 채널 규격 30자가 우선해요</span>
      </label>
      <label class="wide">요청 메모 <input v-model="extra" data-testid="studio-note" /></label>
      <button type="submit" :disabled="!marketer || studio.busy" data-testid="studio-generate">3안 생성</button>
    </form>

    <ErrorBox v-if="last?.error" :error="last.error" title="문구를 만들지 못했어요" testid="studio-error" retry-testid="studio-retry" @retry="studio.retry(last)" />

    <div class="variants" aria-live="polite" data-testid="variant-board">
      <article v-for="n in 3" :key="n" class="variant" :class="statusOf(n)?.status" :data-testid="`variant-${n}`">
        <header>
          <strong>안 {{ n }}</strong>
          <span v-if="statusOf(n)" class="badge" :class="statusOf(n)!.status" :data-testid="`variant-${n}-status`">{{ STATUS[statusOf(n)!.status] }}</span>
        </header>
        <p v-if="statusOf(n)?.status === 'excluded'" class="excluded" :data-testid="`variant-${n}-reason`">⚠ {{ statusOf(n)!.reason }}</p>
        <p v-else class="copy" :data-testid="`variant-${n}-text`">{{ last?.variants[n] ?? '' }}<span v-if="last?.streaming && !statusOf(n)" class="caret" aria-hidden="true">▍</span></p>
        <footer v-if="last?.variants[n]" class="muted small">{{ last.variants[n].length }}자</footer>
      </article>
    </div>

    <div v-if="last?.needsCheck" class="notice" data-testid="studio-needs-check">3안이 모두 규칙을 통과하지 못했어요. 조건을 바꿔 다시 생성해 주세요.</div>
    <ul v-if="last?.warnings.length" class="warnings" data-testid="studio-warnings">
      <li v-for="w in last.warnings" :key="w">{{ w }}</li>
    </ul>

    <CitationChips v-if="last" :citations="last.citations" testid="studio-citation-list" include-products />
  </section>
</template>
