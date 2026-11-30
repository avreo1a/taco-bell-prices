import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from transform.parse import SILVER_SCHEMA, MenuParseError, parse_menu

FIXTURES = Path(__file__).parent / "fixtures"
RUN_DATE = date(2026, 11, 28)


@pytest.fixture(scope="module")
def real_menu():
    raw = json.loads((FIXTURES / "menu_032879.json").read_text(encoding="utf-8"))
    return parse_menu(raw, "032879", RUN_DATE)


def price_of(df, item_id: str) -> Decimal:
    return df.filter(df["item_id"] == item_id)["price"].item()


# --- Real response from store 032879 (Bronx), saved 2026-11-28 ---------------

def test_schema(real_menu):
    assert real_menu.schema == SILVER_SCHEMA


def test_items_appear_once_even_when_listed_in_several_categories(real_menu):
    assert real_menu["item_id"].is_duplicated().sum() == 0
    # Crunchwrap Supreme is in both "Best sellers" and "Specialties"
    row = real_menu.filter(real_menu["item_id"] == "22362").row(0, named=True)
    assert row["item_name"] == "Crunchwrap Supreme®"
    assert row["category"] == "specialties"


def test_basket_item_prices(real_menu):
    assert price_of(real_menu, "22362") == Decimal("7.99")  # Crunchwrap Supreme
    assert price_of(real_menu, "22850") == Decimal("6.75")  # Chalupa Supreme
    assert price_of(real_menu, "22813") == Decimal("6.98")  # Cheesy Gordita Crunch


def test_drinks_split_into_sizes_and_parent_dropped(real_menu):
    assert price_of(real_menu, "1025") == Decimal("2.29")  # Baja Blast small
    assert price_of(real_menu, "1027") == Decimal("3.72")  # Baja Blast large
    assert "1027Main" not in real_menu["item_id"].to_list()


def test_uses_regular_price_not_happier_hour(real_menu):
    # Medium Baja Blast has happierHourPrice 2.99 in this response; regular is 3.40
    assert price_of(real_menu, "1026") == Decimal("3.40")


def test_every_row_has_store_and_date(real_menu):
    assert real_menu["store_code"].unique().to_list() == ["032879"]
    assert real_menu["run_date"].unique().to_list() == [RUN_DATE]


# --- Small hand-written cases -------------------------------------------------

def test_skips_unavailable_and_unpriced_items():
    raw = {"menuProductCategories": [{"code": "tacos", "products": [
        {"code": "1", "name": "Ok", "price": {"value": 1.5}},
        {"code": "2", "name": "Sold out", "purchasable": False, "price": {"value": 1}},
        {"code": "3", "name": "Not here", "isAvailableInStore": False, "price": {"value": 1}},
        {"code": "4", "name": "No price", "price": {}},
        {"code": "5", "name": "Drink", "variantOptions": [
            {"code": "5S", "name": "Drink - Small", "priceData": {"value": 2}},
            {"code": "5L", "name": "Drink - Large", "availableInStore": False,
             "priceData": {"value": 3}},
        ]},
    ]}]}
    df = parse_menu(raw, "000001", RUN_DATE)
    assert df["item_id"].to_list() == ["1", "5S"]


def test_skips_pass_redemption_items():
    # A Joliet store lists "Nacho fries pass" rewards at $0: not something you can buy.
    raw = {"menuProductCategories": [{"code": "nacho-fries-pass", "products": [
        {"code": "27236", "name": "Nacho Fries and Nacho Cheese Sauce",
         "isPassRedemptionItem": True, "price": {"value": 0}},
        {"code": "1", "name": "Ok", "isPassRedemptionItem": False, "price": {"value": 1.5}},
    ]}]}
    assert parse_menu(raw, "026719", RUN_DATE)["item_id"].to_list() == ["1"]


def test_category_falls_back_to_listing_category():
    raw = {"menuProductCategories": [{"code": "tacos", "products": [
        {"code": "1", "name": "Taco", "price": {"value": 2}}]}]}
    assert parse_menu(raw, "000001", RUN_DATE)["category"].item() == "tacos"


def test_empty_menu_gives_empty_table_with_schema():
    df = parse_menu({"menuProductCategories": []}, "000001", RUN_DATE)
    assert df.is_empty() and df.schema == SILVER_SCHEMA


def test_non_menu_response_raises():
    with pytest.raises(MenuParseError):
        parse_menu({"error": "store closed"}, "000001", RUN_DATE)
