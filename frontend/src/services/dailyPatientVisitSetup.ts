// services/dailyPatientVisit.ts

import { frappeErrorMessage } from '../utils/frappeErrorMessage'

export interface DailyPatientVisitSetupServiceLine {
  name?: string
  session: string
  amount: number
}

export interface DailyPatientVisitSetup {
  name?: string
  patient: string
  patient_name?: string
  file_no?: string
  /** Doctype field name (Healthcare Practitioner link). */
  practioner?: string
  practitioner_name?: string
  posting_date?: string
  creation?: string
  cr_date?: string
  admission?: string
  discharge?: string
  from_date: string
  to_date?: string | null
  time?: string | null
  /** Cost Center / branch for visits and sales orders created from this setup. */
  branch?: string | null
  /** First service session (legacy display). */
  session?: string
  services?: DailyPatientVisitSetupServiceLine[]
  is_active: boolean
  /** Sum of service line amounts. */
  amount: number
  /** Optional success message from API. */
  message?: string
}

export async function createDailyPatientVisitSetup(data: DailyPatientVisitSetup): Promise<DailyPatientVisitSetup> {
  const csrf = (window as any).csrf_token

  const response = await fetch('/api/method/healthcare.api.daily_patient_visit.create_daily_patient_visit_setup', {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      'Accept': 'application/json',
      ...(csrf ? { 'X-Frappe-CSRF-Token': csrf } : {})
    },
    body: JSON.stringify({ data })
  })
  const resData = await response.json()
  if (resData?.exc) {
    throw new Error(frappeErrorMessage(resData, 'Failed to create Daily Auto Visit setup'))
  }
  return resData.message
}

export async function updateDailyPatientVisitSetup(name: string, data: Partial<DailyPatientVisitSetup>): Promise<DailyPatientVisitSetup> {
  const csrf = (window as any).csrf_token
  const response = await fetch('/api/method/healthcare.api.daily_patient_visit.update_daily_patient_visit_setup', {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      'Accept': 'application/json',
      ...(csrf ? { 'X-Frappe-CSRF-Token': csrf } : {})
    },
    body: JSON.stringify({ name, data })
  })
  const resData = await response.json()
  if (resData?.exc) {
    throw new Error(frappeErrorMessage(resData, 'Failed to update Daily Auto Visit setup'))
  }
  return resData.message
}

export async function fetchDailyPatientVisitSetup(name: string): Promise<DailyPatientVisitSetup> {
  const res = await fetch(
    `/api/method/healthcare.api.daily_patient_visit.get_daily_patient_visit_setup?name=${encodeURIComponent(name)}`
  )
  const out = await res.json().catch(() => ({} as Record<string, unknown>))
  if (!res.ok || (out as Record<string, unknown>)?.exc) {
    const msg =
      (out as Record<string, unknown>)?.message ||
      (out as Record<string, unknown>)?.exc ||
      'Failed to load Daily Patient Visit Setup'
    throw new Error(typeof msg === 'string' ? msg : String(msg))
  }
  return (out as Record<string, unknown>).message as DailyPatientVisitSetup
}

export async function fetchDailyPatientVisitSetups(
  patient?: string,
  activeOnly: boolean = false,
  branch?: string
): Promise<DailyPatientVisitSetup[]> {
  const params = new URLSearchParams()
  if (patient) params.append('patient', patient)
  if (activeOnly) params.append('active_only', '1')
  if (branch) params.append('branch', branch)
  const res = await fetch(
    `/api/method/healthcare.api.daily_patient_visit.get_daily_patient_visit_setups?${params.toString()}`
  )
  const out = await res.json().catch(() => ({} as Record<string, unknown>))
  if (!res.ok || (out as Record<string, unknown>)?.exc) {
    const msg =
      (out as Record<string, unknown>)?.message ||
      (out as Record<string, unknown>)?.exc ||
      'Failed to load Daily Patient Visit Setup'
    throw new Error(typeof msg === 'string' ? msg : String(msg))
  }
  return (((out as Record<string, unknown>)?.message as DailyPatientVisitSetup[]) || [])
}

export async function stopDailyPatientVisitSetup(name: string): Promise<void> {
  const csrf = (window as any).csrf_token
  const res = await fetch('/api/method/healthcare.api.daily_patient_visit.stop_daily_patient_visit_setup', {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      ...(csrf ? { 'X-Frappe-CSRF-Token': csrf } : {}),
    },
    body: JSON.stringify({ name }),
  })
  const out = await res.json().catch(() => ({} as Record<string, unknown>))
  if (!res.ok || (out as Record<string, unknown>)?.exc) {
    const msg =
      (out as Record<string, unknown>)?.message ||
      (out as Record<string, unknown>)?.exc ||
      'Failed to stop Daily Patient Visit Setup'
    throw new Error(typeof msg === 'string' ? msg : String(msg))
  }
}

export interface DailyPatientVisitBackfillResult {
  ok: boolean
  from_date: string
  to_date: string
  setups_matched: number
  setups_processed: number
  setups_skipped: number
  visits_created: number
  visits_already_existed: number
  existing_billed: number
  errors: number
}

