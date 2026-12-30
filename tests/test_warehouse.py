"""Models: shape, slot order, adjudication rules and safe rebuilds."""

from __future__ import annotations

import csv
import re

import pytest

from claims_pipeline import demo, warehouse
from claims_pipeline.config import PipelineError, Workspace


def raw_rows(ws: Workspace, source_id: str) -> list[dict]:
    member = next(s.member for s in ws.sources if s.id == source_id)
    with (ws.raw / member).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_models_only_depend_on_earlier_tables():
    known = {"raw_beneficiary", "raw_inpatient", "raw_outpatient", "raw_carrier", "raw_prescription",
             *warehouse.REFERENCES}
    for model in warehouse.load_models():
        assert set(model.depends) <= known, model.name
        known.add(model.name)


def test_declared_dependencies_match_the_sql():
    tables = {"raw_beneficiary", "raw_inpatient", "raw_outpatient", "raw_carrier", "raw_prescription",
              *warehouse.REFERENCES, *(m.name for m in warehouse.load_models())}
    for model in warehouse.load_models():
        body = re.sub(r"--.*", "", model.sql)
        used = {t for t in tables if re.search(rf"\b(FROM|JOIN)\s+{t}\b", body)}
        assert used == set(model.depends), model.name


def test_diagnoses_keep_slot_order(ws, con):
    """Regression: a text sort of column names put slot 10 straight after slot 1."""
    row = next(r for r in raw_rows(ws, "inpatient") if r["ICD9_DGNS_CD_10"])
    expected = [row[f"ICD9_DGNS_CD_{i}"] for i in range(1, 11)]
    found = con.execute(
        "SELECT code FROM fct_claim_code WHERE claim_key = ? AND code_type = 'diagnosis' ORDER BY position",
        [f"inpatient:{row['CLM_ID']}:{row['SEGMENT']}"]).fetchall()
    assert [r[0] for r in found] == expected


def test_facility_hcpcs_keep_slot_order(ws, con):
    row = next(r for r in raw_rows(ws, "outpatient") if r["HCPCS_CD_12"])
    found = con.execute(
        "SELECT position, code FROM fct_claim_code WHERE claim_key = ? AND code_type = 'hcpcs' ORDER BY position",
        [f"outpatient:{row['CLM_ID']}:{row['SEGMENT']}"]).fetchall()
    assert found == [(i, row[f"HCPCS_CD_{i}"]) for i in range(1, 13)]


def test_every_state_code_gets_the_codebook_label(con):
    """Regression: the old lookup was off from code 40 up, so Texas (45) showed as Utah."""
    labels = dict(con.execute("SELECT code, state FROM ref_state").fetchall())
    assert labels["45"] == "TX"
    assert labels["46"] == "UT"
    assert labels["39"] == "PA"
    assert labels["53"] == "WY"
    assert con.execute("SELECT count(*) FROM dim_beneficiary WHERE state IS NULL").fetchone()[0] == 0


def test_race_codes_have_labels(con):
    """Regression: string codes were looked up in an integer-keyed table, so charts said '?'."""
    found = {r[0] for r in con.execute("SELECT DISTINCT race FROM dim_beneficiary").fetchall()}
    assert found <= {"White", "Black", "Hispanic", "Other"}


def test_carrier_lines_match_the_wide_source_row(ws, con):
    row = next(r for r in raw_rows(ws, "carrier_a") if r["HCPCS_CD_13"])
    lines = con.execute(
        "SELECT line_number, hcpcs_code, provider_npi, adjudication_code, CAST(payment_amt AS VARCHAR) "
        "FROM fct_claim_line WHERE claim_key = ? ORDER BY line_number", [f"carrier:{row['CLM_ID']}"]).fetchall()
    assert lines == [(i, row[f"HCPCS_CD_{i}"], row[f"PRF_PHYSN_NPI_{i}"], row[f"LINE_PRCSG_IND_CD_{i}"],
                      row[f"LINE_NCH_PMT_AMT_{i}"]) for i in range(1, 14)]


