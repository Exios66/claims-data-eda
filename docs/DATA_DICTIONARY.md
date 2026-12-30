# Data dictionary

Six tables, exported as Parquet to `data/parquet/`. A test compares this page with the real columns, so it cannot
fall behind.

Every table except `fct_claim_code` carries `source_file` (the CMS CSV) and `source_line` (the physical line in that
file, where the header is line 1). Codes join to their claim by `claim_key`.

## dim_beneficiary

One row per beneficiary, taken from the first yearly summary the person appears in.

| Column | Meaning |
| --- | --- |
| `bene_id` | CMS synthetic beneficiary ID (`DESYNPUF_ID`). Primary key |
| `birth_date` | Date of birth |
| `death_date` | First recorded date of death in any year; empty if none |
| `sex` | `M` or `F` |
| `race` | `White`, `Black`, `Other` or `Hispanic`, the only groups CMS publishes here |
| `state_code`, `state` | SSA state code and its postal abbreviation. SSA codes are not FIPS codes |
| `county_code` | SSA county code |
| `first_summary_year`, `last_summary_year` | Range of yearly summaries for this person |
| `source_file`, `source_line` | Origin of the row |

## fct_beneficiary_year

One row per beneficiary per summary year. Use this table's row count as the denominator for yearly rates: 1,814 people
drop out after 2008 and 1,784 after 2009.

| Column | Meaning |
| --- | --- |
| `bene_id`, `summary_year` | Primary key |
| `part_a_months`, `part_b_months`, `part_d_months` | Months of coverage under each part |
| `hmo_months` | Months in a managed-care plan |
| `has_esrd` | End-stage renal disease |
| `cc_alzheimers`, `cc_heart_failure`, `cc_kidney_disease`, `cc_cancer`, `cc_copd`, `cc_depression`, `cc_diabetes`, `cc_ischemic_heart`, `cc_osteoporosis`, `cc_arthritis`, `cc_stroke` | CMS chronic-condition flags for the year |
| `inpatient_medicare_amt`, `inpatient_beneficiary_amt`, `inpatient_primary_payer_amt` | Annual inpatient dollars by who paid |
| `outpatient_medicare_amt`, `outpatient_beneficiary_amt`, `outpatient_primary_payer_amt` | The same for outpatient |
| `carrier_medicare_amt`, `carrier_beneficiary_amt`, `carrier_primary_payer_amt` | The same for physician claims |
| `source_file`, `source_line` | Origin of the row |

## fct_claim

One row per inpatient or outpatient bill segment, or per physician (carrier) claim.

| Column | Meaning |
| --- | --- |
| `claim_key` | `inpatient:<claim>:<segment>`, `outpatient:<claim>:<segment>` or `carrier:<claim>`. Primary key |
| `claim_type` | `inpatient`, `outpatient` or `carrier` |
| `bene_id` | Joins to `dim_beneficiary` |
| `claim_id`, `segment` | CMS claim number and bill segment |
| `from_date`, `thru_date` | First and last day of service |
| `admission_date`, `discharge_date` | Inpatient only |
| `payment_amt` | Medicare payment. For carrier claims, the sum of the lines, because the source has no claim total |
| `primary_payer_amt`, `deductible_amt`, `coinsurance_amt`, `blood_deductible_amt` | Other shares of the bill |
| `provider_number` | Facility number (inpatient and outpatient) |
| `drg_code` | Diagnosis-related group (inpatient) |
| `covered_days` | Medicare-covered days (inpatient) |
| `admitting_diagnosis` | ICD-9 code at admission |
| `provider_npis` | Distinct provider identifiers in source order |
| `line_count` | Populated lines (carrier) |
| `adjudication_status` | Carrier: `approved`, `partial` or `denied`. Facility: `not_reported`. See the rule below |
| `service_year` | Year of `from_date` |
| `source_file`, `source_line` | Origin of the row |

**Adjudication rule.** A line is denied when its processing code means denial (`B`, `C`, `D`, `N` or `P`) *and* nothing
was paid. A claim is `denied` when every line is denied, `partial` when some are, and `approved` otherwise.

## fct_claim_line

One row per populated service line on a carrier claim. The source stores up to 13 lines side by side in one row.

| Column | Meaning |
| --- | --- |
| `claim_key`, `line_number` | Primary key |
| `provider_npi` | Performing provider |
| `hcpcs_code` | Service billed |
| `diagnosis_code` | ICD-9 diagnosis for the line |
| `adjudication_code` | CMS line processing indicator, as published |
| `adjudication_category` | `allowed`, `denied`, `secondary_payer` or `administrative`; empty for the six undocumented codes |
| `payment_amt`, `allowed_amt`, `coinsurance_amt`, `deductible_amt`, `primary_payer_amt` | Line dollars |
| `source_file`, `source_line` | Origin of the row |

## fct_claim_code

One row per populated code slot.

| Column | Meaning |
| --- | --- |
| `claim_key` | Joins to `fct_claim` |
| `claim_type` | Copied from the claim |
| `code_type` | `diagnosis`, `procedure` or `hcpcs` (facility claims; carrier services are in `fct_claim_line`) |
| `position` | Source slot number. Diagnosis 1 is the principal diagnosis |
| `code` | The code as published. About a third of `procedure` values are misplaced diagnosis codes |

## fct_drug_fill

One row per Part D prescription drug event.

| Column | Meaning |
| --- | --- |
| `claim_key` | `pde:<fill>`. Primary key |
| `bene_id` | Joins to `dim_beneficiary` |
| `fill_id` | CMS event number |
| `service_date`, `service_year` | Date filled |
| `ndc` | 11-digit drug code, or `OTHER` on 23 rows |
| `quantity`, `days_supply` | Amount dispensed |
| `patient_pay_amt` | Paid by the patient |
| `total_cost_amt` | Gross drug cost, not the Medicare payment |
| `source_file`, `source_line` | Origin of the row |
