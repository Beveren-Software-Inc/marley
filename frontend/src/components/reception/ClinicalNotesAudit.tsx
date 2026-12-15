import { useCallback, useRef, useState } from 'react'
import { Eye } from 'lucide-react'
import { ClinicalNoteDetailPanel } from '../clinicalNotes/ClinicalNoteDetailPanel'
import { apiRequest } from '../../services/apiClient'
import { useCareContext } from '../../providers/CareContextProvider'
import { DateFilterInput } from '../ui/DateFilterInput'
import { PaginationControls, DEFAULT_PAGE_SIZE, type PageSize } from '../ui/PaginationControls'
import { toast } from '../../hooks/useToast'
import { useAuth } from '../../providers/AuthProvider'
import { canViewPatient360 } from '../../config/permissions'

type AuditRow = {
  visit: string; file_no: string; patient_name: string; visit_date: string
  visit_type: string; doctor: string; note_status: 'Written' | 'Missing'; notes: string[]
  note_contents: { name: string; text: string }[]
}
type AuditResult = {
  rows: AuditRow[]; summary: { total: number; written: number; missing: number }
  doctors: { name: string; label: string }[]
}

function today() {
  const date = new Date()
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}

export function ClinicalNotesAudit() {
  const { userCostCenter } = useCareContext()
  const { user, loading: authLoading } = useAuth()
  const roles = user?.roles?.length ? user.roles : [user?.role, user?.role_profile_name].filter(Boolean) as string[]
  const allowed = canViewPatient360(roles)
  const [fromDate, setFromDate] = useState(today)
  const [toDate, setToDate] = useState(today)
  const [doctor, setDoctor] = useState('')
  const [doctors, setDoctors] = useState<AuditResult['doctors']>([])
  const [status, setStatus] = useState('')
  const [data, setData] = useState<AuditResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [detail, setDetail] = useState<{ name: string; visit: string } | null>(null)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState<PageSize>(DEFAULT_PAGE_SIZE)
  const revision = useRef(0)
  const invalidate = () => { revision.current += 1; setData(null); setPage(1) }
  const loadNote = useCallback((name: string) => apiRequest<Record<string, unknown>>(
    `/api/method/healthcare.api.clinical_notes_audit.get_patient_360_note?${new URLSearchParams({ name, visit: detail?.visit || '' })}`,
  ), [detail?.visit])

  const run = async () => {
    if (!allowed) return
    if (!fromDate || !toDate || fromDate > toDate) {
      toast.error('Select a valid From Date and To Date')
      return
    }
    const request = ++revision.current
    setLoading(true)
    setData(null)
    try {
      const params = new URLSearchParams({ from_date: fromDate, to_date: toDate })
      if (doctor) params.set('practitioner', doctor)
      if (userCostCenter) params.set('cost_center', userCostCenter)
      const result = await apiRequest<AuditResult>(`/api/method/healthcare.api.clinical_notes_audit.get_clinical_notes_audit?${params}`)
      if (request !== revision.current) return
      setData(result)
      setPage(1)
      if (!doctor) setDoctors(result.doctors)
    } catch (error) {
      if (request === revision.current) toast.error(error instanceof Error ? error.message : 'Failed to load notes audit')
    } finally {
      setLoading(false)
    }
  }

  const rows = (data?.rows || []).filter(row => !status || row.note_status === status)
  const visibleRows = rows.slice((page - 1) * pageSize, page * pageSize)
  const selectedDoctor = doctors.find(item => item.name === doctor)?.label || 'All doctors'
  const inputClass = 'h-[30px] rounded-md border border-slate-300 px-2 py-1 text-[13px] bg-white text-slate-800 font-normal'
  if (authLoading) return <p className="p-4 text-slate-500">Loading…</p>
  if (!allowed) return <p className="p-4 text-slate-500">You do not have permission to view Patient 360.</p>
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <h1 className="mb-4 text-lg font-semibold text-slate-800">Patient 360</h1>
      <div className="flex flex-wrap items-end gap-x-4 gap-y-3 mb-4 px-2 py-2 border-b border-slate-100 bg-slate-50/80 rounded-md">
        <label className="flex flex-col gap-1 text-xs font-medium text-slate-500">From Date
          <DateFilterInput value={fromDate} onChange={e => { setFromDate(e.target.value); invalidate() }} className={inputClass} />
        </label>
        <label className="flex flex-col gap-1 text-xs font-medium text-slate-500">To Date
          <DateFilterInput value={toDate} onChange={e => { setToDate(e.target.value); invalidate() }} className={inputClass} />
        </label>
        <label className="flex flex-col gap-1 text-xs font-medium text-slate-500 max-w-full">Doctor
          <span className="relative inline-grid max-w-full">
            <span aria-hidden="true" className={`${inputClass} invisible whitespace-pre pr-8`}>{selectedDoctor}</span>
            <select value={doctor} onChange={e => { setDoctor(e.target.value); invalidate() }} className={`${inputClass} absolute inset-0 w-full`}>
              <option value="">All doctors</option>
              {doctors.map(item => <option key={item.name} value={item.name}>{item.label}</option>)}
            </select>
          </span>
        </label>
        <label className="flex flex-col gap-1 text-xs font-medium text-slate-500">Note Status
          <select value={status} onChange={e => { setStatus(e.target.value); setPage(1) }} className={inputClass}>
            <option value="">All</option><option>Written</option><option>Missing</option>
          </select>
        </label>
        <button type="button" disabled={loading} onClick={() => void run()} className="h-[30px] rounded-md bg-primary px-4 text-sm font-medium text-white hover:bg-primary/90 disabled:opacity-50">
          {loading ? 'Loading…' : 'Run Report'}
        </button>
      </div>
      <p className="text-xs text-slate-500 mb-3">Draft notes with content count as Written. Empty notes do not. Pharmacy, Medical Report and Auto visits are excluded.</p>
      {data ? <>
        <div className="flex flex-wrap gap-5 text-sm mb-4">
          <span>Total visits: <strong>{data.summary.total}</strong></span>
          <span className="text-emerald-700">Written: <strong>{data.summary.written}</strong></span>
          <span className="text-amber-700">Missing: <strong>{data.summary.missing}</strong></span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm border-collapse">
            <thead className="bg-slate-50 text-slate-600"><tr>
              {['File No.', 'Patient Name', 'Visit No.', 'Visit Date', 'Visit Type', 'Doctor', 'Note Status', 'Note'].map(label => <th key={label} className="border border-slate-200 p-2 text-left font-medium">{label}</th>)}
            </tr></thead>
            <tbody>{visibleRows.map(row => <tr key={row.visit}>
              <td className="border border-slate-200 p-2">{row.file_no}</td>
              <td className="border border-slate-200 p-2">{row.patient_name}</td>
              <td className="border border-slate-200 p-2">{row.visit}</td>
              <td className="border border-slate-200 p-2">{row.visit_date.split('-').reverse().join('/')}</td>
              <td className="border border-slate-200 p-2">{row.visit_type || '—'}</td>
              <td className="border border-slate-200 p-2">{row.doctor || '—'}</td>
              <td className="border border-slate-200 p-2"><span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${row.note_status === 'Written' ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'}`}>{row.note_status}</span></td>
              <td className="border border-slate-200 p-2 min-w-[280px]">
                {row.note_contents?.length ? row.note_contents.map(note => <div key={note.name} className="flex items-start gap-2 [&+div]:mt-3">
                  <div className="max-h-32 overflow-y-auto whitespace-pre-wrap break-words flex-1">{note.text || 'Note contains an attachment'}</div>
                  <button type="button" onClick={() => setDetail({ name: note.name, visit: row.visit })} title="Open clinical note" aria-label={`Open clinical note ${note.name}`} className="shrink-0 rounded-md border border-slate-200 p-1.5 text-primary hover:bg-slate-50">
                    <Eye size={16} />
                  </button>
                </div>) : '—'}
              </td>
            </tr>)}</tbody>
          </table>
          {!rows.length && <p className="py-6 text-center text-sm text-slate-400">No records found for the selected filters</p>}
        </div>
        <PaginationControls page={page} pageSize={pageSize} totalCount={rows.length} loading={loading} onPageChange={setPage} onPageSizeChange={size => { setPageSize(size); setPage(1) }} />
      </> : <p className="py-10 text-center text-sm text-slate-400">{loading ? 'Loading…' : 'Set the filters and run the report'}</p>}
      {detail && <ClinicalNoteDetailPanel key={detail.name} name={detail.name} loadNote={loadNote} noteOnly onClose={() => setDetail(null)} />}
    </section>
  )
}
