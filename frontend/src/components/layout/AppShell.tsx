import type { CSSProperties, ReactNode } from 'react'
import { useState, useMemo, useEffect, useCallback, useRef } from 'react'
import { NavLink, useLocation, useNavigate } from 'react-router-dom'
import { ChevronDown, ChevronRight, Folder, PanelLeftClose, PanelLeftOpen } from 'lucide-react'
import { UserMenu } from '../user/UserMenu'
import {
  AppShellContext,
  APP_SIDEBAR_COLLAPSED_STORAGE_KEY,
  APP_SIDEBAR_WIDTH_COLLAPSED_RAIL,
  APP_SIDEBAR_WIDTH_EXPANDED,
  APP_TOPBAR_HEIGHT_PX,
} from '../../contexts/AppShellContext'
import { BranchSelector } from './BranchSelector'
import { NotificationBell } from '../notifications/NotificationBell'
import { SidebarCareModePicker } from './SidebarCareModePicker'
import { PortalBlankWorkspace } from './PortalBlankWorkspace'
import { doctorScreenGroups, assessmentScreens } from '../../config/doctorScreens'
import { foldersFirst } from '../../config/navGroups'
import { useAuth } from '../../providers/AuthProvider'
import { useCareContext } from '../../providers/CareContextProvider'
import { useRiskAssessmentGaps } from '../../hooks/useRiskAssessmentGaps'
import { HOMICIDE_RISK_SCREEN_ID, SUICIDAL_RISK_SCREEN_ID } from '../../services/generalRisk'
import { canViewPatient360, canAccessRoute, getVisibleMainLinks, type MainLinkItem, type ScreenGroup } from '../../config/permissions'
import type { ScreenItem } from '../../config/doctorScreens'
import { SHOW_EMPLOYEE_PORTAL } from '../../config/features'
import { careScopeFromCostCenterField, filterDoctorScreenGroups, filterNurseScreenGroups, filterReceptionScreenGroups } from '../../config/costCenterCareScope'
import { AppBrandLogo } from './AppBrandLogo'
import {
  DOCTOR_DISCHARGE_SCREEN_ID,
  isInpatientDischargeRoute,
  modeForInpatientDischargeScreens,
  NURSE_DISCHARGE_SCREEN_ID,
} from '../../utils/inpatientDischargeRoute'
import { stripDischargeFlowParams } from '../../utils/dischargeNavigation'

// ─── Nurse screens ────────────────────────────────────────────────────────────

const nurseScreenGroups: ScreenGroup[] = [
  {
    groupTitle: 'Daily Routine Care',
    screens: [
      { id: 'n-assess', title: 'Patient Assessment' },
      { id: 'n-groom',  title: 'Grooming Chart' },
      { id: 'n-sleep',  title: 'Sleeping Pattern' },
      { id: 'n-mental', title: 'Mental Status' },
      { id: 'n-env',    title: 'Environmental Checklist' },
      { id: 'n-fall',   title: 'Morse Fall Scale' },
    ],
  },
  {
    groupTitle: 'Patient Medication',
    hubScreenId: 'n-patient-medication',
    screens: [
      { id: 'n-daily-med', title: 'Daily Medication Chart' },
      { id: 'n-med-sheet', title: 'Medication Sheet' },
      { id: 'n-reminder',  title: 'Long Acting Medicines' },
      { id: 'n-given',     title: 'Given Medicines' },
      { id: 'n-pharmacy-giveout', title: 'Pharmacy Give Out' },
    ],
  },
  {
    // Mirrors the doctor's Documentation group (+ TPR); warnings live on the dashboard.
    groupTitle: 'Documentation',
    screens: [
      { id: 'n-doctor-order', title: 'Doctors Order' },
      { id: 'n-psy-notes',   title: 'Psychology Notes' },
      { id: 'n-psy-order',   title: 'Psychology Order' },
      { id: 'n-nut',         title: 'Nutritionist Notes' },
      { id: 'n-ther',        title: 'Therapist Notes' },
      { id: 'n-nurse-notes', title: 'Nursing Notes' },
      { id: 'n-med-notes',   title: 'Patient Medication Notes' },
      { id: 'n-tpr',         title: 'TPR / Vital Signs' },
    ],
  },
  {
    groupTitle: '',
    screens: [{ id: 'n-ob', title: 'Observation Level' }],
  },
  {
    groupTitle: '',
    screens: [
      { id: 'n-patient-history', title: 'Patient History Form' },
      { id: 'n-physical-exam', title: 'Physical Examination' },
      { id: 'n-suicide-risk', title: 'Suicide Risk Assessment' },
    ],
  },
  {
    // ECT folder: mirrors the doctor sidebar — ECT Service (hub) + ECT Forms.
    groupTitle: 'ECT',
    hubScreenId: 'n-ip-services',
    screens: [
      { id: 'n-ip-services', title: 'ECT Service' },
      { id: 'n-ect', title: 'ECT Forms' },
    ],
  },
  {
    groupTitle: '',
    screens: [{ id: 'n-lab', title: 'Laboratory' }],
  },
  {
    groupTitle: '',
    screens: [{ id: 'n-medical-record', title: 'Medical Record' }],
  },
  {
    groupTitle: 'Other Services',
    screens: [
      { id: 'n-other', title: 'Other Services' },
      { id: 'n-hygiene-barcode', title: 'Hygiene Barcode' },
      { id: 'n-sick', title: 'Sick Leave' },
    ],
  },
  {
    groupTitle: '',
    screens: [{ id: 'n-session', title: 'Session Scheduling' }],
  },
  {
    groupTitle: '',
    screens: [{ id: 'n-inventory', title: 'Inventory Dashboard' }],
  },
  {
    groupTitle: '',
    screens: [{ id: 'n-my-tasks', title: 'My Tasks' }],
  },
  {
    groupTitle: '',
    screens: [{ id: 'n-nurse-tasks', title: 'Assign Task' }],
  },
  {
    groupTitle: '',
    screens: [{ id: 'n-discharge', title: 'Discharge' }],
  },
]

