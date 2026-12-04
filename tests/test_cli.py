from __future__ import annotations

from pathlib import Path

import pytest

from retail_review import __version__
from retail_review.cli import build_parser, main

ROOT = Path(__file__).resolve().parents[1]
CONFIG = str(ROOT / "config" / "pipeline.toml")


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_every_command_is_registered() -> None:
    parser = build_parser()
    for command in ("fetch", "build", "outputs", "demo", "export-powerbi", "check-workbook"):
        args = parser.parse_args([command] if command != "check-workbook" else [command, "x"])
        assert callable(args.handler)


def test_a_missing_config_file_exits_with_an_error(tmp_path: Path) -> None:
    assert main(["--config", str(tmp_path / "missing.toml"), "outputs"]) == 1


def test_check_workbook_needs_an_existing_file(tmp_path: Path) -> None:
    assert main(["--config", CONFIG, "check-workbook", str(tmp_path / "none.xlsx")]) == 1


@pytest.mark.slow
def test_demo_runs_end_to_end(tmp_path: Path) -> None:
    out = tmp_path / "demo"
    code = main(["--config", CONFIG, "-q", "demo", "--out", str(out), "--lines-per-month", "900"])
    assert code == 0  # the command fails if the pipeline misses a planted duplicate
    assert (out / "site" / "index.html").exists()
    assert (out / "reports" / "metrics.json").exists()
    assert (out / "reports" / "retail_margin_replenishment_model.xlsx").exists()
