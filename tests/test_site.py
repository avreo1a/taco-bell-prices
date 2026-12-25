"""The static site build: page rules, the site checks, and switching the base URL."""

import json
import re
import shutil
from pathlib import Path

import pytest

from build_site import build
from config import REPO_ROOT, SiteConfig, load_config, normalize_base_url
from sitegen.checks import check_site

BASE = "https://example.github.io/tb/"
OTHER = "https://tacoprices.example.com/"
SITE = SiteConfig(base_url=BASE, goatcounter="https://x.goatcounter.com/count", max_item_pages=4)
STATES = {"nyc": "NY", "austin": "TX"}
BASKET = [{"item_id": "T", "label": "Taco", "alternates": []},
          {"item_id": "D", "label": "Large Drink", "alternates": []}]
ITEMS = {"T": ("Crunchy Taco®", "tacos"), "D": ("Large Drink", "drinks"),
         "X": ("Bean Burrito", "burritos"), "Y": ("Soft Taco", "tacos"),
         "Z": ("Nachos", "nachos"), "S": ("Hot Sauce", "sauces")}

# (code, street, locality, area, lat, lon, {item: price}); a store missing T or D has no total.
NYC = [
    ("Q1", "1 Main St", "Jackson Heights", "Queens", 40.75, -73.88,
     {"T": 2.0, "D": 3.0, "X": 4.0, "Y": 2.0, "Z": 5.0, "S": 0.1}),
    ("Q2", "2 Oak Ave", "Flushing", "Queens", 40.76, -73.83,
     {"T": 2.5, "D": 3.0, "X": 4.5, "Y": 2.2, "Z": 5.0, "S": 0.2}),
    ("Q3", "3 Elm Rd", "Astoria", "Queens", 40.77, -73.92,
     {"T": 2.5, "D": 3.5, "X": 4.2, "Y": 2.4, "Z": 5.5, "S": 0.1}),
    ("Q4", "4 Pine St", "Corona", "Queens", 40.74, -73.86,
     {"D": 3.0, "X": 4.0, "Y": 2.0, "Z": 5.0, "S": 0.1}),
    ("B1", "5 Grand Concourse", "Bronx", "Bronx", 40.83, -73.92,
     {"T": 3.0, "D": 3.0, "X": 4.9, "Y": 2.6, "Z": 6.0, "S": 0.3}),
    ("B2", "6 Fordham Rd", "Bronx", "Bronx", 40.86, -73.89,
     {"T": 2.0, "D": 3.2, "X": 4.0, "Y": 2.1, "Z": 5.0, "S": 0.1}),
]
AUSTIN = [
    ("A1", "10 Congress Ave", "Austin", "Travis", 30.27, -97.74, {"T": 1.5, "D": 2.5, "X": 3.0}),
    ("A2", "11 Lamar Blvd", "Austin", "Travis", 30.28, -97.75, {"T": 1.7, "D": 2.5, "X": 3.1}),
    ("A3", "12 Burnet Rd", "Austin", "Travis", 30.33, -97.74, {"T": 1.9, "D": 2.6, "X": 3.3}),
]


def _rank(values: dict[str, float]) -> dict[str, int]:
    """1 = cheapest; equal values share a rank (like the gold tables)."""
    ordered = sorted(values.values())
    return {k: 1 + ordered.index(v) for k, v in values.items()}


