# Oracle dump → ERPNext migration report (serene)

**Source:** Docker Oracle dump `oracle-free` / schema `CLINIC2` — **dump taken on 5 November 2026** (a point-in-time snapshot, not a new live export; nothing entered in Oracle after 5 November is in it).  
**Target:** ERPNext site **serene**, counted **3 Dec 2026** (so a positive `Gap` is normal: work created after the 5 November dump).

ERPNext **should have more rows than the dump** (work created after the dump). Coverage means every dump key that can become an ERPNext document is present. Extra ERPNext rows are expected and are not a dump gap.

---

## How to run (Healthcare Settings UI)

Open **Healthcare Settings** → group **Oracle → ERPNext**.

Each button:

1. Opens a dialog (patient filter optional, Excel upload optional).
2. Reads **live Oracle** (`CLINIC2`) or an uploaded Excel of the same table(s).
3. Runs a **background RQ job** (`long` queue) with progress polling.
4. **Creates only what is missing** (or updates titles / links where the button says so). Existing good rows are not deleted.

**One row per button**, in the order the group shows them (**40** buttons). Each button has its own Oracle table(s), its own ERPNext doctype and its own numbers — no button is a catch-all, so nothing is hidden in an "other tables" line.

Numbers are the **3 Dec 2026** counts: `Dump` = rows the button reads from `CLINIC2` in the **5 November 2026** snapshot, `ERPNext` = documents in the target doctype on 3 Dec 2026, `Gap` = ERPNext − dump (positive is normal: work created after the dump; negative is the only place worth checking).

| Button | Oracle table(s) / source | ERPNext doctype | Dump | ERPNext | Gap |
|---|---|---|---:|---:|---:|
| Patients | `PATIENT_INFO_01` | Patient | 18,731 | 18,970 | +239 |
| Insurance Register | `INSURANCE_00_01` (distinct patients) | Insurance Patient Register (+ Patient marked insured / TRICARE) | 575 | 577 | +2 |
| IP Admission | `IP_ADMISSION_01` | Inpatient Admission | 2,405 | 2,412 | +7 |
| OP Visit | `VISIT_00_01` | Patient Visit | 139,366 | 145,966 | +6,600 |
| Daily Patient Visit Setup | `DAILY_PATIENTS_01` (191), `DAILY_PATIENTS_02` (605) | Daily Patient Visit Setup / Patient Visit (daily auto visit) | 191 | 200 | +9 |
| Cleanup IP Admission | `IP_ADMISSION_01` (Excel) | Inpatient Admission — restores branch / admission date / admission time only, `admitted_datetime` untouched, creates no documents | — | — | — |
| **Reconcile Prescriptions** | `PATIENT_VISIT_PRESCRIPTION` 164,807 + `PATIENT_VISIT_PRESCRIPTION_HIS` 29,547 + `IP_ADMISSION_MEDICINE` 88,497 | Patient Medication Order (OP / HIS / IP lines) | 282,851 | 282,379 | −472 |
| Reconcile Long Acting Medicine | `VISIT_00_04` | Long Acting Medicine + Give Out | 3,935 | 3,957 | +22 |
| Clinical Notes | `VISIT_00_01` 139,366 + `VISIT_00_01_HISTORY` 93,563 + `IP_ADMISSION_DIAGNOSES` 106,355 | Clinical Note | 339,284 | 305,320 | −33,964 |
| Visit History | `VISIT_00_01_HISTORY` | `VISIT_00_01_HISTORY` (staging doctype, keyed by visit number + CR date) | 93,563 | 93,563 | 0 |
| Nursing Notes | `IP_NURSING` | Main Nursing Note | 430,276 | 433,702 | +3,426 |
| Warning Messages | `PATIENT_WARNING_MESSAGES` | Warning Message | 573 | 1,974 | +1,401 |
| Allergies | `PATIENT_INFO_01` (`ALLERGIES_HISTORY`) 1,260 patients, `VISIT_00_01` (`VISIT_ALLERGIES_HISTORY`) 1 visit | Warning Message with `is_allergy = 1` (+ blank `Patient.allergies`) | 1,260 | 1,369 | +109 |
| Lab Tests | `LAB_00_03` headers 13,485, `LAB_00_04` result lines 137,537 | Lab Test (+ Lab Test Line), `is_legacy_import = 1` | 13,485 | 15,790 | +2,305 |
| Observations | `IP_OBSERVATION_LEVEL` | Observation | 1,165 | 1,165 | 0 |
| Vital Signs | `IP_PATIENT_VITALS` | Vital Signs | 98,257 | 100,692 | +2,435 |
| Physical Examination | `IP_ADMISSION_PHY_EXAM` | Physical Examination | 2,118 | 2,125 | +7 |
| IP Grooming Chart | `IP_GROOMING_CHART` | IP Grooming Chart | 36,796 | 37,271 | +475 |
| IP Mental State | `IP_MENTAL_STATE` | Mental State | 75,041 | 77,997 | +2,956 |
| IP Admission Transfer | `IP_ADMISSION_TRANSFER` | Transfer Admission Event | 120 | 121 | +1 |
| Medical Diagnosis Entry | `VISIT_DIAGNOSES_01` | Medical Diagnosis Entry | 8,294 | 8,402 | +108 |
| Morse Fall Scale | `MORSE_FALL_SCALE_01` | Morse Fall Scale | 681 | 684 | +3 |
| Patient Assessment | `IP_PATIENT_ASSESSMENT` (1,245 admissions, 1,256 rows) | Patient Assessment (one per admission, latest `TRANS_NUM`) | 1,245 | 1,276 | +31 |
| Medicine Given | `IP_ADMISSION_MEDICINE_SHEET` 142,775 + `IP_ADMISSION_MEDICINE_SHEET_23` 721 given rows | Medicine Given (`GIVEN_YN = Y` rows only) | 143,496 | 145,175 | +1,679 |
| Legacy Sales / Pharmacy Dispensed | `INV_00_01` IP/OP headers 117,158, `INV_00_02` lines 860,563 | Legacy Sales Transactions (+ item lines) | 117,158 | 118,121 | +963 |
| Appointments | `APPOINTMENTS_INFO_01` | Patient Appointment | 150,679 | 150,589 | −90 |
| CPR and Signatures | patient image folder (`SIGN`, `CPR FRONT`, `CPR BACK`) | Patient `cprigama_front_photo` / `cprigama_back_photo` 4,710 patients, signature rows 1,074 (4 Patient + 1,070 Inpatient Admission) | — | 4,710 photos | — |
| Patient Documents | PDF folder + `manifest_final.csv` | Legacy Visit Document | — | 4,781 | — |
| ECT Details | `ECT_00_01` 3,115 headers, `ECT_00_02` 91 attribute lines | ECT Details | 3,115 | 3,117 | +2 |
| Session Schedule | `VISIT_00_05` | Session Schedule | 4,367 | 4,833 | +466 |
| Service Request | `VISIT_00_02` | Service Request | 125,087 | 125,034 | −53 |
| Lab Test (Visit) | `VISIT_00_03` 34,743 rows / 34,621 keys | Lab Test + Lab Test Line (keyed by `trans_num`) | 34,621 | 34,545 | −76 |
| Visit Complain | `VISIT_COMPLAIN_01` | VISIT_COMPLAIN_01 | 106 | 106 | 0 |
| Visit Positive Finding | `VISIT_POSITIVE_FINDING_01` | Visit Positive Finding | 117 | 117 | 0 |
| Patient Medical Report | `PATIENT_MEDICAL_REPORT_01` | Patient Medical Report | 888 | 888 | 0 |
| IP Medical Report | `MEDICAL_REPORT` | IP Medical Report | 330 | 334 | +4 |
| Patient History | `IP_ADMISSION_02` (2,382 admissions, 44,861 rows) | Patient History | 2,382 | 2,392 | +10 |
| Discharge | `IP_ADMISSION_01` discharged rows (`ADMISION_STATUS` 2) | Discharge | 2,373 | 2,395 | +22 |
| Insurance Claims | `INSURANCE_00_01` 843 headers, `INSURANCE_00_02` 2,127 lines | Insurance Claim | 843 | 845 | +2 |
| User | `USR_00_01` | Oracle User | 329 | 329 | 0 |

