"""Small builders for test tables."""

from datetime import date
from decimal import Decimal

import polars as pl

from ingest.scrape import STORE_SCHEMA
from transform.parse import SILVER_SCHEMA


def prices(rows: list[tuple[date, str, str, str]]) -> pl.DataFrame:
    """rows of (run_date, store_code, item_id, price-as-string)."""
    return pl.DataFrame(
        [
            {"run_date": d, "store_code": s, "item_id": i, "item_name": f"Item {i}",
             "category": "tacos", "price": Decimal(p)}
            for d, s, i, p in rows
        ],
        schema=SILVER_SCHEMA,
    )


def stores(rows: list[tuple[str, str]]) -> pl.DataFrame:
    """rows of (store_code, borough)."""
    return pl.DataFrame(
        [
            {"store_code": c, "street": f"{c} Main St", "city": b, "zip": "10001",
             "borough": b, "latitude": 40.7, "longitude": -73.9}
            for c, b in rows
        ],
        schema=STORE_SCHEMA,
    )
