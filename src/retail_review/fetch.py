"""Download the yearly Iowa Data Hub extracts and unpack their CSV parts.

Each yearly endpoint returns a ZIP archive of CSV parts. Downloads stream to disk with a SHA-256
digest, retry with exponential back-off, and are written atomically (``.part`` file, then rename).
A ``manifest.json`` beside the data records what was fetched, when, and its checksum, so a run can
be traced back to the exact files it used.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import time
import urllib.request
import zipfile
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse

from retail_review.config import Config

log = logging.getLogger(__name__)

USER_AGENT = "retail-margin-replenishment-review/1.0 (open-source portfolio project)"
_CHUNK_BYTES = 1 << 20
_LOCAL_HOSTS = {"127.0.0.1", "localhost"}


class FetchError(RuntimeError):
    """Raised when a download or an archive cannot be used."""


@dataclass(frozen=True)
class DownloadRecord:
    year: int
    dataset_id: int
    url: str
    landing_page: str
    downloaded_at: str
    size_bytes: int
    sha256: str
    last_modified: str | None
    csv_files: list[str]


def fetch_years(
    config: Config,
    years: Iterable[int] | None = None,
    *,
    raw_dir: Path | None = None,
    keep_archive: bool = False,
    retries: int = 3,
    timeout: float = 300.0,
    backoff_seconds: float = 2.0,
) -> list[DownloadRecord]:
    """Download and unpack each requested year; return what was fetched."""
    target = raw_dir or config.paths.raw_dir
    target.mkdir(parents=True, exist_ok=True)
    records = []
    for year in sorted(years or config.source.datasets):
        url = config.source.download_url_for(year)
        archive = target / f"iowa_liquor_sales_{year}.zip"
        log.info("Downloading %s -> %s", url, archive)
        size, digest, last_modified = download(
            url, archive, retries=retries, timeout=timeout, backoff_seconds=backoff_seconds
        )
        csv_files = extract_csv_parts(archive, target / str(year))
        if not keep_archive:
            archive.unlink()
        records.append(
            DownloadRecord(
                year=year,
                dataset_id=config.source.datasets[year],
                url=url,
                landing_page=config.source.landing_url_for(year),
                downloaded_at=datetime.now(UTC).isoformat(timespec="seconds"),
                size_bytes=size,
                sha256=digest,
                last_modified=last_modified,
                csv_files=[f.name for f in csv_files],
            )
        )
        log.info("%s: %s CSV part(s), %.1f MB", year, len(csv_files), size / 1e6)
    write_manifest(target / "manifest.json", records, config)
    return records


def download(
    url: str,
    destination: Path,
    *,
    retries: int = 3,
    timeout: float = 300.0,
    backoff_seconds: float = 2.0,
) -> tuple[int, str, str | None]:
    """Stream ``url`` to ``destination``. Returns (bytes, sha256 hex digest, Last-Modified)."""
    _require_safe_url(url)
    partial = destination.with_name(destination.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310
    for attempt in range(1, retries + 1):
        try:
            digest = hashlib.sha256()
            size = 0
            # Scheme and host were validated above, so urlopen cannot reach file:// or similar.
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
                last_modified = response.headers.get("Last-Modified")
                with partial.open("wb") as out:
                    while chunk := response.read(_CHUNK_BYTES):
                        out.write(chunk)
                        digest.update(chunk)
                        size += len(chunk)
            partial.replace(destination)
            return size, digest.hexdigest(), last_modified
        except (HTTPError, URLError, TimeoutError, ConnectionError) as exc:
            partial.unlink(missing_ok=True)
            if attempt == retries:
                raise FetchError(f"Download failed after {retries} attempts: {url}: {exc}") from exc
            wait = backoff_seconds * 2 ** (attempt - 1)
            log.warning("Attempt %s for %s failed (%s); retrying in %.0fs", attempt, url, exc, wait)
            time.sleep(wait)
    raise FetchError(f"Download failed: {url}")  # pragma: no cover - loop always returns or raises


def extract_csv_parts(archive: Path, target_dir: Path) -> list[Path]:
    """Unpack the CSV members of ``archive`` into ``target_dir``, replacing earlier parts.

    Member names are flattened and checked, so a crafted archive cannot write outside the target
    folder. A plain CSV (no archive) is copied as a single part.
    """
    if target_dir.exists():
        for old in target_dir.glob("*.csv"):
            old.unlink()
    target_dir.mkdir(parents=True, exist_ok=True)

    if not zipfile.is_zipfile(archive):
        with archive.open("rb") as handle:
            head = handle.read(4096)
        if b"," not in head:
            raise FetchError(f"{archive} is neither a ZIP archive nor a CSV file")
        single = target_dir / f"{archive.stem}.csv"
        shutil.copyfile(archive, single)
        return [single]

    written: list[Path] = []
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            name = PurePosixPath(member.filename)
            if member.is_dir() or name.suffix.lower() != ".csv":
                continue
            if name.is_absolute() or ".." in name.parts:
                raise FetchError(f"Unsafe path in archive {archive}: {member.filename}")
            out_path = target_dir / name.name
            with bundle.open(member) as src, out_path.open("wb") as dst:
                shutil.copyfileobj(src, dst, _CHUNK_BYTES)
            written.append(out_path)
    if not written:
        raise FetchError(f"No CSV files inside {archive}")
    return sorted(written)


def write_manifest(path: Path, records: list[DownloadRecord], config: Config) -> None:
    payload = {
        "source": {
            "publisher": config.source.publisher,
            "licence": config.source.licence,
            "licence_url": config.source.licence_url,
        },
        "downloads": [asdict(r) for r in records],
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _require_safe_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme == "https":
        return
    if parsed.scheme == "http" and parsed.hostname in _LOCAL_HOSTS:
        return  # allowed for the test suite's local server only
    raise FetchError(f"Refusing to download from a non-HTTPS URL: {url}")