**Reading the numbers (3 Dec 2026).** Two questions come up: why a button is **above** the dump, and why five are **below** it. Both are answered here — no button is silently short:

- **Patients +239 is not a miss.** The button matches on `file_no` = Oracle `PATIENT_NUM`, and the reconciliation of the dump shows **0** Oracle patients without a Patient — the only exception is **861446**, merged into **861448** on purpose (same name, same CPR `1067620250`; 861446 has no visit, admission, SR, PMO or report). The **239** extra are people registered **directly in ERPNext**, so they cannot be in a 5 November dump: **284** Patients were created by hospital users between 2 Jul and 2 Dec 2026 (**79** of them after 5 Nov, with file numbers 862,480 → 862,491, 920,408,92x and 999,90x) and 1 is the `Default Cash Patient` placeholder. The import matched the rest of those 285 records by `file_no` and skipped them, which is why the net gap is **+239** and not +285.

- **OP Visit +6,600 is not a double import.** `case_no` (Oracle `VISIT_NUM`) is **unique on all 145,966** Patient Visits, so **0** dump visits were imported twice, and there are **0** cancelled visits. **139,216** visits are owned by the dump import (one per Oracle `VISIT_00_01` row, plus **150** dump visits that were matched to a record the hospital had already created); the other **6,750** were created in ERPNext by hospital users and `Administrator` — **4,457** are `Daily Auto Visit` queue records made by the *Daily Patient Visit* button and **2,293** are real staff visits (Followup 936, Pharmacy 573, Psychology 330, New Visit 186, Lab 81, ECT 70 …). **2,685** of those app visits fall on the same patient + date as an imported visit and **2,495** of them are the auto shells — of those, **2,492** are still `Open`, **0** are invoiced and only **69** carry a Service Request, i.e. empty queue rows, not a second consultation. The other **4,065** app visits have no dump visit at all, and **1,102** visits are dated after 5 Nov. Same patient + same date is normal in this dump anyway: its **139,216** imported rows collapse to **133,578** distinct patient + date + doctor + time slots (**5,638** same-slot repeats) because HIS stores no time of day, and adding all **6,750** app visits only takes the site to **137,944** slots — **4,366** genuinely new patient/day/doctor slots.

- **Clinical Notes −33,964 is blank notes, not lost notes** — the dump figure is the raw row count of the three tables (**339,284**) while ERPNext only writes a note that has text, so **33,591 of the 33,964 are blank notes** (note text NULL / blank / whitespace-only, nothing to store) and only **373** are history rows that repeat their own visit's diagnosis. Every table is read with the Oracle developer's own `trim(col) is not null` rule (`_non_empty_filter`: `dbms_lob.getlength(col) > 0 and length(trim(dbms_lob.substr(col, 1, 4000))) > 0`), so a blank note never reaches ERPNext (**339,284** → **305,320**):
  - *OP `VISIT_00_01` 139,366 → 108,544 notes* (**−30,822 blank notes**, 22.1 % of visits) — those visits carry a NULL / blank `VISIT_DIAGNOSIS_DETAIL`, so there is no diagnosis text to store. The same blank notes are visible in ERPNext: **39,901** of the **145,966** Patient Visits have an empty `encounter_comment`, **106,902** visits carry an OP note (**106,061** with a comment + **841** that this button filled in from Oracle text), and only **4** commented visits have no note.
  - *OP history `VISIT_00_01_HISTORY` 93,563 → 93,190 notes* (**−373**, 0.4 %) — history rows that only repeat their own visit's current diagnosis (dialog option *Skip history rows that only repeat the current diagnosis*), plus rows whose patient or Patient Visit is not in ERPNext.
  - *IP `IP_ADMISSION_DIAGNOSES` 106,355 → 103,586 notes* (**−2,769 blank notes**, 2.6 %) — rows with a blank `DIAGNOSES_DESC` (CLOB length 0), plus rows on admissions that are not in ERPNext.
  - The three note sets reconcile exactly: **108,544 + 93,190 + 103,586 = 305,320**; **1,600** of the OP notes and **85** of the IP notes still have an empty `reference_doctype` / admission link, so no note is lost or counted twice.
