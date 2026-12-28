import { useCallback, useRef, useState } from 'react'
import { Eye, FileSpreadsheet, FileText, Search } from 'lucide-react'
import { ClinicalNoteDetailPanel } from '../clinicalNotes/ClinicalNoteDetailPanel'
import { apiRequest } from '../../services/apiClient'
import { fetchCostCenterLetterHead } from '../../services/serviceOrders'
import { buildBillingPrintLetterhead, letterHeadBlocks } from '../../utils/billingPrintLetterhead'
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

const displayDate = (value: string) => value.split('-').reverse().join('/')

const escapeHtml = (value: unknown) => String(value ?? '')
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')

/** Every typed word must be in the patient name, file number or visit number. */
function matchesSearch(row: AuditRow, search: string) {
  const text = `${row.patient_name || ''} ${row.file_no || ''} ${row.visit}`.toLowerCase()
  return search.toLowerCase().split(/\s+/).every(word => text.includes(word))
}

const PRINT_CSS = `
  body { font-family: Arial, sans-serif; font-size: 11px; color: #111; margin: 16px; }
  .lh { display: flex; justify-content: space-between; gap: 16px; align-items: flex-start; margin-bottom: 12px; }
  .lh-cc { justify-content: center; }
  .lh-name { font-size: 15px; font-weight: bold; }
  .lh-title { text-align: center; }
  .lh-title h1 { font-size: 18px; margin: 0 0 4px; color: #0A6CC2; }
  .lh-meta { margin-top: 2px; }
  .letter-head-top img, .letter-head-footer img { max-width: 100%; }
  table.list { width: 100%; border-collapse: collapse; table-layout: fixed; }
  .list th, .list td { border: 1px solid #94a3b8; padding: 4px 6px; text-align: left; }
  .list th { background: #e8f1fa; }
  .list td { vertical-align: top; overflow-wrap: anywhere; }
  .list td.note { white-space: pre-wrap; }
  .Written { color: #047857; font-weight: bold; }
  .Missing { color: #b45309; font-weight: bold; }
  @page { size: A4 landscape; margin: 10mm; }
  @media print { body { margin: 0; -webkit-print-color-adjust: exact; print-color-adjust: exact; } }
`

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
  const [search, setSearch] = useState('')
  const [exporting, setExporting] = useState(false)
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

  const found = (data?.rows || []).filter(row => matchesSearch(row, search.trim()))
  const written = found.filter(row => row.note_status === 'Written').length
  const summary = { total: found.length, written, missing: found.length - written }
  const percent = (count: number) => `${summary.total ? Math.round(count / summary.total * 100) : 0}% of visits`
  const rows = found.filter(row => !status || row.note_status === status)
  const visibleRows = rows.slice((page - 1) * pageSize, page * pageSize)
  const selectedDoctor = doctors.find(item => item.name === doctor)?.label || 'All doctors'

  const exportMeta = () => [
    `${displayDate(fromDate)} to ${displayDate(toDate)}`,
    doctor ? `Doctor: ${escapeHtml(selectedDoctor)}` : '',
    `Total visits: ${summary.total}`, `Written: ${summary.written}`, `Missing: ${summary.missing}`,
    status ? `Showing: ${status} only` : '',
  ].filter(Boolean).join(' | ')

  const exportTable = (lineBreak = '\n') => {
    const head = [['File No.', 6], ['Patient Name', 14], ['Visit No.', 7], ['Visit Date', 7], ['Visit Type', 8], ['Doctor', 12], ['Note Status', 6], ['Note', 40]]
      .map(([label, width]) => `<th style="width:${width}%">${label}</th>`).join('')
    const body = rows.map(row => `<tr>${[
      row.file_no, row.patient_name, row.visit, displayDate(row.visit_date), row.visit_type, row.doctor,
    ].map(value => `<td>${escapeHtml(value) || '—'}</td>`).join('')}<td class="${row.note_status}">${row.note_status}</td><td class="note">${
      row.note_contents.map(note => escapeHtml(note.text || 'Note contains an attachment')).join('\n\n').replace(/\r?\n/g, lineBreak) || '—'
    }</td></tr>`).join('')
    return `<table class="list"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`
  }

  const exportPdf = async () => {
    // Open the tab during the click; browsers block it after a request.
    const win = window.open('', '_blank')
    if (!win) {
      toast.error('Pop-up blocked. Allow pop-ups to export the PDF.')
      return
    }
    setExporting(true)
    try {
      const letterHead = await fetchCostCenterLetterHead(userCostCenter || undefined).catch(() => null)
      win.document.write(`<!doctype html><html><head><meta charset="utf-8"><title>patient-360-${fromDate}-to-${toDate}</title><style>${PRINT_CSS}</style></head><body>
        ${buildBillingPrintLetterhead('Patient 360', exportMeta(), letterHead)}
        ${exportTable()}
        ${letterHeadBlocks(letterHead).footer}<script>window.onload = () => window.print()</${'script'}></body></html>`)
      win.document.close()
    } finally {
      setExporting(false)
    }
  }

  const exportExcel = () => {
    // Same .xls download as General Reports. Cells are text so Excel never runs their content as a formula.
    const html = `<!doctype html><html><head><meta charset="utf-8"><style>
      th, td { border: 1px solid #94a3b8; text-align: left; vertical-align: top; }
      td { mso-number-format: "\\@"; }
      th { background: #e8f1fa; }
      .Written { color: #047857; } .Missing { color: #b45309; }
      </style></head><body><h2>Patient 360</h2><p>${exportMeta()}</p>${exportTable('<br style="mso-data-placement:same-cell">')}</body></html>`
    const url = URL.createObjectURL(new Blob([html], { type: 'application/vnd.ms-excel' }))
    const link = document.createElement('a')
    link.href = url
    link.download = `patient-360-${fromDate}-to-${toDate}.xls`
    link.click()
    URL.revokeObjectURL(url)
  }

  const exportClass = 'inline-flex h-[30px] items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40'
  const inputClass = 'h-[30px] rounded-md border border-slate-300 px-2 py-1 text-[13px] bg-white text-slate-800 font-normal'
  if (authLoading) return <p className="p-4 text-slate-500">Loading…</p>
  if (!allowed) return <p className="p-4 text-slate-500">You do not have permission to view Patient 360.</p>
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <header className="mb-4 text-center">
        <h1 className="text-2xl font-semibold text-slate-800">Patient 360</h1>
        <p className="mt-1 text-sm text-slate-500">Patient visits and their clinical notes</p>
      </header>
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
        <label className="flex flex-col gap-1 text-xs font-medium text-slate-500">Patient
          <span className="relative">
            <Search size={14} className="pointer-events-none absolute left-2 top-2 text-slate-400" aria-hidden />
            <input type="search" value={search} onChange={e => { setSearch(e.target.value); setPage(1) }}
              placeholder="Name, file no. or visit no." className={`${inputClass} w-56 pl-7`} />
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
        <div className="flex flex-wrap items-end gap-2 lg:ml-auto">
          <button type="button" disabled={!rows.length || exporting} onClick={() => void exportPdf()} className={exportClass}>
            <FileText size={15} className="text-red-600" aria-hidden />Export PDF
          </button>
          <button type="button" disabled={!rows.length || exporting} onClick={exportExcel} className={exportClass}>
            <FileSpreadsheet size={15} className="text-emerald-600" aria-hidden />Export Excel
          </button>
        </div>
      </div>
      <p className="text-xs text-slate-500 mb-3">Draft notes with content count as Written. Empty notes do not. Pharmacy, Medical Report and Auto visits are excluded.</p>
      {data ? <>
        <div className="mb-4 grid gap-3 sm:grid-cols-3">
          {[
            { label: 'Total visits', count: summary.total, note: `${displayDate(fromDate)} to ${displayDate(toDate)}`, tone: 'border-slate-200 bg-slate-50 text-slate-800' },
            { label: 'Written', count: summary.written, note: percent(summary.written), tone: 'border-emerald-200 bg-emerald-50 text-emerald-700' },
            { label: 'Missing', count: summary.missing, note: percent(summary.missing), tone: 'border-amber-200 bg-amber-50 text-amber-700' },
          ].map(card => <div key={card.label} className={`rounded-lg border px-4 py-3 text-center ${card.tone}`}>
            <p className="text-sm font-medium">{card.label}</p>
            <p className="text-2xl font-semibold tabular-nums">{card.count}</p>
            <p className="text-xs">{card.note}</p>
          </div>)}
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm border-collapse">
            <thead className="bg-slate-50 text-slate-600"><tr>
              {['File No.', 'Patient Name', 'Visit No.', 'Visit Date', 'Visit Type', 'Doctor', 'Note Status', 'Note'].map(label => <th key={label} className="border border-slate-200 p-2 text-left font-medium">{label}</th>)}
            </tr></thead>
            <tbody>{visibleRows.map(row => <tr key={row.visit} className="hover:bg-slate-50">
              <td className="border border-slate-200 p-2">{row.file_no}</td>
              <td className="border border-slate-200 p-2">{row.patient_name}</td>
              <td className="border border-slate-200 p-2">{row.visit}</td>
              <td className="border border-slate-200 p-2">{displayDate(row.visit_date)}</td>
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
