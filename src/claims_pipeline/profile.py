"""Summarise the warehouse for the report: every published number starts here."""

from __future__ import annotations

from decimal import Decimal

import duckdb

from claims_pipeline.config import Workspace, reference

TYPES = ("inpatient", "outpatient", "carrier", "pde")
CONDITION_COLUMNS = {
    "cc_alzheimers": "Alzheimer's / dementia", "cc_heart_failure": "Heart failure",
    "cc_kidney_disease": "Chronic kidney disease", "cc_cancer": "Cancer", "cc_copd": "COPD",
    "cc_depression": "Depression", "cc_diabetes": "Diabetes", "cc_ischemic_heart": "Ischemic heart disease",
    "cc_osteoporosis": "Osteoporosis", "cc_arthritis": "Arthritis (RA/OA)", "cc_stroke": "Stroke / TIA",
}
EVENTS = """
CREATE OR REPLACE TEMP VIEW event AS
SELECT claim_type, claim_id, bene_id, from_date AS service_date, payment_amt AS amt FROM fct_claim
UNION ALL SELECT 'pde', fill_id, bene_id, service_date, total_cost_amt FROM fct_drug_fill
"""


def _rows(con: duckdb.DuckDBPyConnection, sql: str) -> list[dict]:
    cur = con.execute(sql)
    names = [d[0] for d in cur.description]
    return [{k: float(v) if isinstance(v, Decimal) else v for k, v in zip(names, row, strict=True)}
            for row in cur.fetchall()]


def _concentration(con: duckdb.DuckDBPyConnection, counts_sql: str) -> dict:
    """Shares held by the busiest members, plus a 101-point Lorenz curve (busiest first)."""
    con.execute(f"CREATE OR REPLACE TEMP TABLE activity AS {counts_sql}")
    return {
        **_rows(con, """
            WITH ranked AS (
                SELECT n, row_number() OVER (ORDER BY n DESC) AS r, count(*) OVER () AS members FROM activity
            )
            SELECT max(members) AS members, sum(n) AS total, max(n) AS most, avg(n) AS mean,
                100.0 * sum(n) FILTER (WHERE r <= greatest(members * 0.01, 1)) / sum(n) AS top_1_pct,
                100.0 * sum(n) FILTER (WHERE r <= greatest(members * 0.20, 1)) / sum(n) AS top_20_pct
            FROM ranked""")[0],
        "curve": [r["share"] for r in _rows(con, """
            WITH ranked AS (SELECT n, row_number() OVER (ORDER BY n DESC) AS r, count(*) OVER () AS members,
                                   sum(n) OVER () AS total FROM activity)
            SELECT p, coalesce(100.0 * sum(n) FILTER (WHERE r <= members * p / 100.0) / any_value(total), 0) AS share
            FROM range(0, 101) AS g(p), ranked GROUP BY p ORDER BY p""")],
    }


