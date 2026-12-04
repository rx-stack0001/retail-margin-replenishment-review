from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from retail_review.schema import (
    CANONICAL_COLUMNS,
    REQUIRED_COLUMNS,
    SchemaError,
    map_columns,
    normalize_header,
    select_list,
)

DATA_HUB_HEADERS = [
    "invoice_id", "ordered_on", "store_no", "store_name", "store_address", "store_city",
    "store_zip_code", "county_fips_code", "county_name", "category_code", "category_name",
    "vendor_number", "vendor_name", "item_no", "im_desc", "pack", "bottle_volume_ml",
    "state_bottle_cost", "state_bottle_retail", "sales_bottles", "sales_dollars", "sales_liters",
    "sales_gallons",
]  # fmt: skip

CLASSIC_HEADERS = [
    "Invoice/Item Number", "Date", "Store Number", "Store Name", "Address", "City", "Zip Code",
    "Store Location", "County Number", "County", "Category", "Category Name", "Vendor Number",
    "Vendor Name", "Item Number", "Item Description", "Pack", "Bottle Volume (ml)",
    "State Bottle Cost", "State Bottle Retail", "Bottles Sold", "Sale (Dollars)",
    "Volume Sold (Liters)", "Volume Sold (Gallons)",
]  # fmt: skip


def test_data_hub_headers_map_to_every_canonical_column() -> None:
    mapping = map_columns(DATA_HUB_HEADERS)
    assert set(mapping.values()) == set(CANONICAL_COLUMNS)


def test_classic_headers_map_and_unknown_columns_are_ignored() -> None:
    mapping = map_columns(CLASSIC_HEADERS)
    assert set(mapping.values()) == set(CANONICAL_COLUMNS)
    assert "Store Location" not in mapping


def test_headers_can_be_any_iterable() -> None:
    assert map_columns(iter(DATA_HUB_HEADERS)) == map_columns(DATA_HUB_HEADERS)


def test_missing_required_column_fails_with_a_helpful_message() -> None:
    headers = [h for h in DATA_HUB_HEADERS if h != "sales_bottles"]
    with pytest.raises(SchemaError, match="bottles"):
        map_columns(headers)


def test_two_headers_claiming_one_column_fail() -> None:
    with pytest.raises(SchemaError, match="store_number"):
        map_columns([*DATA_HUB_HEADERS, "Store Number"])


def test_select_list_fills_absent_optional_columns_with_null() -> None:
    headers = [h for h in DATA_HUB_HEADERS if h not in {"store_name", "sales_gallons"}]
    sql = select_list(map_columns(headers))
    assert "CAST(NULL AS VARCHAR) AS store_name" in sql
    assert "CAST(NULL AS VARCHAR) AS volume_gallons" in sql
    assert '"store_no" AS store_number' in sql


def test_select_list_quotes_identifiers() -> None:
    sql = select_list({'odd"name': "invoice_id"})
    assert '"odd""name" AS invoice_id' in sql


def test_required_columns_are_canonical() -> None:
    assert set(CANONICAL_COLUMNS) >= REQUIRED_COLUMNS


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Sale (Dollars)", "sale_dollars"),
        ("Invoice/Item Number", "invoice_item_number"),
        ("  ordered_on ", "ordered_on"),
        ("Bottle Volume (ml)", "bottle_volume_ml"),
    ],
)
def test_normalize_header(raw: str, expected: str) -> None:
    assert normalize_header(raw) == expected


@given(st.text())
def test_normalize_header_is_idempotent(header: str) -> None:
    once = normalize_header(header)
    assert normalize_header(once) == once
