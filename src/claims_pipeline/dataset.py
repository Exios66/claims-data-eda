"""Draw the stratified evaluation sample and write it as a release-ready dataset."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import date
from decimal import Decimal

import duckdb

from claims_pipeline.config import PipelineError, Workspace
from claims_pipeline.render import dataset_row, missing_values

HIGH_COST_FLOOR = 0.15

# A stratum is claim type x service year x cost band x adjudication status.
# Bands cut each type's positive amounts into thirds; 'none' is zero or negative.
# Claims with no service date are not eligible: their statement would have no date of loss.
CANDIDATES = """
CREATE OR REPLACE TEMP TABLE candidate AS
WITH event AS (
    SELECT claim_key, claim_type, service_year, payment_amt AS amt, adjudication_status AS status FROM fct_claim
    WHERE service_year IS NOT NULL
    UNION ALL
    SELECT claim_key, 'pde', service_year, total_cost_amt, 'not_reported' FROM fct_drug_fill
),
cuts AS (
    SELECT claim_type, quantile_disc(amt, [0.33, 0.66]) AS q FROM event WHERE amt > 0 GROUP BY claim_type
)
SELECT claim_key, claim_type, service_year, status,
    CASE WHEN amt <= 0 THEN 'none' WHEN amt <= q[1] THEN 'low' WHEN amt <= q[2] THEN 'mid' ELSE 'high' END AS band
FROM event INNER JOIN cuts USING (claim_type)
"""

DETAILS = """
WITH picked AS (SELECT unnest(?) AS claim_key),
codes AS (
    SELECT claim_key,
        list(code ORDER BY position) FILTER (WHERE code_type = 'diagnosis') AS diagnosis_codes,
        list(code ORDER BY position) FILTER (WHERE code_type = 'procedure') AS procedure_codes,
        list(code ORDER BY position) FILTER (WHERE code_type = 'hcpcs') AS hcpcs_codes
    FROM fct_claim_code SEMI JOIN picked USING (claim_key) GROUP BY claim_key
),
lines AS (
    SELECT claim_key,
        list({'hcpcs_code': hcpcs_code, 'payment_amt': payment_amt, 'allowed_amt': allowed_amt,
              'coinsurance_amt': coinsurance_amt, 'deductible_amt': deductible_amt,
              'adjudication_label': ref.label, 'adjudication_category': adjudication_category}
             ORDER BY line_number) AS lines
    FROM fct_claim_line SEMI JOIN picked USING (claim_key)
    LEFT JOIN ref_adjudication_code AS ref ON ref.code = adjudication_code
    GROUP BY claim_key
),
event AS (
    SELECT * FROM fct_claim SEMI JOIN picked USING (claim_key)
    UNION ALL BY NAME
    SELECT claim_key, 'pde' AS claim_type, bene_id, fill_id AS claim_id, service_date AS from_date, service_year,
        total_cost_amt AS payment_amt, patient_pay_amt, ndc, quantity, days_supply, source_file, source_line
    FROM fct_drug_fill SEMI JOIN picked USING (claim_key)
)
SELECT e.*, codes.* EXCLUDE (claim_key), lines.lines,
    b.sex, b.state_code, b.county_code,
    CASE WHEN e.service_year IS NOT NULL THEN greatest(e.service_year - year(b.birth_date), 0) END AS age,
    y.* LIKE 'cc_%'
FROM event AS e
INNER JOIN dim_beneficiary AS b USING (bene_id)
LEFT JOIN codes USING (claim_key)
LEFT JOIN lines USING (claim_key)
LEFT JOIN fct_beneficiary_year AS y
    ON y.bene_id = e.bene_id
    AND y.summary_year = greatest(least(e.service_year, b.last_summary_year), b.first_summary_year)
