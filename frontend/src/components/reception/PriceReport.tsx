import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { apiRequest } from '../../services/apiClient'
import { toast } from '../../hooks/useToast'
import { ConfirmDialog } from '../ui/ConfirmDialog'

type BranchRate = { name?: string; branch?: string; op_rate?: number; ip_rate?: number }
type CategoryRate = { name?: string; patient_category?: string; price?: number }

type PriceReportData = {
    lab_tests?: Array<{
        name: string
        lab_test_name?: string
        lab_test_rate?: number
        op_rate?: number
        price?: number
        item?: string
        is_group?: number
        lab_group?: string
        branch_rates?: BranchRate[]
    }>
    services?: Array<{
        name: string
        service_name?: string
        rate?: number
        op_rate?: number
        item_code?: string
        cost_center?: string
        department?: string
        category_rates?: CategoryRate[]
    }>
    packages?: Array<{
        name: string
        package_name?: string
        package_category?: string
        no_of_days?: number
        package_rate?: number
        base_total?: number
        active?: number
        cost_center?: string
        duration_pricing?: Array<{
            name?: string
            duration_class?: string
            from_day?: number
            to_day?: number
            amount?: number
        }>
    }>
    insurance_prices?: Array<{
        name: string
        parent?: string
        insurance_company?: string
        item_code?: string
        item_name?: string
        price?: number
        outpatient_discount?: number
        inpatient_discount?: number
        discount_apply?: number
        from_date?: string
        to_date?: string
        service_type?: string
    }>
}

type ReportTab = 'lab' | 'services' | 'packages' | 'insurance'

type EditableRate = {
    doctype: string
    name: string
    fieldname: string
    kind?: 'number' | 'percent' | 'check'
    patient_category?: string
    branch?: string
}

const tabs: { id: ReportTab; label: string }[] = [
    { id: 'lab', label: 'Lab Test Prices' },
    { id: 'services', label: 'Healthcare Service Prices' },
    { id: 'packages', label: 'Inpatient Package Prices' },
    { id: 'insurance', label: 'Insurance Prices' },
]

const REPORT_TABS = new Set<ReportTab>(tabs.map((tab) => tab.id))

function parseReportTab(value: string | null): ReportTab {
    if (value && REPORT_TABS.has(value as ReportTab)) {
        return value as ReportTab
    }
    return 'lab'
}

const amount = (value?: number | null) =>
    Number(value || 0).toLocaleString('en-US', {
        minimumFractionDigits: 3,
        maximumFractionDigits: 3,
    })

const BRANCH_LABELS: Record<string, string> = {
    'British Medical Center W.L.L - SPH': 'BRMC',
    'Jau Hospital - SPH': 'Jau',
    'Serene Hospital - SPH': 'Juffair',
    'Serene Center - SPH': 'Serene Center',
    'Dr. Abdul Karim Clinic - SPH': 'Abdul Karim',
}

function branchColumnLabel(branch: string): string {
    return BRANCH_LABELS[branch] || branch.replace(/\s*-\s*SPH$/i, '').trim() || branch
}

function compareLabNo(a: string, b: string): number {
    return a.localeCompare(b, undefined, { numeric: true, sensitivity: 'base' })
}

function arrangeLabTests<T extends { name: string; is_group?: number; lab_group?: string; lab_test_name?: string }>(
    tests: T[],
): T[] {
    const groups = tests
        .filter((row) => Number(row.is_group) === 1)
        .sort((a, b) => compareLabNo(a.name, b.name) || compareLabNo(a.lab_test_name || '', b.lab_test_name || ''))
    const groupNames = new Set(groups.map((row) => row.name))
    const childrenByGroup: Record<string, T[]> = {}
    const ungrouped: T[] = []
    for (const row of tests) {
        if (Number(row.is_group) === 1) continue
        const parent = (row.lab_group || '').trim()
        if (parent && groupNames.has(parent)) {
            ;(childrenByGroup[parent] ||= []).push(row)
        } else {
            ungrouped.push(row)
        }
    }
    const ordered: T[] = []
    for (const group of groups) {
        ordered.push(group)
        const children = (childrenByGroup[group.name] || []).sort(
            (a, b) => compareLabNo(a.name, b.name) || compareLabNo(a.lab_test_name || '', b.lab_test_name || ''),
        )
        ordered.push(...children)
    }
    ungrouped.sort(
        (a, b) => compareLabNo(a.name, b.name) || compareLabNo(a.lab_test_name || '', b.lab_test_name || ''),
    )
    ordered.push(...ungrouped)
    return ordered
}

