"""Write the committed reports and the static site from the recorded run."""

from __future__ import annotations

import html
import json
from pathlib import Path
from string import Template

from claims_pipeline import dataset, lineage, profile, quality
from claims_pipeline.config import Workspace
from claims_pipeline.figures import FIGURES, TITLES, draw_all
from claims_pipeline.warehouse import connect, load_build, load_models

REPO = "https://github.com/Exios66/claims-data-eda"
EXAMPLES_PER_KIND = 2
STATUS = {"pass": "Pass", "known_issue": "Known issue", "fail": "Fail"}
FIGURE_TITLES = {
    "monthly-volume": "Claims by month",
    "adjudication": "Service lines Medicare did not simply allow",
    "chronic-conditions": "Chronic conditions by year",
    "concentration": "How concentrated the activity is",
    "demographics": "Who the beneficiaries are",
    "top-diagnoses": "Most common diagnosis codes",
}


def _pct(part: float, whole: float, digits: int = 1) -> str:
    return f"{100 * part / whole:.{digits}f}%" if whole else "n/a"


def _rate(share: float | None) -> str:
    """Enough digits to tell a rate from its limit, however small."""
    return "" if share is None else f"{100 * share:.3g}%"


def _table(head: list[str], rows: list[list], numeric: tuple[int, ...] = ()) -> str:
    rule = ["---:" if i in numeric else "---" for i in range(len(head))]
    return "\n".join("| " + " | ".join(str(c) for c in row) + " |" for row in [head, rule, *rows])


def _month_totals(p: dict, first: str, last: str) -> int:
    return sum(r["events"] for r in p["monthly"] if first <= r["month"] <= last)


def findings(p: dict) -> dict[str, str]:
    """One plain sentence or two per figure, built only from the profile."""
    adj, total = p["adjudication"], p["adjudication"]["lines"]
    denied = next((r for r in adj["by_category"] if r["category"] == "denied"), {"lines": 0, "unpaid_lines": 0})
    claims = {r["status"]: r["claims"] for r in adj["claims"]}
    carrier = sum(claims.values())
    years = {y: _month_totals(p, f"{y}-01", f"{y}-12") for y in (2008, 2009, 2010)}
    top = max(p["conditions"], key=lambda r: r["pct"]["2009"])
    diabetes = next(r for r in p["conditions"] if r["label"] == "Diabetes")["pct"]
    ages = {r["label"]: r["people"] for r in p["age_bands"]}
    prov, use, dx = p["providers"], p["utilization"], p["top_diagnoses"]
    # Reading a trend into the generated demo corpus, or citing CMS for it, would be false.
    pairs = [(r["pct"][y], r["codebook_pct"][y]) for r in p["conditions"] for y in r["pct"]]
    matches_cms = all(cms is not None and abs(pct - cms) <= 1 for pct, cms in pairs)
    tapers = years[2010] < years[2009]
    return {
        "monthly-volume": (
            f"The files hold {years[2008]:,} events in 2008, {years[2009]:,} in 2009 and {years[2010]:,} in 2010. "
            + ("Volume falls away during 2010. " if tapers else "")
            + "That shape belongs to the synthetic sample, so year-on-year change here is not a trend in care."),
        "adjudication": (
            f"{denied['lines']:,} of {total:,} physician service lines ({_pct(denied['lines'], total)}) carry a denial "
            f"code. {claims.get('denied', 0):,} claims ({_pct(claims.get('denied', 0), carrier, 2)}) were denied "
            "outright and "
            f"{claims.get('partial', 0):,} ({_pct(claims.get('partial', 0), carrier)}) in part. "
            f"The source is not fully consistent: {_pct(denied['lines'] - denied['unpaid_lines'], denied['lines'])} of "
            "lines with a denial code still show a payment, so a code alone does not count as a denial here."),
        "chronic-conditions": (
            f"{top['label']} is the most common condition ({top['pct']['2009']:.1f}% of people in 2009). "
            f"Diabetes goes from {diabetes['2008']:.1f}% in 2008 to {diabetes['2009']:.1f}% in 2009 and "
            f"{diabetes['2010']:.1f}% in 2010. "
            + ("The yearly rates match the CMS codebook. " if matches_cms else "")
            + ("The 2010 drop coincides with thinner claims that year and should not be read as better health."
               if tapers and diabetes["2010"] < diabetes["2009"] else "")).strip(),
        "concentration": (
            f"The busiest 20% of {prov['members']:,} provider identifiers account for {prov['top_20_pct']:.1f}% of "
            f"service lines, and the busiest 1% for {prov['top_1_pct']:.1f}%. Among {use['members']:,} people with "
            f"any claim, the busiest 20% account for {use['top_20_pct']:.1f}% of events."),
        "demographics": (
            f"{p['beneficiaries']:,} people. {_pct(ages.get('Under 65', 0), p['beneficiaries'])} were under 65 in 2008 "
            f"and {_pct(ages.get('85+', 0), p['beneficiaries'])} were 85 or older. "
            + ", ".join(f"{_pct(r['people'], p['beneficiaries'])} are recorded as {r['label']}" for r in p["race"][:2])
            + f". {p['deaths']:,} deaths are recorded."),
        "top-diagnoses": (
            f"{dx[0]['label'] or 'ICD-9'} ({dx[0]['code']}) is the most frequent code, on {dx[0]['claims']:,} claims. "
            "These are counts of codes on claims, not of people."),
    }


