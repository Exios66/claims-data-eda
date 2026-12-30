"""Committed documentation has to agree with the committed reports and the code."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from claims_pipeline import quality

REPO = Path(__file__).resolve().parents[1]
README = (REPO / "README.md").read_text(encoding="utf-8")


def report(name: str) -> dict:
    return json.loads((REPO / "reports" / name).read_text(encoding="utf-8"))


def test_data_dictionary_lists_every_column(con):
    text = (REPO / "docs" / "DATA_DICTIONARY.md").read_text(encoding="utf-8")
    documented = {}
    for section in text.split("\n## ")[1:]:
        table, body = section.split("\n", 1)
        cells = [line.split("|")[1] for line in body.splitlines() if line.startswith("| `")]
        documented[table.strip()] = {name for cell in cells for name in re.findall(r"`(\w+)`", cell)}
    actual: dict[str, set] = {}
    for table, column in con.execute(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE table_name LIKE 'fct_%' OR table_name LIKE 'dim_%'").fetchall():
        actual.setdefault(table, set()).add(column)
    assert documented == actual


def test_committed_reports_are_from_the_full_corpus_and_clean():
    q = report("quality.json")
    assert q["dataset"].startswith("CMS")
    assert q["summary"]["fail"] == 0
    assert [r["id"] for r in q["checks"]] == [c.id for c in quality.load_checks()]


def test_readme_numbers_match_the_reports():
    p, q = report("profile.json"), report("quality.json")["summary"]
    denied = next(r["lines"] for r in p["adjudication"]["by_category"] if r["category"] == "denied")
    outright = next(r["claims"] for r in p["adjudication"]["claims"] if r["status"] == "denied")
    diabetes = next(r["pct"] for r in p["conditions"] if r["label"] == "Diabetes")
    for expected in (
        f"{p['events']:,} synthetic Medicare claim events", f"{p['beneficiaries']:,} beneficiaries",
        f"{sum(q.values())} checks: {q['pass']} clean, {q['known_issue']} known", f"{denied:,} physician service lines",
        f"{outright:,} claims were denied outright",
        f"{diabetes['2008']:.1f}% to {diabetes['2009']:.1f}% to {diabetes['2010']:.1f}%",
    ):
        assert expected in re.sub(r"\s+", " ", README), expected


@pytest.mark.parametrize("path", ["README.md", "AGENTS.md", "docs/DATASET.md", "docs/DATA_DICTIONARY.md",
                                  "docs/examples/README.md", "reports/quality.md", "reports/findings.md"])
def test_relative_links_resolve(path):
    page = REPO / path
    for target in re.findall(r"\]\((?!https?://|#)([^)#]+)", page.read_text(encoding="utf-8")):
        assert (page.parent / target).exists(), f"{path} links to missing {target}"
