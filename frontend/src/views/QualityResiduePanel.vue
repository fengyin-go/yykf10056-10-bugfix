<template>
  <section class="residue-panel" data-testid="quality-residue-panel">
    <header class="panel-head">
      <div>
        <h3>检测工作台 · 实际样袋资格</h3>
        <p class="panel-desc">
          与植保入口共用同一份实际样袋身份；同一检验轮次只允许一只本田样袋实际开测，
          同药异田结果不替本田通过，未获资格的样袋保留等待/撤销原请求可查。
        </p>
      </div>
      <button class="btn small" type="button" data-testid="bags-refresh" @click="load">刷新样袋</button>
    </header>

    <p v-if="error" class="error-text">{{ error }}</p>
    <p class="waiting-tip" v-if="waitingCount > 0">待受理候补请求：{{ waitingCount }} 个</p>

    <div class="table-scroll">
      <table class="data-table bag-table">
        <thead>
          <tr>
            <th>样袋编号</th>
            <th>实物身份</th>
            <th>原施药编号</th>
            <th>田块</th>
            <th>身份</th>
            <th>样袋状态</th>
            <th>请求留痕</th>
            <th>检测员操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="bag in bags" :key="bag.id" :data-testid="`bag-row-${bag.id}`">
            <td>{{ bag.sample_code }}</td>
            <td class="mono">{{ bag.physical_id }}</td>
            <td>{{ bag.application_no }}</td>
            <td>{{ bag.field_code }}</td>
            <td>{{ bag.bag_role === 'original' ? '原样' : '补检' }}</td>
            <td>
              {{ bag.bag_status }}
              <em v-if="bag.result_ref" class="done">· 已出结果</em>
            </td>
            <td>{{ formatRequests(bag) }}</td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="`start-${bag.id}`" @click="onStart(bag)">
                尝试开测
              </button>
              <button
                v-if="bag.bag_role === 'original' && isActive(bag)"
                class="link" type="button" :data-testid="`verify-${bag.id}`" @click="onVerify(bag)"
              >
                核对实物身份
              </button>
              <button
                v-if="bag.bag_role === 'original' && bag.bag_status === '已受理'"
                class="link" type="button" :data-testid="`revoke-${bag.id}`" @click="onRevoke(bag)"
              >
                撤销资格
              </button>
              <button
                v-if="bag.bag_role === 'supplement'"
                class="link" type="button" :data-testid="`accept-${bag.id}`" @click="onAccept(bag)"
              >
                改派本检验
              </button>
              <button class="link" type="button" :data-testid="`renumber-${bag.id}`" @click="openRenumber(bag)">
                改号
              </button>
              <button class="link" type="button" :data-testid="`trace-${bag.id}`" @click="onTrace(bag)">
                追查
              </button>
            </td>
          </tr>
          <tr v-if="!bags.length">
            <td colspan="8" class="empty-state">暂无实际样袋，请先在植保记录凭原施药单送检</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="renumberTarget" class="modal-backdrop" data-testid="renumber-modal">
      <form class="modal" @submit.prevent="onRenumber">
        <h3>用原送检单提交改号</h3>
        <p class="panel-desc">
          样袋 {{ renumberTarget.sample_code }} · 实物身份 {{ renumberTarget.physical_id }}（改号不变）
        </p>
        <label class="create-field">
          <span>新样袋编号</span>
          <input v-model="newCode" data-testid="renumber-input" required />
        </label>
        <label class="create-field">
          <span>经办人</span>
          <input v-model="operator" data-testid="renumber-operator" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="renumberTarget = null">取消</button>
          <button class="btn primary" type="submit" :disabled="busy">{{ busy ? '提交中…' : '确认改号' }}</button>
        </div>
      </form>
    </div>

    <div v-if="trace" class="trace-box" data-testid="trace-box">
      <header>
        <h4>样袋身份追查：{{ trace.bag?.sample_code }}</h4>
        <button class="btn small" type="button" @click="trace = null">关闭</button>
      </header>
      <dl>
        <dt>实物身份</dt><dd class="mono">{{ trace.physical_id }}</dd>
        <dt>原施药编号</dt><dd>{{ trace.origin?.application_no }}</dd>
        <dt>来源田块</dt><dd>{{ trace.origin?.field_code }}（{{ trace.origin?.pesticide_name }} · {{ trace.origin?.spray_date }}）</dd>
        <dt>改号历史</dt>
        <dd>
          <span v-if="!trace.code_history?.length">无</span>
          <ol v-else class="history-list">
            <li v-for="(item, idx) in trace.code_history" :key="idx">
              {{ item.from }} → {{ item.to }}<em v-if="item.operator">（{{ item.operator }}）</em>
            </li>
          </ol>
        </dd>
        <dt>历史检测凭据</dt>
        <dd v-if="trace.result_ref">
          编号 {{ trace.result_ref.sample_code }} · 结果 {{ trace.result_ref.result }}
          · 检测员 {{ trace.result_ref.inspector }} · 实物身份 {{ trace.result_ref.physical_id }}
        </dd>
        <dd v-else>尚未实际出结果</dd>
      </dl>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  acceptResidueRecheck,
  fetchResidueBags,
  renumberResidueBag,
  revokeResidueBag,
  startResidueTest,
  traceResidueBag,
  verifyResidueIdentity,
  type ResidueBag,
} from '@/api/backend-service'