function rawCellValue(value: string | number): string {
    return String(value ?? '').replace(/[%,]/g, '')
}

function PriceTable({
    headers,
    rows,
    editableRates = [],
    rowClassNames = [],
    onSaveRate,
}: {
    headers: string[]
    rows: Array<Array<string | number>>
    editableRates?: Array<Array<EditableRate | null>>
    rowClassNames?: string[]
    onSaveRate?: (rate: EditableRate, value: string) => Promise<void>
}) {
    const [editingCell, setEditingCell] = useState<{
        rowIndex: number
        cellIndex: number
    } | null>(null)
    const [editValue, setEditValue] = useState('')
    const skipBlurSave = useRef(false)

    const numericColumns = new Set<number>()
    for (const row of editableRates) {
        row.forEach((rate, cellIndex) => {
            if (rate && rate.kind !== 'check') numericColumns.add(cellIndex)
        })
    }

    const findAdjacentEditable = (rowIndex: number, cellIndex: number, direction: 1 | -1) => {
        for (let next = rowIndex + direction; next >= 0 && next < rows.length; next += direction) {
            const nextRate = editableRates[next]?.[cellIndex]
            if (nextRate && nextRate.kind !== 'check') {
                return next
            }
        }
        return null
    }

    const startEditing = (rowIndex: number, cellIndex: number) => {
        setEditingCell({ rowIndex, cellIndex })
        setEditValue(rawCellValue(rows[rowIndex]?.[cellIndex] ?? ''))
    }

    return (
        <div className="overflow-x-auto border border-[#cbd5e1]">
            <table className="w-full border-collapse text-sm">
                <thead className="bg-[#f1f5f9] text-left text-[#172033]">
                    <tr>
                        {headers.map((header, headerIndex) => (
                            <th
                                key={`${header}-${headerIndex}`}
                                className={`whitespace-nowrap border border-[#cbd5e1] px-2 py-1.5 font-semibold ${
                                    numericColumns.has(headerIndex) ? 'w-[6.5rem] min-w-[6.5rem] max-w-[6.5rem]' : ''
                                }`}
                            >
                                {header}
                            </th>
                        ))}
                    </tr>
                </thead>
                <tbody>
                    {rows.length > 0 ? (
                        rows.map((row, rowIndex) => (
                            <tr key={rowIndex} className={rowClassNames[rowIndex] || 'hover:bg-slate-50'}>
                                {row.map((value, cellIndex) => {
                                    const rate = editableRates[rowIndex]?.[cellIndex]
                                    const isEditing =
                                        editingCell?.rowIndex === rowIndex &&
                                        editingCell?.cellIndex === cellIndex
                                    const isNumeric = numericColumns.has(cellIndex)

                                    return (
                                        <td
                                            key={cellIndex}
                                            className={`border border-[#cbd5e1] text-[#172033] ${
                                                isNumeric
                                                    ? 'relative w-[6.5rem] min-w-[6.5rem] max-w-[6.5rem] p-0 tabular-nums'
                                                    : 'px-2 py-1'
                                            }`}
                                        >
                                            {rate != null && onSaveRate && rate.kind === 'check' ? (
                                                <button
                                                    type="button"
                                                    onClick={() => {
                                                        const on = String(value).toLowerCase() === 'yes'
                                                        void onSaveRate(rate, on ? '0' : '1')
                                                    }}
                                                    className="cursor-pointer rounded px-1 py-0.5 text-left hover:bg-blue-50"
                                                    title="Click to change"
                                                >
                                                    {value}
                                                </button>
                                            ) : rate != null && onSaveRate && isEditing ? (
                                                <input
                                                    type="text"
                                                    inputMode="decimal"
                                                    value={editValue}
                                                    onChange={(event) =>
                                                        setEditValue(event.target.value)
                                                    }
                                                    onFocus={(event) => event.currentTarget.select()}
                                                    onBlur={() => {
                                                        if (skipBlurSave.current) {
                                                            skipBlurSave.current = false
                                                            return
                                                        }
                                                        const next = editValue
                                                        const original = rawCellValue(value)
                                                        setEditingCell(null)
                                                        if (next.trim() !== '' && next.trim() !== original.trim()) {
                                                            void onSaveRate(rate, next)
                                                        }
                                                    }}
                                                    onKeyDown={(event) => {
                                                        if (event.key === 'Enter') {
                                                            event.preventDefault()
                                                            event.currentTarget.blur()
                                                            return
                                                        }
                                                        if (event.key === 'Escape') {
                                                            event.preventDefault()
                                                            skipBlurSave.current = true
                                                            setEditingCell(null)
                                                            return
                                                        }
                                                        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') {
                                                            return
                                                        }
                                                        event.preventDefault()
                                                        const direction = event.key === 'ArrowDown' ? 1 : -1
                                                        const nextRow = findAdjacentEditable(
                                                            rowIndex,
                                                            cellIndex,
                                                            direction,
                                                        )
                                                        if (nextRow == null) return
                                                        const original = rawCellValue(value)
                                                        skipBlurSave.current = true
                                                        if (
                                                            editValue.trim() !== '' &&
                                                            editValue.trim() !== original.trim()
                                                        ) {
                                                            void onSaveRate(rate, editValue)
                                                        }
                                                        startEditing(nextRow, cellIndex)
                                                    }}
                                                    className="absolute inset-0 box-border h-full w-full min-w-0 border-2 border-primary bg-white px-2 text-sm tabular-nums outline-none"
                                                    autoFocus
                                                />
                                            ) : rate != null && onSaveRate ? (
                                                <button
                                                    type="button"
                                                    onClick={() => startEditing(rowIndex, cellIndex)}
                                                    className={`cursor-pointer text-left hover:bg-blue-50 ${
                                                        isNumeric ? 'block h-full w-full px-2 py-1' : 'rounded px-1 py-0.5'
                                                    }`}
                                                    title="Click to edit"
                                                >
                                                    {value}
                                                </button>
                                            ) : (
                                                <span className={isNumeric ? 'block px-2 py-1' : undefined}>
                                                    {value}
                                                </span>
                                            )}
                                        </td>
                                    )
                                })}
                            </tr>
                        ))
                    ) : (
                        <tr>
                            <td
                                colSpan={headers.length}
                                className="border border-[#cbd5e1] px-3 py-8 text-center text-slate-500"
                            >
                                No records found.
                            </td>
                        </tr>
                    )}
                </tbody>
            </table>
        </div>
    )
}

