import { useState, useEffect } from 'react'
import {
  CM_BTN_OUTLINE_CANCEL,
  CM_BTN_OUTLINE_SAVE,
  CREATE_MODAL_BODY_GRADIENT,
  CREATE_MODAL_OVERLAY,
  CreateModalFooter,
  CreateModalHeader,
  createModalShellClass,
} from '../ui/CreateModalChrome'
import { createObservation, fetchObservationLevelDetails } from '../../services/observations'
import { fetchHealthcarePractitioners, fetchMedicalDepartments, type LinkFieldOption, fetchPatientVisits, fetchObservationLevels } from '../../services/common'
import { searchPatients, fetchPatients, type PatientListItem } from '../../services/patients'
import { toast } from '../../hooks/useToast'
import { fetchInpatientRecord, fetchInpatientRecords } from '../../services/inpatientRecords'
import { useCareContext } from '../../providers/CareContextProvider'
import { toDatetimeLocalValue } from '../../utils/datetimeLocal'
import { localDateInputValue } from '../../utils/formatDate'
import {
  LOCKED_PRACTITIONER_INPUT_CLASS,
  useLockedLinkedPractitioner,
} from '../../hooks/useLockedLinkedPractitioner'
import { DateFilterInput } from '../ui/DateFilterInput'

interface CreateObservationModalProps {
  onClose: () => void
  onSuccess?: () => void
  initialPatient?: string
}

