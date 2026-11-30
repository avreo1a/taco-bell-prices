import json
from datetime import UTC, date, datetime

from config import BasketItem, City, Paths
from export.to_json import export_site_data, write_city_index
from helpers import prices, stores
from transform.gold import build_gold
from transform.silver import open_warehouse, write_silver

D1, D2 = date(2026, 11, 21), date(2026, 11, 28)
BASKET = (BasketItem("T", "Taco"),)


def test_export_writes_site_files(tmp_path):
    silver, out = tmp_path / "silver", tmp_path / "out"
    write_silver(prices([(D1, "A", "T", "2.00"), (D1, "B", "T", "3.00")]), silver, D1)
    write_silver(prices([(D2, "A", "T", "2.25"), (D2, "B", "T", "3.00")]), silver, D2)
    gold = build_gold(open_warehouse(silver, stores([("A", "Bronx"), ("B", "Queens")])), BASKET)

    export_site_data(gold, out, BASKET, [D1, D2], {"C": "timeout"},
                     generated_at=datetime(2026, 11, 28, 12, tzinfo=UTC))

    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    assert meta["run_date"] == "2026-11-28"
    assert meta["previous_run_date"] == "2026-11-21"
    assert meta["run_dates"] == ["2026-11-21", "2026-11-28"]
    assert meta["failed_stores"] == ["C"]
    assert meta["basket"] == [{"item_id": "T", "label": "Taco", "alternates": []}]

    st = json.loads((out / "stores.json").read_text(encoding="utf-8"))
    assert [(s["store_code"], s["basket_total"], s["basket_rank"]) for s in st] == [
        ("A", 2.25, 1), ("B", 3.0, 2)]

    assert json.loads((out / "prices.json").read_text(encoding="utf-8")) == {
        "T": [["A", 2.25, 1], ["B", 3.0, 2]]}

    changes = json.loads((out / "price_changes.json").read_text(encoding="utf-8"))
    assert changes[0]["change"] == 0.25 and changes[0]["pct_change"] == 12.5

    items = json.loads((out / "items.json").read_text(encoding="utf-8"))
    assert items == [{"item_id": "T", "item_name": "Item T", "category": "tacos",
                      "stores": 2, "min_price": 2.25, "max_price": 3.0}]


def test_first_run_has_no_previous_date(tmp_path):
    silver, out = tmp_path / "silver", tmp_path / "out"
    write_silver(prices([(D1, "A", "T", "2.00")]), silver, D1)
    gold = build_gold(open_warehouse(silver, stores([("A", "Bronx")])), BASKET)
    export_site_data(gold, out, BASKET, [D1], {})
    assert json.loads((out / "meta.json").read_text(encoding="utf-8"))["previous_run_date"] is None


def _city(tmp_path, city_id):
    paths = Paths(stores_csv=tmp_path / f"{city_id}.csv", raw_dir=tmp_path / "raw",
                  silver_dir=tmp_path / "silver" / city_id,
                  warehouse=tmp_path / f"warehouse_{city_id}.duckdb",
                  export_dir=tmp_path / "out" / city_id)
    return City(id=city_id, name=city_id.title(), short=city_id[:3].upper(), area="County",
                paths=paths)


def test_meta_names_the_city(tmp_path):
    city = _city(tmp_path, "atlanta")
    write_silver(prices([(D1, "A", "T", "2.00")]), city.paths.silver_dir, D1)
    gold = build_gold(open_warehouse(city.paths.silver_dir, stores([("A", "Fulton")])), BASKET)
    export_site_data(gold, city.paths.export_dir, BASKET, [D1], {}, city=city)
    meta = json.loads((city.paths.export_dir / "meta.json").read_text(encoding="utf-8"))
    assert meta["city"] == {"id": "atlanta", "name": "Atlanta", "short": "ATL", "area": "County"}
    st = json.loads((city.paths.export_dir / "stores.json").read_text(encoding="utf-8"))
    assert st[0]["city"] == "Fulton" and st[0]["borough"] == "Fulton"


def test_city_index_lists_only_cities_with_data(tmp_path):
    nyc, atl = _city(tmp_path, "nyc"), _city(tmp_path, "atlanta")
    atl.paths.export_dir.mkdir(parents=True)
    (atl.paths.export_dir / "meta.json").write_text("{}", encoding="utf-8")
    path = write_city_index((nyc, atl), tmp_path / "out")
    assert [c["id"] for c in json.loads(path.read_text(encoding="utf-8"))] == ["atlanta"]


def test_gold_only_rebuilds_latest_run_and_keeps_failed_list(tmp_path):
    from config import load_config
    from pipeline import gold_only

    city = _city(tmp_path, "nyc")
    city.paths.stores_csv.write_text(
        "store_code,street,city,zip,latitude,longitude,borough\n"
        "A,1 Main,Bronx,10001,40.7,-73.9,Bronx\n", encoding="utf-8")
    write_silver(prices([(D1, "A", "T", "2.00")]), city.paths.silver_dir, D1)
    write_silver(prices([(D2, "A", "T", "2.50")]), city.paths.silver_dir, D2)
    city.paths.export_dir.mkdir(parents=True)
    (city.paths.export_dir / "meta.json").write_text(
        json.dumps({"run_date": D2.isoformat(), "failed_stores": ["Q"]}), encoding="utf-8")

    assert gold_only(load_config(), city, None) == 0
    meta = json.loads((city.paths.export_dir / "meta.json").read_text(encoding="utf-8"))
    assert meta["run_date"] == "2026-11-28" and meta["previous_run_date"] == "2026-11-21"
    assert meta["failed_stores"] == ["Q"]


def test_export_operator_files(tmp_path):
    import polars as pl

    from reference.operators import OPERATOR_SCHEMA
    silver, out = tmp_path / "silver", tmp_path / "out"
    write_silver(prices([(D2, "A", "T", "2.25"), (D2, "B", "T", "3.00")]), silver, D2)
    row = {"store_code": "A", "operator_entity": "X LLC", "operator_group": "X LLC",
           "ownership_type": "franchise", "source": "t", "match_confidence": "exact"}
    ops = pl.DataFrame([row], schema=OPERATOR_SCHEMA)
    gold = build_gold(open_warehouse(silver, stores([("A", "Bronx"), ("B", "Bronx")]),
                                     operators=ops), BASKET)
    export_site_data(gold, out, BASKET, [D2], {})
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    st = {s["store_code"]: s for s in json.loads((out / "stores.json").read_text(encoding="utf-8"))}
    summary = json.loads((out / "operator_summary.json").read_text(encoding="utf-8"))
    assert meta["has_operators"] is True
    assert st["A"]["operator_group"] == "X LLC" and st["B"]["operator_group"] is None
    assert {(r["dimension"], r["name"]) for r in summary} >= {("operator_group", "X LLC"),
                                                              ("ownership_type", "franchise")}


def test_export_without_operators_omits_operator_columns(tmp_path):
    silver, out = tmp_path / "silver", tmp_path / "out"
    write_silver(prices([(D2, "A", "T", "2.25")]), silver, D2)
    gold = build_gold(open_warehouse(silver, stores([("A", "Bronx")])), BASKET)
    export_site_data(gold, out, BASKET, [D2], {})
    st = json.loads((out / "stores.json").read_text(encoding="utf-8"))
    assert "operator_group" not in st[0]
    assert json.loads((out / "operator_summary.json").read_text(encoding="utf-8")) == []
    assert json.loads((out / "meta.json").read_text(encoding="utf-8"))["has_operators"] is False