def quality_markdown(q: dict) -> str:
    s = q["summary"]
    rows = [[f"`{r['id']}`", r["dimension"], r["rule"], f"{r['failing']:,}", f"{r['total']:,}",
             _rate(r["rate"]), STATUS[r["status"]]] for r in q["checks"]]
    notes = [f"- **`{r['id']}`** ({_rate(r['rate'])} of rows, build stops above {_rate(r['max_rate'])}). {r['note']}"
             for r in q["checks"] if r["status"] == "known_issue"]
    return "\n".join([
        "# Data-quality report", "", f"Dataset: {q['dataset']}. Generated by `claims-pipeline report`.", "",
        f"**{s['pass']} checks passed, {s['known_issue']} known source issues stayed within their recorded limits, "
        f"{s['fail']} failed.**", "",
        "A failed check stops the pipeline. A known issue is a defect in the CMS files themselves: it is measured "
        "on every run and stops the pipeline only if it grows past its limit. Rules and limits live in "
        f"[`checks.toml`]({REPO}/blob/main/src/claims_pipeline/contracts/checks.toml).", "",
        "## Results", "",
        _table(["Check", "Dimension", "Rule", "Failing", "Checked", "Rate", "Result"], rows, (3, 4, 5)), "",
        "## Known source issues", "", *(notes or ["None."]), ""])


def lineage_mermaid() -> str:
    lines = ["flowchart LR"]
    for model in load_models():
        lines += [f"    {parent} --> {model.name}" for parent in model.depends]
    return "\n".join(lines)


def lineage_markdown(build: dict) -> str:
    return "\n".join([
        "# Lineage", "",
        "Every modelled row keeps the name of its source file and its physical line number. "
        "`claims-pipeline trace <claim_key>` prints the untouched source line behind any claim or drug fill.", "",
        "## Sources", "",
        "The build refuses any archive whose SHA-256 is not the one below.", "",
        _table(["File", "Rows", "Archive SHA-256"],
               [[s["file"], f"{s['rows']:,}", f"`{s['archive_sha256']}`"] for s in build["sources"]], (1,)), "",
        "## Tables", "",
        "The fingerprint covers every value in the table and ignores row order. Two builds that agree on it hold the "
        "same data.", "",
        _table(["Table", "One row per", "Rows", "Fingerprint"],
               [[f"`{t['name']}`", t["grain"].removeprefix("one row per "), f"{t['rows']:,}", f"`{t['fingerprint']}`"]
                for t in build["tables"]], (2,)), "",
        f"Built with DuckDB {build['duckdb_version']} and pipeline {build['pipeline_version']}.", "",
        "## Dependencies", "", "```mermaid", lineage_mermaid(), "```", ""])


def findings_markdown(p: dict, notes: dict[str, str]) -> str:
    kinds = [[TITLES[k], f"{t['events']:,}", f"${t['total_amt'] / 1e6:,.1f}M", f"${t['p50']:,.0f}", f"${t['p90']:,.0f}",
              f"${t['p99']:,.0f}", f"{t['zero_or_negative_pct']:.1f}%"] for k, t in p["by_type"].items()]
    lines = [
        "# What is in the data", "",
        f"Dataset: {p['dataset']}. {p['events']:,} claim events for {p['beneficiaries']:,} beneficiaries. "
        "Generated by `claims-pipeline report`; every number comes from the warehouse.", "",
        "The records are synthetic. They keep the structure of Medicare claims but not the relationships between "
        "variables, so nothing here describes real patients or supports a clinical or cost conclusion.", "",
        "## Amounts by claim type", "",
        _table(["Type", "Events", "Total", "Median", "90th pct.", "99th pct.", "Zero or negative"], kinds,
               (1, 2, 3, 4, 5, 6)), "",
        "Amounts are Medicare payments, except drug fills, which show total drug cost. "
        "Percentiles leave out zero and negative amounts.", ""]
    for name, title in FIGURE_TITLES.items():
        lines += [f"## {title}", "", f"![{title}](figures/{name}.png)", "", notes[name], ""]
    return "\n".join(lines)