// ─── Other role screens ───────────────────────────────────────────────────────

const pharmacyScreens = [
  // 'p-stock' (Stock) removed — it rendered the same view as the Pharmacy dashboard landing (/pharmacy).
  { id: 'p-discharge', title: 'Pending Discharge' },
]

const labScreens = [
  // { id: 'l-pending', title: 'Pending Samples / Tests' },
  // { id: 'l-history', title: 'Patient History (Medical)' },
  { id: 'l-setup',     title: 'Lab Test Setup' },
  // 'l-results' (Lab Test & Result) merged into the Lab Dashboard's "Tests & Results" card.
  // { id: 'l-sample',  title: 'Sample Collection' },
  { id: 'l-out',       title: 'Outsourced Tests' },
  // Past Medical History not needed for lab technicians (use Patient History elsewhere if dual-roled).
  { id: 'l-inventory', title: 'Inventory Dashboard' },
  { id: 'l-reports', title: 'Reports' },
  // { id: 'l-review',  title: 'Lab Test Review' },
]

const receptionScreenGroups: ScreenGroup[] = [
  {
    groupTitle: 'Patient Registration',
    screens: [
      { id: 'patients',    title: 'Edit Patient Details' },
      { id: 'r-new-op',    title: 'New Patient Registration' },
      { id: 'r-insurance', title: 'Insurance Patient Register' },
    ],
  },
  {
    groupTitle: 'Appointments & Scheduling',
    screens: [
      { id: 'r-appointments-freeze', title: 'Appointments' },
      { id: 'r-sticky-notes', title: 'Sticky Notes' },
      { id: 'r-practitioner-unavailability', title: 'Practitioner Unavailability' },
      { id: 'r-followup',            title: 'Follow-up Dashboard' },
      { id: 'r-iop',                 title: 'IOP Dashboard' },
    ],
  },
  {
    groupTitle: 'Admission & Discharge',
    screens: [
      { id: 'r-reg',       title: 'Admission' },
      { id: 'r-discharge', title: 'Discharge' },
      { id: 'r-medical-consent',   title: 'Patient Medical Consent' },
      { id: 'r-financial-consent', title: 'Informed Financial Consent' },
      { id: 'r-signatures',        title: 'Admission e-Signatures' },
    ],
  },
  {
    groupTitle: 'Patient Visits',
    screens: [
      { id: 'r-visit',           title: 'Patient Visit' },
      { id: 'r-daily-auto-visit', title: 'Daily Auto Visit' },
    ],
  },
  {
    groupTitle: 'Services & Referrals',
    screens: [
      { id: 'r-service-requests', title: 'Service Requests / Booked Lab' },
      { id: 'r-referral',         title: 'Patient Referral' },
      { id: 'r-observation',      title: 'Observation' },
      { id: 'r-internal-transfer', title: 'Internal Transfer' },
      { id: 'r-long-acting-meds', title: 'Long Acting Medicine' },
      { id: 'r-packages',         title: 'Packages' },
    ],
  },
  {
    groupTitle: 'Billing',
    screens: [
      { id: 'billing',                        title: 'Billing Dashboard' },
      { id: 'billing-additional-collection',  title: 'Cross‑Branch Payment' },
      { id: 'billing-internal-employee',      title: 'Internal Employee Billing' },
    ],
  },
  {
    groupTitle: 'Reports',
    screens: [
      { id: 'r-reports', title: 'General Reports' },
      { id: 'r-price-report', title: 'Price Report' },
    ],
  },
  {
    groupTitle: '',
    screens: [{ id: 'r-promotions', title: 'Promotion Analysis' }],
  },
  {
    groupTitle: '',
    screens: [{ id: 'r-handover-notes', title: 'Daily Handover & Shift Notes' }],
  },
]

const insuranceScreens = [
  { id: 'i-register', title: 'Patient Register' },
  // { id: 'i-claims',   title: 'Claims' },
]

// First 11 screens (ECT/anesthesia forms) removed from the sidebar — they are
// already reachable as cards on the Anesthesiologist dashboard.
const anesthesiologistScreens = [
  { id: 'a-physical',           title: 'Physical Examination' },
  { id: 'a-patient-history',    title: 'Patient History' },
]

