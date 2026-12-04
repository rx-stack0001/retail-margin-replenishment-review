"""Download and unpack, tested against a local HTTP server (no internet needed)."""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import threading
import zipfile
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from retail_review import fetch
from retail_review.config import Config

CSV = b"invoice_id,ordered_on\nINV-1,2025-01-02\n"


def _zip(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


ARCHIVE = _zip({"export/part_0001.csv": CSV, "export/part_0002.csv": CSV, "README.txt": b"hi"})


class _Server:
    def __init__(self) -> None:
        self.failures_left = 0
        state = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if state.failures_left > 0:
                    state.failures_left -= 1
                    self.send_error(503)
                    return
                if self.path.endswith("/missing"):
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Last-Modified", "Mon, 01 Dec 2026 00:00:00 GMT")
                self.end_headers()
                self.wfile.write(ARCHIVE)

            def log_message(self, *args: object) -> None:
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


@pytest.fixture
def server() -> Iterator[_Server]:
    srv = _Server()
    yield srv
    srv.httpd.shutdown()


def test_download_streams_and_hashes(server: _Server, tmp_path: Path) -> None:
    size, digest, last_modified = fetch.download(f"{server.url}/x.zip", tmp_path / "x.zip")
    assert size == len(ARCHIVE)
    assert digest == hashlib.sha256(ARCHIVE).hexdigest()
    assert last_modified == "Mon, 01 Dec 2026 00:00:00 GMT"
    assert not (tmp_path / "x.zip.part").exists()


def test_download_retries_transient_errors(server: _Server, tmp_path: Path) -> None:
    server.failures_left = 2
    size, _, _ = fetch.download(f"{server.url}/x.zip", tmp_path / "x.zip", backoff_seconds=0)
    assert size == len(ARCHIVE)


def test_download_gives_up_after_the_last_attempt(server: _Server, tmp_path: Path) -> None:
    with pytest.raises(fetch.FetchError, match="after 2 attempts"):
        fetch.download(f"{server.url}/missing", tmp_path / "x.zip", retries=2, backoff_seconds=0)
    assert not (tmp_path / "x.zip").exists()


@pytest.mark.parametrize("url", ["http://example.com/data.zip", "file:///etc/passwd"])
def test_only_https_or_local_test_urls_are_allowed(url: str, tmp_path: Path) -> None:
    with pytest.raises(fetch.FetchError, match="non-HTTPS"):
        fetch.download(url, tmp_path / "x.zip")


def test_extract_flattens_csv_members(tmp_path: Path) -> None:
    archive = tmp_path / "a.zip"
    archive.write_bytes(ARCHIVE)
    stale = tmp_path / "out" / "old.csv"
    stale.parent.mkdir()
    stale.write_text("stale")
    files = fetch.extract_csv_parts(archive, tmp_path / "out")
    assert [f.name for f in files] == ["part_0001.csv", "part_0002.csv"]
    assert not stale.exists()  # earlier parts are replaced, not mixed in


def test_extract_rejects_path_traversal(tmp_path: Path) -> None:
    archive = tmp_path / "evil.zip"
    archive.write_bytes(_zip({"../evil.csv": CSV}))
    with pytest.raises(fetch.FetchError, match="Unsafe path"):
        fetch.extract_csv_parts(archive, tmp_path / "out")


def test_extract_accepts_a_plain_csv_and_rejects_other_files(tmp_path: Path) -> None:
    plain = tmp_path / "plain.zip"
    plain.write_bytes(CSV)
    assert [f.name for f in fetch.extract_csv_parts(plain, tmp_path / "a")] == ["plain.csv"]
    junk = tmp_path / "junk.zip"
    junk.write_bytes(b"\x00\x01\x02")
    with pytest.raises(fetch.FetchError, match="neither"):
        fetch.extract_csv_parts(junk, tmp_path / "b")
    empty = tmp_path / "empty.zip"
    empty.write_bytes(_zip({"notes.txt": b"x"}))
    with pytest.raises(fetch.FetchError, match="No CSV"):
        fetch.extract_csv_parts(empty, tmp_path / "c")


def test_fetch_years_writes_parts_and_a_manifest(
    server: _Server, tmp_path: Path, config: Config
) -> None:
    source = dataclasses.replace(config.source, download_url=f"{server.url}/{{dataset_id}}.zip")
    local = dataclasses.replace(config, source=source)
    records = fetch.fetch_years(local, [2025], raw_dir=tmp_path)
    assert records[0].dataset_id == 1262
    assert sorted(p.name for p in (tmp_path / "2025").glob("*.csv")) == [
        "part_0001.csv",
        "part_0002.csv",
    ]
    assert not (tmp_path / "iowa_liquor_sales_2025.zip").exists()
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["downloads"][0]["sha256"] == hashlib.sha256(ARCHIVE).hexdigest()
    assert manifest["source"]["licence"] == "CC BY 4.0"