type TraceView = {
  bag: ResidueBag
  physical_id: string
  origin: {
    pesticide_id: number
    application_no: string
    field_code: string
    spray_date?: string
    pesticide_name?: string
  }
  code_history: Array<{ from: string; to: string; operator?: string }>
  result_ref: {
    physical_id: string
    sample_code: string
    result: string
    inspector?: string
  } | null
  requests: ResidueBag['requests']
}

const emit = defineEmits<{ (event: 'ledger-changed'): void }>()

const bags = ref<ResidueBag[]>([])
const waitingCount = ref(0)
const error = ref('')
const busy = ref(false)
const renumberTarget = ref<ResidueBag | null>(null)
const newCode = ref('')
const operator = ref('检测岗孙九')
const trace = ref<TraceView | null>(null)

const ACTIVE_STATES = new Set(['已受理', '实际开测中', '已出结果'])
const isActive = (bag: ResidueBag) => ACTIVE_STATES.has(bag.bag_status)

function formatRequests(bag: ResidueBag): string {
  if (!bag.requests.length) return '—'
  return bag.requests.map((req) => `${req.request_type}:${req.request_status}`).join('、')
}

async function load() {
  error.value = ''
  try {
    const data = await fetchResidueBags()
    bags.value = data.bags
    waitingCount.value = data.waiting_count
  } catch (err) {
    error.value = err instanceof Error ? err.message : '样袋列表加载失败'
  }
}

async function guard(fn: () => Promise<unknown>) {
  busy.value = true
  error.value = ''
  try {
    await fn()
    await load()
    emit('ledger-changed')
  } catch (err) {
    error.value = err instanceof Error ? err.message : '操作失败'
  } finally {
    busy.value = false
  }
}

function onStart(bag: ResidueBag) {
  // 只负责「实际开测」；出结果沿用同一实物身份，由后端凭据绑定，改号也能追查。
  return guard(() => startResidueTest(bag.id, operator.value || '检测员'))
}

function onVerify(bag: ResidueBag) {
  return guard(() => verifyResidueIdentity(bag.id, operator.value))
}

function onRevoke(bag: ResidueBag) {
  return guard(() => revokeResidueBag(bag.id, operator.value))
}

function onAccept(bag: ResidueBag) {
  return guard(() => acceptResidueRecheck(bag.id, operator.value))
}

function openRenumber(bag: ResidueBag) {
  renumberTarget.value = bag
  newCode.value = bag.sample_code
}

function onRenumber() {
  if (!renumberTarget.value) return
  const target = renumberTarget.value
  return guard(async () => {
    await renumberResidueBag(target.id, newCode.value, operator.value)
    renumberTarget.value = null
  })
}

async function onTrace(bag: ResidueBag) {
  try {
    trace.value = (await traceResidueBag(bag.id)) as unknown as TraceView
  } catch (err) {
    error.value = err instanceof Error ? err.message : '追查失败'
  }
}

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
.panel-desc { color: var(--muted); font-size: 12px; margin: 0; }
.btn.small { min-height: 32px; padding: 4px 10px; font-size: 12px; }
.waiting-tip { color: #b45309; font-size: 13px; }
.bag-table { font-size: 12px; }
.mono { font-family: 'IBM Plex Mono', monospace; }
.done { color: #15803d; font-style: normal; margin-left: 4px; }
.create-field input { width: 100%; border: 1px solid #9eafa4; border-radius: 6px; padding: 8px; }
.trace-box { margin-top: 16px; border: 1px solid var(--border); border-radius: 8px; padding: 14px; background: #fafbfc; }
.trace-box header { display: flex; justify-content: space-between; align-items: center; }
.trace-box dl { display: grid; grid-template-columns: 110px 1fr; gap: 8px 12px; margin: 10px 0 0; font-size: 13px; }
.trace-box dt { color: var(--muted); }
.trace-box dd { margin: 0; }
.history-list { margin: 0; padding-left: 18px; }
</style>
