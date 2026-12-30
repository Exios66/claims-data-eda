"""Command line for the pipeline. Each stage can run alone; `run` does them all."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import duckdb

from claims_pipeline import __version__, acquire, dataset, demo, lineage, quality, report, warehouse
from claims_pipeline.config import PipelineError, Workspace

try:
    import resource
except ImportError:  # Windows has no resource module; the pipeline runs without the memory figure.
    resource = None


def _peak_memory_mb() -> int | None:
    if resource is None:
        return None
    # ru_maxrss is kilobytes on Linux and bytes on macOS.
    unit = 1e6 if sys.platform == "darwin" else 1e3
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / unit)


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, default=str) + "\n", encoding="utf-8")


def do_acquire(ws: Workspace, _args) -> int:
    print("Acquire")
    acquire.acquire(ws)
    return 0


def do_build(ws: Workspace, args) -> int:
    print("Build")
    started = time.perf_counter()
    record = warehouse.build(ws, memory_limit=args.memory)
    record["seconds"] = round(time.perf_counter() - started, 1)
    record["peak_memory_mb"] = _peak_memory_mb()
    _write(ws.data / "build.json", record)
    memory = f"{record['peak_memory_mb']:,} MB" if record["peak_memory_mb"] else "not measured"
    print(f"  done in {record['seconds']}s, peak memory {memory}")
    return 0


def do_check(ws: Workspace, _args) -> int:
    print("Check")
    with warehouse.connect(ws, read_only=True) as con:
        results = quality.run_checks(con, ws)
    _write(ws.reports / "quality.json", results)
    marks = {"pass": "ok   ", "known_issue": "known", "fail": "FAIL "}
    for r in results["checks"]:
        rate = f"{r['rate']:.4%}" if r["total"] else "no rows"
        print(f"  {marks[r['status']]} {r['id']:<32} {r['failing']:>9,} of {r['total']:>11,}  {rate}")
    s = results["summary"]
    print(f"  {s['pass']} passed, {s['known_issue']} known issues within limits, {s['fail']} failed")
    return 1 if s["fail"] else 0


def do_dataset(ws: Workspace, args) -> int:
    print("Dataset")
    with warehouse.connect(ws, read_only=True) as con:
        m = dataset.build_dataset(con, ws, n=args.n, seed=args.seed)
    print(f"  {m['documents']} documents, {m['strata_covered']}/{m['strata_total']} strata covered, "
          f"{m['documents_with_all_values_verbatim']} with every answer word for word")
    return 0


def do_report(ws: Workspace, _args) -> int:
    print("Report")
    for path in report.write_reports(ws):
        print(f"  wrote {path}")
    return 0


def do_run(ws: Workspace, args) -> int:
    """Every stage in order, stopping at the first failure."""
    stages = (do_build, do_check, do_dataset, do_report)
    if not ws.is_demo:
        stages = (do_acquire, *stages)
    for stage in stages:
        if code := stage(ws, args):
            return code
    return 0


def do_demo(ws: Workspace, args) -> int:
    folder = args.output or ws.data / "demo"
    print(f"Generating a made-up corpus in {folder}")
    return do_run(demo.generate(folder), args)


def do_trace(ws: Workspace, args) -> int:
    result = lineage.trace(ws, args.claim_key)
    if args.json:
        print(json.dumps(result, indent=2, default=str))
        return 0 if result["source"]["matches"] else 1
    src = result["source"]
    verdict = "source line is identical to the row that was loaded" if src["matches"] else "MISMATCH"
    print(f"{result['claim_key']}\n  model     {result['modelled_table']}"
          f"\n  file      {src['file']}, line {src['line']:,}\n  archive   {src['archive']}"
          f"\n  sha256    {src['archive_sha256']}"
          f"\n  verified  {verdict}\n\nSource fields")
    for key, value in src["fields"].items():
        print(f"  {key:<28} {value}")
    return 0 if src["matches"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="claims-pipeline", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--data", type=Path, default=Path("data"), help="data folder (default: data)")
    parser.add_argument("--reports", type=Path, default=Path("reports"), help="report folder (default: reports)")
    parser.add_argument("--contract", type=Path, help="source contract to use in place of the committed CMS one")
    sub = parser.add_subparsers(dest="command", required=True)

    def command(name: str, handler, text: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=text, description=text)
        p.set_defaults(handler=handler, n=400, seed=42, memory=None)
        return p

    command("demo", do_demo, "Run every stage on a small made-up corpus, no download").add_argument(
        "--output", type=Path, help="folder to use (default: data/demo)")
    run = command("run", do_run, "Run every stage on the full CMS corpus")
    build = command("build", do_build, "Build the warehouse and Parquet tables")
    for p in (run, build):
        p.add_argument("--memory", metavar="LIMIT", help="cap DuckDB's memory, for example 2GB; slower, same result")
    for p in (run, command("dataset", do_dataset, "Draw the stratified document sample")):
        p.add_argument("--n", type=int, help="documents to sample (default: 400)")
        p.add_argument("--seed", type=int, help="sampling seed (default: 42)")
    command("acquire", do_acquire, "Download the CMS archives and verify their checksums")
    command("check", do_check, "Run the data-quality checks; exit 1 on any failure")
    command("report", do_report, "Write the reports, figures and site")
    p = command("trace", do_trace, "Show the source line behind one claim or fill")
    p.add_argument("claim_key", help="for example carrier:887733386680966")
    p.add_argument("--json", action="store_true", help="print JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    ws = Workspace(data=args.data, reports=args.reports, contract_path=args.contract)
    try:
        return args.handler(ws, args)
    except (PipelineError, duckdb.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
