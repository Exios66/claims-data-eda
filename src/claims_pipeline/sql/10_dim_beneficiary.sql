-- model: dim_beneficiary
-- grain: one row per beneficiary
-- depends: raw_beneficiary, ref_state, ref_race
-- description: Demographics from the first yearly summary a person appears in. Death date is the first non-null across years.
WITH ranked AS (
    SELECT *, row_number() OVER (PARTITION BY DESYNPUF_ID ORDER BY source_file) AS appearance
    FROM raw_beneficiary
),
person AS (
    SELECT
        DESYNPUF_ID AS bene_id,
        min(CAST(summary_year AS INTEGER)) AS first_summary_year,
        max(CAST(summary_year AS INTEGER)) AS last_summary_year,
        min(ymd(BENE_DEATH_DT)) AS death_date
    FROM raw_beneficiary
    GROUP BY DESYNPUF_ID
)
SELECT
    p.bene_id,
    ymd(r.BENE_BIRTH_DT) AS birth_date,
    p.death_date,
    CASE clean(r.BENE_SEX_IDENT_CD) WHEN '1' THEN 'M' WHEN '2' THEN 'F' END AS sex,
    race.race,
    clean(r.SP_STATE_CODE) AS state_code,
    state.state,
    clean(r.BENE_COUNTY_CD) AS county_code,
    p.first_summary_year,
    p.last_summary_year,
    r.source_file,
    r.source_line
FROM person AS p
INNER JOIN ranked AS r ON r.DESYNPUF_ID = p.bene_id AND r.appearance = 1
LEFT JOIN ref_state AS state ON state.code = clean(r.SP_STATE_CODE)
LEFT JOIN ref_race AS race ON race.code = clean(r.BENE_RACE_CD)
