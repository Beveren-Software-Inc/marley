import { Fragment, useMemo } from 'react'
import type { LabTest } from '../../services/labTests'
import { StatusPill } from '../ui/StatusPill'
import { stripHtmlToText } from '../ui/dashboardCardListing'
import {
  displayResultFlag,
  labTestResultPreview,
  resultFlagBadgeClass,
} from './labTestReviewUtils'
import { SavedInclusionRows, type TotalInclusionLine } from './multipleResultEntry'

const statusColors: Record<string, string> = {
  Draft: 'default',
  'Pending Review': 'warning',
  Reviewed: 'success',
  Rejected: 'danger',
  Submitted: 'info',
  Completed: 'success',
}

type NestedResultRow = {
  key: string
  name: string
  value: string
  flag?: string
  range?: string
  /** Patient-specific bounds resolved on the server (female/male → default) */
  rangeMin?: number | null
  rangeMax?: number | null
  collection?: string
}

/**
 * True when the Lab Test stores its own single value on custom_result.
 * Sibling formula writes (e.g. ANC) sometimes copy foreign normal_test_items onto
 * other panel children — those must not win over the test's own scalar result.
 */
function hasPlainScalarCustomResult(test: LabTest): boolean {
  const raw = typeof test.custom_result === 'string' ? test.custom_result.trim() : ''
  if (!raw || raw.includes('<')) return false
  return Boolean(stripHtmlToText(raw).trim())
}

function nestedRowsForTest(test: LabTest): NestedResultRow[] {
  // Prefer the lab test's own scalar result over contaminated neighbour rows
  // (same rule as lab print: custom_result wins over repeated normal_test_items).
  if (hasPlainScalarCustomResult(test)) {
    return []
  }

  const items = test.normal_test_items || []
  if (items.length > 0) {
    const rows = items
      .map((item, i) => ({
        key: `${test.name}-n-${i}`,
        name: (item.lab_test_event || item.lab_test_name || '').trim() || '—',
        value: (item.result_value || '').trim() || '—',
        flag: (item.result_status || '').trim(),
        range: (item.normal_range || '').trim(),
        rangeMin: item.range_min as number | null | undefined,
        rangeMax: item.range_max as number | null | undefined,
        collection: (item.collection_name || '').trim(),
      }))
      .filter((row) => row.value !== '—' || row.name !== '—')
    if (rows.length > 1 || (rows.length === 1 && rows[0].value !== '—')) {
      return rows
    }
  }

  const lines = (test.lab_test_lines || []).filter(
    (line) => (line.lab_result_value || '').trim() || (line.lab_sub_num || '').trim()
  )
  if (lines.length > 0) {
    return lines.map((line, i) => ({
      key: `${test.name}-l-${line.sr_num || i}`,
      name:
        (line.lab_sub_template_name || '').trim() ||
        (line.lab_sub_num || '').trim() ||
        (line.group_name || '').trim() ||
        '—',
      value: (line.lab_result_value || '').trim() || '—',
      range: (line.normal_range || '').trim(),
      rangeMin: line.range_min,
      rangeMax: line.range_max,
    }))
  }

  return []
}

function formatRangeBound(value?: number | null): string {
  const n = value == null ? NaN : Number(value)
  return Number.isFinite(n) ? String(n) : '—'
}

/** Reference range cell — min/max when known, else the template's range text. */
function referenceRangeLabel(
  min?: number | null,
  max?: number | null,
  fallback?: string | null
): string {
  if (min != null || max != null) return `${formatRangeBound(min)} – ${formatRangeBound(max)}`
  return (fallback || '').trim() || '—'
}

function flatResultForTest(test: LabTest): string {
  if (hasPlainScalarCustomResult(test)) {
    const preview = labTestResultPreview(test)
    return preview === '—' ? '' : preview
  }

  const items = test.normal_test_items || []
  if (items.length === 1) {
    const value = (items[0].result_value || '').trim()
    if (value) return value
  }

  const lines = (test.lab_test_lines || []).filter((line) => (line.lab_result_value || '').trim())
  if (lines.length === 1) {
    const value = (lines[0].lab_result_value || '').trim()
    if (value) return value
  }

  if (typeof test.custom_result === 'string' && test.custom_result.includes('<')) {
    return stripHtmlToText(test.custom_result)
  }

  const preview = labTestResultPreview(test)
  return preview === '—' ? '' : preview
}

function FlagBadge({ flag }: { flag?: string | null }) {
  const label = displayResultFlag({ result_flag: flag } as LabTest) || (flag || '').trim()
  if (!label) return <span className="text-slate-300">—</span>
  return (
    <span
      className={`inline-flex items-center rounded-md px-1.5 py-0.5 text-[10px] font-medium ${resultFlagBadgeClass(
        flag || label
      )}`}
    >
      {label}
    </span>
  )
}

