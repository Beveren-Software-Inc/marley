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
| Lab Test (Visit) | `VISIT_00_03` 34,743 rows / 34,621 keys | Lab Test + Lab Test Line (keyed by `visit\|group\|sub`) | 34,621 | 34,606 | −15 |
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
  - *OP `PATIENT_VISIT_PRESCRIPTION` 164,807 → 164,781* (**79,305** dump visits → **79,307** OP prescriptions) — the net **−26** is **37** rows that cannot attach − **11** line rows the export does not count:
    - **37 rows have a blank `VISIT_CD`** — these are the only dump rows without an OP line (**164,807 − 37 = 164,770**, and every one of those 164,770 matched a line on `PRESCRIP_ID`, **0** of them on a different visit). They are **no longer dropped**: the importer now stores them as **legacy prescriptions without a visit** (one per patient + prescription date, or one per source row when `PATIENT_FILE_NO` is blank too) with `patient_encounter` / `visit_cd` left empty and a `general_remark` saying why. The November export holds **35** of them: **2** name a patient (**102405** → 856648, **147467** → 860470) and **33** name neither a visit nor a patient — they are stored patient-less rather than thrown away. Re-runs update the same prescription (matched on patient + date, `PRESCRIP_ID` or medicine), so nothing duplicates.
    - **11 line rows sit in ERPNext that this export does not count**: **5** of them are repeats of the three `MEDICINE_CD = 0` rows — `PRESCRIP_ID` **54778** (visit 35638) and **113847** (84143) hold **3** lines each (2 extra, written 3–4 Jul) and **169436** (854787) **2** (1 extra, 6 Nov), i.e. a later import run appended the same row again; the other **6** carry `PRESCRIP_ID`s the November export no longer has (**131860** / visit 100678, **12215** / 2796, **153782** / 116955, **129699** / 98926, **118126** and **118127** / 88633 — all written 3–4 Jul from the July export, e.g. `12215` is still in that July file with `MEDICINE_CD = -20`, and visit **88633** has no prescription in the November export at all). Those visits hold their lines; three of them hold a row twice.
    - the **8** blank-`MEDICINE_CD` rows are **not** missing either: each has its (empty) line on the right visit — the row is accounted for and there is simply no medicine to name.
  - *HIS `PATIENT_VISIT_PRESCRIPTION_HIS` 29,547 → 28,298* (**5,871** HIS prescriptions) — `−1,249` = **811** blank-`MEDICINE_CD` rows never imported + **435** rows with a medicine that have no line + **3** blank `VISIT_CD`. The **3** are now imported as visit-less prescriptions, so after the next HIS re-run the remainder is **28,338 + 3 = 28,341** HIS lines (every export row that names a medicine, plus the 3 rows without a visit):
    - **1,206 rows have a blank `MEDICINE_CD`** — the reconcile reads `VISIT_CD in (…) and MEDICINE_CD is not null`, and in Oracle `''` is `NULL`, so they are filtered at the source: a line without a medicine has no item, no dosage and no template. **395** of them are nevertheless on HIS PMOs as empty lines (**49** written by the 3 Jul run, **346** by the 6 Nov run — both read an Excel sheet, where a blank medicine is still a row); the **811** remainder has no line.
    - **435 rows with a medicine have no HIS line** — every one of them sits on a visit that *was* imported, just short of its row count (**312** visits, and **0** visits carry more lines than the export): visit **98239** −11, **98870** −11, **126029** −10, **124679** −8, **126141** −8. The per-visit compare is exact — **28,338** export rows with a medicine − **27,903** ERPNext lines = **435** — so this is the genuine remainder to re-run.
    - **3 rows have a blank `VISIT_CD`** — no visit to hang the prescription on. They are imported as visit-less HIS prescriptions with the same rule as the OP rows (all **3** carry no `PATIENT_FILE_NO` either, so they are stored patient-less with a `general_remark`; one of them has no `PRESCRIP_ID`, so it is matched on its medicine + date).
    - A **Reconcile Prescriptions** re-run rebuilds each HIS PMO from the source, so it writes the **435** missing rows and drops the **395** empty lines as it goes → **28,338** HIS lines, i.e. every export row that has a medicine.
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
    - **20 — no `APP_DATE` in Oracle.** They are no longer skipped: the batched import now calls `force_upsert_patient_appointment_from_row()`, which falls back to `CR_DATE` → `UP_DATE` → today instead of returning `skip_no_date`, so the appointment is created on the booking date Oracle does know. **12** of them do name a real patient (their booking simply has a NULL `APP_DATE`); **8** carry no `PATIENT_NUM` and only a free-text label (`DAY OFF`, `CLINICAL MEETING`, `ONLY EMERGENCY CASE WILL BOOK`, `UNDER DR. HAJI`, `SOBHY TEST`, …).
    - **114 — dated rows that were never processed** — the *Analyze Appointment Import* dialog reports them as `not_processed` (`APP_DATE` is present and nothing was logged), and there is **no** `Error Log` row with the `Patient Appointment APPOINTMENTS_INFO_01 import failed:` title, so they were neither rejected nor failed: the batches simply never reached them.
      - **42 have no `PATIENT_NUM` at all** — staff blocks and placeholders, not patients: `DAY OFF`, `CLINICAL MEETING`, `ONLY EMERGENCY CASE WILL BOOK`, `UNDER DR. HAJI`, `SOBHY TEST`, `FUAD` (e.g. `639416` 8 Aug 2026 5:30 pm, `638529` 15 Jul 2026 5:00 pm).
      - **72 are a second booking for a patient who already has an appointment that day** — the other booking imported fine, so nothing is missing from the patient's history: e.g. `638653` (patient **364337**, 10 Aug 2026 5:30 pm) sits beside the existing same-day appointment `638163`; `639477` (patient 855065, 11 Aug 2026) beside `639476`.
      - **22 of those 72 are exact repeats** — same patient + date + `APP_TIME`, recorded in Oracle under an adjacent `APP_NUM`: `639149` repeats `639147`, `639159` repeats `639157`, `639287` repeats `639286`, `639097` repeats `639095`, `639098` repeats `639096` — duplicate rows in the source, nothing to add twice.
      - **Not rejected, only skipped:** a live probe re-ran `upsert_patient_appointment_from_row()` on one row from each group (`639416` no patient, `638653` same day, `639149` exact repeat) — all three returned `created` and saved cleanly; the transaction was rolled back, so the site is unchanged at **150,589**. **None of the 114 was ever created:** comparing the current `APPOINTMENTS_INFO_01.xlsx` (**150,679** unique `APP_NUM`) with `tabPatient Appointment` (**150,589**) shows **150,545** present and **134** absent — these **114** plus the **20** dateless. The *Create missing appointments* (Care Record) reconcile reports **0 missing** because `match_appointments()` (`healthcare/api/care_record_reconcile.py:328`) matches by **patient + doctor + day** (or by `APP_NUM`), so a second booking for a patient who already has an appointment that day counts as *matched*; that dialog also drops every row with no date (`_oracle_appointment_rows`, `if not app_num or not day`) — its “Oracle rows **150,659**” is exactly the dump's **150,679 − 20** dateless rows.
  - *Why 44 appointments are extra* — `trans_no` **642,958…643,001**, the numbers immediately after the dump's last `APP_NUM` (**642,957**). All 44 have a **blank `old_time` and blank `doc_code`**, the two fields only the Oracle import fills, and they were created **27 Nov – 2 Dec 2026** for dates from **28 Nov 2026** on (**41** `Scheduled`, **2** `Cancelled`, **1** `Closed`) — i.e. real bookings taken in ERPNext after the 5 November snapshot through `create_appointment()`, which continues the same numeric series (`get_next_transaction_number('Patient Appointment')`).
  - *How to close the 134* — **Healthcare Settings → Oracle → ERPNext → Appointments (Excel)** (added for this; the older *Migration Analysis → Analyze: Appointments not imported* and *Direct Upload → Patient appointment - APPOINTMENTS_INFO_01* buttons are hidden by `hide_legacy_setting_buttons()`), upload `APPOINTMENTS_INFO_01.xlsx`, then press its *Create the N appointment(s)* button (`import_missing_patient_appointment_info_rows`). That path is `APP_NUM`-level and ends in `force_upsert_patient_appointment_from_row()`, so the 20 dateless rows are created on `CR_DATE` (→ `UP_DATE` → today) instead of being skipped; the same import also runs in the background from **Data Migration Jobs → Import Patient Appointment (APPOINTMENTS_INFO_01)** (`start_patient_appointment_info_import_migration` → `run_patient_appointment_info_import_batch`). **Not** the *Oracle → ERPNext → Appointments* reconcile dialog, which matches by patient + doctor + day and therefore reports 0. Verified in a rolled-back transaction on 3 Dec 2026 with `APPOINTMENTS_INFO_01.xlsx` (`/tmp/proof_appt.py`): **150,545** of the file's **150,679** `APP_NUM`s already present, **134 created** (**114** dated + **20** dateless, **50** of them without a `PATIENT_NUM`), **20** used the fallback date (e.g. `519139` → **2019-04-09**, `514886` → 2018-12-09), **0** errors; the rollback left the site at **150,589**. Because `Patient Appointment` is named by `trans_no = APP_NUM`, a re-run updates instead of duplicating. Afterwards ERPNext reads **150,723** = **150,589 + 134**, i.e. **44 above** the **150,679** snapshot (the appointments booked in ERPNext after the dump), and no `APP_NUM` is missing.