const psychologyScreens = [
  { id: 'p-dx',              title: 'Diagnoses' },
  { id: 'p-warn',            title: 'Warnings & Messages' },
  { id: 'p-mh',              title: 'Past Medical History' },
  { id: 'p-patient-history', title: 'Patient History' },
  { id: 'p-physical',        title: 'Physical Examination' },
].sort((a, b) => a.title.localeCompare(b.title))

const nutritionistScreens = [
  { id: 'nut-notes', title: 'Nutritionist Notes' },
  { id: 'nut-session', title: 'Session Scheduling' },
]

const psychologistScreenGroups: ScreenGroup[] = [
  {
    groupTitle: 'Psychology',
    screens: psychologyScreens,
  },
  {
    // Mirrors the doctor's Documentation group.
    groupTitle: 'Documentation',
    screens: [
      { id: 'p-doctor-order', title: 'Doctors Orders' },
      { id: 'p-notes',        title: 'Psychology Notes' },
      { id: 'p-orders',       title: 'Psychology Orders' },
      { id: 't-notes',        title: 'Occupational Therapy Notes' },
      { id: 'p-nurse-notes',  title: 'Nursing Notes' },
    ],
  },
  {
    groupTitle: 'Scales & Assessments',
    screens: [{ id: 'fall', title: 'Morse Fall Scale' }, ...assessmentScreens],
  },
  {
    groupTitle: '',
    screens: [{ id: 't-session', title: 'Session Scheduler' }],
  },
]

const therapyScreenGroups: ScreenGroup[] = [
  {
    groupTitle: '',
    screens: [{ id: 't-notes', title: 'Therapy Notes' }],
  },
  {
    groupTitle: '',
    screens: [{ id: 't-session', title: 'Session Scheduler' }],
  },
  {
    groupTitle: '',
    screens: [{ id: 't-appointments', title: 'Appointments' }],
  },
  {
    // Mirrors the doctor's Documentation group.
    groupTitle: 'Documentation',
    screens: [
      { id: 'th-doctor-order', title: 'Doctors Orders' },
      { id: 'th-psy-notes',    title: 'Psychology Notes' },
      { id: 'th-psy-order',    title: 'Psychology Orders' },
      { id: 'th-nut',          title: 'Nutrition Notes' },
      { id: 'th-nurse-notes',  title: 'Nursing Notes' },
    ],
  },
]

const nutritionistScreenGroups: ScreenGroup[] = [
  {
    groupTitle: 'Nutritionist',
    screens: nutritionistScreens,
  },
]

// ─── Main links ───────────────────────────────────────────────────────────────

/** Nurse sidebar id for the suicide risk screen (see `nurseScreenGroups`). */
const NURSE_SUICIDAL_RISK_SCREEN_ID = 'n-suicide-risk'

const ALL_MAIN_LINKS: MainLinkItem[] = [
  { to: '/doctor',           label: 'Doctor',           screenGroups: doctorScreenGroups,     prefix: '/doctor' },
  { to: '/nurse',            label: 'Nurse',            screenGroups: nurseScreenGroups,       prefix: '/nurse' },
  { to: '/lab',              label: 'Lab',              screens: labScreens,                  prefix: '/lab' },
  { to: '/psychologist',     label: 'Psychologist',     screenGroups: psychologistScreenGroups, prefix: '/psychologist' },
  { to: '/therapy',          label: 'Occupational Therapist',          screenGroups: therapyScreenGroups,      prefix: '/therapy' },
  { to: '/nutritionist',     label: 'Nutritionist',     screenGroups: nutritionistScreenGroups, prefix: '/nutritionist' },
  { to: '/anesthesiologist', label: 'Anesthesiologist', screens: anesthesiologistScreens,     prefix: '/anesthesiologist' },
  { to: '/reception',        label: 'Reception',        screenGroups: receptionScreenGroups,   prefix: '/reception' },
  { to: '/insurance',        label: 'Insurance',        screens: insuranceScreens,            prefix: '/insurance' },
  { to: '/pharmacy',         label: 'Pharmacy',         screens: pharmacyScreens,           prefix: '/pharmacy' },
  { to: '/patient',          label: 'Edit Patient Details', screens: [],                      prefix: '/patient' },
  { to: '/patient-history',  label: 'Patient History',  screens: [],                          prefix: '/patient-history' },
  { to: '/employee',         label: 'Employee',         screens: [],                          prefix: '/employee' },
  { to: '/ip-quotation',     label: 'IP Quotation',     screens: [],                          prefix: '/ip-quotation' },
  { to: '/qmps',             label: 'QMPS',             screens: [],                          prefix: '/qmps' },
  { to: '/staff-activity-audit', label: 'Staff Activity Audit', screens: [],                  prefix: '/staff-activity-audit' },
]

/** Single-admission discharge — not part of care context; drop when navigating away. */
function stripInpatientDischargeFlowParams(params: URLSearchParams): void {
  stripDischargeFlowParams(params)
}

