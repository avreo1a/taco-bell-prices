"""Gold layer: summary tables built in DuckDB SQL from the `silver` and `stores` views.

All tables describe the latest run (or `run_date` if given):

  item_prices      price of every item at every store, ranked across stores (1 = cheapest)
  basket_totals    total of the configured basket per store, ranked. A slot is filled by its
                   item, or else the first same-price alternate the store sells.
  price_changes    prices that changed since the previous run
  borough_spread   min / max / spread per borough for every item, plus the basket
  operator_summary per operator entity, operator group and ownership type: store count,
                   average / min / max basket, and average item price spread. Empty for a
                   city without an operator list.
"""

from datetime import date

import duckdb
import polars as pl

from config import BasketItem

GOLD_TABLES = ("item_prices", "basket_totals", "price_changes", "borough_spread",
               "operator_summary")
BASKET_ID = "basket"  # pseudo item_id for the basket row in borough_spread


class NoDataError(RuntimeError):
    pass


def _runs(con: duckdb.DuckDBPyConnection, run_date: date | None) -> tuple[date, date | None]:
    dates = [r[0] for r in con.execute(
        "SELECT DISTINCT run_date FROM silver ORDER BY run_date").fetchall()]
    if not dates:
        raise NoDataError("silver is empty; nothing to summarize")
    current = run_date or dates[-1]
    if current not in dates:
        raise NoDataError(f"no silver data for {current}")
    earlier = [d for d in dates if d < current]
    return current, (earlier[-1] if earlier else None)


