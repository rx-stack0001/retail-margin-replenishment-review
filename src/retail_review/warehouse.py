"""A thin DuckDB wrapper: load raw files and seeds, set variables, run the numbered SQL files."""

from __future__ import annotations

import csv
import logging
import re
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import TracebackType
from typing import Any

import duckdb
import pandas as pd

from retail_review.schema import map_columns, select_list

log = logging.getLogger(__name__)

_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")
VariableValue = date | bool | int | float | str | Sequence[str]


@dataclass(frozen=True)
class RawLoad:
    files: int
    rows: int
    unmapped_headers: tuple[str, ...]


class Warehouse:
    """Owns one DuckDB connection. Use as a context manager."""

    def __init__(self, path: Path | str = ":memory:", *, threads: int | None = None) -> None:
        if isinstance(path, Path):
            path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.con = duckdb.connect(str(path))
        if threads:
            self.con.execute(f"SET threads = {int(threads)}")
        self.con.execute("SET preserve_insertion_order = true")

    def __enter__(self) -> Warehouse:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self.con.close()

    # ------------------------------------------------------------------ loading
    def load_raw(self, raw_dir: Path) -> RawLoad:
        """Load every CSV part under ``raw_dir`` into ``raw_order_lines`` with canonical names."""
        files = sorted(raw_dir.glob("*/*.csv")) + sorted(raw_dir.glob("*.csv"))
        if not files:
            raise FileNotFoundError(
                f"No CSV files under {raw_dir}. Run `retail-review fetch` or `retail-review demo`."
            )
        headers = _read_header(files[0])
        for other in files[1:]:
            if _read_header(other) != headers:
                raise ValueError(f"{other.name} has different columns from {files[0].name}")
        mapping = map_columns(headers)
        unmapped = tuple(h for h in headers if h not in mapping)
        file_list = ", ".join(_sql_string(str(f)) for f in files)
        self.con.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE raw_order_lines AS
            SELECT
                row_number() OVER () AS raw_row_id,
                parse_filename(filename) AS source_file,
                {select_list(mapping)}
            FROM read_csv(
                [{file_list}],
                header = true,
                all_varchar = true,
                filename = true,
                quote = '"',
                escape = '"'
            )
            """
        )
        rows = int(self.scalar("SELECT count(*) FROM raw_order_lines"))
        log.info("Loaded %s rows from %s file(s)", f"{rows:,}", len(files))
        return RawLoad(files=len(files), rows=rows, unmapped_headers=unmapped)

    def load_seed(self, name: str, csv_path: Path) -> None:
        """Load a seed CSV (every column as text) into ``seed_<name>``."""
        _check_identifier(name)
        source = _sql_string(str(csv_path))
        self.con.execute(
            f"CREATE OR REPLACE TABLE seed_{name} AS "
            f"SELECT * FROM read_csv({source}, header = true, all_varchar = true)"
        )

    # ------------------------------------------------------------------ SQL
    def set_variables(self, values: Mapping[str, VariableValue]) -> None:
        for name, value in values.items():
            _check_identifier(name)
            self.con.execute(f"SET VARIABLE {name} = {_sql_literal(value)}")

    def run_file(self, path: Path) -> float:
        """Execute every statement in a SQL file; return elapsed seconds."""
        started = time.perf_counter()
        self.con.execute(path.read_text(encoding="utf-8"))
        elapsed = time.perf_counter() - started
        log.info("%-32s %6.1fs", path.name, elapsed)
        return elapsed

    def df(self, sql: str, params: Sequence[Any] | None = None) -> pd.DataFrame:
        return self.con.execute(sql, params or []).df()

    def table(self, name: str) -> pd.DataFrame:
        _check_identifier(name)
        return self.con.execute(f"SELECT * FROM {name}").df()

    def scalar(self, sql: str, params: Sequence[Any] | None = None) -> Any:
        row = self.con.execute(sql, params or []).fetchone()
        return None if row is None else row[0]

    def export_parquet(self, table: str, path: Path) -> None:
        _check_identifier(table)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.con.execute(f"COPY {table} TO {_sql_string(str(path))} (FORMAT parquet)")


@contextmanager
def open_warehouse(path: Path | str, *, threads: int | None = None) -> Iterator[Warehouse]:
    warehouse = Warehouse(path, threads=threads)
    try:
        yield warehouse
    finally:
        warehouse.close()


def _read_header(path: Path) -> list[str]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return next(csv.reader(handle))


def _check_identifier(name: str) -> None:
    if not _IDENTIFIER.match(name):
        raise ValueError(f"Invalid identifier: {name!r}")


def _sql_string(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _sql_literal(value: VariableValue) -> str:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, date):
        return f"DATE '{value.isoformat()}'"
    if isinstance(value, int | float):
        return repr(value)
    if isinstance(value, str):
        return _sql_string(value)
    return "[" + ", ".join(_sql_string(str(v)) for v in value) + "]::VARCHAR[]"
