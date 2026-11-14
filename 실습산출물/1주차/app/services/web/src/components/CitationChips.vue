<script setup lang="ts">
import { computed } from 'vue'
import type { Citation } from '@/api/types'

// 출처 칩(FR-14, AC-FR09-2·AC-FR14-1) — chat.yaml Citation.kind 6종. 근거 ID 와 제목을 항상 함께 보여 준다.
// 상품(card 있음)은 화면이 카드로 따로 그리므로 includeProducts=false 면 칩에서 뺀다(card 없는 상품 근거는 칩으로 남김).
const props = withDefaults(defineProps<{ citations: Citation[]; testid: string; includeProducts?: boolean }>(), { includeProducts: false })

const KIND: Record<Citation['kind'], string> = {
  product: '상품', promotion: '프로모션', policy: '정책', faq: 'FAQ', brand_guide: '브랜드 가이드', graph: '관계',
}
const kindLabel = (k: string) => KIND[k as Citation['kind']] ?? k

/** id 기준 중복 제거(이력 메시지·스트림 재전송 모두 대비), 들어온 순서 유지 */
const shown = computed(() => {
  const seen = new Set<string>()
  return props.citations.filter((c) => {
    if (!c?.id || seen.has(c.id)) return false
    seen.add(c.id)
    return props.includeProducts || !(c.kind === 'product' && c.card)
  })
})
const pathText = (c: Citation) => (c.path ?? []).filter(Boolean).join(' → ')
const tip = (c: Citation) => [c.source, c.snippet, pathText(c)].filter(Boolean).join('\n') || undefined
</script>

<template>
  <div v-if="shown.length" class="chips" :data-testid="testid">
    <span
      v-for="c in shown"
      :key="c.id"
      class="chip"
      :class="`k-${c.kind}`"
      :title="tip(c)"
      data-testid="citation-chip"
      :data-citation-id="c.id"
      :data-kind="c.kind"
    >
      <span class="ck">{{ kindLabel(c.kind) }}</span>
      <span class="cid" data-testid="citation-id">{{ c.id }}</span>
      <span class="ct" data-testid="citation-title">{{ c.title }}</span>
      <span v-if="pathText(c)" class="cp" data-testid="citation-path">{{ pathText(c) }}</span>
    </span>
  </div>
</template>
