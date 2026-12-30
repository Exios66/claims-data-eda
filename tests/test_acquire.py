"""Downloads: only bytes that match the contract are ever accepted."""

from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import replace

import pytest

from claims_pipeline import acquire, demo
from claims_pipeline.config import PipelineError, Source, Workspace

GOOD = b"the exact archive bytes"
SOURCE = Source("x", "raw_inpatient", "a.zip", "a.csv", 1, len(GOOD), hashlib.sha256(GOOD).hexdigest(),
                ("http://first", "http://second"))


class Server:
    """A stand-in for urlopen that records requests and serves canned bodies."""

    def __init__(self, bodies: dict[str, bytes | Exception], *, ranges: bool = True,
                 drop_first_after: int | None = None):
        self.bodies, self.ranges, self.calls, self.drop = bodies, ranges, [], drop_first_after

    def __call__(self, request, timeout):
        body, start = self.bodies[request.full_url], request.get_header("Range")
        self.calls.append((request.full_url, start))
        if isinstance(body, Exception):
            raise body
        resume = bool(start) and self.ranges
        payload = body[int(start[6:-1]):] if resume else body
        response = io.BytesIO(payload[:self.drop] if len(self.calls) == 1 else payload)
        response.headers = {"Content-Length": str(len(payload))}
        response.status = 206 if resume else 200
        return response


def fetch(tmp_path, server):
    acquire.fetch(SOURCE, tmp_path / "a.zip", pause=0, opener=server, log=lambda _: None)
    return (tmp_path / "a.zip").read_bytes()


def test_wrong_bytes_fall_through_to_the_next_mirror(tmp_path):
    server = Server({"http://first": b"<html>not found</html>", "http://second": GOOD})
    assert fetch(tmp_path, server) == GOOD
    assert server.calls[-1] == ("http://second", None)


def test_wrong_bytes_everywhere_leave_nothing_behind(tmp_path):
    with pytest.raises(PipelineError, match=r"a\.zip"):
        fetch(tmp_path, Server({"http://first": b"bad", "http://second": OSError("down")}))
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("ranges", [True, False])
def test_partial_download_resumes_or_restarts(tmp_path, ranges):
    (tmp_path / "a.zip.part").write_bytes(GOOD[:5])
    assert fetch(tmp_path, Server({"http://first": GOOD}, ranges=ranges)) == GOOD


def test_dropped_connection_resumes_where_it_stopped(tmp_path):
    """Regression: a short read ended without an error, failed the checksum and threw the partial file away."""
    server = Server({"http://first": GOOD}, drop_first_after=9)
    assert fetch(tmp_path, server) == GOOD
    assert server.calls == [("http://first", None), ("http://first", "bytes=9-")]


def test_committed_contract_is_complete():
    sources = Workspace(None, None).sources
    assert len(sources) == 8
    assert sum(s.rows for s in sources if s.table != "raw_beneficiary") == 11_151_319
    for s in sources:
        assert len(s.archive_sha256) == 64
        assert s.urls


def test_deleted_csv_is_restored_from_the_verified_archive(tmp_path):
    """Regression: a verified archive used to skip extraction, so deleted CSVs never came back."""
    ws = demo.generate(tmp_path, beneficiaries=5)
    path = ws.raw / ws.sources[3].member
    original = path.read_bytes()
    path.unlink()
    acquire.acquire(ws, log=lambda _: None)
    assert path.read_bytes() == original


def test_tampered_archive_is_not_trusted(tmp_path):
    ws = demo.generate(tmp_path, beneficiaries=5)
    archive = ws.raw / ws.sources[0].archive
    with zipfile.ZipFile(archive, "a") as zf:
        zf.writestr("extra.txt", "tampered")
    with pytest.raises(PipelineError):
        acquire.acquire(ws, log=lambda _: None)


def test_truncated_csv_is_replaced(tmp_path):
    ws = demo.generate(tmp_path, beneficiaries=5)
    source = ws.sources[0]
    path = ws.raw / source.member
    original = path.read_bytes()
    path.write_bytes(original[:50])
    acquire.extract(replace(source), ws.raw / source.archive, ws.raw)
    assert path.read_bytes() == original


def test_edited_csv_of_the_same_size_is_replaced(tmp_path):
    """Regression: only the size was compared, so an edited digit went into the warehouse unnoticed."""
    ws = demo.generate(tmp_path, beneficiaries=5)
    path = ws.raw / ws.sources[0].member
    original = path.read_bytes()
    path.write_bytes(original[:-3] + b"9" + original[-2:])
    assert path.read_bytes() != original
    acquire.acquire(ws, log=lambda _: None)
    assert path.read_bytes() == original
