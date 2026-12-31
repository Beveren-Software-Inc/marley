import { useEffect, useState } from 'react'
import { fetchDailyAutoVisits, type DailyAutoVisitRow } from '../../services/dailyPatientVisitSetup'
import { fetchBranchOptions, type LinkFieldOption } from '../../services/common'
import { formatDate } from '../../utils/formatDate'
import { ClearFiltersButton } from '../ui/ClearFiltersButton'
import { DateFilterInput } from '../ui/DateFilterInput'
import { DEFAULT_PAGE_SIZE, PaginationControls, type PageSize } from '../ui/PaginationControls'
import { StatusPill } from '../ui/StatusPill'

interface DailyAutoVisitRecordListProps {
  patient?: string
  /** Branch selected at the top of the portal. */
  costCenter?: string
  refreshKey?: number
}

const STATUS_COLORS: Record<string, string> = { Open: 'success', Stopped: 'warning', Cancelled: 'danger' }
const HEADERS = ['Daily Visit No', 'Date', 'File No.', 'Patient Name', 'Branch', 'Amount', 'Status', 'Old Visit No']
const FILTER_LABEL = 'text-[11px] font-medium uppercase tracking-wide text-slate-500'
const FILTER_FIELD = 'h-9 rounded-md border border-slate-300 bg-white px-2 text-sm text-slate-700'
const EXPORT_BUTTON =
  'px-3 py-1.5 text-xs border border-slate-300 rounded-md hover:bg-slate-50 disabled:opacity-50 disabled:cursor-not-allowed'

const escapeHtml = (value: string) =>
  value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')