export async function runDailyPatientVisitsBackfill(args: {
  fromDate: string
  toDate: string
  setupName?: string
  includeStopped?: boolean
}): Promise<DailyPatientVisitBackfillResult> {
  const csrf = (window as any).csrf_token
  const res = await fetch('/api/method/healthcare.api.daily_patient_visit.run_daily_patient_visits_backfill', {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      ...(csrf ? { 'X-Frappe-CSRF-Token': csrf } : {}),
    },
    body: JSON.stringify({
      from_date: args.fromDate,
      to_date: args.toDate,
      setup_name: args.setupName || undefined,
      include_stopped: args.includeStopped ? 1 : 0,
    }),
  })
  const out = await res.json().catch(() => ({} as Record<string, unknown>))
  if (!res.ok || (out as Record<string, unknown>)?.exc) {
    const msg =
      (out as Record<string, unknown>)?.message ||
      (out as Record<string, unknown>)?.exc ||
      'Failed to run Daily Auto Visit backfill'
    throw new Error(typeof msg === 'string' ? msg : String(msg))
  }
  return (out as Record<string, unknown>).message as DailyPatientVisitBackfillResult
}

export interface PatientVisitBranchBackfillPreview {
  candidates: number
  sampled: number
  resolvable_sampled: number
  unresolved_sampled: number
  legacy_skipped: number
  sample: Array<Record<string, unknown>>
}

export interface PatientVisitBranchBackfillStatus {
  processed?: number
  updated?: number
  skip?: number
  skip_has_branch?: number
  skip_legacy?: number
  skip_no_source?: number
  errors?: number
  total_visits?: number
  done?: boolean
  running?: boolean
  error?: string | null
}

export async function previewPatientVisitBranchBackfill(): Promise<PatientVisitBranchBackfillPreview> {
  const res = await fetch(
    '/api/method/healthcare.api.patient_visit_branch.preview_patient_visit_branch_backfill'
  )
  const out = await res.json().catch(() => ({} as Record<string, unknown>))
  if (!res.ok || (out as Record<string, unknown>)?.exc) {
    const msg =
      (out as Record<string, unknown>)?.message ||
      (out as Record<string, unknown>)?.exc ||
      'Failed to preview the branch backfill'
    throw new Error(typeof msg === 'string' ? msg : String(msg))
  }
  return (out as Record<string, unknown>).message as PatientVisitBranchBackfillPreview
}

export async function startPatientVisitBranchBackfill(): Promise<{ ok: boolean; message?: string }> {
  const csrf = (window as any).csrf_token

  const res = await fetch(
    '/api/method/healthcare.api.data_migration_jobs.start_patient_visit_branch_backfill_migration',
    {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
        ...(csrf ? { 'X-Frappe-CSRF-Token': csrf } : {}),
      },
      body: JSON.stringify({}),
    }
  )
  const out = await res.json().catch(() => ({} as Record<string, unknown>))
  if (!res.ok || (out as Record<string, unknown>)?.exc) {
    const msg =
      (out as Record<string, unknown>)?.message ||
      (out as Record<string, unknown>)?.exc ||
      'Failed to start the branch backfill'
    throw new Error(typeof msg === 'string' ? msg : String(msg))
  }
  return (out as Record<string, unknown>).message as { ok: boolean; message?: string }
}

export async function fetchPatientVisitBranchBackfillStatus(): Promise<PatientVisitBranchBackfillStatus> {
  const res = await fetch(
    '/api/method/healthcare.api.data_migration_jobs.get_migration_job_status?job=patient_visit_branch_backfill'
  )
  const out = await res.json().catch(() => ({} as Record<string, unknown>))
  if (!res.ok || (out as Record<string, unknown>)?.exc) {
    const msg =
      (out as Record<string, unknown>)?.message ||
      (out as Record<string, unknown>)?.exc ||
      'Failed to read the branch backfill status'
    throw new Error(typeof msg === 'string' ? msg : String(msg))
  }
  return (out as Record<string, unknown>).message as PatientVisitBranchBackfillStatus
}

export function normalizeSetupServices(setup: Partial<DailyPatientVisitSetup>): DailyPatientVisitSetupServiceLine[] {
  if (setup.services?.length) {
    return setup.services.map((line) => ({
      session: line.session || '',
      amount: Number(line.amount) || 0,
    }))
  }
  if (setup.session || setup.amount) {
    return [{ session: setup.session || '', amount: Number(setup.amount) || 0 }]
  }
  return [{ session: '', amount: 0 }]
}

export interface DailyAutoVisitRow {
  name: string
  patient: string
  patient_name?: string
  file_no?: string
  charge_date?: string
  cost_center?: string
  amount?: number
  status?: string
  /** Patient Visit this record was copied from (old records only). */
  patient_visit?: string
}

export async function fetchDailyAutoVisits(filters: {
  patient?: string
  costCenter?: string
  fromDate?: string
  toDate?: string
  status?: string
  limit: number
  offset: number
}): Promise<{ data: DailyAutoVisitRow[]; total_count: number }> {
  const params = new URLSearchParams({ limit: String(filters.limit), offset: String(filters.offset) })
  if (filters.patient) params.append('patient', filters.patient)
  if (filters.costCenter) params.append('cost_center', filters.costCenter)
  if (filters.fromDate) params.append('from_date', filters.fromDate)
  if (filters.toDate) params.append('to_date', filters.toDate)
  if (filters.status) params.append('status', filters.status)
  const res = await fetch(`/api/method/healthcare.api.daily_patient_visit.get_daily_auto_visits?${params.toString()}`)
  const out = await res.json().catch(() => ({}))
  if (!res.ok || out?.exc) {
    throw new Error(typeof out?.message === 'string' ? out.message : 'Failed to load Daily Auto Visits')
  }
  return { data: out?.message?.data || [], total_count: Number(out?.message?.total_count || 0) }
}
