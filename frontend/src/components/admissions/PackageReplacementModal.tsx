import { RefreshCw } from 'lucide-react'
import type { PackageReplacementPreview, PackageReplacementRow } from '../../services/inpatientRecords'
import { ConfirmActionModal } from '../ui/ConfirmActionModal'

interface PackageReplacementModalProps {
  preview: PackageReplacementPreview
  currency: string
  loading: boolean
  onClose: () => void
  onConfirm: () => void
}

const formatDate = (value: string) =>
  new Date(`${value}T00:00:00`).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })

function ChargeList({ title, rows, total, money }: {
  title: string
  rows: PackageReplacementRow[]
  total: number
  money: (value: number) => string
}) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
      <ul className="mt-2 space-y-2">
        {rows.map((row) => (
          <li key={`${row.sales_order || row.package}-${row.from_date}`} className="flex items-start justify-between gap-3 text-sm">
            <div className="min-w-0 text-slate-700">
              <p>{row.package === '__custom__' ? 'Custom Package' : row.package}</p>
              <p className="text-xs text-slate-500">
                {formatDate(row.from_date)} → {formatDate(row.to_date)} · {row.days} day{row.days === 1 ? '' : 's'}
                {row.sales_order ? ` · ${row.sales_order}` : ''}
              </p>
            </div>
            <span className="shrink-0 font-medium tabular-nums text-slate-900">{money(row.amount)}</span>
          </li>
        ))}
      </ul>
      <p className="mt-3 flex justify-between border-t border-slate-200 pt-2 text-sm font-semibold text-slate-900">
        <span>Total</span>
        <span className="tabular-nums">{money(total)}</span>
      </p>
    </section>
  )
}

export function PackageReplacementModal({ preview, currency, loading, onClose, onConfirm }: PackageReplacementModalProps) {
  const money = (value: number) => `${currency} ${Number(value || 0).toFixed(3)}`
  return (
    <ConfirmActionModal
      open
      title="Charge these days again?"
      subtitle={`${preview.days} room day${preview.days === 1 ? ' is' : 's are'} already charged but not invoiced.`}
      icon={<RefreshCw className="h-5 w-5" aria-hidden />}
      tone="warning"
      loading={loading}
      confirmLabel="Change package"
      cancelLabel="Not now"
      onClose={onClose}
      onConfirm={onConfirm}
    >
      <ChargeList title="Will be cancelled" rows={preview.cancelled || []} total={preview.old_total || 0} money={money} />
      <ChargeList title="Will be charged" rows={preview.charges || []} total={preview.new_total || 0} money={money} />
      {preview.warnings?.map((warning) => (
        <p key={warning} className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">{warning}</p>
      ))}
    </ConfirmActionModal>
  )
}