def _examples(ws: Workspace) -> list[dict]:
    """A few documents of every type and outcome, each with its source line."""
    groups: dict[tuple, list] = {}
    for row in dataset.load_rows(ws):
        truth = row["metadata"]["ground_truth"]
        groups.setdefault((row["expected_subclass"], truth["coverage_determination"]), []).append(row)
    picked = []
    for kind in profile.TYPES:
        for (group_kind, outcome), rows in sorted(groups.items()):
            if group_kind == kind:
                rows = sorted(rows, key=lambda r: r["metadata"]["record_id"])[:EXAMPLES_PER_KIND]
                picked += [(kind, outcome, r) for r in rows]
    out = []
    for kind, outcome, row in picked:
        source = lineage.trace(ws, row["metadata"]["record_id"])["source"]
        out.append({"key": row["metadata"]["record_id"], "type": TITLES[kind], "outcome": outcome,
                    "document": row["doc_text"], "truth": row["metadata"]["ground_truth"], "source": source})
    return out


def _site(ws: Workspace, p: dict, q: dict, build: dict, manifest: dict, notes: dict[str, str]) -> str:
    esc = html.escape
    checks = "\n".join(
        f'<tr class="{r["status"]}"><td><span class="status">{STATUS[r["status"]]}</span></td>'
        f'<td>{esc(r["rule"])}<small>{esc(r["dimension"])} · <code>{esc(r["id"])}</code></small>'
        + (f'<p class="note">{esc(r["note"])}</p>' if r["status"] == "known_issue" else "")
        + f'</td><td class="n">{r["failing"]:,}</td><td class="n">{r["total"]:,}</td></tr>' for r in q["checks"])
    figures = "\n".join(
        f'<figure><h3>{esc(title)}</h3><img src="figures/{name}.png" alt="{esc(title)}. {esc(notes[name])}" '
        f'loading="lazy"><figcaption>{esc(notes[name])}</figcaption></figure>' for name, title in FIGURE_TITLES.items())
    tables = "\n".join(
        f'<tr><td><code>{esc(t["name"])}</code></td><td>{esc(t["grain"].removeprefix("one row per "))}</td>'
        f'<td class="n">{t["rows"]:,}</td></tr>' for t in build["tables"])
    linked = p["events"] - sum(r["failing"] for r in q["checks"]
                               if r["id"] in ("claims_link_to_beneficiary", "fills_link_to_beneficiary"))
    examples = json.dumps(_examples(ws)).replace("<", "\\u003c")
    template = Template((Path(__file__).parent / "templates" / "index.html").read_text(encoding="utf-8"))
    return template.substitute(
        repo=REPO, dataset=esc(p["dataset"]), events=f"{p['events']:,}", events_short=f"{p['events'] / 1e6:.2f}M",
        beneficiaries=f"{p['beneficiaries']:,}", unmatched=f"{p['events'] - linked:,}",
        checks_total=len(q["checks"]), checks_pass=q["summary"]["pass"], checks_known=q["summary"]["known_issue"],
        checks_fail=q["summary"]["fail"], sources=len(build["sources"]), documents=manifest["documents"],
        verbatim=manifest["documents_with_all_values_verbatim"], strata=manifest["strata_total"],
        checks=checks, figures=figures, tables=tables, examples=examples,
        lines=f"{p['adjudication']['lines'] / 1e6:.1f}M")


def write_reports(ws: Workspace) -> list[Path]:
    build = load_build(ws)
    manifest = json.loads((ws.dataset / "manifest.json").read_text(encoding="utf-8"))
    with connect(ws, read_only=True) as con:
        p = profile.build_profile(con, ws)
        q = quality.run_checks(con, ws)
    notes = findings(p)
    ws.reports.mkdir(parents=True, exist_ok=True)
    files = {
        "quality.json": json.dumps(q, indent=2) + "\n",
        "profile.json": json.dumps(p, indent=2) + "\n",
        "build.json": json.dumps(build, indent=2) + "\n",
        "dataset.json": json.dumps(manifest, indent=2) + "\n",
        "quality.md": quality_markdown(q),
        "lineage.md": lineage_markdown(build),
        "findings.md": findings_markdown(p, notes),
        "index.html": _site(ws, p, q, build, manifest, notes),
    }
    paths = []
    for name, body in files.items():
        paths.append(ws.reports / name)
        paths[-1].write_text(body, encoding="utf-8")
    assert set(notes) == set(FIGURE_TITLES) == set(FIGURES)
    return paths + draw_all(p, ws.reports / "figures")