/** Keep patient / mode / admission query params when switching sidebar screens. */
function buildScreenPath(basePath: string, screenId: string, currentSearch: string): string {
  const params = new URLSearchParams(currentSearch)
  stripInpatientDischargeFlowParams(params)
  params.delete('blank')
  params.set('screen', screenId)
  const qs = params.toString()
  return qs ? `${basePath}?${qs}` : basePath
}

/** Role home link: drop screen / blank only, keep care context query params. */
function buildRoleHomePath(basePath: string, currentSearch: string): string {
  const params = new URLSearchParams(currentSearch)
  stripInpatientDischargeFlowParams(params)
  params.delete('screen')
  params.delete('blank')
  const qs = params.toString()
  return qs ? `${basePath}?${qs}` : basePath
}

/** Cleared portal workspace (double-click role). */
function buildRoleBlankPath(basePath: string): string {
  return `${basePath}?blank=1`
}

function isBlankWorkspaceSearch(search: string): boolean {
  const params = new URLSearchParams(search)
  const blank = (params.get('blank') || '').trim().toLowerCase()
  return blank === '1' || blank === 'true' || blank === 'yes'
}

// ─── Sidebar nav styling ──────────────────────────────────────────────────────

/** Active items keep the translucent fill and get a thin green outline. */
const SIDEBAR_ACTIVE_BORDER = 'border border-emerald-300'

const SIDEBAR_LINK =
  'flex-1 px-3 py-2 rounded-md bg-white/10 text-white border hover:bg-white/20 transition-colors'
const SIDEBAR_LINK_IDLE = 'border-transparent'
const SIDEBAR_LINK_ACTIVE = `${SIDEBAR_ACTIVE_BORDER} bg-white/10 text-white font-semibold`

/** Folder (group) rows carry a soft light-blue fill so nested folders read as a
 *  level below the plain blue top-level role rows. */
const SIDEBAR_GROUP_SHAPE =
  'flex items-center gap-1.5 w-full min-w-0 px-2 py-1.5 rounded-md text-xs font-semibold tracking-wide transition-colors text-left border'
const SIDEBAR_GROUP_IDLE = 'border-transparent text-white/90 bg-sky-100/25'
const SIDEBAR_GROUP_ACTIVE = `${SIDEBAR_ACTIVE_BORDER} text-white bg-sky-100/30`

const SIDEBAR_CHEVRON =
  'p-1 rounded flex-shrink-0 text-white/70 hover:bg-white/20 transition-colors'

const SIDEBAR_SCREEN_SHAPE =
  'px-3 py-1.5 rounded-md text-xs border transition-colors'
const SIDEBAR_SCREEN_IDLE = 'border-transparent bg-white/10 text-white hover:bg-white/20'
const SIDEBAR_SCREEN_ACTIVE = `${SIDEBAR_ACTIVE_BORDER} bg-white/10 text-white font-medium hover:bg-white/20`

const OBSERVATION_SCREEN_IDS = new Set(['n-ob', 'r-observation', 'obs'])
const OBSERVATION_GROUP_TITLES = new Set(['Observation & Monitoring', 'Observation'])
/** Observation nav keeps a soft green fill when active. */
const SIDEBAR_OBSERVATION_ACTIVE =
  'bg-emerald-200/90 text-emerald-950 border border-emerald-400 font-medium'

/**
 * A flagged risk assessment still has no follow-up for the focused care episode —
 * a red outline flags the screen (and its folder) so the gap is impossible to miss.
 */
const SIDEBAR_ATTENTION_BORDER = 'border-red-500 ring-1 ring-red-300/80 shadow-sm'
const SIDEBAR_SCREEN_ATTENTION =
  `${SIDEBAR_ATTENTION_BORDER} bg-red-500/25 text-white font-semibold hover:bg-red-500/35`
const SIDEBAR_GROUP_ATTENTION =
  `${SIDEBAR_ATTENTION_BORDER} text-white bg-red-500/20 hover:bg-red-500/30`

function sidebarScreenClass(
  screenId: string,
  isActive: boolean,
  needsAttention = false,
): string {
  if (needsAttention) return `${SIDEBAR_SCREEN_SHAPE} ${SIDEBAR_SCREEN_ATTENTION}`
  if (!isActive) return `${SIDEBAR_SCREEN_SHAPE} ${SIDEBAR_SCREEN_IDLE}`
  if (OBSERVATION_SCREEN_IDS.has(screenId)) {
    return `${SIDEBAR_SCREEN_SHAPE} ${SIDEBAR_OBSERVATION_ACTIVE}`
  }
  return `${SIDEBAR_SCREEN_SHAPE} ${SIDEBAR_SCREEN_ACTIVE}`
}

function sidebarGroupClass(
  groupTitle: string,
  isActive: boolean,
  needsAttention = false,
): string {
  if (needsAttention) return `${SIDEBAR_GROUP_SHAPE} ${SIDEBAR_GROUP_ATTENTION}`
  if (!isActive) return `${SIDEBAR_GROUP_SHAPE} ${SIDEBAR_GROUP_IDLE}`
  if (OBSERVATION_GROUP_TITLES.has(groupTitle)) {
    return `${SIDEBAR_GROUP_SHAPE} ${SIDEBAR_OBSERVATION_ACTIVE}`
  }
  return `${SIDEBAR_GROUP_SHAPE} ${SIDEBAR_GROUP_ACTIVE}`
}

