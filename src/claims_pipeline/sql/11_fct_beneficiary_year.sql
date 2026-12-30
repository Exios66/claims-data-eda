-- model: fct_beneficiary_year
-- grain: one row per beneficiary per summary year
-- depends: raw_beneficiary
-- description: Coverage months, chronic-condition flags and annual payment rollups as CMS published them.
SELECT
    DESYNPUF_ID AS bene_id,
    CAST(summary_year AS INTEGER) AS summary_year,
    whole(BENE_HI_CVRAGE_TOT_MONS) AS part_a_months,
    whole(BENE_SMI_CVRAGE_TOT_MONS) AS part_b_months,
    whole(BENE_HMO_CVRAGE_TOT_MONS) AS hmo_months,
    whole(PLAN_CVRG_MOS_NUM) AS part_d_months,
    clean(BENE_ESRD_IND) = 'Y' AS has_esrd,
    flag(SP_ALZHDMTA) AS cc_alzheimers,
    flag(SP_CHF) AS cc_heart_failure,
    flag(SP_CHRNKIDN) AS cc_kidney_disease,
    flag(SP_CNCR) AS cc_cancer,
    flag(SP_COPD) AS cc_copd,
    flag(SP_DEPRESSN) AS cc_depression,
    flag(SP_DIABETES) AS cc_diabetes,
    flag(SP_ISCHMCHT) AS cc_ischemic_heart,
    flag(SP_OSTEOPRS) AS cc_osteoporosis,
    flag(SP_RA_OA) AS cc_arthritis,
    flag(SP_STRKETIA) AS cc_stroke,
    amount(MEDREIMB_IP) AS inpatient_medicare_amt,
    amount(BENRES_IP) AS inpatient_beneficiary_amt,
    amount(PPPYMT_IP) AS inpatient_primary_payer_amt,
    amount(MEDREIMB_OP) AS outpatient_medicare_amt,
    amount(BENRES_OP) AS outpatient_beneficiary_amt,
    amount(PPPYMT_OP) AS outpatient_primary_payer_amt,
    amount(MEDREIMB_CAR) AS carrier_medicare_amt,
    amount(BENRES_CAR) AS carrier_beneficiary_amt,
    amount(PPPYMT_CAR) AS carrier_primary_payer_amt,
    source_file,
    source_line
FROM raw_beneficiary
