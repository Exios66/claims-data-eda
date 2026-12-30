"""Follow one record from a modelled row back to its line in a checksummed CMS file."""

from __future__ import annotations

import csv
import itertools

from claims_pipeline.config import PipelineError, Workspace, expected_columns
from claims_pipeline.warehouse import connect


def _read_line(path, line_number: int) -> str:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        line = next(itertools.islice(fh, line_number - 1, None), None)
    if line is None:
        raise PipelineError(f"{path.name} has no line {line_number}.")
    return line.rstrip("\r\n")


def trace(ws: Workspace, claim_key: str) -> dict:
    """Return the modelled row, its source position, and the untouched source line."""
    with connect(ws, read_only=True) as con:
        for table in ("fct_claim", "fct_drug_fill"):
            cur = con.execute(f"SELECT * FROM {table} WHERE claim_key = ?", [claim_key])
            columns = [d[0] for d in cur.description]
            if row := cur.fetchone():
                break
        else:
            raise PipelineError(f"No claim or fill with key {claim_key!r}. Keys look like carrier:887733386680966.")
        record = dict(zip(columns, row, strict=True))
        source = next(s for s in ws.sources if s.member == record["source_file"])
        # Line 1 is the header, so row 0 of the landed table is line 2.
        loaded = con.execute(
            f"SELECT * FROM landing.{source.id} WHERE rowid = ?", [record["source_line"] - 2]).fetchone()
    line = _read_line(ws.raw / source.member, record["source_line"])
    values = next(csv.reader([line]), [])
    # An edited file can have the wrong number of fields; report that as a mismatch, not a crash.
    fields = dict(zip(expected_columns(source.table), values, strict=False))
    source_id = fields.get("CLM_ID") or fields.get("PDE_ID")
    return {
        "claim_key": claim_key,
        "modelled_table": table,
        "modelled": {k: v for k, v in record.items() if k not in ("source_file", "source_line")},
        "source": {
            "archive": source.archive, "archive_sha256": source.archive_sha256,
            "file": source.member, "line": record["source_line"],
            # Every field on disk equals what was loaded, and the row is the one asked for.
            "matches": [v or "" for v in loaded] == values
            and (source_id, fields.get("DESYNPUF_ID")) == (claim_key.split(":")[1], record["bene_id"]),
            "fields": {k: v for k, v in fields.items() if v},
        },
    }
