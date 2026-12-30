import { useState, useEffect, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { CreatePatientModal } from './CreatePatientModal'
import { PatientAlertsBanner } from './PatientAlertsBanner'
import {
  searchPatients,
  fetchPatientsPaginated,
  fetchPatientDisplayName,
  formatPatientSearchLabel,
  type PatientListItem,
} from '../../services/patients'
import { useCareContext } from '../../providers/CareContextProvider'
import { useCareModeSelection } from '../../hooks/useCareModeSelection'
import { useAuth } from '../../providers/AuthProvider'
import { isDoctorRole } from '../../config/permissions'
import { toast } from '../../hooks/useToast'
import { fetchPatientVisitsFull } from '../../services/patientVisits'
import {
  ACTIVE_ADMISSION_STATUS_FILTER,
  fetchInpatientRecords,
  getPatientActiveAdmission,
} from '../../services/inpatientRecords'
import { formatAdmissionDateSpan } from '../../utils/admissionDateTime'
import { IpAdmissionDateBadge } from '../layout/IpAdmissionDateBadge'

type SecondaryResult = {
  value: string
  label: string
  meta?: string
  patient?: string
  patient_name?: string
}

const VISIT_PAGE_SIZE = 50

/** Header visit picker: scoped to navbar branch when one is selected; skips billing totals for speed. */
async function fetchVisitPage(patient: string, search: string, offset: number, costCenter?: string) {
  const response = await fetchPatientVisitsFull(
    patient || undefined,
    search.trim() || undefined,
    undefined,
    undefined,
    undefined,
    undefined,
    undefined,
    VISIT_PAGE_SIZE,
    offset,
    costCenter,
    undefined,
    undefined,
    false,
  )
  const rows: SecondaryResult[] = response.data.map((v) => ({
    value: v.value,
    label: v.value,
    patient: v.patient,
    patient_name: v.patient_name,
    meta: [v.encounter_date, v.status, v.visit_type_label || v.visit_type].filter(Boolean).join(' • '),
  }))
  return { rows, total: response.total_count }
}

interface PatientSearchProps {
  selectedPatient: string
  onPatientSelect: (patient: string | undefined) => void
  patients?: string[]
  showAlertsBanner?: boolean
  /** When false, this instance does not portal PatientAlertsBanner (avoids duplicate modals). */
  renderAlertsPortal?: boolean
  /** Mobile nav menu button — header is menu + patient only; OP/IP lives in sidebar. */
  leadingSlot?: ReactNode
  /** Do not re-select patient from localStorage on mount (e.g. pharmacy discharge queue). */
  skipStoredPatientRestore?: boolean
}

const STORAGE_KEYS = {
  SELECTED_PATIENT: 'patientSearch_selectedPatient',
  SELECTED_PATIENT_NAME: 'patientSearch_selectedPatientName',
  ACTIVE_MODE: 'patientSearch_activeMode',
  ACTIVE_VISIT: 'patientSearch_activeVisit',
  ACTIVE_ADMISSION: 'patientSearch_activeAdmission',
  ACTIVE_VISIT_LABEL: 'patientSearch_activeVisitLabel',
  ACTIVE_ADMISSION_LABEL: 'patientSearch_activeAdmissionLabel',
} as const

const getStoredValue = (key: string, defaultValue: string = ''): string => {
  if (typeof window === 'undefined') return defaultValue
  try {
    return localStorage.getItem(key) || defaultValue
  } catch {
    return defaultValue
  }
}

const setStoredValue = (key: string, value: string): void => {
  if (typeof window === 'undefined') return
  try {
    if (value) {
      localStorage.setItem(key, value)
    } else {
      localStorage.removeItem(key)
    }
  } catch {
    // Silently fail if localStorage is unavailable
  }
}

const clearPatientData = (): void => {
  if (typeof window === 'undefined') return
  try {
    localStorage.removeItem(STORAGE_KEYS.SELECTED_PATIENT)
    localStorage.removeItem(STORAGE_KEYS.SELECTED_PATIENT_NAME)
    localStorage.removeItem(STORAGE_KEYS.ACTIVE_VISIT)
    localStorage.removeItem(STORAGE_KEYS.ACTIVE_ADMISSION)
    localStorage.removeItem(STORAGE_KEYS.ACTIVE_VISIT_LABEL)
    localStorage.removeItem(STORAGE_KEYS.ACTIVE_ADMISSION_LABEL)
  } catch {
    // Silently fail if localStorage is unavailable
  }
}

export const PatientSearch = ({
  selectedPatient,
  onPatientSelect,
  showAlertsBanner = true,
  renderAlertsPortal = true,
  leadingSlot,
  skipStoredPatientRestore = false,
}: PatientSearchProps) => {
  const {
    mode,
    setMode,
    setActiveVisit,
    setActiveAdmission,
    activeVisit,
    activeAdmission,
    setSelectedPatient: setGlobalPatient,
    costCenterCareScope,
    isIOPVisit,
    userCostCenter,
  } = useCareContext()
  const { selectOp, selectIp } = useCareModeSelection()
  const isMobileHeader = Boolean(leadingSlot)
  const [patientQuery, setPatientQuery] = useState('')
  const [patientOpen, setPatientOpen] = useState(false)
  const [showCreatePatient, setShowCreatePatient] = useState(false)
  const [patients, setPatients] = useState<PatientListItem[]>([])
  const [fullDirectoryRestricted, setFullDirectoryRestricted] = useState(false)
  const [loading, setLoading] = useState(false)
  const [selectedPatientName, setSelectedPatientName] = useState<string>('')
  const [secondaryQuery, setSecondaryQuery] = useState('')
  const [secondaryOpen, setSecondaryOpen] = useState(false)
  const [secondaryLoading, setSecondaryLoading] = useState(false)
  const [secondaryResults, setSecondaryResults] = useState<SecondaryResult[]>([])
  const [secondaryTotal, setSecondaryTotal] = useState(0)
  const [secondaryLoadingMore, setSecondaryLoadingMore] = useState(false)
  /** Bumped on every new search, so a slower answer to an older search is dropped. */
  const secondarySearchRef = useRef(0)
  const [isHydrated, setIsHydrated] = useState(false)

  // Refs for click outside handling
  const patientContainerRef = useRef<HTMLDivElement>(null)
  const secondaryContainerRef = useRef<HTMLDivElement>(null)

  /** Hidden until the user explicitly picks a patient (not when restoring from localStorage on refresh). */
  const [alertsBannerDismissed, setAlertsBannerDismissed] = useState(true)
  const [alertsCanDismiss, setAlertsCanDismiss] = useState(true)
  const [patientHasActiveAdmission, setPatientHasActiveAdmission] = useState<boolean | null>(null)

  const { user } = useAuth()
  const userRoles =
    user?.roles && user.roles.length > 0
      ? user.roles
      : user?.role
        ? [user.role]
        : []
  const isDoctor = isDoctorRole(userRoles)

  useEffect(() => {
    if (!selectedPatient || !isDoctor) {
      setPatientHasActiveAdmission(null)
      return
    }
    let cancelled = false
    setPatientHasActiveAdmission(null)
    void getPatientActiveAdmission(selectedPatient)
      .then((admission) => {
        if (!cancelled) setPatientHasActiveAdmission(Boolean(admission))
      })
      .catch(() => {
        if (!cancelled) setPatientHasActiveAdmission(false)
      })
    return () => {
      cancelled = true
    }
  }, [selectedPatient, isDoctor])

  /**
   * Doctors must record warnings/allergies before closing alerts only when the
   * patient has an active inpatient admission. OP / newly created patients can
   * still see the banner, but closing is not blocked.
   * While admission status is loading (`null`), keep close blocked so an
   * admitted patient cannot be dismissed before the check finishes.
   */
  const enforceDoctorWarnings =
    isDoctor && Boolean(selectedPatient) && patientHasActiveAdmission !== false

  const tryDismissAlerts = () => {
    if (!alertsCanDismiss) {
      toast.error('Record at least one warning or allergy before closing.')
      return
    }
    setAlertsBannerDismissed(true)
  }

  const showPatientAlertsFromUserAction = () => {
    if (!showAlertsBanner) return
    if (enforceDoctorWarnings) setAlertsCanDismiss(false)
    setAlertsBannerDismissed(false)
  }

  // Click outside handler for patient dropdown
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (patientContainerRef.current && !patientContainerRef.current.contains(event.target as Node)) {
        setPatientOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  // Click outside handler for secondary dropdown
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (secondaryContainerRef.current && !secondaryContainerRef.current.contains(event.target as Node)) {
        setSecondaryOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  useEffect(() => {
    if (typeof window === 'undefined') return

    const storedPatient = getStoredValue(STORAGE_KEYS.SELECTED_PATIENT)
    const storedPatientName = getStoredValue(STORAGE_KEYS.SELECTED_PATIENT_NAME)
    const storedMode = getStoredValue(STORAGE_KEYS.ACTIVE_MODE) as 'OP' | 'IP' | ''
    const storedVisit = getStoredValue(STORAGE_KEYS.ACTIVE_VISIT)
    const storedAdmission = getStoredValue(STORAGE_KEYS.ACTIVE_ADMISSION)
    const storedVisitLabel = getStoredValue(STORAGE_KEYS.ACTIVE_VISIT_LABEL)
    const storedAdmissionLabel = getStoredValue(STORAGE_KEYS.ACTIVE_ADMISSION_LABEL)

    if (!skipStoredPatientRestore && !selectedPatient && storedPatient) {
      onPatientSelect(storedPatient)
      setSelectedPatientName(storedPatientName)
      setPatientQuery(storedPatientName)
    }

    if (storedMode === 'OP' || storedMode === 'IP') {
      setMode(storedMode)
    }

    if (storedMode === 'OP' && storedVisit) {
      setActiveVisit(storedVisit)
      setSecondaryQuery(storedVisitLabel)
      // Re-persist the label: aligning the patient (above) clears any encounter text
      // stored for the previous patient.
      setStoredValue(STORAGE_KEYS.ACTIVE_VISIT_LABEL, storedVisitLabel)
    } else if (storedMode === 'IP' && storedAdmission) {
      setActiveAdmission(storedAdmission)
      setSecondaryQuery(storedAdmissionLabel)
      setStoredValue(STORAGE_KEYS.ACTIVE_ADMISSION_LABEL, storedAdmissionLabel)
    }

    setIsHydrated(true)
  }, [])

  /** Align with Branch care type after server load — also clears secondary OP/IP picker state. */
  useEffect(() => {
    if (costCenterCareScope === 'op_only') {
      setMode('OP')
      setActiveAdmission(undefined)
      setSecondaryQuery('')
      try {
        localStorage.removeItem(STORAGE_KEYS.ACTIVE_ADMISSION)
        localStorage.removeItem(STORAGE_KEYS.ACTIVE_ADMISSION_LABEL)
      } catch {
        /* ignore */
      }
    } else if (costCenterCareScope === 'ip_only') {
      setMode('IP')
      setActiveVisit(undefined)
      setSecondaryQuery('')
      try {
        localStorage.removeItem(STORAGE_KEYS.ACTIVE_VISIT)
        localStorage.removeItem(STORAGE_KEYS.ACTIVE_VISIT_LABEL)
      } catch {
        /* ignore */
      }
    }
  }, [costCenterCareScope, setMode, setActiveAdmission, setActiveVisit])

  useEffect(() => {
    if (!selectedPatient) {
      setAlertsBannerDismissed(true)
    }
  }, [selectedPatient])

  useEffect(() => {
    setStoredValue(STORAGE_KEYS.ACTIVE_MODE, mode ?? '')
  }, [mode])

  const careModeChangeInitialized = useRef(false)
  useEffect(() => {
    if (!careModeChangeInitialized.current) {
      careModeChangeInitialized.current = true
      return
    }
    if (mode === 'OP' && activeVisit) return
    if (mode === 'IP' && activeAdmission) return
    setSecondaryQuery('')
    setSecondaryOpen(false)
  }, [mode, activeVisit, activeAdmission])

  /** Reflect visit/admission picked elsewhere (e.g. patient visit list click) in the header field. */
  useEffect(() => {
    if (!isHydrated) return
    if (mode === 'OP' && activeVisit) {
      const storedLabel = getStoredValue(STORAGE_KEYS.ACTIVE_VISIT_LABEL)
      const next = storedLabel || activeVisit
      setSecondaryQuery((prev) => (prev === next ? prev : next))
    } else if (mode === 'IP' && activeAdmission) {
      const storedLabel = getStoredValue(STORAGE_KEYS.ACTIVE_ADMISSION_LABEL)
      const next = storedLabel || activeAdmission
      setSecondaryQuery((prev) => (prev === next ? prev : next))
    }
  }, [isHydrated, mode, activeVisit, activeAdmission])

  const handleOpModeClick = () => {
    selectOp()
    setSecondaryQuery('')
    setSecondaryOpen(false)
  }

  const handleIpModeClick = () => {
    selectIp()
    setSecondaryQuery('')
    setSecondaryOpen(false)
  }

  useEffect(() => {
    let cancelled = false

    if (!selectedPatient) {
      setSelectedPatientName('')
      setPatientQuery('')
      clearPatientData()
      return () => {
        cancelled = true
      }
    }

    // Show the cached label instantly (avoids flashing the raw file number) — but only
    // when it was stored for this exact patient, and always refresh it below so a stale
    // entry can never stick to a different patient.
    const storedId = getStoredValue(STORAGE_KEYS.SELECTED_PATIENT)
    const storedName = getStoredValue(STORAGE_KEYS.SELECTED_PATIENT_NAME)
    const cacheMatchesPatient =
      storedId === selectedPatient && Boolean(storedName) && storedName !== selectedPatient
    if (cacheMatchesPatient) {
      setSelectedPatientName(storedName)
      setPatientQuery(storedName)
    }

    setStoredValue(STORAGE_KEYS.SELECTED_PATIENT, selectedPatient)

    const loadPatientName = async () => {
      try {
        const { patient_name: fullName, file_number: fileNumber } = await fetchPatientDisplayName(selectedPatient)
        if (cancelled) return
        const display = formatPatientSearchLabel(fullName, fileNumber, selectedPatient)
        setSelectedPatientName(display)
        setPatientQuery(display)
        setStoredValue(STORAGE_KEYS.SELECTED_PATIENT_NAME, display)
      } catch (error) {
        if (cancelled) return
        console.error('Failed to load patient name:', error)
        if (cacheMatchesPatient) return
        setSelectedPatientName(selectedPatient)
        setPatientQuery(selectedPatient)
        setStoredValue(STORAGE_KEYS.SELECTED_PATIENT_NAME, selectedPatient)
      }
    }
    loadPatientName()

    return () => {
      cancelled = true
    }
  }, [selectedPatient])

  useEffect(() => {
    if (!patientOpen) return

    const search = async () => {
      setLoading(true)
      try {
        let results: PatientListItem[] = []
        if (patientQuery.trim() === '') {
          const page = await fetchPatientsPaginated(20, 0)
          results = page.data
          setFullDirectoryRestricted(Boolean(page.full_directory_restricted))
        } else {
          setFullDirectoryRestricted(false)
          results = await searchPatients(patientQuery, 20)
        }
        setPatients(results)
      } catch (error) {
        console.error('Failed to fetch/search patients:', error)
        setPatients([])
      } finally {
        setLoading(false)
      }
    }

    const timeoutId = setTimeout(() => {
      search()
    }, patientQuery.trim() === '' ? 0 : 300)

    return () => clearTimeout(timeoutId)
  }, [patientQuery, patientOpen])

  const hasPatient = Boolean(selectedPatient)

  useEffect(() => {
    const searchId = ++secondarySearchRef.current
    const isCurrent = () => searchId === secondarySearchRef.current
    setSecondaryTotal(0)
    setSecondaryLoadingMore(false)
    if (!secondaryOpen || (mode !== 'OP' && mode !== 'IP')) {
      setSecondaryResults([])
      setSecondaryLoading(false)
      return
    }

    setSecondaryLoading(true)
    const delay = secondaryQuery.trim() === '' ? 0 : 300
    const t = setTimeout(async () => {
      try {
        if (mode === 'OP') {
          const { rows, total } = await fetchVisitPage(
            selectedPatient,
            secondaryQuery,
            0,
            userCostCenter || undefined,
          )
          if (!isCurrent()) return
          setSecondaryResults(rows)
          setSecondaryTotal(total)
        } else if (mode === 'IP') {
          // Keep patients who are only waiting on discharge: "Discharge Scheduled"
          // admissions are still in-house, so the IP picker must list them too.
          const admissionsResponse = await fetchInpatientRecords(
            ACTIVE_ADMISSION_STATUS_FILTER,
            secondaryQuery || undefined,
            selectedPatient || undefined,
            undefined,
            undefined,
            undefined,
            undefined,
            undefined,
            undefined,
            userCostCenter || undefined,
          )
          if (!isCurrent()) return
          const admissions = admissionsResponse.data
          setSecondaryResults(
            admissions.slice(0, 30).map((a) => {
              const dateSpan = formatAdmissionDateSpan(a)
              return {
                value: a.name,
                label: a.name,
                patient: a.patient,
                patient_name: a.patient_name,
                meta: [dateSpan, a.status].filter(Boolean).join(' • '),
              }
            })
          )
        } else {
          setSecondaryResults([])
        }
      } catch (err) {
        if (!isCurrent()) return
        console.error('Failed to load contextual records', err)
        setSecondaryResults([])
      } finally {
        if (isCurrent()) setSecondaryLoading(false)
      }
    }, delay)

    return () => {
      clearTimeout(t)
      secondarySearchRef.current += 1
    }
  }, [secondaryQuery, secondaryOpen, hasPatient, mode, selectedPatient, userCostCenter])

  const loadMoreVisits = async () => {
    const searchId = secondarySearchRef.current
    setSecondaryLoadingMore(true)
    try {
      const { rows, total } = await fetchVisitPage(
        selectedPatient,
        secondaryQuery,
        secondaryResults.length,
        userCostCenter || undefined,
      )
      if (searchId !== secondarySearchRef.current) return
      setSecondaryResults((prev) => [...prev, ...rows])
      setSecondaryTotal(total)
    } catch (err) {
      if (searchId !== secondarySearchRef.current) return
      console.error('Failed to load more visits', err)
      toast.error('Failed to load more visits')
    } finally {
      if (searchId === secondarySearchRef.current) setSecondaryLoadingMore(false)
    }
  }

  const handleClearSecondary = () => {
    setSecondaryQuery('')
    setSecondaryOpen(false)
    if (mode === 'OP') {
      setActiveVisit(undefined)
      setStoredValue(STORAGE_KEYS.ACTIVE_VISIT, '')
      setStoredValue(STORAGE_KEYS.ACTIVE_VISIT_LABEL, '')
    } else if (mode === 'IP') {
      setActiveAdmission(undefined)
      setStoredValue(STORAGE_KEYS.ACTIVE_ADMISSION, '')
      setStoredValue(STORAGE_KEYS.ACTIVE_ADMISSION_LABEL, '')
    }
  }

  const hasSecondarySelection =
    Boolean(secondaryQuery) ||
    (mode === 'OP' && Boolean(activeVisit)) ||
    (mode === 'IP' && Boolean(activeAdmission))

  const alertsPortal =
    renderAlertsPortal &&
    showAlertsBanner &&
    selectedPatient &&
    !alertsBannerDismissed &&
    typeof document !== 'undefined' &&
    document.getElementById('patient-alerts-portal')
      ? createPortal(
          <>
            <button
              type="button"
              className={`fixed inset-0 top-[var(--app-topbar-height,60px)] left-0 right-0 bottom-0 z-30 md:left-[var(--app-sidebar-width,240px)] backdrop-blur-md bg-slate-900/10 focus:outline-none ${
                alertsCanDismiss ? 'cursor-default' : 'cursor-not-allowed'
              }`}
              onClick={tryDismissAlerts}
              aria-label="Close patient alerts"
            />
            <div className="relative z-40">
              <PatientAlertsBanner
                patient={selectedPatient}
                patientName={selectedPatientName || undefined}
                dismissed={alertsBannerDismissed}
                onDismiss={tryDismissAlerts}
                visible={Boolean(selectedPatient)}
                enforceWarnings={enforceDoctorWarnings}
                enforceWarningsPending={
                  isDoctor && Boolean(selectedPatient) && patientHasActiveAdmission === null
                }
                onDismissabilityChange={setAlertsCanDismiss}
              />
            </div>
          </>,
          document.getElementById('patient-alerts-portal')!
        )
      : null

  if (!isHydrated) {
    return (
      <div className="w-full max-w-full md:max-w-xl">
        {isMobileHeader ? (
          <div className="grid grid-cols-[2.5rem_1fr] gap-x-2 gap-y-2 w-full">
            <div className="col-start-1 row-start-1">{leadingSlot}</div>
            <div className="col-start-2 row-start-1 h-9 rounded-md bg-white/10" />
          </div>
        ) : (
          <div className="flex items-center gap-2">
            <div className="h-9 flex-1 rounded-md bg-white/10" />
          </div>
        )}
      </div>
    )
  }

  const secondarySearchField =
    mode === 'OP' || mode === 'IP' ? (
      <div className="relative min-w-0 w-full" ref={secondaryContainerRef}>
        <input
          type="text"
          value={secondaryQuery}
          onChange={(e) => {
            const newValue = e.target.value
            setSecondaryQuery(newValue)
            if (newValue === '') {
              setSecondaryOpen(false)
              if (mode === 'OP') {
                setActiveVisit(undefined)
                setStoredValue(STORAGE_KEYS.ACTIVE_VISIT, '')
                setStoredValue(STORAGE_KEYS.ACTIVE_VISIT_LABEL, '')
              } else if (mode === 'IP') {
                setActiveAdmission(undefined)
                setStoredValue(STORAGE_KEYS.ACTIVE_ADMISSION, '')
                setStoredValue(STORAGE_KEYS.ACTIVE_ADMISSION_LABEL, '')
              }
            } else {
              setSecondaryOpen(true)
            }
          }}
          onFocus={() => setSecondaryOpen(true)}
          placeholder={mode === 'OP' ? 'Search for Visits' : 'Search for Admissions'}
          className="w-full rounded-md border border-white/60 bg-white/10 px-2 py-1.5 pr-8 text-xs text-white placeholder:text-white/70 focus:outline-none focus:ring-2 focus:ring-white"
        />
        {hasSecondarySelection && (
          <button
            type="button"
            onClick={(e) => {
              e.preventDefault()
              e.stopPropagation()
              handleClearSecondary()
            }}
            className="absolute inset-y-0 right-2 flex items-center text-white/70 hover:text-white transition-colors p-0.5"
            title={mode === 'OP' ? 'Clear visit selection' : 'Clear admission selection'}
            aria-label={mode === 'OP' ? 'Clear visit selection' : 'Clear admission selection'}
          >
            <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
            </svg>
          </button>
        )}
        {secondaryOpen && (
          <div className="absolute z-40 mt-1 w-full min-w-[240px] rounded-md border border-slate-200 bg-white shadow-lg max-h-64 overflow-auto text-slate-900">
            {secondaryLoading ? (
              <div className="px-3 py-2 text-xs text-slate-500">
                {mode === 'OP' ? 'Loading visits…' : 'Loading admissions…'}
              </div>
            ) : secondaryResults.length > 0 ? (
              <>
              {secondaryResults.map((row) => (
                <button
                  key={row.value}
                  type="button"
                  className="w-full text-left px-3 py-2 text-sm hover:bg-blue-50"
                  onClick={() => {
                    setSecondaryQuery(row.label)
                    // Align the patient FIRST: selecting a patient clears any
                    // encounter picked for the previously selected patient.
                    if (row.patient && row.patient !== selectedPatient) {
                      onPatientSelect(row.patient)
                      setGlobalPatient(row.patient)
                      void fetchPatientDisplayName(row.patient).then(({ patient_name, file_number }) => {
                        const display = formatPatientSearchLabel(
                          patient_name || row.patient_name || row.patient || '',
                          file_number,
                          row.patient
                        )
                        setSelectedPatientName(display)
                        setPatientQuery(display)
                        setStoredValue(STORAGE_KEYS.SELECTED_PATIENT_NAME, display)
                      })
                      showPatientAlertsFromUserAction()
                    }
                    if (mode === 'OP') {
                      setActiveVisit(row.value)
                      setStoredValue(STORAGE_KEYS.ACTIVE_VISIT, row.value)
                      setStoredValue(STORAGE_KEYS.ACTIVE_VISIT_LABEL, row.label)
                    } else if (mode === 'IP') {
                      setActiveAdmission(row.value)
                      setStoredValue(STORAGE_KEYS.ACTIVE_ADMISSION, row.value)
                      setStoredValue(STORAGE_KEYS.ACTIVE_ADMISSION_LABEL, row.label)
                    }
                    setSecondaryOpen(false)
                  }}
                >
                  <div className="font-medium">{row.label}</div>
                  {row.meta && <div className="text-xs text-slate-500 mt-0.5">{row.meta}</div>}
                </button>
              ))}
              {mode === 'OP' && secondaryTotal > secondaryResults.length && (
                <button
                  type="button"
                  disabled={secondaryLoadingMore}
                  onClick={() => void loadMoreVisits()}
                  className="w-full border-t border-slate-200 px-3 py-2 text-center text-xs font-medium text-primary hover:bg-blue-50 disabled:opacity-50"
                >
                  {secondaryLoadingMore
                    ? 'Loading…'
                    : `Load more (${secondaryResults.length} of ${secondaryTotal})`}
                </button>
              )}
              </>
            ) : (
              <div className="px-3 py-2 text-xs text-slate-500">
                {secondaryQuery
                  ? mode === 'OP'
                    ? 'No visits match your search.'
                    : 'No admissions match your search.'
                  : selectedPatient
                    ? mode === 'OP'
                      ? 'No visits found for this patient.'
                      : 'No admissions found for this patient.'
                    : mode === 'OP'
                      ? 'Type to search visits…'
                      : 'Type to search admissions…'}
              </div>
            )}
          </div>
        )}
      </div>
    ) : null

  const opButton =
    costCenterCareScope !== 'ip_only' ? (
      <button
        type="button"
        onClick={handleOpModeClick}
        className={`shrink-0 px-2.5 py-1 rounded-full text-[10px] md:text-xs font-semibold border transition-colors ${
          mode === 'OP'
            ? 'bg-green-200 text-primary border-green-200/80 shadow-sm'
            : 'bg-white/10 text-white/90 border-white/40 hover:bg-white/20'
        }`}
      >
        OP{mode === 'OP' && isIOPVisit ? ' · IOP' : ''}
      </button>
    ) : null

  const ipButton =
    costCenterCareScope !== 'op_only' ? (
      <button
        type="button"
        onClick={handleIpModeClick}
        className={`shrink-0 px-2.5 py-1 rounded-full text-[10px] md:text-xs font-semibold border transition-colors ${
          mode === 'IP'
            ? 'bg-green-200 text-primary border-green-200/80 shadow-sm'
            : 'bg-white/10 text-white/90 border-white/40 hover:bg-white/20'
        }`}
      >
        IP
      </button>
    ) : null

  const secondaryWithDates =
    mode === 'OP' || mode === 'IP' ? (
      <div className="flex w-full min-w-0 items-center gap-2 md:w-auto md:shrink-0">
        <div className="min-w-0 flex-1 md:w-44 md:flex-none md:shrink-0">
          {secondarySearchField}
        </div>
        {mode === 'IP' && activeAdmission ? <IpAdmissionDateBadge /> : null}
      </div>
    ) : null

  // ✅ Full clear: resets local state, context (patient + visit + admission), and localStorage
  const handleClearPatient = () => {
    setAlertsBannerDismissed(true)
    onPatientSelect(undefined)
    setGlobalPatient(undefined)
    setSelectedPatientName('')
    setPatientQuery('')
    setSecondaryQuery('')
    setPatientOpen(false)
    setSecondaryOpen(false)
    setActiveVisit(undefined)
    setActiveAdmission(undefined)
    clearPatientData()
  }

  const patientField = (
            <div className="relative min-w-0 w-full" ref={patientContainerRef}>
            <input
              value={patientQuery}
              onChange={(e) => {
                const value = e.target.value
                setPatientQuery(value)
                if (value === '') {
                  setPatientOpen(false)
                  if (selectedPatient) {
                    onPatientSelect(undefined)
                    setGlobalPatient(undefined)
                    setSelectedPatientName('')
                    // ✅ Also reset visit/admission context and localStorage when typing clears the input
                    setActiveVisit(undefined)
                    setActiveAdmission(undefined)
                    setSecondaryQuery('')
                    clearPatientData()
                  }
                } else {
                  setPatientOpen(true)
                  if (selectedPatient && value !== selectedPatientName) {
                    onPatientSelect(undefined)
                    setGlobalPatient(undefined)
                  }
                }
              }}
              onFocus={() => setPatientOpen(true)}
              placeholder={selectedPatientName || 'Search Patient by File No. / Name / CPR No. / Mobile'}
              title="Search Patient by File No. / Name / CPR No."
              aria-label="Search Patient by File No. / Name / CPR No."
              className="w-full rounded-md border border-primary/40 pl-2 md:pl-3 pr-20 md:pr-24 py-1.5 md:py-2 text-[11px] leading-4 md:text-xs md:leading-5 text-slate-900 shadow-sm focus:outline-none focus:ring-2 focus:ring-white focus:border-white"
            />
            <div className="absolute inset-y-0 right-2 flex items-center gap-1">
              {selectedPatient && (
                <button
                  type="button"
                  onClick={(e) => {
                    e.preventDefault()
                    e.stopPropagation()
                    handleClearPatient()
                  }}
                  className="text-slate-400 hover:text-slate-600 transition-colors p-0.5"
                  title="Clear patient"
                >
                  <svg
                    className="w-4 h-4"
                    fill="none"
                    viewBox="0 0 24 24"
                    stroke="currentColor"
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      strokeWidth={2}
                      d="M6 18L18 6M6 6l12 12"
                    />
                  </svg>
                </button>
              )}
              <button
                type="button"
                onClick={() => setShowCreatePatient(true)}
                className="w-7 h-7 md:w-8 md:h-8 rounded-md text-primary bg-white flex items-center justify-center hover:bg-primary/30 transition-colors flex-shrink-0"
                title="Create New Patient"
              >
                <svg
                  className="w-4 h-4 md:w-5 md:h-5"
                  fill="none"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={2}
                    d="M12 4v16m8-8H4"
                  />
                </svg>
              </button>
            </div>
            {patientOpen && (
              <div className="absolute z-40 mt-1 w-full rounded-md border border-slate-200 bg-white shadow-lg max-h-56 overflow-auto text-slate-900">
                {loading ? (
                  <div className="px-3 py-2 text-xs text-slate-500">Loading patients...</div>
                ) : patients.length > 0 ? (
                  patients.map((patient) => (
                    <button
                      key={patient.name}
                      type="button"
                      className="w-full text-left px-3 py-2 text-sm hover:bg-blue-50"
                      onClick={() => {
                        const patientName = patient.patient_name || patient.name
                        const display = formatPatientSearchLabel(
                          patientName,
                          patient.file_number,
                          patient.name
                        )
                        onPatientSelect(patient.name)
                        setGlobalPatient(patient.name)
                        setSelectedPatientName(display)
                        setPatientQuery(display)
                        setStoredValue(STORAGE_KEYS.SELECTED_PATIENT, patient.name)
                        setStoredValue(STORAGE_KEYS.SELECTED_PATIENT_NAME, display)
                        setPatientOpen(false)
                        showPatientAlertsFromUserAction()
                      }}
                    >
                      <div className="font-medium">{patient.patient_name || patient.name}</div>
                      <div className="text-xs text-slate-500 flex flex-wrap gap-x-3 gap-y-0.5 mt-0.5">
                        <span>{patient.name}</span>
                        {patient.file_number && <span>File: {patient.file_number}</span>}
                        {patient.id_number && <span>ID: {patient.id_number}</span>}
                        {patient.mobile && <span>{patient.mobile}</span>}
                      </div>
                    </button>
                  ))
                ) : (
                  <div className="px-3 py-2 text-xs text-slate-600 space-y-1">
                    <p>
                      {patientQuery
                        ? 'No Patient Found.'
                        : fullDirectoryRestricted
                          ? 'Start Typing .....'
                          : 'NO PATIENTS FOUND.'}
                    </p>
                  </div>
                )}
              </div>
            )}
            </div>
  )

  return (
    <>
      {alertsPortal}
      <div className="w-full max-w-full">
        {isMobileHeader ? (
          <div className="grid grid-cols-[2.5rem_1fr] gap-x-2 gap-y-1 w-full">
            <div className="col-start-1 row-start-1 flex items-center">{leadingSlot}</div>
            <div className="col-start-2 row-start-1 min-w-0">{patientField}</div>
            {secondaryWithDates ? (
              <div className="col-start-2 row-start-2 min-w-0">{secondaryWithDates}</div>
            ) : null}
          </div>
        ) : (
          <div className="flex w-full min-w-0 items-center gap-2">
            <div className="min-w-0 w-full max-w-sm">{patientField}</div>
            {/* OP | (Visits search when OP active) | IP | (Admissions search when IP active) */}
            <div className="flex shrink-0 items-center gap-1.5">
              {opButton}
              {mode === 'OP' && secondaryWithDates}
              {ipButton}
              {mode === 'IP' && secondaryWithDates}
            </div>
          </div>
        )}
      </div>

      {showCreatePatient && (
        <CreatePatientModal
          onClose={() => setShowCreatePatient(false)}
          onSuccess={(patientName) => {
            onPatientSelect(patientName)
            setShowCreatePatient(false)
            showPatientAlertsFromUserAction()
          }}
        />
      )}
    </>
  )
}
