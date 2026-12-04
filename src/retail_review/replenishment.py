"""Reorder-point policy for class-A SKUs (continuous review, normally distributed weekly demand).

    safety stock   SS  = z x sigma_weekly x sqrt(L)
    reorder point  ROP = mean_weekly x L + SS
    z = inverse standard normal CDF at the target cycle service level

L (lead time, weeks) and the service level are assumptions from config/pipeline.toml. Demand is the
statewide weekly bottles ordered by stores, the wholesaler's view of demand.
"""

from __future__ import annotations

import math
from statistics import NormalDist

import pandas as pd

from retail_review.config import ReplenishmentConfig


def z_score(service_level: float) -> float:
    if not 0 < service_level < 1:
        raise ValueError("service_level must be between 0 and 1")
    return NormalDist().inv_cdf(service_level)


def safety_stock(sd_weekly: float, lead_time_weeks: float, service_level: float) -> float:
    if sd_weekly < 0 or lead_time_weeks <= 0:
        raise ValueError("sd_weekly must be >= 0 and lead_time_weeks > 0")
    return z_score(service_level) * sd_weekly * math.sqrt(lead_time_weeks)


def reorder_point(
    mean_weekly: float, sd_weekly: float, lead_time_weeks: float, service_level: float
) -> float:
    return mean_weekly * lead_time_weeks + safety_stock(sd_weekly, lead_time_weeks, service_level)


def policy_table(demand: pd.DataFrame, config: ReplenishmentConfig) -> pd.DataFrame:
    """Add safety stock, reorder point and safety-stock value to ``sku_demand_stats`` rows."""
    table = demand.sort_values("margin_rank").head(config.top_n_skus).copy()
    z = z_score(config.service_level)
    root_lead_time = math.sqrt(config.lead_time_weeks)
    table["service_level"] = config.service_level
    table["lead_time_weeks"] = config.lead_time_weeks
    table["z"] = z
    table["safety_stock_bottles"] = z * table["sd_weekly_bottles"] * root_lead_time
    table["reorder_point_bottles"] = (
        table["mean_weekly_bottles"] * config.lead_time_weeks + table["safety_stock_bottles"]
    )
    table["safety_stock_value"] = table["safety_stock_bottles"] * table["unit_cost"]
    table["cv_weekly"] = table["sd_weekly_bottles"] / table["mean_weekly_bottles"]
    return table.reset_index(drop=True)
