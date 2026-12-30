"""Build the DuckDB warehouse: raw text, then typed models, then Parquet."""

from __future__ import annotations

import csv
import hashlib
import json
import platform
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import duckdb

from claims_pipeline import __version__
from claims_pipeline.config import CONTRACTS, SQL, PipelineError, Workspace, expected_columns

REFERENCES = {
    "ref_state": "state",
    "ref_race": "race",
    "ref_adjudication_code": "adjudication_code",
    "ref_codebook_frequency": "codebook_frequency",
}


@dataclass(frozen=True)
class Model:
    """One SQL file under `sql/`, with the metadata in its header comments."""

    name: str
    grain: str
    description: str
    depends: tuple[str, ...]
    sql: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.sql.encode()).hexdigest()


def load_models() -> list[Model]:
    """Models in file order, which is also dependency order (tested)."""
    models = []
    for path in sorted(SQL.iterdir(), key=lambda p: p.name):
        if not re.match(r"\d+_.*\.sql$", path.name):
            continue
        sql = path.read_text(encoding="utf-8")
        meta = dict(re.findall(r"^-- (model|grain|depends|description): (.+)$", sql, re.MULTILINE))
        models.append(
            Model(
                name=meta["model"],
                grain=meta["grain"],
                description=meta["description"],
                depends=tuple(d.strip() for d in meta["depends"].split(",")),
                sql=sql,
            )
        )
    return models


def connect(ws: Workspace, *, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    if read_only and not ws.database.exists():
        raise PipelineError(f"No warehouse at {ws.database}. Run `claims-pipeline build` first.")
    con = duckdb.connect(str(ws.database), read_only=read_only)
    con.execute("SET enable_progress_bar = false")
    return con


def _load_raw(con: duckdb.DuckDBPyConnection, ws: Workspace) -> None:
    """Land each CSV as text, then expose it with its file name and physical line number.

    The line number comes from the stored row position. Numbering rows during the
    scan would give the same answer but hold DuckDB to one thread.
    """
    con.execute("CREATE SCHEMA landing")
    by_table: dict[str, list] = {}
    for source in ws.sources:
        by_table.setdefault(source.table, []).append(source)
    for table, sources in by_table.items():
        want = expected_columns(table)
        selects = []
        for source in sources:
            path = ws.raw / source.member
            if not path.exists():
                raise PipelineError(f"Missing {path}. Run `claims-pipeline acquire` first.")
            with path.open(newline="", encoding="utf-8-sig") as fh:
                have = next(csv.reader(fh), [])
            if have != want:
                missing, extra = sorted(set(want) - set(have)), sorted(set(have) - set(want))
                raise PipelineError(
                    f"{source.member} does not match the schema contract for {table}: "
                    f"missing {missing or 'none'}, unexpected {extra or 'none'}, order must match."
                )
            year = f"'{source.id[-4:]}' AS summary_year, " if table == "raw_beneficiary" else ""
            con.execute(
                f"CREATE TABLE landing.{source.id} AS "
                "FROM read_csv(?, all_varchar = true, header = true, delim = ',', quote = '\"')",
                [str(path)],
            )
            # Line 1 is the header, so row 0 is line 2.
            selects.append(
                f"SELECT {_quote(source.member)} AS source_file, rowid + 2 AS source_line, {year}* "
                f"FROM landing.{source.id}"
            )
        con.execute(f"CREATE VIEW {table} AS " + " UNION ALL ".join(selects))


def _load_references(con: duckdb.DuckDBPyConnection, ws: Workspace) -> None:
    con.execute("CREATE TABLE ref_source (source_file VARCHAR, raw_table VARCHAR, contract_rows BIGINT)")
    con.executemany("INSERT INTO ref_source VALUES (?, ?, ?)", [(s.member, s.table, s.rows) for s in ws.sources])
    for table, name in REFERENCES.items():
        rows = list(csv.reader((CONTRACTS / "reference" / f"{name}.csv").read_text().splitlines()))
        columns = ", ".join(f"{c} VARCHAR" for c in rows[0])
        con.execute(f"CREATE TABLE {table} ({columns})")
        con.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(rows[0]))})", rows[1:])