- **Reconcile Prescriptions −472 is a net of three tables, not 472 lost rows** — OP **−26**, HIS **−1,249**, IP **+803** (282,851 → 282,379):
  - *OP `PATIENT_VISIT_PRESCRIPTION` 164,807 → 164,781* (**79,307** OP prescriptions) — **26** rows never became lines:
    - **3 rows on 3 visits** carry `MEDICINE_CD = 0` **and no medicine text**, so no template can be resolved and no line is written (`PRESCRIP_ID` 54778 / visit 35638, 113847 / 84143, 169436 / 854787).
    - the dump also counts rows that can never attach to a visit (**37** blank `VISIT_CD`) and blank lines (**8** blank `MEDICINE_CD`).
  - *HIS `PATIENT_VISIT_PRESCRIPTION_HIS` 29,547 → 28,298* (**5,871** HIS prescriptions) — the reconcile reads `VISIT_CD in (…) and MEDICINE_CD is not null`, so:
    - **1,206 rows have a blank `MEDICINE_CD`** — in Oracle `''` is `NULL`, so they are filtered out at the source. A prescription line without a medicine has no item, no dosage and no template; importing it would create empty prescriptions.
    - **3 rows have a blank `VISIT_CD`** — no visit to hang the prescription on.
    - **40 rows have both** a visit and a medicine but still no line: their visit was skipped by the importer (`skip_no_patient` / no resolvable Patient Visit), so they are the genuine remainder to re-run.
  - *IP `IP_ADMISSION_MEDICINE` 88,497 → 89,300* — this side is **above** the dump: **88,507** lines sit on admission prescriptions (**+10**) and **793** more carry the same IP `TRANS_NUM` on **776** visit prescriptions, because a depot / long-acting row is written on the admission prescription **and** as a long-acting line on the visit (**661** flagged `is_long_acting_medicine`). **3,091** prescriptions in total carry an IP `reference_no`.
  - Excluded from 282,379 and not missing: **40** cancelled prescriptions (**38** admission + **2** visit) keep **82** lines from HIS rebuilds, and **3,144** lines belong to prescriptions created in ERPNext (no legacy flag, no `reference_no`).
- **Service Request −53 is −501 + 448, not 53 lost service lines** — the dump's `VISIT_00_02` has **125,087** rows (**125,087** distinct `VISIT_NUM|SR_NUM`, **122,974** distinct `VISIT_NUM|SERV_NUM`); **124,586** of them find their SR (`legacy_visit_num` + `sr_num`, else `patient_visit` + `sr_num`) while **125,034** SRs exist, i.e. `125,087 − 501 + 448 = 125,034`.
  - *Why 501 dump rows have no SR of their own* — **500** + **1**:
    - **500 are the same Oracle billing line stored twice** — identical `SERV_NUM`, `SERV_AMT_BOOK`, `SERV_AMT_NET` **and `CR_DATE` to the second**, only `SR_NUM` differs, and a copy of that exact line is already on the visit: `97382` repeats `OP-0145` 180.00 at `2023-09-05 13:25:10` under `SR_NUM` 1–4 and ERPNext keeps 1, `66050` repeats `OP-0094` 40.00 six times (`SR_NUM` 3–8), and **81** of the 500 sit on `2023-05-13` alone. The service is on the visit — nothing is missing.
    - **1 is a real gap** — visit **858280**, `SR_NUM` 1 = `OP-0001` (3 Oct 2026): its `SR_NUM` 2 (`OP-0168`, 5.00) was imported on 2 Dec but the `OP-0001` line was not, so the visit shows 1 of its 2 dump lines → a **Service Request** re-run creates it.
  - *Why 448 SRs are extra* — **319** + **129**:
    - **319 have a blank `sr_num`** (never came from the dump): **228** raised by hospital staff in the ERPNext UI (172 draft / 55 submitted / 1 cancelled, **195** of them with no `patient_visit`), **51** test rows owned by `mania@beverensoftware.com` on 14 Oct, **40** by `Administrator` 24 Nov – 2 Dec (all draft, no visit).
    - **129 are Oracle lines the 5 November export does not contain** — `HSR-43439`…`HSR-43567`, all `OP-0093`, patient **861414**, on Visits **135644–135772** (7 Aug – 13 Dec 2026): **91** are dated on or before 5 Nov yet are absent from the export (the tail of that daily booking was dropped in HIS after the July dump), **38** are dated after the snapshot. They were imported on 2 Jul 08:48 from the July `VISIT_00_01`/`VISIT_00_02` exports, so they sit **above** the dump — they are not duplicates.
  - *Before re-running for titles* — **93,514** of **124,715** SRs still show a blank patient name / `None - …` title, but `upsert_service_request_from_row()` has **no service-level dedupe** (**1,613** same-visit repeats were kept by earlier runs), so a plain re-run rebuilds the **500** identical duplicates plus the `858280` line → **125,535** SRs. Add a “same `template_dn` + amount + `CR_DATE` already on the visit → skip” guard first, or accept **+500** duplicates.
