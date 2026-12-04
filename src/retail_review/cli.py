"""Command-line interface: ``retail-review <command>`` (or ``python -m retail_review``)."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from retail_review import __version__, outputs, pipeline, powerbi, synthetic
from retail_review.config import DEFAULT_CONFIG, Config, ConfigError, load_config
from retail_review.fetch import FetchError, fetch_years
from retail_review.schema import SchemaError

log = logging.getLogger("retail_review")

Handler = Callable[[argparse.Namespace, Config], int]


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(args.verbose, args.quiet)
    try:
        config = load_config(args.config)
        handler: Handler = args.handler
        return handler(args, config)
    except (
        ConfigError,
        FetchError,
        FileNotFoundError,
        SchemaError,
        pipeline.PipelineError,
        ValueError,
    ) as exc:
        log.error("%s", exc)
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="retail-review",
        description="Retail sales, margin and replenishment review on Iowa's public liquor data.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--config", type=Path, default=DEFAULT_CONFIG, help="pipeline configuration (TOML)"
    )
    noise = parser.add_mutually_exclusive_group()
    noise.add_argument("-v", "--verbose", action="store_true", help="show debug messages")
    noise.add_argument("-q", "--quiet", action="store_true", help="show warnings and errors only")
    commands = parser.add_subparsers(title="commands", required=True, metavar="COMMAND")

    fetch = commands.add_parser("fetch", help="download the yearly extracts from Iowa Data Hub")
    fetch.add_argument("--years", type=int, nargs="+", help="calendar years (default: all)")
    fetch.add_argument("--raw-dir", type=Path, help="where to unpack the CSV parts")
    fetch.add_argument("--keep-archive", action="store_true", help="keep the downloaded ZIPs")
    fetch.set_defaults(handler=_fetch)

    build = commands.add_parser("build", help="load raw files, run the SQL and write every output")
    build.add_argument("--raw-dir", type=Path, help="folder of raw CSV parts")
    build.add_argument("--threads", type=int, help="DuckDB threads (default: all cores)")
    _output_flags(build)
    build.set_defaults(handler=_build)

    rebuild = commands.add_parser(
        "outputs", help="rewrite the outputs from the existing warehouse (no reload)"
    )
    _output_flags(rebuild)
    rebuild.set_defaults(handler=_outputs)

    demo = commands.add_parser("demo", help="run everything on generated synthetic data")
    demo.add_argument(
        "--out", type=Path, default=Path("demo"), help="output folder (default: demo)"
    )
    demo.add_argument("--seed", type=int, default=synthetic.SyntheticSpec.seed)
    demo.add_argument(
        "--lines-per-month", type=int, default=synthetic.SyntheticSpec.lines_per_month
    )
    demo.add_argument("--no-workbook", action="store_true", help="skip the Excel model")
    demo.set_defaults(handler=_demo)

    bi = commands.add_parser(
        "export-powerbi", help="export the star schema as Parquet for BI tools"
    )
    bi.add_argument("--out", type=Path, help="output folder (default: <exports_dir>/powerbi)")
    bi.set_defaults(handler=_export_powerbi)

    check = commands.add_parser(
        "check-workbook", help="recalculate the Excel model in LibreOffice and read its checks"
    )
    check.add_argument("workbook", type=Path, nargs="?", help="default: the model in reports/")
    check.set_defaults(handler=_check_workbook)
    return parser


def _output_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--no-workbook", action="store_true", help="skip the Excel model")
    parser.add_argument("--no-site", action="store_true", help="skip the HTML report")
    parser.add_argument(
        "--no-readme", action="store_true", help="leave the README results block unchanged"
    )


# ----------------------------------------------------------------------------- handlers
def _fetch(args: argparse.Namespace, config: Config) -> int:
    records = fetch_years(config, args.years, raw_dir=args.raw_dir, keep_archive=args.keep_archive)
    total = sum(r.size_bytes for r in records)
    log.info("Fetched %s year(s), %.0f MB", len(records), total / 1e6)
    return 0


def _build(args: argparse.Namespace, config: Config) -> int:
    result = pipeline.build(config, raw_dir=args.raw_dir, threads=args.threads)
    _write(result, config, args)
    return 0


def _outputs(args: argparse.Namespace, config: Config) -> int:
    result = pipeline.load_result(config)
    _write(result, config, args)
    return 0


def _demo(args: argparse.Namespace, config: Config) -> int:
    out: Path = args.out.resolve()
    spec = synthetic.SyntheticSpec(seed=args.seed, lines_per_month=args.lines_per_month)
    raw = out / "raw"
    if raw.exists():
        for old in raw.glob("*/*.csv"):
            old.unlink()
    summary = synthetic.generate(raw, config.paths.seeds_dir, spec)
    demo_config = config.with_paths(
        raw_dir=raw,
        warehouse=out / "warehouse.duckdb",
        reports_dir=out / "reports",
        site_dir=out / "site",
        exports_dir=out / "exports",
    )
    result = pipeline.build(demo_config)
    written = outputs.write_all(
        result, demo_config, synthetic=True, update_readme=False, workbook=not args.no_workbook
    )
    found = int(result.tables["duplicate_lines_by_file"]["duplicate_rows"].sum())
    log.info(
        "Demo: planted %s duplicate lines, pipeline removed %s. Open %s",
        f"{summary.duplicate_rows:,}",
        f"{found:,}",
        written.site_index,
    )
    return 0 if found == summary.duplicate_rows else 1


def _export_powerbi(args: argparse.Namespace, config: Config) -> int:
    result = pipeline.load_result(config)
    out = args.out or config.paths.exports_dir / "powerbi"
    tables = powerbi.export(config.paths.warehouse, result, out)
    log.info("Exported %s tables to %s", len(tables), out)
    return 0


def _check_workbook(args: argparse.Namespace, config: Config) -> int:
    path = args.workbook or config.paths.reports_dir / outputs.WORKBOOK_NAME
    if not path.exists():
        raise FileNotFoundError(f"No workbook at {path}; run `retail-review build` first")
    check = outputs.check_workbook(path)
    if check is None:
        log.error("LibreOffice (soffice) is not installed, so the workbook cannot be recalculated")
        return 2
    log.info("%s: %s, %s formula error(s)", path.name, check.overall, check.formula_errors)
    return 0 if check.passed else 1


def _write(result: pipeline.BuildResult, config: Config, args: argparse.Namespace) -> None:
    outputs.write_all(
        result,
        config,
        update_readme=not args.no_readme,
        workbook=not args.no_workbook,
        build_site=not args.no_site,
    )


def _configure_logging(verbose: bool, quiet: bool) -> None:
    level = logging.DEBUG if verbose else logging.WARNING if quiet else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
        force=True,
    )


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
