import { useState, useEffect, useLayoutEffect, useRef } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { useCareContext } from '../providers/CareContextProvider'
import { isNurseScreenBlocked } from '../config/costCenterCareScope'
import { DashboardCard } from '../components/ui/DashboardCard'
import { PatientCareHeader } from '../components/patients/PatientCareHeader'
import { WarningMessagesList } from '../components/warnings/WarningMessagesList'
import { LabTestList, type LabTestListBatchSaveRef } from '../components/labTests/LabTestList'
import { LabTestResultsSaveHeader } from '../components/labTests/LabTestResultsSaveHeader'
import { ECTDashboard } from '../components/ect/ECTDashboard'
import { ClinicalNotesList } from '../components/clinicalNotes/ClinicalNotesList'
import { THERAPY_EXTRA_NOTE_TYPES } from '../components/clinicalNotes/noteTypeGroups'
import { ObservationList } from '../components/observations/ObservationList'
import { VitalSignsList } from '../components/vitalSigns/VitalSignsList'
import { CreateVitalSignModal } from '../components/vitalSigns/CreateVitalSignModal'
import { DischargeList } from '../components/discharges/DischargeList'
import { DischargeAdmissionView } from '../components/admissions/DischargeAdmissionView'
import { PackageDetailView } from '../components/packageDetails/PackageDetailView'
import { NurseTaskList } from '../components/nurseTask/NurseTaskList'
import { CreateNurseTaskModal } from '../components/nurseTask/CreateNurseTaskModal'
import { NursingCarePlanPrintButton } from '../components/nursing/NursingCarePlanPrintButton'
import { CreateClinicalNoteModal } from '../components/clinicalNotes/CreateClinicalNoteModal'
import { MainNursingNoteList } from '../components/nursing/MainNursingNoteList'
import { MedicalRecordChecklistReport } from '../components/nursing/MedicalRecordChecklistReport'
import { HygieneBarcodePanel } from '../components/nursing/HygieneBarcodePanel'
import { CreateMainNursingNoteModal } from '../components/nursing/CreateMainNursingNoteModal'
import { DoctorOrderList } from '../components/doctorOrder/DoctorOrderList'
import { getPatientActiveAdmission, type InpatientRecord } from '../services/inpatientRecords'
import { hasAnyDischargeDraft } from '../services/dischargeDraft'
import { navigateToDischarge, stripDischargeFlowParams } from '../utils/dischargeNavigation'
import {
  inpatientDischargeAllowed,
  isInpatientDischargeRoute,
  modeForInpatientDischargeScreens,
  NURSE_DISCHARGE_SCREEN_ID,
} from '../utils/inpatientDischargeRoute'
import { toast } from '../hooks/useToast'
import { CreateWarningMessageModal } from '../components/warnings/CreateWarningMessageModal'
import { CreateLabTestModal } from '../components/labTests/CreateLabTestModal'
import { OutpatientVisitsCard, InpatientAdmissionsCard } from '../components/dashboard/StandardDashboardCards'
import { LabTestHistory } from '../components/labTests/LabTestHistory'
import { AdmissionPage } from './Admission'
import { ServiceRequestList } from '../components/serviceRequests/ServiceRequestList'
import { CreateServiceRequestModal } from '../components/serviceRequests/CreateServiceRequestModal'
import { IPServiceList } from '../components/ipServices/IPServiceList'
import { CreateIPServiceModal } from '../components/ipServices/CreateIPServiceModal'
import { ECTServiceFilterBar } from '../components/ipServices/ECTServiceFilterBar'
import type { IPServiceCareType } from '../services/ipServices'
import { localDateInputValue } from '../utils/formatDate'
import { PrescriptionList } from '../components/prescriptions/PrescriptionList'
import { CreateMedicineGivenModal } from '../components/medication/CreateMedicineGivenModal'
import { NursingPharmacyGiveOutModal } from '../components/medication/NursingPharmacyGiveOutModal'
import { PharmacyGiveOutList } from '../components/medication/PharmacyGiveOutList'
import { MedicineGivenList } from '../components/medication/MedicineGivenList'
import { DailyMedicationChart } from '../components/medication/DailyMedicationChart'
import { MedicationSheet } from '../components/medication/MedicationSheet'
import { ReceptionLongActingMedicineList } from '../components/medication/ReceptionLongActingMedicineList'
import { PatientMedicationHub } from '../components/medication/PatientMedicationHub'
import { BulkScheduleIOPModal } from '../components/iop/BulkScheduleIOPModal'
import { reconcileDischargeMedicines } from '../services/medicineGiven'
import { ArrowUpRight, Loader2, PackageSearch, Plus, Calendar, CalendarClock } from 'lucide-react'
import { AppointmentList } from '../components/appointments/AppointmentList'
import { EnvironmentalChecklistList } from '../components/environmental/EnvironmentalChecklistList'
import { MorseFallScaleList } from '../components/morse/MorseFallScaleList'
import { SleepingPatternList } from '../components/sleeping/SleepingPatternList'
import { CreateSleepingPatternModal } from '../components/sleeping/CreateSleepingPatternModal'
import { PatientHistoryList } from '../components/patientHistory/PatientHistoryList'
import { PatientHistoryModal } from '../components/patientHistory/PatientHistoryModal'
import { PhysicalExaminationList } from '../components/physicalExam/PhysicalExaminationList'
import { PhysicalExaminationModal } from '../components/physicalExam/PhysicalExaminationModal'
import { SuicideRiskAssessmentList } from '../components/clinicalSuicide/ClinicalSuicideRiskAssessmentList'
import { CreateSuicideRiskAssessmentModal } from '../components/clinicalSuicide/CreateClinicalSuicideRiskAssessmentModal'
import { IOPDayListWithHeader } from '../components/iop/IOPDayList'
import { IOPEnrollmentListWithHeader } from '../components/iop/IOPEnrollmentList'
import { type PatientVisitListRow } from '../services/patientVisits'
import { useIpDoctorRequirements } from '../hooks/useIpDoctorRequirements'
import { CreatePatientModal } from '../components/patients/CreatePatientModal'

import { PatientVisitPage } from './PatientVisit'
import { GroomingChartList } from '../components/nursing/GroomingChartList'
import { CreateGroomingChartModal } from '../components/nursing/CreateGroomingChartModal'
import { PatientAssessmentList } from '../components/patientAssessment/PatientAssessmentList'
import { CreatePatientAssessmentModal } from '../components/patientAssessment/CreatePatientAssessmentModal'
import { MentalStateList } from '../components/nursing/MentalStateList'
import { CreateMentalStateModal } from '../components/nursing/CreateMentalStateModal'
import { SickLeaveList } from '../components/nursing/SickLeaveList'
import { CreateSickLeaveModal } from '../components/nursing/CreateSickLeaveModal'
import { SessionScheduleList } from '../components/sessionSchedule/SessionScheduleList'
import { CreateSessionScheduleModal } from '../components/sessionSchedule/CreateSessionScheduleModal'
import { CardFilterContext } from '../contexts/CardFilterContext'

type SessionTab = 'session-schedule' | 'appointments'

const SESSION_NAV_CARDS = [
  {
    id: 'session-schedule' as SessionTab,
    title: 'Session Schedule',
    icon: CalendarClock,
    color: 'bg-violet-50 text-violet-700 border-violet-200',
    iconColor: 'text-violet-600',
  },
  {
    id: 'appointments' as SessionTab,
    title: 'Appointments',
    icon: Calendar,
    color: 'bg-sky-50 text-sky-700 border-sky-200',
    iconColor: 'text-sky-600',
  },
]
import { PatientList } from '../components/patients/PatientList'
import { RxPage } from '../components/prescriptions/SinglePrescription'
import { IpMedicationPlanPrintButton } from '../components/prescriptions/IpMedicationPlanPrintButton'
import { NursingInventoryDashboard } from '../components/nursingInventory/NursingInventoryDashboard'
import { PortalTopBar } from '../components/layout/PortalTopBar'

/** Icon-only toolbar buttons for Given Medicines (native `title` = hover tooltip) */
const gmIconBtn =
  'inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-700 hover:bg-slate-100 hover:text-slate-900 disabled:opacity-40 disabled:cursor-not-allowed transition-colors'
const gmIconBtnPrimary =
  'inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-primary/40 bg-primary text-white hover:bg-primary/90 disabled:opacity-40 disabled:cursor-not-allowed transition-colors'