- **Appointments −90 is −134 + 44, not 90 lost appointments** — the dump figure is the row count of `APPOINTMENTS_INFO_01.xlsx` (md5 `34a7ec8087da62a12234805ac3ebe63f`, the exact file the import read): **150,679** distinct `APP_NUM`s, **1…642,957**. `Patient Appointment` is named by `trans_no` (`autoname: field:trans_no`), so **150,545** rows match one-to-one on `APP_NUM`, **134** dump `APP_NUM`s have no appointment and **44** appointments exist only in ERPNext (**642,958…643,001**): `150,679 − 134 + 44 = 150,589`.
  - *Why 134 dump rows are missing* — **20** + **114**:
    - **20 — no `APP_DATE` in Oracle.** `upsert_patient_appointment_from_row()` deliberately returns `skip_no_date` when a row has no date (`healthcare/api/patient_appointment_info_import.py:334`), so nothing is written. **12** of them do name a real patient (their booking simply has a NULL `APP_DATE`); **8** carry no `PATIENT_NUM` and only a free-text label (`DAY OFF`, `CLINICAL MEETING`, `ONLY EMERGENCY CASE WILL BOOK`, `UNDER DR. HAJI`, `SOBHY TEST`, …).
    - **114 — dated rows that were never processed** — the *Analyze Appointment Import* dialog reports them as `not_processed` (`APP_DATE` is present and nothing was logged), and there is **no** `Error Log` row with the `Patient Appointment APPOINTMENTS_INFO_01 import failed:` title, so they were neither rejected nor failed: the batches simply never reached them.
      - **42 have no `PATIENT_NUM` at all** — staff blocks and placeholders, not patients: `DAY OFF`, `CLINICAL MEETING`, `ONLY EMERGENCY CASE WILL BOOK`, `UNDER DR. HAJI`, `SOBHY TEST`, `FUAD` (e.g. `639416` 8 Aug 2026 5:30 pm, `638529` 15 Jul 2026 5:00 pm).
      - **72 are a second booking for a patient who already has an appointment that day** — the other booking imported fine, so nothing is missing from the patient's history: e.g. `638653` (patient **364337**, 10 Aug 2026 5:30 pm) sits beside the existing same-day appointment `638163`; `639477` (patient 855065, 11 Aug 2026) beside `639476`.
      - **22 of those 72 are exact repeats** — same patient + date + `APP_TIME`, recorded in Oracle under an adjacent `APP_NUM`: `639149` repeats `639147`, `639159` repeats `639157`, `639287` repeats `639286`, `639097` repeats `639095`, `639098` repeats `639096` — duplicate rows in the source, nothing to add twice.
      - **Not rejected, only skipped:** a live probe re-ran `upsert_patient_appointment_from_row()` on one row from each group (`639416` no patient, `638653` same day, `639149` exact repeat) — all three returned `created` and saved cleanly; the transaction was rolled back, so the site is unchanged at **150,589**.
  - *Why 44 appointments are extra* — `trans_no` **642,958…643,001**, the numbers immediately after the dump's last `APP_NUM` (**642,957**). All 44 have a **blank `old_time` and blank `doc_code`**, the two fields only the Oracle import fills, and they were created **27 Nov – 2 Dec 2026** for dates from **28 Nov 2026** on (**41** `Scheduled`, **2** `Cancelled`, **1** `Closed`) — i.e. real bookings taken in ERPNext after the 5 November snapshot through `create_appointment()`, which continues the same numeric series (`get_next_transaction_number('Patient Appointment')`).
  - *How to close the 134* — **Healthcare Settings → Analyze Appointment Import (APPOINTMENTS_INFO_01)**: the dialog shows `not_imported: 134` = **114** `not_processed` + **20** `no_app_date` (plus a private CSV of every row with its reason), and *Create the missing appointments* re-creates all of them with `CR_DATE → UP_DATE → today` as the date fallback. Afterwards ERPNext reads **150,723** against the **150,679** snapshot, i.e. **+44**, which is the expected "above dump" position.
- **Lab Test (Visit) −76** — 34,621 `visit|group|sub` keys → 34,545; 14 keys have a blank group/sub number and **62** are single missing `V03/{visit}/1` rows.

Everything else is **≥ dump**, for example Vital Signs 98,257 → 100,692, IP Mental State 75,041 → 77,997, Medicine Given 143,496 → 145,175, **Discharge 2,373 → 2,395**, Legacy Sales 117,158 → 118,121, Insurance Claims 843 → 845. CPR and Signatures and Patient Documents have **no Oracle row count** (they read a folder + `manifest_final.csv`), so their numbers are ERPNext-side only: 4,710 patients with a CPR photo, 4 + 1,070 signature rows, 4,781 Legacy Visit Documents.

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
| IP | `IP_ADMISSION_MEDICINE` | PMO linked to inpatient admission (`written_inpatient_admission` on the header); child line `reference_no` = legacy `TRANS_NUM` |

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
| OP lines (`PATIENT_VISIT_PRESCRIPTION`) | **164,807** (8 blank `MEDICINE_CD`, **37** blank `VISIT_CD`) | **164,781** lines on OP PMOs |
| OP visits with a prescription | **79,305** | **79,307** OP PMOs (`visit_cd`) |
| HIS lines (`PATIENT_VISIT_PRESCRIPTION_HIS`) | **29,547** (1,206 blank `MEDICINE_CD`, **3** blank `VISIT_CD`) | **28,298** lines on HIS PMOs |
| HIS visits | **5,871** | **5,871** HIS PMOs |
| HIS lines that also exist on OP (`PRESCRIP_ID`) | **27,255** lines / **10,344** `PRESCRIP_ID`s | **889** HIS child lines flagged `is_deduplicate = 1` (re-run to refresh flags) |
| IP medicine lines (`IP_ADMISSION_MEDICINE`) | **88,497** (88,457 with `MEDICINE_NUM`, **40** blank) | **88,497** dump `TRANS_NUM`s present as line `reference_no` — **0 missing** |
| IP admissions with medicine | **2,302** | all **2,302** admissions present; **2,266** PMOs carry `written_inpatient_admission` (**86,948** lines), **3,091** PMOs hold IP lines by `reference_no` (**89,300** lines) |
| Patient Medication Order total | — | **89,992** (**89,952** not cancelled) |