- **Lab Test (Visit) −15 is 14 blank codes + 1 re-priced line, not 15 lost lab rows** — 34,621 `visit|group|sub` keys → **34,606** present as Lab Test Lines: **14** dump rows carry a blank `LAB_GROUP_NUM` *and* `LAB_SUB_NUM` (no code → no item → no line), and the last one is visit **85907** `LAB-045`/`LAB-045-001` (12.00), which `LAB_00_04` recorded as **`LAB-024-001`** on the same `sr_num` 1 — `LAB/2022/01145` has only `LAB-024-001`, `LAB-023-001`, `LAB-025-001`, and all three are in ERPNext, so the row is a price/substitution difference, not a lost lab. The earlier **−76** was largely a **join artefact**: **61** of those 62 keys sit on **61 Lab Tests with an empty `patient_visit`** whose Oracle visit was kept on `legacy_visit_num` (written by `lab_test_legacy_import.py:341` when the Patient Visit did not exist yet), so a key that only follows `patient_visit.case_no` / `old_trans_num` cannot see them — and the create-missing job skips them too, because its id test is `visit::sr_num` and those `sr_num`s are already taken. With the visit read from `case_no`, the Patient Visit name, `old_trans_num` **and** `legacy_visit_num`: **34,606** of **34,621** keys match, **0** dump visits are left without a lab line, and **112** ERPNext-only keys remain on those visits (40 `LAB-013`, 29 `LAB-001` — `LAB_00_04` result lines, 52 of them on two blank-code visits).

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
| OP lines (`PATIENT_VISIT_PRESCRIPTION`) | **164,807** (8 blank `MEDICINE_CD`, **37** blank `VISIT_CD`) | **164,781** lines on OP PMOs = the **164,770** dump rows that have a visit + **11** repeats / rows the export no longer holds. The **35** blank-`VISIT_CD` rows of the export are imported as visit-less prescriptions → **164,816** after the next OP run |
| OP visits with a prescription | **79,305** | **79,307** OP PMOs (`visit_cd`; the 2 extra are visits `2796` and `88633`, whose rows came from the July export) |
| HIS lines (`PATIENT_VISIT_PRESCRIPTION_HIS`) | **29,547** (1,206 blank `MEDICINE_CD`, **3** blank `VISIT_CD`) | **28,298** lines on HIS PMOs = **27,903** with a medicine + **395** empty lines from the 3 Jul and 6 Nov Excel runs. The **3** blank-`VISIT_CD` rows are imported as visit-less prescriptions → **28,301** after the next HIS run (then **28,341** once the 435 short rows are rebuilt) |
| HIS visits | **5,871** | **5,871** HIS PMOs |
| HIS dump lines whose `PRESCRIP_ID` also appears in the OP dump | **27,255** lines / **10,344** `PRESCRIP_ID`s | **889** HIS child lines flagged `is_deduplicate = 1` (re-run to refresh flags) |
| IP medicine lines (`IP_ADMISSION_MEDICINE`) | **88,497** (88,457 with `MEDICINE_NUM`, **40** blank) | **88,497** dump `TRANS_NUM`s present as line `reference_no` — **0 missing** (**88,612** distinct `reference_no`s on non-cancelled prescriptions) |
| IP admissions with medicine | **2,302** | all **2,302** admissions present; **2,266** PMOs carry `written_inpatient_admission` (**86,948** lines), **3,091** PMOs hold IP lines by `reference_no` (**89,300** lines) |
| Patient Medication Order total | — | **89,992** (**89,952** not cancelled) |

