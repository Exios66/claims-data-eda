-- model: fct_claim_code
-- grain: one row per populated code slot on a claim
-- depends: raw_inpatient, raw_outpatient, raw_carrier
-- description: Diagnosis, procedure and facility HCPCS slots in long form. `position` is the source slot, so position 1 is the principal diagnosis.
WITH slots AS (
    SELECT 'inpatient:' || CLM_ID || ':' || clean(SEGMENT) AS claim_key, 'inpatient' AS claim_type,
        [*COLUMNS('^ICD9_DGNS_CD_\d+$')] AS dx,
        [*COLUMNS('^ICD9_PRCDR_CD_\d+$')] AS px,
        [*COLUMNS('^HCPCS_CD_\d+$')] AS hcpcs
    FROM raw_inpatient
    UNION ALL
    SELECT 'outpatient:' || CLM_ID || ':' || clean(SEGMENT), 'outpatient',
        [*COLUMNS('^ICD9_DGNS_CD_\d+$')],
        [*COLUMNS('^ICD9_PRCDR_CD_\d+$')],
        [*COLUMNS('^HCPCS_CD_\d+$')]
    FROM raw_outpatient
    UNION ALL
    SELECT 'carrier:' || CLM_ID, 'carrier', [*COLUMNS('^ICD9_DGNS_CD_\d+$')], [], []
    FROM raw_carrier
),
long AS (
    SELECT claim_key, claim_type, 'diagnosis' AS code_type,
        unnest(dx) AS code, generate_subscripts(dx, 1) AS position
    FROM slots
    UNION ALL
    SELECT claim_key, claim_type, 'procedure', unnest(px), generate_subscripts(px, 1) FROM slots
    UNION ALL
    SELECT claim_key, claim_type, 'hcpcs', unnest(hcpcs), generate_subscripts(hcpcs, 1) FROM slots
)
SELECT claim_key, claim_type, code_type, CAST(position AS TINYINT) AS position, clean(code) AS code
FROM long
WHERE clean(code) IS NOT NULL