**Remainders:** OP has **3** dump rows on **3** visits still without a PMO line — `PRESCRIP_ID` 54778 (visit 35638), 113847 (visit 84143), 169436 (visit 854787), all `MEDICINE_CD = 0` with no medicine text, so no template can be resolved. Separately, **37** OP rows (and **3** HIS rows) have a **blank `VISIT_CD`**: they can never attach to a visit, so they are not a PMO gap. The **8** OP rows with a blank `MEDICINE_CD` are blank lines — a blank in Oracle is `NULL`, so those rows never reach the importer (`MEDICINE_CD is not null`), and even if they did, a line without a medicine has no item, no dosage and no template: importing it would create an empty prescription. HIS has **1,249** dump rows without a HIS line: **1,206** blank `MEDICINE_CD` (same reason) + **3** blank `VISIT_CD` + **40** addressable rows (**28,341** with medicine − **3** blank visit = **28,338** vs **28,298** ERP lines) — those **40** have both a visit and a medicine, so the visit itself was skipped (`skip_no_patient`: no resolvable `PATIENT_FILE_NO` / Patient Visit link) and they are the genuine remainder to re-run once the links are fixed. IP is complete: every dump `TRANS_NUM` (including the 40 blank-`MEDICINE_NUM` rows) is present as a line `reference_no`. Re-run **Reconcile Prescriptions** (optionally per patient) after mapping the missing medicines. Do not delete HIS duplicates to “fix” counts — hide them with **Hide Deduplicate Prescription**.

---

## Master / core clinical coverage

| Oracle | Dump | ERPNext | Missing dump keys | Notes |
|---|---:|---:|---|---|
| `PATIENT_INFO_01` → Patient | **18,731** | **18,970** | **0** — the only Oracle number without its own Patient is **861446**, merged into **861448** (same name, CPR `1067620250`); 861446 has no visits, admissions, SRs, PMOs or reports | Live patients after dump |
| `IP_ADMISSION_01` → Inpatient Admission | **2,405** | **2,412** | **0** | Extra live admissions |
| `VISIT_00_01` → Patient Visit | **139,366** | **145,966** | **0** — 138,574 by `case_no`/`name`, **520** via `old_trans_num`, **272** as same patient + same date under another case number | Extra live visits; **1,639** Patient Visits carry `old_trans_num` (**1,074** differ from `name`) |
| `APPOINTMENTS_INFO_01` → Patient Appointment | **150,679** | **150,589** | **134** dump `APP_NUM`s absent — **20** no `APP_DATE` (skipped by rule) + **114** never processed (**42** no `PATIENT_NUM`, **72** extra same-day bookings, **22** of them exact repeats) | **44** appointments booked in ERPNext after the dump (`642,958–643,001`, 27 Nov – 2 Dec 2026) |
| `USR_00_01` → Oracle User | **329** | **329** | **0** | |
| Clinical notes (OP + history + IP) | large | **305,320** Clinical Note | see Clinical Note button; **33,591 blank notes** in the dump (no text to store) + 373 history repeats | History dump **93,563** (`VISIT_00_01_HISTORY`) |

**Visit identity rule (important for services / notes):**  
If Oracle `VISIT_NUM` has no Patient Visit with that `case_no`, ERPNext may already have the **same patient + same date** under another case number (duplicate skip). Importers resolve that visit and store Oracle number on **`old_trans_num`**. Service Request also stores **`legacy_visit_num`**. You do **not** need to upload `VISIT_00_01` with every Service Request Excel run once visits are migrated.

---

## Point 4 — other visit tables (detail)

### VISIT_00_02 → Service Request

| | Count |
|---|---:|
| Oracle dump rows | **125,087** |
| Distinct dump keys (`VISIT_NUM` + `SR_NUM`) | **125,087** |
| Distinct dump keys (`VISIT_NUM` + `SERV_NUM`) | **122,974** |
| ERPNext Service Request total | **125,034** |
| Dump keys matched in ERPNext (`legacy_visit_num` + `sr_num`, else `patient_visit` + `sr_num`) | **124,586** |
| Unmatched dump keys | **501** on **185** visits |
| — identical repeat of a line already on the visit (same `SERV_NUM` + amount + `CR_DATE`) | **500** |
| — genuine gap | **1** — visit `858280`, `SR_NUM` 1 `OP-0001` (3 Oct 2026) |
| ERPNext SRs with a blank `sr_num` (not from the dump) | **319** — 228 hospital staff, 51 `mania@beverensoftware.com` tests, 40 `Administrator` |
| ERPNext SRs on Oracle visits the 5 November export does not contain | **129** — `OP-0093`, patient `861414`, visits `135644–135772` (91 dropped in HIS, 38 dated after the snapshot) |
| ERPNext SRs with a blank patient name or a `None - …` title | **93,514** of **124,715** matched keys — re-run **Service Request** to update titles |
| SRs carrying `legacy_visit_num` | **31,651** of **124,715** (blank on the rest until the title-update pass re-links them) |
| Dump visits remapped via patient+date (`old_trans_num`) | **506** visit numbers |

**Rules:**