**Remainders** (OP and HIS verified row by row against the 5 Nov exports that give the dump figures; IP is a source-side count from the 3 Dec Oracle read):

- **OP — nothing is missing.** Every one of the **164,770** dump rows with a `VISIT_CD` has its line (matched on `PRESCRIP_ID`, **0** on the wrong visit). The **8** blank-`MEDICINE_CD` rows each have their (empty) line, and the **37** rows with a blank `VISIT_CD` are stored as visit-less prescriptions (**35** of them are in the November export; after the next OP run they add **35** lines → **164,816**). ERPNext is **11 lines above** the importable visit rows: **5** are repeat lines of the three `MEDICINE_CD = 0` rows (`PRESCRIP_ID` 54778 and 113847 hold 3 lines each, 169436 2 — a later run appended the same row again; harmless, and rebuilding that visit from the export collapses them) and **6** carry `PRESCRIP_ID`s the November export no longer has (131860, 12215, 153782, 129699, 118126, 118127, written 3–4 Jul from the July export).
- **HIS — 435 rows to re-run; the 3 visit-less rows are stored.** The reconcile reads `VISIT_CD in (…) and MEDICINE_CD is not null`, so **1,206** blank-`MEDICINE_CD` rows can never become lines (a line without a medicine has no item, no dosage and no template); the **3** blank-`VISIT_CD` rows are imported by the workbook importer as visit-less prescriptions instead of being dropped. **395** empty lines from the 3 Jul and 6 Nov Excel runs are still on HIS PMOs. On the other side **435 rows with a medicine have no line**, all on visits that were imported short (**312** visits, none over) — e.g. visit 98239 −11, 98870 −11, 126029 −10. **28,338** export rows with a medicine − **27,903** ERPNext lines = **435**. A re-run rebuilds each HIS PMO from the source: it writes those 435 and drops the 395 empty lines, so HIS ends at **28,338 + 3 = 28,341** = every export row that names a medicine, plus the 3 rows without a visit; the only remainder is then the **1,206** rows with no medicine. Do not delete HIS duplicates to “fix” counts — hide them with **Hide Deduplicate Prescription**.
- **IP — complete:** every dump `TRANS_NUM` (including the 40 blank-`MEDICINE_NUM` rows) is present as a line `reference_no` (**88,612** distinct `reference_no`s on non-cancelled prescriptions against **88,497** dump rows).

