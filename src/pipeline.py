"""Run the whole weekly pipeline: scrape -> silver -> quality -> gold -> export, per city.

  python src/pipeline.py                     # normal weekly run for today (UTC), every city
  python src/pipeline.py --city atlanta      # just one city
  python src/pipeline.py --limit 3           # smoke test: 3 stores, writes nothing but raw files
  python src/pipeline.py --skip-scrape       # rebuild from raw files already on disk
  python src/pipeline.py --gold-only         # rebuild site data from saved history only
  python src/pipeline.py --date 2026-11-28 --replace   # redo a week that already ran
"""

import argparse
import json
import logging
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl

from config import DEFAULT_CONFIG, City, Config, load_config
from export.to_json import export_site_data, write_city_index
from ingest.client import MenuClient
from ingest.scrape import FailureStreak, load_stores, raw_path, scrape_all
from quality.checks import CheckResult, DataQualityError, check_operator_stores, run_checks
from reference.operators import load_operators
from transform.gold import build_gold
from transform.silver import (
    SilverExistsError,
    build_silver,
    open_warehouse,
    previous_run,
    read_history,
    write_silver,
)

log = logging.getLogger("pipeline")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--date", type=date.fromisoformat, default=None,
                   help="run date, YYYY-MM-DD (default: today in UTC)")
    p.add_argument("--limit", type=int, default=0,
                   help="only scrape the first N stores per city; skips writing silver/gold/site "
                        "data")
    p.add_argument("--skip-scrape", action="store_true",
                   help="don't download; use raw files already in data/raw/<date>/")
    p.add_argument("--replace", action="store_true",
                   help="allow replacing this date's silver file if it already exists")
    p.add_argument("--gold-only", action="store_true",
                   help="no scraping: rebuild gold + site data from saved silver (latest run, "
                        "or --date)")
    p.add_argument("--city", action="append", default=[],
                   help="only run this city id (repeatable; default: every city in config)")
    p.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    return p.parse_args(argv)


def write_step_summary(title: str, results: list[CheckResult], extra: list[str]) -> None:
    """Show a short report on the GitHub Actions run page."""
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    lines = [f"## {title}", "", "| Check | Result | Detail |", "|---|---|---|"]
    lines += [f"| {r.name} | {'✅' if r.passed else '❌'} | {r.detail} |" for r in results]
    lines += ["", *extra, ""]
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines))


def publish(
    cfg: Config, city: City, stores: pl.DataFrame, run_date: date | None, failed: dict[str, str]
) -> dict[str, pl.DataFrame]:
    """Build gold from all of a city's silver and export the site data."""
    paths = city.paths
    con = open_warehouse(paths.silver_dir, stores, paths.warehouse,
                         load_operators(paths.operators_csv))
    gold = build_gold(con, cfg.basket, run_date)
    run_dates = [r[0] for r in con.execute(
        "SELECT DISTINCT run_date FROM silver ORDER BY 1").fetchall()]
    con.close()
    for name, df in gold.items():
        log.info("[%s] gold %-15s %6d rows", city.id, name, df.height)
    written = export_site_data(gold, paths.export_dir, cfg.basket, run_dates, failed, city=city)
    log.info("[%s] exported %d files to %s", city.id, len(written), paths.export_dir)
    return gold


def operator_check(city: City, stores: pl.DataFrame) -> tuple[list[str], list[str]] | None:
    """(operator-list codes, all store codes) for a city with an operator list, else None.
    Uses the full store list, so a --limit run doesn't flag the stores it skipped."""
    if city.paths.operators_csv is None:
        return None
    return (load_operators(city.paths.operators_csv)["store_code"].to_list(),
            stores["store_code"].to_list())


def gold_only(cfg: Config, city: City, run_date: date | None) -> int:
    """Rebuild gold + site data from saved silver; no downloads, raw files not needed.
    For after a change to the basket or the gold SQL. The run's failed-store list is carried
    over from the existing meta.json when that file is for the same run."""
    dates = sorted(date.fromisoformat(d.name.removeprefix("run_date="))
                   for d in city.paths.silver_dir.glob("run_date=*"))
    run_date = run_date or (dates[-1] if dates else None)
    if run_date not in dates:
        log.error("[%s] no silver data for %s", city.id, run_date)
        return 1
    failed: dict[str, str] = {}
    meta_path = city.paths.export_dir / "meta.json"
    if meta_path.exists():
        old = json.loads(meta_path.read_text(encoding="utf-8"))
        if old.get("run_date") == run_date.isoformat():
            failed = {c: "failed in the original run" for c in old.get("failed_stores", [])}
    log.info("[%s] --gold-only: rebuilding %s from silver", city.id, run_date)
    stores = load_stores(city.paths.stores_csv)
    if (check := operator_check(city, stores)) is not None:
        result = check_operator_stores(*check)
        if not result.passed:
            log.error("[%s] [FAIL] %s: %s", city.id, result.name, result.detail)
            return 1
    publish(cfg, city, stores, run_date, failed)
    return 0


