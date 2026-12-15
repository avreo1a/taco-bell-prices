"""Data quality checks. Any failure stops the run before bad data reaches history."""

import logging
from dataclasses import dataclass

import polars as pl

from config import QualityConfig

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    detail: str


class DataQualityError(RuntimeError):
    def __init__(self, failures: list[CheckResult]) -> None:
        self.failures = failures
        lines = "\n".join(f"  - {f.name}: {f.detail}" for f in failures)
        super().__init__(f"{len(failures)} data quality check(s) failed:\n{lines}")


def check_store_coverage(
    expected: list[str], failed: dict[str, str], max_failed_fraction: float
) -> CheckResult:
    """Every store answered, or we log which didn't. Fail above the threshold."""
    for code, err in sorted(failed.items()):
        log.warning("no data for store %s: %s", code, err)
    frac = len(failed) / len(expected) if expected else 1.0
    detail = f"{len(failed)}/{len(expected)} stores failed ({frac:.1%})"
    if failed:
        detail += ": " + ", ".join(sorted(failed))
    return CheckResult("store_coverage", frac <= max_failed_fraction, detail)


def check_price_range(prices: pl.DataFrame, cfg: QualityConfig) -> CheckResult:
    known_free = pl.col("item_id").is_in(list(cfg.free_item_ids)) & (pl.col("price") == 0)
    bad = prices.filter(
        pl.col("price").is_null()
        | ((pl.col("price") <= cfg.min_price_exclusive) & ~known_free)
        | (pl.col("price") > cfg.max_price)
    )
    detail = f"{bad.height} prices outside (${cfg.min_price_exclusive}, ${cfg.max_price}]"
    if cfg.free_item_ids:
        detail += f" (allowing {len(cfg.free_item_ids)} known-free items at $0)"
    if bad.height:
        sample = bad.head(5).select("store_code", "item_id", "item_name", "price").rows()
        detail += f"; e.g. {sample}"
    return CheckResult("price_range", bad.is_empty(), detail)


def check_item_counts(
    current: pl.DataFrame, previous: pl.DataFrame, tolerance: float, max_changed_fraction: float
) -> CheckResult:
    """Few stores' item counts moved by more than `tolerance` since last run.
    A store or two can really run out of things (one week an LA store had no fountain drinks),
    so those are only logged. Many stores at once means the menu format or parser broke.
    Stores with no previous run (first week, or a new store) are skipped."""
    if previous.is_empty():
        return CheckResult("item_counts", True, "no previous run to compare against")
    # pl.len() is unsigned; cast so 70 - 100 is -30, not a wrapped-around huge number
    now = current.group_by("store_code").agg(pl.len().cast(pl.Int64).alias("now"))
    before = previous.group_by("store_code").agg(pl.len().cast(pl.Int64).alias("before"))
    joined = now.join(before, on="store_code", how="inner").with_columns(
        change=(pl.col("now") - pl.col("before")).abs() / pl.col("before")
    )
    bad = joined.filter(pl.col("change") > tolerance).sort("store_code")
    detail = f"{bad.height}/{joined.height} stores changed item count by more than {tolerance:.0%}"
    if bad.height:
        detail += ": " + ", ".join(
            f"{r['store_code']} ({r['before']}->{r['now']})" for r in bad.head(10).to_dicts()
        )
    passed = bad.height <= max_changed_fraction * joined.height
    if bad.height and passed:
        log.warning("item counts: %s", detail)
    return CheckResult("item_counts", passed, detail)


def check_no_duplicates(prices: pl.DataFrame) -> CheckResult:
    key = ["run_date", "store_code", "item_id"]
    dupes = prices.group_by(key).len().filter(pl.col("len") > 1)
    return CheckResult("no_duplicates", dupes.is_empty(),
                       f"{dupes.height} duplicate (run_date, store_code, item_id) keys")


def check_operator_stores(operator_codes: list[str], store_codes: list[str]) -> CheckResult:
    """Every store in the operator list is a real store in this city's store list."""
    unknown = sorted(set(operator_codes) - set(store_codes))
    shown = ", ".join(unknown[:10]) + (" ..." if len(unknown) > 10 else "")
    return CheckResult("operator_stores", not unknown,
                       f"{len(unknown)} operator-list store codes not in the store list"
                       + (f": {shown}" if unknown else ""))


def run_checks(
    prices: pl.DataFrame,
    previous: pl.DataFrame,
    expected_stores: list[str],
    failed_stores: dict[str, str],
    cfg: QualityConfig,
    operator_check: tuple[list[str], list[str]] | None = None,
) -> list[CheckResult]:
    """Run every check, log the results, and raise if any failed.

    operator_check: (operator-list store codes, every store code in the city's store list),
    for a city with an operator list.
    """
    results = [
        check_store_coverage(expected_stores, failed_stores, cfg.max_failed_fraction),
        check_price_range(prices, cfg),
        check_item_counts(prices, previous, cfg.item_count_tolerance,
                          cfg.max_changed_fraction),
        check_no_duplicates(prices),
    ]
    if operator_check is not None:
        results.append(check_operator_stores(*operator_check))
    for r in results:
        log.log(logging.INFO if r.passed else logging.ERROR,
                "[%s] %s: %s", "PASS" if r.passed else "FAIL", r.name, r.detail)
    failures = [r for r in results if not r.passed]
    if failures:
        raise DataQualityError(failures)
    return results
