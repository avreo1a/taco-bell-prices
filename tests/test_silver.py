from datetime import date
from pathlib import Path

import pytest

from helpers import prices, stores
from ingest.scrape import load_raw, raw_path, save_raw
from transform.parse import SILVER_SCHEMA
from transform.silver import (
    SilverExistsError,
    build_silver,
    open_warehouse,
    previous_run,
    read_history,
    write_silver,
)

FIXTURES = Path(__file__).parent / "fixtures"
D1, D2 = date(2026, 11, 21), date(2026, 11, 28)


def test_build_silver_from_raw_files(tmp_path):
    raw = __import__("json").loads((FIXTURES / "menu_032879.json").read_text(encoding="utf-8"))
    save_raw(raw_path(tmp_path, D2, "032879"), raw)
    save_raw(raw_path(tmp_path, D2, "BROKEN"), {"not": "a menu"})
    assert load_raw(raw_path(tmp_path, D2, "032879")) == raw  # gzip round trip

    build = build_silver(tmp_path, D2, ["032879", "BROKEN", "NEVER_FETCHED"])
    assert build.prices.height == 176
    assert set(build.parse_failed) == {"BROKEN"}


def test_write_never_overwrites_without_replace(tmp_path):
    write_silver(prices([(D2, "A", "1", "1.00")]), tmp_path, D2)
    with pytest.raises(SilverExistsError):
        write_silver(prices([(D2, "A", "1", "9.99")]), tmp_path, D2)
    assert read_history(tmp_path)["price"].cast(str).to_list() == ["1.00"]

    write_silver(prices([(D2, "A", "1", "9.99")]), tmp_path, D2, replace=True)
    assert read_history(tmp_path)["price"].cast(str).to_list() == ["9.99"]


def test_write_rejects_rows_from_another_date(tmp_path):
    with pytest.raises(ValueError, match="run_date"):
        write_silver(prices([(D1, "A", "1", "1.00")]), tmp_path, D2)


def test_weeks_accumulate_and_duckdb_reads_them_all(tmp_path):
    write_silver(prices([(D1, "A", "1", "1.00")]), tmp_path, D1)
    write_silver(prices([(D2, "A", "1", "1.25")]), tmp_path, D2)
    assert read_history(tmp_path).height == 2

    con = open_warehouse(tmp_path, stores([("A", "Bronx")]))
    rows = con.sql("SELECT run_date, price FROM silver ORDER BY run_date").fetchall()
    assert [str(p) for _, p in rows] == ["1.00", "1.25"]
    assert con.execute("SELECT typeof(price) FROM silver LIMIT 1").fetchone()[0] == "DECIMAL(8,2)"


def test_previous_run_picks_latest_earlier_week():
    d0 = date(2026, 11, 14)
    hist = prices([(d0, "A", "1", "1.00"), (D1, "A", "1", "1.10"), (D2, "A", "1", "1.20")])
    assert previous_run(hist, D2)["run_date"].to_list() == [D1]
    assert previous_run(hist, D1)["run_date"].to_list() == [d0]


def test_previous_run_on_first_week_is_empty():
    assert previous_run(prices([]), D2).is_empty()
    assert previous_run(prices([(D2, "A", "1", "1.00")]), D2).is_empty()


def test_empty_history(tmp_path):
    assert read_history(tmp_path).schema == SILVER_SCHEMA
    con = open_warehouse(tmp_path, stores([("A", "Bronx")]))
    assert con.execute("SELECT count(*) FROM silver").fetchone()[0] == 0
    con.close()
