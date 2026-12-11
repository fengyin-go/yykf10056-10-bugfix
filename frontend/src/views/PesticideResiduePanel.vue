<template>
  <section class="residue-panel" data-testid="pesticide-residue-panel">
    <header class="panel-head">
      <div>
        <h3>药残检查匹配回执</h3>
        <p class="panel-desc">
          以「同一次施药 + 同一块本田的实际样袋身份」为唯一判定依据；
          空登记号不报错，同药异田结果不替本田通过，等待/撤销候补不算已检测。
        </p>
      </div>
      <div class="head-actions">
        <label class="picker">
          <span>选择施药台账</span>
          <select v-model.number="selectedId" data-testid="receipt-ledger-picker">
            <option v-for="row in ledgers" :key="row.id" :value="row.id">
              #{{ row.id }} {{ row.田块编号 || '未填田块' }} · {{ row.登记编号 || '无登记编号' }}
            </option>
          </select>
        </label>
        <button class="btn small" type="button" data-testid="residue-refresh" @click="load">
          刷新回执
        </button>
      </div>
    </header>

    <p v-if="error" class="error-text">{{ error }}</p>

    <template v-if="receipt">
      <article class="receipt-card">
        <div class="receipt-grid">
          <div><span>回执类型</span><strong>{{ receipt.receipt_type }}</strong></div>
          <div><span>原施药编号</span><strong>{{ receipt.application_no }}</strong></div>
          <div>
            <span>登记编号</span>
            <strong>
              {{ receipt.registration_no || '（无登记编号，凭真实来路识别）' }}
              <em v-if="receipt.registration_missing" class="warn">空号</em>
            </strong>
          </div>
          <div><span>采样本田</span><strong>{{ receipt.field_code }}</strong></div>
          <div><span>施药日期</span><strong>{{ receipt.spray_date }}</strong></div>
          <div><span>药剂名称</span><strong>{{ receipt.pesticide_name }}</strong></div>
          <div class="span-2">
            <span>建议检测项</span><strong>{{ receipt.check_items.join('、') }}</strong>
          </div>
        </div>
        <p class="receipt-message" :data-testid="`receipt-message-${rowId}`">{{ receipt.message }}</p>
        <dl class="receipt-flags">
          <dt>是否已实际检测</dt>
          <dd :class="receipt.already_checked ? 'ok' : 'warn'">
            {{ receipt.already_checked ? '已开测/出结果' : '未实际检测' }}
          </dd>
          <dt>等待受理候补</dt><dd>{{ receipt.waiting_request_count }} 个</dd>
          <dt>实际采用样袋</dt>
          <dd>{{ receipt.qualified_bag ? receipt.qualified_bag.sample_code : '暂无（尚无样袋取得资格）' }}</dd>
        </dl>
      </article>

      <div class="bag-columns">
        <article class="bag-col">
          <h4>本田实际样袋（{{ receipt.field_code }}）</h4>
          <table class="bag-table">
            <thead>
              <tr><th>样袋编号</th><th>身份</th><th>实物身份</th><th>状态</th><th>请求</th></tr>
            </thead>
            <tbody>
              <tr v-for="bag in receipt.home_sample_bags" :key="bag.id">
                <td>{{ bag.sample_code }}</td>
                <td>{{ bag.bag_role === 'original' ? '原样' : '补检' }}</td>
                <td class="mono">{{ bag.physical_id }}</td>
                <td>{{ bag.bag_status }}</td>
                <td>{{ formatRequests(bag) }}</td>
              </tr>
              <tr v-if="!receipt.home_sample_bags.length">
                <td colspan="5" class="empty-state">本田暂无送检样袋，可凭原施药单送检</td>
              </tr>
            </tbody>
          </table>
        </article>

        <article class="bag-col">
          <h4>同药异田样袋（仅对照，不能替本田通过）</h4>
          <table class="bag-table">
            <thead>
              <tr><th>样袋编号</th><th>田块</th><th>状态</th><th>结果凭据</th></tr>
            </thead>
            <tbody>
              <tr v-for="bag in receipt.other_field_bags" :key="`${bag.pesticide_id}-${bag.id}`">
                <td>{{ bag.sample_code }}</td>
                <td>{{ bag.field_code }}</td>
                <td>{{ bag.bag_status }}</td>
                <td>{{ bag.result_ref ? String(bag.result_ref.result ?? '已出结果') : '—' }}</td>
              </tr>
              <tr v-if="!receipt.other_field_bags.length">
                <td colspan="4" class="empty-state">无同药异田样袋</td>
              </tr>
            </tbody>
          </table>
        </article>
      </div>

      <div class="panel-actions">
        <button class="btn" type="button" data-testid="open-submit-bag" @click="showSubmit = true">
          凭原施药单送检样袋
        </button>
        <button
          class="btn"
          type="button"
          data-testid="resume-recheck"
          :disabled="!hasWaiting"
          @click="onResume"
        >
          复检中断后凭原请求恢复受理
        </button>
      </div>
    </template>

    <div v-if="showSubmit" class="modal-backdrop" data-testid="submit-bag-modal">
      <form class="modal" @submit.prevent="onSubmit">
        <h3>凭原施药单送检样袋</h3>
        <p class="panel-desc">原施药单：{{ receipt?.application_no }} · 本田：{{ receipt?.field_code }}</p>
        <label class="create-field">
          <span>样袋编号（空登记号旧样可只填样袋号）</span>
          <input v-model="submitForm.sample_code" data-testid="submit-sample-code" required />
        </label>
        <label class="create-field">
          <span>样袋身份</span>
          <select v-model="submitForm.bag_role" data-testid="submit-bag-role">
            <option value="original">原样</option>
            <option value="supplement">同次施药补检样袋</option>
          </select>
        </label>
        <label class="create-field">
          <span>经办人</span>
          <input v-model="submitForm.operator" data-testid="submit-operator" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showSubmit = false">取消</button>
          <button class="btn primary" type="submit" :disabled="busy">{{ busy ? '提交中…' : '确认送检' }}</button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import {
  fetchResidueReceipt,
  resumeResidueRecheck,
  submitResidueSample,
  type ResidueBag,
  type ResidueReceipt,
} from '@/api/backend-service'