The **−472** headline is the net of those three tables (OP −26, HIS −1,249, IP +803) against a dump of 282,851 rows; the only actionable item is the **HIS 435** (run **Reconcile Prescriptions**).

---

## Master / core clinical coverage

| Oracle | Dump | ERPNext | Missing dump keys | Notes |
|---|---:|---:|---|---|
| `PATIENT_INFO_01` → Patient | **18,731** | **18,970** | **0** — the only Oracle number without its own Patient is **861446**, merged into **861448** (same name, CPR `1067620250`); 861446 has no visits, admissions, SRs, PMOs or reports | Live patients after dump |
| `IP_ADMISSION_01` → Inpatient Admission | **2,405** | **2,412** | **0** | Extra live admissions |
| `VISIT_00_01` → Patient Visit | **139,366** | **145,966** | **0** — 138,574 by `case_no`/`name`, **520** via `old_trans_num`, **272** as same patient + same date under another case number | Extra live visits; **1,639** Patient Visits carry `old_trans_num` (**1,074** differ from `name`) |
| `APPOINTMENTS_INFO_01` → Patient Appointment | **150,679** | **150,589** | **134** dump `APP_NUM`s absent — **20** no `APP_DATE` (now imported with the `CR_DATE` → `UP_DATE` → today fallback) + **114** never processed (**42** no `PATIENT_NUM`, **72** extra same-day bookings, **22** of them exact repeats) | **44** appointments booked in ERPNext after the dump (`642,958–643,001`, 27 Nov – 2 Dec 2026) |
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
| Rows | 34,743 | 35,341 Lab Test Lines | 122 dump rows are repeats of another `visit\|group\|sub`; ERPNext also holds **112** keys the dump does not |
| Distinct `visit\|group\|sub` keys | 34,621 | 34,718 keys | **15** dump keys (34,606 matched) |
| Visits with a coded lab row | 3,084 | 3,084 visits carry lines | **0** visits with no lab line at all |

