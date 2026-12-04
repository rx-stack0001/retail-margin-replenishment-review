from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest
from hypothesis import given
from hypothesis import strategies as st

from retail_review import forecasting, replenishment
from retail_review.config import ForecastConfig, ReplenishmentConfig


def test_error_measures_on_a_worked_example() -> None:
    actual, predicted = np.array([100.0, 200.0]), np.array([110.0, 180.0])
    assert forecasting.wape(actual, predicted) == pytest.approx(30 / 300)
    assert forecasting.mape(actual, predicted) == pytest.approx(0.1)
    assert forecasting.bias(actual, predicted) == pytest.approx(-10 / 300)


def test_error_measures_reject_zero_actuals() -> None:
    with pytest.raises(ValueError, match="WAPE"):
        forecasting.wape(np.zeros(3), np.ones(3))
    with pytest.raises(ValueError, match="MAPE"):
        forecasting.mape(np.array([0.0, 1.0]), np.ones(2))


def test_seasonal_naive_repeats_the_last_season() -> None:
    history = pd.Series(np.arange(24, dtype=float))
    forecast = forecasting.seasonal_naive(history, 14, 12)
    assert forecast.tolist() == [*range(12, 24), 12, 13]
    with pytest.raises(ValueError, match="season"):
        forecasting.seasonal_naive(history.iloc[:5], 3, 12)


def _monthly(groups: dict[str, list[float]]) -> pd.DataFrame:
    frames = []
    for group, values in groups.items():
        months = pd.date_range("2022-01-01", periods=len(values), freq="MS")
        frames.append(pd.DataFrame({"month_start": months, "category_group": group,
                                    "net_sales": values}))  # fmt: skip
    return pd.concat(frames, ignore_index=True)


def test_run_scores_backtests_and_skips_unusable_series() -> None:
    season = [80, 82, 90, 95, 100, 104, 101, 103, 96, 102, 110, 130]
    exact = [float(v) for v in season * 4]  # a perfectly repeating year: naive is exact
    config = ForecastConfig()
    result = forecasting.run(
        _monthly({"Steady": exact, "Short": exact[:20], "Unclassified": exact}), config
    )
    assert set(result.skipped) == {"Short", "Unclassified"}
    assert "needs 36 months" in result.skipped["Short"]

    accuracy = result.accuracy.set_index("model")
    assert accuracy.loc[forecasting.NAIVE, "wape"] == pytest.approx(0.0)
    assert bool(accuracy.loc[forecasting.NAIVE, "is_champion"])
    assert len(result.backtest) == config.cv_folds * config.holdout_months

    future = result.future
    assert len(future) == config.horizon_months
    assert future["month_start"].iloc[0] == pd.Timestamp("2026-01-01")
    assert (future["lower"] <= future["forecast"]).all()
    assert (future["forecast"] <= future["upper"]).all()
    assert future["forecast"].tolist() == pytest.approx(season[: config.horizon_months])


def test_backtest_folds_end_at_the_last_month() -> None:
    values = [100 + 10 * math.sin(i / 12 * 2 * math.pi) + i for i in range(48)]
    series = pd.Series(values, index=pd.date_range("2022-01-01", periods=48, freq="MS"))
    config = ForecastConfig()
    backtest = forecasting.backtest_series(series, "G", config)
    assert backtest["fold"].tolist() == [1] * 4 + [2] * 4 + [3] * 4
    assert backtest["month_start"].iloc[-1] == series.index[-1]
    assert backtest["month_start"].iloc[0] == series.index[-12]


def test_run_needs_at_least_one_series() -> None:
    with pytest.raises(RuntimeError, match="No series"):
        forecasting.run(_monthly({"Short": [1.0] * 10}), ForecastConfig())


def test_ets_spec_labels() -> None:
    assert forecasting.EtsSpec("add", "add", True, "mul").label == "ETS(A,Ad,M)"
    assert forecasting.EtsSpec("mul", None, False, "add").label == "ETS(M,N,A)"


# ----------------------------------------------------------------------------- replenishment
def test_safety_stock_and_reorder_point() -> None:
    z = replenishment.z_score(0.95)
    assert z == pytest.approx(1.644854, abs=1e-6)
    assert replenishment.safety_stock(10, 4, 0.95) == pytest.approx(z * 10 * 2)
    assert replenishment.reorder_point(100, 10, 4, 0.95) == pytest.approx(400 + z * 20)


@pytest.mark.parametrize("level", [0.0, 1.0, 1.2])
def test_service_level_must_be_a_probability(level: float) -> None:
    with pytest.raises(ValueError, match="service_level"):
        replenishment.z_score(level)


def test_negative_spread_or_lead_time_is_rejected() -> None:
    with pytest.raises(ValueError, match="lead_time"):
        replenishment.safety_stock(-1, 2, 0.95)
    with pytest.raises(ValueError, match="lead_time"):
        replenishment.safety_stock(1, 0, 0.95)


@given(
    sd=st.floats(min_value=0, max_value=1e5, allow_nan=False),
    lead=st.floats(min_value=0.1, max_value=26, allow_nan=False),
    low=st.floats(min_value=0.5, max_value=0.98),
    gap=st.floats(min_value=0.001, max_value=0.019),
)
def test_more_service_never_needs_less_stock(
    sd: float, lead: float, low: float, gap: float
) -> None:
    assert replenishment.safety_stock(sd, lead, low + gap) >= replenishment.safety_stock(
        sd, lead, low
    )


def test_policy_table_takes_the_top_skus_by_margin_rank() -> None:
    demand = pd.DataFrame(
        {
            "item_number": ["a", "b", "c"],
            "margin_rank": [3, 1, 2],
            "mean_weekly_bottles": [10.0, 20.0, 30.0],
            "sd_weekly_bottles": [1.0, 2.0, 3.0],
            "unit_cost": [5.0, 5.0, 5.0],
        }
    )
    table = replenishment.policy_table(demand, ReplenishmentConfig(top_n_skus=2))
    assert table["item_number"].tolist() == ["b", "c"]
    z = replenishment.z_score(0.95)
    assert table["safety_stock_bottles"].tolist() == pytest.approx([z * 2 * 2**0.5, z * 3 * 2**0.5])
    assert table["safety_stock_value"].tolist() == pytest.approx(
        (table["safety_stock_bottles"] * 5).tolist()
    )
    assert table["cv_weekly"].tolist() == pytest.approx([0.1, 0.1])
