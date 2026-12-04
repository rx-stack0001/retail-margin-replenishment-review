"""Date windows derived from the data itself, so the analysis stays current as months are added."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta


def add_months(day: date, months: int) -> date:
    """Shift a date by whole months, clamping the day to the end of the target month."""
    month_index = day.year * 12 + (day.month - 1) + months
    year, month = divmod(month_index, 12)
    last_day = calendar.monthrange(year, month + 1)[1]
    return date(year, month + 1, min(day.day, last_day))


def month_end(month_start: date) -> date:
    return add_months(month_start.replace(day=1), 1) - timedelta(days=1)


@dataclass(frozen=True)
class AnalysisWindows:
    """Every date boundary the SQL and Python steps need."""

    min_date: date
    max_date: date
    last_complete_month: date  # first day of the last complete month
    ttm_start: date
    ttm_end: date
    prior_ttm_start: date
    prior_ttm_end: date

    @classmethod
    def from_dates(cls, min_date: date, max_date: date, ttm_months: int) -> AnalysisWindows:
        """A month is complete when the data reaches its last calendar day.

        Example: data through 30 Nov 2026 makes November complete; data through 27 Nov makes
        October the last complete month.
        """
        if max_date < min_date:
            raise ValueError("max_date is before min_date")
        last_complete = add_months((max_date + timedelta(days=1)).replace(day=1), -1)
        if last_complete < min_date.replace(day=1):
            raise ValueError("The data does not contain a single complete month")
        ttm_start = add_months(last_complete, -(ttm_months - 1))
        ttm_end = month_end(last_complete)
        return cls(
            min_date=min_date,
            max_date=max_date,
            last_complete_month=last_complete,
            ttm_start=ttm_start,
            ttm_end=ttm_end,
            prior_ttm_start=add_months(ttm_start, -ttm_months),
            prior_ttm_end=ttm_start - timedelta(days=1),
        )

    def as_variables(self) -> dict[str, date]:
        return {
            "min_date": self.min_date,
            "max_date": self.max_date,
            "last_complete_month": self.last_complete_month,
            "ttm_start": self.ttm_start,
            "ttm_end": self.ttm_end,
            "prior_ttm_start": self.prior_ttm_start,
            "prior_ttm_end": self.prior_ttm_end,
        }

    @property
    def ttm_label(self) -> str:
        return f"{self.ttm_start:%b %Y} to {self.ttm_end:%b %Y}"

    @property
    def prior_ttm_label(self) -> str:
        return f"{self.prior_ttm_start:%b %Y} to {self.prior_ttm_end:%b %Y}"
