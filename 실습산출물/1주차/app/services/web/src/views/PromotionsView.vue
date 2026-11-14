<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api, MOCK } from '@/api/client'
import { TODAY, promoStatus } from '@/mocks/server'
import type { Product, Promotion } from '@/api/types'

// 실연동에서는 서버가 준 active(진행 중)를 쓰고, 종료/예정 구분만 기준일로 계산한다. 목업은 기준일(TODAY)로 모두 계산.
const statusOf = (p: Promotion) => (!MOCK && p.active ? 'active' : promoStatus(p))
import categories from '@seed/categories.json'

// SCR-02 프로모션 목록 — FR-04·05·06, GET /api/catalog/promotions
const promos = ref<Promotion[]>([])
const products = ref<Product[]>([])
const channel = ref<'all' | 'online' | 'store'>('all')
const status = ref<'all' | 'active' | 'ended' | 'upcoming'>('active')
const LABEL = { active: '진행 중', ended: '종료', upcoming: '예정' } as const
const CH = { online: '온라인', store: '매장', all: '전 채널' } as const

onMounted(async () => {
  ;[promos.value, products.value] = await Promise.all([api.listPromotions(), api.listProducts()])
})
const shown = computed(() =>
  promos.value.filter((p) => (channel.value === 'all' || p.channel === channel.value || p.channel === 'all')
    && (status.value === 'all' || statusOf(p) === status.value)),
)
const catName = (id: string) => (categories as { id: string; name: string }[]).find((c) => c.id === id)?.name ?? id
const prodName = (id: string) => products.value.find((p) => p.id === id)?.name ?? id
const discount = (p: Promotion) => (p.discount_type === 'percent' ? `${p.discount_value}%` : `${p.discount_value.toLocaleString('ko-KR')}원`)
</script>

<template>
  <section class="promos" data-testid="scr-02">
    <div class="page-head">
      <h1>프로모션</h1>
      <span class="muted">기준일 {{ MOCK ? TODAY : '오늘' }} (KST)</span>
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
      <p v-if="!shown.length" class="muted" data-testid="promo-empty">조건에 맞는 프로모션이 없어요.</p>
    </div>
  </section>
</template>
