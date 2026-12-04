"""Deterministic synthetic order lines in the Iowa Data Hub schema, with the real defects planted.

The demo, the test suite and CI run on this data, so the whole pipeline can be exercised in
seconds without downloading eleven million real rows. Every defect found in the real extract is
planted on purpose and counted, so tests can assert that the pipeline finds exactly what was put
there:

- overlapping export parts: the last part of each full year repeats that year's final weeks
- a few exact duplicate lines inside one file
- returns (RINV invoices with negative bottles and dollars)
- blank price fields before July 2025
- prices rounded to whole dollars and liters truncated, November 2025 to January 2026
- one invoice id shared by every line of an invoice from September 2025
- lines without a category, an unmapped category code, a renamed category, an item that moves
  to another category code
- stores without ZIP and county, a renamed store, ZIP codes with a trailing ".0"
- invoice totals that differ from bottles x list price, and a few non-standard markups

Names of stores, items and vendors are invented. Nothing here is real data.
"""

from __future__ import annotations

import csv
import logging
import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from retail_review.frames import rows

log = logging.getLogger(__name__)

HEADER = (
    "invoice_id",
    "ordered_on",
    "store_no",
    "store_name",
    "store_address",
    "store_city",
    "store_zip_code",
    "county_fips_code",
    "county_name",
    "category_code",
    "category_name",
    "vendor_number",
    "vendor_name",
    "item_no",
    "im_desc",
    "pack",
    "bottle_volume_ml",
    "state_bottle_cost",
    "state_bottle_retail",
    "sales_bottles",
    "sales_dollars",
    "sales_liters",
    "sales_gallons",
)

PRICES_PUBLISHED_FROM = date(2025, 7, 1)
ROUNDED_MONTHS = frozenset({(2025, 11), (2025, 12), (2026, 1)})
SHARED_INVOICE_IDS_FROM = date(2025, 9, 1)
OVERLAP_FROM = (11, 20)  # the repeated last part of a full year starts on November 20
MARKUP = 0.5

