from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from config import BasketItem
from helpers import prices, stores
from transform.gold import BASKET_ID, NoDataError, build_gold
from transform.silver import open_warehouse, write_silver

D1, D2 = date(2026, 11, 21), date(2026, 11, 28)
BASKET = (BasketItem("T", "Taco"), BasketItem("D", "Drink"))
STORES = stores([("A", "Bronx"), ("B", "Bronx"), ("C", "Queens"), ("Z", "Queens")])

WEEK1 = [
    (D1, "A", "T", "2.00"), (D1, "A", "D", "3.00"),
    (D1, "B", "T", "2.50"), (D1, "B", "D", "3.00"),
    (D1, "C", "T", "1.75"), (D1, "C", "D", "3.00"),
]
WEEK2 = [
    (D2, "A", "T", "2.00"), (D2, "A", "D", "3.00"),   # A: total 5.00
    (D2, "B", "T", "2.75"), (D2, "B", "D", "3.00"),   # B: taco +0.25, total 5.75
    (D2, "C", "T", "1.75"), (D2, "C", "D", "3.25"),   # C: drink +0.25, total 5.00 (tie with A)
    (D2, "Z", "T", "1.00"),                           # Z: new store, no drink
]


@pytest.fixture
def gold(tmp_path):
    write_silver(prices(WEEK1), tmp_path, D1)
    write_silver(prices(WEEK2), tmp_path, D2)
    return build_gold(open_warehouse(tmp_path, STORES), BASKET)


def by(df, **keys):
    for k, v in keys.items():
        df = df.filter(df[k] == v)
    return df.row(0, named=True)


def test_item_prices_rank_cheapest_first_with_ties(gold):
    ip = gold["item_prices"]
    assert set(ip["run_date"].unique()) == {D2}
    assert by(ip, item_id="T", store_code="Z")["price_rank"] == 1
    assert by(ip, item_id="T", store_code="B")["price_rank"] == 4
    assert by(ip, item_id="D", store_code="A")["price_rank"] == 1
    assert by(ip, item_id="D", store_code="B")["price_rank"] == 1  # tie
    assert by(ip, item_id="D", store_code="C")["price_rank"] == 3
    assert by(ip, item_id="D", store_code="C")["stores_with_item"] == 3


def test_basket_totals_and_ranks(gold):
    bt = gold["basket_totals"]
    assert by(bt, store_code="A")["basket_total"] == Decimal("5.00")
    assert by(bt, store_code="B")["basket_total"] == Decimal("5.75")
    assert by(bt, store_code="A")["basket_rank"] == 1
    assert by(bt, store_code="C")["basket_rank"] == 1  # tie with A
    assert by(bt, store_code="B")["basket_rank"] == 3


def test_store_missing_a_basket_item_gets_no_total(gold):
    z = by(gold["basket_totals"], store_code="Z")
    assert z["basket_total"] is None and z["basket_rank"] is None
    assert z["items_found"] == 1 and z["missing_items"] == ["Drink"]
    assert gold["basket_totals"]["store_code"].to_list()[-1] == "Z"  # sorted last


def test_price_changes_week_over_week(gold):
    pc = gold["price_changes"]
    assert sorted(zip(pc["store_code"], pc["item_id"], strict=True)) == [("B", "T"), ("C", "D")]
    b = by(pc, store_code="B")
    assert (b["old_price"], b["new_price"], b["change"]) == (
        Decimal("2.50"), Decimal("2.75"), Decimal("0.25"))
    assert b["pct_change"] == 10.0
    assert b["previous_run_date"] == D1


def test_first_run_has_no_price_changes(tmp_path):
    write_silver(prices(WEEK1), tmp_path, D1)
    g = build_gold(open_warehouse(tmp_path, STORES), BASKET)
    assert g["price_changes"].is_empty()


def test_borough_spread(gold):
    bs = gold["borough_spread"]
    taco_queens = by(bs, borough="Queens", item_id="T")
    assert (taco_queens["min_price"], taco_queens["max_price"], taco_queens["spread"]) == (
        Decimal("1.00"), Decimal("1.75"), Decimal("0.75"))
    assert taco_queens["stores"] == 2
    basket_bronx = by(bs, borough="Bronx", item_id=BASKET_ID)
    assert (basket_bronx["min_price"], basket_bronx["max_price"]) == (
        Decimal("5.00"), Decimal("5.75"))
    basket_queens = by(bs, borough="Queens", item_id=BASKET_ID)
    assert basket_queens["stores"] == 1  # Z has no complete basket


def test_can_rebuild_gold_for_an_earlier_week(tmp_path):
    write_silver(prices(WEEK1), tmp_path, D1)
    write_silver(prices(WEEK2), tmp_path, D2)
    g = build_gold(open_warehouse(tmp_path, STORES), BASKET, run_date=D1)
    assert set(g["item_prices"]["run_date"].unique()) == {D1}
    assert g["price_changes"].is_empty()