def _write_city(data: Path, city_id: str, rows: list, area: str) -> None:
    d = data / city_id
    d.mkdir(parents=True)
    totals = {}
    for code, *_, prices in rows:
        if all(b["item_id"] in prices for b in BASKET):
            totals[code] = round(sum(prices[b["item_id"]] for b in BASKET), 2)
    ranks = _rank(totals)
    stores = [{
        "store_code": code, "street": street, "city": loc, "borough": boro, "zip": "10000",
        "latitude": lat, "longitude": lon, "items_found": sum(b["item_id"] in p for b in BASKET),
        "basket_total": totals.get(code), "basket_rank": ranks.get(code),
        "missing_items": [b["label"] for b in BASKET if b["item_id"] not in p],
        "basket_item_ids": [b["item_id"] if b["item_id"] in p else None for b in BASKET],
    } for code, street, loc, boro, lat, lon, p in rows]
    prices: dict[str, list] = {}
    for item_id in ITEMS:
        at = {code: p[item_id] for code, *_, p in rows if item_id in p}
        if at:
            r = _rank(at)
            rows_ = [[c, v, r[c]] for c, v in at.items()]
            prices[item_id] = sorted(rows_, key=lambda x: (x[2], x[0]))
    items = [{"item_id": i, "item_name": ITEMS[i][0], "category": ITEMS[i][1],
              "stores": len(prices[i]), "min_price": min(x[1] for x in prices[i]),
              "max_price": max(x[1] for x in prices[i])} for i in prices]
    meta = {"city": {"id": city_id, "area": area}, "run_date": "2026-12-01",
            "previous_run_date": "2026-11-24", "run_dates": ["2026-11-24", "2026-12-01"],
            "store_count": len(rows), "item_count": len(items), "basket": BASKET,
            "failed_stores": ["999999"], "has_operators": False}
    changes = [{"store_code": rows[0][0], "street": rows[0][1], "borough": rows[0][3],
                "item_id": "X", "item_name": ITEMS["X"][0], "old_price": 3.8,
                "new_price": rows[0][6]["X"], "change": round(rows[0][6]["X"] - 3.8, 2),
                "pct_change": 5.0}]
    for name, obj in [("meta", meta), ("stores", stores), ("items", items), ("prices", prices),
                      ("price_changes", changes), ("borough_spread", []),
                      ("operator_summary", [])]:
        (d / f"{name}.json").write_text(json.dumps(obj), encoding="utf-8")


@pytest.fixture
def docs(tmp_path) -> Path:
    """A docs/ folder: the real homepage, CSS and JS, with small made-up data."""
    d = tmp_path / "docs"
    d.mkdir()
    for name in ("index.html", "app.js", "style.css", "pages.js"):
        shutil.copy(REPO_ROOT / "docs" / name, d / name)
    data = d / "data"
    data.mkdir()
    (data / "cities.json").write_text(json.dumps([
        {"id": "nyc", "name": "New York City", "short": "NYC", "area": "Borough"},
        {"id": "austin", "name": "Austin", "short": "ATX", "area": "County"}]), encoding="utf-8")
    _write_city(data, "nyc", NYC, "Borough")
    _write_city(data, "austin", AUSTIN, "County")
    return d


@pytest.fixture
def built(docs, tmp_path) -> Path:
    out = tmp_path / "site"
    counts, problems = build(docs, out, SITE, STATES)
    assert problems == []
    return out


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _title(html: str) -> str:
    return re.search(r"<title>(.*?)</title>", html, re.S).group(1)


# ---------- what gets built ----------


def test_page_counts_by_type(docs, tmp_path):
    counts, problems = build(docs, tmp_path / "site", SITE, STATES)
    assert problems == []
    # Queens has 3 ranked stores (page); the Bronx has 2 (no page); Travis has 3 (page).
    assert counts == {"home": 1, "city": 2, "area": 2, "store": 9, "item": 7,
                      "methodology": 1, "data": 1, "404": 1}


def test_area_page_needs_three_ranked_stores(built):
    assert (built / "nyc" / "queens" / "index.html").exists()
    assert not (built / "nyc" / "bronx").exists()
    # the Bronx is still listed on the city page, just not linked
    assert "Bronx" in _read(built / "nyc" / "index.html")


