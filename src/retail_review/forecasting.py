"""Monthly demand forecasts, scored by rolling-origin backtests against a seasonal-naive baseline.

For each series (each category group, plus the total):

1. **Backtest.** Cut the history at ``cv_folds`` origins. At each origin, fit a small family of
   exponential-smoothing (ETS) models on the months before it, keep the one with the lowest AICc,
   and forecast the next ``holdout_months``. Do the same with the seasonal-naive baseline
   ("same month last year"). With 3 folds of 4 months the backtest covers a full year, peak
   season included.
2. **Pick a champion.** The model with the lower backtest WAPE wins. If ETS cannot beat the
   baseline, the baseline is the forecast, and the report says so.
3. **Forecast.** Refit the champion on every month and forecast ``horizon_months`` ahead. The
   band around it comes from the champion's own backtest errors (an empirical interval), so it
   reflects how wrong the method has actually been.
"""

from __future__ import annotations

import logging
import warnings
from dataclasses import dataclass

import numpy as np
import pandas as pd
from statsmodels.tsa.exponential_smoothing.ets import ETSModel

from retail_review.config import ForecastConfig
from retail_review.frames import row_at_min

log = logging.getLogger(__name__)

EXCLUDED_GROUPS = frozenset({"Unclassified", "Unmapped"})
ETS = "ETS"
NAIVE = "Seasonal naive"


@dataclass(frozen=True)
class EtsSpec:
    error: str
    trend: str | None
    damped: bool
    seasonal: str

    @property
    def label(self) -> str:
        trend = "N" if self.trend is None else ("Ad" if self.damped else "A")
        return f"ETS({self.error[0].upper()},{trend},{self.seasonal[0].upper()})"


CANDIDATES: tuple[EtsSpec, ...] = (
    EtsSpec("add", None, False, "mul"),
    EtsSpec("add", "add", True, "mul"),
    EtsSpec("mul", None, False, "mul"),
    EtsSpec("mul", "add", True, "mul"),
    EtsSpec("add", None, False, "add"),
)


@dataclass(frozen=True)
class ForecastResult:
    backtest: pd.DataFrame  # month_start, category_group, fold, actual, ets, seasonal_naive
    accuracy: pd.DataFrame  # category_group, model, wape, mape, bias, is_champion
    future: pd.DataFrame  # month_start, category_group, forecast, lower, upper, model, spec
    skipped: dict[str, str]  # category_group -> reason


def wape(actual: np.ndarray, predicted: np.ndarray) -> float:
    """Weighted absolute percentage error: sum |error| / sum |actual|."""
    denominator = float(np.abs(actual).sum())
    if denominator == 0:
        raise ValueError("WAPE is undefined when every actual value is zero")
    return float(np.abs(actual - predicted).sum() / denominator)


def mape(actual: np.ndarray, predicted: np.ndarray) -> float:
    """Mean absolute percentage error; undefined if any actual value is zero."""
    if np.any(actual == 0):
        raise ValueError("MAPE is undefined when an actual value is zero")
    return float(np.mean(np.abs((actual - predicted) / actual)))


def bias(actual: np.ndarray, predicted: np.ndarray) -> float:
    """Signed error as a share of actuals: positive means the model over-forecasts."""
    return float((predicted - actual).sum() / actual.sum())


def seasonal_naive(history: pd.Series, horizon: int, season_length: int) -> np.ndarray:
    """Forecast each future month as the same month one season earlier."""
    if len(history) < season_length:
        raise ValueError("Seasonal naive needs at least one full season of history")
    last_season = history.to_numpy(dtype=float)[-season_length:]
    return np.array([last_season[i % season_length] for i in range(horizon)], dtype=float)