type LedgerRow = { id: number; [field: string]: string | number | boolean }

const props = defineProps<{ rowId: number; ledgers: LedgerRow[] }>()
const emit = defineEmits<{ (event: 'ledger-changed'): void }>()

const receipt = ref<ResidueReceipt | null>(null)
const error = ref('')
const busy = ref(false)
const showSubmit = ref(false)
const selectedId = ref(props.rowId)
const submitForm = ref<{ sample_code: string; bag_role: 'original' | 'supplement'; operator: string }>({
  sample_code: '',
  bag_role: 'original',
  operator: '',
})

const ledgers = computed(() => props.ledgers)
const hasWaiting = computed(() => (receipt.value?.waiting_request_count ?? 0) > 0)

function formatRequests(bag: ResidueBag): string {
  if (!bag.requests.length) return '—'
  return bag.requests.map((req) => req.request_status).join('、')
}

async function load() {
  error.value = ''
  try {
    receipt.value = await fetchResidueReceipt(selectedId.value)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '药残回执加载失败'
  }
}

async function onSubmit() {
  busy.value = true
  error.value = ''
  try {
    await submitResidueSample(selectedId.value, { ...submitForm.value })
    showSubmit.value = false
    submitForm.value = { sample_code: '', bag_role: 'original', operator: '' }
    await load()
    emit('ledger-changed')
  } catch (err) {
    error.value = err instanceof Error ? err.message : '送检失败'
  } finally {
    busy.value = false
  }
}

async function onResume() {
  busy.value = true
  error.value = ''
  try {
    if (!receipt.value) return
    await resumeResidueRecheck(selectedId.value, receipt.value.field_code)
    await load()
    emit('ledger-changed')
  } catch (err) {
    error.value = err instanceof Error ? err.message : '恢复受理失败'
  } finally {
    busy.value = false
  }
}

watch(() => props.rowId, (id) => { selectedId.value = id })
watch(selectedId, load)
onMounted(load)
</script>

<style scoped>
.residue-panel {
  margin-top: 18px;
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
}
.panel-head { display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; }
.panel-head h3 { margin: 0 0 4px; }
.head-actions { display: flex; gap: 8px; align-items: flex-end; flex-shrink: 0; }
.picker span { display: block; font-size: 12px; color: var(--muted); margin-bottom: 4px; }
.picker select { border: 1px solid #9eafa4; border-radius: 6px; padding: 6px 8px; font: inherit; }
.panel-desc { color: var(--muted); font-size: 12px; margin: 0; }
.btn.small { min-height: 32px; padding: 4px 10px; font-size: 12px; }
.receipt-card { border: 1px solid var(--border); border-radius: 8px; padding: 14px; margin: 12px 0; }
.receipt-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; }
.receipt-grid span { display: block; font-size: 12px; color: var(--muted); }
.receipt-grid .span-2 { grid-column: span 2; }
.warn { color: #b45309; font-style: normal; font-size: 12px; margin-left: 6px; }
.receipt-message { background: #f4f8f5; border-radius: 6px; padding: 8px 10px; font-size: 13px; margin: 12px 0; }
.receipt-flags { display: grid; grid-template-columns: auto 1fr auto 1fr auto 1fr; gap: 6px 10px; margin: 0; font-size: 13px; }
.receipt-flags dt { color: var(--muted); }
.receipt-flags dd { margin: 0; }
.receipt-flags .ok { color: #15803d; }
.receipt-flags .warn { color: #b45309; margin: 0; }
.bag-columns { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
@media (max-width: 900px) { .bag-columns { grid-template-columns: 1fr; } }
.bag-col h4 { margin: 0 0 8px; font-size: 13px; }
.bag-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.bag-table th, .bag-table td { border: 1px solid var(--border); padding: 6px 8px; text-align: left; }
.bag-table th { background: #e6ede7; }
.mono { font-family: 'IBM Plex Mono', monospace; }
.panel-actions { display: flex; gap: 10px; margin-top: 14px; flex-wrap: wrap; }
.create-field select { width: 100%; border: 1px solid #9eafa4; border-radius: 6px; padding: 8px; }
</style>
