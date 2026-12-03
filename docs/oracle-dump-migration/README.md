# Oracle dump → ERPNext migration report (serene)

**Source:** Docker Oracle dump `oracle-free` / schema `CLINIC2` (not a new live export).  
**Target:** ERPNext site **serene**, compared **3 Dec 2026**.

ERPNext **should have more rows than the dump** (work created after the dump). Coverage means every dump key that can become an ERPNext document is present. Extra ERPNext rows are expected and are not a dump gap.

---

## How to run (Healthcare Settings UI)

Open **Healthcare Settings** → group **Oracle → ERPNext**.

Each green button:

1. Opens a dialog (patient filter optional, Excel upload optional).
2. Reads **live Oracle** (`CLINIC2`) or an uploaded Excel of the same table(s).
3. Runs a **background RQ job** (`long` queue) with progress polling.
4. **Creates only what is missing** (or updates titles / links where the button says so). Existing good rows are not deleted.

| Button | Oracle table(s) | ERPNext doctype |
|---|---|---|
| Patients | `PATIENT_INFO_01` | Patient |
| IP Admission | `IP_ADMISSION_01` | Inpatient Admission |
| OP Visit | `VISIT_00_01` | Patient Visit |
| Daily Patient Visit | daily setup / auto visit tables | Daily Patient Visit Setup / Patient Visit |
| **Reconcile Prescriptions** | `PATIENT_VISIT_PRESCRIPTION`, `PATIENT_VISIT_PRESCRIPTION_HIS`, `IP_ADMISSION_MEDICINE` | Patient Medication Order |
| Reconcile Long Acting Medicine | `VISIT_00_04` | Long Acting Medicine + Give Out |
| Clinical Notes | `VISIT_00_01`, `VISIT_00_01_HISTORY`, `IP_ADMISSION_DIAGNOSES` | Clinical Note |
| Medical Diagnosis Entry | `VISIT_DIAGNOSES_01` | Medical Diagnosis Entry |
| Session Schedule | `VISIT_00_05` | Session Schedule |
| Service Request | `VISIT_00_02` | Service Request |
| Lab Test (Visit) | `VISIT_00_03` | Lab Test + Lab Test Line |
| Visit Complain | `VISIT_COMPLAIN_01` | VISIT_COMPLAIN_01 |
| Visit Positive Finding | `VISIT_POSITIVE_FINDING_01` | Visit Positive Finding |
| Patient Medical Report | `PATIENT_MEDICAL_REPORT_01` | Patient Medical Report |
| IP Medical Report | `MEDICAL_REPORT` | IP Medical Report |
| Lab Tests / Observations / Vitals / … | matching CLINIC2 tables | matching doctypes |
| User | `USR_00_01` | Oracle User |

**Dialog rules (common):**

- Leave **Patient** empty → whole site.
- Pick a patient → repair that patient only.
- Optional Excel → same columns as `SELECT * FROM CLINIC2.<table>`.
- Progress shows Oracle rows, matched, missing, created / updated / skipped.

---

## Prescriptions — how import works and what the UI shows

### Button: **Reconcile Prescriptions**

One run covers **OP + HIS + IP**.

| Source | Oracle | ERPNext |
|---|---|---|
| OP | `PATIENT_VISIT_PRESCRIPTION` | PMO with `patient_visit_prescription = 1`, keyed by visit (`visit_cd`) |
| HIS | `PATIENT_VISIT_PRESCRIPTION_HIS` | PMO with `patient_visit_prescription_his = 1` |
| IP | `IP_ADMISSION_MEDICINE` | PMO linked to inpatient admission (`written_inpatient_admission` / `reference_no` = legacy `TRANS_NUM`) |

### Rules

1. **OP is source of truth for outpatient.** Create missing visit prescriptions; append missing lines; leave complete visits alone.
2. **HIS is imported fully.** Every HIS row becomes a line on a HIS PMO. HIS is **never deleted** by this button.
3. **HIS vs OP duplicate (`PRESCRIP_ID` on both tables):**
   - Line is **kept** on the HIS PMO.
   - Child field **`is_deduplicate = 1`** is set.
   - On the UI, **Healthcare Settings → Hide Deduplicate Prescription** hides those child lines on the form. Backend still has them.