/** Results table for doctor review — always expanded so values are visible first. */
export function LabTestReviewResultsPanel({ tests }: { tests: LabTest[] }) {
  const rows = useMemo(
    () =>
      tests.map((test) => ({
        test,
        nested: nestedRowsForTest(test),
        flat: flatResultForTest(test),
      })),
    [tests]
  )

  if (!rows.length) return null

  const title =
    rows.length === 1
      ? 'Results'
      : `Results · ${rows.length} test${rows.length === 1 ? '' : 's'}`

  return (
    <div className="overflow-hidden rounded-xl border border-emerald-200/80 bg-white/80 shadow-sm">
      <div className="border-b border-emerald-100 px-4 py-2.5">
        <span className="text-sm font-semibold text-emerald-950">{title}</span>
      </div>

      <div className="max-h-[min(50vh,28rem)] overflow-y-auto" style={{ scrollbarWidth: 'thin' }}>
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-emerald-50 text-xs font-semibold uppercase tracking-wide text-slate-500">
            <tr>
              <th className="px-3 py-2 text-left">Test</th>
              <th className="px-3 py-2 text-left">Result</th>
              <th className="px-3 py-2 text-left">Normal Range</th>
              <th className="px-3 py-2 text-left">Flag</th>
              {rows.length > 1 ? <th className="px-3 py-2 text-left">Status</th> : null}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map(({ test, nested, flat }) => {
              const label = test.lab_test_name || test.template || test.name
              if (nested.length > 1) {
                return (
                  <Fragment key={test.name}>
                    <tr className="bg-emerald-50/40">
                      <td
                        className="px-3 py-2 font-semibold text-slate-800"
                        colSpan={rows.length > 1 ? 4 : 3}
                      >
                        {label}
                        <span className="ml-1.5 text-[10px] font-normal text-slate-400">
                          {nested.length} values
                        </span>
                      </td>
                      {rows.length > 1 ? (
                        <td className="px-3 py-2">
                          <StatusPill
                            status={test.status || 'Draft'}
                            color={statusColors[test.status || 'Draft'] || 'default'}
                          />
                        </td>
                      ) : null}
                    </tr>
                    {nested.map((row, rowIndex) => (
                      <Fragment key={row.key}>
                      {row.collection && row.collection !== nested[rowIndex - 1]?.collection ? (
                        <tr className="bg-teal-700 text-white">
                          <td
                            colSpan={rows.length > 1 ? 5 : 4}
                            className="px-3 py-1.5 pl-6 text-[11px] font-semibold uppercase tracking-wide"
                          >
                            {row.collection}
                          </td>
                        </tr>
                      ) : null}
                      <tr>
                        <td className="px-3 py-1.5 pl-6 text-slate-600">{row.name}</td>
                        <td className="px-3 py-1.5 font-medium text-slate-800">{row.value}</td>
                        <td className="px-3 py-1.5 text-slate-500">
                          {referenceRangeLabel(row.rangeMin, row.rangeMax, row.range)}
                        </td>
                        <td className="px-3 py-1.5">
                          <FlagBadge flag={row.flag || test.result_flag} />
                        </td>
                        {rows.length > 1 ? <td className="px-3 py-1.5" /> : null}
                      </tr>
                      {(row.collection || '') !== (nested[rowIndex + 1]?.collection || '')
                        ? (test.total_inclusions || [])
                            .filter(
                              (line) =>
                                (line.collection || '').trim() === (row.collection || '').trim() &&
                                (line.title || '').trim(),
                            )
                            .map((line) => (
                              <SavedInclusionRows
                                key={`${row.collection}-${line.title}`}
                                line={line as TotalInclusionLine}
                                rows={(test.normal_test_items || []).map((item) => ({
                                  collection_name: item.collection_name,
                                  result_value: item.result_value,
                                }))}
                                sex={test.patient_sex || test.gender}
                                colSpan={rows.length > 1 ? 5 : 4}
                              />
                            ))
                        : null}
                      </Fragment>
                    ))}
                  </Fragment>
                )
              }

              const value = nested.length === 1 ? nested[0].value : flat
              const rangeMin = nested.length === 1 ? nested[0].rangeMin : test.range_min
              const rangeMax = nested.length === 1 ? nested[0].rangeMax : test.range_max
              const rangeText = nested.length === 1 ? nested[0].range : test.range_text
              const flag = nested.length === 1 ? nested[0].flag || test.result_flag : test.result_flag
              return (
                <tr key={test.name} className="align-top">
                  <td className="px-3 py-2 font-medium text-slate-800">
                    {nested.length === 1 && nested[0].name !== '—' && nested[0].name !== label
                      ? `${label} · ${nested[0].name}`
                      : label}
                  </td>
                  <td className="px-3 py-2 text-slate-700">
                    {value ? (
                      <span className="whitespace-pre-wrap">{value}</span>
                    ) : (
                      <span className="text-slate-300">—</span>
                    )}
                  </td>
                  <td className="px-3 py-2 text-slate-500">
                    {referenceRangeLabel(rangeMin, rangeMax, rangeText)}
                  </td>
                  <td className="px-3 py-2">
                    <FlagBadge flag={flag} />
                  </td>
                  {rows.length > 1 ? (
                    <td className="px-3 py-2">
                      <StatusPill
                        status={test.status || 'Draft'}
                        color={statusColors[test.status || 'Draft'] || 'default'}
                      />
                    </td>
                  ) : null}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
