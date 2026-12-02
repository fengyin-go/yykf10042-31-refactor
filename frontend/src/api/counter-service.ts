import { request } from './client'
import type { ActionResult, EntryRow } from '@/data/types'

/** 柜台领用：签出凭据、实际交出、独立回查，工作台掉电也能凭实际签收继续办。 */

export type CounterSignInput = {
  柜台凭据: string
  工器具套号: string
  班组: string
  领班?: string
  放行凭据?: string
  关联维修?: number
  状态备注?: string
}

export async function listCounterSlips(): Promise<{ items: EntryRow[]; total: number }> {
  const response = await request('/api/counter/slips')
  if (!response.ok) throw new Error('柜台凭据读取失败')
  return await response.json()
}

export async function signOutCounter(input: CounterSignInput): Promise<ActionResult> {
  const response = await request('/api/counter/sign-out', {
    method: 'POST',
    body: JSON.stringify(input),
  })
  return await response.json()
}

export async function handOverCounter(slipId: number): Promise<ActionResult> {
  const response = await request(`/api/counter/slips/${slipId}/hand-over`, { method: 'POST' })
  return await response.json()
}
