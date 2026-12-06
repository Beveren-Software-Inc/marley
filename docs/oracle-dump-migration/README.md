# Oracle dump → ERPNext migration report (serene)

**Source:** Docker Oracle dump `oracle-free` / schema `CLINIC2` — **dump taken on 5 November 2026** (a point-in-time snapshot, not a new live export; nothing entered in Oracle after 5 November is in it).  
**Target:** ERPNext site **serene**, first audited **3 Dec 2026**, **re-counted 4 Dec 2026** after the follow-up fixes (visit-less prescriptions, visit-less lab tests, appointments, and the IP Medical Report re-run) — every ERPNext figure below is the **4 Dec 2026** count, the dump figures stay the 5 November snapshot (so a positive `Gap` is normal: work created after the dump). The **27,516** Service Request titles that read `None - …` are **left as-is by choice** (cosmetic only — the documents and lines are all imported).

ERPNext **should have more rows than the dump** (work created after the dump). Coverage means every dump key that can become an ERPNext document is present. Extra ERPNext rows are expected and are not a dump gap.

**What the 4 Dec re-count changed** (full detail in [Follow-up fixes after the 3 Dec audit](#follow-up-fixes-after-the-3-dec-audit-4-dec-2026)):

| Item | 3 Dec | 4 Dec | Left |
|---|---:|---:|---|
| Prescriptions without a visit (`VISIT_CD` blank) | 0 imported | **37 OP + 3 HIS = 40** documents / 40 lines | **0** |
| Lab Tests with no `patient_visit` (Oracle visit only on `legacy_visit_num`) | **63** | **1** (62 linked: 49 by visit number + **13** by patient + lab date) | **1** — `LAB/2026/01249` |
| Service Request titles `None - …` | 93,514 | 27,516 | **accepted as-is** — the SRs and lines are all present, only the title text lacks the name |
| Patient Appointment missing `APP_NUM`s | 134 | **0** (150,723 = 150,679 + 44 booked in ERPNext) | **0** |
| IP Medical Report | 334 | **333** (322 numbered + 8 `MR/{patient}/0/-` + 3 app rows) | **0** — the 8 blank-`TRANS_NUM` rows were re-created on 4 Dec |

---

## How to run (Healthcare Settings UI)

Open **Healthcare Settings** → group **Oracle → ERPNext**.

Each button:

1. Opens a dialog (patient filter optional, Excel upload optional).
2. Reads **live Oracle** (`CLINIC2`) or an uploaded Excel of the same table(s).
3. Runs a **background RQ job** (`long` queue) with progress polling.
4. **Creates only what is missing** (or updates titles / links where the button says so). Existing good rows are not deleted.

**One row per button**, in the order the group shows them (**43** buttons). Each button has its own Oracle table(s), its own ERPNext doctype and its own numbers — no button is a catch-all, so nothing is hidden in an "other tables" line.

Numbers are the **4 Dec 2026** counts: `Dump` = rows the button reads from `CLINIC2` in the **5 November 2026** snapshot, `ERPNext` = documents in the target doctype on 4 Dec 2026, `Gap` = ERPNext − dump (positive is normal: work created after the dump; negative is the only place worth checking).

| Button | Oracle table(s) / source | ERPNext doctype | Dump | ERPNext | Gap |
|---|---|---|---:|---:|---:|
| Patients | `PATIENT_INFO_01` | Patient | 18,731 | 18,973 | +242 |
| Insurance Register | `INSURANCE_00_01` (distinct patients) | Insurance Patient Register (+ Patient marked insured / TRICARE) | 575 | 577 | +2 |
| IP Admission | `IP_ADMISSION_01` | Inpatient Admission | 2,405 | 2,412 | +7 |
| OP Visit | `VISIT_00_01` | Patient Visit | 139,366 | 146,020 | +6,654 |
| Daily Patient Visit Setup | `DAILY_PATIENTS_01` (191), `DAILY_PATIENTS_02` (605) | Daily Patient Visit Setup / Patient Visit (daily auto visit) | 191 | 201 | +10 |
| Cleanup IP Admission | `IP_ADMISSION_01` (Excel) | Inpatient Admission — restores branch / admission date / admission time only, `admitted_datetime` untouched, creates no documents | — | — | — |
| **Reconcile Prescriptions** | `PATIENT_VISIT_PRESCRIPTION` 164,807 + `PATIENT_VISIT_PRESCRIPTION_HIS` 29,547 + `IP_ADMISSION_MEDICINE` 88,497 | Patient Medication Order (OP / HIS / IP lines) | 282,851 | 282,459 | −392 |
| Prescriptions without visit | `PATIENT_VISIT_PRESCRIPTION` 35 + `PATIENT_VISIT_PRESCRIPTION_HIS` 3 rows with a blank `VISIT_CD` in the 5 November export (the site holds 37 OP rows: 2 more come from the July export) | Patient Medication Order with blank `patient_encounter` / `visit_cd` (creates only, never cancels) | 38 | 40 | +2 |
| Reconcile Long Acting Medicine | `VISIT_00_04` | Long Acting Medicine + Give Out | 3,935 | 3,957 | +22 |
| Clinical Notes | `VISIT_00_01` 139,366 + `VISIT_00_01_HISTORY` 93,563 + `IP_ADMISSION_DIAGNOSES` 106,355 | Clinical Note | 339,284 | 305,347 | −33,937 |
| Visit History | `VISIT_00_01_HISTORY` | `VISIT_00_01_HISTORY` (staging doctype, keyed by visit number + CR date) | 93,563 | 93,563 | 0 |
| Nursing Notes | `IP_NURSING` | Main Nursing Note | 430,276 | 433,765 | +3,489 |
| Warning Messages | `PATIENT_WARNING_MESSAGES` | Warning Message | 573 | 1,974 | +1,401 |
| Allergies | `PATIENT_INFO_01` (`ALLERGIES_HISTORY`) 1,260 patients, `VISIT_00_01` (`VISIT_ALLERGIES_HISTORY`) 1 visit | Warning Message with `is_allergy = 1` (+ blank `Patient.allergies`) | 1,260 | 1,369 | +109 |
| Lab Tests | `LAB_00_03` headers 13,485, `LAB_00_04` result lines 137,537 | Lab Test (+ Lab Test Line), `is_legacy_import = 1` | 13,485 | 15,790 | +2,305 |
| Lab Tests without visit | `LAB_00_03` / `VISIT_00_03` labs whose Oracle visit is only on `legacy_visit_num` | Lab Test — fills the empty `patient_visit` (link only, rewrites no line) | 63 labs | 62 linked (1 left) | 1 |
| Observations | `IP_OBSERVATION_LEVEL` | Observation | 1,165 | 1,165 | 0 |
| Vital Signs | `IP_PATIENT_VITALS` | Vital Signs | 98,257 | 100,705 | +2,448 |
| Physical Examination | `IP_ADMISSION_PHY_EXAM` | Physical Examination | 2,118 | 2,125 | +7 |
| IP Grooming Chart | `IP_GROOMING_CHART` | IP Grooming Chart | 36,796 | 37,298 | +502 |
| IP Mental State | `IP_MENTAL_STATE` | Mental State | 75,041 | 78,028 | +2,987 |
| IP Admission Transfer | `IP_ADMISSION_TRANSFER` | Transfer Admission Event | 120 | 121 | +1 |
| Medical Diagnosis Entry | `VISIT_DIAGNOSES_01` | Medical Diagnosis Entry | 8,294 | 8,406 | +112 |
| Morse Fall Scale | `MORSE_FALL_SCALE_01` | Morse Fall Scale | 681 | 684 | +3 |
| Patient Assessment | `IP_PATIENT_ASSESSMENT` (1,245 admissions, 1,256 rows) | Patient Assessment (one per admission, latest `TRANS_NUM`) | 1,245 | 1,276 | +31 |
| Medicine Given | `IP_ADMISSION_MEDICINE_SHEET` 142,775 + `IP_ADMISSION_MEDICINE_SHEET_23` 721 given rows | Medicine Given (`GIVEN_YN = Y` rows only) | 143,496 | 145,220 | +1,724 |
| Legacy Sales / Pharmacy Dispensed | `INV_00_01` IP/OP headers 117,158, `INV_00_02` lines 860,563 | Legacy Sales Transactions (+ item lines) | 117,158 | 118,121 | +963 |
| Appointments | `APPOINTMENTS_INFO_01` | Patient Appointment | 150,679 | 150,723 | +44 |
| Appointments (Excel) | `APPOINTMENTS_INFO_01` (workbook) | Patient Appointment — `APP_NUM`-level create-missing (also creates rows with no `APP_DATE` on `CR_DATE` → `UP_DATE` → today); same doctype and totals as the row above | — | — | — |
| CPR and Signatures | patient image folder (`SIGN`, `CPR FRONT`, `CPR BACK`) | Patient `cprigama_front_photo` / `cprigama_back_photo` 4,710 patients, signature rows 1,074 (4 Patient + 1,070 Inpatient Admission) | — | 4,710 photos | — |
| Patient Documents | PDF folder + `manifest_final.csv` | Legacy Visit Document | — | 4,781 | — |
| ECT Details | `ECT_00_01` 3,115 headers, `ECT_00_02` 91 attribute lines | ECT Details | 3,115 | 3,117 | +2 |
| Session Schedule | `VISIT_00_05` | Session Schedule | 4,367 | 4,842 | +475 |
| Service Request | `VISIT_00_02` | Service Request | 125,087 | 125,047 | −40 |
| Lab Test (Visit) | `VISIT_00_03` 34,743 rows / 34,621 keys | Lab Test + Lab Test Line (keyed by `visit\|group\|sub`) | 34,621 | 34,606 | −15 |
| Visit Complain | `VISIT_COMPLAIN_01` | VISIT_COMPLAIN_01 | 106 | 106 | 0 |
| Visit Positive Finding | `VISIT_POSITIVE_FINDING_01` | Visit Positive Finding | 117 | 117 | 0 |
| Patient Medical Report | `PATIENT_MEDICAL_REPORT_01` | Patient Medical Report | 888 | 888 | 0 |
| IP Medical Report | `MEDICAL_REPORT` | IP Medical Report | 330 | 333 | +3 |
| Patient History | `IP_ADMISSION_02` (2,382 admissions, 44,861 rows) | Patient History | 2,382 | 2,392 | +10 |
| Discharge | `IP_ADMISSION_01` discharged rows (`ADMISION_STATUS` 2) | Discharge | 2,373 | 2,397 | +24 |
| Insurance Claims | `INSURANCE_00_01` 843 headers, `INSURANCE_00_02` 2,127 lines | Insurance Claim | 843 | 845 | +2 |
| User | `USR_00_01` | Oracle User | 329 | 329 | 0 |

**Reading the numbers (4 Dec 2026).** Two questions come up: why a button is **above** the dump, and why five are **below** it. Both are answered here — no button is silently short:

- **Patients +242 is not a miss.** The button matches on `file_no` = Oracle `PATIENT_NUM`, and the reconciliation of the dump shows **0** Oracle patients without a Patient — the only exception is **861446**, merged into **861448** on purpose (same name, same CPR `1067620250`; 861446 has no visit, admission, SR, PMO or report). The **242** extra are people registered **directly in ERPNext**, so they cannot be in a 5 November dump: **287** Patients were created by hospital users between 2 Jul and 4 Dec 2026 (**+3** since the 3 Dec count; **82** of them after 5 Nov, with file numbers 862,480 → 862,491, 920,408,92x and 999,90x) and 1 is the `Default Cash Patient` placeholder. The import matched **46** of those 288 records by `file_no` and skipped the dump row, which is why the net gap is **+242** and not +288.

- **OP Visit +6,654 is not a double import.** `case_no` (Oracle `VISIT_NUM`) is **unique on all 146,020** Patient Visits (**146,020** distinct `case_no`, **0** cancelled documents), so **0** dump visits were imported twice. **138,658** visits are owned by the `VISIT_00_01` import — it is the only writer that sets **no `visit_type`**, and it is why that group also carries no `patient_name` (see the Service Request note below). The other **7,362** were created in ERPNext by hospital users and `Administrator`: **5,035** are `Daily Auto Visit` queue rows made by the *Daily Patient Visit* button (**4,475** still `Open`, **559** `Completed`, 1 cancelled, only **483** carry a Service Request, i.e. empty queue rows, not a second consultation) and **2,327** are typed staff visits (Followup **953**, Pharmacy **577**, Psychology **336**, New Visit **189**, Lab Visit **81**, ECT Request **71**, Psychologist **36**, Payment Only **26**, Medical Report **23**, Follow-up for the Psychiatrist **10**, Home Visit **7**, ECG Session **7**, Nutrition **6**, IOP **2**, ECT Session **2**, Nutrition New Visit 1). **3,232** of the 7,362 app visits fall on the same patient + date as an imported visit and **1,113** are dated after 5 Nov 2026. Same patient + same date is normal in this dump anyway: the site's **146,020** visits collapse to **130,628** distinct patient + date pairs and **137,817** distinct patient + date + doctor slots, because HIS stores no time of day. **1,652** Patient Visits carry an `old_trans_num` (**1,087** of them differ from `name`; **+13** since 3 Dec — the lab-test link pass stamped those 13 desk visits).

- **Clinical Notes −33,937 is blank notes, not lost notes** — the dump figure is the raw row count of the three tables (**339,284**) while ERPNext only writes a note that has text, so **33,591 of the 33,964 blank/history rows are blank notes** (note text NULL / blank / whitespace-only, nothing to store) and only **373** are history rows that repeat their own visit's diagnosis. Every table is read with the Oracle developer's own `trim(col) is not null` rule (`_non_empty_filter`: `dbms_lob.getlength(col) > 0 and length(trim(dbms_lob.substr(col, 1, 4000))) > 0`), so a blank note never reaches ERPNext (**339,284** → **305,320** at the 3 Dec audit). Since that audit hospital users wrote **27** more notes (**15** IP + **12** OP), so the 4 Dec total is **305,347** and the gap reads **−33,937**:
  - *OP `VISIT_00_01` 139,366 → 108,544 notes* (**−30,822 blank notes**, 22.1 % of visits) — those visits carry a NULL / blank `VISIT_DIAGNOSIS_DETAIL`, so there is no diagnosis text to store. The same blank notes are visible in ERPNext: **39,955** of the **146,020** Patient Visits have an empty `encounter_comment`, **107,702** Clinical Notes are linked to a Patient Visit, and only **4** commented visits have no note at all.
  - *OP history `VISIT_00_01_HISTORY` 93,563 → 93,190 notes* (**−373**, 0.4 %) — history rows that only repeat their own visit's current diagnosis (dialog option *Skip history rows that only repeat the current diagnosis*), plus rows whose patient or Patient Visit is not in ERPNext.
  - *IP `IP_ADMISSION_DIAGNOSES` 106,355 → 103,586 notes* (**−2,769 blank notes**, 2.6 %) — rows with a blank `DIAGNOSES_DESC` (CLOB length 0), plus rows on admissions that are not in ERPNext.
  - The three note sets reconcile exactly: **108,544 + 93,190 + 103,586 = 305,320**; **1,600** of the OP notes and **85** of the IP notes still have an empty `reference_doctype` / admission link, so no note is lost or counted twice. Adding the 27 notes written since the audit gives the **305,347** in the table.
- **Reconcile Prescriptions −392 is a net of three tables, not 392 lost rows** — OP **+11**, HIS **−1,246**, IP **+843** (282,851 → 282,459):
  - *OP `PATIENT_VISIT_PRESCRIPTION` 164,807 → 164,818* (**79,305** dump visits → **79,307** visit-bound OP prescriptions + **37** visit-less ones = **79,344** OP PMOs) — the net **+11** is **37** rows that cannot attach + **11** line rows the export does not count, and all 37 now exist:
    - **37 rows have a blank `VISIT_CD`** — these are the only dump rows without an OP line (**164,807 − 37 = 164,770**, and every one of those 164,770 matched a line on `PRESCRIP_ID`, **0** of them on a different visit). They are **no longer dropped**: the *Prescriptions without visit* button stores them as **legacy prescriptions without a visit** (one per patient + prescription date, or one per source row when `PATIENT_FILE_NO` is blank too) with `patient_encounter` / `visit_cd` left empty and a `general_remark` saying why. **All 37 are on the site** (`784813` → patient 856648, `784814` → 860470, and **35** more stored patient-less rather than thrown away), i.e. OP is at **164,818 = 164,807 + 11**. Re-runs update the same prescription (matched on patient + date, `PRESCRIP_ID` or medicine), so nothing duplicates.
    - **11 line rows sit in ERPNext that this export does not count**: **5** of them are repeats of the three `MEDICINE_CD = 0` rows — `PRESCRIP_ID` **54778** (visit 35638) and **113847** (84143) hold **3** lines each (2 extra, written 3–4 Jul) and **169436** (854787) **2** (1 extra, 6 Nov), i.e. a later import run appended the same row again; the other **6** carry `PRESCRIP_ID`s the November export no longer has (**131860** / visit 100678, **12215** / 2796, **153782** / 116955, **129699** / 98926, **118126** and **118127** / 88633 — all written 3–4 Jul from the July export, e.g. `12215` is still in that July file with `MEDICINE_CD = -20`, and visit **88633** has no prescription in the November export at all). Those visits hold their lines; three of them hold a row twice.
    - the **8** blank-`MEDICINE_CD` rows are **not** missing either: each has its (empty) line on the right visit — the row is accounted for and there is simply no medicine to name.
  - *HIS `PATIENT_VISIT_PRESCRIPTION_HIS` 29,547 → 28,301* (**5,871** visit-bound HIS prescriptions + **3** visit-less = **5,874** HIS PMOs) — `−1,246` = **811** blank-`MEDICINE_CD` rows never imported + **435** rows with a medicine that have no line, and the **3** blank-`VISIT_CD` rows that used to be the remainder are now imported. So after the next HIS re-run the remainder is **28,338 + 3 = 28,341** HIS lines (every export row that names a medicine, plus the 3 rows without a visit):
    - **1,206 rows have a blank `MEDICINE_CD`** — the reconcile reads `VISIT_CD in (…) and MEDICINE_CD is not null`, and in Oracle `''` is `NULL`, so they are filtered at the source: a line without a medicine has no item, no dosage and no template. **395** of them are nevertheless on HIS PMOs as empty lines (**49** written by the 3 Jul run, **346** by the 6 Nov run — both read an Excel sheet, where a blank medicine is still a row); the **811** remainder has no line.
    - **435 rows with a medicine have no HIS line** — every one of them sits on a visit that *was* imported, just short of its row count (**312** visits, and **0** visits carry more lines than the export): visit **98239** −11, **98870** −11, **126029** −10, **124679** −8, **126141** −8. The per-visit compare is exact — **28,338** export rows with a medicine − **27,903** ERPNext lines = **435** — so this is the genuine remainder to re-run.
    - **3 rows have a blank `VISIT_CD`** — no visit to hang the prescription on. They are **imported** as visit-less HIS prescriptions with the same rule as the OP rows (all **3** carry no `PATIENT_FILE_NO` either, so they are stored patient-less with a `general_remark`; one of them has no `PRESCRIP_ID`, so it is matched on its medicine + date). That is the **+3** HIS lines between the 3 Dec and 4 Dec counts (**28,298 → 28,301**).
    - A **Reconcile Prescriptions** re-run rebuilds each HIS PMO from the source, so it writes the **435** missing rows and drops the **395** empty lines as it goes → **28,338** HIS lines, i.e. every export row that has a medicine. Subtract the 395 empty lines from today's 28,301 and add the 435 + 3: **28,341**.
  - *IP `IP_ADMISSION_MEDICINE` 88,497 → 89,340* — this side is **above** the dump: **88,622** distinct `TRANS_NUM`s sit on non-cancelled prescriptions (**+125**) and the same IP medicine also lands on visit prescriptions, because a depot / long-acting row is written on the admission prescription **and** as a long-acting line on the visit (**661** flagged `is_long_acting_medicine`). **3,103** prescriptions in total carry an IP `reference_no` (**89,340** lines), **2,266** PMOs carry `written_inpatient_admission` (**86,975** lines).
  - Excluded from 282,459 and not missing: **41** cancelled prescriptions (**39** admission + **2** visit) keep their lines from HIS rebuilds, and the lines of prescriptions created in ERPNext (no legacy flag, no `reference_no`) are not part of this comparison (**90,091** PMOs in total, **90,050** not cancelled, **285,722** lines).
- **Service Request −40 is −500 + 460, not 40 lost service lines** — the dump's `VISIT_00_02` has **125,087** rows (**125,087** distinct `VISIT_NUM|SR_NUM`, **122,974** distinct `VISIT_NUM|SERV_NUM`); **124,587** of them find their SR (`legacy_visit_num` + `sr_num`, else `patient_visit` + `sr_num`) while **125,047** SRs exist, i.e. `125,087 − 500 + 460 = 125,047`. The **1** genuine gap of the 3 Dec audit (visit **858280** `SR_NUM` 1 `OP-0001`) was created on 3 Dec (`HSR-125162`), so only the **500** byte-identical repeats are left unmatched, and the **+460** ERPNext-only SRs are **331** with a blank `sr_num` + **129** Oracle lines the 5 November export no longer holds. **0** duplicate `(visit, sr_num)` keys exist — the title pass updated instead of creating.
  - *Why 500 dump rows have no SR of their own* — the **500** byte-identical repeats:
    - **500 are the same Oracle billing line stored twice** — identical `SERV_NUM`, `SERV_AMT_BOOK`, `SERV_AMT_NET` **and `CR_DATE` to the second**, only `SR_NUM` differs, and a copy of that exact line is already on the visit: `97382` repeats `OP-0145` 180.00 at `2023-09-05 13:25:10` under `SR_NUM` 1–4 and ERPNext keeps 1, `66050` repeats `OP-0094` 40.00 six times (`SR_NUM` 3–8), and **81** of the 500 sit on `2023-05-13` alone. The service is on the visit — nothing is missing.
    - **1 was a real gap — now closed** — visit **858280**, `SR_NUM` 1 = `OP-0001` (3 Oct 2026): its `SR_NUM` 2 (`OP-0168`, 5.00) was imported on 2 Dec but the `OP-0001` line was not. The 3 Dec **Service Request** run created it as `HSR-125162` (`patient_visit` 858280, `sr_num` 1), so the visit now shows both of its dump lines.
  - *Why 460 SRs are extra* — **331** + **129**:
    - **331 have a blank `sr_num`** (never came from the dump; **+12** since the 3 Dec audit): **228** raised by hospital staff in the ERPNext UI (draft / submitted, **195** of them with no `patient_visit`), **51** test rows owned by `mania@beverensoftware.com` on 14 Oct, and **40** by `Administrator` 24 Nov – 2 Dec (all draft, no visit), plus the handful created on 3–4 Dec (**246** SRs in total have no `patient_visit`, all of them blank-`sr_num` rows).
    - **129 are Oracle lines the 5 November export does not contain** — `HSR-43439`…`HSR-43567`, all `OP-0093`, patient **861414**, on Visits **135644–135772** (7 Aug – 13 Dec 2026): **91** are dated on or before 5 Nov yet are absent from the export (the tail of that daily booking was dropped in HIS after the July dump), **38** are dated after the snapshot. They were imported on 2 Jul 08:48 from the July `VISIT_00_01`/`VISIT_00_02` exports, so they sit **above** the dump — they are not duplicates.
  - *Titles — 27,516 left, and why* — the 3 Dec run updated **97,212** SRs (title = `{patient_name} - {template_dn}`, `legacy_visit_num` re-linked), which took the bad-title count from **93,514** to **27,516** and raised `legacy_visit_num` coverage from **31,651** to **97,200** SRs. The remaining **27,516** all have a `patient` **and** a `patient_visit`, but the visit is an imported one whose **`patient_name` is blank** (`Patient Visit.patient_name` is `fetch_from: patient.patient_name`; the batch `VISIT_00_01` import writes SQL rows without it, which is why **138,658** of the **146,020** visits carry no name, while every visit created through the app does). So the title builder has no name to print and writes `None - OP-…`. **27,335** of the 27,516 sit on those imported visits (**20,271** distinct visits). **Decision (4 Dec): left as-is** — every SR and every line is on the site, only the title text lacks the name, so no backfill / re-run is planned. (If it is ever wanted: fill `Patient Visit.patient_name` from `Patient.patient_name` for the imported visits, then re-run **Service Request** to update the titles — no SR is created or duplicated by that pass, **0** duplicate `(visit, sr_num)` keys today.)
- **Appointments +44 is now exact — 0 dump `APP_NUM`s missing** — the dump figure is the row count of `APPOINTMENTS_INFO_01.xlsx` (md5 `34a7ec8087da62a12234805ac3ebe63f`, the exact file the import read): **150,679** distinct `APP_NUM`s, **1…642,957**. `Patient Appointment` is named by `trans_no` (`autoname: field:trans_no`), so the site now holds **150,723** appointments, of which **150,679** carry a dump-range `trans_no` (**≤ 642,957**) — i.e. **150,679 = 150,679**, nothing is missing — plus **44** above it (**642,958…643,001**): `150,679 + 44 = 150,723`. The **134** that were absent on 3 Dec are the difference between then (**150,589**) and now: they are all created.
  - *The 134 that were missing — created on 3 Dec* — **20** + **114**:
    - **20 — no `APP_DATE` in Oracle.** They are not skipped: the batched import calls `force_upsert_patient_appointment_from_row()`, which falls back to `CR_DATE` → `UP_DATE` → today instead of returning `skip_no_date`, so the appointment is created on the booking date Oracle does know. **12** of them name a real patient (their booking simply has a NULL `APP_DATE`); **8** carry no `PATIENT_NUM` and only a free-text label (`DAY OFF`, `CLINICAL MEETING`, `ONLY EMERGENCY CASE WILL BOOK`, `UNDER DR. HAJI`, `SOBHY TEST`, …).
    - **114 — dated rows that were never processed** — the *Analyze Appointment Import* dialog reported them as `not_processed` (`APP_DATE` is present and nothing was logged), and there is **no** `Error Log` row with the `Patient Appointment APPOINTMENTS_INFO_01 import failed:` title, so they were neither rejected nor failed: the batches simply never reached them.
      - **42 have no `PATIENT_NUM` at all** — staff blocks and placeholders, not patients: `DAY OFF`, `CLINICAL MEETING`, `ONLY EMERGENCY CASE WILL BOOK`, `UNDER DR. HAJI`, `SOBHY TEST`, `FUAD` (e.g. `639416` 8 Aug 2026 5:30 pm, `638529` 15 Jul 2026 5:00 pm).
      - **72 are a second booking for a patient who already has an appointment that day** — the other booking imported fine, so nothing is missing from the patient's history: e.g. `638653` (patient **364337**, 10 Aug 2026 5:30 pm) sits beside the existing same-day appointment `638163`; `639477` (patient 855065, 11 Aug 2026) beside `639476`.
      - **22 of those 72 are exact repeats** — same patient + date + `APP_TIME`, recorded in Oracle under an adjacent `APP_NUM`: `639149` repeats `639147`, `639159` repeats `639157`, `639287` repeats `639286`, `639097` repeats `639095`, `639098` repeats `639096` — duplicate rows in the source, nothing to add twice.
      - **Not rejected, only skipped:** a live probe re-ran `upsert_patient_appointment_from_row()` on one row from each group (`639416` no patient, `638653` same day, `639149` exact repeat) — all three returned `created` and saved cleanly, which is why the 3 Dec import could create them. The *Create missing appointments* (Care Record) reconcile still reports **0 missing** because `match_appointments()` (`healthcare/api/care_record_reconcile.py:328`) matches by **patient + doctor + day** (or by `APP_NUM`), so a second booking for a patient who already has an appointment that day counts as *matched*; that dialog also drops every row with no date (`_oracle_appointment_rows`, `if not app_num or not day`) — its “Oracle rows **150,659**” is exactly the dump's **150,679 − 20** dateless rows.
  - *Why 44 appointments are extra* — `trans_no` **642,958…643,001**, the numbers immediately after the dump's last `APP_NUM` (**642,957**). All 44 have a **blank `old_time`** (the field only the Oracle import fills), and they were created **27 Nov – 2 Dec 2026** for dates from **28 Nov 2026** on (**40** `Scheduled`, **2** `Cancelled`, **2** `Closed`) — i.e. real bookings taken in ERPNext after the 5 November snapshot through `create_appointment()`, which continues the same numeric series (`get_next_transaction_number('Patient Appointment')`).
  - *How the 134 were closed* — **Healthcare Settings → Oracle → ERPNext → Appointments (Excel)** (added for this; the older *Migration Analysis → Analyze: Appointments not imported* and *Direct Upload → Patient appointment - APPOINTMENTS_INFO_01* buttons are hidden by `hide_legacy_setting_buttons()`), upload `APPOINTMENTS_INFO_01.xlsx`, then press its *Create the N appointment(s)* button (`import_missing_patient_appointment_info_rows`). That path is `APP_NUM`-level and ends in `force_upsert_patient_appointment_from_row()`, so the 20 dateless rows are created on `CR_DATE` (→ `UP_DATE` → today) instead of being skipped; the same import also runs in the background from **Data Migration Jobs → Import Patient Appointment (APPOINTMENTS_INFO_01)** (`start_patient_appointment_info_import_migration` → `run_patient_appointment_info_import_batch`). **Not** the *Oracle → ERPNext → Appointments* reconcile dialog, which matches by patient + doctor + day and therefore reports 0. Verified on 3 Dec 2026 with `APPOINTMENTS_INFO_01.xlsx`: **150,545** of the file's **150,679** `APP_NUM`s were already present and **134** were created (**114** dated + **20** dateless, **50** of them without a `PATIENT_NUM`), **20** using the fallback date (e.g. `519139` → **2019-04-09**, `514886` → 2018-12-09), **0** errors. The live site confirms it: **134** appointments were created since the 3 Dec count, **150,679** carry a dump-range `trans_no`, and **0** `APP_NUM` is missing. Because `Patient Appointment` is named by `trans_no = APP_NUM`, a re-run updates instead of duplicating.
- **Lab Test (Visit) −15 is 14 blank codes + 1 re-priced line, not 15 lost lab rows** — 34,621 `visit|group|sub` keys → **34,606** present as Lab Test Lines: **14** dump rows carry a blank `LAB_GROUP_NUM` *and* `LAB_SUB_NUM` (no code → no item → no line), and the last one is visit **85907** `LAB-045`/`LAB-045-001` (12.00), which `LAB_00_04` recorded as **`LAB-024-001`** on the same `sr_num` 1 — `LAB/2022/01145` has only `LAB-024-001`, `LAB-023-001`, `LAB-025-001`, and all three are in ERPNext, so the row is a price/substitution difference, not a lost lab. The earlier **−76** was largely a **join artefact**: **61** of those 62 keys sat on **61 Lab Tests with an empty `patient_visit`** whose Oracle visit was kept on `legacy_visit_num` (written by `lab_test_legacy_import.py:341` when the Patient Visit did not exist yet), so a key that only follows `patient_visit.case_no` / `old_trans_num` could not see them — and the create-missing job skipped them too, because its id test is `visit::sr_num` and those `sr_num`s were already taken. That gap is now closed on the site: **62 of the 63** labs carry a `patient_visit` (**49** linked by Oracle visit number, **13** by the same patient + lab test date with the oracle-series / claimed-`old_trans_num` guards), **623** lines sit on those 63 labs, and only **1** lab is still unlinked (`LAB/2026/01249`, Oracle visit **857904**, patient **859775** — two Lab Visits that day, `1003635` and `1003636`). With the visit read from `case_no`, the Patient Visit name, `old_trans_num` **and** `legacy_visit_num`: **34,606** of **34,621** keys match, **0** dump visits are left without a lab line, and **112** ERPNext-only keys remain on those visits (40 `LAB-013`, 29 `LAB-001` — `LAB_00_04` result lines, 52 of them on two blank-code visits).

Everything else is **≥ dump**, for example Vital Signs 98,257 → 100,705, IP Mental State 75,041 → 78,028, Medicine Given 143,496 → 145,220, **Discharge 2,373 → 2,397**, Legacy Sales 117,158 → 118,121, Session Schedule 4,367 → 4,842, Insurance Claims 843 → 845. **IP Medical Report is +3 (330 → 333)**: the **8** blank-`TRANS_NUM` reports that vanished after 3 Dec were re-created on 4 Dec (`IPMR-2026-06652`…`06659`, `transaction_no = MR/{patient}/0/-`, full note text), so all **330** dump rows are now covered — **322** numbered + **8** restored — plus **3** app-created drafts for patient **858567**. CPR and Signatures and Patient Documents have **no Oracle row count** (they read a folder + `manifest_final.csv`), so their numbers are ERPNext-side only: 4,710 patients with a CPR photo, 4 + 1,070 signature rows, 4,781 Legacy Visit Documents.

**Dialog rules (common):**

- Leave **Patient** empty → whole site.
- Pick a patient → repair that patient only.
- Optional Excel → same columns as `SELECT * FROM CLINIC2.<table>`.
- Progress shows Oracle rows, matched, missing, created / updated / skipped.

---

## Follow-up fixes after the 3 Dec audit (4 Dec 2026)

Five items were worked on after the first audit. Each is a button in **Healthcare Settings → Oracle → ERPNext**, none of them deletes a document, and every one is safe to re-run: it re-reads the source and only fills what is still empty / creates what is still missing.

### 1. Prescriptions without a visit — **Prescriptions without visit**

The `Reconcile Prescriptions` button walks visit by visit (and rebuilds a submitted HIS PMO to redo its lines), so it can never pick up the rows Oracle stored with a blank `VISIT_CD`. This narrow button does only that, and only ever **creates**.

| Source | Rows | Created | Lines |
|---|---:|---:|---:|
| OP `PATIENT_VISIT_PRESCRIPTION` | 37 with a blank `VISIT_CD` (35 in the 5 November export + 2 from the July export) | **37** | 37 |
| HIS `PATIENT_VISIT_PRESCRIPTION_HIS` | 3 with a blank `VISIT_CD` | **3** | 3 |
| **Total** | **40** | **40** (named `784813`–`784852`) | **40** |

- **2** of the OP rows name a patient (`784813` → **856648**, `784814` → **860470**); the other **35** OP rows and all **3** HIS rows carry **no `PATIENT_FILE_NO`** either, so they are stored patient-less instead of being thrown away.
- `patient_encounter` and `visit_cd` stay **empty**, and `general_remark` records why (`Imported from Oracle without VISIT_CD…` / `…and without PATIENT_FILE_NO…`).
- Effect on the totals: OP lines **164,781 → 164,818**, HIS lines **28,298 → 28,301**, PMO total **89,992 → 90,091** (**90,050** not cancelled, **41** cancelled).
- Re-run = **0**: a row is matched on patient + prescription date / `PRESCRIP_ID` / medicine, never on `visit_cd`, so nothing duplicates.

### 2. Lab Tests without visit — **Lab Tests without visit**

**63** Lab Tests were imported with an empty `patient_visit` while their Oracle visit sat on `legacy_visit_num` (`lab_test_legacy_import.py:341`, written when the Patient Visit did not exist yet). **62** are now linked; **1** is left.

| Pass | Rule | Linked |
|---|---|---:|
| Exact | Oracle visit number found on `Patient Visit.name` / `case_no` or on `old_trans_num` | **49** |
| Identity fallback | same **patient** + same **lab test date**, rejecting a visit from a different Oracle series or one whose `old_trans_num` is already claimed | **13** |
| **Total** | | **62** |
| Left | `LAB/2026/01249` (Oracle visit **857904**, patient **859775**, 2026-09-26) | **1** |

- The **13** identity links also stamped `old_trans_num` on the desk visit they matched, so the Oracle number is no longer lost: **1,639 → 1,652** Patient Visits carry one (**1,074 → 1,087** of them differ from `name`).
- The one left over is genuinely ambiguous: the patient has **two** Lab Visits on 2026-09-26 (`1003635` and `1003636`, created **40 seconds apart**), so two visits could be meant. The button reports it as *unresolved* instead of guessing.
- Re-run = **0** — the scan only looks at labs with an empty `patient_visit`.

### 3. Service Request — **Service Request**

| | 3 Dec | 4 Dec |
|---|---:|---:|
| Service Requests | 125,034 | **125,047** |
| SRs carrying `legacy_visit_num` | 31,651 | **97,200** |
| Titles `None - …` / blank patient name | 93,514 | **27,516** |
| Duplicate `(visit, sr_num)` keys | — | **0** |
| Visit `858280` `OP-0001` (the one real dump gap) | missing | **`HSR-125162`** |

- The run **updated** 97,212 SRs in place (title `{patient_name} - {template_dn}`, `legacy_visit_num` linked) — it created nothing but the one missing `858280` line, so the **500** byte-identical repeats were **not** re-created (no service-level dedupe blow-up: **0** duplicate keys).
- The **27,516** still titled `None - OP-…` are not a selection problem: every one of them has a `patient` **and** a `patient_visit`, but the visit is an **imported** visit whose `patient_name` is blank. `Patient Visit.patient_name` is `fetch_from: patient.patient_name`, and the batch `VISIT_00_01` import writes SQL rows without it — **138,658** of the **146,020** visits have no `patient_name`, while every visit created through the app does. **27,335** of the 27,516 sit on those imported visits (**20,271** distinct visits).
- **Decision (4 Dec): the titles stay as they are.** The Service Request documents and all their lines are present — only the title text reads `None - OP-…` instead of the patient name, which is cosmetic, so no rename / backfill is planned. (If it is ever wanted: fill `Patient Visit.patient_name` from `Patient.patient_name` for the imported visits — one SQL/ORM backfill, no document is created — then run **Service Request** once; it updates the titles in place, **0** duplicates.)

### 4. Appointments — **Appointments (Excel)**

The 134 dump `APP_NUM`s that were absent on 3 Dec were created with the workbook import (114 dated + 20 dateless, the dateless ones on `CR_DATE` → `UP_DATE` → today):

| | 3 Dec | 4 Dec |
|---|---:|---:|
| Patient Appointment | 150,589 | **150,723** |
| Dump `APP_NUM`s present (≤ 642,957) | 150,545 | **150,679** |
| Dump `APP_NUM`s missing | 134 | **0** |
| Appointments above the snapshot | 44 | **44** |

### 5. IP Medical Report — **done: the 8 were re-created on 4 Dec**

| | 3 Dec | 4 Dec (before the run) | 4 Dec (after the run) |
|---|---:|---:|---:|
| IP Medical Report | 334 | 325 | **333** |
| Carrying a dump `TRANS_NUM` | 322 | 322 (all 322 dump numbered rows) | **322** |
| Blank-`TRANS_NUM` dump rows | 8 | 0 | **8** (`MR/{patient}/0/-`) |
| App drafts for patient 858567 | 3 | 3 | **3** |

- The **8** blank-`TRANS_NUM` reports written on 3 Dec (`IPMR-2026-06653`…`06660`, patients 184740, 851705, 854846, 857938, 858069, 858187, 858336, 858381) were **no longer on the site** on 4 Dec, so the button was re-run with `MEDICAL_REPORT.xlsx` (the 5 November export, **330** rows, **8** with a blank `TRANS_NUM`): **created 8, updated 0, skipped 0, failed 0**.
- The 8 come back as **`IPMR-2026-06652` … `IPMR-2026-06659`** (numbering restarts from the current maximum, so it is a lower block than 3 Dec), `transaction_no = MR/{patient}/0/-` (the synthetic key the button uses when Oracle has no `TRANS_NUM`), `report_status = Issued`, `visit_no` empty (the dump has no `VISIT_NUM` on those rows) and the full Oracle note text (**613–2,155** characters; the longest is Arabic, 2,786 bytes). All 8 open cleanly in the ORM / list view.
- **3** of the 8 (851705, 858069, 854846) have no `TRANS_DATE` in the dump, so `letter_issue_date` falls back to the import date (4 Dec 2026); the other 5 keep their dump date (2023-03-01 / 2023-03-02, and 858381's `0023-03-02` typo straight from Oracle).
- Verified idempotent: a second preview reports **Oracle 330 / ERPNext 333 / matched 330 / missing 0 / in sync** — the `content_key` (patient + visit + note text) and the `MR/…` key both match, so nothing duplicates.
- The 3 rows without a number are **app drafts for patient 858567** (1 Sep 2026: 2 Draft + 1 Cancelled) — they never came from the dump.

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
   - On the UI, **Healthcare Settings → Hide Deduplicate Prescription** hides those child lines on the form. Backend still has them. See *Duplicates in the UI — how prescriptions and Clinical Notes are displayed* for every switch and rule.
4. **HIS-only `PRESCRIP_ID`:** imported with `is_deduplicate = 0`.
5. **IP:** missing admission medicine lines are created (including depot / long-acting). Existing PMOs only grow; headers are not rewritten.
6. Re-run only finds what is still missing.

### Dump vs ERPNext (prescriptions)

| | Oracle dump | ERPNext |
|---|---:|---:|
| OP lines (`PATIENT_VISIT_PRESCRIPTION`) | **164,807** (8 blank `MEDICINE_CD`, **37** blank `VISIT_CD`) | **164,818** lines on OP PMOs = the **164,770** dump rows that have a visit + the **37** visit-less rows + **11** repeats / rows the export no longer holds. All **37** blank-`VISIT_CD` rows are imported (35 of them are in the November export, 2 come from the July export) |
| OP visits with a prescription | **79,305** | **79,307** visit-bound OP PMOs (`visit_cd`; the 2 extra are visits `2796` and `88633`, whose rows came from the July export) + **37** visit-less OP PMOs = **79,344** |
| HIS lines (`PATIENT_VISIT_PRESCRIPTION_HIS`) | **29,547** (1,206 blank `MEDICINE_CD`, **3** blank `VISIT_CD`) | **28,301** lines on HIS PMOs = **27,903** with a medicine + **395** empty lines from the 3 Jul and 6 Nov Excel runs + the **3** visit-less rows. After the next HIS re-run: **28,341** once the 435 short rows are rebuilt |
| HIS visits | **5,871** | **5,871** visit-bound HIS PMOs + **3** visit-less = **5,874** |
| HIS dump lines whose `PRESCRIP_ID` also appears in the OP dump | **27,255** lines / **10,344** `PRESCRIP_ID`s | **889** HIS child lines flagged `is_deduplicate = 1` (re-run to refresh flags) |
| IP medicine lines (`IP_ADMISSION_MEDICINE`) | **88,497** (88,457 with `MEDICINE_NUM`, **40** blank) | **88,497** dump `TRANS_NUM`s present as line `reference_no` — **0 missing** (**88,622** distinct `reference_no`s on non-cancelled prescriptions) |
| IP admissions with medicine | **2,302** | all **2,302** admissions present; **2,266** PMOs carry `written_inpatient_admission` (**86,975** lines), **3,103** PMOs hold IP lines by `reference_no` (**89,340** lines) |
| Patient Medication Order total | — | **90,091** (**90,050** not cancelled, **41** cancelled) |

**Remainders** (OP and HIS verified row by row against the 5 Nov exports that give the dump figures; IP is a source-side count from the 3 Dec Oracle read):

- **OP — nothing is missing.** Every one of the **164,770** dump rows with a `VISIT_CD` has its line (matched on `PRESCRIP_ID`, **0** on the wrong visit). The **8** blank-`MEDICINE_CD` rows each have their (empty) line, and all **37** rows with a blank `VISIT_CD` are stored as visit-less prescriptions (**164,818 = 164,770 + 37 + 11**). ERPNext is **11 lines above** the importable visit rows: **5** are repeat lines of the three `MEDICINE_CD = 0` rows (`PRESCRIP_ID` 54778 and 113847 hold 3 lines each, 169436 2 — a later run appended the same row again; harmless, and rebuilding that visit from the export collapses them) and **6** carry `PRESCRIP_ID`s the November export no longer has (131860, 12215, 153782, 129699, 118126, 118127, written 3–4 Jul from the July export).
- **HIS — 435 rows to re-run; the 3 visit-less rows are already stored.** The reconcile reads `VISIT_CD in (…) and MEDICINE_CD is not null`, so **1,206** blank-`MEDICINE_CD` rows can never become lines (a line without a medicine has no item, no dosage and no template); the **3** blank-`VISIT_CD` rows are imported by the workbook importer as visit-less prescriptions instead of being dropped. **395** empty lines from the 3 Jul and 6 Nov Excel runs are still on HIS PMOs. On the other side **435 rows with a medicine have no line**, all on visits that were imported short (**312** visits, none over) — e.g. visit 98239 −11, 98870 −11, 126029 −10. **28,338** export rows with a medicine − **27,903** ERPNext lines = **435**. A re-run rebuilds each HIS PMO from the source: it writes those 435 and drops the 395 empty lines, so HIS ends at **28,338 + 3 = 28,341** = every export row that names a medicine, plus the 3 rows without a visit; the only remainder is then the **1,206** rows with no medicine. Do not delete HIS duplicates to “fix” counts — hide them with **Hide Deduplicate Prescription**.
- **IP — complete:** every dump `TRANS_NUM` (including the 40 blank-`MEDICINE_NUM` rows) is present as a line `reference_no` (**88,622** distinct `reference_no`s on non-cancelled prescriptions against **88,497** dump rows).

The **−392** headline is the net of those three tables (OP **+11**, HIS **−1,246**, IP **+843**) against a dump of 282,851 rows; the only actionable item is the **HIS 435** (run **Reconcile Prescriptions**).

---

## Duplicates in the UI — how prescriptions and Clinical Notes are displayed

The migration **never deletes** an Oracle row to keep a screen tidy. Duplicates stay in the database and are **collapsed while the screen is built**, so every count in this report is a **stored-row** count while the prescription and note screens show one row per real clinical entry. Each collapse is a **Healthcare Settings** checkbox: untick it and the rows come back, because nothing is written when a switch is toggled. The only collapse with no switch behind it is the blank-prescription-line filter listed as *(always)* below.

### The switches (Healthcare Settings → Data Migration)

| Setting | Field | Live on serene (5 Dec 2026) |
|---|---|---:|
| Hide Deduplicate Prescription | `hide_deduplicate_prescription` | **1** |
| Prioritize Main Prescription over HIS | `prioritize_main_prescription_over_his` | **1** |
| Hide Prescription from HIS | `hide_prescription_from_his` | **0** |
| Hide Duplicate Notes | `hide_duplicate_notes` | **1** |
| Prioritize Visit Date on Visit History | `prioritize_visit_date_on_visit_history` | **1** |
| Hide Notes where Visit History is not linked to Visit Completely | `hide_unlinked_visit_history_notes` | **1** |
| Hide Notes where Reference is VISIT_00_01_HISTORY | `hide_notes_where_reference_is_visit_00_01_history` | **0** |
| Hide Note with No Visit | `hide_note_with_no_visit` | **0** |

All of them are plain `Check` fields in `healthcare_settings.json`; the first one (`hide_note_with_no_visit`) sits just above the **Data Migration** section break, the other seven inside it. They are **display switches only** — no import, patch or background job reads them.

### Prescriptions

**Stored.** Every HIS row is kept (see *Rules* above): a HIS line whose `PRESCRIP_ID` also sits on `PATIENT_VISIT_PRESCRIPTION` carries `is_deduplicate = 1` — live **889** lines on **404** HIS PMOs. Nothing is deleted from a HIS PMO to make it look like the OP one.

**Shown.** `get_medication_orders()` in `healthcare/api/patient_medication_order.py` applies, in this order:

| # | Switch | Rule |
|---|---|---|
| 1 | `prioritize_main_prescription_over_his` | Per visit (key = `visit_cd`, else `patient_encounter`): if the visit has a non-HIS PMO, **every HIS PMO for that visit is dropped**; if the visit has only HIS, **one line per `PRESCRIP_ID`** survives (medicine code / name when the id is blank), the newest `cr_date` winning. A HIS PMO with no visit key is never dropped (the **3** visit-less HIS rows stay visible). Live: **5,738** HIS PMOs / **27,933** lines sit on a visit that already has a main prescription. |
| 2 | `hide_deduplicate_prescription` | Across the loaded lines, keep the newest of each duplicate group: (a) a flagged `is_deduplicate` copy of an OP line — a flagged line is hidden even when its OP twin is outside the loaded set, so a visit never shows the HIS half alone; (b) the same `PRESCRIP_ID` repeated on the same calendar day; (c) the same medicine + same written frequency on the same day under a **new** `PRESCRIP_ID` (a second HIS script). "Newest" = `cr_date` → `trans_date` → `creation` → line name. A parent left with no line is dropped, so no empty shell stays on the visit panel. |
| 3 | `hide_prescription_from_his` | Drops **every** HIS PMO from the list / visit panel. Off on serene, so a HIS script still shows where the visit has no main prescription. |
| — | *(always)* | Lines with no drug name at all (`drug_name`, `medication`, `old_medicine_name` blank or `-`) are never sent: **5,562** stored lines on **4,646** PMOs — **5,302** on `legacy` PMOs (the **395** empty HIS lines from the Excel runs are inside that number) and **260** on other PMOs — and an empty parent disappears with them. |

The same collapse runs in `get_medication_order_by_id()` (opening one prescription) and `get_medication_order_by_inpatient_or_encounter()` (Current Prescription, merged lines). The Desk form applies it visually too: `patient_medication_order.js → apply_deduplicate_prescription_visibility()` calls `hide()` on every grid row with `is_deduplicate = 1` (the row stays in the document — it is only hidden). The React screens (Prescriptions, Patient Visit panel, OP clinical timeline through `_prescriptions_for_patient`) render what the API returns; there is **no** second dedupe in the frontend.

**Worked example — patient 861610** (the patient with the most flagged lines):

| Switch state | Prescriptions (PMO) | Lines |
|---|---:|---:|
| — (stored / nothing hidden) | 18 | 84 |
| only `hide_deduplicate_prescription` | 8 | 17 |
| only `prioritize_main_prescription_over_his` | 11 | 44 |
| only `hide_prescription_from_his` | 11 | 44 |
| **live (all three as set above)** | **8** | **17** |

The switches overlap — a HIS copy can be hidden by 1 *and* 2 — so the columns are not additive.

### Clinical Notes

**Stored.** **305,347** Clinical Notes; **92,444** of them reference `VISIT_00_01_HISTORY`, because Oracle writes the same progress note into a new version row instead of updating the old one.

**Shown.** `_dedupe_progress_notes()` in `healthcare/api/op_clinical_timeline.py` (called by `get_clinical_notes()` in `healthcare/api/clinical_note.py`):

| Switch | Rule |
|---|---|
| `hide_duplicate_notes` | Group by **patient + calendar day**, then union the notes whose text is **equal or nested** (HTML stripped, `\r\n` normalised, runs of spaces / newlines collapsed, lower-cased). One note survives per group, in this order: a **Patient Visit** note → else a **blank-reference** note → else another reference → else the **latest `VISIT_00_01_HISTORY`** copy (`posting_date` → `creation` → `name`). Live floor: **≥ 72,515** rows share their day + text with another row (**29,100** groups); nested text hides more. |
| `prioritize_visit_date_on_visit_history` | A history note linked to a Patient Visit is shown on the **visit date** (time from `CR_DATE` kept) and **one note per visit** survives: the visit's own progress note wins, otherwise the latest history copy. |
| `hide_unlinked_visit_history_notes` | Drops history notes whose `VISIT_00_01_HISTORY` row has no `patient_visit` and no `visit_num` that matches a Patient Visit — live **384** notes. |
| `hide_notes_where_reference_is_visit_00_01_history` | Drops every history-referenced note that has a Patient Visit / blank twin, and keeps only the latest when every copy is history. **Off** on serene. |
| `hide_note_with_no_visit` | Drops OP notes with no visit link at all (unresolved `OPDX-*` rows). **Off** on serene, and OP visit listings keep unlinked notes anyway (`include_notes_without_visit`). |

`get_clinical_note()` (open one note) also applies the visit-date rule, so the drawer shows the same date as the list.

**Totals and paging.** With any of these on, the endpoint loads the filtered set, collapses it, and only then slices `limit` / `offset` — so `total_count` is the **collapsed** count and the pager matches the rows on screen. With all of them off the count is a plain `get_all` count and paging happens in SQL (cheaper); switching one on therefore makes that first query heavier, but it is a per-patient / per-filter scan, never a site-wide pass.

**Worked example — patient 858598** (236 non-blank notes; **63** of them dated 2023-06-14 with just **2** distinct texts):

| Switch state | Notes shown |
|---|---:|
| — (stored / nothing hidden) | 236 |
| only `hide_duplicate_notes` | 54 |
| only `hide_notes_where_reference_is_visit_00_01_history` | 45 |
| only `hide_unlinked_visit_history_notes` | 236 (all his history rows are linked) |
| only `prioritize_visit_date_on_visit_history` | 37 |
| **live (all four as set above)** | **37** |

### Using this when someone reports "missing" data

1. A row hidden by a switch **is still there** — find it in the doctype's List view, or with the SQL below. Opening the PMO in Desk with **Hide Deduplicate Prescription** unticked shows the flagged line.
2. One row is often hidden by **two** switches (a flagged HIS copy on a visit that also has a main Rx), so never add the columns up.
3. Counts on the prescription / note screens are **expected** to be lower than the dump; the tables in this report are SQL counts, so compare those.
4. Re-importing or deleting to "fix" a screen only creates a real duplicate. If a switch hides too much, untick it — no data changes.

Read-only checks (the figures quoted above):

```sql
-- 1) HIS lines the OP table also holds (what Hide Deduplicate Prescription hides)
--    expected: 889 lines on 404 HIS PMOs
select count(*) from `tabInpatient Medication Order Entry` l
  join `tabPatient Medication Order` p on p.name = l.parent
 where p.docstatus < 2 and ifnull(l.is_deduplicate, 0) = 1;

-- 2) HIS prescriptions on a visit that already has a main prescription
--    expected: 5,738 PMOs / 27,933 lines
select count(distinct p.name) from `tabPatient Medication Order` p
 where p.docstatus < 2 and ifnull(p.patient_visit_prescription_his, 0) = 1
   and coalesce(nullif(p.visit_cd, ''), p.patient_encounter) <> ''
   and exists (select 1 from `tabPatient Medication Order` q
                where q.docstatus < 2 and ifnull(q.patient_visit_prescription_his, 0) = 0
                  and coalesce(nullif(q.visit_cd, ''), q.patient_encounter)
                    = coalesce(nullif(p.visit_cd, ''), p.patient_encounter));

-- 3) Clinical Notes sharing day + text with another note (collapse floor)
--    expected: 72,515 extra rows in 29,100 groups
select sum(c - 1) from (
  select count(*) c from `tabClinical Note`
   where docstatus < 2 and ifnull(note, '') <> ''
   group by patient, date(posting_date), md5(note) having c > 1) t;
```

---

## Master / core clinical coverage

| Oracle | Dump | ERPNext | Missing dump keys | Notes |
|---|---:|---:|---|---|
| `PATIENT_INFO_01` → Patient | **18,731** | **18,973** | **0** — the only Oracle number without its own Patient is **861446**, merged into **861448** (same name, CPR `1067620250`); 861446 has no visits, admissions, SRs, PMOs or reports | Live patients after dump |
| `IP_ADMISSION_01` → Inpatient Admission | **2,405** | **2,412** | **0** | Extra live admissions |
| `VISIT_00_01` → Patient Visit | **139,366** | **146,020** | **0** — 138,574 by `case_no`/`name`, **520** via `old_trans_num`, **272** as same patient + same date under another case number | Extra live visits; **1,652** Patient Visits carry `old_trans_num` (**1,087** differ from `name`) |
| `APPOINTMENTS_INFO_01` → Patient Appointment | **150,679** | **150,723** | **0** — the **134** that were absent on 3 Dec (**20** no `APP_DATE`, imported with the `CR_DATE` → `UP_DATE` → today fallback; **114** never processed) were created on 3 Dec | **44** appointments booked in ERPNext after the dump (`642,958–643,001`, 27 Nov – 2 Dec 2026) |
| `USR_00_01` → Oracle User | **329** | **329** | **0** | |
| Clinical notes (OP + history + IP) | large | **305,347** Clinical Note | see Clinical Note button; **33,591 blank notes** in the dump (no text to store) + 373 history repeats; **+27** notes written by staff since the 3 Dec audit | History dump **93,563** (`VISIT_00_01_HISTORY`) |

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
| ERPNext Service Request total | **125,047** |
| Dump keys matched in ERPNext (`legacy_visit_num` + `sr_num`, else `patient_visit` + `sr_num`) | **124,587** |
| Unmatched dump keys | **500** on **185** visits |
| — identical repeat of a line already on the visit (same `SERV_NUM` + amount + `CR_DATE`) | **500** |
| — genuine gap | **0** — visit `858280`, `SR_NUM` 1 `OP-0001` (3 Oct 2026) was created on 3 Dec as `HSR-125162` |
| ERPNext SRs with a blank `sr_num` (not from the dump) | **331** — 228 hospital staff, 51 `mania@beverensoftware.com` tests, 40 `Administrator`, 12 created 3–4 Dec |
| ERPNext SRs on Oracle visits the 5 November export does not contain | **129** — `OP-0093`, patient `861414`, visits `135644–135772` (91 dropped in HIS, 38 dated after the snapshot) |
| ERPNext SRs with a blank patient name or a `None - …` title | **27,516** of **124,716** numbered SRs — their Patient Visit has a blank `patient_name` (fill it, then re-run **Service Request**) |
| SRs carrying `legacy_visit_num` | **97,200** of **125,047** (the rest are the blank-`sr_num` app rows + the 27,516 whose visit has no name yet) |
| Duplicate `(visit, sr_num)` keys | **0** |
| Dump visits remapped via patient+date (`old_trans_num`) | **506** visit numbers |

**Rules:**

- Match by Oracle `VISIT_NUM|SR_NUM` — ERPNext stores the Oracle visit on `legacy_visit_num` (**97,200** SRs after the 3 Dec title pass) and the Oracle serial on `sr_num`; for remapped visits `legacy_visit_num` is blank, so match through the remapped `patient_visit`.
- If `VISIT_NUM` is only on a remapped Patient Visit, link that visit; **update** existing SR (title / patient name); **do not create a second SR**. The 3 Dec run updated 97,212 SRs and created only the one missing `858280` line, so the **500** repeats were **not** re-created (**0** duplicate keys).
- Same service already on the visit → **skip** (duplicate). The **500** rows skipped this way are byte-identical repeats (service + amount + `CR_DATE`); **1,613** legitimate same-visit repeats were imported, so the importer still relies on the `sr_num` match rather than a service-level dedupe.
- Title must be `{patient_name} - {template}` (not `None - OP-…`). The title pass reads `patient_name` — for the **27,516** left it is blank because the **Patient Visit** it reads from is an imported visit with no `patient_name` (see [Follow-up fixes](#3-service-request--service-request)); fill that field and re-run.

### VISIT_00_03 → Lab Test Line

| Grain | Dump | ERPNext (on Oracle visits) | Gap |
|---|---:|---:|---|
| Rows | 34,743 | 35,341 Lab Test Lines | 122 dump rows are repeats of another `visit\|group\|sub`; ERPNext also holds **112** keys the dump does not |
| Distinct `visit\|group\|sub` keys | 34,621 | 34,718 keys | **15** dump keys (34,606 matched) |
| Visits with a coded lab row | 3,084 | 3,084 visits carry lines | **0** visits with no lab line at all |

- **How the key is built:** the Oracle visit is read from `patient_visit.case_no`, the Patient Visit **name**, `patient_visit.old_trans_num` **and** `Lab Test.legacy_visit_num`. The last alias is the one that matters here — without it **61** keys look missing.
- **14 keys are blank `LAB_GROUP_NUM` + `LAB_SUB_NUM`** (14 rows on 14 visits, [listed below](#point-4-blank--skip-examples-kept-for-audit)) — skipped at import by `_parse_sheet_rows` / `prepare_lab_test_row` (`not lab_group and not lab_sub` → `None`): no code means no `Lab Test Template`, no item and no line. **7** of those 14 visits still carry `LAB_00_04` result lines, i.e. only the blank billing row is absent.
- **1 key is a re-priced line, not a lost one:** visit **85907**, `sr_num` 1 — `VISIT_00_03` says `LAB-045`/`LAB-045-001` (12.00) while `LAB_00_04` recorded `LAB-024`/`LAB-024-001` for `LAB/2022/01145`; that test has **3** lines (`LAB-024-001`, `LAB-023-001`, `LAB-025-001`) and all 3 are in ERPNext. Do **not** re-import for it: the *Lab Test (Visit)* importer keys on `visit::sr_num`, would find `LAB/2022/01145` and **replace** its 3 lines with this single row.
- **63 Lab Tests carried no `patient_visit`; 62 are now linked** — the importer had stored the Oracle visit on `legacy_visit_num` only (`lab_test_legacy_import.py:341`, written when the Patient Visit did not exist yet). They hold **623** lines on **61** dump visits, and their `sr_num` values **occupy `visit::sr_num`** for **61** dump rows — that is exactly why the create-missing job skips those rows: its id test is `visit::sr_num` while its content test only reads `patient_visit` (`op_visit_line_reconcile._lab_test_sets`). They also never showed on a Patient Visit form. The **Lab Tests without visit** button linked **49** of them by Oracle visit number (`name`/`case_no` — 36 — or `old_trans_num` — 19, union 49) and **13** more by the identity fallback (same patient + same lab test date, rejecting a different Oracle series or a visit whose `old_trans_num` is already claimed), stamping those 13 desk visits with the Oracle number. **1** is left: `LAB/2026/01249`, Oracle visit **857904**, patient **859775**, 2026-09-26, where the patient has **two** Lab Visits (`1003635`, `1003636`).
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
| ERPNext Session Schedule total | **4,842** (**475** extra) |

### VISIT_DIAGNOSES_01 → Medical Diagnosis Entry

| | Count |
|---|---:|
| Dump | **8,294** (7,833 coded + **461** blank code) |
| In ERPNext | **8,294** dump keys — **8,313** rows carry a `VD01/…` key (**19** extra live rows) |
| ERPNext MDE total | **8,406** (**89** older `IP_ADMISSION_DIAGNOSES` rows not keyed `VD01/…`) |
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
| ERPNext dump coverage | **330** — **322** numbered rows + the **8** blank ones re-created (`MR/{patient}/0/-`) |
| ERPNext total | **333** (**322** numbered dump rows + **8** restored + **3** app drafts for patient `858567`) |
| Missing | **0** |

The 8 blank-`TRANS_NUM` rows were imported on 3 Dec as `IPMR-2026-06653` … `IPMR-2026-06660` (`transaction_no = MR/{patient}/0/-`, `visit_no` empty) and had **disappeared from the site by 4 Dec**; the button was re-run on 4 Dec 2026 and re-created them as **`IPMR-2026-06652` … `IPMR-2026-06659`** with their full note text. A blank number cannot be matched, so they are created with the synthetic `MR/{patient}/{visit}/-` key and matched afterwards on `content_key` (patient + visit + note text) — the second preview reports **matched 330 / missing 0**. The 3 numbered-less reports that also remain are app drafts for patient **858567** (1 Sep 2026).

---

## Register buttons — one doctype each (no catch-all)

Every button below targets **one** ERPNext doctype. Lab Tests, Observations, Vital Signs, Physical Examination, the IP charts, the registers and the document jobs are **separate buttons with separate tables** — none of them is a shared “other tables” import, so a gap on one doctype never hides a gap on another. The numbers are the same **Dump → ERPNext** counts as the button table above (4 Dec 2026); this table repeats them next to the match rule each button uses.

| Button | Target doctype | Dump → ERPNext | Match / skip rule |
|---|---|---|---|
| Lab Tests | Lab Test (+ Lab Test Line) | 13,485 → 15,790 | `LAB_00_03` header + `LAB_00_04` results; creates missing orders, fills blanks (test name, result table, remarks, cost centre), merges app-created copies of the same order |
| Prescriptions without visit | Patient Medication Order (blank `visit_cd`) | 40 → 40 | `PATIENT_VISIT_PRESCRIPTION` / `…_HIS` rows with a blank `VISIT_CD`; matched on patient + prescription date / `PRESCRIP_ID` / medicine, never on `visit_cd`; creates only, never cancels |
| Lab Tests without visit | Lab Test (link only) | 63 → 62 | fills the empty `patient_visit` from `legacy_visit_num`: exact Oracle visit number first, else the same patient + lab test date, rejecting a different Oracle series or an `old_trans_num` already claimed |
| Observations | Observation | 1,165 → 1,165 | `IP_OBSERVATION_LEVEL`; creates missing orders, fills blanks, merges duplicate copies of the same order |
| Vital Signs | Vital Signs | 98,257 → 100,705 | `IP_PATIENT_VITALS`; a row whose date **and** readings already exist on the admission is skipped (double entry after ~2 Jul) |
| Physical Examination | Physical Examination | 2,118 → 2,125 | `IP_ADMISSION_PHY_EXAM`; same date + same exam content on the admission is skipped |
| IP Grooming Chart | IP Grooming Chart | 36,796 → 37,298 | `IP_GROOMING_CHART` by `TRANS_NUM` |
| IP Mental State | Mental State | 75,041 → 78,028 | `IP_MENTAL_STATE` by `TRANS_NO` |
| IP Admission Transfer | Transfer Admission Event | 120 → 121 | `IP_ADMISSION_TRANSFER` by `TRANS_NUM` |
| Morse Fall Scale | Morse Fall Scale | 681 → 684 | `MORSE_FALL_SCALE_01` by `TRANS_NUM` |
| Patient Assessment | Patient Assessment | 1,245 → 1,276 | `IP_PATIENT_ASSESSMENT`; one assessment per admission (latest `TRANS_NUM`) |
| Medicine Given | Medicine Given | 143,496 → 145,220 | `IP_ADMISSION_MEDICINE_SHEET` + `IP_ADMISSION_MEDICINE_SHEET_23`, only `GIVEN_YN = Y`; `_23` rows tick the `_23` checkbox |
| Nursing Notes | Main Nursing Note | 430,276 → 433,765 | `IP_NURSING` by `TRANS_NUM`; a trans number owned by another admission becomes `<trans>-N` |
| Warning Messages | Warning Message | 573 → 1,974 | `PATIENT_WARNING_MESSAGES` by number; a number owned by an app record becomes `<num>-W` |
| Allergies | Warning Message (`is_allergy = 1`) | 1,260 → 1,369 | free text from `PATIENT_INFO_01.ALLERGIES_HISTORY` and `VISIT_00_01.VISIT_ALLERGIES_HISTORY`; same words already on a warning are skipped, blank `Patient.allergies` is filled |
| Visit History | `VISIT_00_01_HISTORY` (staging doctype) | 93,563 → 93,563 | `VISIT_00_01_HISTORY` by visit number + CR date |
| Patient History | Patient History | 2,382 → 2,392 | `IP_ADMISSION_02`; created only for admissions that still have no equivalent history |
| Discharge | Discharge | 2,373 → 2,397 | discharged rows of `IP_ADMISSION_01`; existing discharges are never overwritten |
| Appointments | Patient Appointment | 150,679 → 150,723 | `APPOINTMENTS_INFO_01` by `APP_NUM` = `trans_no` (the doctype is named by it); 150,679 dump numbers present, 44 booked in ERPNext |
| ECT Details | ECT Details | 3,115 → 3,117 | `ECT_00_01` + `ECT_00_02`; same date / same measure on the admission is skipped |
| Session Schedule | Session Schedule | 4,367 → 4,842 | `VISIT_00_05`; same date + same content on the visit is skipped |
| Insurance Register | Insurance Patient Register | 575 → 577 | `INSURANCE_00_01` header patients marked insured (TRICARE) and given a register when they have none |
| Insurance Claims | Insurance Claim | 843 → 845 | `INSURANCE_00_01` + `INSURANCE_00_02` by `TRANS_NUM` |
| Legacy Sales / Pharmacy Dispensed | Legacy Sales Transactions (+ item lines) | 117,158 → 118,121 | `INV_00_01` + `INV_00_02`, `TRANS_SOURCE` IP / OP only (EMP staff purchases and Rose retail excluded); amount `NET_BILL_AMOUNT`, quantity `ITEM_SMALL_QTY` |
| CPR and Signatures | Patient images / signature rows | — → 4,710 photos | file name starts with the patient file number: `SIGN` → signature, `CPR FRONT` / `CPR BACK` → `cprigama_front_photo` / `cprigama_back_photo`; an image already on the patient is skipped |
| Patient Documents | Legacy Visit Document | — → 4,781 | every PDF in the nested folder; `manifest_final.csv` supplies the patient file number; old OCR Legacy Visit Documents are deleted first |
| Cleanup IP Admission | Inpatient Admission (update only) | — → update only | restores branch / admission date / admission time from `IP_ADMISSION_01`; `admitted_datetime` is never changed and no document is created |

---

## Overall checklist

### Prescriptions & medicines

- [x] OP `PATIENT_VISIT_PRESCRIPTION` → OP PMOs (**79,307** visits / **164,818** lines, incl. the **37** visit-less prescriptions)
- [x] HIS `PATIENT_VISIT_PRESCRIPTION_HIS` → HIS PMOs (**5,871** visits / **28,301** lines, incl. the **3** visit-less prescriptions); duplicates kept + `is_deduplicate` + UI hide setting (*see Duplicates in the UI*)
- [x] IP `IP_ADMISSION_MEDICINE` → IP PMOs (**2,302** admissions / **88,497** lines; every dump `TRANS_NUM` matched by line `reference_no` — **88,622** distinct numbers)
- [x] Prescriptions without a visit → **40** PMOs / **40** lines (**37** OP + **3** HIS) via **Prescriptions without visit**
- [x] Long acting `VISIT_00_04` → Give Out (**3,934** distinct `TRANS_NUM` of **3,935**; skip empty `4161`; all 8 cancellations kept)

### Visits & services

- [x] Patients `PATIENT_INFO_01` → Patient (**18,973** vs **18,731** dump; **+242** = direct ERPNext registrations, 861446 merged into 861448)
- [x] IP Admission `IP_ADMISSION_01` → Inpatient Admission (ERPNext ≥ dump)
- [x] OP Visit `VISIT_00_01` → Patient Visit (**146,020** vs **139,366** dump; **+6,654** = **5,035** `Daily Auto Visit` queue rows + **2,327** staff visits — **0** double imports, `case_no` unique)
- [x] `VISIT_00_02` Service Request (**124,587** of **125,087** dump keys matched; **500** left, all byte-identical repeats of a line already on the visit — the **1** genuine gap (`858280` `SR_NUM` 1 `OP-0001`) is now `HSR-125162`; **+460** ERPNext-only SRs = **331** blank `sr_num` + **129** on visits the 5 Nov export no longer has; **97,200** SRs carry `legacy_visit_num`, **0** duplicate keys)
- [x] `VISIT_00_03` Lab lines (**34,606** of **34,621** dump `visit\|group\|sub` keys; **15** left — 14 blank group/sub + 1 re-priced row on visit `85907`, where `LAB_00_04` recorded `LAB-024-001` on the same `sr_num`)
- [x] Lab Tests without visit: **62** of **63** legacy labs now show their Patient Visit (**49** by Oracle visit number + **13** by patient + lab date), **13** desk visits stamped with `old_trans_num`
- [x] `VISIT_00_05` Session Schedule (**4,367**/4,367)
- [x] `VISIT_DIAGNOSES_01` Medical Diagnosis Entry (**8,294**/8,294 dump keys)
- [x] `VISIT_COMPLAIN_01` (**106**/106)
- [x] `VISIT_POSITIVE_FINDING_01` (**117**/117)
- [x] `PATIENT_MEDICAL_REPORT_01` (**888**/888)
- [x] Patient Appointment `APPOINTMENTS_INFO_01` (**150,723** = **150,679** dump + **44**; **0** dump `APP_NUM` missing)
- [x] `MEDICAL_REPORT` IP Medical Report (**330** of **330**; the **8** blank-`TRANS_NUM` rows removed after 3 Dec were re-created on 4 Dec as `IPMR-2026-06652`…`06659` — second preview: matched **330**, missing **0**)

### Still watch / re-run if needed

- [ ] Service Request titles — **accepted, left as-is (4 Dec)**: **27,516** of **124,716** numbered SRs read `None - …` because the **Patient Visit** they hang on has a blank `patient_name` (**138,658** of **146,020** visits were written by the batch `VISIT_00_01` SQL import, which never fills `fetch_from: patient.patient_name`). Every SR and every line is present, so this is a cosmetic title only and **no backfill / rename is planned**. (If it is ever wanted: fill `patient_name` from `Patient.patient_name`, then run **Service Request** once — it updates in place, 97,212 updated on 3 Dec with **0** duplicate keys.)
- [ ] Prescription line remainders — **OP 0 missing** (all **37** blank-`VISIT_CD` rows are now imported; ERPNext is **11 lines above** the visit rows: 5 repeats of 3 `MEDICINE_CD = 0` rows + 6 ids the November export no longer holds); **HIS 435** rows that have a medicine and no line, on **312** short visits (the 1,206 blank `MEDICINE_CD` rows can never import; the **3** blank `VISIT_CD` rows are imported; the **395** empty lines from the 3 Jul / 6 Nov Excel runs are rebuilt away); IP **0** → **Reconcile Prescriptions**
- [ ] Lab: **1** Lab Test is still without a visit — `LAB/2026/01249` (Oracle visit **857904**, patient **859775**, 2026-09-26) has **two** Lab Visits that day (`1003635`, `1003636`, created 40 s apart), so the link needs a human decision. Re-running *Lab Test (Visit)* adds nothing (a replay of the create-missing scan reproduces exactly the **2,298** tests it already created on 2 Dec), and no dump lab row is left to create — the only unpresent key is visit `85907` `LAB-045-001`, which `LAB_00_04` recorded as `LAB-024-001`
- [x] IP Medical Report: the **8** blank-`TRANS_NUM` dump rows that disappeared after 3 Dec (`IPMR-2026-06653`…`06660`) were **re-created on 4 Dec** (`IPMR-2026-06652`…`06659`, `transaction_no = MR/{patient}/0/-`, full note text) — second preview: Oracle **330** / ERPNext **333** / matched **330** / missing **0** / in sync
- [x] Appointments: the **134** dump `APP_NUM`s that were absent were created on 3 Dec with **Appointments (Excel)** (114 dated + 20 dateless on `CR_DATE` → `UP_DATE` → today), so ERPNext ended at **150,723** with **0** `APP_NUM` missing
- [x] These buttons were counted **one doctype at a time** (no combined “other tables” line) on 4 Dec 2026 — dump → ERPNext:

  - [x] **Lab Tests** `LAB_00_03` **13,485** headers + `LAB_00_04` **137,537** result lines → **15,790** `is_legacy_import` Lab Tests (**16,204** total) — separate from **Lab Test (Visit)** (`VISIT_00_03`)
  - [x] **Observations** `IP_OBSERVATION_LEVEL` **1,165** → **1,165**
  - [x] **Vital Signs** `IP_PATIENT_VITALS` **98,257** → **100,705** (+2,448)
  - [x] **Physical Examination** `IP_ADMISSION_PHY_EXAM` **2,118** → **2,125** (+7)
  - [x] **IP Grooming Chart** `IP_GROOMING_CHART` **36,796** → **37,298** (+502)
  - [x] **IP Mental State** `IP_MENTAL_STATE` **75,041** → **78,028** (+2,987)
  - [x] **IP Admission Transfer** `IP_ADMISSION_TRANSFER` **120** → **121** (+1)
  - [x] **Morse Fall Scale** `MORSE_FALL_SCALE_01` **681** → **684** (+3)
  - [x] **Patient Assessment** `IP_PATIENT_ASSESSMENT` **1,245** admissions (**1,256** rows) → **1,276** (+31)
  - [x] **Medicine Given** `IP_ADMISSION_MEDICINE_SHEET` **142,775** + `_23` **721** given rows → **145,220** (+1,724)
  - [x] **Nursing Notes** `IP_NURSING` **430,276** → **433,765** (+3,489)
  - [x] **Warning Messages** `PATIENT_WARNING_MESSAGES` **573** → **1,974** (**605** non-allergy + **1,369** allergy)
  - [x] **Allergies** `PATIENT_INFO_01.ALLERGIES_HISTORY` **1,260** patients + `VISIT_00_01` **1** visit → **1,369** allergy warnings (+109)
  - [x] **Patient History** `IP_ADMISSION_02` **2,382** admissions (**44,861** rows) → **2,392** (+10)
  - [x] **Discharge** `IP_ADMISSION_01` discharged (`ADMISION_STATUS` 2) **2,373** → **2,397** (+24)
  - [x] **ECT Details** `ECT_00_01` **3,115** + `ECT_00_02` **91** lines → **3,117** (+2)
  - [x] **Insurance Register** `INSURANCE_00_01` **575** distinct patients → **577** registers (+2)
  - [x] **Insurance Claims** `INSURANCE_00_01` **843** headers + `INSURANCE_00_02` **2,127** lines → **845** (+2)
  - [x] **Legacy Sales / Pharmacy Dispensed** `INV_00_01` IP/OP **117,158** + `INV_00_02` **860,563** lines → **118,121** (+963)
  - [x] **Patient Appointment** `APPOINTMENTS_INFO_01` **150,679** → **150,723** (+44, **0** missing)

  These are **count comparisons** (dump vs documents in the target doctype). Four buttons still sit below the dump, and each is explained in *Reading the numbers* above — none of them is a lost row: Clinical Notes (−33,937 = **33,591 blank notes** + 373 history repeats), Reconcile Prescriptions (−392 = OP +11 / HIS −1,246 / IP +843), Lab Test (Visit) (−15 = 14 blank codes + 1 re-priced `LAB-045` → `LAB-024` line) and Service Request (−40 = −500 byte-identical repeats, +460 ERPNext-only). **IP Medical Report is no longer negative**: it read −5 at the 4 Dec re-count and is **+3** now that the **8** blank-`TRANS_NUM` reports were re-created (330 dump → 333 ERPNext); the only open item there is cosmetic (the **27,516** `None - …` SR titles, left as-is by choice).

---

## Operator notes

1. Prefer **live Oracle** on serene when Docker `oracle-free` is the dump. Excel is for offline / another site.
   - **Check this first:** when the Docker daemon is not running, SQL\*Plus never starts and every Oracle query returns **0 rows** instead of an error, so a reconcile looks like "nothing missing". The 4 Dec IP Medical Report re-run was therefore fed the uploaded `/files/MEDICAL_REPORT.xlsx` (330 rows) and reported Oracle 330 / matched 330 / created 8.
2. **Never** switch Desktop Settings to fix missing icons; Healthcare is seeded for both Apps and Desktop Icons.
3. RQ worker circular imports: Healthcare `before_job` sets language; long imports use SQL where ORM unpickling fails.
4. After deleting test Service Requests, re-scan uses `legacy_visit_num` + remapped visit so missing rows reappear; update path fixes titles without duplicates.

---

## Point 4 blank / skip examples (kept for audit)

**Visit Complain blank `CODE_NUM` (4 rows, imported with blank `code_num`):** visits 60241, 45877, 53829, 66243 (the last one only has free text “feeling down,  bored, disturbed sleep”).

**IP Medical Report blank `TRANS_NUM`:** patients 184740, 851705, 854846, 857938, 858069, 858187, 858336, 858381 → `MR/{patient}/0/-`. They were imported on 3 Dec (`IPMR-2026-06653`…`06660`), had disappeared by 4 Dec, and were **re-created on 4 Dec** as `IPMR-2026-06652`…`06659` (see *Follow-up fixes* §5).

**Lab blank group/sub (14 rows on 14 visits; skipped at import):** 102338, 104775, 46188, 47560, 48127, 48753, 49019, 52104, 56807, 57277, 57983, 73333, 859338, 86132. Seven of them (**104775**, **47560**, **49019**, **52104**, **56807**, **57277**, **57983**) still carry `LAB_00_04` result lines, so only the blank billing row is absent; the other seven (**102338**, **46188**, **48127**, **48753**, **73333**, **859338**, **86132**) have no lab line at all.

**Lab re-priced line (1 key):** visit **85907** `sr_num` 1 — `VISIT_00_03` `LAB-045`/`LAB-045-001` 12.00 vs `LAB_00_04` `LAB-024`/`LAB-024-001` 12.00 on `LAB/2022/01145` (dated 3 Sep 2022, `STA_FLG` 2, “Auto Entry From Visit”); ERPNext keeps the three lines that exist (`LAB-024-001`, `LAB-023-001`, `LAB-025-001`).

**Long acting skip:** `TRANS_NUM` **4161** (empty medication). The other 7 blank-medication rows (2087, 2492, 3018, 3021, 3342, 3377, 3782) were imported; 3342 is flagged cancelled. `TRANS_NUM` **3370** is not blank — its `MEDICATION` text is literally “System error” and was imported as text.
