<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api, MOCK } from '@/api/client'
import { MOCK_TODAY, promoStatus, todayKst } from '@/utils/promo'
import { toTurnError } from '@/stores/chat'
import ErrorBox from '@/components/ErrorBox.vue'
import type { Category, Product, Promotion, TurnError } from '@/api/types'

// SCR-02 프로모션 목록 — FR-04·05·06, GET /api/catalog/promotions(+ products·categories 로 대상 이름 표시)
// 목업은 기준일(MOCK_TODAY)로 상태를 계산한다. 실연동은 서버 active 를 우선하고, 없으면 오늘(KST)로 계산한다.
// 계약상 실연동 목록은 activeAt(기본 = 지금) 기준 진행 중인 것만 오므로 '종료·예정' 필터는 실연동에서 0건이 정상이다.
const today = MOCK ? MOCK_TODAY : todayKst()
const statusOf = (p: Promotion) => (!MOCK && p.active ? 'active' : promoStatus(p, today))

const promos = ref<Promotion[]>([])
const products = ref<Product[]>([])
const categories = ref<Category[]>([])
const loadError = ref<TurnError | null>(null)
const loading = ref(true)
const channel = ref<'all' | 'online' | 'store'>('all')
const status = ref<'all' | 'active' | 'ended' | 'upcoming'>('active')
const LABEL = { active: '진행 중', ended: '종료', upcoming: '예정' } as const
const CH = { online: '온라인', store: '매장', all: '전 채널' } as const

async function load() {
  loading.value = true
  loadError.value = null
  try {
    // 프로모션이 본문, 상품·카테고리는 이름 표시용 — 이름 조회가 실패해도 ID 로 보여 준다
    const [p, pr, cat] = await Promise.allSettled([api.listPromotions(), api.listProducts(), api.listCategories()])
    if (p.status === 'rejected') throw p.reason
    promos.value = p.value
    products.value = pr.status === 'fulfilled' ? pr.value : []
    categories.value = cat.status === 'fulfilled' ? cat.value : []
  } catch (e) {
    loadError.value = toTurnError(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)
const shown = computed(() =>
  promos.value.filter((p) => (channel.value === 'all' || p.channel === channel.value || p.channel === 'all')
    && (status.value === 'all' || statusOf(p) === status.value)),
)
const catName = (id: string) => categories.value.find((c) => c.id === id)?.name ?? id
const prodName = (id: string) => products.value.find((p) => p.id === id)?.name ?? id
const discount = (p: Promotion) => (p.discount_type === 'percent' ? `${p.discount_value}%` : `${p.discount_value.toLocaleString('ko-KR')}원`)
</script>

<template>
  <section class="promos" data-testid="scr-02">
    <div class="page-head">
      <h1>프로모션</h1>
      <span class="muted">기준일 {{ today }} (KST)</span>
    </div>
    <div class="filters" data-testid="promo-filters">
      <label>채널
        <select v-model="channel" data-testid="promo-filter-channel">
          <option value="all">전체</option><option value="online">온라인</option><option value="store">매장</option>
        </select>
      </label>
      <label>상태
        <select v-model="status" data-testid="promo-filter-status">
          <option value="all">전체</option><option value="active">진행 중</option><option value="ended">종료</option><option value="upcoming">예정</option>
        </select>
      </label>
      <span class="muted" data-testid="promo-count">{{ shown.length }}건</span>
    </div>
    <ErrorBox v-if="loadError" :error="loadError" title="프로모션을 불러오지 못했어요" testid="promo-error" retry-testid="promo-retry" @retry="load" />
    <div class="promo-grid" data-testid="promo-list">
      <article v-for="p in shown" :key="p.id" class="promo" :data-testid="`promo-card-${p.id}`">
        <header>
          <span class="badge" :class="statusOf(p)" data-testid="promo-status">{{ LABEL[statusOf(p)] }}</span>
          <span class="badge ch">{{ CH[p.channel] }}</span>
          <span v-if="p.stackable" class="badge ok">중복 가능</span>
        </header>
        <h2>{{ p.name }}</h2>
        <div class="discount" data-testid="promo-discount">{{ discount(p) }} 할인</div>
        <div class="period">{{ p.starts_on }} ~ {{ p.ends_on }}</div>
        <div class="targets">
          대상: {{ [...(p.category_ids ?? []).map(catName), ...(p.product_ids ?? []).map(prodName)].join(', ') }}
        </div>
        <div class="muted small">{{ p.conditions }} · {{ p.id }}</div>
      </article>
      <p v-if="!shown.length && !loading && !loadError" class="muted" data-testid="promo-empty">조건에 맞는 프로모션이 없어요.</p>
    </div>
  </section>
</template>
