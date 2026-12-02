<template>
  <section class="page" data-module="counter">
    <header class="page-head">
      <div>
        <h2>柜台工器具领用</h2>
        <p class="page-desc">
          柜台当面签出凭据并登记实际签收；凭据可脱离工作台独立回查，终端掉电恢复后凭实际签收继续办理。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-counter-sign" type="button" @click="openSign">
          签出领用凭据
        </button>
        <button class="btn" type="button" @click="reload">刷新凭据</button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">凭据总数</span>
        <strong class="stat-value">{{ rows.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待实际交出</span>
        <strong class="stat-value">{{ rows.filter((r) => r.status === '已签出').length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已实际交出</span>
        <strong class="stat-value">{{ rows.filter((r) => r.status === '已交出' || r.status === '已交回').length }}</strong>
      </article>
    </div>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in columns" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>柜台办理</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`slip-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in columns" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-if="row.status === '已签出'"
              class="link"
              type="button"
              :data-testid="`handover-${row.id}`"
              @click="handOver(Number(row.id))"
            >
              实际交出并签收
            </button>
            <span v-else class="page-desc">—</span>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="columns.length + 2" class="empty-state">暂无柜台凭据，可先签出一张领用凭据</td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showSign" class="modal-backdrop" data-testid="counter-sign-modal">
      <form class="modal" @submit.prevent="submitSign">
        <h3>柜台签出领用凭据</h3>
        <label v-for="field in signFields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="signValues[field]" :data-testid="`sign-${field}`" :required="requiredSignFields.includes(field)" />
        </label>
        <p class="page-desc">可凭工作台已留的「放行凭据」签出；放行凭据为空时按「关联维修」的原确认独立签出。</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="showSign = false">取消</button>
          <button class="btn primary" data-testid="submit-counter-sign" type="submit" :disabled="submitting">
            {{ submitting ? '提交中…' : '确认签出' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ rows.length }} 张柜台凭据</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { handOverCounter, listCounterSlips, signOutCounter } from '@/api/counter-service'
import type { EntryRow } from '@/data/types'

const columns = ['柜台凭据', '关联领用单', '关联维修', '工器具套号', '班组', '领班', '放行凭据', '签出时间', '交出时间', '状态备注']
const signFields = ['柜台凭据', '工器具套号', '班组', '领班', '放行凭据', '关联维修', '状态备注']
const requiredSignFields = ['柜台凭据', '工器具套号', '班组']

const rows = ref<EntryRow[]>([])
const errorMessage = ref('')
const showSign = ref(false)
const submitting = ref(false)
const signValues = ref<Record<string, string>>({})

function openSign() {
  signValues.value = Object.fromEntries(signFields.map((field) => [field, '']))
  errorMessage.value = ''
  showSign.value = true
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listCounterSlips()
    rows.value = payload.items
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '柜台凭据读取失败'
  }
}

async function submitSign() {
  submitting.value = true
  errorMessage.value = ''
  try {
    const maintenance = signValues.value['关联维修']?.trim()
    const result = await signOutCounter({
      柜台凭据: signValues.value['柜台凭据'].trim(),
      工器具套号: signValues.value['工器具套号'].trim(),
      班组: signValues.value['班组'].trim(),
      领班: signValues.value['领班']?.trim() || undefined,
      放行凭据: signValues.value['放行凭据']?.trim() || undefined,
      关联维修: maintenance ? Number(maintenance) : undefined,
      状态备注: signValues.value['状态备注']?.trim() || undefined,
    })
    if (!result.ok) throw new Error(result.message)
    showSign.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '柜台签出失败'
  } finally {
    submitting.value = false
  }
}

async function handOver(slipId: number) {
  errorMessage.value = ''
  try {
    const result = await handOverCounter(slipId)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '实际交出失败'
  }
}

onMounted(reload)
</script>
