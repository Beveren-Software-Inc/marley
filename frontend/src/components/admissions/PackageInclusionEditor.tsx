import { useEffect, useState } from 'react'
import { Activity, Eye, FlaskConical, Plus, ShieldCheck, Stethoscope, X } from 'lucide-react'
import { fetchAdmissionInclusionOptions, type PackageInclusionSettings } from '../../services/inpatientRecords'

const icons = {
  include_lab_tests: FlaskConical,
  include_observation: Eye,
  include_therapy_sessions: Activity,
  include_consultations: Stethoscope,
  include_medical_supervision: ShieldCheck,
}

export function PackageInclusionEditor({ settings, disabled, editable, onChange }: {
  settings: PackageInclusionSettings
  disabled: boolean
  editable: boolean
  onChange: (key: keyof PackageInclusionSettings, included: boolean) => Promise<void>
}) {
  const [options, setOptions] = useState<Awaited<ReturnType<typeof fetchAdmissionInclusionOptions>>>([])
  const [open, setOpen] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let cancelled = false
    fetchAdmissionInclusionOptions().then((value) => {
      if (!cancelled) setOptions(value)
    }).catch(() => {
      if (!cancelled) setError('Unable to load package inclusion options')
    })
    return () => { cancelled = true }
  }, [])
  const available = options.filter(({ key }) => !settings[key])
  return (
    <div className="mt-3 border-t border-slate-200 pt-3">
      <p className="mb-2 text-xs font-medium text-slate-700">Package Includes</p>
      <div className="flex flex-wrap items-center gap-2">
        {options.filter(({ key }) => settings[key]).map(({ key, label }) => {
          const Icon = icons[key]
          return (
            <span key={key} className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700">
              <Icon className="h-3.5 w-3.5" aria-hidden />
              {label.replace(/^Include\s+/i, '')} Included
              {editable && <button type="button" disabled={disabled} aria-label={`Remove ${label}`} onClick={() => { void onChange(key, false) }} className="disabled:opacity-50">
                <X className="h-3.5 w-3.5" aria-hidden />
              </button>}
            </span>
          )
        })}
        {editable && <button type="button" aria-label="Add package inclusion" disabled={disabled || !available.length} onClick={() => setOpen(true)} className="inline-flex items-center rounded-full border border-emerald-200 p-1 text-emerald-700 disabled:opacity-50">
          <Plus className="h-4 w-4" aria-hidden />
        </button>}
      </div>
      {error && <p role="alert" className="mt-2 text-xs text-red-600">{error}</p>}
      {open && (
        <div className="fixed inset-0 z-[70] flex items-center justify-center bg-black/40 p-4" onClick={() => setOpen(false)}>
          <div role="dialog" aria-modal="true" aria-label="Add package inclusions" className="w-full max-w-sm rounded-xl bg-white p-5 shadow-xl" onClick={(event) => event.stopPropagation()}>
            <div className="mb-4 flex items-center justify-between">
              <h3 className="font-semibold text-slate-900">Add package inclusions</h3>
              <button type="button" aria-label="Close inclusion picker" onClick={() => setOpen(false)}><X className="h-5 w-5 text-slate-500" /></button>
            </div>
            <div className="space-y-2">
              {available.map(({ key, label }) => (
                <button key={key} type="button" disabled={disabled} onClick={() => { void onChange(key, true) }} className="flex w-full items-center justify-between rounded-lg border border-slate-200 px-3 py-2 text-left text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                  {label}<Plus className="h-4 w-4" aria-hidden />
                </button>
              ))}
              {!available.length && <p className="text-sm text-slate-500">All available inclusions are selected.</p>}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