GROUP_WEIGHTS = {
    "Whiskey": 0.30,
    "Vodka": 0.22,
    "Liqueurs & schnapps": 0.15,
    "Tequila & mezcal": 0.10,
    "Rum": 0.08,
    "Gin": 0.04,
    "Brandy": 0.03,
    "Cocktails & RTD": 0.03,
    "Neutral & specialty spirits": 0.02,
    "Packages & special orders": 0.03,
}
COST_PER_LITER = {
    "Whiskey": 21.0,
    "Vodka": 11.0,
    "Liqueurs & schnapps": 13.0,
    "Tequila & mezcal": 25.0,
    "Rum": 12.0,
    "Gin": 14.0,
    "Brandy": 13.0,
    "Cocktails & RTD": 8.0,
    "Neutral & specialty spirits": 9.0,
    "Packages & special orders": 19.0,
}
STYLES = {
    "Whiskey": ("BOURBON", "RYE WHISKEY", "BLENDED WHISKEY", "SINGLE MALT", "CANADIAN WHISKY"),
    "Vodka": ("VODKA", "VANILLA VODKA", "CITRUS VODKA", "PREMIUM VODKA"),
    "Liqueurs & schnapps": ("CINNAMON SCHNAPPS", "COFFEE LIQUEUR", "CREAM LIQUEUR", "TRIPLE SEC"),
    "Tequila & mezcal": ("BLANCO TEQUILA", "REPOSADO TEQUILA", "ANEJO TEQUILA", "MEZCAL"),
    "Rum": ("SPICED RUM", "WHITE RUM", "GOLD RUM", "COCONUT RUM"),
    "Gin": ("DRY GIN", "BOTANICAL GIN"),
    "Brandy": ("BRANDY", "APRICOT BRANDY", "VSOP BRANDY"),
    "Cocktails & RTD": ("MARGARITA", "LONG ISLAND ICED TEA", "MULE"),
    "Neutral & specialty spirits": ("GRAIN ALCOHOL", "MOONSHINE"),
    "Packages & special orders": ("HOLIDAY GIFT PACK", "SAMPLER PACK", "SPECIAL ORDER"),
}
BRAND_WORDS = (
    "PRAIRIE",
    "CEDAR",
    "IRON",
    "RIVER",
    "OAK",
    "NORTHSTAR",
    "BLUESTEM",
    "STONE",
    "WILLOW",
    "RED BARN",
    "SILVER CREEK",
    "HAWK",
    "BUR OAK",
    "LANTERN",
    "COPPER",
    "MEADOW",
    "TIMBER",
    "FOX RUN",
    "GOLDEN HILL",
    "HARBOR",
)
VENDOR_SUFFIXES = ("SPIRITS", "DISTILLING CO", "BRANDS", "IMPORTS", "BEVERAGE GROUP")
SIZES = (  # bottle size (ml), bottles per case, weight
    (50, 60, 0.05),
    (100, 48, 0.05),
    (200, 48, 0.05),
    (375, 24, 0.08),
    (750, 12, 0.45),
    (1000, 12, 0.12),
    (1750, 6, 0.20),
)
# city, county, county FIPS, ZIP
PLACES = (
    ("DES MOINES", "POLK", "19153", "50309"),
    ("ANKENY", "POLK", "19153", "50021"),
    ("CEDAR RAPIDS", "LINN", "19113", "52402"),
    ("DAVENPORT", "SCOTT", "19163", "52803"),
    ("IOWA CITY", "JOHNSON", "19103", "52240"),
    ("WATERLOO", "BLACK HAWK", "19013", "50701"),
    ("AMES", "STORY", "19169", "50010"),
    ("SIOUX CITY", "WOODBURY", "19193", "51101"),
    ("DUBUQUE", "DUBUQUE", "19061", "52001"),
    ("COUNCIL BLUFFS", "POTTAWATTAMIE", "19155", "51501"),
    ("BOONE", "BOONE", "19015", "50036"),
    ("MASON CITY", "CERRO GORDO", "19033", "50401"),
    ("FORT DODGE", "WEBSTER", "19187", "50501"),
    ("OTTUMWA", "WAPELLO", "19179", "52501"),
    ("MARSHALLTOWN", "MARSHALL", "19127", "50158"),
    ("BURLINGTON", "DES MOINES", "19057", "52601"),
)
CHAINS = (  # store-name prefix (matches seeds/chains.csv), share of stores, size multiplier
    ("HY-VEE WINE AND SPIRITS #{n} / {city}", 0.16, 2.6),
    ("CASEY'S GENERAL STORE #{n} / {city}", 0.16, 0.5),
    ("FAREWAY STORES #{n} / {city}", 0.07, 1.4),
    ("WAL-MART {n} / {city}", 0.05, 1.6),
    ("SAM'S CLUB {n} / {city}", 0.02, 2.4),
    ("COSTCO WHOLESALE #{n} / {city}", 0.01, 2.4),
    ("KUM & GO #{n} / {city}", 0.04, 0.5),
    ("KWIK STAR #{n} / {city}", 0.04, 0.5),
    ("TARGET STORE T-{n} / {city}", 0.01, 1.2),
)
INDEPENDENT_NAMES = (
    "{word} LIQUOR",
    "{word} WINE & SPIRITS",
    "{word} FOOD MART",
    "{word} BOTTLE SHOP",
    "{word} TOBACCO & LIQUOR",
)
STREETS = ("MAIN ST", "1ST AVE", "GRAND AVE", "LOCUST ST", "UNIVERSITY AVE", "OAK ST", "2ND ST")
SEASONALITY = (0.86, 0.88, 0.97, 0.98, 1.02, 1.03, 1.00, 1.02, 0.97, 1.02, 1.08, 1.20)

RENAMED_CATEGORY = ("1081300", "AMERICAN CORDIALS & LIQUEURS", date(2024, 3, 1))
MOVED_ITEM_CODES = ("1032000", "1032100", date(2024, 7, 1))  # legacy -> current vodka code
UNMAPPED_CATEGORY = ("1999100", "SPIRITS - NEW CATEGORY")
STORE_RENAME_DATE = date(2024, 9, 1)


@dataclass(frozen=True)
class SyntheticSpec:
    start: date = date(2023, 1, 1)
    end: date = date(2026, 6, 30)
    stores: int = 120
    items: int = 320
    lines_per_month: int = 1500
    seed: int = 20_260
    barrel_picks: int = 12


