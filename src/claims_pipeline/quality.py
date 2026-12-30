"""Run the declared data-quality checks and record the results."""

from __future__ import annotations

import tomllib
from collections import Counter
from dataclasses import dataclass

import duckdb

from claims_pipeline.config import CONTRACTS, Workspace


@dataclass(frozen=True)
class Check:
    id: str
    dimension: str
    table: str
    rule: str
    max_rate: float
    sql: str
    note: str = ""
    scope: str = "any"


def load_checks() -> list[Check]:
    raw = tomllib.loads((CONTRACTS / "checks.toml").read_text(encoding="utf-8"))
    return [Check(**c) for c in raw["check"]]


def evaluate(check: Check, failing: int, total: int) -> str:
    """pass, known_issue (within the recorded ceiling) or fail.

    An empty table fails: a check that looked at nothing has shown nothing.
    """
    if not total:
        return "fail"
    if failing == 0:
        return "pass"
    return "known_issue" if failing / total <= check.max_rate else "fail"


def run_checks(con: duckdb.DuckDBPyConnection, ws: Workspace, checks: list[Check] | None = None) -> dict:
    results = []
    for check in checks if checks is not None else load_checks():
        if check.scope == "cms" and ws.is_demo:
            continue
        failing, total = con.execute(check.sql).fetchone()
        results.append(
            {
                "id": check.id, "dimension": check.dimension, "table": check.table, "rule": check.rule,
                "failing": int(failing), "total": int(total),
                "rate": failing / total if total else None,
                "max_rate": check.max_rate,
                "status": evaluate(check, failing, total),
                "note": check.note,
            }
        )
    counts = Counter(r["status"] for r in results)
    return {
        "dataset": ws.contract["dataset"],
        "summary": {status: counts.get(status, 0) for status in ("pass", "known_issue", "fail")},
        "checks": results,
    }
