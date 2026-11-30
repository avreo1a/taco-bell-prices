"""Silver layer: parsed prices, one Parquet file per weekly run.

    data/silver/run_date=2026-11-28/prices.parquet
    data/silver/run_date=2026-12-05/prices.parquet
    ...

History is append-only: a run never rewrites an earlier week's file, and
re-writing the same week requires an explicit replace=True. DuckDB reads all
weeks at once through the `silver` view in open_warehouse().
"""

import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import duckdb
import polars as pl

from ingest.scrape import load_raw, raw_path
from reference.operators import load_operators
from transform.parse import SILVER_SCHEMA, parse_menu

log = logging.getLogger(__name__)


class SilverExistsError(FileExistsError):
    """This week's silver file already exists and replace wasn't requested."""


@dataclass
class SilverBuild:
    prices: pl.DataFrame
    parse_failed: dict[str, str] = field(default_factory=dict)


def silver_path(silver_dir: Path, run_date: date) -> Path:
    return silver_dir / f"run_date={run_date.isoformat()}" / "prices.parquet"


def build_silver(raw_dir: Path, run_date: date, store_codes: list[str]) -> SilverBuild:
    """Parse every saved raw response for run_date into one table."""
    frames: list[pl.DataFrame] = []
    failed: dict[str, str] = {}
    for code in store_codes:
        path = raw_path(raw_dir, run_date, code)
        if not path.exists():
            continue  # never downloaded; the scrape already recorded why
        try:
            frames.append(parse_menu(load_raw(path), code, run_date))
        except Exception as e:
            failed[code] = f"parse error: {e}"
            log.error("store %s: could not parse menu: %s", code, e)
    prices = pl.concat(frames) if frames else pl.DataFrame(schema=SILVER_SCHEMA)
    return SilverBuild(prices=prices, parse_failed=failed)


def write_silver(df: pl.DataFrame, silver_dir: Path, run_date: date, replace: bool = False) -> Path:
    if df.schema != SILVER_SCHEMA:
        raise ValueError(f"silver schema mismatch: {df.schema}")
    if df["run_date"].n_unique() > 1 or (df.height and df["run_date"][0] != run_date):
        raise ValueError(f"every row must have run_date {run_date}")
    path = silver_path(silver_dir, run_date)
    if path.exists() and not replace:
        raise SilverExistsError(f"{path} already exists; pass --replace to rebuild this week")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    df.sort("store_code", "item_id").write_parquet(tmp, compression="zstd")
    tmp.replace(path)
    return path


def read_history(silver_dir: Path) -> pl.DataFrame:
    """All weeks of silver data (empty table if there's none yet)."""
    files = sorted(silver_dir.glob("run_date=*/prices.parquet"))
    if not files:
        return pl.DataFrame(schema=SILVER_SCHEMA)
    return pl.concat([pl.read_parquet(f) for f in files])


def previous_run(history: pl.DataFrame, run_date: date) -> pl.DataFrame:
    """The most recent week before run_date (empty if this is the first run)."""
    earlier = history.filter(pl.col("run_date") < run_date)
    if earlier.is_empty():
        return earlier
    return earlier.filter(pl.col("run_date") == pl.col("run_date").max())


def open_warehouse(
    silver_dir: Path, stores: pl.DataFrame, db_path: Path | str = ":memory:",
    operators: pl.DataFrame | None = None,
) -> duckdb.DuckDBPyConnection:
    """DuckDB connection with `silver` (all weeks), `stores`, and `operators` (who runs each
    store; empty for a city without an operator list)."""
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        Path(db_path).unlink(missing_ok=True)  # gold is rebuilt from silver every run
    con = duckdb.connect(str(db_path))
    files = sorted(silver_dir.glob("run_date=*/prices.parquet"))
    if files:
        file_list = ", ".join(f"'{f.as_posix()}'" for f in files)
        # run_date is stored inside each file, so skip the folder-name columns
        con.execute(f"""CREATE VIEW silver AS
            SELECT * FROM read_parquet([{file_list}], hive_partitioning = false)""")
    else:
        con.execute("""CREATE VIEW silver AS SELECT
            NULL::DATE AS run_date, NULL::VARCHAR AS store_code, NULL::VARCHAR AS item_id,
            NULL::VARCHAR AS item_name, NULL::VARCHAR AS category,
            NULL::DECIMAL(8,2) AS price WHERE false""")
    con.register("stores_df", stores)
    con.execute("CREATE TABLE stores AS SELECT * FROM stores_df")
    con.unregister("stores_df")
    con.register("operators_df", operators if operators is not None else load_operators(None))
    con.execute("CREATE TABLE operators AS SELECT * FROM operators_df")
    con.unregister("operators_df")
    return con