@dataclass
class SyntheticSummary:
    """What was written and what was planted, for tests to check the pipeline against."""

    files: list[Path] = field(default_factory=list)
    rows_written: int = 0
    distinct_lines: int = 0
    cross_file_duplicates: int = 0
    within_file_duplicates: int = 0
    returns: int = 0
    lines_without_category: int = 0
    first_date: date | None = None
    last_date: date | None = None

    @property
    def duplicate_rows(self) -> int:
        return self.cross_file_duplicates + self.within_file_duplicates


def generate(out_dir: Path, seeds_dir: Path, spec: SyntheticSpec | None = None) -> SyntheticSummary:
    """Write yearly CSV parts under ``out_dir/<year>/`` and return what was planted."""
    spec = spec or SyntheticSpec()
    if spec.end <= spec.start:
        raise ValueError("end must be after start")
    rng = np.random.default_rng(spec.seed)
    categories = pd.read_csv(seeds_dir / "category_groups.csv", dtype=str)
    vendors = _vendors(rng)
    items = _items(rng, spec, categories, vendors)
    stores = _stores(rng, spec)
    lines = _order_lines(rng, spec, items, stores)
    lines = _plant_line_defects(rng, lines)
    rows = _to_rows(lines, items, stores)
    return _write_parts(rng, rows, out_dir)


# ----------------------------------------------------------------------------- master data
def _vendors(rng: np.random.Generator) -> pd.DataFrame:
    numbers = rng.choice(np.arange(10, 990), size=30, replace=False)
    names = [
        f"{BRAND_WORDS[i % len(BRAND_WORDS)]} {VENDOR_SUFFIXES[i % len(VENDOR_SUFFIXES)]}"
        for i in range(30)
    ]
    return pd.DataFrame({"vendor_number": [f"{n:03d}" for n in numbers], "vendor_name": names})


def _items(
    rng: np.random.Generator,
    spec: SyntheticSpec,
    categories: pd.DataFrame,
    vendors: pd.DataFrame,
) -> pd.DataFrame:
    groups = list(GROUP_WEIGHTS)
    weights = np.array([GROUP_WEIGHTS[g] for g in groups])
    n = spec.items
    item_numbers = rng.choice(np.arange(10_000, 99_999), size=n + spec.barrel_picks, replace=False)
    sizes = np.array([s[0] for s in SIZES])
    packs = {s[0]: s[1] for s in SIZES}
    size_p = np.array([s[2] for s in SIZES])
    size_p = size_p / size_p.sum()
    ttm_start = spec.end - timedelta(days=365)

    records = []
    for i in range(n):
        group = groups[int(rng.choice(len(groups), p=weights / weights.sum()))]
        codes = categories.loc[categories["category_group"] == group]
        codes = codes[~codes["source_category_name"].str.contains("legacy", case=False)]
        row = codes.iloc[int(rng.integers(len(codes)))]
        size = int(rng.choice(sizes, p=size_p))
        style = STYLES[group][int(rng.integers(len(STYLES[group])))]
        brand = BRAND_WORDS[int(rng.integers(len(BRAND_WORDS)))]
        cost = COST_PER_LITER[group] * size / 1000 * float(rng.lognormal(0, 0.35)) + 0.37
        start, end = spec.start, spec.end
        lifecycle = rng.random()
        if lifecycle < 0.08:  # launched during the trailing year: "new SKUs" in the bridge
            start = ttm_start + timedelta(days=int(rng.integers(0, 300)))
        elif lifecycle < 0.14:  # stopped before the trailing year: "discontinued SKUs"
            end = spec.start + timedelta(days=int(rng.integers(400, 800)))
        seasonal = group == "Packages & special orders" and "GIFT" in style
        records.append(
            {
                "item_number": str(item_numbers[i]),
                "item_description": f"{brand} {style}",
                "category_code": row["category_code"],
                "category_name": row["source_category_name"].upper(),
                "category_group": group,
                "vendor_index": int(rng.integers(len(vendors))),
                "pack": packs[size],
                "bottle_volume_ml": size,
                "cost": round(cost, 2),
                "markup": MARKUP,
                "start": start,
                "end": end,
                "seasonal": seasonal,
                "popularity": 1.0 / (i + 1) ** 1.05,
            }
        )
    for j in range(spec.barrel_picks):  # single-barrel store picks: bought once, in a short window
        start = spec.end - timedelta(days=int(rng.integers(60, 330)))
        brand = BRAND_WORDS[j % len(BRAND_WORDS)]
        records.append(
            {
                "item_number": str(item_numbers[n + j]),
                "item_description": f"{brand} SINGLE BARREL SELECT BUY THE BARREL",
                "category_code": "1011300",
                "category_name": "SINGLE BARREL BOURBON WHISKIES",
                "category_group": "Whiskey",
                "vendor_index": int(rng.integers(len(vendors))),
                "pack": 6,
                "bottle_volume_ml": 750,
                "cost": round(float(rng.uniform(24, 45)), 2),
                "markup": MARKUP,
                "start": start,
                "end": start + timedelta(days=int(rng.integers(20, 45))),
                "seasonal": False,
                "popularity": 0.01,
            }
        )
    items = pd.DataFrame.from_records(records)
    items["vendor_number"] = vendors["vendor_number"].to_numpy()[items["vendor_index"]]
    items["vendor_name"] = vendors["vendor_name"].to_numpy()[items["vendor_index"]]
    items["retail"] = (items["cost"] * (1 + items["markup"])).round(2)

    # Planted master-data defects. Each targets the most popular item of a group, so it shows.
    def first_of(group: str) -> int:
        matches = items.index[items["category_group"] == group]
        return int(matches[0]) if len(matches) else 0

    renamed = first_of("Liqueurs & schnapps")
    items.loc[renamed, ["category_code", "category_name"]] = [
        RENAMED_CATEGORY[0],
        "AMERICAN CORDIALS & LIQUEUR(S)",
    ]
    moved = first_of("Vodka")
    items.loc[moved, ["category_code", "category_name"]] = [MOVED_ITEM_CODES[1], "IMPORTED VODKAS"]
    items["moves_category"] = items.index == moved
    unmapped = int(items.index[items["category_group"] == "Neutral & specialty spirits"][-1])
    items.loc[unmapped, ["category_code", "category_name"]] = list(UNMAPPED_CATEGORY)
    for k in items.index[items["category_group"] == "Rum"][:3]:  # markup above the standard 50%
        items.loc[k, "markup"] = 0.52
        items.loc[k, "retail"] = round(float(items.loc[k, "cost"]) * 1.52, 2)
    return items.drop(columns="vendor_index")