def test_item_pages_basket_first_sauces_never(built):
    names = sorted(p.name for p in (built / "nyc" / "item").iterdir())
    assert "crunchy-taco" in names and "large-drink" in names   # basket items, ® dropped
    assert "hot-sauce" not in names                             # sauces never get a page
    assert len(names) == SITE.max_item_pages                    # capped
    # Austin's drink costs the same everywhere but is a basket item, so it still has a page
    assert (built / "austin" / "item" / "large-drink" / "index.html").exists()


def test_unranked_store_says_so_without_rank_or_zero(built):
    html = _read(built / "nyc" / "store" / "Q4" / "index.html")
    assert "has no basket total this week because it doesn&#x27;t sell the Taco" in html
    assert "$0.00" not in html
    assert "Rank in New York City" not in html
    assert "Nearest cheaper stores" not in html


def test_store_page_facts(built):
    html = _read(built / "nyc" / "store" / "Q2" / "index.html")
    # totals: Q1 $5.00, B2 $5.20, Q2 $5.50, Q3 and B1 $6.00
    assert "costs <strong>$5.50</strong>, #3 of 5 in New York City" in html
    assert "tied for the priciest of 5" in _read(built / "nyc" / "store" / "Q3" / "index.html")
    assert "Nearest cheaper stores" in html
    assert 'href="../Q1/"' in html           # Q1 ($5.00) is a nearby cheaper store
    assert "Prices last checked" in html and 'datetime="2026-12-01"' in html


def test_one_sentence_answer_comes_first(built):
    html = _read(built / "nyc" / "queens" / "index.html")
    after_h1 = html.split("</h1>", 1)[1]
    answer = re.search(r'<p class="answer">(.*?)</p>', after_h1, re.S).group(1)
    assert answer.startswith("The cheapest Taco Bell in Queens is ")
    assert "where the basket costs <strong>$5.00</strong>" in answer


def test_footer_disclaimer_and_breadcrumbs_on_every_page(built):
    for f in built.rglob("*.html"):
        html = _read(f)
        assert "Unofficial. Not affiliated with Taco Bell." in html, f
    store = _read(built / "nyc" / "store" / "Q1" / "index.html")
    assert '"@type":"BreadcrumbList"' in store
    assert re.findall(r'<nav class="crumbs".*?</nav>', store, re.S)


def test_no_restaurant_or_review_markup(built):
    for f in built.rglob("*.html"):
        html = _read(f)
        for banned in ('"Restaurant"', '"FoodEstablishment"', '"Review"', '"AggregateRating"',
                       '"Organization"', "Brand"):
            assert banned not in html, (f, banned)
    data_page = _read(built / "data" / "index.html")
    assert '"@type":"Dataset"' in data_page


def test_homepage_has_real_content_without_javascript(built):
    html = _read(built / "index.html")
    assert _title(html) == "Taco Bell Prices at 9 Stores in 2 US Cities, Checked Weekly"
    assert html.count("<h1") == 1
    assert f'<link rel="canonical" href="{BASE}">' in html
    assert ">$5.00</span>" in html and "$0.00" not in html      # NYC's cheapest basket
    for city in ("nyc", "austin"):
        assert f'href="{city}/"' in html
    assert "seo:" not in html                                     # every marker was filled


def test_csv_download(built):
    lines = _read(built / "data" / "basket-rankings.csv").splitlines()
    assert lines[0].startswith("run_date,city_id,city,area_type,area,store_code")
    assert len(lines) == 1 + len(NYC) + len(AUSTIN)
    q4 = next(line for line in lines if ",Q4," in line)
    assert q4.endswith(",,,5,Taco")                     # no total, no rank, says what's missing
    assert (built / "data" / "nyc-basket-rankings.csv").exists()


def test_share_images(built):
    from PIL import Image
    for name in ("nyc", "austin", "home"):
        img = Image.open(built / "share" / f"{name}.png")
        assert img.size == (1200, 630)
        assert (built / "share" / f"{name}.png").stat().st_size < 150_000


def test_existing_urls_still_work(built):
    for path in ("index.html", "app.js", "style.css", "data/cities.json", "data/nyc/stores.json"):
        assert (built / path).exists(), path


