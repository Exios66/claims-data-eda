"""Download the CMS archives and prove they are the exact files in the contract."""

from __future__ import annotations

import hashlib
import shutil
import time
import urllib.request
import zipfile
import zlib
from pathlib import Path

from claims_pipeline.config import PipelineError, Source, Workspace

CHUNK = 1 << 20
HEADERS = {"User-Agent": "claims-pipeline/1.0 (public synthetic data)"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _download(url: str, part: Path, *, opener=urllib.request.urlopen) -> None:
    """Fetch url into part, resuming when the server honours byte ranges."""
    offset = part.stat().st_size if part.exists() else 0
    headers = {**HEADERS, **({"Range": f"bytes={offset}-"} if offset else {})}
    with opener(urllib.request.Request(url, headers=headers), timeout=120) as response:
        resumed = offset and getattr(response, "status", 200) == 206
        with part.open("ab" if resumed else "wb") as out:
            start = out.tell()
            shutil.copyfileobj(response, out, CHUNK)
            received = out.tell() - start
        # A dropped connection can look like a normal end of file. Raising keeps the
        # partial file, so the next attempt resumes where this one stopped.
        expected = response.headers.get("Content-Length")
        if expected and received < int(expected):
            raise ConnectionError(f"connection closed after {received:,} of {int(expected):,} bytes")


def fetch(source: Source, dest: Path, *, attempts: int = 3, pause: float = 5, opener=urllib.request.urlopen,
          log=print) -> None:
    """Try each mirror in order; accept only bytes whose SHA-256 matches the contract."""
    part = dest.with_suffix(".zip.part")
    for url in source.urls:
        for attempt in range(1, attempts + 1):
            try:
                _download(url, part, opener=opener)
            except OSError as exc:
                # 416 means the partial file is already as long as the remote one.
                if getattr(exc, "code", None) != 416:
                    log(f"    attempt {attempt}/{attempts} failed: {exc}")
                    if attempt < attempts:
                        time.sleep(pause * attempt)
                    continue
            if sha256_file(part) == source.archive_sha256:
                part.replace(dest)
                return
            log(f"    checksum mismatch from {url}; discarding")
            part.unlink()
    raise PipelineError(f"No mirror returned a valid copy of {source.archive}.")


def _crc32(path: Path) -> int:
    crc = 0
    with path.open("rb") as fh:
        while chunk := fh.read(CHUNK):
            crc = zlib.crc32(chunk, crc)
    return crc


def extract(source: Source, archive: Path, dest: Path) -> None:
    """Write the one contracted CSV, replacing a copy that is missing or differs from the archive."""
    with zipfile.ZipFile(archive) as zf:
        info = zf.getinfo(source.member)
        target = dest / source.member
        if target.exists() and target.stat().st_size == info.file_size and _crc32(target) == info.CRC:
            return
        part = target.with_suffix(".csv.part")
        with zf.open(info) as src, part.open("wb") as out:
            shutil.copyfileobj(src, out, CHUNK)
        part.replace(target)


def acquire(ws: Workspace, log=print) -> None:
    """Make every contracted CSV present in data/raw. Safe to rerun."""
    ws.raw.mkdir(parents=True, exist_ok=True)
    for source in ws.sources:
        archive = ws.raw / source.archive
        if archive.exists() and sha256_file(archive) == source.archive_sha256:
            log(f"  verified  {source.archive}")
        else:
            log(f"  download  {source.archive} ({source.archive_bytes / 1e6:.0f} MB)")
            fetch(source, archive, log=log)
        extract(source, archive, ws.raw)