def run_city(cfg: Config, city: City, run_date: date, args: argparse.Namespace,
             streak: FailureStreak | None = None) -> int:
    """scrape -> silver -> quality -> gold -> export for one city. Returns an exit code.
    `streak` is shared by every city: once it trips, no city sends more requests."""
    paths = city.paths
    title = f"{city.name} Taco Bell prices: {run_date}"
    all_stores = load_stores(paths.stores_csv)
    stores = all_stores.head(args.limit) if args.limit else all_stores
    codes = stores["store_code"].to_list()
    log.info("[%s] run %s: %d stores", city.id, run_date, len(codes))

    # 1. Bronze
    failed: dict[str, str] = {}
    if not args.skip_scrape:
        result = scrape_all(codes, run_date, paths.raw_dir, MenuClient(cfg.scrape), streak)
        failed.update(result.failed)
        log.info("[%s] scrape done: %d new, %d already on disk, %d failed", city.id,
                 len(result.succeeded), len(result.skipped), len(result.failed))
        if result.not_tried:
            log.error("[%s] %d stores not tried: the scrape was stopped after %d failures in "
                      "a row", city.id, len(result.not_tried), streak.count if streak else 0)
    for code in codes:
        if code not in failed and not raw_path(paths.raw_dir, run_date, code).exists():
            failed[code] = "no raw file"

    # 2. Silver (in memory until the checks pass)
    build = build_silver(paths.raw_dir, run_date, codes)
    failed.update(build.parse_failed)
    prices = build.prices
    log.info("[%s] parsed %d price rows from %d stores", city.id, prices.height,
             prices["store_code"].n_unique())

    # 3. Quality
    previous = previous_run(read_history(paths.silver_dir), run_date)
    try:
        results = run_checks(prices, previous, codes, failed, cfg.quality,
                             operator_check(city, all_stores))
    except DataQualityError as e:
        write_step_summary(title, [*e.failures], ["**Run failed data quality checks.**"])
        log.error("[%s] %s", city.id, e)
        return 1

    if args.limit:
        log.info("[%s] --limit run: checks passed; not writing silver, gold, or site data",
                 city.id)
        return 0

    # 4. Write silver, build gold, export
    try:
        path = write_silver(prices, paths.silver_dir, run_date, replace=args.replace)
    except SilverExistsError as e:
        log.error("[%s] %s", city.id, e)
        return 1
    log.info("[%s] wrote %s", city.id, path)

    gold = publish(cfg, city, stores, run_date, failed)

    bt = gold["basket_totals"]
    cheapest = bt.filter(bt["basket_rank"] == 1).row(0, named=True) if bt.height else None
    summary = [f"- {prices.height:,} prices from {prices['store_code'].n_unique()} stores",
               f"- {gold['price_changes'].height} price changes since last run"]
    if cheapest:
        summary.append(f"- Cheapest basket: **${cheapest['basket_total']}** at "
                       f"{cheapest['street']} ({cheapest['borough']})")
    write_step_summary(title, results, summary)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s",
                        datefmt="%H:%M:%S")
    cfg = load_config(args.config)
    run_date = args.date or datetime.now(UTC).date()
    cities = [cfg.city(c) for c in args.city] if args.city else list(cfg.cities)

    # One city failing its checks must not stop the others; the run still fails at the end.
    if args.gold_only:
        codes = {c.id: gold_only(cfg, c, args.date) for c in cities}
    else:
        streak = FailureStreak(limit=cfg.scrape.max_consecutive_failures)
        codes = {c.id: run_city(cfg, c, run_date, args, streak) for c in cities}
        if streak.tripped:
            log.error("the scrape was stopped early: %d stores in a row failed (last error: %s)",
                      streak.count, streak.last_error)
    if not args.limit:
        path = write_city_index(cfg.cities, cfg.export_root)
        log.info("wrote %s", path)
    bad = [c for c, rc in codes.items() if rc]
    if bad:
        log.error("failed: %s", ", ".join(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