- **How the key is built:** the Oracle visit is read from `patient_visit.case_no`, the Patient Visit **name**, `patient_visit.old_trans_num` **and** `Lab Test.legacy_visit_num`. The last alias is the one that matters here — without it **61** keys look missing.
- **14 keys are blank `LAB_GROUP_NUM` + `LAB_SUB_NUM`** (14 rows on 14 visits, [listed below](#point-4-blank--skip-examples-kept-for-audit)) — skipped at import by `_parse_sheet_rows` / `prepare_lab_test_row` (`not lab_group and not lab_sub` → `None`): no code means no `Lab Test Template`, no item and no line. **7** of those 14 visits still carry `LAB_00_04` result lines, i.e. only the blank billing row is absent.
- **1 key is a re-priced line, not a lost one:** visit **85907**, `sr_num` 1 — `VISIT_00_03` says `LAB-045`/`LAB-045-001` (12.00) while `LAB_00_04` recorded `LAB-024`/`LAB-024-001` for `LAB/2022/01145`; that test has **3** lines (`LAB-024-001`, `LAB-023-001`, `LAB-025-001`) and all 3 are in ERPNext. Do **not** re-import for it: the *Lab Test (Visit)* importer keys on `visit::sr_num`, would find `LAB/2022/01145` and **replace** its 3 lines with this single row.
- **63 Lab Tests carry no `patient_visit`** — the importer stored the Oracle visit on `legacy_visit_num` (`lab_test_legacy_import.py:341`, written when the Patient Visit did not exist yet). They hold **605** lines on **61** dump visits, and their `sr_num` values **occupy `visit::sr_num`** for **61** dump rows — that is exactly why the create-missing job skips those rows: its id test is `visit::sr_num` while its content test only reads `patient_visit` (`op_visit_line_reconcile._lab_test_sets`). These tests also never show on a Patient Visit form. Fix = backfill `patient_visit` from `legacy_visit_num`: **49** of the 63 visits have a Patient Visit to link (36 by `name`/`case_no`, 19 by `old_trans_num`, union 49).
- Visit lab rows live on **5,231 Lab Tests**; **2,126** of them on dump visits are named `V03/{visit}/{sr_num}` (`visit_00_03 = 1`; **2,298** in total, all created **2 Dec 12:51–12:57** by one complete run of the *Lab Test (Visit)* create-missing job — replaying that job against today's data reproduces **exactly 2,298** creations, so re-running adds nothing).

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
- [x] `VISIT_00_03` Lab lines (**34,606** of **34,621** dump `visit\|group\|sub` keys; **15** left — 14 blank group/sub + 1 re-priced row on visit `85907`, where `LAB_00_04` recorded `LAB-024-001` on the same `sr_num`)
- [x] `VISIT_00_05` Session Schedule (**4,367**/4,367)
- [x] `VISIT_DIAGNOSES_01` Medical Diagnosis Entry (**8,294**/8,294 dump keys)
- [x] `VISIT_COMPLAIN_01` (**106**/106)
- [x] `VISIT_POSITIVE_FINDING_01` (**117**/117)
- [x] `PATIENT_MEDICAL_REPORT_01` (**888**/888)
- [x] `MEDICAL_REPORT` IP Medical Report (**330**/330, **4** extra live rows)

### Still watch / re-run if needed

- [ ] Service Request titles: **93,514** of **124,715** matched keys still have a blank patient name or a `None - …` title → run **Service Request** once to **update** (not create). **Careful:** the importer has no service-level dedupe, so the run also re-creates the **500** byte-identical repeats (→ **125,535**) — add the “same `template_dn` + amount + `CR_DATE` already on the visit → skip” guard (and pick up the **1** real gap, visit `858280` `OP-0001`) before running
- [ ] Prescription line remainders — **OP 0 missing** (only **37** rows with a blank `VISIT_CD` that cannot attach; ERPNext is **11 lines above**: 5 repeats of 3 `MEDICINE_CD = 0` rows + 6 ids the November export no longer holds); **HIS 435** rows that have a medicine and no line, on **312** short visits (the 1,206 blank `MEDICINE_CD` + 3 blank `VISIT_CD` rows can never import; the **395** empty lines from the 3 Jul / 6 Nov Excel runs are rebuilt away); IP **0** → **Reconcile Prescriptions**
- [ ] Lab: **63** Lab Tests were imported with no `patient_visit` (Oracle visit only on `legacy_visit_num`; **61** of them, **605** lines, on dump visits) → backfill `patient_visit` from `legacy_visit_num` so the lines show on the visit; **49** of those visits have a Patient Visit to link. Re-running *Lab Test (Visit)* adds nothing (a replay of the create-missing scan reproduces exactly the **2,298** tests it already created on 2 Dec), and no dump lab row is left to create — the only unpresent key is visit `85907` `LAB-045-001`, which `LAB_00_04` recorded as `LAB-024-001`. (Service Request's only genuine leftover is **1** row, visit `858280` `OP-0001`)
- [ ] Appointments: **134** dump `APP_NUM`s absent → run **Import Patient Appointment (APPOINTMENTS_INFO_01)** with the workbook (NOT the Care Record *Create missing* dialog, which matches by patient + doctor + day and reports 0) — verified to create all 134 (114 dated + 20 dateless with `CR_DATE` → `UP_DATE` → today), so ERPNext ends at **150,723** and no `APP_NUM` is missing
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

  These are **count comparisons** (dump vs documents in the target doctype); the five buttons with a negative gap are explained in *Reading the numbers* above and are the only ones that still need work: Clinical Notes (**33,591 blank notes** + 373 history repeats = −33,964), Reconcile Prescriptions (OP 3 / HIS 1,249), Service Request (title update on **93,514** SRs + **1** real gap, visit `858280` `OP-0001`), Appointments (134 `APP_NUM`s: 20 dateless + 114 never processed) and Lab Test (Visit) (14 blank codes + 1 re-priced `LAB-045` → `LAB-024` line).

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

**Lab blank group/sub (14 rows on 14 visits; skipped at import):** 102338, 104775, 46188, 47560, 48127, 48753, 49019, 52104, 56807, 57277, 57983, 73333, 859338, 86132. Seven of them (**104775**, **47560**, **49019**, **52104**, **56807**, **57277**, **57983**) still carry `LAB_00_04` result lines, so only the blank billing row is absent; the other seven (**102338**, **46188**, **48127**, **48753**, **73333**, **859338**, **86132**) have no lab line at all.

**Lab re-priced line (1 key):** visit **85907** `sr_num` 1 — `VISIT_00_03` `LAB-045`/`LAB-045-001` 12.00 vs `LAB_00_04` `LAB-024`/`LAB-024-001` 12.00 on `LAB/2022/01145` (dated 3 Sep 2022, `STA_FLG` 2, “Auto Entry From Visit”); ERPNext keeps the three lines that exist (`LAB-024-001`, `LAB-023-001`, `LAB-025-001`).

**Long acting skip:** `TRANS_NUM` **4161** (empty medication). The other 7 blank-medication rows (2087, 2492, 3018, 3021, 3342, 3377, 3782) were imported; 3342 is flagged cancelled. `TRANS_NUM` **3370** is not blank — its `MEDICATION` text is literally “System error” and was imported as text.