# ---------- the checks catch real problems ----------


def _edit(path: Path, old: str, new: str) -> None:
    html = _read(path)
    assert old in html
    path.write_text(html.replace(old, new, 1), encoding="utf-8")


def test_check_catches_duplicate_titles(built):
    a = built / "nyc" / "store" / "Q1" / "index.html"
    b = built / "nyc" / "store" / "Q2" / "index.html"
    _edit(b, _title(_read(b)), _title(_read(a)))
    assert any("duplicate title" in p for p in check_site(built, BASE))


def test_check_catches_missing_description(built):
    page = built / "nyc" / "item" / "bean-burrito" / "index.html"
    html = _read(page)
    page.write_text(re.sub(r'<meta name="description"[^>]*>', "", html), encoding="utf-8")
    assert any("missing meta description" in p and "bean-burrito" in p
               for p in check_site(built, BASE))


def test_check_catches_broken_internal_link(built):
    _edit(built / "nyc" / "index.html", "</main>", '<a href="store/NOPE/">x</a></main>')
    assert any("broken link store/NOPE/" in p for p in check_site(built, BASE))


def test_check_catches_sitemap_url_without_page(built):
    shutil.rmtree(built / "austin" / "store" / "A3")
    problems = check_site(built, BASE)
    assert any(p.startswith("sitemap:") and "austin/store/A3/" in p for p in problems)


def test_check_reports_unreadable_sitemap(built):
    (built / "sitemap.xml").write_text("<urlset><url>", encoding="utf-8")
    assert any("sitemap.xml doesn't parse" in p for p in check_site(built, BASE))


def test_check_catches_page_missing_from_sitemap(built):
    sitemap = built / "sitemap.xml"
    text = re.sub(r"  <url><loc>[^<]*methodology/</loc>.*?</url>\n", "", _read(sitemap))
    sitemap.write_text(text, encoding="utf-8")
    problems = check_site(built, BASE)
    assert any("methodology/ isn't listed" in p for p in problems)


# ---------- one base URL ----------


@pytest.mark.parametrize("base", [BASE, OTHER])
def test_base_url_drives_every_absolute_url(docs, tmp_path, base):
    out = tmp_path / "site"
    _, problems = build(docs, out, SITE, STATES, base_url=base)
    assert problems == []       # includes: canonical, og:url/image, twitter, JSON-LD, sitemap
    other = OTHER if base == BASE else BASE
    for f in out.rglob("*"):
        if f.suffix in (".html", ".xml", ".csv", ".txt"):
            assert other not in _read(f), f"{f} still mentions {other}"
            assert "avreo1a.github.io" not in _read(f), f
    home = _read(out / "index.html")
    assert f'<link rel="canonical" href="{base}">' in home
    assert f'<meta property="og:image" content="{base}share/home.png">' in home
    sitemap = _read(out / "sitemap.xml")
    assert all(loc.startswith(base) for loc in re.findall(r"<loc>(.*?)</loc>", sitemap))
    store = _read(out / "nyc" / "store" / "Q1" / "index.html")
    assert f'"item":"{base}nyc/store/Q1/"' in store


def test_base_url_is_normalized():
    assert normalize_base_url("https://x.com") == "https://x.com/"
    assert normalize_base_url(" https://x.github.io/repo// ") == "https://x.github.io/repo/"
    with pytest.raises(ValueError):
        normalize_base_url("x.com")


def test_config_has_one_base_url():
    cfg = load_config()
    assert cfg.site is not None and cfg.site.base_url.endswith("/")
    assert {c.state for c in cfg.cities} >= {"NY", "GA"}


def test_build_refuses_to_empty_a_folder_it_did_not_make(docs, tmp_path):
    out = tmp_path / "precious"
    out.mkdir()
    (out / "keep.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(SystemExit):
        build(docs, out, SITE, STATES)
    assert (out / "keep.txt").exists()
