"""Read the site data the pipeline exported (docs/data/{city}/*.json) into one object per city.

Everything here is derived from those files: nothing is estimated or filled in. A store with no
basket total stays without one; an item a store doesn't sell is simply absent.
"""

import json
import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from config import SiteConfig

# Categories that never get item pages: condiments, not menu choices.
SKIP_ITEM_CATEGORIES = {"sauces"}


def clean_name(name: str) -> str:
    """Item names carry ® / ™ marks; drop them for display."""
    return re.sub(r"\s+", " ", re.sub(r"[®™©]", "", name)).strip()


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", clean_name(text)).encode("ascii", "ignore").decode()
    text = text.lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def miles(a: dict[str, Any], b: dict[str, Any]) -> float:
    """Great-circle distance between two stores, in miles."""
    lat1, lon1, lat2, lon2 = map(math.radians, (a["latitude"], a["longitude"],
                                                b["latitude"], b["longitude"]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 3958.8 * 2 * math.asin(math.sqrt(h))


@dataclass
class Item:
    item_id: str
    name: str            # cleaned for display
    category: str
    stores: int          # how many of the city's stores sell it
    min_price: float
    max_price: float
    slug: str = ""
    # [(store_code, price, rank)], cheapest first: from prices.json
    prices: list[tuple[str, float, int]] = field(default_factory=list)


@dataclass
class Area:
    name: str            # "Queens", "Cobb"
    label: str           # "Queens", "Cobb County"
    slug: str
    stores: list[dict[str, Any]]   # every store in the area
    ranked: list[dict[str, Any]]   # stores with a basket total, cheapest first
    has_page: bool = False         # enough ranked stores for its own page


@dataclass
class CityData:
    id: str
    name: str
    short: str
    area_word: str       # "Borough" / "County"
    state: str
    run_date: date
    previous_run_date: date | None
    meta: dict[str, Any]
    stores: list[dict[str, Any]]
    ranked: list[dict[str, Any]]           # stores with a basket total, cheapest first
    items: dict[str, Item]
    changes: list[dict[str, Any]]
    spread: list[dict[str, Any]]
    areas: list[Area]
    page_items: list[Item]                 # items that get their own page, in display order
    store_prices: dict[str, dict[str, tuple[float, int]]]   # store -> item_id -> (price, rank)
    by_code: dict[str, dict[str, Any]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.by_code = {s["store_code"]: s for s in self.stores}

    @property
    def basket(self) -> list[dict[str, Any]]:
        return self.meta["basket"]

    def area_of(self, store: dict[str, Any]) -> Area:
        return next(a for a in self.areas if a.name == store["borough"])


def area_label(name: str, area_word: str) -> str:
    """NYC boroughs are named alone ("Queens"); counties get the word ("Cobb County")."""
    if area_word.lower() == "borough" or not area_word:
        return name
    return f"{name} {area_word}"


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _pick_page_items(items: dict[str, Item], basket: list[dict[str, Any]], store_count: int,
                     site: SiteConfig) -> list[Item]:
    """The basket items first (in basket order), then the most widely sold items whose price
    differs between stores, until max_item_pages. Ties: bigger price spread first, then name."""
    chosen: list[Item] = []
    for b in basket:
        it = items.get(b["item_id"])
        if it and len(it.prices) >= 3:
            chosen.append(it)
    taken = {i.item_id for i in chosen}
    candidates = [
        i for i in items.values()
        if i.item_id not in taken
        and i.category not in SKIP_ITEM_CATEGORIES
        and "packet" not in i.name.lower()
        and i.stores >= site.min_item_coverage * store_count
        and i.stores >= 3
        and i.min_price > 0
        and i.max_price > i.min_price
    ]
    candidates.sort(key=lambda i: (-i.stores, -(i.max_price - i.min_price), i.name))
    return chosen + candidates[: max(0, site.max_item_pages - len(chosen))]


def _assign_slugs(items: list[Item]) -> None:
    """Item slugs from names; two items with the same name get their id appended."""
    seen: dict[str, int] = {}
    for it in items:
        seen[slugify(it.name)] = seen.get(slugify(it.name), 0) + 1
    for it in items:
        base = slugify(it.name) or it.item_id
        it.slug = base if seen.get(base) == 1 else f"{base}-{it.item_id}"


def load_city(data_dir: Path, info: dict[str, Any], site: SiteConfig,
              states: dict[str, str]) -> CityData | None:
    """One city's data, or None if it has no exported meta.json."""
    d = data_dir / info["id"]
    if not (d / "meta.json").exists():
        return None
    meta = _read(d / "meta.json")
    stores = _read(d / "stores.json")
    raw_items = _read(d / "items.json")
    prices = _read(d / "prices.json")
    changes = _read(d / "price_changes.json")
    spread = _read(d / "borough_spread.json")

    items: dict[str, Item] = {}
    for r in raw_items:
        it = Item(item_id=str(r["item_id"]), name=clean_name(r["item_name"]),
                  category=r["category"] or "other", stores=r["stores"],
                  min_price=r["min_price"], max_price=r["max_price"])
        it.prices = [(str(c), float(p), int(k)) for c, p, k in prices.get(it.item_id, [])]
        items[it.item_id] = it

    store_prices: dict[str, dict[str, tuple[float, int]]] = {}
    for it in items.values():
        for code, price, rank in it.prices:
            store_prices.setdefault(code, {})[it.item_id] = (price, rank)

    ranked = sorted((s for s in stores if s.get("basket_total") is not None),
                    key=lambda s: (s["basket_total"], s["street"]))

    area_word = info.get("area") or meta.get("city", {}).get("area") or "Area"
    names = []
    for s in stores:
        if s["borough"] not in names:
            names.append(s["borough"])
    areas = []
    for name in sorted(names):
        in_area = [s for s in stores if s["borough"] == name]
        area = Area(name=name, label=area_label(name, area_word), slug=slugify(name),
                    stores=sorted(in_area, key=lambda s: s["street"]),
                    ranked=[s for s in ranked if s["borough"] == name])
        area.has_page = len(area.ranked) >= site.min_area_stores
        areas.append(area)
    reserved = {"store", "item"}
    if any(a.slug in reserved or not a.slug for a in areas):
        raise ValueError(f"{info['id']}: an area name makes a reserved or empty URL slug")

    page_items = _pick_page_items(items, meta["basket"], len(stores), site)
    _assign_slugs(page_items)

    prev = meta.get("previous_run_date")
    return CityData(
        id=info["id"], name=info["name"], short=info["short"], area_word=area_word,
        state=states.get(info["id"], ""),
        run_date=date.fromisoformat(meta["run_date"]),
        previous_run_date=date.fromisoformat(prev) if prev else None,
        meta=meta, stores=stores, ranked=ranked, items=items, changes=changes, spread=spread,
        areas=areas, page_items=page_items, store_prices=store_prices,
    )


def load_all(data_dir: Path, site: SiteConfig, states: dict[str, str]) -> list[CityData]:
    cities = []
    for info in _read(data_dir / "cities.json"):
        c = load_city(data_dir, info, site, states)
        if c is not None:
            cities.append(c)
    return cities


# ---------- small derived facts used by several pages ----------

def ties_at(stores: list[dict[str, Any]], value: float, key: str = "basket_total") -> list:
    return [s for s in stores if s.get(key) == value]


def area_rank(area: Area, store: dict[str, Any]) -> int | None:
    """1 = cheapest in the area; stores with the same total share a rank."""
    total = store.get("basket_total")
    if total is None:
        return None
    return 1 + sum(1 for s in area.ranked if s["basket_total"] < total)


def nearest(city: CityData, store: dict[str, Any], pool: list[dict[str, Any]],
            n: int = 5) -> list[tuple[dict[str, Any], float]]:
    others = [(s, miles(store, s)) for s in pool if s["store_code"] != store["store_code"]]
    return sorted(others, key=lambda x: (x[1], x[0]["street"]))[:n]


def nearest_cheaper(city: CityData, store: dict[str, Any], n: int = 5):
    total = store.get("basket_total")
    if total is None:
        return []
    return nearest(city, store, [s for s in city.ranked if s["basket_total"] < total], n)