def _stores(rng: np.random.Generator, spec: SyntheticSpec) -> pd.DataFrame:
    n = spec.stores
    numbers = rng.choice(np.arange(2000, 6000), size=n, replace=False)
    records = []
    shares = np.array([c[1] for c in CHAINS])
    for i in range(n):
        city, county, fips, zip_code = PLACES[int(rng.integers(len(PLACES)))]
        pick = rng.random()
        cumulative = np.cumsum(shares)
        chain = int(np.searchsorted(cumulative, pick)) if pick < cumulative[-1] else None
        if chain is not None:
            template, _, size = CHAINS[chain]
            name = template.format(n=int(rng.integers(10, 999)), city=city)
        else:
            template = INDEPENDENT_NAMES[int(rng.integers(len(INDEPENDENT_NAMES)))]
            name = (
                template.format(word=BRAND_WORDS[int(rng.integers(len(BRAND_WORDS)))])
                + f" / {city}"
            )
            size = 1.0
        street = STREETS[int(rng.integers(len(STREETS)))]
        records.append(
            {
                "store_number": str(numbers[i]),
                "store_name": name,
                "store_address": f"{int(rng.integers(100, 9999))} {street}",
                "store_city": city,
                "store_zip": zip_code,
                "county_fips": fips,
                "county_name": county,
                "weight": float(rng.lognormal(0, 0.7)) * size,
                "renamed_to": None,
            }
        )
    stores = pd.DataFrame.from_records(records)
    # Planted defects: missing location, ZIP codes stored as decimals, a renamed store.
    stores.loc[stores.index[:3], ["store_zip", "county_fips", "county_name"]] = ""
    stores.loc[stores.index[3:5], "store_zip"] = stores.loc[stores.index[3:5], "store_zip"] + ".0"
    kum_go = stores.index[stores["store_name"].str.startswith("KUM & GO")]
    if len(kum_go):
        target = kum_go[0]
        stores.loc[target, "renamed_to"] = stores.loc[target, "store_name"].replace(
            "KUM & GO", "MAVERIK"
        )
    else:
        target = stores.index[5]
        stores.loc[target, "renamed_to"] = stores.loc[target, "store_name"] + " - NEW OWNER"
    return stores


