# Medicare Claims Data Pipeline

[![CI](https://github.com/Exios66/claims-data-eda/actions/workflows/ci.yml/badge.svg)](https://github.com/Exios66/claims-data-eda/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-0e6f7a)](LICENSE)

Eight public CMS files become one checked warehouse of **11,151,319 synthetic Medicare claim events**. All of them
link to one of **116,352 beneficiaries**. Any row can be followed back to its line in a checksummed source file.

[Report site](https://exios66.github.io/claims-data-eda/) ·
[Quality report](reports/quality.md) ·
[Lineage](reports/lineage.md) ·
[Findings](reports/findings.md) ·
[Data dictionary](docs/DATA_DICTIONARY.md)

## Results

| | |
| --- | --- |
| **Linkage** | 11,151,319 claim events, 0 without a matching beneficiary |
| **Quality** | 30 checks: 22 clean, 8 known source defects held within recorded limits, 0 failing |
| **Reconciliation** | Every raw row is accounted for, and dollars match the source to the cent for all four claim types |
| **Accuracy** | State, race and chronic-condition rates match the CMS codebook for all 89 published figures checked |
| **Speed** | Full rebuild with checks and reports in 106 seconds, down from 838 |

## How it works

```mermaid
flowchart LR
    cms[("8 CMS archives")] -->|SHA-256| raw["Raw layer<br/>text, file and line number"]
    raw -->|schema contract| models["6 SQL models"]
    models --> checks{"30 quality<br/>checks"}
    checks -->|any failure| stop["Stop"]
    checks -->|pass| parquet["Parquet tables"]
    checks -->|pass| reports["Reports and site"]
    checks -->|pass| docs["400 evaluation<br/>documents"]
    docs --> capstone["Digital Mailroom<br/>capstone"]
```

- **Contracts first.** Source checksums, row counts and column names are
  [committed](src/claims_pipeline/contracts/). A changed file stops the run before it is loaded.
- **Text first, types second.** Values land exactly as published. One that fails to parse shows up as a failed check
  and is never silently dropped.
- **Defects are recorded, not hidden.** Each known problem in the source has a measured rate, a limit and a reason in
  [`checks.toml`](src/claims_pipeline/contracts/checks.toml). If it grows, the build stops.
- **Everything traces back.** `claims-pipeline trace` prints the source line behind any claim.

```console
$ claims-pipeline trace carrier:887543388334483
```

## Try it

Needs Python 3.11 or later.

```bash
git clone https://github.com/Exios66/claims-data-eda.git
cd claims-data-eda
pip install -e .
claims-pipeline demo     # every stage on a generated corpus, in seconds, no download
```

The full corpus is a 360 MB download and needs about 7 GB of disk. It uses up to 5 GB of memory; add
`--memory 2GB` to cap it, which is slower and gives the same result:

```bash
claims-pipeline run
```

Then query it:

```sql
-- duckdb data/warehouse.duckdb
SELECT adjudication_status, count(*) AS claims, sum(payment_amt) AS paid
FROM fct_claim
WHERE claim_type = 'carrier'
GROUP BY ALL;
```

## What the checks found

Rebuilding the project around checks exposed mistakes in the first version, now each covered by a regression test:

- **Denied claims do exist.** The project used to say this source had none. In fact 471,650 physician service lines
  carry a denial code, and 18,527 claims were denied outright.
- **Texas was labelled Utah.** State labels were wrong from SSA code 40 up.
- **Chronic-condition rates were not flat.** They had been divided by the wrong year's population. Diabetes goes from
  37.9% to 41.7% to 29.2% across 2008 to 2010.
- **Diagnosis codes were out of order** on claims with ten or more.

The checks also flag problems in the CMS files themselves. About a third of procedure-code slots hold something other
than a procedure code, and a quarter of lines with a denial code still show a payment. See the
[quality report](reports/quality.md).

![Service lines by processing code, with denial codes highlighted](reports/figures/adjudication.png)

## Performance

Measured on the same 4-core Linux machine with the full corpus.

| | Original scripts | This pipeline |
| --- | ---: | ---: |
| Build the queryable data | 544 s | 84 s |
| Everything, start to finish | 838 s | 106 s |
| Peak memory | 1.2 GB | 4.4 GB |
| Output size | 699 MB (JSONL) | 482 MB (Parquet) |

Each figure is one run, without downloading. The new pipeline is faster partly because it uses every core, and it uses
more memory in exchange. Capped at 2 GB, the build took 125 seconds and produced identical tables. The new run also
does more: the original had no quality checks.

## Limits

- **The data is synthetic.** CMS preserved the structure of real claims but not the relationships between variables.
  Nothing here supports a clinical, cost or fairness conclusion.
- **Only physician claims record a decision.** Inpatient, outpatient and drug files do not say whether a claim was
  denied.
- **The evaluation documents are clean generated text.** They do not test scans or handwriting.

## Where it fits

This is the claims data source for [Digital Mailroom](https://github.com/LLM-Mailroom-Services/Digital-Mailroom), a
master's capstone that measures how reliably language models read business documents. The capstone needs documents
whose correct answers are known, and this pipeline produces them. [How the dataset is built](docs/DATASET.md).

## Development

```bash
pip install -e . pytest ruff
pytest
ruff check .
```

CI runs the tests on Python 3.11 and 3.13, then the whole pipeline on the generated corpus. Design notes are in
[docs/decisions](docs/decisions/0001-duckdb-warehouse.md).

## License and source

Code is under the [MIT license](LICENSE). The data is the
[CMS 2008–2010 Data Entrepreneurs' Synthetic Public Use File](https://www.cms.gov/data-research/statistics-trends-and-reports/medicare-claims-synthetic-public-use-files/cms-2008-2010-data-entrepreneurs-synthetic-public-use-file-de-synpuf),
Sample 1, published by the Centers for Medicare & Medicaid Services. It contains no real patients.