def fingerprint(con: duckdb.DuckDBPyConnection, table: str) -> tuple[int, str]:
    """Row count and an order-independent content hash: same rows, same value.

    DuckDB's hash() may change between versions, so the build record stores
    the version next to the fingerprint.
    """
    rows, digest = con.execute(f"SELECT count(*), bit_xor(hash(t)) FROM {table} AS t").fetchone()
    return rows, f"{digest or 0:016x}"


def _git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).parent, capture_output=True, text=True, check=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip()


def _quote(text: object) -> str:
    """A SQL string literal, for the statements DuckDB cannot take parameters in."""
    return "'" + str(text).replace("'", "''") + "'"


def _publish(moves: list[tuple[Path, Path]]) -> None:
    """Move every new output into place, or put every previous one back."""
    done = []
    try:
        for new, target in moves:
            previous = target.with_name(target.name + ".previous")
            if target.exists():
                _remove(previous)
                target.rename(previous)
            done.append((target, previous))
            new.rename(target)
    except BaseException:
        for target, previous in reversed(done):
            _remove(target)
            if previous.exists():
                previous.rename(target)
        raise
    for _, previous in done:
        _remove(previous)


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def build(ws: Workspace, log=print, memory_limit: str | None = None) -> dict:
    """Rebuild everything from the raw CSVs and return the build record.

    Work happens beside the previous build. The database, Parquet files and build
    record replace it together at the end, so a failed build leaves it as it was.
    """
    ws.data.mkdir(parents=True, exist_ok=True)
    target, staging = ws.database, ws.database.with_suffix(".building.duckdb")
    staging.unlink(missing_ok=True)
    stages, tables = {}, []
    con = duckdb.connect(str(staging), config={"memory_limit": memory_limit} if memory_limit else {})
    try:
        con.execute("SET enable_progress_bar = false")
        con.execute(f"SET temp_directory = {_quote(ws.data / 'tmp')}")
        started = time.perf_counter()
        _load_references(con, ws)
        _load_raw(con, ws)
        stages["load_raw"] = round(time.perf_counter() - started, 1)
        log(f"  raw layer loaded in {stages['load_raw']}s")

        con.execute((SQL / "macros.sql").read_text(encoding="utf-8"))
        # Row order carries no meaning in the models, and not keeping it saves memory.
        con.execute("SET preserve_insertion_order = false")
        for model in load_models():
            started = time.perf_counter()
            con.execute(f"CREATE TABLE {model.name} AS\n{model.sql}")
            rows, digest = fingerprint(con, model.name)
            stages[model.name] = round(time.perf_counter() - started, 1)
            tables.append(
                {"name": model.name, "rows": rows, "fingerprint": digest, "grain": model.grain,
                 "depends": list(model.depends), "sql_sha256": model.sha256}
            )
            log(f"  {model.name}: {rows:,} rows in {stages[model.name]}s")

        started = time.perf_counter()
        parquet_new = ws.data / "parquet.building"
        shutil.rmtree(parquet_new, ignore_errors=True)
        parquet_new.mkdir()
        for table in tables:
            path = parquet_new / f"{table['name']}.parquet"
            con.execute(f"COPY {table['name']} TO {_quote(path)} (FORMAT parquet, COMPRESSION zstd)")
            table["parquet_bytes"] = path.stat().st_size
        stages["export_parquet"] = round(time.perf_counter() - started, 1)
        con.execute("CHECKPOINT")
    except BaseException:
        con.close()
        staging.unlink(missing_ok=True)
        raise
    con.close()
    record = {
        "pipeline_version": __version__,
        "git_commit": _git_commit(),
        "duckdb_version": duckdb.__version__,
        "python_version": platform.python_version(),
        "sources": [
            {"id": s.id, "table": s.table, "file": s.member, "rows": s.rows, "archive_sha256": s.archive_sha256}
            for s in ws.sources
        ],
        "tables": tables,
        "stage_seconds": stages,
    }
    record_new = ws.data / "build.building.json"
    record_new.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    _publish([(staging, target), (parquet_new, ws.parquet), (record_new, ws.data / "build.json")])
    return record


def load_build(ws: Workspace) -> dict:
    path = ws.data / "build.json"
    if not path.exists():
        raise PipelineError(f"No build record at {path}. Run `claims-pipeline build` first.")
    return json.loads(path.read_text(encoding="utf-8"))