# ----------------------------------------------------------------------------- order lines
def _order_lines(
    rng: np.random.Generator, spec: SyntheticSpec, items: pd.DataFrame, stores: pd.DataFrame
) -> pd.DataFrame:
    store_p = stores["weight"].to_numpy() / stores["weight"].sum()
    frames = []
    month = date(spec.start.year, spec.start.month, 1)
    while month <= spec.end:
        next_month = date(month.year + (month.month == 12), month.month % 12 + 1, 1)
        first, last = max(month, spec.start), min(next_month - timedelta(days=1), spec.end)
        elapsed = (month - spec.start).days / 365.25
        trend = 1.0 - 0.015 * elapsed
        active = items[(items["start"] <= last) & (items["end"] >= first)]
        if month.month not in (10, 11, 12):
            active = active[~active["seasonal"]]
        n = int(rng.poisson(spec.lines_per_month * SEASONALITY[month.month - 1] * trend))
        p = active["popularity"].to_numpy()
        chosen = active.iloc[rng.choice(len(active), size=n, p=p / p.sum())]
        lo = np.maximum(pd.to_datetime(chosen["start"]).to_numpy(), np.datetime64(first))
        hi = np.minimum(pd.to_datetime(chosen["end"]).to_numpy(), np.datetime64(last))
        span = (hi - lo).astype("timedelta64[D]").astype(int)
        offsets = (rng.random(n) * (span + 1)).astype(int)
        order_dates = (lo + offsets.astype("timedelta64[D]")).astype("datetime64[D]")
        store_idx = rng.choice(len(stores), size=n, p=store_p)
        packs = chosen["pack"].to_numpy()
        full_case = rng.random(n) < 0.64
        cases = 1 + rng.poisson(0.6 * stores["weight"].to_numpy()[store_idx])
        split = np.maximum(1, (rng.random(n) * packs).astype(int))
        bottles = np.where(full_case, packs * cases, split)
        frames.append(
            pd.DataFrame(
                {
                    "order_date": order_dates,
                    "store": store_idx,
                    "item": chosen.index.to_numpy(),
                    "bottles": bottles.astype(int),
                }
            )
        )
        month = next_month
    lines = pd.concat(frames, ignore_index=True)
    # One line per store, item and day, so the only exact duplicates are the planted ones.
    lines = lines.drop_duplicates(["order_date", "store", "item"]).reset_index(drop=True)
    lines["order_date"] = pd.to_datetime(lines["order_date"]).dt.date
    return lines


def _plant_line_defects(rng: np.random.Generator, lines: pd.DataFrame) -> pd.DataFrame:
    n = len(lines)
    lines["is_return"] = rng.random(n) < 0.004
    lines.loc[lines["is_return"], "bottles"] = -np.minimum(
        lines.loc[lines["is_return"], "bottles"], 3
    )
    lines["discount"] = np.where(rng.random(n) < 0.003, np.round(rng.uniform(0.5, 6.0, n), 2), 0.0)
    lines["no_category"] = rng.random(n) < 0.001
    big = rng.choice(lines.index[~lines["is_return"]].to_numpy(), size=5, replace=False)
    lines.loc[big, "bottles"] = lines.loc[big, "bottles"] * 20
    return lines.sort_values(["order_date", "store", "item"], kind="stable").reset_index(drop=True)


