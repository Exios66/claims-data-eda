"""The command line, end to end, on the generated corpus."""

from __future__ import annotations

import json
import re

import pytest

from claims_pipeline import cli
from claims_pipeline.cli import main
from claims_pipeline.report import FIGURE_TITLES


@pytest.fixture(scope="module")
def demo_run(tmp_path_factory):
    root = tmp_path_factory.mktemp("cli")
    assert main(["demo", "--output", str(root)]) == 0
    return root


def workspace_args(root) -> list[str]:
    return ["--data", str(root / "data"), "--reports", str(root / "reports"), "--contract", str(root / "contract.json")]


def test_demo_writes_every_report(demo_run):
    reports = demo_run / "reports"
    for name in ("quality.md", "lineage.md", "findings.md", "index.html", "profile.json", "dataset.json"):
        assert (reports / name).stat().st_size > 0
    assert {p.stem for p in (reports / "figures").glob("*.png")} == set(FIGURE_TITLES)


def test_site_is_complete(demo_run):
    page = (demo_run / "reports" / "index.html").read_text()
    assert not re.search(r"\$[a-z_]{3,}", page), "an unfilled template field"
    for image in re.findall(r'src="(figures/[^"]+)"', page):
        assert (demo_run / "reports" / image).exists()
    examples = json.loads(re.search(r'id="examples">(.*?)</script>', page, re.S)[1])
    assert {e["outcome"] for e in examples} == {"approved", "partial", "denied"}
    assert all(e["source"]["matches"] for e in examples)


def test_known_issue_is_reported_with_its_reason(demo_run):
    text = (demo_run / "reports" / "quality.md").read_text()
    assert "Known issue" in text
    assert "payment_not_negative" in text.split("## Known source issues")[1]


def test_failed_check_stops_the_run(demo_run, monkeypatch, capsys):
    """A failing rule must stop the later stages, not just print a warning."""
    from claims_pipeline import cli, quality

    bad = quality.Check("always_fails", "validity", "t", "", 0, "SELECT 1, 1")
    monkeypatch.setattr(quality, "load_checks", lambda: [bad])
    monkeypatch.setattr(cli.dataset, "build_dataset", lambda *a, **k: pytest.fail("ran after a failed check"))
    assert main([*workspace_args(demo_run), "run"]) == 1
    assert "FAIL" in capsys.readouterr().out


def test_trace_prints_the_source(demo_run, capsys):
    row = json.loads((demo_run / "data" / "dataset" / "train.jsonl").read_text().splitlines()[0])
    key = row["metadata"]["record_id"]
    assert main([*workspace_args(demo_run), "trace", key]) == 0
    out = capsys.readouterr().out
    assert row["metadata"]["source_file"] in out
    assert "source line is identical" in out


def test_trace_fails_when_the_source_file_was_edited(demo_run, capsys):
    """Regression: only the IDs were compared, and --json always exited 0."""
    row = json.loads((demo_run / "data" / "dataset" / "train.jsonl").read_text().splitlines()[0])
    meta = row["metadata"]
    path = demo_run / "data" / "raw" / meta["source_file"]
    original = path.read_bytes()
    lines = original.split(b"\n")
    try:
        for damaged in (lines[meta["source_line"] - 1].rstrip(b"\r") + b"9\r", b"a,b\r", b"\r"):
            edited = [*lines]
            edited[meta["source_line"] - 1] = damaged
            path.write_bytes(b"\n".join(edited))
            assert main([*workspace_args(demo_run), "trace", meta["record_id"]]) == 1
            assert main([*workspace_args(demo_run), "trace", "--json", meta["record_id"]]) == 1
    finally:
        path.write_bytes(original)
    capsys.readouterr()


def test_demo_reports_make_no_claim_about_cms(demo_run):
    """Regression: fixed sentences about the CMS codebook and a 2010 drop appeared in reports on generated data."""
    page = (demo_run / "reports" / "index.html").read_text()
    assert "match the CMS codebook" not in page
    assert "2010 drop" not in page


def test_report_links_work_from_any_folder(demo_run):
    text = (demo_run / "reports" / "quality.md").read_text()
    assert "](../" not in text
    assert "https://github.com/Exios66/claims-data-eda/blob/main/src/claims_pipeline/contracts/checks.toml" in text


def test_build_runs_without_the_resource_module(demo_run, monkeypatch, capsys):
    """Windows has no resource module."""
    monkeypatch.setattr(cli, "resource", None)
    assert main([*workspace_args(demo_run), "build"]) == 0
    assert "peak memory not measured" in capsys.readouterr().out


def test_errors_are_one_clear_line(tmp_path, capsys):
    assert main(["--data", str(tmp_path), "--reports", str(tmp_path), "build"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ")
    assert "claims-pipeline acquire" in err


def test_memory_cap_gives_the_same_tables(demo_run):
    before = json.loads((demo_run / "data" / "build.json").read_text())
    assert main([*workspace_args(demo_run), "build", "--memory", "500MB"]) == 0
    after = json.loads((demo_run / "data" / "build.json").read_text())
    assert [t["fingerprint"] for t in before["tables"]] == [t["fingerprint"] for t in after["tables"]]
