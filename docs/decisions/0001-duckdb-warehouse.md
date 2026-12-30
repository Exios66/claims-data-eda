# 1. Build a typed DuckDB warehouse in place of a JSONL index

Status: accepted

## Context

The first version read eight CSVs with Python and wrote one compressed JSONL index of 11.15M events. Every question
meant decompressing and parsing the whole file. That made checks expensive, so there were few of them, and several
mistakes went unnoticed: state codes with the wrong labels, prevalence divided by the wrong year's population,
diagnosis codes in the wrong order, and denied service lines nobody had looked at.

## Decision

Load the CSVs as text into DuckDB, model them with plain SQL files, check the result, and export Parquet.

- **Text first, types second.** The raw layer keeps every value as published. A value that fails to parse shows up as
  a failed check and is never lost silently.
- **Row-level lineage.** Each row keeps its file and line number, so any figure can be checked against the source.
- **Rules as data.** Checks live in `checks.toml`, with a limit and a reason for each accepted defect. Changing what
  counts as acceptable is a visible, reviewable edit.
- **No orchestrator or dbt.** There are six models and one linear run. Another tool would add more to learn than it
  removes.

## Consequences

- The equivalent stage runs in a fraction of the time and uses all cores. See the README for measurements.
- It uses more memory than the old streaming reader.
- Output rows for the evaluation dataset keep their format, so downstream readers do not change.
- The project needs DuckDB. pandas and NumPy are no longer direct dependencies.
