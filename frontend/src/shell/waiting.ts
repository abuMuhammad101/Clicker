import { apiGet } from '@/lib/api'

/** Mirrors backend/userstate/waiting.py. */
export interface WaitingGroup {
  app_label: string
  model: string
  label: string
  action: string
  count: number
  records: { id: number; display: string; state: string }[]
}

export function fetchWaiting(): Promise<WaitingGroup[]> {
  return apiGet<{ groups: WaitingGroup[] }>('/waiting/').then((body) => body.groups)
}
