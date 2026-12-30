-- model: fct_claim_line
-- grain: one row per populated service line on a carrier (physician) claim
-- depends: raw_carrier, ref_adjudication_code
-- description: The 13 wide line slots unpivoted, keeping the adjudication code the source records for each line.
-- COLUMNS() expands in file order, so slot 10 follows slot 9 (a text sort of the names would put it after slot 1).
WITH claims AS (
    SELECT
        'carrier:' || CLM_ID AS claim_key,
        source_file,
        source_line,
        [*COLUMNS('^PRF_PHYSN_NPI_\d+$')] AS npi,
        [*COLUMNS('^HCPCS_CD_\d+$')] AS hcpcs,
        [*COLUMNS('^LINE_ICD9_DGNS_CD_\d+$')] AS dx,
        [*COLUMNS('^LINE_PRCSG_IND_CD_\d+$')] AS adjudication,
        [*COLUMNS('^LINE_NCH_PMT_AMT_\d+$')] AS paid,
        [*COLUMNS('^LINE_ALOWD_CHRG_AMT_\d+$')] AS allowed,
        [*COLUMNS('^LINE_COINSRNC_AMT_\d+$')] AS coinsurance,
        [*COLUMNS('^LINE_BENE_PTB_DDCTBL_AMT_\d+$')] AS deductible,
        [*COLUMNS('^LINE_BENE_PRMRY_PYR_PD_AMT_\d+$')] AS primary_payer
    FROM raw_carrier
),
slots AS (
    SELECT claim_key, source_file, source_line,
        unnest(list_zip(range(1, 14), npi, hcpcs, dx, adjudication,
                        paid, allowed, coinsurance, deductible, primary_payer)) AS slot
    FROM claims
),
typed AS (
    SELECT
        claim_key,
        CAST(slot[1] AS TINYINT) AS line_number,
        clean(slot[2]) AS provider_npi,
        clean(slot[3]) AS hcpcs_code,
        clean(slot[4]) AS diagnosis_code,
        clean(slot[5]) AS adjudication_code,
        amount(slot[6]) AS payment_amt,
        amount(slot[7]) AS allowed_amt,
        amount(slot[8]) AS coinsurance_amt,
        amount(slot[9]) AS deductible_amt,
        amount(slot[10]) AS primary_payer_amt,
        source_file,
        source_line
    FROM slots
)
SELECT typed.* EXCLUDE (source_file, source_line), ref.category AS adjudication_category, source_file, source_line
FROM typed
LEFT JOIN ref_adjudication_code AS ref ON ref.code = typed.adjudication_code
WHERE hcpcs_code IS NOT NULL
    OR adjudication_code IS NOT NULL
    OR payment_amt <> 0
    OR allowed_amt <> 0
    OR coinsurance_amt <> 0
    OR deductible_amt <> 0
    OR primary_payer_amt <> 0