function exportPriceReport(
    headers: string[],
    rows: Array<Array<string | number>>,
    mode: 'pdf' | 'excel',
    filename: string,
) {
    const tableRows = rows
        .map(
            (row) =>
                `<tr>${row
                    .map((value) => `<td>${String(value ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')}</td>`)
                    .join('')}</tr>`,
        )
        .join('')

    const html = `
    <h2>${filename}</h2>
    <table>
      <thead>
        <tr>${headers.map((header) => `<th>${header}</th>`).join('')}</tr>
      </thead>
      <tbody>${tableRows}</tbody>
    </table>
  `

    const doc = `<!doctype html>
    <html>
      <head>
        <meta charset="utf-8">
        <style>
          body { font-family: Arial, sans-serif; font-size: 11px; color: #111; margin: 16px; }
          h2 { font-size: 16px; margin-bottom: 12px; }
          table { width: 100%; border-collapse: collapse; }
          th, td { border: 1px solid #333; padding: 5px; text-align: left; }
          th { background: #f1f5f9; }
          @page { size: A4 landscape; margin: 10mm; }
        </style>
      </head>
      <body>${html}</body>
    </html>`

    if (mode === 'pdf') {
        const win = window.open('', '_blank')
        if (!win) {
            toast.error('Allow pop-ups to export PDF.')
            return
        }

        win.document.write(
            doc + '<script>window.onload = () => window.print()</scr' + 'ipt>',
        )
        win.document.close()
        return
    }

    const blob = new Blob([doc], { type: 'application/vnd.ms-excel' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `${filename.replace(/[^a-z0-9-_]/gi, '_')}.xls`
    link.click()
    URL.revokeObjectURL(url)
}

export function PriceReport() {
    const [searchParams, setSearchParams] = useSearchParams()
    const activeTab = parseReportTab(searchParams.get('tab'))
    const [data, setData] = useState<PriceReportData | null>(null)
    const [loading, setLoading] = useState(false)
    const [pendingRate, setPendingRate] = useState<{
        rate: EditableRate
        value: string
    } | null>(null)
    const [savingRate, setSavingRate] = useState(false)

    useEffect(() => {
        let cancelled = false

        const loadReport = async () => {
            setLoading(true)
            setData(null)

            try {
                const result = await apiRequest<PriceReportData>(
                    `/api/method/healthcare.api.reception_reports.get_price_report?report_type=${activeTab}`,
                )

                if (!cancelled) {
                    setData(result)
                }
            } catch (error) {
                if (!cancelled) {
                    toast.error(
                        error instanceof Error
                            ? error.message
                            : 'Failed to load price report',
                    )
                }
            } finally {
                if (!cancelled) {
                    setLoading(false)
                }
            }
        }

        void loadReport()

        return () => {
            cancelled = true
        }
    }, [activeTab])

    const setActiveTab = (tab: ReportTab) => {
        const next = new URLSearchParams(searchParams)
        if (tab === 'lab') {
            next.delete('tab')
        } else {
            next.set('tab', tab)
        }
        setSearchParams(next, { replace: true })
    }

    const saveRate = async (
        rate: EditableRate,
        value: string,
    ): Promise<void> => {
        setPendingRate({ rate, value })
    }

    const confirmSaveRate = async (): Promise<void> => {
        if (!pendingRate) return

        const { rate, value } = pendingRate
        const parsedValue = Number(value)

        if (rate.kind === 'check') {
            if (![0, 1].includes(parsedValue)) {
                toast.error('Discount Apply must be Yes or No.')
                setPendingRate(null)
                return
            }
        } else if (
            value.trim() === '' ||
            !Number.isFinite(parsedValue) ||
            parsedValue < 0
        ) {
            toast.error('Enter a valid non-negative number.')
            setPendingRate(null)
            return
        }

        setSavingRate(true)

        try {
            await apiRequest(
                '/api/method/healthcare.api.reception_reports.update_price_report_rate',
                {
                    method: 'POST',
                    body: JSON.stringify({
                        doctype: rate.doctype,
                        name: rate.name,
                        fieldname: rate.fieldname,
                        value: parsedValue,
                        patient_category: rate.patient_category || undefined,
                        branch: rate.branch || undefined,
                    }),
                },
            )

            toast.success('Updated successfully.')

            const result = await apiRequest<PriceReportData>(
                `/api/method/healthcare.api.reception_reports.get_price_report?report_type=${activeTab}`,
            )
            setData(result)
            setPendingRate(null)
        } catch (error) {
            toast.error(
                error instanceof Error ? error.message : 'Failed to update price.',
            )
        } finally {
            setSavingRate(false)
        }
    }

    const labTests = arrangeLabTests(data?.lab_tests || [])
    const services = data?.services || []
    const packages = data?.packages || []
    const insurancePrices = data?.insurance_prices || []

    const insuranceRows = insurancePrices.map((row) => [
        row.item_code || '—',
        row.insurance_company || row.parent || '—',
        row.item_name || '—',
        amount(row.price),
        `${row.outpatient_discount ?? 0}%`,
        `${row.inpatient_discount ?? 0}%`,
        row.discount_apply ? 'Yes' : 'No',
        row.from_date || '—',
        row.to_date || '—',
        row.service_type || '—',
    ])

    const insuranceEditableRates = insurancePrices.map((row) => [
        null,
        null,
        null,
        {
            doctype: 'Insurance Item Detail',
            name: row.name,
            fieldname: 'price',
        },
        {
            doctype: 'Insurance Item Detail',
            name: row.name,
            fieldname: 'outpatient_discount',
            kind: 'percent' as const,
        },
        {
            doctype: 'Insurance Item Detail',
            name: row.name,
            fieldname: 'inpatient_discount',
            kind: 'percent' as const,
        },
        {
            doctype: 'Insurance Item Detail',
            name: row.name,
            fieldname: 'discount_apply',
            kind: 'check' as const,
        },
        null,
        null,
        null,
    ])

    const defaultLabBranch = 'British Medical Center W.L.L - SPH'
    const labBranchColumns = Array.from(
        new Set([
            defaultLabBranch,
            ...labTests.flatMap((row) =>
                (row.branch_rates || [])
                    .map((r) => r.branch || '')
                    .filter(Boolean),
            ),
        ]),
    ).sort((a, b) => {
        const rank = (name: string) =>
            name.includes('British Medical') ? 0 : name.includes('Jau') ? 1 : 2
        return rank(a) - rank(b) || a.localeCompare(b)
    })

    const labBranchHeaders = labBranchColumns.flatMap((branch) => {
        const label = branchColumnLabel(branch)
        return [`${label} OP`, `${label} IP`]
    })

    const labRows = labTests.map((row) => {
        const isChild = Number(row.is_group) !== 1 && Boolean((row.lab_group || '').trim())
        const testName = row.lab_test_name || row.name
        return [
            row.item || '—',
            isChild ? `\u00A0\u00A0${testName}` : testName,
            amount(row.lab_test_rate),
            amount(row.op_rate),
            ...labBranchColumns.flatMap((branch) => {
                const match = (row.branch_rates || []).find((r) => r.branch === branch)
                return [amount(match?.op_rate), amount(match?.ip_rate)]
            }),
        ]
    })

    const labRowClassNames = labTests.map((row) =>
        Number(row.is_group) === 1 ? 'bg-sky-100 font-medium hover:bg-sky-200' : 'hover:bg-slate-50',
    )

    const labEditableRates = labTests.map((row) => [
        null,
        null,
        {
            doctype: 'Lab Test Template',
            name: row.name,
            fieldname: 'lab_test_rate',
        },
        {
            doctype: 'Lab Test Template',
            name: row.name,
            fieldname: 'op_rate',
        },
        ...labBranchColumns.flatMap((branch) => [
            {
                doctype: 'Lab Test Template',
                name: row.name,
                fieldname: 'branch_op_rate',
                branch,
            },
            {
                doctype: 'Lab Test Template',
                name: row.name,
                fieldname: 'branch_ip_rate',
                branch,
            },
        ]),
    ])

    const preferredCategories = ['Regular', 'VIP']
    const extraCategories = Array.from(
        new Set(
            services.flatMap((row) =>
                (row.category_rates || [])
                    .map((r) => r.patient_category || '')
                    .filter((name) => name && !preferredCategories.includes(name)),
            ),
        ),
    ).sort()
    const categoryColumns = [...preferredCategories, ...extraCategories]

    const serviceRows = services.map((row) => [
        row.item_code || '—',
        row.service_name || row.name,
        row.cost_center || '—',
        amount(row.rate),
        amount(row.op_rate),
        ...categoryColumns.map((category) => {
            const match = (row.category_rates || []).find((r) => r.patient_category === category)
            return amount(match?.price)
        }),
    ])

    const serviceEditableRates = services.map((row) => [
        null,
        null,
        null,
        {
            doctype: 'Healthcare Service Template',
            name: row.name,
            fieldname: 'rate',
        },
        {
            doctype: 'Healthcare Service Template',
            name: row.name,
            fieldname: 'op_rate',
        },
        ...categoryColumns.map((category) => ({
            doctype: 'Healthcare Service Template',
            name: row.name,
            fieldname: 'category_price',
            patient_category: category,
        })),
    ])

    const packageRows = packages.map((row) => [
        row.package_name || row.name,
        row.package_category || '—',
        row.no_of_days ?? '—',
        amount(row.package_rate),
        amount(row.base_total),
        row.active ? 'Active' : 'Inactive',
    ])

    const packageEditableRates = packages.map((row) => [
        null,
        null,
        null,
        {
            doctype: 'Inpatient Package',
            name: row.name,
            fieldname: 'package_rate',
        },
        {
            doctype: 'Inpatient Package',
            name: row.name,
            fieldname: 'base_total',
        },
        null,
    ])

    const durationRows = packages.flatMap((pkg) =>
        (pkg.duration_pricing || []).map((duration) => [
            pkg.package_name || pkg.name,
            duration.duration_class || '—',
            duration.from_day ?? '—',
            duration.to_day ?? 'Open-ended',
            amount(duration.amount),
        ]),
    )

    const durationEditableRates = packages.flatMap((pkg) =>
        (pkg.duration_pricing || []).map((duration) => [
            null,
            null,
            null,
            null,
            duration.name
                ? {
                    doctype: 'Inpatient Package Duration',
                    name: duration.name,
                    fieldname: 'amount',
                }
                : null,
        ]),
    )


    const exportMessage = (mode: 'pdf' | 'excel') => {
        if (activeTab === 'lab') {
            exportPriceReport(
                ['Item Code', 'Test Name', 'IP Rate', 'OP Rate', ...labBranchHeaders],
                labRows,
                mode,
                'Lab Test Prices',
            )
        } else if (activeTab === 'services') {
            exportPriceReport(
                ['Item Code', 'Service Name', 'Branch', 'IP Rate', 'OP Rate', ...categoryColumns],
                serviceRows,
                mode,
                'Healthcare Service Prices',
            )
        } else if (activeTab === 'insurance') {
            exportPriceReport(
                [
                    'Item Code',
                    'Insurance Company',
                    'Item Name',
                    'Price',
                    'Outpatient Discount',
                    'Inpatient Discount',
                    'Discount Apply',
                    'From Date',
                    'To Date',
                    'Service Type',
                ],
                insuranceRows,
                mode,
                'Insurance Prices',
            )
        } else {
            const packageHeaders = [
                'Package Name',
                'Room Category',
                'Days',
                'Base Rate',
                'Base Total',
                'Status',
            ]

            const durationHeaders = [
                'Package Name',
                'Duration',
                'From Day',
                'To Day',
                'Amount',
            ]

            const escapeHtml = (value: string | number) =>
                String(value ?? '')
                    .replace(/&/g, '&amp;')
                    .replace(/</g, '&lt;')
                    .replace(/>/g, '&gt;')

            const tableHtml = (
                headers: string[],
                rows: Array<Array<string | number>>,
            ) => `
      <table>
        <thead>
          <tr>${headers.map(h => `<th>${escapeHtml(h)}</th>`).join('')}</tr>
        </thead>
        <tbody>
          ${rows.map(row => `
            <tr>${row.map(value => `<td>${escapeHtml(value)}</td>`).join('')}</tr>
          `).join('')}
        </tbody>
      </table>
    `

            const html = `
      <h2>Inpatient Packages</h2>
      ${tableHtml(packageHeaders, packageRows)}
      <h2>Package Duration Pricing</h2>
      ${tableHtml(durationHeaders, durationRows)}
    `

            const doc = `<!doctype html>
      <html>
        <head>
          <meta charset="utf-8">
          <style>
            body { font-family: Arial, sans-serif; font-size: 11px; color: #111; margin: 16px; }
            h2 { font-size: 16px; margin: 20px 0 10px; }
            table { width: 100%; border-collapse: collapse; margin-bottom: 20px; }
            th, td { border: 1px solid #333; padding: 5px; text-align: left; }
            th { background: #f1f5f9; }
            @page { size: A4 landscape; margin: 10mm; }
          </style>
        </head>
        <body>${html}</body>
      </html>`

            if (mode === 'pdf') {
                const win = window.open('', '_blank')
                if (!win) {
                    toast.error('Allow pop-ups to export PDF.')
                    return
                }

                win.document.write(
                    doc + '<script>window.onload = () => window.print()</scr' + 'ipt>',
                )
                win.document.close()
                return
            }

            const blob = new Blob([doc], {
                type: 'application/vnd.ms-excel',
            })
            const url = URL.createObjectURL(blob)
            const link = document.createElement('a')
            link.href = url
            link.download = 'Inpatient_Package_Prices.xls'
            link.click()
            URL.revokeObjectURL(url)
        }
    }


    return (
        <div className="p-4">
            <div className="mb-5 flex flex-wrap gap-2 border-b border-slate-200 pb-4">
                {tabs.map((tab) => (
                    <button
                        key={tab.id}
                        type="button"
                        onClick={() => setActiveTab(tab.id)}
                        className={`rounded-lg border px-4 py-2 text-sm font-medium transition-colors ${activeTab === tab.id
                            ? 'border-primary bg-primary text-white'
                            : 'border-[#cbd5e1] bg-white text-slate-700 hover:bg-slate-50'
                            }`}
                    >
                        {tab.label}
                    </button>
                ))}
            </div>

            <div className="mb-4 flex flex-wrap items-center gap-2">
                <button
                    type="button"
                    onClick={() => exportMessage('pdf')}
                    disabled={loading || !data}
                    className="rounded-md border border-[#cbd5e1] bg-white px-3 py-2 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                    Export PDF
                </button>

                <button
                    type="button"
                    onClick={() => exportMessage('excel')}
                    disabled={loading || !data}
                    className="rounded-md border border-[#cbd5e1] bg-white px-3 py-2 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                    Export Excel
                </button>
            </div>

            {loading ? (
                <div className="py-8 text-center text-sm text-slate-500">
                    Loading prices…
                </div>
            ) : (
                <>
                    {activeTab === 'lab' && (
                        <PriceTable
                            headers={['Item Code', 'Test Name', 'IP Rate', 'OP Rate', ...labBranchHeaders]}
                            rows={labRows}
                            editableRates={labEditableRates}
                            rowClassNames={labRowClassNames}
                            onSaveRate={saveRate}
                        />
                    )}

                    {activeTab === 'services' && (
                        <PriceTable
                            headers={['Item Code', 'Service Name', 'Branch', 'IP Rate', 'OP Rate', ...categoryColumns]}
                            rows={serviceRows}
                            editableRates={serviceEditableRates}
                            onSaveRate={saveRate}
                        />
                    )}

                    {activeTab === 'packages' && (
                        <>
                            <h4 className="mb-3 font-semibold text-slate-800">
                                Inpatient Packages
                            </h4>

                            <PriceTable
                                headers={[
                                    'Package Name',
                                    'Room Category',
                                    'Days',
                                    'Base Rate',
                                    'Base Total',
                                    'Status',
                                ]}
                                rows={packageRows}
                                editableRates={packageEditableRates}
                                onSaveRate={saveRate}
                            />

                            <h4 className="mb-3 mt-5 font-semibold text-slate-800">
                                Package Duration Pricing
                            </h4>

                            <PriceTable
                                headers={[
                                    'Package Name',
                                    'Duration',
                                    'From Day',
                                    'To Day',
                                    'Amount',
                                ]}
                                rows={durationRows}
                                editableRates={durationEditableRates}
                                onSaveRate={saveRate}
                            />
                        </>
                    )}
                    {activeTab === 'insurance' && (
                        <PriceTable
                            headers={[
                                'Item Code',
                                'Insurance Company',
                                'Item Name',
                                'Price',
                                'Outpatient Discount',
                                'Inpatient Discount',
                                'Discount Apply',
                                'From Date',
                                'To Date',
                                'Service Type',
                            ]}
                            rows={insuranceRows}
                            editableRates={insuranceEditableRates}
                            onSaveRate={saveRate}
                        />
                    )}
                </>
            )}

            <ConfirmDialog
                open={!!pendingRate}
                title={pendingRate?.rate.kind === 'check' ? 'Confirm Discount Apply' : 'Confirm Price Change'}
                message={
                    pendingRate?.rate.kind === 'check'
                        ? `Turn Discount Apply ${pendingRate.value === '1' ? 'on' : 'off'}?`
                        : `Are you sure you want to update this value to ${pendingRate?.value}?`
                }
                confirmLabel="Update"
                cancelLabel="Cancel"
                variant="info"
                loading={savingRate}
                onConfirm={confirmSaveRate}
                onCancel={() => setPendingRate(null)}
            />

        </div>
    )
}