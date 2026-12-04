"""Typed, validated configuration loaded from ``config/pipeline.toml``."""

from __future__ import annotations

import dataclasses
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

DEFAULT_CONFIG = Path("config/pipeline.toml")
_T = TypeVar("_T")


class ConfigError(ValueError):
    """Raised when the configuration file is missing a value or holds an invalid one."""


@dataclass(frozen=True)
class SourceConfig:
    download_url: str
    landing_url: str
    publisher: str
    licence: str
    licence_url: str
    datasets: dict[int, int]

    def download_url_for(self, year: int) -> str:
        return self.download_url.format(dataset_id=self._dataset_id(year))

    def landing_url_for(self, year: int) -> str:
        return self.landing_url.format(dataset_id=self._dataset_id(year))

    def _dataset_id(self, year: int) -> int:
        try:
            return self.datasets[year]
        except KeyError as exc:
            known = ", ".join(str(y) for y in sorted(self.datasets))
            raise ConfigError(f"No dataset id configured for {year}. Known years: {known}") from exc


@dataclass(frozen=True)
class AnalysisConfig:
    ttm_months: int = 12
    abc_a_share: float = 0.80
    abc_b_share: float = 0.95
    long_tail_max_stores: int = 10
    long_tail_max_weeks: int = 13
    long_tail_excluded_groups: tuple[str, ...] = ("Packages & special orders",)
    one_off_item_pattern: str = "BUY THE BARREL"
    substitution_rates: tuple[float, ...] = (0.0, 0.5, 0.8)
    price_rounding_threshold: float = 0.90


@dataclass(frozen=True)
class ReplenishmentConfig:
    lead_time_weeks: float = 2.0
    service_level: float = 0.95
    top_n_skus: int = 50


@dataclass(frozen=True)
class ForecastConfig:
    holdout_months: int = 4
    cv_folds: int = 3
    horizon_months: int = 3
    season_length: int = 12
    interval: float = 0.80


@dataclass(frozen=True)
class Paths:
    root: Path
    raw_dir: Path
    warehouse: Path
    reports_dir: Path
    site_dir: Path
    exports_dir: Path

    @property
    def sql_dir(self) -> Path:
        return self.root / "sql"

    @property
    def seeds_dir(self) -> Path:
        return self.root / "seeds"


@dataclass(frozen=True)
class Config:
    source: SourceConfig
    paths: Paths
    analysis: AnalysisConfig
    replenishment: ReplenishmentConfig
    forecast: ForecastConfig

    def with_paths(self, **changes: Path) -> Config:
        """Return a copy with some paths replaced (used by the CLI and tests)."""
        return dataclasses.replace(self, paths=dataclasses.replace(self.paths, **changes))


def load_config(path: Path | None = None) -> Config:
    """Read and validate the pipeline configuration.

    Relative paths inside the file resolve against the project root, which is the parent of the
    folder holding the file (``<root>/config/pipeline.toml``).
    """
    config_path = (path or DEFAULT_CONFIG).resolve()
    if not config_path.is_file():
        raise ConfigError(f"Configuration file not found: {config_path}")
    with config_path.open("rb") as handle:
        raw = tomllib.load(handle)
    root = config_path.parent.parent

    try:
        source_raw = raw["source"]
        source = SourceConfig(
            download_url=str(source_raw["download_url"]),
            landing_url=str(source_raw["landing_url"]),
            publisher=str(source_raw["publisher"]),
            licence=str(source_raw["licence"]),
            licence_url=str(source_raw["licence_url"]),
            datasets={int(year): int(ds) for year, ds in source_raw["datasets"].items()},
        )
        paths_raw = raw["paths"]
        paths = Paths(
            root=root,
            raw_dir=_resolve(root, paths_raw["raw_dir"]),
            warehouse=_resolve(root, paths_raw["warehouse"]),
            reports_dir=_resolve(root, paths_raw["reports_dir"]),
            site_dir=_resolve(root, paths_raw["site_dir"]),
            exports_dir=_resolve(root, paths_raw["exports_dir"]),
        )
    except KeyError as exc:
        raise ConfigError(f"Missing configuration key: {exc}") from exc

    analysis = _build(AnalysisConfig, raw.get("analysis", {}))
    replenishment = _build(ReplenishmentConfig, raw.get("replenishment", {}))
    forecast = _build(ForecastConfig, raw.get("forecast", {}))
    config = Config(source, paths, analysis, replenishment, forecast)
    validate(config)
    return config


def validate(config: Config) -> None:
    """Check that every parameter is in a usable range; raise ConfigError otherwise."""
    a = config.analysis
    problems: list[str] = []
    if not 0 < a.abc_a_share < a.abc_b_share < 1:
        problems.append("analysis: need 0 < abc_a_share < abc_b_share < 1")
    if a.ttm_months < 1:
        problems.append("analysis: ttm_months must be at least 1")
    if a.long_tail_max_stores < 0 or a.long_tail_max_weeks < 0:
        problems.append("analysis: long-tail thresholds cannot be negative")
    if not a.substitution_rates or any(not 0 <= r <= 1 for r in a.substitution_rates):
        problems.append("analysis: substitution_rates must be between 0 and 1")
    if not 0 < a.price_rounding_threshold <= 1:
        problems.append("analysis: price_rounding_threshold must be in (0, 1]")
    try:
        re.compile(a.one_off_item_pattern)
    except re.error as exc:
        problems.append(f"analysis: one_off_item_pattern is not a valid regular expression ({exc})")
    r = config.replenishment
    if not 0.5 <= r.service_level < 1:
        problems.append("replenishment: service_level must be in [0.5, 1)")
    if r.lead_time_weeks <= 0 or r.top_n_skus < 1:
        problems.append("replenishment: lead_time_weeks and top_n_skus must be positive")
    f = config.forecast
    if f.holdout_months < 1 or f.cv_folds < 1 or f.horizon_months < 1 or f.season_length < 2:
        problems.append("forecast: holdout, folds, horizon and season length must be positive")
    if not 0 < f.interval < 1:
        problems.append("forecast: interval must be between 0 and 1")
    if problems:
        raise ConfigError("; ".join(problems))


def _resolve(root: Path, value: Any) -> Path:
    candidate = Path(str(value))
    return candidate if candidate.is_absolute() else root / candidate


def _build(cls: type[_T], values: dict[str, Any]) -> _T:
    fields = {f.name: f for f in dataclasses.fields(cls)}  # type: ignore[arg-type]
    unknown = set(values) - set(fields)
    if unknown:
        raise ConfigError(f"Unknown keys for {cls.__name__}: {', '.join(sorted(unknown))}")
    kwargs: dict[str, Any] = {}
    for name, value in values.items():
        default = fields[name].default
        kwargs[name] = tuple(value) if isinstance(default, tuple) else value
    return cls(**kwargs)