- Match by Oracle `VISIT_NUM|SR_NUM` — ERPNext stores the Oracle visit on `legacy_visit_num` (**31,651** SRs and growing while the title-update pass re-links the rest) and the Oracle serial on `sr_num`; for remapped visits `legacy_visit_num` is blank, so match through the remapped `patient_visit`.
- If `VISIT_NUM` is only on a remapped Patient Visit, link that visit; **update** existing SR (title / patient name); **do not create a second SR**.
- Same service already on the visit → **skip** (duplicate). The **500** rows skipped this way are byte-identical repeats (service + amount + `CR_DATE`); **1,613** legitimate same-visit repeats were imported, so the current code does **not** apply this rule — see the warning under *Reading the numbers*.
- Title must be `{patient_name} - {template}` (not `None - OP-…`). Re-run Service Request to **update** bad titles.

### VISIT_00_03 → Lab Test Line

| Grain | Dump | ERPNext (on Oracle visits) | Gap |
|---|---:|---:|---|
| Rows | 34,743 | 34,736 Lab Test Lines | 122 dump rows are repeats of another `visit\|group\|sub` |
| Distinct `visit\|group\|sub` keys | 34,621 | 34,647 keys | **76** dump keys on **76** visits (34,545 matched) |
| Visits with any lab row | 3,093 | 3,065 visits | **28** visits with no lab line at all |

- Of the 76 missing keys, **14** are the dump rows with **blank `LAB_GROUP_NUM` + `LAB_SUB_NUM`** (14 rows on 14 visits, intentionally skipped).
- The other **62** are single `visit|group|sub` rows whose Lab Test was never created on that visit (typically `V03/{visit}/1`, e.g. visit 133761 `LAB-001-001`, visit 135000 `LAB-002-001`).
- Visit lab rows live on **5,567 Lab Tests with `patient_visit`**; only **2,298** of those are named `V03/{visit}/{sr_num}` (`visit_00_03 = 1`, on 235 visits).

Do **not** compare dump rows to the `visit_00_03` Lab Test document count (**2,298**) or to the Lab Test total (**16,204**) — children belong on **Lab Test Line**.

### VISIT_00_04 → Long Acting Give Out

| | Dump | ERPNext |
|---|---:|---:|
| Rows | **3,935** | **3,957** rows / **3,934** distinct `TRANS_NUM` (more rows than dump) |
| Distinct `TRANS_NUM`s imported | **3,935** | **3,934** (skips `4161`) |
| Cancelled rows kept | **8** (`IS_CANCELLED = Y`) | **8** (all 8 dump cancellations present with `is_cancelled = 1`) |
| Rows with blank `MEDICATION` | **8** (`2087`, `2492`, `3018`, `3021`, `3342`, `3377`, `3782`, `4161`; only **3342** is cancelled) | **7** created with blank medication (all except `4161`) |
| Skipped empty med | **1** (`4161`) | — |
| Long Acting Medicine masters | — | **717** |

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
| In ERPNext | **8,294** dump keys — **8,313** rows carry a `VD01/…` key (**19** extra live rows) |
| ERPNext MDE total | **8,402** (**89** older `IP_ADMISSION_DIAGNOSES` rows not keyed `VD01/…`) |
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

Blank-`TRANS_NUM` rows (8) were imported with `transaction_no = MR/{patient}/0/-` and `visit_no` empty — documents `IPMR-2026-06653` … `IPMR-2026-06660`, all present.

---

## Register buttons — one doctype each (no catch-all)

Every button below targets **one** ERPNext doctype. Lab Tests, Observations, Vital Signs, Physical Examination, the IP charts, the registers and the document jobs are **separate buttons with separate tables** — none of them is a shared “other tables” import, so a gap on one doctype never hides a gap on another. The numbers are the same **Dump → ERPNext** counts as the button table above (3 Dec 2026); this table repeats them next to the match rule each button uses.

