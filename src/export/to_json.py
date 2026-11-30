"""Write the gold tables as small JSON files for the static site (docs/data/{city}/).

  ../cities.json       the cities that have data, for the site's city switcher

  meta.json            run dates, counts, the basket, stores that failed
  stores.json          one row per store with its basket total and rank
  items.json           one row per item: name, category, cheapest/priciest price
  prices.json          {item_id: [[store_code, price, rank], ...]}: compact for mobile
  price_changes.json   what changed since last week
  borough_spread.json  min/max/spread per borough and item
  operator_summary.json  basket and spread by operator group / ownership type ([] if no list)
"""

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import polars as pl

from config import BasketItem, City


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value


def _records(df: pl.DataFrame) -> list[dict[str, Any]]:
    return [{k: _jsonable(v) for k, v in row.items()} for row in df.iter_rows(named=True)]


def _write(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
                    encoding="utf-8")


def _city_info(city: City) -> dict[str, str]:
    return {"id": city.id, "name": city.name, "short": city.short, "area": city.area}


def write_city_index(cities: tuple[City, ...], export_root: Path) -> Path:
    """cities.json: every configured city whose site data has been exported, in config order."""
    export_root.mkdir(parents=True, exist_ok=True)
    path = export_root / "cities.json"
    _write(path, [_city_info(c) for c in cities if (c.paths.export_dir / "meta.json").exists()])
    return path


def export_site_data(
    gold: dict[str, pl.DataFrame],
    out_dir: Path,
    basket: tuple[BasketItem, ...],
    run_dates: list[date],
    failed_stores: dict[str, str],
    generated_at: datetime | None = None,
    city: City | None = None,
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    ip, bt = gold["item_prices"], gold["basket_totals"]
    run_date = ip["run_date"][0]
    pc = gold["price_changes"]

    files: dict[str, Any] = {}

    previous = max((d for d in run_dates if d < run_date), default=None)
    files["meta.json"] = {
        "city": _city_info(city) if city else None,
        "run_date": run_date.isoformat(),
        "previous_run_date": previous.isoformat() if previous else None,
        "generated_at": (generated_at or datetime.now(UTC)).isoformat(timespec="seconds"),
        "run_dates": [d.isoformat() for d in sorted(run_dates)],
        "store_count": bt.height,
        "item_count": ip["item_id"].n_unique(),
        "basket": [{"item_id": b.item_id, "label": b.label, "alternates": list(b.alternates)}
                   for b in basket],
        "failed_stores": sorted(failed_stores),
    }

    # Operator columns only where the city has an operator list.
    operator_cols = ["operator_entity", "operator_group", "ownership_type", "operator_confidence"]
    has_operators = bt.height > 0 and bt["operator_group"].is_not_null().any()
    files["stores.json"] = _records(
        bt.drop("run_date", *([] if has_operators else operator_cols), strict=False))
    files["meta.json"]["has_operators"] = bool(has_operators)

    items = (
        ip.group_by("item_id")
        .agg(
            pl.col("item_name").first(),
            pl.col("category").first(),
            pl.len().alias("stores"),
            pl.col("price").min().alias("min_price"),
            pl.col("price").max().alias("max_price"),
        )
        .sort("item_name")
    )
    files["items.json"] = _records(items)

    # sorted by item_id so a rebuild with the same data gives the same file
    files["prices.json"] = {
        item_id: [[r[0], float(r[1]), r[2]] for r in group.sort("price_rank", "store_code")
                  .select("store_code", "price", "price_rank").rows()]
        for (item_id,), group in sorted(ip.group_by("item_id"), key=lambda kv: kv[0])
    }

    files["price_changes.json"] = _records(
        pc.select("store_code", "street", "borough", "item_id", "item_name",
                  "old_price", "new_price", "change", "pct_change"))
    files["borough_spread.json"] = _records(gold["borough_spread"].drop("run_date"))
    files["operator_summary.json"] = _records(gold["operator_summary"].drop("run_date"))

    written = []
    for name, data in files.items():
        path = out_dir / name
        _write(path, data)
        written.append(path)
    return written
