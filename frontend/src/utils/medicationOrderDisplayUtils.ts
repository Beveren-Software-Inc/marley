/** Display helpers for Patient Medication Order lines (including legacy Oracle imports). */

export type MedicationOrderLike = {
  drug?: string | null
  drug_name?: string | null
  medication?: string | null
  old_medicine_code?: string | null
  old_medicine_name?: string | null
  medicine_no?: string | null
  trans_num?: string | null
  reference_no?: string | null
  dosage?: string | number | null
  uom?: string | null
  strength?: string | null
  instructions?: string | null
  dose_notes?: string | null
  dc?: string | null
  patient_frequency?: string | null
  written_frequency?: string | null
  date?: string | null
  start_date?: string | null
  no_of_days?: string | number | null
  duration?: string | number | null
  time?: string | number | null
  /** Oracle CREATE_DATE — when the line was written on the visit / admission */
  trans_date?: string | null
  /** Oracle CR_DATE (often same as CREATE_DATE) */
  cr_date?: string | null
  end_date?: string | null
  stopped_date?: string | null
  /** Recovered discontinue day (status log / modified) when end_date & stopped_date blank */
  discontinued_on?: string | null
  modified?: string | null
  reason_stopped?: string | null
  stopped?: boolean | 0 | 1 | null
  medication_status?: string | null
  effective_status?: string | null
  status?: string | null
  route_of_administration?: string | null
  old_route?: string | null
  username?: string | null
  frequency?: string | null
  /** Doctor who prescribed / added this line */
  healthcare_practitioner?: string | null
  healthcare_practitioner_name?: string | null
  /** Oracle CR_ID (USR_00_01.USR_NUM) on legacy lines */
  cr_id?: string | number | null
  cr_id_name?: string | null
}

export type PrescriptionPractitionerLike = {
  /** Resolved name of Patient Medication Order.healthcare_practitioner / practitioner */
  healthcare_practitioner_name?: string | null
  /** Healthcare Practitioner link on Patient Medication Order (alternate field) */
  healthcare_practitioner?: string | null
  /** Main prescribing doctor Link on Patient Medication Order */
  practitioner?: string | null
  user_name?: string | null
}

function text(value: unknown): string {
  if (value == null || value === '') return ''
  if (typeof value === 'number' && Number.isFinite(value) && Number.isInteger(value)) {
    return String(value)
  }
  return String(value).trim()
}

export function isLegacyMedicationOrderRow(order: MedicationOrderLike): boolean {
  return (
    !text(order.drug) &&
    Boolean(
      text(order.old_medicine_code) ||
        text(order.old_medicine_name) ||
        text(order.medication) ||
        text(order.medicine_no) ||
        text(order.trans_num) ||
        text(order.reference_no) ||
        text(order.written_frequency)
    )
  )
}

export function displayMedicationDrugName(order: MedicationOrderLike): string {
  return text(order.drug_name) || text(order.medication) || text(order.old_medicine_name) || '-'
}

function normalizeLegacyMedicineCode(value: string): string {
  if (!value) return ''
  const trimmed = value.trim()
  if (!trimmed) return ''
  if (/^\d+$/.test(trimmed)) {
    if (/^0+$/.test(trimmed)) return ''
    return trimmed.replace(/^0+/, '') || '0'
  }
  return trimmed
}

/** Best legacy item code for display: linked ITEM_00_01 name, without Oracle zero padding. */
function resolveLegacyMedicineDisplayCode(order: MedicationOrderLike): string {
  const linked = normalizeLegacyMedicineCode(text(order.old_medicine_code))
  if (linked) return linked
  return normalizeLegacyMedicineCode(text(order.medicine_no))
}

export function displayMedicationDrugCode(order: MedicationOrderLike): string {
  if (isLegacyMedicationOrderRow(order)) {
    return resolveLegacyMedicineDisplayCode(order) || '-'
  }
  const code = text(order.drug) || text(order.old_medicine_code) || text(order.medicine_no)
  return code || '-'
}

export function displayMedicationDosage(order: MedicationOrderLike): string {
  const instructions = text(order.instructions) || text(order.dose_notes)
  if (isLegacyMedicationOrderRow(order)) {
    return instructions || text(order.dosage) || text(order.strength) || '-'
  }
  return text(order.dosage) || instructions || text(order.strength) || '-'
}

/** Dosage with chosen UOM, e.g. ``3 mg``. Does not duplicate a unit already in the dosage text. */
export function formatDoseAndUom(dosage?: string | number | null, uom?: string | null): string {
  const dose = text(dosage)
  const unit = text(uom)
  if (!dose || dose === '-') return dose || '-'
  if (!unit) return dose
  if (dose.toLowerCase().includes(unit.toLowerCase())) return dose
  return `${dose} ${unit}`
}

export function displayMedicationDosageWithUom(order: MedicationOrderLike): string {
  return formatDoseAndUom(displayMedicationDosage(order), order.uom)
}

export function displayMedicationFrequency(order: MedicationOrderLike): string {
  const patientFrequency = text(order.patient_frequency)
  const written = text(order.written_frequency)
  // "Other" is only the guide that unlocks total dose. The chosen frequency is what appears.
  const isOther = patientFrequency.toLowerCase().replace(/[^a-z]/g, '') === 'other'
  if (isOther && written) return written
  return patientFrequency || written || text(order.frequency) || '-'
}