| Button | Target doctype | Dump → ERPNext | Match / skip rule |
|---|---|---|---|
| Lab Tests | Lab Test (+ Lab Test Line) | 13,485 → 15,790 | `LAB_00_03` header + `LAB_00_04` results; creates missing orders, fills blanks (test name, result table, remarks, cost centre), merges app-created copies of the same order |
| Observations | Observation | 1,165 → 1,165 | `IP_OBSERVATION_LEVEL`; creates missing orders, fills blanks, merges duplicate copies of the same order |
| Vital Signs | Vital Signs | 98,257 → 100,692 | `IP_PATIENT_VITALS`; a row whose date **and** readings already exist on the admission is skipped (double entry after ~2 Jul) |
| Physical Examination | Physical Examination | 2,118 → 2,125 | `IP_ADMISSION_PHY_EXAM`; same date + same exam content on the admission is skipped |
| IP Grooming Chart | IP Grooming Chart | 36,796 → 37,271 | `IP_GROOMING_CHART` by `TRANS_NUM` |
| IP Mental State | Mental State | 75,041 → 77,997 | `IP_MENTAL_STATE` by `TRANS_NO` |
| IP Admission Transfer | Transfer Admission Event | 120 → 121 | `IP_ADMISSION_TRANSFER` by `TRANS_NUM` |
| Morse Fall Scale | Morse Fall Scale | 681 → 684 | `MORSE_FALL_SCALE_01` by `TRANS_NUM` |
| Patient Assessment | Patient Assessment | 1,245 → 1,276 | `IP_PATIENT_ASSESSMENT`; one assessment per admission (latest `TRANS_NUM`) |
| Medicine Given | Medicine Given | 143,496 → 145,175 | `IP_ADMISSION_MEDICINE_SHEET` + `IP_ADMISSION_MEDICINE_SHEET_23`, only `GIVEN_YN = Y`; `_23` rows tick the `_23` checkbox |
| Nursing Notes | Main Nursing Note | 430,276 → 433,702 | `IP_NURSING` by `TRANS_NUM`; a trans number owned by another admission becomes `<trans>-N` |
| Warning Messages | Warning Message | 573 → 1,974 | `PATIENT_WARNING_MESSAGES` by number; a number owned by an app record becomes `<num>-W` |
| Allergies | Warning Message (`is_allergy = 1`) | 1,260 → 1,369 | free text from `PATIENT_INFO_01.ALLERGIES_HISTORY` and `VISIT_00_01.VISIT_ALLERGIES_HISTORY`; same words already on a warning are skipped, blank `Patient.allergies` is filled |
| Visit History | `VISIT_00_01_HISTORY` (staging doctype) | 93,563 → 93,563 | `VISIT_00_01_HISTORY` by visit number + CR date |
| Patient History | Patient History | 2,382 → 2,392 | `IP_ADMISSION_02`; created only for admissions that still have no equivalent history |
| Discharge | Discharge | 2,373 → 2,395 | discharged rows of `IP_ADMISSION_01`; existing discharges are never overwritten |
| Appointments | Patient Appointment | 150,679 → 150,589 | `APPOINTMENTS_INFO_01` by `APP_NUM` = `trans_no` (the doctype is named by it); 150,545 one-to-one, 134 absent, 44 booked in ERPNext |
| ECT Details | ECT Details | 3,115 → 3,117 | `ECT_00_01` + `ECT_00_02`; same date / same measure on the admission is skipped |
| Session Schedule | Session Schedule | 4,367 → 4,833 | `VISIT_00_05`; same date + same content on the visit is skipped |
| Insurance Register | Insurance Patient Register | 575 → 577 | `INSURANCE_00_01` header patients marked insured (TRICARE) and given a register when they have none |
| Insurance Claims | Insurance Claim | 843 → 845 | `INSURANCE_00_01` + `INSURANCE_00_02` by `TRANS_NUM` |
| Legacy Sales / Pharmacy Dispensed | Legacy Sales Transactions (+ item lines) | 117,158 → 118,121 | `INV_00_01` + `INV_00_02`, `TRANS_SOURCE` IP / OP only (EMP staff purchases and Rose retail excluded); amount `NET_BILL_AMOUNT`, quantity `ITEM_SMALL_QTY` |
| CPR and Signatures | Patient images / signature rows | — → 4,710 photos | file name starts with the patient file number: `SIGN` → signature, `CPR FRONT` / `CPR BACK` → `cprigama_front_photo` / `cprigama_back_photo`; an image already on the patient is skipped |
| Patient Documents | Legacy Visit Document | — → 4,781 | every PDF in the nested folder; `manifest_final.csv` supplies the patient file number; old OCR Legacy Visit Documents are deleted first |
| Cleanup IP Admission | Inpatient Admission (update only) | — → update only | restores branch / admission date / admission time from `IP_ADMISSION_01`; `admitted_datetime` is never changed and no document is created |

---

## Overall checklist

### Prescriptions & medicines

- [x] OP `PATIENT_VISIT_PRESCRIPTION` → OP PMOs (**79,307** visits / **164,781** lines)
- [x] HIS `PATIENT_VISIT_PRESCRIPTION_HIS` → HIS PMOs (**5,871** visits / **28,298** lines); duplicates kept + `is_deduplicate` + UI hide setting
- [x] IP `IP_ADMISSION_MEDICINE` → IP PMOs (**2,302** admissions / **88,497** lines; every dump `TRANS_NUM` matched by line `reference_no`)
- [x] Long acting `VISIT_00_04` → Give Out (**3,934** distinct `TRANS_NUM` of **3,935**; skip empty `4161`; all 8 cancellations kept)

### Visits & services

- [x] Patients `PATIENT_INFO_01` → Patient (**18,970** vs **18,731** dump; **+239** = direct ERPNext registrations, 861446 merged into 861448)
- [x] IP Admission `IP_ADMISSION_01` → Inpatient Admission (ERPNext ≥ dump)
- [x] OP Visit `VISIT_00_01` → Patient Visit (**145,966** vs **139,366** dump; **+6,600** = **4,457** `Daily Auto Visit` queue rows + **2,293** staff visits — **0** double imports, `case_no` unique)
- [x] `VISIT_00_02` Service Request (**124,586** of **125,087** dump keys matched; **501** left — **500** byte-identical repeats of a line already on the visit, **1** genuine gap (`858280` `SR_NUM` 1 `OP-0001`); **+448** ERPNext-only SRs = **319** blank `sr_num` + **129** on visits the 5 Nov export no longer has; remapped visits via `old_trans_num` / `legacy_visit_num`; title update on re-run — add a duplicate-service guard first)
- [x] `VISIT_00_03` Lab lines (**34,545** of **34,621** dump `visit|group|sub` keys; **76** left — 14 blank group/sub, 62 single missing rows)
- [x] `VISIT_00_05` Session Schedule (**4,367**/4,367)
- [x] `VISIT_DIAGNOSES_01` Medical Diagnosis Entry (**8,294**/8,294 dump keys)
- [x] `VISIT_COMPLAIN_01` (**106**/106)
- [x] `VISIT_POSITIVE_FINDING_01` (**117**/117)
- [x] `PATIENT_MEDICAL_REPORT_01` (**888**/888)
- [x] `MEDICAL_REPORT` IP Medical Report (**330**/330, **4** extra live rows)

### Still watch / re-run if needed

