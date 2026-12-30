-- model: fct_drug_fill
-- grain: one row per prescription drug event
-- depends: raw_prescription
-- description: Part D fills with quantity, days supply and cost.
SELECT
    'pde:' || PDE_ID AS claim_key,
    DESYNPUF_ID AS bene_id,
    PDE_ID AS fill_id,
    ymd(SRVC_DT) AS service_date,
    year(ymd(SRVC_DT)) AS service_year,
    clean(PROD_SRVC_ID) AS ndc,
    TRY_CAST(clean(QTY_DSPNSD_NUM) AS DECIMAL(12, 3)) AS quantity,
    whole(DAYS_SUPLY_NUM) AS days_supply,
    amount(PTNT_PAY_AMT) AS patient_pay_amt,
    amount(TOT_RX_CST_AMT) AS total_cost_amt,
    source_file,
    source_line
FROM raw_prescription
