from datetime import date

import pytest

from config import load_config
from helpers import prices
from quality.checks import (
    DataQualityError,
    check_item_counts,
    check_no_duplicates,
    check_price_range,
    check_store_coverage,
    run_checks,
)

D1, D2 = date(2026, 11, 21), date(2026, 11, 28)
Q = load_config().quality


def store_with_n_items(d, store, n):
    return [(d, store, str(i), "1.00") for i in range(n)]


# --- coverage -----------------------------------------------------------------

def test_coverage_passes_at_exactly_10_percent():
    expected = [str(i) for i in range(10)]
    r = check_store_coverage(expected, {"3": "timeout"}, 0.10)
    assert r.passed and "3" in r.detail


def test_coverage_fails_above_10_percent():
    expected = [str(i) for i in range(10)]
    r = check_store_coverage(expected, {"3": "x", "4": "y"}, 0.10)
    assert not r.passed and "2/10" in r.detail


def test_coverage_with_real_store_count():
    # 83 stores: 8 failures (9.6%) is OK, 9 (10.8%) is not
    expected = [str(i) for i in range(83)]
    assert check_store_coverage(expected, {str(i): "x" for i in range(8)}, 0.10).passed
    assert not check_store_coverage(expected, {str(i): "x" for i in range(9)}, 0.10).passed


# --- price range --------------------------------------------------------------

@pytest.mark.parametrize("price,ok", [
    ("0.00", False), ("-1.00", False), ("0.01", True),
    ("44.99", True), ("60.00", True), ("60.01", False),
])
def test_price_bounds(price, ok):
    assert check_price_range(prices([(D2, "A", "1", price)]), Q).passed is ok


def test_known_free_items_may_be_zero_but_nothing_else():
    assert "22759" in Q.free_item_ids  # Fire Sauce Packet
    assert check_price_range(prices([(D2, "A", "22759", "0.00")]), Q).passed
    assert not check_price_range(prices([(D2, "A", "22362", "0.00")]), Q).passed  # Crunchwrap
    assert not check_price_range(prices([(D2, "A", "22759", "-1.00")]), Q).passed
    assert not check_price_range(prices([(D2, "A", "22759", "61.00")]), Q).passed


# --- item counts --------------------------------------------------------------

def test_item_counts_skip_first_run():
    assert check_item_counts(prices(store_with_n_items(D2, "A", 5)), prices([]), 0.3, 0.0).passed


def test_item_counts_within_30_percent_pass():
    prev = prices(store_with_n_items(D1, "A", 100))
    assert check_item_counts(prices(store_with_n_items(D2, "A", 70)), prev, 0.3, 0.0).passed
    assert check_item_counts(prices(store_with_n_items(D2, "A", 130)), prev, 0.3, 0.0).passed


def test_item_counts_beyond_30_percent_fail():
    prev = prices(store_with_n_items(D1, "A", 100) + store_with_n_items(D1, "B", 100))
    now = prices(store_with_n_items(D2, "A", 69) + store_with_n_items(D2, "B", 100))
    r = check_item_counts(now, prev, 0.3, 0.0)
    assert not r.passed and "A (100->69)" in r.detail and "B" not in r.detail.split(":")[1]


def test_item_counts_allow_observed_34_percent_menu_growth():
    prev = prices(store_with_n_items(D1, "A", 143))
    now = prices(store_with_n_items(D2, "A", 191))
    assert check_item_counts(now, prev, Q.item_count_tolerance, 0.0).passed


def test_item_counts_fail_above_configured_tolerance():
    prev = prices(store_with_n_items(D1, "A", 143))
    now = prices(store_with_n_items(D2, "A", 194))
    assert not check_item_counts(now, prev, Q.item_count_tolerance, 0.0).passed


def test_item_counts_ignore_new_stores():
    prev = prices(store_with_n_items(D1, "A", 10))
    now = prices(store_with_n_items(D2, "A", 10) + store_with_n_items(D2, "NEW", 1))
    assert check_item_counts(now, prev, 0.3, 0.0).passed


def test_item_counts_allow_a_few_changed_stores_but_still_name_them():
    # 20 stores: 2 changed (10%) is OK, 3 (15%) is not
    prev = prices([r for i in range(20) for r in store_with_n_items(D1, f"S{i:02}", 10)])

    def now(n_changed):
        return prices([r for i in range(20)
                       for r in store_with_n_items(D2, f"S{i:02}", 5 if i < n_changed else 10)])

    r = check_item_counts(now(2), prev, 0.35, 0.10)
    assert r.passed and "S00 (10->5)" in r.detail
    assert not check_item_counts(now(3), prev, 0.35, 0.10).passed


# --- duplicates ---------------------------------------------------------------

def test_duplicates_detected():
    df = prices([(D2, "A", "1", "1.00"), (D2, "A", "1", "2.00"), (D2, "B", "1", "1.00")])
    r = check_no_duplicates(df)
    assert not r.passed and r.detail.startswith("1 duplicate")


def test_same_item_at_different_stores_is_not_duplicate():
    assert check_no_duplicates(prices([(D2, "A", "1", "1.00"), (D2, "B", "1", "1.00")])).passed


# --- run_checks ---------------------------------------------------------------

def test_run_checks_raises_listing_every_failure():
    df = prices([(D2, "A", "1", "0.00"), (D2, "A", "1", "50.00")])
    with pytest.raises(DataQualityError) as exc:
        run_checks(df, prices([]), ["A", "B"], {"B": "timeout"}, Q)
    names = {f.name for f in exc.value.failures}
    assert names == {"store_coverage", "price_range", "no_duplicates"}


def test_run_checks_passes_clean_data():
    df = prices(store_with_n_items(D2, "A", 3))
    results = run_checks(df, prices(store_with_n_items(D1, "A", 3)), ["A"], {}, Q)
    assert all(r.passed for r in results)


# --- operator list ------------------------------------------------------------

def test_operator_stores_must_be_real_stores():
    from quality.checks import check_operator_stores
    assert check_operator_stores(["A", "B"], ["A", "B", "C"]).passed
    r = check_operator_stores(["A", "X"], ["A", "B"])
    assert not r.passed and "X" in r.detail


def test_run_checks_fails_on_unknown_operator_store():
    p = prices([(D2, "A", "1", "1.00")])
    with pytest.raises(DataQualityError) as e:
        run_checks(p, prices([]), ["A"], {}, Q, operator_check=(["A", "GHOST"], ["A"]))
    assert [f.name for f in e.value.failures] == ["operator_stores"]


def test_real_operator_list_matches_nyc_stores():
    from ingest.scrape import load_stores
    from reference.operators import load_operators
    city = load_config().city("nyc")
    ops = load_operators(city.paths.operators_csv)
    assert ops.height > 0
    assert set(ops["store_code"]) <= set(load_stores(city.paths.stores_csv)["store_code"])
    assert set(ops["ownership_type"]) <= {"franchise", "corporate (unconfirmed)"}
    assert set(ops["match_confidence"]) <= {"exact", "fuzzy", "none"}