def fit_best_ets(series: pd.Series, season_length: int) -> tuple[EtsSpec, object]:
    """Fit every candidate and return the specification and results with the lowest AICc."""
    best: tuple[float, EtsSpec, object] | None = None
    for spec in CANDIDATES:
        model = ETSModel(
            series,
            error=spec.error,
            trend=spec.trend,
            damped_trend=spec.damped,
            seasonal=spec.seasonal,
            seasonal_periods=season_length,
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # optimiser convergence chatter
            try:
                results = model.fit(disp=False)
            except (ValueError, np.linalg.LinAlgError) as exc:
                log.debug("%s failed: %s", spec.label, exc)
                continue
        score = float(results.aicc)
        if np.isfinite(score) and (best is None or score < best[0]):
            best = (score, spec, results)
    if best is None:
        raise RuntimeError("No ETS candidate could be fitted")
    return best[1], best[2]


def ets_forecast(series: pd.Series, horizon: int, season_length: int) -> tuple[np.ndarray, str]:
    spec, results = fit_best_ets(series, season_length)
    values: np.ndarray = np.asarray(results.forecast(horizon), dtype=np.float64)  # type: ignore[attr-defined]
    return values, spec.label


def backtest_series(series: pd.Series, group: str, config: ForecastConfig) -> pd.DataFrame:
    """Rolling-origin backtest: the last ``cv_folds x holdout_months`` months, fold by fold."""
    h, s, k = config.holdout_months, config.season_length, config.cv_folds
    rows = []
    for fold in range(k):
        test_end = len(series) - (k - 1 - fold) * h
        train, test = series.iloc[: test_end - h], series.iloc[test_end - h : test_end]
        ets_values, spec = ets_forecast(train, h, s)
        naive_values = seasonal_naive(train, h, s)
        rows.append(
            pd.DataFrame(
                {
                    "month_start": test.index,
                    "category_group": group,
                    "fold": fold + 1,
                    "actual": test.to_numpy(dtype=float),
                    "ets": ets_values,
                    "ets_spec": spec,
                    "seasonal_naive": naive_values,
                }
            )
        )
    return pd.concat(rows, ignore_index=True)


def score_backtest(backtest: pd.DataFrame, group: str) -> pd.DataFrame:
    actual = backtest["actual"].to_numpy(dtype=float)
    rows = []
    for model, column in ((ETS, "ets"), (NAIVE, "seasonal_naive")):
        predicted = backtest[column].to_numpy(dtype=float)
        rows.append(
            {
                "category_group": group,
                "model": model,
                "wape": wape(actual, predicted),
                "mape": mape(actual, predicted),
                "bias": bias(actual, predicted),
            }
        )
    accuracy = pd.DataFrame(rows)
    champion = row_at_min(accuracy, "wape")["model"]
    accuracy["is_champion"] = accuracy["model"] == champion
    return accuracy


def forecast_ahead(
    series: pd.Series, group: str, champion: str, backtest: pd.DataFrame, config: ForecastConfig
) -> pd.DataFrame:
    """Refit the champion on the whole series; band = backtest absolute % error quantile."""
    horizon, s = config.horizon_months, config.season_length
    if champion == ETS:
        point, spec = ets_forecast(series, horizon, s)
        errors = backtest["ets"] / backtest["actual"] - 1
    else:
        point, spec = seasonal_naive(series, horizon, s), "same month last year"
        errors = backtest["seasonal_naive"] / backtest["actual"] - 1
    spread = float(np.quantile(np.abs(errors.to_numpy(dtype=float)), config.interval))
    index = pd.date_range(series.index[-1] + pd.offsets.MonthBegin(1), periods=horizon, freq="MS")
    return pd.DataFrame(
        {
            "month_start": index,
            "category_group": group,
            "forecast": point,
            "lower": point * (1 - spread),
            "upper": point * (1 + spread),
            "model": champion,
            "spec": spec,
        }
    )


def run(monthly: pd.DataFrame, config: ForecastConfig, value: str = "net_sales") -> ForecastResult:
    """Backtest and forecast every category group in ``monthly``.

    ``monthly`` needs the columns month_start, category_group and ``value``.
    """
    minimum = 2 * config.season_length + config.cv_folds * config.holdout_months
    backtests, accuracies, futures = [], [], []
    skipped: dict[str, str] = {}
    for group, frame in monthly.groupby("category_group", sort=True):
        name = str(group)
        series = (
            frame.assign(month_start=pd.to_datetime(frame["month_start"]))
            .set_index("month_start")[value]
            .astype(float)
            .sort_index()
            .asfreq("MS")
        )
        reason = None
        if name in EXCLUDED_GROUPS:
            reason = "not a real category group"
        elif series.isna().any():
            reason = "months missing from the series"
        elif len(series) < minimum:
            reason = f"needs {minimum} months, has {len(series)}"
        elif (series <= 0).any():
            reason = "contains zero or negative months"
        if reason:
            skipped[name] = reason
            log.info("Skipping forecast for %s: %s", name, reason)
            continue
        backtest = backtest_series(series, name, config)
        accuracy = score_backtest(backtest, name)
        champion = str(accuracy.loc[accuracy["is_champion"], "model"].iloc[0])
        backtests.append(backtest)
        accuracies.append(accuracy)
        futures.append(forecast_ahead(series, name, champion, backtest, config))
    if not futures:
        raise RuntimeError("No series could be forecast; check the history length")
    return ForecastResult(
        backtest=pd.concat(backtests, ignore_index=True),
        accuracy=pd.concat(accuracies, ignore_index=True),
        future=pd.concat(futures, ignore_index=True),
        skipped=skipped,
    )
