"""The data contract for raw order files: canonical column names and the headers that map to them.

Iowa has published this dataset under two schemas. The current Iowa Data Hub files use names such
as ``store_no`` and ``sales_bottles``; older copies (the retired portal and the BigQuery public
dataset) use names such as ``store_number`` and ``bottles_sold``. Both map onto one canonical set,
so the rest of the pipeline never sees the difference.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

CANONICAL_COLUMNS: tuple[str, ...] = (
    "invoice_id",
    "order_date",
    "store_number",
    "store_name",
    "store_address",
    "store_city",
    "store_zip",
    "county_fips",
    "county_name",
    "category_code",
    "category_name",
    "vendor_number",
    "vendor_name",
    "item_number",
    "item_description",
    "pack",
    "bottle_volume_ml",
    "state_bottle_cost",
    "state_bottle_retail",
    "bottles",
    "sales_dollars",
    "volume_liters",
    "volume_gallons",
)

REQUIRED_COLUMNS: frozenset[str] = frozenset(
    {
        "invoice_id",
        "order_date",
        "store_number",
        "item_number",
        "category_code",
        "vendor_number",
        "pack",
        "bottle_volume_ml",
        "bottles",
        "sales_dollars",
    }
)

# Normalised header -> canonical name. Keys are produced by ``normalize_header``.
_ALIASES: dict[str, str] = {
    # Iowa Data Hub (2026 schema)
    "invoice_id": "invoice_id",
    "ordered_on": "order_date",
    "store_no": "store_number",
    "store_name": "store_name",
    "store_address": "store_address",
    "store_city": "store_city",
    "store_zip_code": "store_zip",
    "county_fips_code": "county_fips",
    "county_name": "county_name",
    "category_code": "category_code",
    "category_name": "category_name",
    "vendor_number": "vendor_number",
    "vendor_name": "vendor_name",
    "item_no": "item_number",
    "im_desc": "item_description",
    "pack": "pack",
    "bottle_volume_ml": "bottle_volume_ml",
    "state_bottle_cost": "state_bottle_cost",
    "state_bottle_retail": "state_bottle_retail",
    "sales_bottles": "bottles",
    "sales_dollars": "sales_dollars",
    "sales_liters": "volume_liters",
    "sales_gallons": "volume_gallons",
    # Classic schema (retired portal, BigQuery public dataset)
    "invoice_item_number": "invoice_id",
    "invoice_and_item_number": "invoice_id",
    "date": "order_date",
    "store_number": "store_number",
    "address": "store_address",
    "city": "store_city",
    "zip_code": "store_zip",
    "county_number": "county_fips",
    "county": "county_name",
    "category": "category_code",
    "item_number": "item_number",
    "item_description": "item_description",
    "bottle_volume": "bottle_volume_ml",
    "bottles_sold": "bottles",
    "sale_dollars": "sales_dollars",
    "volume_sold_liters": "volume_liters",
    "volume_sold_gallons": "volume_gallons",
}


class SchemaError(ValueError):
    """Raised when a raw file does not satisfy the data contract."""


def normalize_header(header: str) -> str:
    """Lower-case a header and collapse anything that is not a letter or digit to ``_``.

    >>> normalize_header("Sale (Dollars)")
    'sale_dollars'
    >>> normalize_header("Invoice/Item Number")
    'invoice_item_number'
    """
    collapsed = re.sub(r"[^0-9a-z]+", "_", header.strip().lower())
    return collapsed.strip("_")


def map_columns(headers: Iterable[str]) -> dict[str, str]:
    """Map raw headers to canonical names.

    Returns ``{raw_header: canonical_name}`` for every recognised header. Raises ``SchemaError``
    when a required column is missing or two headers claim the same canonical name.
    """
    header_list = list(headers)
    mapping: dict[str, str] = {}
    claimed: dict[str, str] = {}
    for header in header_list:
        canonical = _ALIASES.get(normalize_header(header))
        if canonical is None:
            continue
        if canonical in claimed:
            raise SchemaError(
                f"Headers {claimed[canonical]!r} and {header!r} both map to {canonical!r}"
            )
        claimed[canonical] = header
        mapping[header] = canonical
    missing = sorted(REQUIRED_COLUMNS - set(mapping.values()))
    if missing:
        found = ", ".join(header_list)
        raise SchemaError(
            f"Required columns missing after mapping: {', '.join(missing)}. Headers found: "
            f"{found}. Add an alias in retail_review/schema.py if the publisher renamed a column."
        )
    return mapping


def select_list(mapping: Mapping[str, str]) -> str:
    """Build a DuckDB select list that renames mapped columns and fills absent optional ones."""
    by_canonical = {canonical: raw for raw, canonical in mapping.items()}
    parts = []
    for canonical in CANONICAL_COLUMNS:
        raw = by_canonical.get(canonical)
        if raw is None:
            parts.append(f"CAST(NULL AS VARCHAR) AS {canonical}")
        else:
            parts.append(f'"{_quote_identifier(raw)}" AS {canonical}')
    return ",\n    ".join(parts)


def _quote_identifier(name: str) -> str:
    return name.replace('"', '""')
