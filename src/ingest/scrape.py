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
    not_tried: list[str] = field(default_factory=list)  # left out after the scrape was stopped


@dataclass
class FailureStreak:
    """Stops the whole scrape after `limit` stores in a row fail (after their retries).

    That many failures back to back means the site is down or refusing our requests, not that
    20 stores closed. Carrying on would only send hundreds more requests and run into the job's
    time limit. One streak is shared by every city in a run, so once it trips, no more requests
    are sent for any city. It never changes how requests are made; it only stops sending them.
    """
    limit: int
    count: int = 0
    last_error: str = ""
    tripped: bool = False

    def success(self) -> None:
        self.count = 0

    def failure(self, error: str) -> None:
        self.count += 1
        self.last_error = error
        if self.limit > 0 and self.count >= self.limit and not self.tripped:
            self.tripped = True
            log.error("stopping the scrape: %d stores in a row failed (last error: %s). The "
                      "site may be down or refusing requests, so no more stores will be tried "
                      "this run.", self.count, error)

    @property
    def reason(self) -> str:
        return f"not tried: scrape stopped after {self.count} stores in a row failed"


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
    store_codes: list[str], run_date: date, raw_dir: Path, client: Fetcher,
    streak: FailureStreak | None = None,
) -> ScrapeResult:
    """Fetch stores one at a time. Stores already saved for run_date are skipped,
    so re-running after a crash only fetches what's missing. If `streak` trips, the stores
    not fetched yet are marked failed without sending any request."""
    result = ScrapeResult(total=len(store_codes))
    streak = streak or FailureStreak(limit=0)
    fetched_any = False

    for i, code in enumerate(store_codes, 1):
        path = raw_path(raw_dir, run_date, code)
        if path.exists():
            result.skipped.append(code)
            continue
        if streak.tripped:
            result.failed[code] = streak.reason
            result.not_tried.append(code)
            continue
        if fetched_any:
            client.polite_pause()
        fetched_any = True
        try:
            save_raw(path, client.fetch_menu(code))
            result.succeeded.append(code)
            streak.success()
        except Exception as e:  # one bad store must not stop the run
            result.failed[code] = str(e)
            log.error("store %s failed: %s", code, e)
            streak.failure(str(e))
        if (i % 10 == 0 or i == len(store_codes)) and not streak.tripped:
            log.info("scraped %d/%d stores (%d failed)", i, len(store_codes), len(result.failed))

    return result