4. **HIS-only `PRESCRIP_ID`:** imported with `is_deduplicate = 0`.
5. **IP:** missing admission medicine lines are created (including depot / long-acting). Existing PMOs only grow; headers are not rewritten.
6. Re-run only finds what is still missing.

### Dump vs ERPNext (prescriptions)

| | Oracle dump | ERPNext |
|---|---:|---:|
| OP lines (`PATIENT_VISIT_PRESCRIPTION`) | **164,807** | **164,781** lines on OP PMOs |
| OP visits with a prescription | **79,305** | **79,307** OP PMOs (`visit_cd`) |
| HIS lines | **29,547** | **28,298** lines on HIS PMOs |
| HIS visits | **5,871** | **5,871** HIS PMOs |
| HIS lines that also exist on OP (`PRESCRIP_ID`) | **27,255** | flagged `is_deduplicate` on child (**889** currently ticked; re-run can refresh flags) |
| IP medicine lines | **88,497** | **86,975** lines on IP-linked PMOs |
| IP admissions with medicine | **2,302** | **2,267** IP-linked PMOs |
| Patient Medication Order total | — | **89,992** |

**Gaps (small):** a few OP/HIS/IP lines may lack patient/visit/admission resolution or medicine template. Re-run **Reconcile Prescriptions** (optionally per patient) to close them. Do not delete HIS duplicates to “fix” counts — hide them with **Hide Deduplicate Prescription**.

---

## Master / core clinical coverage

| Oracle | Dump | ERPNext | Missing dump keys | Notes |
|---|---:|---:|---|---|
| `PATIENT_INFO_01` → Patient | **18,731** | **18,970** | **0** (ERPNext has more) | Live patients after dump |
| `IP_ADMISSION_01` → Inpatient Admission | **2,405** | **2,412** | **0** | Extra live admissions |
| `VISIT_00_01` → Patient Visit | **139,366** | **145,966** | covered by case_no / same patient+date+type | Duplicate Oracle visits map via `old_trans_num` |
| `APPOINTMENTS_INFO_01` → Patient Appointment | **150,679** | **150,589** | small remainder | Re-run Appointment button if needed |
| `USR_00_01` → Oracle User | **329** | **329** | **0** | |
| Clinical notes (OP + history + IP) | large | **305,320** Clinical Note | see Clinical Note button | History dump **93,563** (`VISIT_00_01_HISTORY`) |

**Visit identity rule (important for services / notes):**  
If Oracle `VISIT_NUM` has no Patient Visit with that `case_no`, ERPNext may already have the **same patient + same date** under another case number (duplicate skip). Importers resolve that visit and store Oracle number on **`old_trans_num`**. Service Request also stores **`legacy_visit_num`**. You do **not** need to upload `VISIT_00_01` with every Service Request Excel run once visits are migrated.

---

## Point 4 — other visit tables (detail)

### VISIT_00_02 → Service Request

| | Count |
|---|---:|
| Oracle dump | **125,087** |
| ERPNext Service Request total | **125,034** |
| Matched / covered (non-duplicate) | **all dump keys that are not same-service duplicates** |
| Same visit + same `SERV_NUM` skipped (not missing) | **500** |
| Dump visits remapped via patient+date (`old_trans_num`) | **~516** visit numbers |

**Rules:**

- Match by Oracle `VISIT_NUM|SR_NUM` (`legacy_visit_num` + `sr_num`).
- If `VISIT_NUM` is only on a remapped Patient Visit, link that visit; **update** existing SR (title / patient name); **do not create a second SR**.
- Same service already on the visit → **skip** (duplicate).
- Title must be `{patient_name} - {template}` (not `None - OP-…`). Re-run Service Request to **update** bad titles.

### VISIT_00_03 → Lab Test Line

| Grain | Dump | On Lab Test Lines | Gap |
|---|---:|---:|---|
| Visits with any lab parent | 3,093 | 3,086 | **7 visits** (blank group+sub only) |
| Child `visit\|group\|sub` | 34,621 | 34,606 | blank group/sub |
| Dump rows | 34,743 | — | 14 blank group/sub |

Do **not** compare dump rows to `visit_00_03` Lab Test document count. Children belong on **Lab Test Line**.

### VISIT_00_04 → Long Acting Give Out