function sidebarRoleClass(isActive: boolean): string {
  return `${SIDEBAR_LINK} ${isActive ? SIDEBAR_LINK_ACTIVE : SIDEBAR_LINK_IDLE}`
}

/** Tooltip for a red-outlined sidebar screen (missing follow-up risk assessment). */
function riskAttentionTooltip(screenId: string): string {
  if (screenId === SUICIDAL_RISK_SCREEN_ID || screenId === NURSE_SUICIDAL_RISK_SCREEN_ID) {
    return 'Suicidal risk flagged on the General Risk Assessment — no Suicide Risk Assessment recorded for this episode yet.'
  }
  if (screenId === HOMICIDE_RISK_SCREEN_ID) {
    return 'Homicide flagged on the General Risk Assessment — no Homicide Risk Assessment recorded for this episode yet.'
  }
  return ''
}

// ─── AppShell ─────────────────────────────────────────────────────────────────

export const AppShell = ({ children }: { children: ReactNode }) => {
  const { user } = useAuth()
  const { selectedPatient, costCenterPatientCareType, mode, clearCareWorkspace, activeAdmission, activeVisit } = useCareContext()
  const ccScope = careScopeFromCostCenterField(costCenterPatientCareType)
  const location = useLocation()
  const navigate = useNavigate()
  const urlSearch = new URLSearchParams(location.search)
  const inNurseDischargeRoute = isInpatientDischargeRoute(urlSearch, [NURSE_DISCHARGE_SCREEN_ID])
  const inDoctorDischargeRoute = isInpatientDischargeRoute(urlSearch, [DOCTOR_DISCHARGE_SCREEN_ID])
  const sidebarModeForNurse = modeForInpatientDischargeScreens(mode, ccScope, inNurseDischargeRoute)
  const sidebarModeForDoctor = modeForInpatientDischargeScreens(mode, ccScope, inDoctorDischargeRoute)
  const showBlankWorkspace = isBlankWorkspaceSearch(location.search)
  const roleClickTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  // Flagged General Risk Assessment items with no follow-up assessment yet —
  // their sidebar screens (Suicide / Homicide Risk Assessment) get a red outline.
  const riskAssessmentGaps = useRiskAssessmentGaps({
    patient: selectedPatient,
    inpatientAdmission: activeAdmission,
    patientVisit: activeVisit,
  })
  const riskAttentionScreens = useMemo(() => {
    const screens = new Set<string>()
    if (riskAssessmentGaps?.needs_suicidal_risk_assessment) {
      screens.add(SUICIDAL_RISK_SCREEN_ID)
      // Nurse sidebar mirrors the same assessment under its own screen id.
      screens.add(NURSE_SUICIDAL_RISK_SCREEN_ID)
    }
    if (riskAssessmentGaps?.needs_homicide_risk_assessment) screens.add(HOMICIDE_RISK_SCREEN_ID)
    return screens
  }, [riskAssessmentGaps])

  // Derive the active screen id from the current URL query param
  const activeScreen = urlSearch.get('screen')
  const isNurseRoute = location.pathname.startsWith('/nurse')
  const isLabRoute = location.pathname.startsWith('/lab')

  const roles = user?.roles?.length
    ? user.roles
    : [user?.role, user?.role_profile_name].filter(Boolean) as string[]

  const [expandedTopics, setExpandedTopics] = useState<Set<string>>(new Set())
  const [expandedGroups, setExpandedGroups] = useState<Set<string>>(new Set())
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => {
    try {
      return localStorage.getItem(APP_SIDEBAR_COLLAPSED_STORAGE_KEY) === '1'
    } catch {
      return false
    }
  })

  const toggleTopic = (linkTo: string) => {
    setExpandedTopics((prev) => {
      const next = new Set(prev)
      next.has(linkTo) ? next.delete(linkTo) : next.add(linkTo)
      return next
    })
  }

  const toggleGroup = (linkTo: string, groupTitle: string) => {
    const key = `${linkTo}||${groupTitle}`
    setExpandedGroups((prev) => {
      const next = new Set(prev)
      next.has(key) ? next.delete(key) : next.add(key)
      return next
    })
  }

  const toggleSidebar = () => setSidebarOpen((v) => !v)
  const closeSidebar  = () => setSidebarOpen(false)

  const persistSidebarCollapsed = useCallback((collapsed: boolean) => {
    setSidebarCollapsed(collapsed)
    try {
      localStorage.setItem(APP_SIDEBAR_COLLAPSED_STORAGE_KEY, collapsed ? '1' : '0')
    } catch {
      /* ignore quota / private mode */
    }
  }, [])

  const toggleSidebarCollapsed = useCallback(() => {
    persistSidebarCollapsed(!sidebarCollapsed)
  }, [persistSidebarCollapsed, sidebarCollapsed])

  const expandSidebar = useCallback(() => {
    persistSidebarCollapsed(false)
  }, [persistSidebarCollapsed])

  const desktopSidebarWidth = sidebarCollapsed
    ? APP_SIDEBAR_WIDTH_COLLAPSED_RAIL
    : APP_SIDEBAR_WIDTH_EXPANDED

  const mainLinks = useMemo(() => {
    const links = ALL_MAIN_LINKS.map((link) => {
      if (link.to === '/doctor') {
        const base = selectedPatient
          ? doctorScreenGroups
              .map((g) => ({
                ...g,
                screens: g.screens.filter((s) => s.id !== 'patients'),
              }))
              .filter((g) => g.screens.length > 0)
          : doctorScreenGroups
        return {
          ...link,
          screenGroups: filterDoctorScreenGroups(base, ccScope, sidebarModeForDoctor)
            .map(group => ({ ...group, screens: group.screens.filter(screen =>
              screen.id === 'patient-360' ? canViewPatient360(roles) : canAccessRoute('/doctor', roles)
            ) }))
            .filter(group => group.screens.length > 0),
        }
      }
      if (link.to === '/nurse') {
        return { ...link, screenGroups: filterNurseScreenGroups(nurseScreenGroups, ccScope, sidebarModeForNurse) }
      }
      if (link.to === '/reception') {
        return { ...link, screenGroups: filterReceptionScreenGroups(receptionScreenGroups, ccScope, roles, mode) }
      }
      return link
    })
    // Sidebar layout rule: folders (titled groups) first, then the loose items — every role.
    const orderedLinks = links.map((link) =>
      link.screenGroups ? { ...link, screenGroups: foldersFirst(link.screenGroups) } : link,
    )
    const visible = getVisibleMainLinks(orderedLinks, roles)
    if (SHOW_EMPLOYEE_PORTAL) return visible
    return visible.filter((link) => link.to !== '/employee')
  }, [
    user?.name,
    (user?.roles || []).join(','),
    (user?.role || '') + (user?.role_profile_name || ''),
    selectedPatient,
    ccScope,
    costCenterPatientCareType,
    mode,
    location.search,
  ])

  const shellContextValue = useMemo(
    () => ({
      sidebarOpen,
      toggleSidebar,
      closeSidebar,
      sidebarCollapsed,
      toggleSidebarCollapsed,
      expandSidebar,
    }),
    [sidebarOpen, sidebarCollapsed, toggleSidebarCollapsed, expandSidebar],
  )

  useEffect(() => {
    return () => {
      if (roleClickTimerRef.current) clearTimeout(roleClickTimerRef.current)
    }
  }, [])

  /** Keep role + folder expanded for the current route and active screen. */
  useEffect(() => {
    const pathname = location.pathname
    const screen = activeScreen

    setExpandedTopics((prev) => {
      const next = new Set(prev)
      for (const link of mainLinks) {
        const prefix = link.prefix || link.to
        if (pathname.startsWith(prefix)) {
          next.add(link.to)
        }
      }
      return next
    })

    if (!screen) return

    setExpandedGroups((prev) => {
      const next = new Set(prev)
      for (const link of mainLinks) {
        const prefix = link.prefix || link.to
        if (!pathname.startsWith(prefix)) continue
        for (const group of link.screenGroups ?? []) {
          if (
            group.hubScreenId === screen ||
            group.screens.some((s) => s.id === screen)
          ) {
            next.add(`${link.to}||${group.groupTitle}`)
          }
        }
      }
      return next
    })
  }, [location.pathname, activeScreen, mainLinks])

  const isRolePathActive = (prefix: string) => location.pathname.startsWith(prefix)

  /** Role row is highlighted when on that role (including any nested screen). */
  const isRoleNavActive = (prefix: string) => isRolePathActive(prefix)

  /** Folder row is highlighted when it contains the current screen on this role. */
  const isGroupNavActive = (prefix: string, screens: ScreenItem[], hubScreenId?: string) =>
    isRolePathActive(prefix) &&
    !!activeScreen &&
    (activeScreen === hubScreenId || screens.some((s) => s.id === activeScreen))

  /** Leaf screen row is highlighted when it matches the current screen on this role. */
  const isScreenNavActive = (prefix: string, screenId: string) =>
    isRolePathActive(prefix) && activeScreen === screenId

  return (
    <AppShellContext.Provider value={shellContextValue}>
    <div
      className="h-screen overflow-hidden flex bg-muted"
      style={
        {
          ['--app-sidebar-width' as string]: `${desktopSidebarWidth}px`,
          ['--app-topbar-height' as string]: `${APP_TOPBAR_HEIGHT_PX}px`,
        } as CSSProperties
      }
    >
      {/* Mobile overlay */}
      {sidebarOpen && (
        <div className="md:hidden fixed inset-0 bg-black/50 z-40" onClick={closeSidebar} />
      )}

      {/* ── Sidebar ── */}
      <aside
        className={`bg-primary bg-gradient-to-b from-white/[0.07] via-transparent to-black/25 text-white flex flex-col h-screen overflow-hidden fixed md:static z-40 shadow-xl shadow-black/10 transition-[transform,width,min-width,opacity] duration-300 ease-in-out ${
          sidebarOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'
        } ${
          sidebarCollapsed
            ? 'w-[240px] md:w-0 md:min-w-0 md:opacity-0 md:pointer-events-none md:overflow-hidden'
            : 'w-[240px]'
        }`}
      >
        {/* Logo + collapse — same height as main navbar */}
        <div className="bg-primary px-2 border-b border-white/10 flex items-center gap-1.5 flex-shrink-0 h-[var(--app-topbar-height,60px)] box-border">
          <button
            type="button"
            onClick={toggleSidebarCollapsed}
            className="hidden md:inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-white/80 hover:bg-white/15 hover:text-white transition-colors"
            aria-label="Collapse sidebar"
            title="Collapse sidebar"
          >
            <PanelLeftClose className="h-4 w-4" strokeWidth={2} />
          </button>
          <AppBrandLogo />
        </div>

        <SidebarCareModePicker />

        {/* Nav */}
        <nav className="flex-1 min-h-0 overflow-y-auto p-4 flex flex-col gap-1 text-sm">
          {mainLinks.map((link) => {
            const rolePrefix = link.prefix || link.to
            const isExpanded  = expandedTopics.has(link.to)
            const hasGroups   = (link.screenGroups?.length ?? 0) > 0
            const hasScreens  = (link.screens?.length ?? 0) > 0
            const hasChildren = hasGroups || hasScreens
            const roleIsActive = isRoleNavActive(rolePrefix)

            return (
              <div key={link.to} className="flex flex-col gap-0.5">
                {/* Top-level link row — border on label only, not chevron */}
                <div className="flex items-center gap-0.5">
                  {hasChildren && (
                    <button
                      type="button"
                      onClick={() => toggleTopic(link.to)}
                      className={SIDEBAR_CHEVRON}
                      aria-label={isExpanded ? 'Collapse' : 'Expand'}
                    >
                      {isExpanded
                        ? <ChevronDown className="w-4 h-4" />
                        : <ChevronRight className="w-4 h-4" />}
                    </button>
                  )}
                  {hasChildren ? (
                    <a
                      href={buildRoleHomePath(link.to, location.search)}
                      title="Click: home · Double-click: clear workspace"
                      onClick={(e) => {
                        e.preventDefault()
                        if (roleClickTimerRef.current) {
                          clearTimeout(roleClickTimerRef.current)
                        }
                        roleClickTimerRef.current = setTimeout(() => {
                          roleClickTimerRef.current = null
                          setExpandedTopics((prev) => new Set(prev).add(link.to))
                          navigate(buildRoleHomePath(link.to, location.search))
                          closeSidebar()
                        }, 280)
                      }}
                      onDoubleClick={(e) => {
                        e.preventDefault()
                        e.stopPropagation()
                        if (roleClickTimerRef.current) {
                          clearTimeout(roleClickTimerRef.current)
                          roleClickTimerRef.current = null
                        }
                        clearCareWorkspace()
                        setExpandedTopics((prev) => {
                          const next = new Set(prev)
                          next.delete(link.to)
                          return next
                        })
                        navigate(buildRoleBlankPath(link.to))
                        closeSidebar()
                      }}
                      className={sidebarRoleClass(roleIsActive)}
                    >
                      {link.label}
                    </a>
                  ) : (
                    <NavLink
                      to={buildRoleHomePath(link.to, location.search)}
                      onClick={() => {
                        closeSidebar()
                      }}
                      className={sidebarRoleClass(roleIsActive)}
                    >
                      {link.label}
                    </NavLink>
                  )}
                </div>

                {/* ── Grouped screens ── */}
                {isExpanded && hasGroups && link.screenGroups && (
                  <div className="flex flex-col gap-0.5 ml-5 mt-0.5">
                    {link.screenGroups.map((group) => {
                      const groupKey      = `${link.to}||${group.groupTitle}`
                      const groupExpanded = expandedGroups.has(groupKey)
                      const groupIsActive = isGroupNavActive(
                        rolePrefix,
                        group.screens,
                        group.hubScreenId,
                      )

                      // Folderless entries: an empty groupTitle renders its screens
                      // as direct sidebar items (no folder row, no indent).
                      if (!group.groupTitle) {
                        return (
                          <nav key={group.screens[0]?.id || 'flat'} className="flex flex-col gap-0.5">
                            {group.screens.map((s) => (
                              <NavLink
                                key={s.id}
                                to={buildScreenPath(link.to, s.id, location.search)}
                                onClick={closeSidebar}
                                title={
                                  riskAttentionScreens.has(s.id) ? riskAttentionTooltip(s.id) : undefined
                                }
                                className={sidebarScreenClass(
                                  s.id,
                                  isScreenNavActive(rolePrefix, s.id),
                                  riskAttentionScreens.has(s.id),
                                )}
                              >
                                {s.title}
                              </NavLink>
                            ))}
                          </nav>
                        )
                      }

                      return (
                        <div key={group.groupTitle} className="flex flex-col gap-0.5">
                          <div className="flex items-center gap-0.5">
                            <button
                              type="button"
                              onClick={() => toggleGroup(link.to, group.groupTitle)}
                              className={SIDEBAR_CHEVRON}
                              aria-label={groupExpanded ? 'Collapse folder' : 'Expand folder'}
                            >
                              {groupExpanded
                                ? <ChevronDown className="w-3 h-3" />
                                : <ChevronRight className="w-3 h-3" />}
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                if (group.hubScreenId) {
                                  setExpandedGroups((prev) => new Set(prev).add(groupKey))
                                  navigate(buildScreenPath(link.to, group.hubScreenId, location.search))
                                  closeSidebar()
                                  return
                                }
                                toggleGroup(link.to, group.groupTitle)
                              }}
                              className={sidebarGroupClass(
                                group.groupTitle,
                                groupIsActive,
                                group.screens.some((s) => riskAttentionScreens.has(s.id)),
                              )}
                            >
                              <Folder className="w-3.5 h-3.5 flex-shrink-0 opacity-70" />
                              <span className="flex-1 truncate">{group.groupTitle}</span>
                            </button>
                          </div>

                          {groupExpanded && (
                            <nav className="flex flex-col gap-0.5 ml-4">
                              {group.screens.map((s) => (
                                <NavLink
                                  key={s.id}
                                  to={buildScreenPath(link.to, s.id, location.search)}
                                  onClick={closeSidebar}
                                  title={
                                    riskAttentionScreens.has(s.id)
                                      ? riskAttentionTooltip(s.id)
                                      : undefined
                                  }
                                  className={sidebarScreenClass(
                                    s.id,
                                    isScreenNavActive(rolePrefix, s.id),
                                    riskAttentionScreens.has(s.id),
                                  )}
                                >
                                  {s.title}
                                </NavLink>
                              ))}
                            </nav>
                          )}
                        </div>
                      )
                    })}
                  </div>
                )}

                {/* ── Flat screens ── */}
                {isExpanded && hasScreens && link.screens && (
                  <nav className="flex flex-col gap-0.5 mt-0.5 ml-6 text-xs">
                    {link.screens.map((s) => (
                      <NavLink
                        key={s.id}
                        to={buildScreenPath(link.to, s.id, location.search)}
                        onClick={closeSidebar}
                        title={riskAttentionScreens.has(s.id) ? riskAttentionTooltip(s.id) : undefined}
                        className={sidebarScreenClass(
                          s.id,
                          isScreenNavActive(rolePrefix, s.id),
                          riskAttentionScreens.has(s.id),
                        )}
                      >
                        {s.title}
                      </NavLink>
                    ))}
                  </nav>
                )}
              </div>
            )
          })}
        </nav>

        {/* Mobile: account & notifications — least important, pinned to bottom */}
        <div className="md:hidden mt-auto shrink-0 border-t border-white/10 px-3 py-3 flex flex-col gap-2">
          <BranchSelector placement="sidebar" />
          <UserMenu placement="sidebar" />
          <NotificationBell placement="sidebar" />
        </div>
      </aside>

      {/* ── Main content ── */}
      <main className="p-0 h-screen flex flex-row flex-1 min-w-0 overflow-hidden md:ml-0">
        {/* Desktop collapsed rail — expand control stays outside patient search */}
        {sidebarCollapsed && (
          <div className="hidden md:flex w-8 shrink-0 flex-col items-center self-stretch bg-primary border-r border-white/10 z-20">
            <div className="flex h-[var(--app-topbar-height,60px)] w-full shrink-0 items-center justify-center box-border border-b border-white/10">
              <button
                type="button"
                onClick={expandSidebar}
                className="inline-flex h-7 w-7 items-center justify-center rounded-md text-white/90 hover:bg-white/15 hover:text-white transition-colors"
                aria-label="Expand sidebar"
                title="Expand sidebar"
              >
                <PanelLeftOpen className="h-3.5 w-3.5" strokeWidth={2} />
              </button>
            </div>
          </div>
        )}
        <div className="flex flex-col flex-1 min-w-0 h-full overflow-hidden">
          <div
            id="patient-alerts-portal"
            className="fixed top-[var(--app-topbar-height,60px)] left-0 right-0 z-30 md:left-[var(--app-sidebar-width,240px)]"
            aria-hidden
          />
          <div
            className={`flex-1 min-w-0 dense-listing ${
              isLabRoute
                ? 'overflow-hidden flex flex-col'
                : `overflow-y-auto ${isNurseRoute ? 'overscroll-y-contain bg-slate-50' : ''}`
            }`}
          >
            {showBlankWorkspace ? <PortalBlankWorkspace /> : children}
          </div>
          <footer className="h-9 flex items-center justify-end px-4 text-[11px] text-white bg-gradient-to-r from-primary/70 via-primary to-primary/60">
            © {new Date().getFullYear()} Powered by <span className="font-semibold ml-1">Beveren Software Inc.</span>
          </footer>
        </div>
      </main>
    </div>
    </AppShellContext.Provider>
  )
}
