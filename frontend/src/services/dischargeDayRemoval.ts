import { apiRequest, ensureCSRF } from './apiClient'

export interface DischargeDayRemovalRecord {
  name?: string | null
  admission: string
  remove_day: number
  reason: string
  applied: number
  result: string
}

export async function fetchDischargeDayRemoval(admission: string): Promise<DischargeDayRemovalRecord> {
  const params = new URLSearchParams()
  params.set('admission', admission)
  return apiRequest<DischargeDayRemovalRecord>(
    `/api/method/healthcare.api.discharge_day_removal.get_discharge_day_removal?${params.toString()}`,
  )
}

export async function saveDischargeDayRemoval(
  admission: string,
  removeDay: boolean,
  reason: string,
): Promise<DischargeDayRemovalRecord> {
  const csrf = await ensureCSRF()
  return apiRequest<DischargeDayRemovalRecord>(
    '/api/method/healthcare.api.discharge_day_removal.save_discharge_day_removal',
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(csrf ? { 'X-Frappe-CSRF-Token': csrf } : {}),
      },
      body: JSON.stringify({
        admission,
        remove_day: removeDay ? 1 : 0,
        reason,
      }),
    },
  )
}
