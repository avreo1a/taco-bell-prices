"""Load config.yaml into typed settings."""

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = REPO_ROOT / "config.yaml"


@dataclass(frozen=True)
class Paths:
    """Where one city's files live."""
    stores_csv: Path
    raw_dir: Path      # shared by every city: store codes are unique across the chain
    silver_dir: Path
    warehouse: Path
    export_dir: Path
    operators_csv: Path | None = None   # store -> operator table; only where we have one


@dataclass(frozen=True)
class City:
    id: str          # short slug used in paths: "nyc", "atlanta"
    name: str        # "New York City"
    short: str       # "NYC"
    area: str        # what the stores CSV's `borough` column means here: "Borough", "County"
    paths: Paths
    state: str = ""  # two-letter state, for addresses on the website: "NY"


@dataclass(frozen=True)
class ScrapeConfig:
    url: str
    referer: str
    user_agent: str
    delay_seconds: tuple[float, float]
    timeout_seconds: float
    max_attempts: int
    backoff_seconds: float
    max_consecutive_failures: int = 20   # stop the whole scrape after this many in a row; 0 = never


@dataclass(frozen=True)
class QualityConfig:
    max_failed_fraction: float
    min_price_exclusive: Decimal
    max_price: Decimal
    item_count_tolerance: float
    max_changed_fraction: float
    free_item_ids: frozenset[str] = frozenset()


@dataclass(frozen=True)
class BasketItem:
    item_id: str
    label: str
    # Same-price stand-ins, in order of preference, for stores that don't sell item_id.
    alternates: tuple[str, ...] = ()

    @property
    def choices(self) -> tuple[str, ...]:
        return (self.item_id, *self.alternates)


@dataclass(frozen=True)
class SiteConfig:
    base_url: str               # always ends in "/": https://example.com/ or https://x.github.io/repo/
    goatcounter: str = ""       # GoatCounter count URL; "" = no analytics
    max_item_pages: int = 25
    min_item_coverage: float = 0.90
    min_area_stores: int = 3


def normalize_base_url(url: str) -> str:
    url = url.strip()
    if not url.startswith(("https://", "http://")):
        raise ValueError(f"site.base_url must start with https:// or http://: {url!r}")
    return url.rstrip("/") + "/"


@dataclass(frozen=True)
class Config:
    cities: tuple[City, ...]
    scrape: ScrapeConfig
    quality: QualityConfig
    basket: tuple[BasketItem, ...]
    export_root: Path  # docs/data; each city writes to a subfolder, plus cities.json here
    site: SiteConfig | None = None

    def city(self, city_id: str) -> City:
        for c in self.cities:
            if c.id == city_id:
                return c
        raise KeyError(f"unknown city {city_id!r}; known: {[c.id for c in self.cities]}")


def load_config(path: Path = DEFAULT_CONFIG, root: Path = REPO_ROOT) -> Config:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))

    p = raw["paths"]
    raw_dir, silver_root = root / p["raw_dir"], root / p["silver_dir"]
    warehouse_dir, export_root = root / p["warehouse_dir"], root / p["export_dir"]
    cities = tuple(
        City(
            id=c["id"], name=c["name"], short=c["short"], area=c["area"],
            paths=Paths(
                stores_csv=root / c["stores_csv"],
                raw_dir=raw_dir,
                silver_dir=silver_root / c["id"],
                warehouse=warehouse_dir / f"warehouse_{c['id']}.duckdb",
                export_dir=export_root / c["id"],
                operators_csv=root / c["operators_csv"] if c.get("operators_csv") else None,
            ),
            state=c.get("state", ""),
        )
        for c in raw["cities"]
    )
    if not cities:
        raise ValueError("cities must list at least one city")
    if len({c.id for c in cities}) != len(cities):
        raise ValueError("cities has a duplicate id")

    s = raw["scrape"]
    lo, hi = s["delay_seconds"]
    if not 0 <= lo <= hi:
        raise ValueError("scrape.delay_seconds must be [min, max] with 0 <= min <= max")
    scrape = ScrapeConfig(
        url=s["url"],
        referer=s["referer"],
        user_agent=" ".join(s["user_agent"].split()),
        delay_seconds=(float(lo), float(hi)),
        timeout_seconds=float(s["timeout_seconds"]),
        max_attempts=int(s["max_attempts"]),
        backoff_seconds=float(s["backoff_seconds"]),
        max_consecutive_failures=int(s.get("max_consecutive_failures", 20)),
    )

    q = raw["quality"]
    quality = QualityConfig(
        max_failed_fraction=float(q["max_failed_fraction"]),
        min_price_exclusive=Decimal(str(q["min_price_exclusive"])),
        max_price=Decimal(str(q["max_price"])),
        item_count_tolerance=float(q["item_count_tolerance"]),
        max_changed_fraction=float(q["max_changed_fraction"]),
        free_item_ids=frozenset(str(i) for i in q.get("free_item_ids") or []),
    )

    basket = tuple(
        BasketItem(str(b["item_id"]), b["label"],
                   tuple(str(a) for a in b.get("alternates") or []))
        for b in raw["basket"]
    )
    if not basket:
        raise ValueError("basket must list at least one item")
    every_id = [i for b in basket for i in b.choices]
    if len(set(every_id)) != len(every_id):
        raise ValueError("basket has a duplicate item_id (including alternates)")

    site = None
    if s := raw.get("site"):
        site = SiteConfig(
            base_url=normalize_base_url(s["base_url"]),
            goatcounter=s.get("goatcounter") or "",
            max_item_pages=int(s.get("max_item_pages", 25)),
            min_item_coverage=float(s.get("min_item_coverage", 0.90)),
            min_area_stores=int(s.get("min_area_stores", 3)),
        )

    return Config(cities=cities, scrape=scrape, quality=quality, basket=basket,
                  export_root=export_root, site=site)