def build_profile(con: duckdb.DuckDBPyConnection, ws: Workspace) -> dict:
    con.execute(EVENTS)
    diagnosis = {r["code"]: r["label"] for r in reference("diagnosis")}
    by_type = {r.pop("claim_type"): r for r in _rows(con, """
        SELECT claim_type, count(*) AS events, count(DISTINCT claim_id) AS unique_ids, sum(amt) AS total_amt,
            quantile_disc(amt, 0.10) FILTER (WHERE amt > 0) AS p10,
            quantile_disc(amt, 0.50) FILTER (WHERE amt > 0) AS p50,
            quantile_disc(amt, 0.90) FILTER (WHERE amt > 0) AS p90,
            quantile_disc(amt, 0.99) FILTER (WHERE amt > 0) AS p99,
            100.0 * avg(CAST(amt <= 0 AS INTEGER)) AS zero_or_negative_pct
        FROM event GROUP BY claim_type""")}
    conditions = _rows(con, "SELECT summary_year, count(*) AS people, " + ", ".join(
        f"100.0 * avg(CAST({c} AS INTEGER)) AS {c}" for c in CONDITION_COLUMNS)
        + " FROM fct_beneficiary_year GROUP BY 1 ORDER BY 1")
    published = {} if ws.is_demo else {
        (r["category"], int(r["year"])): float(r["expected_pct"])
        for r in reference("codebook_frequency") if r["measure"] == "chronic_condition"}
    return {
        "dataset": ws.contract["dataset"],
        "beneficiaries": con.execute("SELECT count(*) FROM dim_beneficiary").fetchone()[0],
        "beneficiaries_with_events": con.execute("SELECT count(DISTINCT bene_id) FROM event").fetchone()[0],
        "undated_events": con.execute("SELECT count(*) FROM event WHERE service_date IS NULL").fetchone()[0],
        "deaths": con.execute("SELECT count(death_date) FROM dim_beneficiary").fetchone()[0],
        "events": sum(t["events"] for t in by_type.values()),
        "by_type": {t: by_type[t] for t in TYPES if t in by_type},
        "monthly": _rows(con, """
            SELECT claim_type, strftime(service_date, '%Y-%m') AS month, count(*) AS events
            FROM event WHERE service_date IS NOT NULL GROUP BY ALL ORDER BY ALL"""),
        "age_bands": _rows(con, """
            SELECT CASE WHEN a < 65 THEN 'Under 65' WHEN a < 75 THEN '65-74' WHEN a < 85 THEN '75-84' ELSE '85+' END
                AS label, count(*) AS people
            FROM (SELECT 2008 - year(birth_date) AS a FROM dim_beneficiary) GROUP BY 1 ORDER BY min(a)"""),
        "race": _rows(con, "SELECT race AS label, count(*) AS people FROM dim_beneficiary GROUP BY 1 ORDER BY 2 DESC"),
        "sex": _rows(con, "SELECT sex AS label, count(*) AS people FROM dim_beneficiary GROUP BY 1 ORDER BY 2 DESC"),
        "top_states": _rows(con, """
            SELECT state AS label, count(*) AS people FROM dim_beneficiary GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 10"""),
        "conditions": [
            {"label": label, "pct": {str(r["summary_year"]): r[column] for r in conditions},
             "codebook_pct": {str(r["summary_year"]): published.get((label, r["summary_year"])) for r in conditions}}
            for column, label in CONDITION_COLUMNS.items()],
        "annual": _rows(con, """
            SELECT summary_year AS year, count(*) AS people, sum(inpatient_medicare_amt) AS inpatient,
                sum(outpatient_medicare_amt) AS outpatient, sum(carrier_medicare_amt) AS carrier
            FROM fct_beneficiary_year GROUP BY 1 ORDER BY 1"""),
        "adjudication": {
            "lines": con.execute("SELECT count(*) FROM fct_claim_line").fetchone()[0],
            "by_category": _rows(con, """
                SELECT adjudication_category AS category, count(*) AS lines,
                    count(*) FILTER (WHERE payment_amt = 0) AS unpaid_lines
                FROM fct_claim_line GROUP BY 1 ORDER BY 2 DESC"""),
            "by_code": _rows(con, """
                SELECT adjudication_code AS code, any_value(ref.label) AS label,
                    any_value(adjudication_category) AS category, count(*) AS lines,
                    100.0 * avg(CAST(payment_amt = 0 AS INTEGER)) AS unpaid_pct
                FROM fct_claim_line LEFT JOIN ref_adjudication_code AS ref ON ref.code = adjudication_code
                GROUP BY 1 ORDER BY 4 DESC"""),
            "claims": _rows(con, """
                SELECT adjudication_status AS status, count(*) AS claims FROM fct_claim
                WHERE claim_type = 'carrier' GROUP BY 1 ORDER BY 2 DESC"""),
        },
        "providers": _concentration(con, """
            SELECT provider_npi, count(*) AS n FROM fct_claim_line WHERE provider_npi IS NOT NULL GROUP BY 1"""),
        "utilization": _concentration(con, "SELECT bene_id, count(*) AS n FROM event GROUP BY 1"),
        "top_diagnoses": [
            {**r, "label": diagnosis.get(r["code"], "")} for r in _rows(con, """
                SELECT code, count(DISTINCT claim_key) AS claims FROM fct_claim_code WHERE code_type = 'diagnosis'
                GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 15""")],
        "top_services": _rows(con, """
            SELECT hcpcs_code AS code, count(*) AS lines FROM fct_claim_line WHERE hcpcs_code IS NOT NULL
            GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 15"""),
        "invalid_procedure_codes": _rows(con, """
            SELECT code, count(*) AS slots FROM fct_claim_code
            WHERE code_type = 'procedure' AND NOT regexp_full_match(code, '\\d{2,4}')
            GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 10"""),
    }
