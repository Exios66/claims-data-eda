-- model: fct_claim
-- grain: one row per inpatient or outpatient bill segment, or per carrier claim
-- depends: raw_inpatient, raw_outpatient, raw_carrier, fct_claim_line
-- description: Medical claims in one shape. Carrier money exists only on lines, so carrier amounts are line sums.
-- adjudication_status is 'denied' only when every line carries a denial code AND nothing was paid;
-- 'partial' when some lines were denied and unpaid. Facility files have no adjudication field: 'not_reported'.
WITH line_totals AS (
    SELECT
        claim_key,
        count(*) AS line_count,
        count(*) FILTER (WHERE adjudication_category = 'denied' AND payment_amt = 0) AS denied_lines,
        sum(payment_amt) AS payment_amt,
        sum(primary_payer_amt) AS primary_payer_amt,
        sum(deductible_amt) AS deductible_amt,
        sum(coinsurance_amt) AS coinsurance_amt
    FROM fct_claim_line
    GROUP BY claim_key
),
facility AS (
    SELECT
        'inpatient:' || CLM_ID || ':' || clean(SEGMENT) AS claim_key,
        'inpatient' AS claim_type,
        DESYNPUF_ID AS bene_id, CLM_ID AS claim_id, whole(SEGMENT) AS segment,
        ymd(CLM_FROM_DT) AS from_date, ymd(CLM_THRU_DT) AS thru_date,
        ymd(CLM_ADMSN_DT) AS admission_date, ymd(NCH_BENE_DSCHRG_DT) AS discharge_date,
        amount(CLM_PMT_AMT) AS payment_amt,
        amount(NCH_PRMRY_PYR_CLM_PD_AMT) AS primary_payer_amt,
        amount(NCH_BENE_IP_DDCTBL_AMT) AS deductible_amt,
        amount(NCH_BENE_PTA_COINSRNC_LBLTY_AM) AS coinsurance_amt,
        amount(NCH_BENE_BLOOD_DDCTBL_LBLTY_AM) AS blood_deductible_amt,
        clean(PRVDR_NUM) AS provider_number,
        [clean(AT_PHYSN_NPI), clean(OP_PHYSN_NPI), clean(OT_PHYSN_NPI)] AS npis,
        clean(CLM_DRG_CD) AS drg_code,
        whole(CLM_UTLZTN_DAY_CNT) AS covered_days,
        clean(ADMTNG_ICD9_DGNS_CD) AS admitting_diagnosis,
        source_file, source_line
    FROM raw_inpatient
    UNION ALL
    SELECT
        'outpatient:' || CLM_ID || ':' || clean(SEGMENT),
        'outpatient',
        DESYNPUF_ID, CLM_ID, whole(SEGMENT),
        ymd(CLM_FROM_DT), ymd(CLM_THRU_DT), NULL, NULL,
        amount(CLM_PMT_AMT), amount(NCH_PRMRY_PYR_CLM_PD_AMT),
        amount(NCH_BENE_PTB_DDCTBL_AMT), amount(NCH_BENE_PTB_COINSRNC_AMT),
        amount(NCH_BENE_BLOOD_DDCTBL_LBLTY_AM),
        clean(PRVDR_NUM),
        [clean(AT_PHYSN_NPI), clean(OP_PHYSN_NPI), clean(OT_PHYSN_NPI)],
        NULL, NULL,
        clean(ADMTNG_ICD9_DGNS_CD),
        source_file, source_line
    FROM raw_outpatient
),
carrier AS (
    SELECT
        'carrier:' || CLM_ID AS claim_key,
        DESYNPUF_ID AS bene_id, CLM_ID AS claim_id,
        ymd(CLM_FROM_DT) AS from_date, ymd(CLM_THRU_DT) AS thru_date,
        [*COLUMNS('^PRF_PHYSN_NPI_\d+$')] AS npis,
        source_file, source_line
    FROM raw_carrier
)
SELECT
    f.* EXCLUDE (npis, source_file, source_line),
    distinct_in_order(npis) AS provider_npis,
    CAST(0 AS BIGINT) AS line_count,
    'not_reported' AS adjudication_status,
    year(from_date) AS service_year,
    source_file, source_line
FROM facility AS f
UNION ALL
SELECT
    c.claim_key, 'carrier', c.bene_id, c.claim_id, NULL,
    c.from_date, c.thru_date, NULL, NULL,
    coalesce(t.payment_amt, 0), coalesce(t.primary_payer_amt, 0),
    coalesce(t.deductible_amt, 0), coalesce(t.coinsurance_amt, 0), NULL,
    NULL, NULL, NULL, NULL,
    distinct_in_order(c.npis),
    coalesce(t.line_count, 0),
    CASE
        WHEN t.denied_lines = t.line_count THEN 'denied'
        WHEN t.denied_lines > 0 THEN 'partial'
        ELSE 'approved'
    END,
    year(c.from_date),
    c.source_file, c.source_line
FROM carrier AS c
LEFT JOIN line_totals AS t ON t.claim_key = c.claim_key