export function displayMedicationStartDate(
  order: MedicationOrderLike & {
    is_legacy?: boolean | 0 | 1 | null
    is_legacy_line?: boolean | 0 | 1 | null
  },
  parentStartDate?: string | null
): string {
  // Legacy Oracle lines: show when prescribed on the visit (CREATE_DATE / posting),
  // not regimen START_DATE which can be years earlier for continuing meds.
  if (
    order.is_legacy === true ||
    order.is_legacy === 1 ||
    order.is_legacy_line === true ||
    order.is_legacy_line === 1 ||
    isLegacyMedicationOrderRow(order)
  ) {
    return displayMedicationVisitPrescribedDate(order, parentStartDate)
  }
  return text(order.date) || text(order.start_date) || text(parentStartDate) || '-'
}

function dateOnly(value: unknown): string {
  const raw = text(value)
  return raw ? raw.slice(0, 10) : ''
}

/**
 * Date shown on Patient Visit prescription lines: prefer Oracle CREATE_DATE
 * (``trans_date`` / ``cr_date``), then the prescription posting date — not
 * regimen ``START_DATE`` (``date``), which can be years earlier for continuing meds.
 */
export function displayMedicationVisitPrescribedDate(
  order: MedicationOrderLike,
  parentPostingDate?: string | null
): string {
  return (
    dateOnly(order.trans_date) ||
    dateOnly(order.cr_date) ||
    dateOnly(parentPostingDate) ||
    dateOnly(order.date) ||
    dateOnly(order.start_date) ||
    '-'
  )
}

function orderLooksStopped(order: MedicationOrderLike): boolean {
  if (text(order.reason_stopped)) return true
  if (order.stopped === true || order.stopped === 1) return true
  if (text(order.medication_status) === 'Discontinued') return true
  if (text(order.stopped_date)) return true
  const effective = text(order.effective_status).toLowerCase()
  if (effective === 'stopped' || effective === 'discontinued') return true
  const status = text(order.status).toLowerCase()
  if (status === 'stopped' || status === 'discontinued') return true
  return false
}

/**
 * End date for listing: line end_date, else discontinue sources when stopped.
 * Do not parse comments/instructions — use real timestamps only:
 * stopped_date → discontinued_on (status log) → modified (approx).
 */
export function displayMedicationEndDate(
  order: MedicationOrderLike & { is_legacy?: boolean | null },
  parentEndDate?: string | null
): string {
  const lineEnd = text(order.end_date)
  if (lineEnd) return lineEnd
  if (orderLooksStopped(order)) {
    const stopped =
      text(order.stopped_date).slice(0, 10) ||
      text(order.discontinued_on).slice(0, 10) ||
      text(order.modified).slice(0, 10)
    if (stopped) return stopped
  }
  // Parent/header end date is only a fallback for legacy lines without a line end date.
  if (order.is_legacy || isLegacyMedicationOrderRow(order)) {
    return text(parentEndDate) || '-'
  }
  return '-'
}

export function displayMedicationRoute(order: MedicationOrderLike): string {
  return text(order.route_of_administration) || text(order.old_route) || '-'
}

/**
 * Practitioner column: Oracle CR_ID (Oracle User name) first, then the doctor
 * on the medication line, then the parent Rx doctor.
 */
export function displayPrescriptionPractitioner(
  prescription: PrescriptionPractitionerLike,
  order?: MedicationOrderLike | null
): string {
  const fromCrId =
    text(order?.cr_id_name) || text(order?.cr_id) || text(order?.username)
  if (fromCrId) return fromCrId

  const lineHp = text(order?.healthcare_practitioner)
  if (lineHp) {
    return text(order?.healthcare_practitioner_name) || lineHp
  }
  const lineName = text(order?.healthcare_practitioner_name)
  if (lineName) return lineName

  const parentHp =
    text(prescription.healthcare_practitioner) || text(prescription.practitioner)
  if (parentHp) {
    return text(prescription.healthcare_practitioner_name) || parentHp
  }
  return text(prescription.healthcare_practitioner_name) || text(prescription.user_name) || '-'
}

export function displayMedicationInstructions(order: MedicationOrderLike): string {
  return text(order.instructions)
}

/** Days for display: skip HIS placeholder 0 and use Oracle ``duration`` when needed. */
export function displayMedicationDays(order: MedicationOrderLike): string {
  const days = Number(order.no_of_days)
  if (Number.isFinite(days) && days > 0) return String(days)
  const duration = text(order.duration)
  if (duration && duration !== '0' && duration !== '0.0') return duration
  return ''
}

/** Administration time; Oracle/HIS midnight 0:00:00 is unset, not a real time. */
export function displayMedicationTime(order: MedicationOrderLike): string {
  const raw = text(order.time)
  if (!raw) return ''
  const normalized = raw.replace(/\s/g, '')
  if (
    normalized === '0' ||
    normalized === '0:00:00' ||
    normalized === '00:00:00' ||
    normalized === '0:00'
  ) {
    return ''
  }
  return raw
}

function isMeaninglessInstructionDc(value: string): boolean {
  const v = value.trim().toLowerCase()
  return v === '000' || v === '0'
}

/** Hover tooltip on medicine name: child-table instructions, then dc; otherwise none. */
export function displayMedicationInstructionTooltip(order: MedicationOrderLike): string {
  const instructions = text(order.instructions)
  if (instructions) return instructions

  const dc = text(order.dc)
  if (dc && !isMeaninglessInstructionDc(dc)) return dc
  return ''
}