def test_empty_silver_raises(tmp_path):
    with pytest.raises(NoDataError):
        build_gold(open_warehouse(tmp_path, STORES), BASKET)


def test_alternate_fills_a_slot_the_store_does_not_sell(tmp_path):
    """A store without the drink is priced with a same-price stand-in, and says which one."""
    basket = (BasketItem("T", "Taco"), BasketItem("D", "Drink", alternates=("D0", "D2")))
    write_silver(prices([
        (D1, "A", "T", "2.00"), (D1, "A", "D", "3.00"), (D1, "A", "D0", "3.00"),
        (D1, "B", "T", "2.00"), (D1, "B", "D2", "3.10"), (D1, "B", "D0", "2.90"),
        (D1, "C", "T", "2.00"),
    ]), tmp_path, D1)
    bt = build_gold(open_warehouse(tmp_path, STORES), basket)["basket_totals"]

    a, b, c = by(bt, store_code="A"), by(bt, store_code="B"), by(bt, store_code="C")
    assert a["basket_item_ids"] == ["T", "D"]              # the real item wins over alternates
    assert b["basket_item_ids"] == ["T", "D0"]             # first alternate, in config order
    assert b["basket_total"] == Decimal("4.90") and b["missing_items"] == []
    assert c["basket_item_ids"] == ["T", None] and c["basket_total"] is None
    assert c["missing_items"] == ["Drink"]


def test_alternates_must_not_repeat(tmp_path):
    from config import load_config
    cfg = tmp_path / "c.yaml"
    text = (Path(__file__).parent.parent / "config.yaml").read_text(encoding="utf-8")
    cfg.write_text(text.replace('- "1110"', '- "22362"'), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        load_config(cfg)


# --- operators ---------------------------------------------------------------

def _operators(rows):
    """rows of (store_code, entity, group, ownership_type, match_confidence)."""
    import polars as pl

    from reference.operators import OPERATOR_SCHEMA
    return pl.DataFrame(
        [{"store_code": c, "operator_entity": e, "operator_group": g, "ownership_type": o,
          "source": "test", "match_confidence": m} for c, e, g, o, m in rows],
        schema=OPERATOR_SCHEMA)


OPS = _operators([
    ("A", "GFE One LLC", "GFE group", "franchise", "exact"),
    ("B", "GFE Two LLC", "GFE group", "franchise", "fuzzy"),
    ("C", None, "Not in FDD (unnamed)", "corporate (unconfirmed)", "none"),
    ("Z", "Solo LLC", "Solo LLC", "franchise", "exact"),
])


@pytest.fixture
def gold_ops(tmp_path):
    write_silver(prices(WEEK1), tmp_path, D1)
    write_silver(prices(WEEK2), tmp_path, D2)
    return build_gold(open_warehouse(tmp_path, STORES, operators=OPS), BASKET)


def test_basket_totals_carry_each_stores_operator(gold_ops):
    bt = gold_ops["basket_totals"]
    a = by(bt, store_code="A")
    assert (a["operator_group"], a["ownership_type"], a["operator_confidence"]) == (
        "GFE group", "franchise", "exact")
    assert by(bt, store_code="C")["ownership_type"] == "corporate (unconfirmed)"


def test_operator_summary_by_group_and_ownership(gold_ops):
    os_ = gold_ops["operator_summary"]
    gfe = by(os_, dimension="operator_group", name="GFE group")
    # A basket 5.00, B basket 5.75
    assert (gfe["stores"], gfe["stores_with_basket"]) == (2, 2)
    assert gfe["avg_basket"] == Decimal("5.38")  # 5.375 rounded
    assert (gfe["min_basket"], gfe["max_basket"]) == (Decimal("5.00"), Decimal("5.75"))
    # items sold at both: T 2.00 vs 2.75 (0.75), D 3.00 vs 3.00 (0) -> avg 0.375
    assert gfe["avg_item_spread"] == Decimal("0.38")
    assert gfe["unconfirmed_stores"] == 1  # B matched fuzzily
    solo = by(os_, dimension="operator_group", name="Solo LLC")
    assert solo["stores_with_basket"] == 0 and solo["avg_basket"] is None  # Z has no drink
    assert solo["avg_item_spread"] is None                                 # one store only
    fr = by(os_, dimension="ownership_type", name="franchise")
    assert (fr["stores"], fr["stores_with_basket"]) == (3, 2)
    co = by(os_, dimension="ownership_type", name="corporate (unconfirmed)")
    assert co["stores"] == 1 and co["unconfirmed_stores"] == 1
    # store count per operator entity; the unnamed store has no entity row
    ents = os_.filter(os_["dimension"] == "operator_entity")
    assert sorted(ents["name"].to_list()) == ["GFE One LLC", "GFE Two LLC", "Solo LLC"]


def test_no_operator_list_means_empty_summary(gold):
    assert gold["operator_summary"].height == 0
    assert gold["basket_totals"]["operator_group"].is_null().all()
