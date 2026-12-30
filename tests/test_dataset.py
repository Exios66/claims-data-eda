"""Sampling, rendering and tracing."""

from __future__ import annotations

import json

import pytest

from claims_pipeline import dataset, lineage
from claims_pipeline.config import PipelineError
from claims_pipeline.render import ground_truth, money, pseudonym, render

CARRIER = {
    "claim_key": "carrier:887", "claim_type": "carrier", "claim_id": "887", "bene_id": "AB12CD34EF56AB78",
    "service_year": 2009, "from_date": "2009-07-25", "thru_date": "2009-07-26", "payment_amt": 50.0,
    "adjudication_status": "partial", "age": 70, "sex": "F", "state_code": "45", "county_code": "010",
    "diagnosis_codes": ["7245"], "provider_npis": ["7128674558"], "cc_diabetes": True,
    "lines": [
        {"hcpcs_code": "97001", "payment_amt": 50.0, "allowed_amt": 60.0, "coinsurance_amt": 10.0,
         "deductible_amt": 0.0, "adjudication_label": "Allowed", "adjudication_category": "allowed"},
        {"hcpcs_code": "99213", "payment_amt": 0.0, "allowed_amt": 0.0, "coinsurance_amt": 0.0,
         "deductible_amt": 0.0, "adjudication_label": "Non-covered care", "adjudication_category": "denied"},
    ],
}


def test_a_missing_payment_is_not_a_denial():
    """Regression: a blank amount was read as $0, which invented a denial reason."""
    lines = [CARRIER["lines"][0], {**CARRIER["lines"][1], "payment_amt": None}]
    assert ground_truth({**CARRIER, "lines": CARRIER["lines"]})["denial_reasons"] == ["Non-covered care"]
    assert ground_truth({**CARRIER, "lines": lines})["denial_reasons"] == []


@pytest.fixture(scope="module")
def sample(ws):
    from claims_pipeline import warehouse

    with warehouse.connect(ws, read_only=True) as con:
        manifest = dataset.build_dataset(con, ws, n=240)
    return manifest, dataset.load_rows(ws)


def test_every_stratum_is_sampled(sample):
    """Regression: the old contract checked only the four claim types."""
    manifest, _ = sample
    assert manifest["strata_covered"] == manifest["strata_total"] == len(manifest["strata"])
    assert all(s["sampled"] >= 1 for s in manifest["strata"])
    assert sum(s["sampled"] for s in manifest["strata"]) == 240


def test_too_small_a_budget_is_refused(con, ws):
    with pytest.raises(PipelineError, match="cannot cover"):
        dataset.build_dataset(con, ws, n=8)


def test_high_cost_floor_holds():
    sizes = {("t", 2008, "low"): 10_000, ("t", 2008, "mid"): 10_000, ("t", 2008, "high"): 50}
    given = dataset.allocate(sizes, 100)
    assert sum(given.values()) == 100
    assert given["t", 2008, "high"] >= 15


def test_allocation_never_exceeds_a_stratum():
    sizes = {("t", 1, "high"): 2, ("t", 1, "low"): 100}
    assert dataset.allocate(sizes, 50) == {("t", 1, "high"): 2, ("t", 1, "low"): 48}


def test_same_seed_same_bytes_new_seed_new_sample(con, ws, sample):
    again = dataset.build_dataset(con, ws, n=240)
    assert again["artifacts"] == sample[0]["artifacts"]
    assert set(dataset.select(con, 240, 1)[0]) != set(dataset.select(con, 240, 42)[0])


def test_every_answer_is_in_its_document(sample):
    manifest, rows = sample
    assert manifest["documents_with_all_values_verbatim"] == len(rows) == 240


def test_denied_claims_reach_the_dataset(sample):
    """Regression: every document used to be labelled approved, whatever its lines said."""
    truths = [r["metadata"]["ground_truth"] for r in sample[1]]
    assert {t["coverage_determination"] for t in truths} == {"approved", "partial", "denied"}
    for t in truths:
        assert bool(t["denial_reasons"]) == (t["coverage_determination"] != "approved")


def test_splits_do_not_overlap(sample):
    rows = sample[1]
    ids = [r["metadata"]["record_id"] for r in rows]
    assert len(ids) == len(set(ids))
    assert 0 < sum(dataset.is_test(i) for i in ids) < len(ids) / 4


def test_row_shape_is_the_one_downstream_reads(sample):
    row = sample[1][0]
    assert set(row) == {"filename", "doc_text", "prompt", "expected", "expected_subclass", "metadata"}
    assert row["expected"] == "insurance_claim"
    assert {"record_id", "claim_subtype", "year", "source_file", "source_line", "ground_truth"} <= set(row["metadata"])
    assert set(row["metadata"]["ground_truth"]) == {
        "claim_number", "policy_number", "insurer", "insured_party", "claim_type", "date_of_loss", "date_filed",
        "claimed_amount", "adjuster", "damages_description", "coverage_determination", "denial_reasons",
        "supporting_documents"}
    json.dumps(row)


def test_rendered_partial_claim():
    document, truth = render(CARRIER)
    assert "[Non-covered care]" in document
    assert "COVERAGE DETERMINATION: PARTIAL" in document
    assert truth["denial_reasons"] == ["Non-covered care"]
    assert truth["claimed_amount"] == 50.0
    assert truth["insured_party"] == pseudonym(CARRIER["bene_id"])


def test_render_refuses_an_answer_missing_from_the_document(monkeypatch):
    from claims_pipeline import render as module

    monkeypatch.setitem(module.RENDERERS, "carrier", lambda c: ["a page with nothing on it"])
    with pytest.raises(ValueError, match="claim_number"):
        render(CARRIER)


def test_money():
    assert money(1234.5) == "$1,234.50"
    assert money(0) == "$0.00"
    assert money(None) == "N/A"


@pytest.mark.parametrize("kind", ["inpatient", "outpatient", "carrier", "pde"])
def test_trace_finds_the_exact_source_line(ws, sample, kind):
    record = next(r for r in sample[1] if r["expected_subclass"] == kind)["metadata"]
    found = lineage.trace(ws, record["record_id"])
    assert found["source"]["matches"]
    assert found["source"]["line"] == record["source_line"]
    assert len(found["source"]["archive_sha256"]) == 64


def test_trace_of_unknown_key_explains_the_format(ws):
    with pytest.raises(PipelineError, match="Keys look like"):
        lineage.trace(ws, "nope")
