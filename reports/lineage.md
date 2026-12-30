# Lineage

Every modelled row keeps the name of its source file and its physical line number. `claims-pipeline trace <claim_key>` prints the untouched source line behind any claim or drug fill.

## Sources

The build refuses any archive whose SHA-256 is not the one below.

| File | Rows | Archive SHA-256 |
| --- | ---: | --- |
| DE1_0_2008_Beneficiary_Summary_File_Sample_1.csv | 116,352 | `2b0c9cbfb07a6eb46d5f96472c0891275a390b686c3fa34daae8d3e53d70b18b` |
| DE1_0_2009_Beneficiary_Summary_File_Sample_1.csv | 114,538 | `dff1853368d8279cd60efabd067ad518decd5f200475134e0b4d0408880bb379` |
| DE1_0_2010_Beneficiary_Summary_File_Sample_1.csv | 112,754 | `b28b8ac7ecc2ba2fb3138dbba74dd41a183a34d0322c0492f7a87a8e7dc1fdff` |
| DE1_0_2008_to_2010_Inpatient_Claims_Sample_1.csv | 66,773 | `ac25124184d22863aff538607097d2d0c880d19f7d58f882f9d31129c492d893` |
| DE1_0_2008_to_2010_Outpatient_Claims_Sample_1.csv | 790,790 | `7c94a94c8c676511d0bbea2dae3e6511980bdb8e44003285a0619a7ef38f9495` |
| DE1_0_2008_to_2010_Carrier_Claims_Sample_1A.csv | 2,370,667 | `4b4038b5f6cd9c524fa3a655a3f467aef01af56c3cae0f08902a35a9945bed97` |
| DE1_0_2008_to_2010_Carrier_Claims_Sample_1B.csv | 2,370,668 | `99149d9d40e3a1556264be87a26909f829f283366293798aab81b88e2a0f3acd` |
| DE1_0_2008_to_2010_Prescription_Drug_Events_Sample_1.csv | 5,552,421 | `69f704c8d462996a24ff2b6946c420128ac6adf862375e0d9f35eddc835ff0ac` |

## Tables

The fingerprint covers every value in the table and ignores row order. Two builds that agree on it hold the same data.

| Table | One row per | Rows | Fingerprint |
| --- | --- | ---: | --- |
| `dim_beneficiary` | beneficiary | 116,352 | `2210eaab96744cf0` |
| `fct_beneficiary_year` | beneficiary per summary year | 343,644 | `0a3fcc61646fe65f` |
| `fct_claim_line` | populated service line on a carrier (physician) claim | 9,389,003 | `1bb6236b3154e184` |
| `fct_claim` | inpatient or outpatient bill segment, or per carrier claim | 5,598,898 | `f89c4237d3d8ec1c` |
| `fct_claim_code` | populated code slot on a claim | 16,603,790 | `363f474ade38e5b1` |
| `fct_drug_fill` | prescription drug event | 5,552,421 | `e757826eefce86fd` |

Built with DuckDB 2.0.1 and pipeline 1.0.0.

## Dependencies

```mermaid
flowchart LR
    raw_beneficiary --> dim_beneficiary
    ref_state --> dim_beneficiary
    ref_race --> dim_beneficiary
    raw_beneficiary --> fct_beneficiary_year
    raw_carrier --> fct_claim_line
    ref_adjudication_code --> fct_claim_line
    raw_inpatient --> fct_claim
    raw_outpatient --> fct_claim
    raw_carrier --> fct_claim
    fct_claim_line --> fct_claim
    raw_inpatient --> fct_claim_code
    raw_outpatient --> fct_claim_code
    raw_carrier --> fct_claim_code
    raw_prescription --> fct_drug_fill
```
