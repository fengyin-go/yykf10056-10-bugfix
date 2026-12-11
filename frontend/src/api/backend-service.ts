import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

/** 跨模块业务 API */
export async function fetchBusinessApi(endpoint: string): Promise<Record<string, unknown>> {
  const response = await request(`/api/business/${endpoint}`)
  if (!response.ok) throw new Error('跨模块数据加载失败')
  return response.json()
}

/** 药残样袋身份与复检流转（植保入口、检测工作台共用同一份实际样袋身份） */
export type ResidueBag = {
  id: number
  physical_id: string
  pesticide_id: number
  application_no: string
  field_code: string
  sample_code: string
  bag_role: 'original' | 'supplement'
  bag_status: string
  qualified: boolean
  inspector?: string
  requests: Array<{ request_id: number; request_type: string; request_status: string; operator?: string }>
  code_history: Array<{ from: string; to: string; operator?: string }>
  result_ref: Record<string, unknown> | null
}

export type ResidueReceipt = {
  ok: boolean
  receipt_type: string
  pesticide_id: number
  application_no: string
  registration_no: string
  registration_missing: boolean
  spray_date: string
  pesticide_name: string
  field_code: string
  check_items: string[]
  identity_basis: Record<string, unknown>
  home_sample_bags: ResidueBag[]
  other_field_bags: ResidueBag[]
  qualified_bag: ResidueBag | null
  already_checked: boolean
  waiting_request_count: number
  message: string
}

async function businessPost<T>(path: string, body: Record<string, unknown> = {}): Promise<T> {
  const response = await request(`/api/business/${path}`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  const payload = await response.json()
  if (!response.ok) {
    throw new Error(payload?.detail ?? '业务操作被拒绝')
  }
  return payload as T
}

/** 植保记录：出具药残检查匹配回执（空登记号也可出具） */
export function fetchResidueReceipt(pesticideId: number): Promise<ResidueReceipt> {
  return fetchBusinessApi(`pesticide-quality/${pesticideId}`) as Promise<ResidueReceipt>
}

/** 植保入口：凭原施药单送检（可送检补检样袋，空登记号旧样同样受理） */
export function submitResidueSample(
  pesticideId: number,
  body: { field_code?: string; sample_code: string; bag_role?: 'original' | 'supplement'; operator?: string },
) {
  return businessPost<{ ok: boolean; message: string; bag: ResidueBag }>(
    `pesticide-quality/${pesticideId}/submit`, body,
  )
}

/** 无登记号旧样：复检答复中断后凭原请求恢复受理 */
export function resumeResidueRecheck(pesticideId: number, fieldCode: string) {
  return businessPost<{ ok: boolean; message: string; bag: ResidueBag }>(
    `pesticide-quality/${pesticideId}/resume-recheck`, { field_code: fieldCode },
  )
}

/** 检测工作台：全部实际样袋及等待受理请求 */
export async function fetchResidueBags(): Promise<{ bags: ResidueBag[]; waiting_count: number }> {
  return fetchBusinessApi('residue-bags') as Promise<{ bags: ResidueBag[]; waiting_count: number }>
}

/** 补检样袋送达：登记候补请求（不实际开测） */
export function requestResidueRecheck(bagId: number, operator = '') {
  return businessPost(`residue-bags/${bagId}/recheck-request`, { operator })
}

/** 路径一：台上核对实物身份，保留原样、收回候补受理 */
export function verifyResidueIdentity(bagId: number, operator = '') {
  return businessPost(`residue-bags/${bagId}/verify-identity`, { operator })
}

/** 路径二前提：核实尚未开测，撤销本轮试验资格 */
export function revokeResidueBag(bagId: number, operator = '') {
  return businessPost(`residue-bags/${bagId}/revoke`, { operator })
}

/** 路径二：同一检验安排改给候补袋 */
export function acceptResidueRecheck(bagId: number, operator = '') {
  return businessPost(`residue-bags/${bagId}/accept-recheck`, { operator })
}

/** 用原送检单提交改号：编号更正不丢失原样身份 */
export function renumberResidueBag(bagId: number, newCode: string, operator = '') {
  return businessPost<{ ok: boolean; message: string; physical_id: string; bag: ResidueBag }>(
    `residue-bags/${bagId}/renumber`, { new_code: newCode, operator },
  )
}

/** 检测员从品质检测尝试开测：一轮本田仅一只样袋能实际开测 */
export function startResidueTest(bagId: number, inspector = '') {
  return businessPost<{ ok: boolean; message: string; bag: ResidueBag }>(
    `residue-bags/${bagId}/start-test`, { inspector },
  )
}

/** 实际出结果：凭据绑定实物身份 */
export function completeResidueTest(bagId: number, result: string, inspector = '') {
  return businessPost(`residue-bags/${bagId}/complete-test`, { result, inspector })
}

/** 报告/待办：追查样袋真实来路、改号历史与做过的检测 */
export async function traceResidueBag(bagId: number): Promise<Record<string, unknown>> {
  return fetchBusinessApi(`residue-bags/${bagId}`)
}

/** 跨模块路由映射：当前页面关联哪些跨模块接口 */
export const CROSS_MODULE_MAP: Record<string, Array<{ label: string; endpoint: string }>> = {
  field: [
    { label: '土壤检测匹配', endpoint: 'field-soil' },
    { label: '灌溉水源匹配', endpoint: 'field-water' },
  ],
  seed: [
    { label: '种植计划关联', endpoint: 'seed-seaplan' },
  ],
  fertilize: [
    { label: '肥力质检建议', endpoint: 'fertilize-quality' },
  ],
  pesticide: [
    { label: '药残检测建议', endpoint: 'pesticide-quality' },
  ],
  harvest: [
    { label: '仓储入库建议', endpoint: 'harvest-storage' },
  ],
  drying: [
    { label: '水分质检建议', endpoint: 'drying-quality' },
  ],
  task: [
    { label: '农机调配匹配', endpoint: 'task-machine' },
  ],
  change: [
    { label: '计划阻塞检查', endpoint: 'change-hold-plan' },
  ],
  progress: [
    { label: '全模块看板', endpoint: 'progress-dashboard' },
  ],
  handover: [
    { label: '未完成项冻结', endpoint: 'handover-freeze' },
    { label: '计划阻塞检查', endpoint: 'change-hold-plan' },
  ],
  seasonplan: [
    { label: '计划阻塞检查', endpoint: 'change-hold-plan' },
    { label: '全模块看板', endpoint: 'progress-dashboard' },
  ],
}