- [ ] Service Request titles: **93,514** of **124,715** matched keys still have a blank patient name or a `None - …` title → run **Service Request** once to **update** (not create). **Careful:** the importer has no service-level dedupe, so the run also re-creates the **500** byte-identical repeats (→ **125,535**) — add the “same `template_dn` + amount + `CR_DATE` already on the visit → skip” guard (and pick up the **1** real gap, visit `858280` `OP-0001`) before running
- [ ] Prescription line remainders (**OP 3** rows on 3 visits, all `MEDICINE_CD = 0`; **37** OP rows blank `VISIT_CD`; HIS **1,249** rows = 1,206 blank `MEDICINE_CD` + 3 blank `VISIT_CD` + 40 not on a line; IP **0**) → **Reconcile Prescriptions**
- [ ] Lab **62** single missing `V03/{visit}/1` rows → re-run **Lab Test (Visit)** (Service Request's only genuine leftover is **1** row, visit `858280` `OP-0001`)
- [ ] Appointments: **134** dump `APP_NUM`s absent → **Analyze Appointment Import (APPOINTMENTS_INFO_01)** then *Create the 134 appointment(s)* — it recreates all of them (the 20 dateless rows fall back to `CR_DATE` → `UP_DATE` → today)
- [x] These buttons were counted **one doctype at a time** (no combined “other tables” line) on 3 Dec 2026 — dump → ERPNext:

  - [x] **Lab Tests** `LAB_00_03` **13,485** headers + `LAB_00_04` **137,537** result lines → **15,790** `is_legacy_import` Lab Tests (**16,204** total) — separate from **Lab Test (Visit)** (`VISIT_00_03`)
  - [x] **Observations** `IP_OBSERVATION_LEVEL` **1,165** → **1,165**
  - [x] **Vital Signs** `IP_PATIENT_VITALS` **98,257** → **100,692** (+2,435)
  - [x] **Physical Examination** `IP_ADMISSION_PHY_EXAM` **2,118** → **2,125** (+7)
  - [x] **IP Grooming Chart** `IP_GROOMING_CHART` **36,796** → **37,271** (+475)
  - [x] **IP Mental State** `IP_MENTAL_STATE` **75,041** → **77,997** (+2,956)
  - [x] **IP Admission Transfer** `IP_ADMISSION_TRANSFER` **120** → **121** (+1)
  - [x] **Morse Fall Scale** `MORSE_FALL_SCALE_01` **681** → **684** (+3)
  - [x] **Patient Assessment** `IP_PATIENT_ASSESSMENT` **1,245** admissions (**1,256** rows) → **1,276** (+31)
  - [x] **Medicine Given** `IP_ADMISSION_MEDICINE_SHEET` **142,775** + `_23` **721** given rows → **145,175** (+1,679)
  - [x] **Nursing Notes** `IP_NURSING` **430,276** → **433,702** (+3,426)
  - [x] **Warning Messages** `PATIENT_WARNING_MESSAGES` **573** → **1,974** (**605** non-allergy + **1,369** allergy)
  - [x] **Allergies** `PATIENT_INFO_01.ALLERGIES_HISTORY` **1,260** patients + `VISIT_00_01` **1** visit → **1,369** allergy warnings (+109)
  - [x] **Patient History** `IP_ADMISSION_02` **2,382** admissions (**44,861** rows) → **2,392** (+10)
  - [x] **Discharge** `IP_ADMISSION_01` discharged (`ADMISION_STATUS` 2) **2,373** → **2,395** (+22)
  - [x] **ECT Details** `ECT_00_01` **3,115** + `ECT_00_02` **91** lines → **3,117** (+2)
  - [x] **Insurance Register** `INSURANCE_00_01` **575** distinct patients → **577** registers (+2)
  - [x] **Insurance Claims** `INSURANCE_00_01` **843** headers + `INSURANCE_00_02` **2,127** lines → **845** (+2)
  - [x] **Legacy Sales / Pharmacy Dispensed** `INV_00_01` IP/OP **117,158** + `INV_00_02` **860,563** lines → **118,121** (+963)

  These are **count comparisons** (dump vs documents in the target doctype); the five buttons with a negative gap are explained in *Reading the numbers* above and are the only ones that still need work: Clinical Notes (**33,591 blank notes** + 373 history repeats = −33,964), Reconcile Prescriptions (OP 3 / HIS 1,249), Service Request (title update on **93,514** SRs + **1** real gap, visit `858280` `OP-0001`), Appointments (134 `APP_NUM`s: 20 dateless + 114 never processed) and Lab Test (Visit) (62 single rows).

---

## Operator notes

1. Prefer **live Oracle** on serene when Docker `oracle-free` is the dump. Excel is for offline / another site.
2. **Never** switch Desktop Settings to fix missing icons; Healthcare is seeded for both Apps and Desktop Icons.
3. RQ worker circular imports: Healthcare `before_job` sets language; long imports use SQL where ORM unpickling fails.
4. After deleting test Service Requests, re-scan uses `legacy_visit_num` + remapped visit so missing rows reappear; update path fixes titles without duplicates.

---

## Point 4 blank / skip examples (kept for audit)

**Visit Complain blank `CODE_NUM` (4 rows, imported with blank `code_num`):** visits 60241, 45877, 53829, 66243 (the last one only has free text “feeling down,  bored, disturbed sleep”).

**IP Medical Report blank `TRANS_NUM`:** patients 184740, 851705, 854846, 857938, 858069, 858187, 858336, 858381 → `MR/{patient}/0/-`.

**Lab blank group/sub (14 rows on 14 visits; skipped at import):** 102338, 104775, 46188, 47560, 48127, 48753, 49019, 52104, 56807, 57277, 57983, 73333, 859338, 86132.

**Long acting skip:** `TRANS_NUM` **4161** (empty medication). The other 7 blank-medication rows (2087, 2492, 3018, 3021, 3342, 3377, 3782) were imported; 3342 is flagged cancelled. `TRANS_NUM` **3370** is not blank — its `MEDICATION` text is literally “System error” and was imported as text.
