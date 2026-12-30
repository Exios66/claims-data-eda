"""Checks must be able to fail: each kind is shown catching a planted defect."""

from __future__ import annotations

import shutil

import duckdb
import pytest

from claims_pipeline import quality, warehouse
from claims_pipeline.config import CONTRACTS, Workspace

CHECKS = {c.id: c for c in quality.load_checks()}


@pytest.fixture
def broken(ws, tmp_path):
    """A private, writable copy of the demo warehouse."""
    copy = tmp_path / "copy.duckdb"
    shutil.copy(ws.database, copy)
    with duckdb.connect(str(copy)) as con:
        yield con


def status(con, ws, check_id: str) -> str:
    return quality.run_checks(con, ws, [CHECKS[check_id]])["checks"][0]["status"]


def test_demo_corpus_passes(ws, con):
    results = quality.run_checks(con, ws)
    status = {r["id"]: r["status"] for r in results["checks"]}
    assert [k for k, v in status.items() if v == "fail"] == []
    assert status["payment_not_negative"] == "known_issue"


@pytest.mark.parametrize(("check_id", "damage"), [
    ("source_row_counts", "DELETE FROM landing.outpatient WHERE rowid = 0"),
    ("events_survive_modelling", "DELETE FROM fct_drug_fill WHERE source_line = 2"),
    ("claim_required_fields", "UPDATE fct_claim SET payment_amt = NULL WHERE source_line = 2"),
    ("fill_required_fields", "UPDATE fct_drug_fill SET ndc = NULL WHERE source_line = 2"),
    ("beneficiary_unique", "INSERT INTO dim_beneficiary SELECT * FROM dim_beneficiary LIMIT 1"),
    ("beneficiary_year_unique", "INSERT INTO fct_beneficiary_year SELECT * FROM fct_beneficiary_year LIMIT 1"),
    ("claim_unique", "INSERT INTO fct_claim SELECT * FROM fct_claim LIMIT 1"),
    ("fill_unique", "INSERT INTO fct_drug_fill SELECT * FROM fct_drug_fill LIMIT 1"),
    ("claims_link_to_beneficiary", "UPDATE fct_claim SET bene_id = 'nobody' WHERE source_line = 2"),
    ("fills_link_to_beneficiary", "UPDATE fct_drug_fill SET bene_id = 'nobody' WHERE source_line = 2"),
    ("lines_link_to_claim", "UPDATE fct_claim_line SET claim_key = 'none' WHERE source_line = 2"),
    ("parse_dates", "UPDATE landing.carrier_a SET CLM_FROM_DT = '20101332' WHERE rowid = 0"),
    ("parse_numbers", "UPDATE landing.prescription SET TOT_RX_CST_AMT = 'free' WHERE rowid = 0"),
    ("parse_numbers", "UPDATE landing.prescription SET QTY_DSPNSD_NUM = 'many' WHERE rowid = 0"),
    ("parse_numbers", "UPDATE landing.prescription SET DAYS_SUPLY_NUM = 'month' WHERE rowid = 0"),
    ("parse_numbers", "UPDATE landing.carrier_b SET LINE_COINSRNC_AMT_13 = 'x' WHERE rowid = 0"),
    ("parse_numbers", "UPDATE landing.inpatient SET CLM_UTLZTN_DAY_CNT = 'x' WHERE rowid = 0"),
    ("parse_numbers", "UPDATE landing.outpatient SET NCH_BENE_PTB_DDCTBL_AMT = 'x' WHERE rowid = 0"),
    ("parse_numbers", "UPDATE landing.beneficiary_2009 SET SP_CHF = '3' WHERE rowid = 0"),
    ("parse_numbers", "UPDATE landing.beneficiary_2009 SET BENE_ESRD_IND = 'N' WHERE rowid = 0"),
    ("state_code_known", "UPDATE dim_beneficiary SET state = NULL WHERE source_line = 2"),
    ("sex_and_race_known", "UPDATE dim_beneficiary SET race = NULL WHERE source_line = 2"),
    ("adjudication_code_known", "UPDATE fct_claim_line SET adjudication_category = NULL WHERE source_line = 2"),
    ("payments_reconcile", "UPDATE fct_claim SET payment_amt = payment_amt + 0.01 WHERE source_line = 2"),
    ("dates_in_order", "UPDATE fct_claim SET thru_date = from_date - 1 WHERE source_line = 2"),
])
def test_check_catches_planted_defect(ws, broken, check_id, damage):
    assert status(broken, ws, check_id) == "pass"
    broken.execute(damage)
    assert status(broken, ws, check_id) == "fail"


def test_status_rules():
    check = quality.Check("x", "", "", "", 0.05, "")
    assert quality.evaluate(check, 0, 100) == "pass"
    assert quality.evaluate(check, 5, 100) == "known_issue"
    assert quality.evaluate(check, 6, 100) == "fail"
    assert quality.evaluate(check, 0, 0) == "fail"


def test_every_accepted_defect_is_explained():
    for check in CHECKS.values():
        assert bool(check.max_rate) == bool(check.note), check.id


def test_check_ids_are_unique():
    assert len(CHECKS) == len(quality.load_checks())


def test_cms_only_checks_are_skipped_for_generated_data(ws, con):
    ran = {r["id"] for r in quality.run_checks(con, ws)["checks"]}
    assert ran == {c.id for c in CHECKS.values() if c.scope == "any"}


def test_missing_warehouse_says_what_to_do(tmp_path):
    from claims_pipeline.config import PipelineError, Workspace

    with pytest.raises(PipelineError, match="claims-pipeline build"):
        warehouse.connect(Workspace(tmp_path, tmp_path), read_only=True)


def test_a_custom_contract_for_real_data_still_runs_the_cms_checks(tmp_path):
    """Regression: any --contract file was treated as a demo, which silently skipped two checks."""
    copy = tmp_path / "mirror.json"
    copy.write_text((CONTRACTS / "sources.json").read_text(encoding="utf-8"), encoding="utf-8")
    assert not Workspace(tmp_path, tmp_path, contract_path=copy).is_demo
