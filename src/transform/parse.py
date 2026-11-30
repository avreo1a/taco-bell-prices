"""Turn one store's raw menu JSON (bronze) into flat price rows (silver).

Shape of the response, trimmed to the parts we use:

    {"menuProductCategories": [
        {"code": "tacos", "products": [
            {"code": "22850", "name": "Chalupa Supreme", "primaryCategoryCode": "tacos",
             "purchasable": true, "isAvailableInStore": true,
             "price": {"value": 6.75}},
            ...
        ]},
        {"code": "drinks", "products": [
            {"code": "1027Main", "name": "MTN DEW® Baja Blast®", ...,
             "variantOptions": [                      # one entry per size
                {"code": "1025", "drinkSize": "SMALL", "priceData": {"value": 2.29}, ...},
                {"code": "1027", "drinkSize": "LARGE", "priceData": {"value": 3.72}, ...}
             ]}
        ]}
    ]}

Rules:
  * The same product appears in several categories ("Best sellers" and "Tacos").
    We keep it once, filed under its primaryCategoryCode.
  * Products with sizes (drinks) become one row per size, using the size's own
    code. The parent "...Main" row is dropped because its price is just the
    default size.
  * Only the regular price is used. Happier Hour discounts (happierHourPrice)
    are ignored so prices don't depend on what time the scraper ran.
  * Items that aren't purchasable or available in store are skipped, and so are
    pass-redemption items (isPassRedemptionItem): $0 rewards for a prepaid pass.
"""

from datetime import date
from decimal import Decimal
from typing import Any

import polars as pl

SILVER_SCHEMA: dict[str, pl.DataType] = {
    "run_date": pl.Date(),
    "store_code": pl.String(),
    "item_id": pl.String(),
    "item_name": pl.String(),
    "category": pl.String(),
    "price": pl.Decimal(8, 2),
}


class MenuParseError(ValueError):
    """The response doesn't look like a menu at all."""


def _price(obj: dict[str, Any] | None) -> Decimal | None:
    value = (obj or {}).get("value")
    if value is None:
        return None
    # Go through str() so 3.72 stays exactly 3.72 instead of 3.7199999...
    return Decimal(str(value)).quantize(Decimal("0.01"))


def _available(obj: dict[str, Any], *flags: str) -> bool:
    return all(obj.get(flag, True) for flag in flags)


def parse_menu(raw: dict[str, Any], store_code: str, run_date: date) -> pl.DataFrame:
    """Parse one store's menu response into silver rows."""
    categories = raw.get("menuProductCategories")
    if not isinstance(categories, list):
        raise MenuParseError(f"store {store_code}: no menuProductCategories in response")

    rows: dict[str, dict[str, Any]] = {}  # item_id -> row; dict dedupes repeats

    for cat in categories:
        for product in cat.get("products") or []:
            if not _available(product, "purchasable", "isAvailableInStore"):
                continue
            if product.get("isPassRedemptionItem"):  # what a prepaid pass gets you, at $0
                continue
            category = product.get("primaryCategoryCode") or cat.get("code")
            variants = product.get("variantOptions") or []

            if variants:
                candidates = [
                    (v.get("code"), v.get("name"), _price(v.get("priceData")))
                    for v in variants
                    if _available(v, "purchasable", "availableInStore")
                ]
            else:
                price = _price(product.get("price"))
                candidates = [(product.get("code"), product.get("name"), price)]

            for item_id, name, price in candidates:
                if not item_id or price is None or item_id in rows:
                    continue
                rows[item_id] = {
                    "run_date": run_date,
                    "store_code": store_code,
                    "item_id": str(item_id),
                    "item_name": (name or "").strip(),
                    "category": category,
                    "price": price,
                }

    return pl.DataFrame(list(rows.values()), schema=SILVER_SCHEMA).sort("item_id")