def _to_rows(lines: pd.DataFrame, items: pd.DataFrame, stores: pd.DataFrame) -> list[list[str]]:
    out: list[list[str]] = []
    invoice = 40_000_000_000
    shared: dict[tuple[date, int], str] = {}
    item_rows = items.to_dict("index")
    store_rows = stores.to_dict("index")
    for line in rows(lines):
        item = item_rows[line.item]
        store = store_rows[line.store]
        d: date = line.order_date
        if line.is_return:
            invoice += 1
            invoice_id = f"RINV-{invoice:011d}"
        elif d >= SHARED_INVOICE_IDS_FROM:
            key = (d, int(line.store))
            if key not in shared:
                invoice += 1
                shared[key] = f"INV-{invoice:011d}"
            invoice_id = shared[key]
        else:
            invoice += 1
            invoice_id = f"INV-{invoice:011d}"

        store_name = store["store_name"]
        if store["renamed_to"] and d >= STORE_RENAME_DATE:
            store_name = store["renamed_to"]
        code, cat_name = item["category_code"], item["category_name"]
        if code == RENAMED_CATEGORY[0] and d < RENAMED_CATEGORY[2]:
            cat_name = RENAMED_CATEGORY[1]
        if item["moves_category"] and d < MOVED_ITEM_CODES[2]:
            code, cat_name = MOVED_ITEM_CODES[0], "IMPORTED VODKAS (LEGACY)"
        if line.no_category:
            code, cat_name = "", ""

        bottles = int(line.bottles)
        retail = float(item["retail"])
        sales = round(bottles * retail - float(line.discount), 2)
        liters = bottles * int(item["bottle_volume_ml"]) / 1000
        gallons = round(liters * 0.264172, 2)
        cost_text, retail_text, liters_value = "", "", round(liters, 2)
        if d >= PRICES_PUBLISHED_FROM:
            if (d.year, d.month) in ROUNDED_MONTHS:
                cost_text = _number(float(round(float(item["cost"]))))
                retail_text = _number(float(round(retail)))
                liters_value = float(int(liters))  # truncated toward zero, as in the incident
            else:
                cost_text, retail_text = _number(float(item["cost"])), _number(retail)
        out.append(
            [
                invoice_id,
                d.isoformat(),
                store["store_number"],
                store_name,
                store["store_address"],
                store["store_city"],
                store["store_zip"],
                store["county_fips"],
                store["county_name"],
                code,
                cat_name,
                item["vendor_number"],
                item["vendor_name"],
                item["item_number"],
                item["item_description"],
                str(int(item["pack"])),
                str(int(item["bottle_volume_ml"])),
                cost_text,
                retail_text,
                str(bottles),
                _number(sales),
                _number(liters_value),
                _number(gallons),
            ]
        )
    return out


def _write_parts(
    rng: np.random.Generator, rows: list[list[str]], out_dir: Path
) -> SyntheticSummary:
    summary = SyntheticSummary(distinct_lines=len(rows))
    summary.returns = sum(1 for r in rows if r[0].startswith("RINV"))
    summary.lines_without_category = sum(1 for r in rows if r[9] == "")
    dates = [r[1] for r in rows]
    summary.first_date, summary.last_date = (
        date.fromisoformat(min(dates)),
        date.fromisoformat(max(dates)),
    )
    by_year: dict[int, list[list[str]]] = {}
    for row in rows:
        by_year.setdefault(int(row[1][:4]), []).append(row)

    planted_within = 0
    for year, year_rows in sorted(by_year.items()):
        folder = out_dir / str(year)
        folder.mkdir(parents=True, exist_ok=True)
        size = math.ceil(len(year_rows) / 4)
        parts = [year_rows[i : i + size] for i in range(0, len(year_rows), size)]
        # One exact duplicate line inside a file, next to its original (as a re-sent line would).
        if planted_within < 3 and len(parts) > 1 and len(parts[1]) > 10:
            k = int(rng.integers(1, len(parts[1]) - 1))
            parts[1].insert(k + 1, list(parts[1][k]))
            planted_within += 1
        full_year = any(r[1].startswith(f"{year}-12") for r in year_rows)
        if full_year:  # the last export part repeats the year's final weeks
            cutoff = date(year, *OVERLAP_FROM).isoformat()
            overlap = [list(r) for r in year_rows if r[1] >= cutoff]
            parts.append(overlap)
            summary.cross_file_duplicates += len(overlap)
        for i, part in enumerate(parts, start=1):
            path = folder / f"synthetic_iowa_liquor_sales_{year}_part_{i:04d}.csv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(HEADER)
                writer.writerows(part)
            summary.files.append(path)
            summary.rows_written += len(part)
    summary.within_file_duplicates = planted_within
    log.info(
        "Synthetic data: %s rows in %s files (%s planted duplicates)",
        f"{summary.rows_written:,}",
        len(summary.files),
        f"{summary.duplicate_rows:,}",
    )
    return summary


def _number(value: float) -> str:
    """Format like the source: 74.25, 270, 2.25 (no trailing zeros)."""
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text
