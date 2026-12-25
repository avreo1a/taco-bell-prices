"""Build the public website into _site/ from docs/ and the exported price data.

  python src/build_site.py                      # build into _site/ and check it
  python src/build_site.py --out /tmp/site      # somewhere else
  python src/build_site.py --base-url https://example.com/   # try another domain

Copies docs/ (the interactive map, its JSON data, CSS and JS) and adds:
  {city}/                     city page                 {city}/{area}/   borough / county page
  {city}/store/{code}/        one page per store        {city}/item/{slug}/   popular items
  methodology/  data/  404.html  sitemap.xml  share/*.png  data/*basket-rankings.csv
Then checks the result (titles, descriptions, links, sitemap, base URL) and exits 1 on any problem,
so the deploy step never publishes a broken site. GitHub Pages keeps serving the last good one.
"""

import argparse
import csv
import io
import logging
import shutil
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit
from xml.sax.saxutils import escape as xml_escape

from config import DEFAULT_CONFIG, REPO_ROOT, SiteConfig, load_config, normalize_base_url
from sitegen import pages as P
from sitegen.checks import check_site
from sitegen.data import CityData, load_all
from sitegen.home import render_home
from sitegen.layout import Page, Site, render
from sitegen.share import write_images

log = logging.getLogger("build_site")
MARK = ".built-by-build-site"


def _prepare_out(out: Path, docs: Path) -> None:
    """Start from an empty folder. Only ever deletes a folder this script made."""
    out, docs = out.resolve(), docs.resolve()
    if out in (docs, REPO_ROOT.resolve()) or docs.is_relative_to(out):
        raise SystemExit(f"refusing to build into {out}: it holds the source files")
    if out.exists():
        if not (out / MARK).exists() and any(out.iterdir()):
            raise SystemExit(f"refusing to empty {out}: it wasn't made by build_site.py")
        shutil.rmtree(out)
    shutil.copytree(docs, out)
    (out / MARK).write_text("This folder is rebuilt by src/build_site.py.\n", encoding="utf-8")


def _write(out: Path, rel: str, text: str) -> None:
    path = out / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


CSV_COLUMNS = ["run_date", "city_id", "city", "area_type", "area", "store_code", "street",
               "locality", "state", "zip", "latitude", "longitude", "basket_total",
               "basket_rank", "ranked_stores_in_city", "missing_basket_items"]


def _csv(cities: list[CityData]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_COLUMNS)
    for c in cities:
        rows = sorted(c.stores, key=lambda s: (s.get("basket_rank") is None,
                                               s.get("basket_rank") or 0, s["street"]))
        for s in rows:
            w.writerow([c.run_date.isoformat(), c.id, c.name, c.area_word, s["borough"],
                        s["store_code"], s["street"], s.get("city") or "", c.state, s["zip"],
                        s["latitude"], s["longitude"],
                        "" if s.get("basket_total") is None else f"{s['basket_total']:.2f}",
                        s.get("basket_rank") or "", len(c.ranked),
                        "; ".join(s.get("missing_items") or [])])
    return buf.getvalue()


def _sitemap(site: Site, entries: list[tuple[str, str]]) -> str:
    urls = "".join(f"  <url><loc>{xml_escape(site.abs(p))}</loc><lastmod>{d}</lastmod></url>\n"
                   for p, d in entries)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + urls + "</urlset>\n")


def build(docs: Path, out: Path, site_cfg: SiteConfig, states: dict[str, str],
          base_url: str | None = None) -> tuple[Counter, list[str]]:
    """Build the site. Returns (page counts by type, problems found by the checks)."""
    base = normalize_base_url(base_url or site_cfg.base_url)
    _prepare_out(out, docs)
    cities = [c for c in load_all(out / "data", site_cfg, states) if c.ranked]
    if not cities:
        raise SystemExit("no city has data with a basket total; nothing to build")
    site = Site(base_url=base, goatcounter=site_cfg.goatcounter,
                cities=[(c.id, c.short, c.name) for c in cities])

    built: list[tuple[str, Page]] = []
    for c in cities:
        if pg := P.city_page(site, c):
            built.append(("city", pg))
        built += [("area", pg) for a in c.areas if (pg := P.area_page(site, c, a))]
        built += [("store", pg) for s in c.stores if (pg := P.store_page(site, c, s))]
        built += [("item", pg) for it in c.page_items if (pg := P.item_page(site, c, it))]
    basket = cities[0].basket
    built += [("methodology", P.methodology_page(site, cities, basket)),
              ("data", P.data_page(site, cities)),
              ("404", P.not_found_page(site, cities))]

    for _, pg in built:
        _write(out, pg.path, render(site, pg))
    _write(out, "index.html", render_home(site, (docs / "index.html").read_text(encoding="utf-8"),
                                          cities))

    _write(out, P.csv_path(None), _csv(cities))
    for c in cities:
        _write(out, P.csv_path(c), _csv([c]))

    host = (urlsplit(base).netloc + urlsplit(base).path).rstrip("/")
    write_images(cities, out, host)

    latest = max(c.run_date for c in cities).isoformat()
    entries = [("", latest)] + [(pg.path, pg.lastmod.isoformat()) for _, pg in built
                                if pg.lastmod and not pg.noindex]
    _write(out, "sitemap.xml", _sitemap(site, entries))

    counts = Counter(kind for kind, _ in built)
    counts["home"] = 1
    return counts, check_site(out, base)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--out", type=Path, default=REPO_ROOT / "_site")
    p.add_argument("--docs", type=Path, default=REPO_ROOT / "docs")
    p.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    p.add_argument("--base-url", default=None, help="override site.base_url from config.yaml")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")

    cfg = load_config(args.config)
    if cfg.site is None:
        log.error("config.yaml has no site: section")
        return 1
    states = {c.id: c.state for c in cfg.cities}
    counts, problems = build(args.docs, args.out, cfg.site, states, args.base_url)
    for kind in ("home", "city", "area", "store", "item", "methodology", "data", "404"):
        log.info("%-12s %5d page(s)", kind, counts.get(kind, 0))
    log.info("total        %5d pages in %s", sum(counts.values()), args.out)
    if problems:
        for line in problems[:200]:
            log.error("%s", line)
        log.error("site checks failed: %d problem(s); not deployable", len(problems))
        return 1
    log.info("site checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