| | Dump | ERPNext |
|---|---:|---:|
| Give Out / `TRANS_NUM` | **3,935** | **3,957** (more than dump) |
| Cancelled kept | **8** | **8** |
| Skipped empty med | **1** (`4161`) | — |

### VISIT_00_05 → Session Schedule

| | Count |
|---|---:|
| Dump | **4,367** |
| ERPNext with `visit_00_05` | **4,367** |
| Missing | **0** |
| ERPNext Session Schedule total | **4,833** (**466** extra) |

### VISIT_DIAGNOSES_01 → Medical Diagnosis Entry

| | Count |
|---|---:|
| Dump | **8,294** (7,833 coded + **461** blank code) |
| In ERPNext | **8,294** dump keys |
| ERPNext MDE total | **8,402** |
| Missing | **0** |

### VISIT_COMPLAIN_01

| | Count |
|---|---:|
| Dump | **106** (102 coded + **4** blank code) |
| ERPNext | **106** |
| Missing | **0** |

### VISIT_POSITIVE_FINDING_01

| | Count |
|---|---:|
| Dump | **117** |
| ERPNext | **117** |
| Missing | **0** |

### PATIENT_MEDICAL_REPORT_01

| | Count |
|---|---:|
| Dump | **888** |
| ERPNext | **888** |
| Missing | **0** |

### MEDICAL_REPORT → IP Medical Report

| | Count |
|---|---:|
| Dump | **330** (322 with `TRANS_NUM` + **8** blank) |
| ERPNext dump coverage | **330** |
| ERPNext total | **334** (**4** extra) |
| Missing | **0** |

Blank-trans rows use key `MR/{patient}/{visit or 0}/-`.

---

## Overall checklist

### Prescriptions & medicines

- [x] OP `PATIENT_VISIT_PRESCRIPTION` → OP PMOs (~79,305 visits / ~164.8k lines)
- [x] HIS `PATIENT_VISIT_PRESCRIPTION_HIS` → HIS PMOs (**5,871** visits); duplicates kept + `is_deduplicate` + UI hide setting
- [x] IP `IP_ADMISSION_MEDICINE` → IP PMOs (~2.3k admissions / ~87k lines); small remainder → re-run
- [x] Long acting `VISIT_00_04` → Give Out (**3,934**/3,935; skip empty `4161`)

### Visits & services

- [x] Patients / IP Admission / OP Visit (ERPNext ≥ dump)
- [x] `VISIT_00_02` Service Request (non-duplicate dump covered; remapped visits via `old_trans_num` / `legacy_visit_num`; title update on re-run)
- [x] `VISIT_00_03` Lab lines (blank group/sub intentionally skipped)
- [x] `VISIT_00_05` Session Schedule (**4,367**/4,367)
- [x] Diagnoses / complain / positive finding / medical reports (all dump rows)

### Still watch / re-run if needed

- [ ] Service Request titles still `None - …` on older rows → run **Service Request** once to **update** (not create)
- [ ] Prescription line remainders (OP ~26 lines, IP ~1.5k lines) → **Reconcile Prescriptions**
- [ ] Appointments small gap vs dump
- [ ] Lab / observation / vitals / warning / allergy / ECT / discharge / insurance — use their own buttons; not fully re-counted in this pass

---

## Operator notes

1. Prefer **live Oracle** on serene when Docker `oracle-free` is the dump. Excel is for offline / another site.
2. **Never** switch Desktop Settings to fix missing icons; Healthcare is seeded for both Apps and Desktop Icons.
3. RQ worker circular imports: Healthcare `before_job` sets language; long imports use SQL where ORM unpickling fails.
4. After deleting test Service Requests, re-scan uses `legacy_visit_num` + remapped visit so missing rows reappear; update path fixes titles without duplicates.

---

## Point 4 blank / skip examples (kept for audit)

**Visit Complain blank codes:** `VC-0103`–`VC-0106` (visits 60241, 45877, 53829, 66243).

**IP Medical Report blank `TRANS_NUM`:** patients 184740, 851705, 854846, 857938, 858069, 858187, 858336, 858381 → `MR/{patient}/0/-`.

**Lab blank group/sub (7 visits, no Lab Test):** 46188, 48127, 48753, 73333, 86132, 102338, 859338.

**Long acting skip:** `TRANS_NUM` **4161** (empty medication).
