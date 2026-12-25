"""The HTML around every generated page: head tags, masthead, breadcrumbs, footer.

Links between pages are relative (so the site works under /taco-bell-prices/ today and at a
domain root later). Only canonical, Open Graph, Twitter, JSON-LD and the sitemap use absolute
URLs, and every one of those is built from Site.base_url.
"""

import json
from dataclasses import dataclass
from datetime import date
from html import escape
from posixpath import relpath
from typing import Any

FOOTER_DISCLAIMER = "Unofficial. Not affiliated with Taco Bell."
SITE_NAME = "Taco Bell Price Tracker (unofficial)"
REPO_URL = "https://github.com/avreo1a/taco-bell-prices"


def e(text: Any) -> str:
    return escape(str(text), quote=True)


def money(v: float) -> str:
    return f"${v:,.2f}"


def long_date(d: date) -> str:
    return f"{d:%B} {d.day}, {d.year}"


@dataclass
class Page:
    path: str                 # output file, relative to the site root: "nyc/queens/index.html"
    title: str
    description: str
    h1: str
    body: str                 # HTML for inside <main>, after the H1
    crumbs: list[tuple[str, str]]   # [(label, path)], ending with this page
    last_checked: date | None
    og_image: str             # path of the share image, relative to the site root
    jsonld: list[dict[str, Any]] | None = None
    noindex: bool = False
    current_city: str = ""
    lastmod: date | None = None     # for the sitemap; None = not in the sitemap

    @property
    def url_path(self) -> str:
        """The page's public path: "nyc/queens/" for nyc/queens/index.html, "" for the home."""
        return self.path.removesuffix("index.html")


@dataclass
class Site:
    base_url: str             # ends in "/"
    goatcounter: str
    cities: list[tuple[str, str, str]]   # [(id, short, name)] for the masthead

    def abs(self, path: str) -> str:
        return self.base_url + path.removesuffix("index.html")

    def href(self, page_path: str, target: str) -> str:
        """Relative link from page_path's folder to target (a site-root path)."""
        here = page_path.rsplit("/", 1)[0] if "/" in page_path else "."
        is_dir = target == "" or target.endswith("/")
        rel = relpath(target or ".", here)
        if rel == ".":
            return "./"
        return rel + ("/" if is_dir and not rel.endswith("/") else "")


def breadcrumb_jsonld(site: Site, crumbs: list[tuple[str, str]]) -> dict[str, Any]:
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i, "name": label, "item": site.abs(path)}
            for i, (label, path) in enumerate(crumbs, 1)
        ],
    }


def jsonld_script(obj: dict[str, Any]) -> str:
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f'<script type="application/ld+json">{text}</script>'


def head_tags(site: Site, *, title: str, description: str, canonical: str, image: str,
              noindex: bool = False, og_type: str = "website") -> str:
    """Everything SEO-related in <head>: shared by generated pages and the homepage."""
    tags = [
        f"<title>{e(title)}</title>",
        f'<meta name="description" content="{e(description)}">',
        f'<link rel="canonical" href="{e(canonical)}">',
        f'<meta property="og:type" content="{og_type}">',
        f'<meta property="og:site_name" content="{e(SITE_NAME)}">',
        f'<meta property="og:title" content="{e(title)}">',
        f'<meta property="og:description" content="{e(description)}">',
        f'<meta property="og:url" content="{e(canonical)}">',
        f'<meta property="og:image" content="{e(image)}">',
        '<meta property="og:image:width" content="1200">',
        '<meta property="og:image:height" content="630">',
        '<meta name="twitter:card" content="summary_large_image">',
        f'<meta name="twitter:title" content="{e(title)}">',
        f'<meta name="twitter:description" content="{e(description)}">',
        f'<meta name="twitter:image" content="{e(image)}">',
    ]
    if noindex:
        tags.append('<meta name="robots" content="noindex">')
    return "\n  ".join(tags)


def goatcounter_tag(site: Site) -> str:
    if not site.goatcounter:
        return ""
    return (f'<script data-goatcounter="{e(site.goatcounter)}" async '
            'src="//gc.zgo.at/count.js"></script>')