export const CreateObservationModal = ({ onClose, onSuccess, initialPatient }: CreateObservationModalProps) => {
  // Get context from CareContextProvider
  const { mode, activeVisit, activeAdmission, selectedPatient: contextPatient } = useCareContext()
  
  // Determine if we're in IP or OP mode based on context
  const isIPMode = mode === 'IP'
  const isOPMode = mode === 'OP'
  
  const [formData, setFormData] = useState({
    patient: initialPatient || contextPatient || '',
    posting_date: toDatetimeLocalValue(),
    start_date: localDateInputValue(),
    practitioner: '',
    department: '',
    admission_no: '',
    patient_visit: (isOPMode && activeVisit) ? activeVisit : '',
    observation_level: '',
    note: '',
    amount: 0,
    duration: '',
  })
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  
  // Patient dropdown state
  const [patientOptions, setPatientOptions] = useState<PatientListItem[]>([])
  const [patientOpen, setPatientOpen] = useState(false)
  const [patientQuery, setPatientQuery] = useState(initialPatient || contextPatient || '')
  const [patientLoading, setPatientLoading] = useState(false)

  // Practitioner dropdown state
  const [practitionerOptions, setPractitionerOptions] = useState<LinkFieldOption[]>([])
  const [practitionerOpen, setPractitionerOpen] = useState(false)
  const [practitionerQuery, setPractitionerQuery] = useState('')
  const [selectedPractitioner, setSelectedPractitioner] = useState<LinkFieldOption | null>(null)
  const {
    locked: practitionerLocked,
    practitionerId: linkedPractitionerId,
    practitionerLabel: linkedPractitionerLabel,
  } = useLockedLinkedPractitioner()

  // Department dropdown state
  const [departmentOptions, setDepartmentOptions] = useState<LinkFieldOption[]>([])
  const [, setDepartmentQuery] = useState('')

  // Dropdowns close when clicking anywhere outside their field (no forced selection).
  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if ((e.target as HTMLElement).closest('[data-dd]')) return
      setPatientOpen(false)
      setObservationLevelOpen(false)
      setPractitionerOpen(false)
      setAdmissionOpen(false)
      setVisitOpen(false)
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])
  const [, setSelectedDepartment] = useState<LinkFieldOption | null>(null)

  // Observation Level dropdown state - using fetchObservationLevels like fetchMedicalDepartments
  const [observationLevelOptions, setObservationLevelOptions] = useState<LinkFieldOption[]>([])
  const [observationLevelOpen, setObservationLevelOpen] = useState(false)
  const [observationLevelQuery, setObservationLevelQuery] = useState('')
  const [selectedObservationLevel, setSelectedObservationLevel] = useState<LinkFieldOption | null>(null)
  const [observationLevelLoading, setObservationLevelLoading] = useState(false)

  // Admission dropdown state (IP mode) - filtered by selected patient
  const [admissionOptions, setAdmissionOptions] = useState<{ value: string; label: string }[]>([])
  const [admissionOpen, setAdmissionOpen] = useState(false)
  const [admissionQuery, setAdmissionQuery] = useState('')
  const [admissionLoading, setAdmissionLoading] = useState(false)
  const [selectedAdmissionLabel, setSelectedAdmissionLabel] = useState('')
  const [admissionResolving, setAdmissionResolving] = useState(isIPMode)
  const [admissionLookupError, setAdmissionLookupError] = useState(false)

  // Resolve only this patient's selected case or a single active admission.
  useEffect(() => {
    let cancelled = false
    setFormData(prev => ({ ...prev, admission_no: '' }))
    setSelectedAdmissionLabel('')
    setAdmissionQuery('')
    setAdmissionLookupError(false)
    if (!isIPMode || !formData.patient) {
      setAdmissionResolving(false)
      return
    }
    const patient = formData.patient
    setAdmissionResolving(true)
    const resolveAdmission = async () => {
      try {
        const activeStatuses = ['Admitted', 'Discharge Scheduled', 'Discharge in Progress']
        const response = activeAdmission
          ? null
          : await fetchInpatientRecords(undefined, undefined, patient, undefined, undefined, undefined, 1000)
        const selected = activeAdmission ? await fetchInpatientRecord(activeAdmission) : null
        const candidates = (selected ? [selected] : response?.data || [])
          .filter(record => record.patient === patient && activeStatuses.includes(record.status))
        if (cancelled) return
        // Never choose a latest case when several admissions could apply.
        const admission = candidates.length === 1 &&
          (selected || response?.total_count === response?.data.length) ? candidates[0] : null
        if (admission) {
          setFormData(prev => prev.patient === patient && !prev.admission_no
            ? { ...prev, admission_no: admission.name } : prev)
          setSelectedAdmissionLabel(
            admission.name + (admission.patient_name ? ' — ' + admission.patient_name : ''),
          )
        }
      } catch (err) {
        if (!cancelled) {
          setAdmissionLookupError(true)
          console.error('Failed to resolve observation admission:', err)
        }
      } finally {
        if (!cancelled) setAdmissionResolving(false)
      }
    }
    void resolveAdmission()
    return () => { cancelled = true }
  }, [isIPMode, activeAdmission, formData.patient])


  // Visit dropdown state (OP mode) - filtered by selected patient
  const [visitOptions, setVisitOptions] = useState<LinkFieldOption[]>([])
  const [visitOpen, setVisitOpen] = useState(false)
  const [visitQuery, setVisitQuery] = useState('')
  const [visitLabel, setVisitLabel] = useState('')

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    
    if (!formData.patient) {
      setError('Patient is required')
      return
    }

    if (!formData.start_date) {
      setError('Start date is required')
      return
    }

    if (!formData.practitioner) {
      setError('Please select a doctor')
      return
    }

    if (isIPMode && (admissionResolving || !formData.admission_no)) {
      setError(admissionResolving ? 'Please wait while admissions load' : 'Please select an admission (IP mode active)')
      return
    }

    // Validate based on global mode
    if (isOPMode && !formData.patient_visit) {
      setError('Please select a patient visit (OP mode active)')
      return
    }

    try {
      setLoading(true)
      setError(null)

      const payload: any = {
        patient: formData.patient,
        posting_date: formData.posting_date || undefined,
        start_date: formData.start_date || undefined,
        practitioner: formData.practitioner || undefined,
        department: formData.department || undefined,
        observation_level: formData.observation_level || undefined,
        note: formData.note || undefined,
        amount: formData.amount || undefined,
        duration: formData.duration || undefined,
      }

      // Add the appropriate care context based on global mode
      if (isIPMode && formData.admission_no) {
        payload.admission_no = formData.admission_no
      } else if (isOPMode && formData.patient_visit) {
        payload.patient_visit = formData.patient_visit
      }

      const observation = await createObservation(payload)
      
      toast.success('Observation created successfully')
      if (observation.covered_by_package) {
        toast.success('Observation is already included in the package. No separate bill is required.')
      }
      
      if (onSuccess) {
        onSuccess()
      }
      
      onClose()
    } catch (err) {
      const errorMessage = err instanceof Error ? err.message : 'Failed to create observation'
      setError(errorMessage)
      toast.error(errorMessage)
    } finally {
      setLoading(false)
    }
  }

  const handleChange = (field: string, value: string) => {
    setFormData(prev => ({ ...prev, [field]: value }))
  }

  // Load observation levels - using fetchObservationLevels (same pattern as departments)
  useEffect(() => {
    if (!observationLevelOpen) return

    const timeoutId = setTimeout(async () => {
      try {
        setObservationLevelLoading(true)
        const results = await fetchObservationLevels(observationLevelQuery.trim() || undefined)
        setObservationLevelOptions(results)
      } catch (err) {
        console.error('Failed to search observation levels:', err)
      } finally {
        setObservationLevelLoading(false)
      }
    }, observationLevelQuery.trim() === '' ? 0 : 300)

    return () => clearTimeout(timeoutId)
  }, [observationLevelQuery, observationLevelOpen])

  // Load initial patient if provided
  useEffect(() => {
    if (initialPatient || contextPatient) {
      const patientToLoad = initialPatient || contextPatient
      const loadInitialPatient = async () => {
        try {
          const patients = await fetchPatients(1, 0, patientToLoad)
          if (patients.length > 0) {
            setPatientQuery(patients[0].patient_name)
          }
        } catch (err) {
          console.error('Failed to load initial patient:', err)
        }
      }
      loadInitialPatient()
    }
  }, [initialPatient, contextPatient])

  // Load initial options (practitioners, departments, etc.)
  useEffect(() => {
    const loadOptions = async () => {
      try {
        const [practs, depts] = await Promise.all([
          fetchHealthcarePractitioners(),
          fetchMedicalDepartments()
        ])
        setPractitionerOptions(practs)
        setDepartmentOptions(depts)
      } catch (err) {
        console.error('Failed to load options:', err)
      }
    }
    loadOptions()
  }, [])

  // Auto-populate current user's linked practitioner; lock for doctors (not admins).
  useEffect(() => {
    if (!linkedPractitionerId) return
    setFormData((prev) =>
      prev.practitioner ? prev : { ...prev, practitioner: linkedPractitionerId },
    )
    const practitionerOption = practitionerOptions.find((p) => p.name === linkedPractitionerId)
    if (practitionerOption) {
      setSelectedPractitioner(practitionerOption)
      setPractitionerQuery(practitionerOption.label)
      if (practitionerOption.department) {
        setFormData((prev) =>
          prev.department ? prev : { ...prev, department: practitionerOption.department || '' },
        )
        const departmentOption = departmentOptions.find((d) => d.name === practitionerOption.department)
        if (departmentOption) {
          setSelectedDepartment(departmentOption)
          setDepartmentQuery(departmentOption.label)
        } else {
          setDepartmentQuery(practitionerOption.department)
        }
      }
    } else {
      setPractitionerQuery((q) => q.trim() || linkedPractitionerLabel || linkedPractitionerId)
    }
  }, [linkedPractitionerId, linkedPractitionerLabel, practitionerOptions, departmentOptions])

  // Search patients
  useEffect(() => {
    if (!patientOpen) return

    const timeoutId = setTimeout(async () => {
      if (patientQuery.trim().length >= 2) {
        try {
          setPatientLoading(true)
          const results = await searchPatients(patientQuery)
          setPatientOptions(results)
        } catch (err) {
          console.error('Failed to search patients:', err)
        } finally {
          setPatientLoading(false)
        }
      } else {
        setPatientOptions([])
      }
    }, patientQuery.trim().length === 0 ? 0 : 300)

    return () => clearTimeout(timeoutId)
  }, [patientQuery, patientOpen])

  // Search practitioners (with department filter)
  useEffect(() => {
    if (!practitionerOpen) return

    const timeoutId = setTimeout(async () => {
      try {
        const results = await fetchHealthcarePractitioners(practitionerQuery.trim() || undefined, formData.department || undefined)
        setPractitionerOptions(results)
      } catch (err) {
        console.error('Failed to search practitioners:', err)
      }
    }, practitionerQuery.trim() === '' ? 0 : 300)

    return () => clearTimeout(timeoutId)
  }, [practitionerQuery, practitionerOpen, formData.department])

  // Search departments
  // Load admissions for selected patient (IP mode)
  useEffect(() => {
    if (!isIPMode) return
    if (!admissionOpen || !formData.patient) {
      if (!admissionOpen) setAdmissionOptions([])
      return
    }

    const timeoutId = setTimeout(async () => {
      setAdmissionLoading(true)
      try {
        const response = await fetchInpatientRecords(
          undefined,
          admissionQuery.trim() || undefined,
          formData.patient,
          undefined,
          undefined,
          undefined
        )
        setAdmissionOptions(
          response.data.slice(0, 50).map((r) => ({
            value: r.name,
            label: `${r.name}${r.patient_name ? ` — ${r.patient_name}` : ''}`,
          }))
        )
      } catch (err) {
        console.error('Failed to load admission options', err)
        setAdmissionOptions([])
      } finally {
        setAdmissionLoading(false)
      }
    }, admissionQuery.trim() === '' ? 0 : 300)

    return () => clearTimeout(timeoutId)
  }, [admissionQuery, admissionOpen, formData.patient, isIPMode])

  // Load visits for selected patient (OP mode)
  useEffect(() => {
    if (!isOPMode) return
    if (!visitOpen && !formData.patient_visit) return

    const timeoutId = setTimeout(async () => {
      try {
        const visits = await fetchPatientVisits(formData.patient, visitQuery || undefined)
        setVisitOptions(visits.slice(0, 50))
      } catch (err) {
        console.error('Failed to load visits for observation:', err)
        setVisitOptions([])
      }
    }, visitQuery.trim() === '' ? 0 : 300)

    return () => clearTimeout(timeoutId)
  }, [visitQuery, visitOpen, formData.patient, isOPMode])

  // Auto-load visit label if activeVisit exists (OP mode)
  useEffect(() => {
    if (isOPMode && activeVisit && formData.patient) {
      const loadVisitLabel = async () => {
        try {
          const visits = await fetchPatientVisits(formData.patient, undefined)
          const matchedVisit = visits.find(v => v.name === activeVisit)
          if (matchedVisit) {
            setVisitLabel(matchedVisit.label)
            setVisitQuery(matchedVisit.label)
          }
        } catch (err) {
          console.error('Failed to load visit label:', err)
        }
      }
      loadVisitLabel()
    }
  }, [isOPMode, activeVisit, formData.patient])

  const handlePatientSelect = (patient: PatientListItem) => {
    setFormData(prev => ({ ...prev, patient: patient.name, admission_no: '', patient_visit: '' }))
    setPatientQuery(patient.patient_name)
    setSelectedAdmissionLabel('')
    setAdmissionQuery('')
    setVisitQuery('')
    setVisitLabel('')
    setPatientOpen(false)
  }

  const handlePractitionerSelect = (pract: LinkFieldOption) => {
    setSelectedPractitioner(pract)
    setFormData(prev => ({ ...prev, practitioner: pract.name }))
    setPractitionerQuery(pract.label)
    setPractitionerOpen(false)
  }

  const handleObservationLevelSelect = async (obsLevel: LinkFieldOption) => {
    setSelectedObservationLevel(obsLevel)
    setObservationLevelQuery(obsLevel.label)
    setObservationLevelOpen(false)

    let rateFromLevel: number | undefined
    let intervalFromLevel: string | undefined
    try {
      const details = await fetchObservationLevelDetails(obsLevel.name)
      if (details?.rate != null && Number(details.rate) > 0) {
        rateFromLevel = Number(details.rate)
      }
      if (details?.interval) {
        intervalFromLevel = details.interval
      }
    } catch {
      // amount/duration stay as entered
    }

    setFormData(prev => {
      const next = { ...prev, observation_level: obsLevel.name }
      if (
        rateFromLevel != null &&
        (!prev.amount || Number(prev.amount) === 0)
      ) {
        next.amount = rateFromLevel
      }
      if (intervalFromLevel) {
        next.duration = intervalFromLevel
      }
      return next
    })
  }

  const handleAdmissionSelect = (value: string, label: string) => {
    setFormData(prev => ({ ...prev, admission_no: value }))
    setSelectedAdmissionLabel(label)
    setAdmissionQuery('')
    setAdmissionOpen(false)
  }

  const handleVisitSelect = (visit: LinkFieldOption) => {
    setFormData(prev => ({ ...prev, patient_visit: visit.name }))
    setVisitQuery(visit.label)
    setVisitLabel(visit.label)
    setVisitOpen(false)
  }

  const admissionDisplay = admissionOpen
    ? admissionQuery
    : (formData.admission_no ? selectedAdmissionLabel || formData.admission_no : '')

  const visitDisplay = visitOpen
    ? visitQuery
    : (formData.patient_visit ? visitLabel || formData.patient_visit : '')

  // Get mode-specific help text (IP mode intentionally shows nothing)
  const getModeHelpText = () => {
    if (isOPMode) {
      return `Creating observation for OP visit: ${visitLabel || formData.patient_visit || 'not selected yet'}`
    }
    return ''
  }

  return (
    <div className={CREATE_MODAL_OVERLAY}>
      <div className={createModalShellClass('max-w-2xl w-full max-h-[90vh] overflow-y-auto')}>
        <CreateModalHeader
          title="Create Observation"
          subtitle={
            <>
              {isOPMode ? (
                <span className="mr-2 inline-flex items-center gap-1 rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700">
                  OP Mode Active
                </span>
              ) : null}
              {getModeHelpText()}
            </>
          }
          onClose={onClose}
        />

        <form onSubmit={handleSubmit} className={`${CREATE_MODAL_BODY_GRADIENT} space-y-4 p-6`}>
          {error && (
            <div className="bg-red-50 border border-red-200 rounded-md p-3 text-sm text-red-700">
              {error}
            </div>
          )}

          {/* Mode indicator box — hidden in IP mode */}
          {!isIPMode && (
            <div className="rounded-lg border border-primary/20 bg-primary/5 px-4 py-3">
              <p className="text-xs font-semibold text-primary mb-1">
                {isOPMode ? '👤 Creating Observation for Outpatient' : '📋 SEARCH PATIENT & SELECT VISIT NO. / ADMISSION NO.'}
              </p>
              {isOPMode && (
                <p className="text-xs text-slate-600">
                  The observation will be linked to the selected outpatient visit. Make sure you have a visit selected below.
                </p>
              )}
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="md:col-span-2">
              <label className="block text-sm font-medium text-slate-700 mb-1 uppercase">
                Patient <span className="text-red-500">*</span>
              </label>
              <div data-dd className="relative">
                <input
                  type="text"
                  value={patientQuery}
                  onChange={(e) => {
                    setPatientQuery(e.target.value)
                    setPatientOpen(true)
                  }}
                  onFocus={() => setPatientOpen(true)}
                  placeholder="SEARCH PATIENT"
                  className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary"
                  disabled={Boolean(contextPatient)}
                />
                {patientOpen && !contextPatient && patientOptions.length > 0 && (
                  <div className="absolute z-10 w-full mt-1 bg-white border border-slate-300 rounded-md shadow-lg max-h-60 overflow-y-auto">
                    {patientLoading && (
                      <div className="px-3 py-2 text-sm text-slate-500">Loading...</div>
                    )}
                    {!patientLoading && patientOptions.map((patient) => (
                      <div
                        key={patient.name}
                        onClick={() => handlePatientSelect(patient)}
                        className="px-3 py-2 text-sm hover:bg-slate-100 cursor-pointer"
                      >
                        {patient.patient_name} ({patient.name})
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>

            <div className="md:col-span-2">
              <label className="block text-sm font-medium text-slate-700 mb-1 uppercase">
                Observation Level
              </label>
              <div data-dd className="relative">
                <input
                  type="text"
                  value={selectedObservationLevel ? selectedObservationLevel.label : observationLevelQuery}
                  onChange={(e) => {
                    setObservationLevelQuery(e.target.value)
                    setObservationLevelOpen(true)
                  }}
                  onFocus={() => setObservationLevelOpen(true)}
                  placeholder="SEARCH OBSERVATION LEVEL"
                  className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary"
                />
                {observationLevelOpen && (
                  <div className="absolute z-10 w-full mt-1 bg-white border border-slate-300 rounded-md shadow-lg max-h-60 overflow-y-auto">
                    {observationLevelLoading ? (
                      <div className="px-3 py-2 text-sm text-slate-500">Loading...</div>
                    ) : observationLevelOptions.length > 0 ? (
                      observationLevelOptions.map((obsLevel) => (
                        <div
                          key={obsLevel.name}
                          onClick={() => handleObservationLevelSelect(obsLevel)}
                          className="px-3 py-2 text-sm hover:bg-slate-100 cursor-pointer"
                        >
                          {obsLevel.label}
                        </div>
                      ))
                    ) : (
                      <div className="px-3 py-2 text-sm text-slate-500">
                        NO OBSERVATION LEVELS FOUND
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>

            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1 uppercase">
                Posting Date
              </label>
              <input
                type="datetime-local"
                value={formData.posting_date}
                onChange={(e) => handleChange('posting_date', e.target.value)}
                className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary"
              />
            </div>

            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1 uppercase">
                Start Date <span className="text-red-500">*</span>
              </label>
              <DateFilterInput
                value={formData.start_date}
                onChange={(e) => handleChange('start_date', e.target.value)}
                className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary"
              />
            </div>


            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1 uppercase">
                Doctor <span className="text-red-500">*</span>
              </label>
              <div data-dd className="relative">
                <input
                  type="text"
                  value={selectedPractitioner ? selectedPractitioner.label : practitionerQuery}
                  readOnly={practitionerLocked}
                  onChange={(e) => {
                    if (practitionerLocked) return
                    setPractitionerQuery(e.target.value)
                    setPractitionerOpen(true)
                  }}
                  onFocus={() => {
                    if (!practitionerLocked) setPractitionerOpen(true)
                  }}
                  placeholder="SEARCH DOCTOR"
                  title={practitionerLocked ? 'Locked to your linked practitioner' : undefined}
                  className={
                    practitionerLocked
                      ? LOCKED_PRACTITIONER_INPUT_CLASS
                      : 'w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary'
                  }
                />
                {practitionerOpen && !practitionerLocked && practitionerOptions.length > 0 && (
                  <div className="absolute z-10 w-full mt-1 bg-white border border-slate-300 rounded-md shadow-lg max-h-60 overflow-y-auto">
                    {practitionerOptions.map((pract) => (
                      <div
                        key={pract.name}
                        onClick={() => handlePractitionerSelect(pract)}
                        className="px-3 py-2 text-sm hover:bg-slate-100 cursor-pointer"
                      >
                        <div>
                          <div className="font-medium">{pract.label}</div>
                          <div className="text-xs text-slate-500">{pract.name}</div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>

            {/* Admission Selection - Only shown in IP mode */}
            {isIPMode && (
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1 uppercase">
                  Admission No <span className="text-red-500">*</span>
                </label>
                {admissionLookupError && !formData.admission_no && (
                  <p className="mb-1 text-xs text-red-600">Admission lookup failed. Open the dropdown to search and select the admission.</p>
                )}
                <div className="relative" data-filter-dropdown>
                  {activeAdmission && formData.admission_no === activeAdmission ? (
                    <div>
                      <input
                        type="text"
                        value={selectedAdmissionLabel || formData.admission_no}
                        readOnly
                        className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm bg-slate-100 cursor-not-allowed"
                      />
                    </div>
                  ) : (
                    <>
                      <input
                        data-dd
                        type="text"
                        value={admissionDisplay}
                        onChange={(e) => {
                          const value = e.target.value
                          setAdmissionQuery(value)
                          setFormData(prev => ({ ...prev, admission_no: '' }))
                          setSelectedAdmissionLabel('')
                          setAdmissionOpen(true)
                        }}
                        onFocus={() => {
                          if (formData.patient) {
                            setAdmissionOpen(true)
                            setAdmissionQuery('')
                          }
                        }}
                        onBlur={() => setTimeout(() => setAdmissionOpen(false), 200)}
                        placeholder={admissionResolving ? 'Loading admissions...' : formData.patient ? 'SEARCH OR CHOOSE ADMISSION' : 'SELECT PATIENT FIRST'}
                        className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary disabled:bg-slate-100"
                        disabled={!formData.patient || admissionResolving}
                        autoComplete="off"
                      />
                      {admissionOpen && formData.patient && (
                        <div data-dd className="absolute z-20 w-full mt-1 bg-white border border-slate-300 rounded-md shadow-lg max-h-60 overflow-y-auto">
                          {admissionLoading ? (
                            <div className="px-3 py-3 text-sm text-slate-500">Loading admissions...</div>
                          ) : admissionOptions.length === 0 ? (
                            <div className="px-3 py-3 text-sm text-slate-500">No admissions found for this patient.</div>
                          ) : (
                            admissionOptions.map((opt) => (
                              <button
                                key={opt.value}
                                type="button"
                                onMouseDown={(event) => event.preventDefault()}
                                onClick={() => handleAdmissionSelect(opt.value, opt.label)}
                                className="w-full text-left px-3 py-2 text-sm hover:bg-slate-100 focus:bg-slate-100 focus:outline-none border-b border-slate-100 last:border-0"
                              >
                                <div className="font-medium text-slate-800">{opt.label}</div>
                              </button>
                            ))
                          )}
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>
            )}

            {/* Visit Selection - Only shown in OP mode */}
            {isOPMode && (
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1 uppercase">
                  Patient Visit <span className="text-red-500">*</span>
                </label>
                <div data-dd className="relative">
                  {activeVisit ? (
                    <div>
                      <input
                        type="text"
                        value={visitLabel || formData.patient_visit}
                        readOnly
                        className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm bg-slate-100 cursor-not-allowed"
                      />
                    </div>
                  ) : (
                    <>
                      <input
                        data-dd
                        type="text"
                        value={visitDisplay}
                        onChange={(e) => {
                          setVisitQuery(e.target.value)
                          setVisitOpen(true)
                          if (!e.target.value) {
                            setFormData(prev => ({ ...prev, patient_visit: '' }))
                            setVisitLabel('')
                          }
                        }}
                        onFocus={() => {
                          if (formData.patient) {
                            setVisitOpen(true)
                          }
                        }}
                        onBlur={() => setTimeout(() => setVisitOpen(false), 200)}
                        placeholder={formData.patient ? 'SEARCH OR CHOOSE VISIT' : 'SELECT PATIENT FIRST'}
                        className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary disabled:bg-slate-100"
                        disabled={!formData.patient}
                        autoComplete="off"
                      />
                      {visitOpen && formData.patient && visitOptions.length > 0 && (
                        <div data-dd className="absolute z-20 w-full mt-1 bg-white border border-slate-300 rounded-md shadow-lg max-h-60 overflow-y-auto">
                          {visitOptions.map((visit) => (
                            <button
                              key={visit.name}
                              type="button"
                              onClick={() => handleVisitSelect(visit)}
                              className="w-full text-left px-3 py-2 text-sm hover:bg-slate-100 focus:bg-slate-100 focus:outline-none border-b border-slate-100 last:border-0"
                            >
                              <div className="font-medium text-slate-800">{visit.label}</div>
                            </button>
                          ))}
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>
            )}

            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1 uppercase">
                Frequency
              </label>
              <input
                type="text"
                value={formData.duration}
                onChange={(e) => handleChange('duration', e.target.value)}
                className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mt-4">
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1 uppercase">
                Amount
              </label>
              <input
                type="number"
                step="0.01"
                value={formData.amount}
                onChange={(e) => handleChange('amount', e.target.value)}
                placeholder="0.00"
                className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary"
              />
            </div>
          </div>

          <div className="mt-4">
            <label className="block text-sm font-medium text-slate-700 mb-1 uppercase">
              Remarks
            </label>
            <textarea
              value={formData.note}
              onChange={(e) => handleChange('note', e.target.value)}
              placeholder="ENTER OBSERVATION NOTES"
              rows={3}
              className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary"
            />
          </div>

          <CreateModalFooter>
            <button
              type="button"
              onClick={onClose}
              className={CM_BTN_OUTLINE_CANCEL}
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={loading || (!isIPMode && !isOPMode) || (isIPMode && (admissionResolving || !formData.admission_no)) || (isOPMode && !formData.patient_visit)}
              className={CM_BTN_OUTLINE_SAVE}
            >
              {loading ? 'Creating...' : 'Create Observation'}
            </button>
          </CreateModalFooter>
        </form>
      </div>
    </div>
  )
}
