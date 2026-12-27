import { useEffect, useMemo, useState } from 'react'
import { AdmissionOtherServicesTab } from './AdmissionOtherServicesTab'
import { calculatePackagePrice, changeAdmissionPackage, previewPackageReplacement, replacePackage, type PackageReplacementPreview, type AdmissionPackageDetailsResponse, type InpatientPackage, getPackagePricingModes, type RoomPricingMode } from '../../services/inpatientRecords'
import { fetchDischargeDayRemoval, saveDischargeDayRemoval } from '../../services/dischargeDayRemoval'
import { PackageSelectionModal } from './PackageSelectionModal'
import { PackagePricingSelector } from './PackagePricingSelector'
import { PackageChangeHistory } from './PackageChangeHistory'
import { PackageReplacementModal } from './PackageReplacementModal'
import { toast } from '../../hooks/useToast'
import { useAuth } from '../../providers/AuthProvider'

const DISCHARGE_DAY_ROLES = ['Service Price Editor', 'System Manager', 'Administrator']

export const ModifyPackageModal = ({ admissionName, onClose }: {
  admissionName: string
  onClose: () => void
}) => {
  const [resolvedPackage, setResolvedPackage] = useState<InpatientPackage | null>(null)
  const [services, setServices] = useState<string[]>([])
  const [hydrated, setHydrated] = useState<string | null>(null)
  const [details, setDetails] = useState<AdmissionPackageDetailsResponse | null>(null)
  const [showPicker, setShowPicker] = useState(false)
  const [pendingPackage, setPendingPackage] = useState<InpatientPackage | null>(null)
  const [replacement, setReplacement] = useState<PackageReplacementPreview | null>(null)
  const [effectiveFrom, setEffectiveFrom] = useState(() => {
    const date = new Date()
    return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
  })
  const [pricingMode, setPricingMode] = useState<RoomPricingMode>('Daily')
  const [preview, setPreview] = useState<{ rate: number; periodPrice: number; source?: string } | null>(null)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [changing, setChanging] = useState(false)
  const [servicesDirty, setServicesDirty] = useState(true)
  const [changeError, setChangeError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const { user } = useAuth()
  const userRoles = user?.roles?.length ? user.roles : [user?.role, user?.role_profile_name].filter(Boolean) as string[]
  const canManageDischargeDay = userRoles.some((role) => DISCHARGE_DAY_ROLES.includes(role))
  const [removeDischargeDay, setRemoveDischargeDay] = useState(false)
  const [dischargeDayReason, setDischargeDayReason] = useState('')
  const [dischargeDayResult, setDischargeDayResult] = useState('')
  const [dischargeDayLoading, setDischargeDayLoading] = useState(false)
  const [dischargeDaySaving, setDischargeDaySaving] = useState(false)
  const [dischargeDayError, setDischargeDayError] = useState('')
  const modes = useMemo(() => pendingPackage ? getPackagePricingModes(pendingPackage) : [], [pendingPackage])
  const assignedMode = details?.admission.package_pricing_mode
  const latestChange = details?.package_changes?.[0]
  const assignedPeriodDays = assignedMode === 'Weekly' ? 7 : assignedMode === 'Monthly' ? 30 : 1
  const configuredPeriodPrice = assignedMode === 'Daily' ? details?.admission.rate_per_day
    : resolvedPackage?.duration_pricing?.find((row) => Number(row.from_day) === 1 && Number(row.to_day) === assignedPeriodDays)?.amount
  const assignedPeriodPrice = latestChange && latestChange.new_package === resolvedPackage?.name && latestChange.new_mode === assignedMode
    ? latestChange.new_package_price ?? configuredPeriodPrice
    : configuredPeriodPrice
  const formatPrice = (value: number) => value.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  const canChange = Boolean(details?.can_change_package && ['Admitted', 'Discharge Scheduled'].includes(details.admission.status))

  const selectPackage = (pkg: InpatientPackage) => {
    setShowPicker(false)
    setPendingPackage(pkg)
    const available = getPackagePricingModes(pkg)
    const current = details?.admission.package_pricing_mode
    setPricingMode(current && available.includes(current) ? current : available.includes('Weekly') ? 'Weekly' : 'Daily')
    setPreview(null)
  }

  useEffect(() => {
    if (!pendingPackage) return
    let cancelled = false
    setPreview(null)
    setPreviewLoading(false)
    setChangeError('')
    if (pendingPackage.name === '__custom__') {
      setPreview({ rate: pendingPackage.package_rate, periodPrice: pendingPackage.package_rate })
      return
    }
    setPreviewLoading(true)
    calculatePackagePrice(pendingPackage.name, 1, { pricingMode, admissionName,
      company: details?.admission.company }).then((result) => {
      if (!cancelled && result.daily_rate != null) setPreview({ rate: result.daily_rate, periodPrice: result.period_price ?? result.daily_rate * (pricingMode === 'Weekly' ? 7 : pricingMode === 'Monthly' ? 30 : 1), source: result.package_name })
    }).catch((error) => {
      if (!cancelled) setChangeError(error instanceof Error ? error.message : 'Unable to calculate package price')
    }).finally(() => { if (!cancelled) setPreviewLoading(false) })
    return () => { cancelled = true }
  }, [pendingPackage, pricingMode, admissionName, details?.admission.company])

  useEffect(() => {
    if (!canManageDischargeDay) return
    let cancelled = false
    setDischargeDayLoading(true)
    setDischargeDayError('')
    fetchDischargeDayRemoval(admissionName).then((record) => {
      if (cancelled) return
      setRemoveDischargeDay(Boolean(record.remove_day))
      setDischargeDayReason(record.reason || '')
      setDischargeDayResult(record.result || '')
    }).catch((error) => {
      if (!cancelled) setDischargeDayError(error instanceof Error ? error.message : 'Unable to load discharge day removal')
    }).finally(() => {
      if (!cancelled) setDischargeDayLoading(false)
    })
    return () => { cancelled = true }
  }, [admissionName, canManageDischargeDay])

  const applyPackageChange = async (confirmed?: PackageReplacementPreview) => {
    if (!pendingPackage || !preview || !effectiveFrom || servicesDirty || !canChange) return
    setChanging(true)
    setChangeError('')
    try {
      const args = { admissionName, packageName: pendingPackage.name, pricingMode, effectiveFrom,
        ratePerDay: pendingPackage.name === '__custom__' ? pendingPackage.package_rate : undefined }
      if (!confirmed) {
        const check = await previewPackageReplacement(args)
        if (check.required) {
          setReplacement(check)
          return
        }
      }
      const result = confirmed?.token
        ? await replacePackage(args, confirmed.token)
        : await changeAdmissionPackage(admissionName, args.packageName, args.ratePerDay, pricingMode, effectiveFrom)
      setDetails(result)
      setResolvedPackage(result.active_package)
      setPendingPackage(null)
      setRefreshKey((value) => value + 1)
      toast.success(result.message || 'Package changed successfully')
    } catch (error) {
      setChangeError(error instanceof Error ? error.message : 'Unable to change package')
    } finally {
      setChanging(false)
      if (confirmed) setReplacement(null)
    }
  }

  const saveDischargeDay = async () => {
    const reason = dischargeDayReason.trim()
    if (!reason) {
      setDischargeDayError('Reason is required')
      return
    }
    setDischargeDaySaving(true)
    setDischargeDayError('')
    try {
      const record = await saveDischargeDayRemoval(admissionName, removeDischargeDay, reason)
      setRemoveDischargeDay(Boolean(record.remove_day))
      setDischargeDayReason(record.reason || reason)
      setDischargeDayResult(record.result || '')
      toast.success(record.result || 'Discharge day removal saved')
    } catch (error) {
      setDischargeDayError(error instanceof Error ? error.message : 'Unable to save discharge day removal')
    } finally {
      setDischargeDaySaving(false)
    }
  }


  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
      <div role="dialog" aria-modal="true" aria-labelledby="modify-package-title" className="flex max-h-[90vh] w-full max-w-2xl flex-col rounded-lg bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-slate-200 p-6">
          <h2 id="modify-package-title" className="text-xl font-semibold text-slate-900">Modify Package</h2>
          <button type="button" onClick={onClose} disabled={changing} aria-label="Close" className="text-xl text-slate-500 hover:text-slate-700">×</button>
        </div>
        <div className="overflow-y-auto p-6">
          {resolvedPackage && (
            <section className="mb-5 rounded-lg border border-slate-200 bg-slate-50 p-4" aria-label="Currently assigned package">
              <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Currently assigned package</p>
              <p className="mt-1 text-base font-semibold text-slate-900">{resolvedPackage.package_name || resolvedPackage.name}</p>
              {details && <p className="mt-1 text-sm text-slate-600">{assignedMode || 'Legacy pricing'}{assignedPeriodPrice != null ? ` · ${formatPrice(Number(assignedPeriodPrice))} ${details.default_currency}` : ''}</p>}
              {latestChange?.effective_from && <p className="mt-1 text-xs text-slate-500">Rate effective from {latestChange.effective_from}</p>}
              <h3 className="mt-4 text-sm font-semibold text-slate-700">Included services</h3>
              {resolvedPackage.services?.length ? (
                <ul className="mt-2 flex flex-wrap gap-1.5">
                  {resolvedPackage.services.map((service, index) => (
                    <li key={`${service.reference || 'service'}-${index}`} className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-700">
                      {service.label || service.reference || service.service_type || 'Service'}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-2 text-xs text-slate-500">No services are included in this package.</p>
              )}
            </section>
          )}
          {canChange && (
            <section className="mb-5 rounded-lg border border-slate-200 p-4" aria-label="Change Package">
              <h3 className="text-base font-semibold text-slate-900">Change Package</h3>
              <p className="mt-1 text-xs text-slate-500">The new rate applies from Effective From. Earlier unbilled days keep their previous rate. If the date covers room days already charged but not invoiced, you can review and confirm charging them again.</p>
              <button type="button" disabled={changing} onClick={() => setShowPicker(true)}
                className="mt-3 rounded-md border border-primary px-3 py-2 text-sm font-medium text-primary hover:bg-primary/5">Select Package</button>
              {pendingPackage && <div className="mt-3 rounded-lg bg-slate-50 p-3">
                <p className="mb-2 text-sm font-semibold text-slate-900">{pendingPackage.package_name}</p>
                {modes.length > 0 && <PackagePricingSelector modes={modes} value={pricingMode} onChange={(mode) => { setPricingMode(mode); setPreview(null) }} disabled={changing} />}
                {previewLoading ? <p className="text-sm text-slate-500">Calculating rate...</p> : preview && <p className="text-sm text-slate-700">{pricingMode} · {formatPrice(preview.periodPrice)} {details?.default_currency || 'BHD'}</p>}
                <label className="mt-3 block text-sm font-medium text-slate-700">
                  Effective From <span className="text-red-500">*</span>
                  <input type="date" required value={effectiveFrom} onChange={(event) => setEffectiveFrom(event.target.value)} disabled={changing}
                    className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm" />
                </label>
                {servicesDirty && <p className="mt-2 text-xs text-amber-700">Save any Additional Services, Lab Tests or Observation edits with Update Quotation before changing the package.</p>}
                <button type="button" disabled={changing || previewLoading || !preview || !effectiveFrom || servicesDirty} onClick={() => void applyPackageChange()}
                  className="mt-3 rounded-md bg-primary px-4 py-2 text-sm font-medium text-white hover:bg-primary/90 disabled:opacity-50">{changing ? 'Please wait...' : 'Apply Package Change'}</button>
              </div>}
              {changeError && <p role="alert" className="mt-2 text-sm text-red-600">{changeError}</p>}
            </section>
          )}
          {canManageDischargeDay && (
            <section className="mb-5 rounded-lg border border-slate-200 p-4" aria-label="Remove Discharge Day From Bill">
              <h3 className="text-base font-semibold text-slate-900">Remove Discharge Day From Bill</h3>
              <p className="mt-1 text-xs text-slate-500">This stays available after the quotation is submitted. Saving updates the admission record; the package total is recalculated on the server.</p>
              {dischargeDayLoading ? (
                <p className="mt-3 text-sm text-slate-500">Loading discharge day setting...</p>
              ) : (
                <>
                  <label className="mt-3 flex items-center gap-2 text-sm font-medium text-slate-700">
                    <input
                      type="checkbox"
                      checked={removeDischargeDay}
                      onChange={(event) => setRemoveDischargeDay(event.target.checked)}
                      disabled={dischargeDaySaving}
                      className="h-4 w-4 rounded border-slate-300"
                    />
                    Remove Discharge Day From Bill
                  </label>
                  <label className="mt-3 block text-sm font-medium text-slate-700">
                    Reason <span className="text-red-500">*</span>
                    <textarea
                      required
                      value={dischargeDayReason}
                      onChange={(event) => setDischargeDayReason(event.target.value)}
                      disabled={dischargeDaySaving}
                      rows={3}
                      className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm"
                    />
                  </label>
                  <button
                    type="button"
                    disabled={dischargeDaySaving || !dischargeDayReason.trim()}
                    onClick={() => void saveDischargeDay()}
                    className="mt-3 rounded-md bg-primary px-4 py-2 text-sm font-medium text-white hover:bg-primary/90 disabled:opacity-50"
                  >
                    {dischargeDaySaving ? 'Saving...' : 'Save Discharge Day'}
                  </button>
                  {dischargeDayResult && (
                    <p className="mt-3 rounded-md bg-slate-50 px-3 py-2 text-sm text-slate-700">{dischargeDayResult}</p>
                  )}
                </>
              )}
              {dischargeDayError && <p role="alert" className="mt-2 text-sm text-red-600">{dischargeDayError}</p>}
            </section>
          )}
          <AdmissionOtherServicesTab
            admissionName={admissionName}
            selectedPackage={null}
            onResolvedPackageChange={setResolvedPackage}
            onPackageDetailsChange={setDetails}
            onDirtyChange={setServicesDirty}
            selectedServices={services}
            onSelectedServicesChange={setServices}
            refreshKey={refreshKey}
            otherServicesHydrated={hydrated}
            setOtherServicesHydrated={setHydrated}
            requireExistingQuotation
          />
          <PackageChangeHistory changes={details?.package_changes || []} currency={details?.default_currency} />
        </div>
        <div className="flex justify-end border-t border-slate-200 px-6 py-4">
          <button type="button" disabled={changing} onClick={onClose} className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50">Close</button>
        </div>
      </div>
      {replacement && <PackageReplacementModal preview={replacement} currency={details?.default_currency || 'BHD'}
        loading={changing} onClose={() => { if (!changing) setReplacement(null) }} onConfirm={() => void applyPackageChange(replacement)} />}
      {showPicker && <PackageSelectionModal admissionNo={admissionName} currentPackage={resolvedPackage?.name}
        currentRate={resolvedPackage?.name === '__custom__' ? details?.admission.rate_per_day : undefined}
        onSelect={selectPackage} onClose={() => setShowPicker(false)} />}
    </div>
  )
}