def test_adjudication_status_rules(con):
    """Denied needs every line denied and unpaid; one unpaid denial makes a claim partial."""
    rows = con.execute("""
        SELECT c.adjudication_status, c.payment_amt, count(*) AS lines,
            count(*) FILTER (WHERE l.adjudication_category = 'denied' AND l.payment_amt = 0) AS denied
        FROM fct_claim AS c INNER JOIN fct_claim_line AS l USING (claim_key)
        GROUP BY c.claim_key, c.adjudication_status, c.payment_amt""").fetchall()
    assert {r[0] for r in rows} == {"approved", "partial", "denied"}
    for status, paid, lines, denied in rows:
        assert status == ("denied" if denied == lines else "partial" if denied else "approved")
        if status == "denied":
            assert paid == 0


def test_facility_claims_do_not_claim_an_adjudication(con):
    statuses = con.execute(
        "SELECT DISTINCT adjudication_status FROM fct_claim WHERE claim_type <> 'carrier'").fetchall()
    assert statuses == [("not_reported",)]


def test_provider_order_follows_the_source(ws, con):
    row = next(r for r in raw_rows(ws, "carrier_b") if r["PRF_PHYSN_NPI_3"])
    expected = list(dict.fromkeys(row[f"PRF_PHYSN_NPI_{i}"] for i in range(1, 14) if row[f"PRF_PHYSN_NPI_{i}"]))
    found = con.execute("SELECT provider_npis FROM fct_claim WHERE claim_id = ?", [row["CLM_ID"]]).fetchone()[0]
    assert found == expected


@pytest.mark.parametrize(("text", "expected"), [
    ("20100312", "2010-03-12"), ("20080229", "2008-02-29"), ("20090229", None), ("20101332", None),
    ("", None), ("   ", None), ("N/A", None)])
def test_date_parsing_never_invents_a_date(text, expected):
    import duckdb

    con = duckdb.connect()
    con.execute((warehouse.SQL / "macros.sql").read_text())
    assert con.execute("SELECT CAST(ymd(?) AS VARCHAR)", [text]).fetchone()[0] == expected


def test_rebuild_gives_identical_tables(tmp_path):
    prints = []
    for name in ("a", "b"):
        record = warehouse.build(demo.generate(tmp_path / name, beneficiaries=40), log=lambda _: None)
        prints.append({t["name"]: (t["rows"], t["fingerprint"]) for t in record["tables"]})
    assert prints[0] == prints[1]


def test_fingerprint_changes_with_one_value(tmp_path):
    """The fingerprint has to notice a single changed cell, or it proves nothing."""
    import duckdb

    con = duckdb.connect()
    con.execute("CREATE TABLE t AS SELECT range AS id, 'x' AS v FROM range(1000)")
    before = warehouse.fingerprint(con, "t")
    con.execute("UPDATE t SET v = 'y' WHERE id = 500")
    after = warehouse.fingerprint(con, "t")
    assert before[0] == after[0]
    assert before[1] != after[1]


def test_schema_drift_stops_the_build(tmp_path):
    ws = demo.generate(tmp_path, beneficiaries=10)
    path = next(ws.raw.glob("*Inpatient*.csv"))
    path.write_text(path.read_text().replace("CLM_PMT_AMT", "CLAIM_PAYMENT", 1))
    with pytest.raises(PipelineError, match="CLM_PMT_AMT"):
        warehouse.build(ws, log=lambda _: None)


def test_failed_build_keeps_the_previous_warehouse(tmp_path, monkeypatch):
    ws = demo.generate(tmp_path, beneficiaries=10)
    warehouse.build(ws, log=lambda _: None)
    before = ws.database.read_bytes()
    broken = warehouse.Model("broken", "", "", (), "SELECT * FROM no_such_table")
    monkeypatch.setattr(warehouse, "load_models", lambda: [broken])
    with pytest.raises(Exception, match="no_such_table"):
        warehouse.build(ws, log=lambda _: None)
    assert ws.database.read_bytes() == before
    assert (ws.parquet / "fct_claim.parquet").exists()
    assert not list(ws.data.glob("*.building.duckdb"))