ORDER BY e.claim_key
"""


def allocate(sizes: dict[tuple, int], budget: int) -> dict[tuple, int]:
    """Share a budget over strata: one each, then in proportion to size.

    Keys end in the cost band. The high band gets at least HIGH_COST_FLOOR of
    the budget, because proportional sampling would nearly erase the tail.
    """
    if budget < len(sizes):
        raise PipelineError(f"{budget} documents cannot cover {len(sizes)} strata; raise --n.")
    if budget > sum(sizes.values()):
        raise PipelineError(f"Asked for {budget} documents but only {sum(sizes.values())} exist.")
    given = dict.fromkeys(sizes, 1)

    def hand_out(count: int, keys: list[tuple]) -> int:
        """Give documents one at a time to the most under-served stratum."""
        for left in range(count, 0, -1):
            room = [k for k in keys if given[k] < sizes[k]]
            if not room:
                return left
            given[max(room, key=lambda k: (sizes[k] / (given[k] + 0.5), k))] += 1
        return 0

    high = [k for k in sizes if k[-1] == "high"]
    floor = max(round(budget * HIGH_COST_FLOOR) - len(high), 0)
    spare = budget - len(sizes)
    unused = hand_out(min(floor, spare), high)
    hand_out(spare - min(floor, spare) + unused, list(sizes))
    return given


def select(con: duckdb.DuckDBPyConnection, n: int, seed: int) -> tuple[list[str], list[dict]]:
    """Pick claim keys. Rank is a salted hash of the key, so row order never matters."""
    con.execute(CANDIDATES)
    sizes = {
        tuple(r[:-1]): r[-1]
        for r in con.execute("SELECT claim_type, service_year, status, band, count(*) FROM candidate GROUP BY ALL "
                             "ORDER BY ALL").fetchall()
    }
    types = sorted({k[0] for k in sizes})
    quota = {}
    for i, kind in enumerate(types):
        budget = n // len(types) + (i < n % len(types))
        quota |= allocate({k: v for k, v in sizes.items() if k[0] == kind}, budget)
    con.execute("CREATE OR REPLACE TEMP TABLE quota (claim_type VARCHAR, service_year BIGINT, status VARCHAR, "
                "band VARCHAR, take BIGINT)")
    con.executemany("INSERT INTO quota VALUES (?, ?, ?, ?, ?)", [(*k, v) for k, v in quota.items()])
    keys = [r[0] for r in con.execute(
        """
        SELECT claim_key FROM candidate INNER JOIN quota USING (claim_type, service_year, status, band)
        QUALIFY row_number() OVER (
            PARTITION BY claim_type, service_year, status, band ORDER BY md5(claim_key || ':' || ?), claim_key
        ) <= take
        ORDER BY claim_key
        """, [str(seed)]).fetchall()]
    covered = con.execute(
        "SELECT count(DISTINCT (claim_type, service_year, status, band)) FROM candidate "
        "WHERE claim_key IN (SELECT unnest(?))", [keys]).fetchone()[0]
    if covered != len(sizes) or len(keys) != n:
        raise PipelineError(f"Coverage contract broken: {covered}/{len(sizes)} strata, {len(keys)}/{n} documents.")
    strata = [dict(zip(("claim_type", "service_year", "status", "band"), k, strict=True), events=sizes[k], sampled=v)
              for k, v in quota.items()]
    return keys, strata


def _plain(value):
    """DuckDB values to the JSON types the published dataset uses."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return value


def fetch_claims(con: duckdb.DuckDBPyConnection, keys: list[str]) -> list[dict]:
    cur = con.execute(DETAILS, [keys])
    columns = [d[0] for d in cur.description]
    claims = [_plain(dict(zip(columns, row, strict=True))) for row in cur.fetchall()]
    if len(claims) != len(set(keys)):
        raise PipelineError(f"Asked for {len(set(keys))} claims, found {len(claims)}.")
    for claim in claims:
        # Carrier service codes live on lines, not in claim-level slots.
        if claim["lines"]:
            claim["hcpcs_codes"] = [line["hcpcs_code"] for line in claim["lines"] if line["hcpcs_code"]] or None
    return claims


def is_test(record_id: str) -> bool:
    """The split rule shared by the Digital Mailroom datasets: about one in ten."""
    return int(hashlib.md5(record_id.encode(), usedforsecurity=False).hexdigest(), 16) % 10 == 0


def build_dataset(con: duckdb.DuckDBPyConnection, ws: Workspace, *, n: int = 400, seed: int = 42) -> dict:
    """Write train/test JSONL and a manifest; return the manifest."""
    keys, strata = select(con, n, seed)
    rows = [dataset_row(c) for c in fetch_claims(con, keys)]
    ws.dataset.mkdir(parents=True, exist_ok=True)
    artifacts = {}
    for split in ("train", "test"):
        part = [r for r in rows if is_test(r["metadata"]["record_id"]) == (split == "test")]
        body = "".join(json.dumps(r, sort_keys=True) + "\n" for r in part).encode()
        (ws.dataset / f"{split}.jsonl").write_bytes(body)
        artifacts[split] = {"rows": len(part), "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
    truths = [r["metadata"]["ground_truth"] for r in rows]
    manifest = {
        "documents": len(rows),
        "seed": seed,
        "by_type": dict(Counter(r["expected_subclass"] for r in rows)),
        "by_determination": dict(Counter(t["coverage_determination"] for t in truths)),
        "documents_with_all_values_verbatim": sum(
            not missing_values(r["doc_text"], t) for r, t in zip(rows, truths, strict=True)),
        "strata_total": len(strata),
        "strata_covered": sum(s["sampled"] > 0 for s in strata),
        "artifacts": artifacts,
        "strata": strata,
    }
    (ws.dataset / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def load_rows(ws: Workspace) -> list[dict]:
    return [json.loads(line) for split in ("train", "test")
            for line in (ws.dataset / f"{split}.jsonl").read_text(encoding="utf-8").split("\n") if line]