/** Daily Auto Visit records: one row per charged day, not Patient Visits. */
export const DailyAutoVisitRecordList = ({ patient, costCenter, refreshKey }: DailyAutoVisitRecordListProps) => {
  const [rows, setRows] = useState<DailyAutoVisitRow[]>([])
  const [totalCount, setTotalCount] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [fromDate, setFromDate] = useState('')
  const [toDate, setToDate] = useState('')
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState<PageSize>(DEFAULT_PAGE_SIZE)
  const [branchOptions, setBranchOptions] = useState<LinkFieldOption[]>([])

  useEffect(() => {
    fetchBranchOptions().then(setBranchOptions).catch(() => setBranchOptions([]))
  }, [])

  useEffect(() => {
    setPage(1)
  }, [patient, costCenter, fromDate, toDate, status])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchDailyAutoVisits({
      patient,
      costCenter,
      fromDate,
      toDate,
      status,
      limit: pageSize,
      offset: (page - 1) * pageSize,
    })
      .then((result) => {
        if (cancelled) return
        setRows(result.data)
        setTotalCount(result.total_count)
      })
      .catch((err) => {
        if (cancelled) return
        setRows([])
        setTotalCount(0)
        setError(err instanceof Error ? err.message : 'Failed to load Daily Auto Visits')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [patient, costCenter, fromDate, toDate, status, page, pageSize, refreshKey])

  const branchLabel = (branch?: string) =>
    branchOptions.find((option) => option.name === branch)?.label || branch || '—'

  const exportRows = () =>
    rows.map((row) => [
      row.name,
      row.charge_date ? formatDate(row.charge_date) : '',
      row.file_no || '',
      row.patient_name || row.patient,
      branchLabel(row.cost_center),
      (row.amount || 0).toFixed(3),
      row.status || '',
      row.patient_visit || '',
    ])

  const exportCsv = () => {
    const csv = [HEADERS, ...exportRows()]
      .map((line) => line.map((cell) => `"${cell.replace(/"/g, '""')}"`).join(','))
      .join('\n')
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8;' }))
    const link = document.createElement('a')
    link.href = url
    link.download = `daily-auto-visits-${fromDate || 'all'}-${toDate || 'all'}.csv`
    link.click()
    URL.revokeObjectURL(url)
  }

  const printList = () => {
    const win = window.open('', '_blank', 'width=1200,height=800')
    if (!win) return
    const head = HEADERS.map((title) => `<th>${title}</th>`).join('')
    const body = exportRows()
      .map((line) => `<tr>${line.map((cell) => `<td>${escapeHtml(cell)}</td>`).join('')}</tr>`)
      .join('')
    win.document.write(
      `<html><head><title>Daily Auto Visits</title></head><body><h3>Daily Auto Visits</h3><table border="1" cellspacing="0" cellpadding="6"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></body></html>`,
    )
    win.document.close()
    win.print()
  }

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-end gap-3">
        <div className="flex flex-col gap-1">
          <label className={FILTER_LABEL}>From Date</label>
          <DateFilterInput value={fromDate} onChange={(e) => setFromDate(e.target.value)} className={FILTER_FIELD} />
        </div>
        <div className="flex flex-col gap-1">
          <label className={FILTER_LABEL}>To Date</label>
          <DateFilterInput value={toDate} onChange={(e) => setToDate(e.target.value)} className={FILTER_FIELD} />
        </div>
        <div className="flex flex-col gap-1">
          <label className={FILTER_LABEL}>Status</label>
          <select value={status} onChange={(e) => setStatus(e.target.value)} className={FILTER_FIELD}>
            <option value="">Select All</option>
            {Object.keys(STATUS_COLORS).map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
        </div>
        <ClearFiltersButton
          onClick={() => {
            setFromDate('')
            setToDate('')
            setStatus('')
          }}
          disabled={!fromDate && !toDate && !status}
        />
        <div className="ml-auto flex gap-2">
          <button type="button" onClick={printList} disabled={!rows.length} className={EXPORT_BUTTON}>
            PDF
          </button>
          <button type="button" onClick={exportCsv} disabled={!rows.length} className={EXPORT_BUTTON}>
            Excel
          </button>
        </div>
      </div>

      {error && (
        <div className="mb-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">{error}</div>
      )}

      <div className={`overflow-x-auto ${loading && rows.length ? 'opacity-60' : ''}`}>
        <table className="w-full">
          <thead className="bg-slate-50 border-b border-slate-200">
            <tr>
              {HEADERS.map((title) => (
                <th
                  key={title}
                  className={`px-4 py-3 text-xs font-semibold text-slate-600 uppercase ${title === 'Amount' ? 'text-right' : 'text-left'}`}
                >
                  {title}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200">
            {rows.map((row) => (
              <tr key={row.name} className="hover:bg-slate-50 transition-colors">
                <td className="px-4 py-3 text-sm font-medium text-slate-800 whitespace-nowrap">{row.name}</td>
                <td className="px-4 py-3 text-sm text-slate-700 whitespace-nowrap">
                  {row.charge_date ? formatDate(row.charge_date) : '—'}
                </td>
                <td className="px-4 py-3 text-sm text-slate-700">{row.file_no || '—'}</td>
                <td className="px-4 py-3 text-sm text-slate-700">{row.patient_name || row.patient}</td>
                <td className="px-4 py-3 text-sm text-slate-700 whitespace-nowrap" title={row.cost_center || undefined}>
                  {branchLabel(row.cost_center)}
                </td>
                <td className="px-4 py-3 text-sm text-slate-700 text-right">{(row.amount || 0).toFixed(3)}</td>
                <td className="px-4 py-3 text-sm">
                  <StatusPill status={row.status || '—'} color={STATUS_COLORS[row.status || '']} />
                </td>
                <td className="px-4 py-3 text-sm text-slate-500">{row.patient_visit || '—'}</td>
              </tr>
            ))}
            {!rows.length && (
              <tr>
                <td colSpan={HEADERS.length} className="px-4 py-6 text-center text-sm text-slate-400">
                  {loading ? 'Loading daily auto visits…' : 'No Daily Auto Visits found.'}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <PaginationControls
        page={page}
        pageSize={pageSize}
        totalCount={totalCount}
        loading={loading}
        onPageChange={setPage}
        onPageSizeChange={(size) => {
          setPageSize(size)
          setPage(1)
        }}
      />
    </div>
  )
}
