<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api } from '@/api/client'
import { useChatStore } from '@/stores/chat'
import type { Channel, Length, Product } from '@/api/types'

// SCR-03 마케터 홍보 문구 스튜디오 — FR-09·10·11·19, AC-FR10-2·11-1·11-2(제외 사실 표시)
const chat = useChatStore()
const products = ref<Product[]>([])
const productId = ref('P-1023')
const channel = ref<Channel>('instagram')
const tone = ref('산뜻')
const length = ref<Length>('short')
const extra = ref('11월 온라인 할인 강조')

onMounted(async () => { products.value = await api.listProducts() })
const marketer = computed(() => chat.userType === 'marketer')
const last = computed(() => [...chat.turns].reverse().find((t) => t.role === 'assistant'))
const STATUS = { ok: '통과', regenerated: '재생성 후 통과', excluded: '제외' } as const
const statusOf = (n: number) => last.value?.variantStatus.find((v) => v.variant === n)

async function generate() {
  chat.reset()
  const p = products.value.find((x) => x.id === productId.value)
  await chat.send(`${p?.name ?? productId.value}(${productId.value}) 홍보 문구 3안. ${extra.value}`, { channel: channel.value, tone: tone.value, length: length.value })
}
</script>

<template>
  <section class="studio" data-testid="scr-03">
    <div class="page-head">
      <h1>홍보 문구 스튜디오</h1>
      <span class="agent-chip" :class="{ live: chat.agentLabel }" data-testid="agent-chip">{{ chat.agentLabel || '대기 중' }}</span>
    </div>

    <div v-if="!marketer" class="notice" data-testid="mode-required">
      홍보 문구 생성은 마케터 모드에서만 쓸 수 있어요.
      <button data-testid="switch-marketer" @click="chat.userType = 'marketer'">마케터 모드로 전환</button>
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
        <select v-model="length" data-testid="studio-length">
          <option value="short">짧게(40자 이내)</option><option value="medium">보통(41~90자)</option><option value="long">길게(91~150자)</option>
        </select>
      </label>
      <label class="wide">요청 메모 <input v-model="extra" data-testid="studio-note" /></label>
      <button type="submit" :disabled="!marketer || chat.busy" data-testid="studio-generate">3안 생성</button>
    </form>

    <div class="variants" data-testid="variant-board">
      <article v-for="n in 3" :key="n" class="variant" :class="statusOf(n)?.status" :data-testid="`variant-${n}`">
        <header>
          <strong>안 {{ n }}</strong>
          <span v-if="statusOf(n)" class="badge" :class="statusOf(n)!.status" :data-testid="`variant-${n}-status`">{{ STATUS[statusOf(n)!.status] }}</span>
        </header>
        <p v-if="statusOf(n)?.status === 'excluded'" class="excluded" :data-testid="`variant-${n}-reason`">⚠ {{ statusOf(n)!.reason }}</p>
        <p v-else class="copy" :data-testid="`variant-${n}-text`">{{ last?.variants[n] ?? '' }}<span v-if="last?.streaming && !statusOf(n)" class="caret">▍</span></p>
        <footer v-if="last?.variants[n]" class="muted small">{{ last.variants[n].length }}자</footer>
      </article>
    </div>

    <div v-if="last?.citations.length" class="chips" data-testid="studio-citations">
      <span v-for="c in last.citations" :key="c.id" class="chip" :data-testid="`citation-${c.id}`">근거 · {{ c.title }}</span>
    </div>
  </section>
</template>
