"""Workspace paths and the source contract."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from functools import cached_property
from importlib.resources import files
from pathlib import Path

CONTRACTS = files("claims_pipeline") / "contracts"
SQL = files("claims_pipeline") / "sql"
RAW_TABLES = ("raw_beneficiary", "raw_inpatient", "raw_outpatient", "raw_carrier", "raw_prescription")


class PipelineError(RuntimeError):
    """A stage could not finish safely; the message says what to do."""


@dataclass(frozen=True)
class Source:
    """One archive in the source contract."""

    id: str
    table: str
    archive: str
    member: str
    rows: int
    archive_bytes: int
    archive_sha256: str
    urls: tuple[str, ...]


@dataclass(frozen=True)
class Workspace:
    """Where one pipeline run reads and writes.

    `contract_path` lets the demo point the same code at generated data; by
    default the committed CMS contract applies.
    """

    data: Path
    reports: Path
    contract_path: Path | None = None

    @property
    def raw(self) -> Path:
        return self.data / "raw"

    @property
    def database(self) -> Path:
        return self.data / "warehouse.duckdb"

    @property
    def parquet(self) -> Path:
        return self.data / "parquet"

    @property
    def dataset(self) -> Path:
        return self.data / "dataset"

    @cached_property
    def contract(self) -> dict:
        path = self.contract_path or CONTRACTS / "sources.json"
        return json.loads(path.read_text(encoding="utf-8"))

    @property
    def is_demo(self) -> bool:
        return self.contract.get("generated", False)

    @property
    def sources(self) -> list[Source]:
        return [Source(**{**s, "urls": tuple(s["urls"])}) for s in self.contract["sources"]]


def expected_columns(table: str) -> list[str]:
    return json.loads((CONTRACTS / "schemas.json").read_text(encoding="utf-8"))[table]


def reference(name: str) -> list[dict[str, str]]:
    text = (CONTRACTS / "reference" / f"{name}.csv").read_text(encoding="utf-8")
    return list(csv.DictReader(text.splitlines()))