def footer(site: Site, page_path: str, last_checked: date | None, absolute: bool = False) -> str:
    link = (lambda t: site.abs(t)) if absolute else (lambda t: site.href(page_path, t))
    checked = (f'Prices last checked <time datetime="{last_checked.isoformat()}">'
               f"{long_date(last_checked)}</time>. " if last_checked else "")
    cities = " · ".join(f'<a href="{e(link(cid + "/"))}">{e(name)}</a>'
                        for cid, _, name in site.cities)
    return f"""<footer class="wrap colophon">
    <div class="about">
      <section aria-labelledby="about-title">
        <h2 id="about-title">About</h2>
        <p>An unofficial tracker of regular Taco Bell menu prices, checked once a week at every store in {len(site.cities)} US metro areas. {checked}Prices come from each store's public online menu, one request per store per week. Happier Hour discounts are left out, and prices in the store or on delivery apps can differ.</p>
        <p class="disclaimer"><strong>{FOOTER_DISCLAIMER}</strong></p>
      </section>
      <ul class="about-links">
        <li><a href="{e(link("methodology/"))}">How prices are collected</a></li>
        <li><a href="{e(link("data/"))}">Download the data (CSV)</a></li>
        <li><a href="{REPO_URL}">Source code and weekly history on GitHub</a></li>
        <li><a href="{REPO_URL}/issues">Report a wrong price or a problem</a></li>
      </ul>
    </div>
    <nav class="foot-nav" aria-label="Site">
      <p><a href="{e(link(""))}">Map of every store</a> · {cities}</p>
    </nav>
  </footer>"""


def masthead(site: Site, page_path: str, current_city: str, absolute: bool = False) -> str:
    link = (lambda t: site.abs(t)) if absolute else (lambda t: site.href(page_path, t))
    tabs = "".join(
        f'<a href="{e(link(cid + "/"))}" title="{e(name)}"'
        f'{" aria-current=\"page\"" if cid == current_city else ""}>{e(short)}</a>'
        for cid, short, name in site.cities)
    return f"""<header class="wrap masthead">
    <a class="brand" href="{e(link(""))}">Taco Bell Prices</a>
    <nav class="city-tabs" aria-label="City">{tabs}</nav>
    <span class="run-info">Unofficial price tracker</span>
  </header>"""


def breadcrumbs(site: Site, page: Page) -> str:
    if len(page.crumbs) < 2:
        return ""
    parts = []
    for i, (label, path) in enumerate(page.crumbs):
        if i == len(page.crumbs) - 1:
            parts.append(f'<li><span aria-current="page">{e(label)}</span></li>')
        else:
            parts.append(f'<li><a href="{e(site.href(page.path, path))}">{e(label)}</a></li>')
    return f'<nav class="crumbs" aria-label="Breadcrumb"><ol>{"".join(parts)}</ol></nav>'


def render(site: Site, page: Page) -> str:
    absolute = page.path == "404.html"   # a 404 is served at any URL, so its links can't be relative
    asset = (lambda t: site.abs(t)) if absolute else (lambda t: site.href(page.path, t))
    jsonld = list(page.jsonld or [])
    if len(page.crumbs) >= 2:
        jsonld.insert(0, breadcrumb_jsonld(site, page.crumbs))
    checked = (f'<p class="checked">Prices last checked <time datetime="{page.last_checked.isoformat()}">'
               f"{long_date(page.last_checked)}</time></p>" if page.last_checked else "")
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  {head_tags(site, title=page.title, description=page.description, canonical=site.abs(page.path),
             image=site.abs(page.og_image), noindex=page.noindex)}
  <meta name="theme-color" content="#0b0a0d">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@700;800&family=IBM+Plex+Mono:wght@400;500;700&family=IBM+Plex+Sans:wght@400;500;600&display=swap">
  <link rel="stylesheet" href="{e(asset("style.css"))}">
  {"".join(jsonld_script(j) for j in jsonld)}
</head>
<body class="page">
  {masthead(site, page.path, page.current_city, absolute)}
  <main class="wrap page-main">
    {breadcrumbs(site, page)}
    <h1 class="page-h1">{e(page.h1)}</h1>
    {checked}
    {page.body}
  </main>
  {footer(site, page.path, page.last_checked, absolute)}
  <script src="{e(asset("pages.js"))}" defer></script>
  {goatcounter_tag(site)}
</body>
</html>
"""