def build_gold(
    con: duckdb.DuckDBPyConnection, basket: tuple[BasketItem, ...], run_date: date | None = None
) -> dict[str, pl.DataFrame]:
    """Create the gold tables in `con` and return them as Polars DataFrames."""
    current, previous = _runs(con, run_date)

    con.execute("CREATE OR REPLACE TEMP TABLE params AS SELECT ?::DATE AS cur, ?::DATE AS prev",
                [current, previous])
    con.execute("CREATE OR REPLACE TABLE basket_items (item_id VARCHAR, label VARCHAR, pos INT)")
    con.executemany("INSERT INTO basket_items VALUES (?, ?, ?)",
                    [(b.item_id, b.label, i) for i, b in enumerate(basket)])
    # every item that can fill a basket slot: the item itself (pref 0), then its alternates
    con.execute("CREATE OR REPLACE TABLE basket_choices (pos INT, pref INT, item_id VARCHAR)")
    con.executemany("INSERT INTO basket_choices VALUES (?, ?, ?)",
                    [(i, pref, item_id) for i, b in enumerate(basket)
                     for pref, item_id in enumerate(b.choices)])

    con.execute("""
    CREATE OR REPLACE TABLE item_prices AS
    SELECT
        s.run_date, s.item_id, s.item_name, s.category,
        s.store_code, st.street, st.borough, st.zip,
        s.price,
        RANK() OVER (PARTITION BY s.item_id ORDER BY s.price)  AS price_rank,
        COUNT(*) OVER (PARTITION BY s.item_id)                 AS stores_with_item
    FROM silver s
    JOIN stores st USING (store_code)
    WHERE s.run_date = (SELECT cur FROM params)
    """)

    con.execute("""
    CREATE OR REPLACE TABLE basket_totals AS
    WITH lines AS (
        -- per store and basket slot: the most preferred choice the store sells
        SELECT ip.store_code, bc.pos,
               arg_min(ip.item_id, bc.pref) AS item_id,
               arg_min(ip.price, bc.pref)   AS price
        FROM item_prices ip
        JOIN basket_choices bc USING (item_id)
        GROUP BY ip.store_code, bc.pos
    ),
    found AS (
        SELECT st.store_code, st.street, st.city, st.borough, st.zip,
               st.latitude, st.longitude,
               COUNT(l.item_id) AS items_found,
               SUM(l.price)     AS found_total,
               list(b.label ORDER BY b.pos) FILTER (WHERE l.item_id IS NULL) AS missing_items,
               -- what filled each slot, in basket order (NULL = not sold)
               list(l.item_id ORDER BY b.pos) AS basket_item_ids
        FROM stores st
        CROSS JOIN basket_items b
        LEFT JOIN lines l ON l.store_code = st.store_code AND l.pos = b.pos
        WHERE st.store_code IN (SELECT store_code FROM item_prices)
        GROUP BY ALL
    )
    SELECT
        (SELECT cur FROM params) AS run_date,
        store_code, street, city, borough, zip, latitude, longitude,
        items_found,
        -- a store missing any basket item has no comparable total
        CASE WHEN items_found = (SELECT COUNT(*) FROM basket_items)
             THEN found_total END AS basket_total,
        coalesce(missing_items, []) AS missing_items,
        basket_item_ids
    FROM found
    """)
    con.execute("""
    CREATE OR REPLACE TABLE basket_totals AS
    SELECT b.*,
        CASE WHEN b.basket_total IS NOT NULL
             THEN RANK() OVER (ORDER BY b.basket_total NULLS LAST) END AS basket_rank,
        o.operator_entity, o.operator_group, o.ownership_type,
        o.match_confidence AS operator_confidence
    FROM basket_totals b
    LEFT JOIN operators o USING (store_code)
    ORDER BY b.basket_total NULLS LAST, b.store_code
    """)

    con.execute("""
    CREATE OR REPLACE TABLE price_changes AS
    SELECT
        (SELECT prev FROM params) AS previous_run_date,
        (SELECT cur FROM params)  AS run_date,
        c.store_code, st.street, st.borough,
        c.item_id, c.item_name,
        p.price AS old_price,
        c.price AS new_price,
        c.price - p.price AS change,
        round(100.0 * (c.price - p.price) / p.price, 1) AS pct_change
    FROM silver c
    JOIN silver p
      ON p.store_code = c.store_code AND p.item_id = c.item_id
     AND p.run_date = (SELECT prev FROM params)
    JOIN stores st ON st.store_code = c.store_code
    WHERE c.run_date = (SELECT cur FROM params)
      AND c.price <> p.price
    ORDER BY abs(c.price - p.price) DESC, c.store_code, c.item_id
    """)

    con.execute(f"""
    CREATE OR REPLACE TABLE borough_spread AS
    WITH per_store AS (
        SELECT borough, item_id, item_name, price FROM item_prices
        UNION ALL
        SELECT borough, '{BASKET_ID}', 'Basket total', basket_total
        FROM basket_totals WHERE basket_total IS NOT NULL
    )
    SELECT
        (SELECT cur FROM params) AS run_date,
        borough, item_id, any_value(item_name) AS item_name,
        COUNT(*)                AS stores,
        min(price)              AS min_price,
        max(price)              AS max_price,
        max(price) - min(price) AS spread
    FROM per_store
    GROUP BY borough, item_id
    ORDER BY item_id, borough
    """)

    # One row per (dimension, name). "Unconfirmed" stores are corporate (unconfirmed) or
    # matched to the FDD only fuzzily; the site labels groups that include any.
    con.execute("""
    CREATE OR REPLACE TABLE operator_summary AS
    WITH st AS (
        SELECT o.store_code, o.operator_entity, o.operator_group, o.ownership_type,
               o.match_confidence, b.basket_total
        FROM operators o
        JOIN basket_totals b USING (store_code)
    ),
    dims AS (
        SELECT 'operator_group' AS dimension, operator_group AS name, * FROM st
        UNION ALL
        SELECT 'ownership_type', ownership_type, * FROM st
        UNION ALL
        SELECT 'operator_entity', operator_entity, * FROM st WHERE operator_entity IS NOT NULL
    ),
    item_spread AS (
        -- per item: priciest minus cheapest among this group's stores (2+ stores selling it)
        SELECT d.dimension, d.name, ip.item_id, max(ip.price) - min(ip.price) AS spread
        FROM dims d
        JOIN item_prices ip USING (store_code)
        GROUP BY d.dimension, d.name, ip.item_id
        HAVING count(*) >= 2
    ),
    spread AS (
        SELECT dimension, name, round(avg(spread), 2)::DECIMAL(8,2) AS avg_item_spread
        FROM item_spread GROUP BY dimension, name
    )
    SELECT
        (SELECT cur FROM params) AS run_date,
        d.dimension, d.name,
        any_value(d.ownership_type) FILTER (WHERE d.dimension <> 'ownership_type')
            AS ownership_type,
        count(*)                                    AS stores,
        count(d.basket_total)                       AS stores_with_basket,
        round(avg(d.basket_total), 2)::DECIMAL(8,2) AS avg_basket,
        min(d.basket_total)                         AS min_basket,
        max(d.basket_total)                         AS max_basket,
        any_value(s.avg_item_spread)                AS avg_item_spread,
        count(*) FILTER (WHERE d.ownership_type <> 'franchise'
                            OR d.match_confidence <> 'exact') AS unconfirmed_stores
    FROM dims d
    LEFT JOIN spread s USING (dimension, name)
    GROUP BY d.dimension, d.name
    ORDER BY d.dimension, avg_basket DESC NULLS LAST, d.name
    """)

    return {name: con.sql(f"SELECT * FROM {name}").pl() for name in GOLD_TABLES}
