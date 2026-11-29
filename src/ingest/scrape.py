"""Bronze layer: download every store's menu and save the raw JSON, gzipped."""

import gzip
import json
import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Protocol

import polars as pl

log = logging.getLogger(__name__)

STORE_SCHEMA: dict[str, pl.DataType] = {
    "store_code": pl.String(),  # keep leading zeros: "032879", not 32879
    "street": pl.String(),
    "city": pl.String(),
    "zip": pl.String(),
    "borough": pl.String(),
    "latitude": pl.Float64(),
    "longitude": pl.Float64(),
}


class Fetcher(Protocol):
    def fetch_menu(self, store_code: str) -> dict[str, Any]: ...
    def polite_pause(self) -> None: ...


@dataclass
class ScrapeResult:
    total: int
    succeeded: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # already on disk from an earlier try
    failed: dict[str, str] = field(default_factory=dict)  # store_code -> error


def load_stores(csv_path: Path) -> pl.DataFrame:
    """Read the store list with every column as text, then cast what we need."""
    df = pl.read_csv(csv_path, infer_schema=False)
    missing = set(STORE_SCHEMA) - set(df.columns)
    if missing:
        raise ValueError(f"{csv_path} is missing columns: {sorted(missing)}")
    df = df.select(pl.col(c).cast(t) for c, t in STORE_SCHEMA.items())
    no_code = df.filter(pl.col("store_code").is_null())
    if no_code.height:
        # Some store pages have no store code (often not open yet), so there's no menu to fetch.
        log.warning("skipping %d stores with no store_code: %s",
                    no_code.height, ", ".join(no_code["street"].to_list()))
        df = df.filter(pl.col("store_code").is_not_null())
    if df["store_code"].is_duplicated().any():
        raise ValueError(f"{csv_path} has duplicate store codes")
    return df


def raw_path(raw_dir: Path, run_date: date, store_code: str) -> Path:
    return raw_dir / run_date.isoformat() / f"{store_code}.json.gz"


def save_raw(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    tmp.replace(path)  # rename at the end so a crash never leaves half a file


def load_raw(path: Path) -> dict[str, Any]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def scrape_all(
    store_codes: list[str], run_date: date, raw_dir: Path, client: Fetcher
) -> ScrapeResult:
    """Fetch stores one at a time. Stores already saved for run_date are skipped,
    so re-running after a crash only fetches what's missing."""
    result = ScrapeResult(total=len(store_codes))
    fetched_any = False

    for i, code in enumerate(store_codes, 1):
        path = raw_path(raw_dir, run_date, code)
        if path.exists():
            result.skipped.append(code)
            continue
        if fetched_any:
            client.polite_pause()
        fetched_any = True
        try:
            save_raw(path, client.fetch_menu(code))
            result.succeeded.append(code)
        except Exception as e:  # one bad store must not stop the run
            result.failed[code] = str(e)
            log.error("store %s failed: %s", code, e)
        if i % 10 == 0 or i == len(store_codes):
            log.info("scraped %d/%d stores (%d failed)", i, len(store_codes), len(result.failed))

    return result