export const NursePage = () => {
  const [searchParams, setSearchParams] = useSearchParams()
  const navigate = useNavigate()
  const location = useLocation()
  const {
    mode,
    selectedPatient: globalPatient,
    setSelectedPatient: setGlobalPatient,
    activeAdmission,
    activeVisit,
    costCenterCareScope,
    guardClinicalCreate,
    setMode,
    setActiveVisit,
    setActiveAdmission,
  } = useCareContext()
  const patientFromUrl = searchParams.get('patient')
  const [selectedPatient, setSelectedPatient] = useState<string | undefined>(() => patientFromUrl || globalPatient || undefined)
  const [showWarningModal, setShowWarningModal] = useState(false)
  const [showStickyNoteModal, setShowStickyNoteModal] = useState(false)
  const [showLabTrends, setShowLabTrends] = useState(false)
  const [showLabTestModal, setShowLabTestModal] = useState(false)
  const [showNursingNoteModal, setShowNursingNoteModal] = useState(false)
  const [warningRefreshKey, setWarningRefreshKey] = useState(0)
  const [labTestRefreshKey, setLabTestRefreshKey] = useState(0)
  const [pendingLabResultCount, setPendingLabResultCount] = useState(0)
  const [labBatchSaving, setLabBatchSaving] = useState(false)
  const labBatchSaveRef = useRef<LabTestListBatchSaveRef | null>(null)
  const nurseLabBatchListProps = {
    onPendingCountChange: setPendingLabResultCount,
    onBatchSavingChange: setLabBatchSaving,
    batchSaveRef: labBatchSaveRef,
  }
  const nurseLabSaveHeader = (
    <LabTestResultsSaveHeader
      pendingCount={pendingLabResultCount}
      batchSaving={labBatchSaving}
      nurseLabContext
      onSave={async () => {
        await labBatchSaveRef.current?.savePendingChanges()
      }}
    />
  )
  const [dischargeRefreshKey, setDischargeRefreshKey] = useState(0)
  const [dischargeHasDraft, setDischargeHasDraft] = useState(false)
  const [draftAdmissionNo, setDraftAdmissionNo] = useState<string | null>(null)
  const [clinicalNotesRefreshKey, setClinicalNotesRefreshKey] = useState(0)
  const [vitalSignsRefreshKey, setVitalSignsRefreshKey] = useState(0)
  const [showServiceRequestModal, setShowServiceRequestModal] = useState(false)
  const [showLabRequestModal, setShowLabRequestModal] = useState(false)
  const [serviceRequestRefreshKey, setServiceRequestRefreshKey] = useState(0)
  const [labCardTab, setLabCardTab] = useState<'reports' | 'requests'>('reports')
  const [ipServiceRefreshKey, setIpServiceRefreshKey] = useState(0)
  // ECT Service listing filters — From/To default to today and match the ECT session
  // (service) date, i.e. the Patient Visit encounter date shown on each service. The
  // care type follows the navbar OP/IP context; the only override is "All", which
  // shows every care type.
  const [ectServiceDateFrom, setEctServiceDateFrom] = useState<string>(() => localDateInputValue())
  const [ectServiceDateTo, setEctServiceDateTo] = useState<string>(() => localDateInputValue())
  const [ectServiceCareTypeOverride, setEctServiceCareTypeOverride] = useState<IPServiceCareType | null>(null)
  const ectServiceCareType: IPServiceCareType =
    ectServiceCareTypeOverride ?? (mode === 'OP' || mode === 'IP' ? mode : 'All')
  const clearEctServiceFilters = () => {
    setEctServiceDateFrom('')
    setEctServiceDateTo('')
    setEctServiceCareTypeOverride('All')
  }
  const [showCreateIPServiceModal, setShowCreateIPServiceModal] = useState(false)
  const [prescriptionRefreshKey] = useState(0)
  const [showPsychNoteModal, setShowPsychNoteModal] = useState(false)
  const [showPsychOrderModal, setShowPsychOrderModal] = useState(false)
  // Doctor notes are read-only on the nurse screen — no create modal state needed
  const [showNutritionNoteModal, setShowNutritionNoteModal] = useState(false)
  const [showTherapistNoteModal, setShowTherapistNoteModal] = useState(false)
  const [showMedicationNoteModal, setShowMedicationNoteModal] = useState(false)
  const [showVitalSignModal, setShowVitalSignModal] = useState(false)
  const [showSleepingPatternModal, setShowSleepingPatternModal] = useState(false)
  const [sleepingPatternRefreshKey, setSleepingPatternRefreshKey] = useState(0)
  const [showGivenMedicineModal, setShowGivenMedicineModal] = useState(false)
  const [showPharmacyGiveOutModal, setShowPharmacyGiveOutModal] = useState(false)
  const [pharmacyGiveOutRefreshKey, setPharmacyGiveOutRefreshKey] = useState(0)
    const [showCreatePatientModal , setShowCreatePatientModal] = useState(false)
  const [givenRefreshKey, setGivenRefreshKey] = useState(0)
  const [reconcileLoading, setReconcileLoading] = useState(false)
  const [showBulkScheduleModal, setShowBulkScheduleModal] = useState(false)
  const [iopRefreshKey] = useState(0)
  const [showGroomingModal, setShowGroomingModal] = useState(false)
  const [groomingRefreshKey, setGroomingRefreshKey] = useState(0)
  const [showPatientAssessmentModal, setShowPatientAssessmentModal] = useState(false)
  const [patientAssessmentRefreshKey, setPatientAssessmentRefreshKey] = useState(0)
  const [showMentalStateModal, setShowMentalStateModal] = useState(false)
  const [mentalStateRefreshKey, setMentalStateRefreshKey] = useState(0)
  const [showSickLeaveModal, setShowSickLeaveModal] = useState(false)
  const [sickLeaveRefreshKey, setSickLeaveRefreshKey] = useState(0)
  const [showSessionScheduleModal, setShowSessionScheduleModal] = useState(false)
  const [sessionScheduleRefreshKey, setSessionScheduleRefreshKey] = useState(0)
  const [activeSessionTab, setActiveSessionTab] = useState<SessionTab>('session-schedule')
  const [sessionShowFilters, setSessionShowFilters] = useState(false)
  const [patientRefreshKey, setPatientRefreshKey] = useState(0)
  const [morseFallRefreshKey, setMorseFallRefreshKey] = useState(0)

  // ECT dashboard state
  const [showCreateNurseTaskModal, setShowCreateNurseTaskModal] = useState(false)
  const [nurseTaskRefreshKey, setNurseTaskRefreshKey] = useState(0)
  const [showPatientHistoryModal, setShowPatientHistoryModal] = useState(false)
  const [patientHistoryRefreshKey, setPatientHistoryRefreshKey] = useState(0)
  const [showPhysicalExamModal, setShowPhysicalExamModal] = useState(false)
  const [physicalExamRefreshKey, setPhysicalExamRefreshKey] = useState(0)
  const [showCreateSuicideRiskModal, setShowCreateSuicideRiskModal] = useState(false)
  const [suicideRiskRefreshKey, setSuicideRiskRefreshKey] = useState(0)

  const showIpRequiredDocs = Boolean(selectedPatient && mode === 'IP' && activeAdmission)
  useIpDoctorRequirements(
    selectedPatient,
    activeAdmission,
    showIpRequiredDocs,
    `${morseFallRefreshKey}-${patientHistoryRefreshKey}-${physicalExamRefreshKey}-${suicideRiskRefreshKey}`
  )

  const rawScreen = searchParams.get('screen')
  const dischargeAdmission = searchParams.get('discharge')
  const inDischargeRoute = isInpatientDischargeRoute(searchParams, [NURSE_DISCHARGE_SCREEN_ID])
  const modeForScreens = modeForInpatientDischargeScreens(mode, costCenterCareScope, inDischargeRoute)
  const screen =
    rawScreen && !isNurseScreenBlocked(rawScreen, costCenterCareScope, modeForScreens) ? rawScreen : null

  useEffect(() => {
    if (screen !== 'n-session') return
    const tab = searchParams.get('tab')
    const resolved: SessionTab = tab === 'appointments' ? 'appointments' : 'session-schedule'
    setActiveSessionTab(resolved)
    if (tab !== 'session-schedule' && tab !== 'appointments') {
      const sp = new URLSearchParams(searchParams)
      sp.set('tab', 'session-schedule')
      setSearchParams(sp, { replace: true })
    }
  }, [screen, searchParams, setSearchParams])

  const handleSessionTabChange = (tab: SessionTab) => {
    setActiveSessionTab(tab)
    setSessionShowFilters(false)
    const sp = new URLSearchParams(searchParams)
    sp.set('tab', tab)
    setSearchParams(sp, { replace: true })
  }

  useLayoutEffect(() => {
    if (!inDischargeRoute || mode === 'IP' || costCenterCareScope === 'op_only') return
    setMode('IP')
  }, [inDischargeRoute, mode, costCenterCareScope, setMode])

  // Sync selectedPatient with URL on mount and when URL changes
  useEffect(() => {
    const patientParam = searchParams.get('patient')
    if (patientParam && patientParam !== selectedPatient) {
      setSelectedPatient(patientParam)
    } else if (!patientParam && selectedPatient) {
      // Only clear if URL doesn't have patient param
      // Don't clear if we're just initializing
    }
  }, [searchParams])

  useLayoutEffect(() => {
    if (dischargeAdmission) return
    if (!rawScreen || !isNurseScreenBlocked(rawScreen, costCenterCareScope, modeForScreens)) return
    const np = new URLSearchParams(searchParams)
    np.delete('screen')
    setSearchParams(np, { replace: true })
  }, [dischargeAdmission, rawScreen, costCenterCareScope, modeForScreens, searchParams, setSearchParams])

  const handlePatientSelect = (patient: string | undefined) => {
    setSelectedPatient(patient)
    setGlobalPatient(patient)
    const newSearchParams = new URLSearchParams(searchParams)
    if (patient) {
      newSearchParams.set('patient', patient)
    } else {
      newSearchParams.delete('patient')
    }
    setSearchParams(newSearchParams, { replace: true })
  }

  const handleVisitActivate = (visit: PatientVisitListRow) => {
    if (visit.patient) {
      handlePatientSelect(visit.patient)
    }
    setMode('OP')
    setActiveAdmission(undefined)
    setActiveVisit(visit.value)
    try {
      localStorage.setItem('patientSearch_activeMode', 'OP')
      localStorage.setItem('patientSearch_activeVisit', visit.value)
      localStorage.setItem('patientSearch_activeVisitLabel', visit.value)
      localStorage.removeItem('patientSearch_activeAdmission')
      localStorage.removeItem('patientSearch_activeAdmissionLabel')
    } catch {
      /* ignore storage errors */
    }
    const np = new URLSearchParams(searchParams)
    if (visit.patient) np.set('patient', visit.patient)
    np.delete('screen')
    setSearchParams(np, { replace: true })
  }

  const handleAdmissionActivate = (record: InpatientRecord) => {
    if (record.patient) {
      handlePatientSelect(record.patient)
    }
    setMode('IP')
    setActiveVisit(undefined)
    setActiveAdmission(record.name)
    try {
      localStorage.setItem('patientSearch_activeMode', 'IP')
      localStorage.setItem('patientSearch_activeAdmission', record.name)
      localStorage.setItem('patientSearch_activeAdmissionLabel', record.name)
      localStorage.removeItem('patientSearch_activeVisit')
      localStorage.removeItem('patientSearch_activeVisitLabel')
    } catch {
      /* ignore storage errors */
    }
    const np = new URLSearchParams(searchParams)
    if (record.patient) np.set('patient', record.patient)
    np.delete('screen')
    stripDischargeFlowParams(np)
    setSearchParams(np, { replace: true })
  }

  useEffect(() => {
    const state = location.state as { dischargeCompleted?: boolean } | null
    if (!state?.dischargeCompleted) return
    setDischargeRefreshKey((k) => k + 1)
    navigate(`${location.pathname}?${searchParams.toString()}`, { replace: true, state: {} })
  }, [location.state, location.pathname, navigate, searchParams])

  const closeDischarge = () => {
    const state = location.state as { returnTo?: string } | null
    if (state?.returnTo) {
      navigate(state.returnTo, { replace: true })
      return
    }
    const np = new URLSearchParams(searchParams)
    stripDischargeFlowParams(np)
    setSearchParams(np, { replace: true })
  }

  useEffect(() => {
    const onDischargeLandingOrScreen =
      screen === null || screen === NURSE_DISCHARGE_SCREEN_ID
    if (!onDischargeLandingOrScreen || !selectedPatient) {
      setDischargeHasDraft(false)
      setDraftAdmissionNo(null)
      return
    }
    getPatientActiveAdmission(selectedPatient)
      .then(async (admission) => {
        if (admission && (await hasAnyDischargeDraft(admission.name))) {
          setDischargeHasDraft(true)
          setDraftAdmissionNo(admission.name)
        } else {
          setDischargeHasDraft(false)
          setDraftAdmissionNo(null)
        }
      })
      .catch(() => {
        setDischargeHasDraft(false)
        setDraftAdmissionNo(null)
      })
  }, [screen, selectedPatient, dischargeRefreshKey])

  const handleOpenDischarge = async () => {
    if (!selectedPatient) {
      toast.error('Please select a patient first')
      return
    }

    try {
      const admission = await getPatientActiveAdmission(selectedPatient)
      if (!admission) {
        toast.error('No active admission found for this patient')
        return
      }

      const hasDraft = await hasAnyDischargeDraft(admission.name)
      setDischargeHasDraft(hasDraft)
      setDraftAdmissionNo(admission.name)

      navigateToDischarge(
        {
          name: admission.name,
          patient: admission.patient,
          patient_name: admission.patient_name,
        },
        navigate,
        `/nurse?${searchParams.toString()}`
      )
    } catch (err) {
      const errorMessage = err instanceof Error ? err.message : 'Failed to fetch admission'
      toast.error(errorMessage)
    }
  }

  const handleDischargeSuccess = () => {
    toast.success('Discharge completed successfully')
    const state = location.state as { returnTo?: string } | null
    if (state?.returnTo) {
      navigate(state.returnTo, { replace: true, state: { dischargeCompleted: true } })
      return
    }
    const np = new URLSearchParams(searchParams)
    stripDischargeFlowParams(np)
    setSearchParams(np, { replace: true, state: { dischargeCompleted: true } })
  }

  if (dischargeAdmission && !inpatientDischargeAllowed(costCenterCareScope)) {
    return (
      <div className="flex flex-col p-6">
        <p className="text-sm text-slate-700">
          Inpatient discharge is not available for OP-only branches. Switch to a site that supports IP care or
          use the desk Discharge form.
        </p>
      </div>
    )
  }

  if (dischargeAdmission && inpatientDischargeAllowed(costCenterCareScope)) {
    const navState = location.state as { patient?: string; patient_name?: string } | null
    const patientForBar =
      selectedPatient || navState?.patient || searchParams.get('patient') || undefined
    return (
      <div className="flex flex-col h-[calc(100vh-2.25rem)] max-h-[calc(100vh-2.25rem)] overflow-hidden">
        <PortalTopBar selectedPatient={patientForBar || ''} onPatientSelect={handlePatientSelect} />
        <div className="flex-1 min-h-0 overflow-hidden bg-white">
          <DischargeAdmissionView
            admissionName={dischargeAdmission}
            patientHint={navState?.patient}
            patientNameHint={navState?.patient_name}
            onClose={closeDischarge}
            onSuccess={handleDischargeSuccess}
          />
        </div>
      </div>
    )
  }

  const handleReconcileGiven = async () => {
    if (!selectedPatient) {
      toast.error('Please select a patient first')
      return
    }
    try {
      setReconcileLoading(true)
      const admission = await getPatientActiveAdmission(selectedPatient)
      if (!admission) {
        toast.error('No active admission found for this patient')
        return
      }
      const res = await reconcileDischargeMedicines(admission.name)
      if (res.stock_entry) {
        toast.success(`Stock Entry ${res.stock_entry} created`)
        window.open(`/app/stock-entry/${encodeURIComponent(res.stock_entry)}`, '_blank')
      } else {
        toast.info('No remaining medicines to return')
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to reconcile medicines'
      toast.error(msg)
    } finally {
      setReconcileLoading(false)
    }
  }

  // Show Admission page when screen=n-reg or screen=admission — hidden in OP mode
  if (
    !dischargeAdmission &&
    (screen === 'n-reg' || screen === 'admission') &&
    modeForScreens !== 'OP'
  ) {
    return <AdmissionPage />
  }


    if (screen === 'n-inventory') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <div className="mb-4 flex items-center justify-between gap-2">
              <div className="font-semibold">Inventory Dashboard</div>
              <a
                href={`${window.location.origin}/app/item`}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                title="Open Item list in ERPNext"
              >
                Item
                <ArrowUpRight className="h-3.5 w-3.5 text-primary" aria-hidden />
              </a>
            </div>
            <NursingInventoryDashboard />
          </section>
        </div>
      </div>
    )
  }

  if (screen === 'single-prescription') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
  
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <RxPage readOnly />
          </section>
        </div>
      </div>
    )
  }


  // IP Warnings / Meds / Allergy – mirror Doctor warnings card
  if (screen === 'n-first') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <div className="grid gap-4 md:grid-cols-2">
            <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm flex flex-col max-h-[400px]">
              <div className="overflow-x-auto overflow-y-auto flex-1 min-h-0" style={{ scrollbarWidth: 'thin' }}>
                <WarningMessagesList
                  patient={selectedPatient}
                  key={warningRefreshKey}
                  onPatientClick={handlePatientSelect}
                  onAdd={() => setShowWarningModal(true)}
                />
              </div>
            </section>
            <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm flex flex-col max-h-[400px]">
              <div className="overflow-x-auto overflow-y-auto flex-1 min-h-0" style={{ scrollbarWidth: 'thin' }}>
                <WarningMessagesList
                  patient={selectedPatient}
                  key={`sticky-${warningRefreshKey}`}
                  specialPhoneScope="special_only"
                  title="Sticky Notes"
                  addButtonTitle="Add Sticky Note"
                  onPatientClick={handlePatientSelect}
                  onAdd={() => setShowStickyNoteModal(true)}
                />
              </div>
            </section>
          </div>
        </div>
        {showWarningModal && (
          <CreateWarningMessageModal
            onClose={() => setShowWarningModal(false)}
            onSuccess={() => {
              setWarningRefreshKey(prev => prev + 1)
              setShowWarningModal(false)
            }}
            initialPatient={selectedPatient}
          />
        )}
        {showStickyNoteModal && (
          <CreateWarningMessageModal
            onClose={() => setShowStickyNoteModal(false)}
            onSuccess={() => {
              setWarningRefreshKey(prev => prev + 1)
              setShowStickyNoteModal(false)
            }}
            initialPatient={selectedPatient}
            defaultSpecialPhoneWarning
            title="Create Sticky Note"
            submitLabel="Create Sticky Note"
          />
        )}
      </div>
    )
  }

  // Show ECT Details
  if (screen === 'n-ect') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <ECTDashboard selectedPatient={selectedPatient} />
        </div>
      </div>
    )
  }

  // IOP Dashboard – same as Reception and Doctor: IOP days and enrollments
  if (screen === 'n-iop') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <div className="mb-4 flex items-start justify-between gap-4">
            <div>
              <h2 className="text-xl font-semibold text-slate-900">IOP Dashboard</h2>
              <p className="text-sm text-slate-600 mt-1">
                Intensive Outpatient: schedule IOP days (slots) and enroll patients. Create a Patient Visit from an
                enrollment to link the visit.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setShowBulkScheduleModal(true)}
              className="flex-shrink-0 px-4 py-2 rounded-md bg-primary text-white text-sm font-medium hover:bg-primary/90 transition-colors whitespace-nowrap"
            >
              Bulk Schedule
            </button>
          </div>
          <div className="grid gap-6 md:grid-cols-2">
            <IOPDayListWithHeader refreshKey={iopRefreshKey} />
            <IOPEnrollmentListWithHeader refreshKey={iopRefreshKey} patientFilter={selectedPatient} />
          </div>
        </div>
        {showBulkScheduleModal && (
          <BulkScheduleIOPModal
            onClose={() => setShowBulkScheduleModal(false)}
            onSuccess={() => setShowBulkScheduleModal(false)}
          />
        )}
      </div>
    )
  }

  // My Nursing Tasks – tasks assigned to the logged-in nurse
  if (screen === 'n-my-tasks') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <div className="flex items-center justify-between mb-4">
              <div>
                <h2 className="text-base font-semibold text-slate-900">My Nursing Tasks</h2>
                <p className="text-xs text-slate-600 mt-1">
                  Tasks assigned to you, ordered by requested time and status.
                </p>
              </div>
              <NursingCarePlanPrintButton patient={selectedPatient} />
            </div>
            <NurseTaskList
              myTasks
              patient={selectedPatient}
              refreshKey={nurseTaskRefreshKey}
              allowStatusChange
              onRefresh={() => setNurseTaskRefreshKey((k) => k + 1)}
            />
          </section>
        </div>
      </div>
    )
  }

  // Nurse Tasks (custom Nurse Task doctype) — role-aware: nurses see only their own tasks,
  // admins see all tasks for the selected patient (or all if no patient selected).
  if (screen === 'n-nurse-tasks') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <NurseTaskList
              patient={selectedPatient}
              refreshKey={nurseTaskRefreshKey}
              allowStatusChange
              onAdd={() => setShowCreateNurseTaskModal(true)}
              onRefresh={() => setNurseTaskRefreshKey((k) => k + 1)}
            />
          </section>
        </div>
        {showCreateNurseTaskModal && (
          <CreateNurseTaskModal
            patient={selectedPatient || undefined}
            onClose={() => setShowCreateNurseTaskModal(false)}
            onSuccess={() => {
              setShowCreateNurseTaskModal(false)
              setNurseTaskRefreshKey((k) => k + 1)
            }}
          />
        )}
      </div>
    )
  }

  // Lab Reports Status – show lab listings (Pending Review by default)
  if (screen === 'n-labs') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <DashboardCard title="Lab Reports Status" headerExtra={nurseLabSaveHeader}>
            <LabTestList
              patient={selectedPatient}
              defaultStatus="Requested"
              byNurse={true}
              key={labTestRefreshKey}
              onPatientClick={handlePatientSelect}
              {...nurseLabBatchListProps}
            />
          </DashboardCard>
        </div>
      </div>
    )
  }

  if (screen === 'rx') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <div className="font-semibold mb-4">All Prescriptions</div>
            <PrescriptionList
              patient={selectedPatient}
              refreshKey={prescriptionRefreshKey}
              onPatientClick={handlePatientSelect}
            />
          </section>
        </div>
      </div>
    )
  }

   if (screen === 'patients') {
      return (
        <div className="flex flex-col">
          <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
   
          <div className="p-4">
            <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
              <div className="font-semibold mb-1 flex items-center justify-between">
                <span>SEARCH FOR PATIENT TO EDIT DETAILS</span>
                <button
                  onClick={() => setShowCreatePatientModal(true)}
                  className="inline-flex items-center gap-1 px-2 py-1 rounded text-white text-xs font-medium bg-primary hover:bg-primary/90 transition-colors"
                  title="Create new patient"
                >
                  + New Patient
                </button>
              </div>
   
              {/* <PatientList refreshKey={patientRefreshKey} /> */}
                          <PatientList refreshKey={patientRefreshKey} />
  
            </section>
          </div>
   
          {showCreatePatientModal && (
            <CreatePatientModal
              onClose={() => setShowCreatePatientModal(false)}
              onSuccess={(patientName) => {
                setShowCreatePatientModal(false)
                setPatientRefreshKey((prev) => prev + 1)
                toast.success(`Patient ${patientName} created successfully`)
              }}
            />
          )}
        </div>
      )
    }

  // Laboratory – reports (by nurse) + lab requests (by nurse templates)
  if (screen === 'n-lab') {
    const focusLabTest = searchParams.get('lab_test') || undefined
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <DashboardCard
            title={labCardTab === 'reports' ? 'Laboratory' : 'Lab Requests'}
            onAdd={() =>
              guardClinicalCreate(() =>
                labCardTab === 'reports' ? setShowLabTestModal(true) : setShowLabRequestModal(true)
              )
            }
            addButtonTitle={labCardTab === 'reports' ? 'Add Lab Test Report' : 'Add Lab Request'}
            headerExtra={
              <div className="flex items-center gap-1.5">
                <div className="flex rounded-md border border-slate-300 bg-white p-0.5 text-xs font-semibold">
                  {([
                    ['reports', 'REPORTS'],
                    ['requests', 'REQUESTS'],
                  ] as const).map(([id, label]) => (
                    <button
                      key={id}
                      type="button"
                      onClick={() => setLabCardTab(id)}
                      className={`rounded px-2 py-0.5 transition-colors ${
                        labCardTab === id ? 'bg-primary text-white' : 'text-slate-500 hover:bg-slate-100'
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                {labCardTab === 'reports' ? nurseLabSaveHeader : null}
              </div>
            }
          >
            {labCardTab === 'reports' ? (
              <LabTestList
                careType={selectedPatient ? mode : undefined}
                patient={selectedPatient}
                defaultStatus={focusLabTest ? '' : 'Requested'}
                byNurse={true}
                focusLabTest={focusLabTest}
                focusOpenSampleCollection
                key={`${labTestRefreshKey}-${focusLabTest || ''}`}
                onPatientClick={handlePatientSelect}
                {...nurseLabBatchListProps}
              />
            ) : (
              <ServiceRequestList
                careType={selectedPatient ? mode : undefined}
                patient={selectedPatient}
                refreshKey={serviceRequestRefreshKey}
                template_dt="Lab Test Template"
                onPatientClick={handlePatientSelect}
              />
            )}
          </DashboardCard>
        </div>
        {showLabTestModal && (
          <CreateLabTestModal
            onClose={() => setShowLabTestModal(false)}
            onSuccess={() => {
              setLabTestRefreshKey((prev) => prev + 1)
              setShowLabTestModal(false)
            }}
            initialPatient={selectedPatient}
            templatesNurseOnly
          />
        )}
        {showLabRequestModal && (
          <CreateServiceRequestModal
            onClose={() => setShowLabRequestModal(false)}
            onSuccess={() => {
              setServiceRequestRefreshKey((prev) => prev + 1)
              setShowLabRequestModal(false)
              toast.success('Lab request created successfully')
            }}
            initialPatient={selectedPatient}
            labTestTemplateOnly
            nurseLabTemplatesOnly
          />
        )}
      </div>
    )
  }

  // Show Doctors Notes (Clinical Note with Medical Role = Doctor, Clinical Note Type = Doctors Note)
  if (screen === 'n-doc-notes') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <div className="font-semibold mb-1 flex items-center justify-between">
              <span>Doctors Notes</span>
              <span className="text-xs font-normal text-slate-400 italic">Read-only — only doctors can add notes</span>
            </div>
            <ClinicalNotesList 
              patient={selectedPatient} 
              clinicalNoteType="Doctors Note"
              key={clinicalNotesRefreshKey}
              onPatientClick={handlePatientSelect}
            />
          </section>
        </div>
      </div>
    )
  }

  // Show Doctors Order (Doctor Order doctype — nurse documents remarks / finished)
  if (screen === 'dos' || screen === 'n-doctor-order') {
    const orderAdmission = mode === 'IP' ? activeAdmission : undefined
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <DoctorOrderList
              patient={selectedPatient}
              admission={orderAdmission}
              careType={selectedPatient ? mode : undefined}
              nurseMode
              key={clinicalNotesRefreshKey}
              onPatientClick={handlePatientSelect}
            />
          </section>
        </div>
      </div>
    )
  }

  // Show Nursing Notes (Main Nursing Note doctype)
  if (screen === 'nurse' || screen === 'n-nurse-notes') {
    const noteAdmission = mode === 'IP' ? activeAdmission : undefined
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <MainNursingNoteList
              patient={selectedPatient}
              admission={noteAdmission}
              key={clinicalNotesRefreshKey}
              onPatientClick={handlePatientSelect}
              onAdd={() => guardClinicalCreate(() => setShowNursingNoteModal(true))}
            />
          </section>
        </div>
        {showNursingNoteModal && (
          <CreateMainNursingNoteModal
            onClose={() => setShowNursingNoteModal(false)}
            onSuccess={() => {
              setClinicalNotesRefreshKey((prev) => prev + 1)
              setShowNursingNoteModal(false)
            }}
            patient={selectedPatient}
          />
        )}
      </div>
    )
  }

  // Show Psychologist Notes (Clinical Note with Medical Role = Psychologists)
  if (screen === 'n-psy-notes') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <ClinicalNotesList
              patient={selectedPatient}
              clinicalNoteType="Psychologist Note"
              onPatientClick={handlePatientSelect}
              onAdd={() => setShowPsychNoteModal(true)}
              addButtonTitle="Add Psychologist Note"
            />
          </section>
        </div>
        {showPsychNoteModal && (
          <CreateClinicalNoteModal
            onClose={() => setShowPsychNoteModal(false)}
            onSuccess={() => {
              setShowPsychNoteModal(false)
            }}
            initialPatient={selectedPatient}
            defaultClinicalNoteType="Psychologist Note"
            title="Add Psychologist Note"
          />
        )}
      </div>
    )
  }

  // Show Nutritionist Notes (mirror Doctor Nutritionist Notes)
  if (screen === 'n-nut') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <ClinicalNotesList
              patient={selectedPatient}
              clinicalNoteType="Nutritionist Note"
              key={clinicalNotesRefreshKey}
              onPatientClick={handlePatientSelect}
              onAdd={() => setShowNutritionNoteModal(true)}
            />
          </section>
        </div>
        {showNutritionNoteModal && (
          <CreateClinicalNoteModal
            onClose={() => setShowNutritionNoteModal(false)}
            onSuccess={() => {
              setClinicalNotesRefreshKey(prev => prev + 1)
              setShowNutritionNoteModal(false)
            }}
            initialPatient={selectedPatient}
            defaultClinicalNoteType="Nutritionist Note"
            title="Add Nutritionist Note"
          />
        )}
      </div>
    )
  }

  // Show Psychologist Orders (Clinical Note with Medical Role = Psychologists, Note Type = Order)
  if (screen === 'n-psy-order') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <ClinicalNotesList
              patient={selectedPatient}
              clinicalNoteType="Psychologist Order"
              onPatientClick={handlePatientSelect}
              onAdd={() => setShowPsychOrderModal(true)}
            />
          </section>
        </div>
        {showPsychOrderModal && (
          <CreateClinicalNoteModal
            onClose={() => setShowPsychOrderModal(false)}
            onSuccess={() => {
              setShowPsychOrderModal(false)
            }}
            initialPatient={selectedPatient}
            defaultClinicalNoteType="Order"
            title="Add Psychologist Order"
          />
        )}
      </div>
    )
  }

  // Show Observation — nurses view only (no create)
  if (screen === 'n-ob') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <DashboardCard title="Observation Level">
            <ObservationList patient={selectedPatient} onPatientClick={handlePatientSelect} />
          </DashboardCard>
        </div>
      </div>
    )
  }

  // Show Vital Signs
  if (screen === 'n-tpr') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <VitalSignsList
              patient={selectedPatient}
              refreshKey={vitalSignsRefreshKey}
              onPatientClick={handlePatientSelect}
              onAdd={() => setShowVitalSignModal(true)}
              allowEditWithin24h
            />
          </section>
        </div>
        {showVitalSignModal && (
          <CreateVitalSignModal
            onClose={() => setShowVitalSignModal(false)}
            onSuccess={() => {
              setVitalSignsRefreshKey(prev => prev + 1)
              setShowVitalSignModal(false)
            }}
            initialPatient={selectedPatient}
          />
        )}
      </div>
    )
  }

  // Environmental Checklist
  if (screen === 'n-env') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <EnvironmentalChecklistList
              patient={selectedPatient}
              defaultAdmission={activeAdmission || undefined}
              defaultVisit={activeVisit || undefined}
              allowEditWithin24h
            />
          </section>
        </div>
      </div>
    )
  }

  // Therapist Notes – mirror Doctor Therapist Notes
  if (screen === 'n-ther') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <ClinicalNotesList
              patient={selectedPatient}
              clinicalNoteType="Therapist Note"
              includeClinicalNoteTypes={THERAPY_EXTRA_NOTE_TYPES}
              scopeToCareContext={false}
              title="Therapist Note"
              key={clinicalNotesRefreshKey}
              onPatientClick={handlePatientSelect}
              onAdd={() => setShowTherapistNoteModal(true)}
              allowEditWithin24h
            />
          </section>
        </div>
        {showTherapistNoteModal && (
          <CreateClinicalNoteModal
            onClose={() => setShowTherapistNoteModal(false)}
            onSuccess={() => {
              setClinicalNotesRefreshKey(prev => prev + 1)
              setShowTherapistNoteModal(false)
            }}
            initialPatient={selectedPatient}
            defaultClinicalNoteType="Therapist Note"
            title="Add Therapist Note"
          />
        )}
      </div>
    )
  }

  // Patient Medication Notes
  if (screen === 'n-med-notes') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <ClinicalNotesList
              patient={selectedPatient}
              clinicalNoteType="Patient Medication Notes"
              title="Patient Medication Notes"
              key={clinicalNotesRefreshKey}
              onPatientClick={handlePatientSelect}
              onAdd={() => setShowMedicationNoteModal(true)}
              addButtonTitle="Add Patient Medication Notes"
            />
          </section>
        </div>
        {showMedicationNoteModal && (
          <CreateClinicalNoteModal
            onClose={() => setShowMedicationNoteModal(false)}
            onSuccess={() => {
              setClinicalNotesRefreshKey(prev => prev + 1)
              setShowMedicationNoteModal(false)
            }}
            initialPatient={selectedPatient}
            defaultClinicalNoteType="Patient Medication Notes"
            title="Add Patient Medication Notes"
          />
        )}
      </div>
    )
  }

  // Medication (Prescriptions)
  if (screen === 'n-med') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <div className="font-semibold mb-4">Medication (Prescriptions)</div>
            <PrescriptionList
              patient={selectedPatient}
              refreshKey={prescriptionRefreshKey}
              onPatientClick={handlePatientSelect}
            />
          </section>
        </div>
      </div>
    )
  }

  // Patient Medication hub — folder click opens tabbed page; leaf items stay individual screens
  if (screen === 'n-patient-medication') {
    return (
      <div className="flex flex-col flex-1 min-h-0 h-full min-w-0 overflow-hidden">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="flex-1 min-h-0 min-w-0 flex flex-col overflow-hidden p-4">
          <PatientMedicationHub
            patient={selectedPatient}
            admission={activeAdmission}
          />
        </div>
      </div>
    )
  }

  // Pharmacy Give Out — OP and IP
  if (screen === 'n-pharmacy-giveout') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <div className="font-semibold mb-4 flex items-center justify-between gap-2">
              <span>Pharmacy Give Out</span>
              <button
                type="button"
                onClick={() => guardClinicalCreate(() => setShowPharmacyGiveOutModal(true))}
                className={gmIconBtnPrimary}
                title="New pharmacy give-out from current prescription"
              >
                <Plus className="h-4 w-4" strokeWidth={2.5} aria-hidden />
                <span className="sr-only">New pharmacy give-out</span>
              </button>
            </div>
            <PharmacyGiveOutList
              patient={selectedPatient}
              refreshKey={pharmacyGiveOutRefreshKey}
              onPatientClick={handlePatientSelect}
              scopeToActiveAdmission={false}
            />
          </section>
        </div>
        {showPharmacyGiveOutModal && (
          <NursingPharmacyGiveOutModal
            initialPatient={selectedPatient}
            inpatientRecord={activeAdmission}
            onClose={() => setShowPharmacyGiveOutModal(false)}
            onSuccess={() => {
              setPharmacyGiveOutRefreshKey((k) => k + 1)
              setShowPharmacyGiveOutModal(false)
            }}
          />
        )}
      </div>
    )
  }

  // Given Medicines – list administrations, not prescriptions — hidden in OP mode
  if (screen === 'n-given' && mode !== 'OP') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <div className="font-semibold mb-4 flex items-center justify-between gap-2">
              <span>Given Medicines</span>
              <div className="flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50/90 p-1">
                <button
                  type="button"
                  onClick={handleReconcileGiven}
                  disabled={reconcileLoading}
                  className={`${gmIconBtn} text-emerald-800 border-emerald-200/80 hover:bg-emerald-50`}
                  title="Reconcile for discharge — create stock entry for remaining medicines to return"
                >
                  {reconcileLoading ? (
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
                  ) : (
                    <PackageSearch className="h-4 w-4" aria-hidden />
                  )}
                  <span className="sr-only">Reconcile for discharge</span>
                </button>
                <button
                  type="button"
                  onClick={() => setShowGivenMedicineModal(true)}
                  className={gmIconBtnPrimary}
                  title="Record given medicine"
                >
                  <Plus className="h-4 w-4" strokeWidth={2.5} aria-hidden />
                  <span className="sr-only">Add given medicine</span>
                </button>
              </div>
            </div>
            <MedicineGivenList patient={selectedPatient} refreshKey={givenRefreshKey} />
          </section>
        </div>
        {showGivenMedicineModal && (
          <CreateMedicineGivenModal
            initialPatient={selectedPatient}
            inpatientRecord={activeAdmission}
            onClose={() => setShowGivenMedicineModal(false)}
            onSuccess={() => {
              setGivenRefreshKey(prev => prev + 1)
              setShowGivenMedicineModal(false)
            }}
          />
        )}
      </div>
    )
  }

  // Daily Medication Chart – schedule by session for the day
  if (screen === 'n-daily-med') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <DailyMedicationChart patient={selectedPatient} admission={activeAdmission} />
          </section>
        </div>
      </div>
    )
  }

  // Medication Sheet – list administrations with date range filters
  if (screen === 'n-med-sheet') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <MedicationSheet patient={selectedPatient} admission={activeAdmission} />
          </section>
        </div>
      </div>
    )
  }

  // Long Acting Med Reminder – same listing as doctor (filters, color coding, detail panel)
  if (screen === 'n-reminder') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <DashboardCard title="Long Acting Medicines" noHeightLimit>
            <ReceptionLongActingMedicineList
              patient={selectedPatient || undefined}
              onPatientClick={handlePatientSelect}
            />
          </DashboardCard>
        </div>
      </div>
    )
  }

  // ECT Service page
  if (screen === 'n-ip-services') {
    return (
      <div className="flex min-h-full flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4 flex-1 min-h-0 flex flex-col">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm flex flex-col min-h-[420px] overflow-hidden min-w-0">
            <div className="font-semibold mb-2 flex items-center justify-between flex-shrink-0">
              <span>ECT Service</span>
              <button
                onClick={() => setShowCreateIPServiceModal(true)}
                className="w-6 h-6 rounded-full bg-primary text-white flex items-center justify-center hover:bg-primary/90 transition-colors text-sm font-bold flex-shrink-0"
                title="New ECT Service"
              >
                +
              </button>
            </div>
            <p className="text-sm text-slate-600 mb-3 flex-shrink-0">
              Record medical services for the selected patient using Healthcare Service Templates. Branch is taken from the active admission or patient visit.
            </p>
            <ECTServiceFilterBar
              dateFrom={ectServiceDateFrom}
              dateTo={ectServiceDateTo}
              onDateFromChange={setEctServiceDateFrom}
              onDateToChange={setEctServiceDateTo}
              careType={ectServiceCareType}
              onCareTypeChange={setEctServiceCareTypeOverride}
              onClear={clearEctServiceFilters}
            />
            <div className="overflow-x-auto overflow-y-auto flex-1 min-h-0" style={{ scrollbarWidth: 'thin' }}>
              <IPServiceList
                patient={selectedPatient}
                refreshKey={ipServiceRefreshKey}
                hidePricing
                dateFrom={ectServiceDateFrom}
                dateTo={ectServiceDateTo}
                careType={ectServiceCareType}
                onPatientClick={handlePatientSelect}
              />
            </div>
          </section>
        </div>
        {showCreateIPServiceModal && (
          <CreateIPServiceModal
            onClose={() => setShowCreateIPServiceModal(false)}
            onSuccess={() => {
              setIpServiceRefreshKey((prev) => prev + 1)
              setShowCreateIPServiceModal(false)
            }}
            initialPatient={selectedPatient}
            openInNewTab={false}
            hidePricing
          />
        )}
      </div>
    )
  }

  // Medical Record — nursing checklist report for active admitted patients
  if (screen === 'n-medical-record') {
    return (
      <div className="flex min-h-full flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4 flex-1 min-h-0 flex flex-col">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm flex flex-col min-h-[420px] overflow-hidden min-w-0 flex-1">
            <div className="font-semibold mb-2 flex-shrink-0">Medical Record</div>
            <MedicalRecordChecklistReport />
          </section>
        </div>
      </div>
    )
  }

  if (screen === 'n-other') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <DashboardCard title="Other Services" onAdd={() => guardClinicalCreate(() => setShowServiceRequestModal(true))} addButtonTitle="Add Service Request">
            <ServiceRequestList
              patient={selectedPatient}
              refreshKey={serviceRequestRefreshKey}
              template_dt="Healthcare Service Template"
              onPatientClick={handlePatientSelect}
              practitionerFieldLabel="Nurse"
            />
          </DashboardCard>
        </div>
        {showServiceRequestModal && (
          <CreateServiceRequestModal
            onClose={() => setShowServiceRequestModal(false)}
            onSuccess={() => {
              setServiceRequestRefreshKey(prev => prev + 1)
              setShowServiceRequestModal(false)
            }}
            initialPatient={selectedPatient}
             initialTemplate="Healthcare Service Template" 
          />
        )}
      </div>
    )
  }

  if (screen === 'n-hygiene-barcode') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <HygieneBarcodePanel />
        </div>
      </div>
    )
  }

  // Session & Appointments — card navigation (Session Schedule | Appointments)
  if (screen === 'n-session') {
    const activeSessionCard =
      SESSION_NAV_CARDS.find((card) => card.id === activeSessionTab) ?? SESSION_NAV_CARDS[0]

    return (
      <div className="flex flex-col h-full min-w-0">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />

        <div className="flex-1 min-w-0 overflow-y-auto p-4 space-y-4">
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-2 max-w-2xl">
            {SESSION_NAV_CARDS.map((card) => {
              const Icon = card.icon
              const isActive = activeSessionTab === card.id
              return (
                <button
                  key={card.id}
                  type="button"
                  onClick={() => handleSessionTabChange(card.id)}
                  className={`flex flex-col items-center justify-center gap-2 rounded-xl border-2 px-2 py-3 text-center transition-all hover:shadow-md ${
                    isActive
                      ? `${card.color} shadow-sm`
                      : 'border-slate-200 bg-white text-slate-700 hover:border-slate-300'
                  }`}
                >
                  <div className={`rounded-lg p-2.5 ${isActive ? 'bg-white/60' : 'bg-slate-100'}`}>
                    <Icon className={`h-5 w-5 ${isActive ? card.iconColor : 'text-slate-500'}`} />
                  </div>
                  <p className={`text-xs font-semibold leading-tight sm:text-sm ${isActive ? '' : 'text-slate-800'}`}>
                    {card.title}
                  </p>
                </button>
              )
            })}
          </div>

          <CardFilterContext.Provider value={sessionShowFilters}>
            <section className="bg-white border border-slate-200 rounded-lg shadow-sm">
              <div className="flex items-center justify-between px-4 py-2.5 border-b border-slate-100">
                <h2 className="text-sm font-semibold text-slate-800">{activeSessionCard.title}</h2>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setSessionShowFilters((prev) => !prev)}
                    className={`p-1.5 rounded-md border transition-colors ${
                      sessionShowFilters
                        ? 'bg-primary/10 border-primary text-primary'
                        : 'border-slate-300 text-slate-500 hover:bg-slate-50'
                    }`}
                    title={sessionShowFilters ? 'Hide filters' : 'Show filters'}
                  >
                    <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M3 4a1 1 0 011-1h16a1 1 0 011 1v2a1 1 0 01-.293.707L13 13.414V19a1 1 0 01-.553.894l-4 2A1 1 0 017 21v-7.586L3.293 6.707A1 1 0 013 6V4z" />
                    </svg>
                  </button>
                  {activeSessionTab === 'session-schedule' && (
                    <button
                      type="button"
                      onClick={() => guardClinicalCreate(() => setShowSessionScheduleModal(true))}
                      className="w-7 h-7 rounded-full bg-primary text-white flex items-center justify-center hover:bg-primary/90 transition-colors text-base font-bold"
                      title="Add Session Schedule"
                    >
                      +
                    </button>
                  )}
                </div>
              </div>

              <div className="overflow-x-auto overflow-y-auto max-h-[480px] p-3" style={{ scrollbarWidth: 'thin' }}>
                {activeSessionTab === 'session-schedule' ? (
                  <SessionScheduleList
                    embedded
                    roleGroup="Nurse"
                    patient={selectedPatient}
                    admissionNumber={activeAdmission}
                    refreshKey={sessionScheduleRefreshKey}
                  />
                ) : (
                  <AppointmentList
                    embedded
                    patient={selectedPatient}
                    onPatientClick={handlePatientSelect}
                  />
                )}
              </div>
            </section>
          </CardFilterContext.Provider>
        </div>

        {showSessionScheduleModal && (
          <CreateSessionScheduleModal
            onClose={() => setShowSessionScheduleModal(false)}
            onSuccess={() => {
              setSessionScheduleRefreshKey((prev) => prev + 1)
              setShowSessionScheduleModal(false)
            }}
            initialAdmission={activeAdmission}
            initialPatientVisit={activeVisit}
          />
        )}
      </div>
    )
  }

  // Morse Fall Scale
  if (screen === 'n-fall') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <MorseFallScaleList
              patient={selectedPatient}
              refreshKey={morseFallRefreshKey}
              onPatientClick={handlePatientSelect}
              defaultAdmission={activeAdmission || undefined}
              onRecordCreated={() => setMorseFallRefreshKey((k) => k + 1)}
              allowEditWithin24h
            />
          </section>
        </div>
      </div>
    )
  }

  // Sleeping Pattern
  if (screen === 'n-sleep') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <SleepingPatternList
              patient={selectedPatient}
              refreshKey={sleepingPatternRefreshKey}
              onAdd={() => setShowSleepingPatternModal(true)}
              allowEditWithin24h
            />
          </section>
        </div>
        {showSleepingPatternModal && (
          <CreateSleepingPatternModal
            onClose={() => setShowSleepingPatternModal(false)}
            onSuccess={() => {
              setSleepingPatternRefreshKey(prev => prev + 1)
              setShowSleepingPatternModal(false)
            }}
            initialPatient={selectedPatient}
          />
        )}
      </div>
    )
  }

  if (screen === 'n-patient-history') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <div className="font-semibold mb-4 flex items-center justify-between">
              <span>Patient History</span>
              <button
                onClick={() => guardClinicalCreate(() => setShowPatientHistoryModal(true))}
                className="w-6 h-6 rounded-full bg-primary text-white flex items-center justify-center hover:bg-primary/90 transition-colors text-sm font-bold"
                title="New Patient History"
              >
                +
              </button>
            </div>
            <p className="text-sm text-slate-600 mb-3">
              Structured patient history records with template-driven attribute items and detailed descriptions.
            </p>
            <PatientHistoryList
              patient={selectedPatient}
              refreshKey={patientHistoryRefreshKey}
            />
          </section>
        </div>
        {showPatientHistoryModal && (
          <PatientHistoryModal
            admissionNo=""
            patient={selectedPatient}
            patientName=""
            onClose={() => setShowPatientHistoryModal(false)}
            onSuccess={() => {
              setPatientHistoryRefreshKey(prev => prev + 1)
              setShowPatientHistoryModal(false)
            }}
          />
        )}
      </div>
    )
  }

  if (screen === 'n-physical-exam') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <DashboardCard
            title="Physical Examination"
            onAdd={() => guardClinicalCreate(() => setShowPhysicalExamModal(true))}
            addButtonTitle="New Physical Examination"
          >
            <div className="text-sm text-slate-600 mb-3">
              Record physical examination findings by body system — skin, CVS/Resp, CNC, GIT and others.
            </div>
            <PhysicalExaminationList
              patient={selectedPatient}
              refreshKey={physicalExamRefreshKey}
            />
          </DashboardCard>
        </div>
        {showPhysicalExamModal && (
          <PhysicalExaminationModal
            admissionNo=""
            patient={selectedPatient}
            patientName=""
            onClose={() => setShowPhysicalExamModal(false)}
            onSuccess={() => {
              setPhysicalExamRefreshKey(prev => prev + 1)
              setShowPhysicalExamModal(false)
            }}
          />
        )}
      </div>
    )
  }

  if (screen === 'n-suicide-risk') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <DashboardCard
            title="Suicide Risk Assessments"
            onAdd={() => guardClinicalCreate(() => setShowCreateSuicideRiskModal(true))}
            addButtonTitle="Create Suicide Risk Assessment"
          >
            <SuicideRiskAssessmentList
              patient={selectedPatient}
              refreshKey={suicideRiskRefreshKey}
            />
          </DashboardCard>
        </div>
        {showCreateSuicideRiskModal && (
          <CreateSuicideRiskAssessmentModal
            patient={selectedPatient}
            defaultAdmission={mode === 'IP' ? activeAdmission || undefined : undefined}
            defaultVisit={mode === 'OP' ? activeVisit || undefined : undefined}
            onClose={() => setShowCreateSuicideRiskModal(false)}
            onSuccess={() => {
              setShowCreateSuicideRiskModal(false)
              setSuicideRiskRefreshKey((prev) => prev + 1)
              toast.success('Suicide Risk Assessment created successfully')
            }}
          />
        )}
      </div>
    )
  }

  // Show Discharge Form (list of discharges with + button) — hidden in OP mode
  if (screen === NURSE_DISCHARGE_SCREEN_ID && modeForScreens !== 'OP') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <DashboardCard
            title="Discharge Form / Procedure"
            onAdd={handleOpenDischarge}
            addButtonTitle={dischargeHasDraft ? 'Continue discharge' : 'Start discharge'}
          >
            {dischargeHasDraft && draftAdmissionNo && (
              <div className="mb-2 text-xs text-amber-700">
                Draft on server — open from the list ⋮ menu or use + to continue
              </div>
            )}
            <DischargeList patient={selectedPatient} key={dischargeRefreshKey} onPatientClick={handlePatientSelect} />
          </DashboardCard>
        </div>
      </div>
    )
  }

  // Show Package Details – dashboard: available packages, active admission, assigned package (from Quotation) — hidden in OP mode
  if (screen === 'n-package' && mode !== 'OP') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <div className="font-semibold mb-4">Package Detail</div>
            <PackageDetailView patient={selectedPatient} />
          </section>
        </div>
      </div>
    )
  }

  // Sick Leave
  if (screen === 'n-sick') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <SickLeaveList
              patient={selectedPatient}
              refreshKey={sickLeaveRefreshKey}
              onAdd={() => setShowSickLeaveModal(true)}
              addButtonTitle="Add Sick Leave"
              onPatientClick={handlePatientSelect}
            />
          </section>
        </div>
        {showSickLeaveModal && (
          <CreateSickLeaveModal
            patient={selectedPatient}
            onClose={() => setShowSickLeaveModal(false)}
            onSuccess={() => {
              setShowSickLeaveModal(false)
              setSickLeaveRefreshKey((prev) => prev + 1)
              toast.success('Sick leave saved')
            }}
          />
        )}
      </div>
    )
  }

  // Mental Status
  if (screen === 'n-mental') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <MentalStateList
              patient={selectedPatient}
              refreshKey={mentalStateRefreshKey}
              onAdd={() => setShowMentalStateModal(true)}
              allowEditWithin24h
            />
          </section>
        </div>
        {showMentalStateModal && (
          <CreateMentalStateModal
            patient={selectedPatient}
            onClose={() => setShowMentalStateModal(false)}
            onSuccess={() => {
              setShowMentalStateModal(false)
              setMentalStateRefreshKey((prev) => prev + 1)
              toast.success('Mental state record saved')
            }}
          />
        )}
      </div>
    )
  }

  // Grooming Chart
  if (screen === 'n-grooming' || screen === 'n-groom') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <GroomingChartList
              patient={selectedPatient}
              refreshKey={groomingRefreshKey}
              onAdd={() => setShowGroomingModal(true)}
              allowEditWithin24h
            />
          </section>
        </div>
        {showGroomingModal && (
          <CreateGroomingChartModal
            patient={selectedPatient}
            onClose={() => setShowGroomingModal(false)}
            onSuccess={() => {
              setShowGroomingModal(false)
              setGroomingRefreshKey((prev) => prev + 1)
              toast.success('Grooming chart saved')
            }}
          />
        )}
      </div>
    )
  }

  // Patient Assessment
  if (screen === 'n-assess') {
    return (
      <div className="flex flex-col">
        <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />
        <div className="p-4">
          <section className="bg-white border border-slate-200 rounded-lg p-4 shadow-sm">
            <PatientAssessmentList
              patient={selectedPatient}
              refreshKey={patientAssessmentRefreshKey}
              onAdd={() => setShowPatientAssessmentModal(true)}
              allowEditWithin24h
            />
          </section>
        </div>
        {showPatientAssessmentModal && (
          <CreatePatientAssessmentModal
            patient={selectedPatient}
            onClose={() => setShowPatientAssessmentModal(false)}
            onSuccess={() => {
              setShowPatientAssessmentModal(false)
              setPatientAssessmentRefreshKey((prev) => prev + 1)
            }}
          />
        )}
      </div>
    )
  }

  // OP Visit Note – reuse Patient Visit page
  if (screen === 'n-op') {
    return <PatientVisitPage />
  }

  return (
    <div className="flex min-h-full flex-col">
      <PatientCareHeader selectedPatient={selectedPatient || ''} onPatientSelect={handlePatientSelect} patients={[]} />

      {/* Same card stack as the doctor dashboard (minus appointments) — nurse-dept request. */}
      <div className="flex flex-col gap-4 p-4">
        <OutpatientVisitsCard
          listingScreen="n-op"
          patient={selectedPatient || undefined}
          onPatientSelect={handlePatientSelect}
          onVisitActivate={handleVisitActivate}
        />

        {costCenterCareScope !== 'op_only' && (
          <InpatientAdmissionsCard
            listingScreen="admission"
            patient={selectedPatient || undefined}
            onPatientSelect={handlePatientSelect}
            onAdmissionActivate={handleAdmissionActivate}
          />
        )}

        <DashboardCard
          fixedHeight
          title="Warnings & Messages"
          onAdd={() => guardClinicalCreate(() => setShowWarningModal(true))}
          addButtonTitle="Add Warning / Message"
          listingScreen="n-first"
        >
          <WarningMessagesList
            patient={selectedPatient || undefined}
            noPatientScope="all"
            key={warningRefreshKey}
            onPatientClick={handlePatientSelect}
          />
        </DashboardCard>

        <DashboardCard
          fixedHeight
          title="Sticky Notes"
          onAdd={() => guardClinicalCreate(() => setShowStickyNoteModal(true))}
          addButtonTitle="Add Sticky Note"
          listingScreen="n-sticky-notes"
        >
          <WarningMessagesList
            patient={selectedPatient || undefined}
            noPatientScope="all"
            specialPhoneScope="special_only"
            key={`sticky-${warningRefreshKey}`}
            title="Sticky Notes"
            onPatientClick={handlePatientSelect}
          />
        </DashboardCard>

        <DashboardCard
          fixedHeight
          title={labCardTab === 'reports' ? 'Lab Test Report - Pending for Review' : 'Lab Requests'}
          onAdd={() =>
            guardClinicalCreate(() =>
              labCardTab === 'reports' ? setShowLabTestModal(true) : setShowLabRequestModal(true)
            )
          }
          addButtonTitle={labCardTab === 'reports' ? 'Add Lab Test Report' : 'Add Lab Request'}
          listingScreen="n-lab"
          headerExtra={
            <div className="flex items-center gap-1.5">
              <div className="flex rounded-md border border-slate-300 bg-white p-0.5 text-xs font-semibold">
                {([
                  ['reports', 'REPORTS'],
                  ['requests', 'REQUESTS'],
                ] as const).map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setLabCardTab(id)}
                    className={`rounded px-2 py-0.5 transition-colors ${
                      labCardTab === id ? 'bg-primary text-white' : 'text-slate-500 hover:bg-slate-100'
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              {labCardTab === 'reports' ? (
                <div className="flex items-center gap-2">
                  {nurseLabSaveHeader}
                  {selectedPatient ? (
                    <button
                      type="button"
                      onClick={() => setShowLabTrends(true)}
                      className="inline-flex items-center gap-1 rounded-md border border-primary/40 px-2 py-1 text-xs font-medium text-primary hover:bg-primary/5"
                      title="Lab results over time — dates in columns, tests in rows"
                    >
                      📈 Lab Trends
                    </button>
                  ) : null}
                </div>
              ) : null}
            </div>
          }
        >
          {labCardTab === 'reports' ? (
            <LabTestList
              patient={selectedPatient || undefined}
              defaultStatus="Pending Review"
              byNurse={true}
              key={labTestRefreshKey}
              onPatientClick={handlePatientSelect}
              {...nurseLabBatchListProps}
            />
          ) : (
            <ServiceRequestList
              patient={selectedPatient || undefined}
              refreshKey={serviceRequestRefreshKey}
              template_dt="Lab Test Template"
              onPatientClick={handlePatientSelect}
            />
          )}
        </DashboardCard>

        <DashboardCard
          fixedHeight
          title="Current Prescription"
          listingScreen="single-prescription"
          headerExtra={<IpMedicationPlanPrintButton />}
        >
          <PrescriptionList
            patient={selectedPatient || undefined}
            refreshKey={prescriptionRefreshKey}
            onPatientClick={handlePatientSelect}
          />
        </DashboardCard>

        {modeForScreens !== 'OP' ? (
          <DashboardCard
            fixedHeight
            title="Discharge Form"
            onAdd={handleOpenDischarge}
            addButtonTitle={dischargeHasDraft ? 'Continue discharge' : 'Start discharge'}
            listingScreen={NURSE_DISCHARGE_SCREEN_ID}
          >
            {dischargeHasDraft && draftAdmissionNo ? (
              <div className="mb-2 text-xs text-amber-700">
                Draft on server — open from the list ⋮ menu or use + to continue
              </div>
            ) : null}
            <DischargeList
              patient={selectedPatient || undefined}
              key={dischargeRefreshKey}
              onPatientClick={handlePatientSelect}
            />
          </DashboardCard>
        ) : null}
      </div>

      {showLabTrends && (
        <div className="fixed inset-0 z-50 flex items-start justify-end" onClick={() => setShowLabTrends(false)}>
          <div className="absolute inset-0 bg-primary/15 backdrop-blur-[2px]" />
          <div
            className="relative z-10 flex h-full w-full max-w-5xl flex-col border-l border-slate-200 bg-white shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex shrink-0 items-center justify-between border-b border-slate-200 px-5 py-3">
              <div>
                <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Lab Trends</p>
                <p className="text-sm font-semibold text-slate-900">Results over time — dates in columns, tests in rows</p>
              </div>
              <button
                type="button"
                onClick={() => setShowLabTrends(false)}
                className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100"
                aria-label="Close"
              >
                ✕
              </button>
            </div>
            <div className="min-h-0 flex-1 overflow-auto p-4">
              <LabTestHistory patientId={selectedPatient || undefined} onPatientChange={handlePatientSelect} />
            </div>
          </div>
        </div>
      )}

      {showWarningModal && (
        <CreateWarningMessageModal
          onClose={() => setShowWarningModal(false)}
          onSuccess={() => {
            setWarningRefreshKey(prev => prev + 1)
            setShowWarningModal(false)
          }}
          initialPatient={selectedPatient}
        />
      )}

      {showStickyNoteModal && (
        <CreateWarningMessageModal
          onClose={() => setShowStickyNoteModal(false)}
          onSuccess={() => {
            setWarningRefreshKey(prev => prev + 1)
            setShowStickyNoteModal(false)
          }}
          initialPatient={selectedPatient}
          defaultSpecialPhoneWarning
          title="Create Sticky Note"
          submitLabel="Create Sticky Note"
        />
      )}

      {showLabTestModal && (
        <CreateLabTestModal
          onClose={() => setShowLabTestModal(false)}
          onSuccess={() => {
            setLabTestRefreshKey(prev => prev + 1)
            setShowLabTestModal(false)
          }}
          initialPatient={selectedPatient}
          templatesNurseOnly
        />
      )}

      {showLabRequestModal && (
        <CreateServiceRequestModal
          onClose={() => setShowLabRequestModal(false)}
          onSuccess={() => {
            setServiceRequestRefreshKey((prev) => prev + 1)
            setShowLabRequestModal(false)
            toast.success('Lab request created successfully')
          }}
          initialPatient={selectedPatient}
          labTestTemplateOnly
          nurseLabTemplatesOnly
        />
      )}

      {showServiceRequestModal && (
        <CreateServiceRequestModal
          onClose={() => setShowServiceRequestModal(false)}
          onSuccess={() => {
            setServiceRequestRefreshKey(prev => prev + 1)
            setShowServiceRequestModal(false)
            toast.success('Service request created successfully')
          }}
          initialPatient={selectedPatient}
          initialTemplate='Healthcare Service Template'
        />
      )}

      {showGivenMedicineModal && (
        <CreateMedicineGivenModal
          initialPatient={selectedPatient}
          inpatientRecord={mode === 'IP' ? activeAdmission : null}
          patientEncounter={mode === 'OP' ? activeVisit : null}
          onClose={() => setShowGivenMedicineModal(false)}
          onSuccess={() => {
            setGivenRefreshKey((prev) => prev + 1)
            setShowGivenMedicineModal(false)
          }}
        />
      )}

      {showPharmacyGiveOutModal && (
        <NursingPharmacyGiveOutModal
          initialPatient={selectedPatient}
          inpatientRecord={mode === 'IP' ? activeAdmission : undefined}
          onClose={() => setShowPharmacyGiveOutModal(false)}
          onSuccess={() => {
            setPharmacyGiveOutRefreshKey((k) => k + 1)
            setShowPharmacyGiveOutModal(false)
          }}
        />
      )}
    </div>
  )
}

