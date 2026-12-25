"""The homepage: docs/index.html (the interactive map app) with real content filled in.

docs/index.html marks the places to fill with <!-- seo:NAME --> ... <!-- /seo:NAME --> comments.
Each marked block is replaced, so the built page has a real title, H1, prices and links before
any JavaScript runs. app.js then takes over as before.
"""

import re

from sitegen.data import CityData
from sitegen.layout import Site, e, footer, goatcounter_tag, head_tags, long_date, money
from sitegen.pages import city_path, highest_sentence, lowest_sentence, share_image, store_link

MARKERS = ("head", "tabs", "intro", "headline", "cities", "footer", "goatcounter")


def fill(template: str, blocks: dict[str, str]) -> str:
    for name in MARKERS:
        pattern = re.compile(rf"<!-- seo:{name}\b[^>]*-->.*?<!-- /seo:{name} -->", re.S)
        if not pattern.search(template):
            raise ValueError(f"docs/index.html is missing the <!-- seo:{name} --> block")
        template = pattern.sub(lambda _m, n=name: blocks[n], template, count=1)
    return template


def title_and_description(cities: list[CityData]) -> tuple[str, str]:
    total = sum(len(c.stores) for c in cities)
    first = cities[0]
    title = f"Taco Bell Prices at {total} Stores in {len(cities)} US Cities, Checked Weekly"
    desc = (f"The same {len(first.basket)}-item Taco Bell order costs "
            f"{money(first.ranked[0]['basket_total'])} to {money(first.ranked[-1]['basket_total'])} "
            f"in {first.name}, depending on the store. Weekly menu prices at {total} stores in "
            f"{len(cities)} cities.")
    return title, desc


def render_home(site: Site, template: str, cities: list[CityData]) -> str:
    path = "index.html"
    first = cities[0]
    latest = max(c.run_date for c in cities)
    total = sum(len(c.stores) for c in cities)
    title, desc = title_and_description(cities)
    lk = lambda s, c=first: store_link(site, path, c, s)  # noqa: E731

    tabs = "".join(
        f'<a href="?city={e(c.id)}" title="{e(c.name)}"'
        f'{" aria-current=\"page\"" if c is first else ""}>{e(c.short)}</a>' for c in cities)

    intro = (f'<h1 id="page-title" class="page-h1">Taco Bell prices at {total} stores in '
             f"{len(cities)} US cities</h1>\n"
             f'      <p class="answer" id="answer">{lowest_sentence(first.name, first.ranked, "basket_total", lk)} '
             f"{highest_sentence(first.ranked, 'basket_total', lk)}</p>")

    lo, hi = first.ranked[0], first.ranked[-1]
    headline = (
        f'<span class="line"><span class="price cheap" id="h-lo" data-val="{lo["basket_total"]}">'
        f'{money(lo["basket_total"])}</span> <span id="h-lo-where">on {e(lo["street"])}.</span></span>\n'
        f'        <span class="line"><span class="price pricey" id="h-hi" data-val="{hi["basket_total"]}">'
        f'{money(hi["basket_total"])}</span> <span id="h-hi-where">on {e(hi["street"])}.</span></span>')

    rows = []
    for c in cities:
        if not c.ranked:
            continue
        clo, chi = c.ranked[0], c.ranked[-1]
        rows.append(
            f'<tr><td><a href="{e(site.href(path, city_path(c)))}">{e(c.name)}</a></td>'
            f'<td class="num">{len(c.stores)}</td>'
            f'<td class="num lo">{money(clo["basket_total"])}</td>'
            f"<td>{store_link(site, path, c, clo)}</td>"
            f'<td class="num hi">{money(chi["basket_total"])}</td>'
            f'<td><time datetime="{c.run_date.isoformat()}">{long_date(c.run_date)}</time></td></tr>')
    cities_html = f"""<section class="wrap cities-summary" aria-labelledby="cities-title">
      <h2 class="slip-title" id="cities-title"><span>Cheapest Taco Bell in each city</span><span class="leader" aria-hidden="true"></span></h2>
      <p class="slip-sub">The same {len(first.basket)}-item basket ({e(", ".join(b["label"] for b in first.basket))}), cheapest and priciest store per city. Stores are only compared within their own city.</p>
      <div class="table-scroll"><table class="slip">
        <thead><tr><th>City</th><th class="num">Stores</th><th class="num">Cheapest</th><th>Cheapest store</th><th class="num">Priciest</th><th>Checked</th></tr></thead>
        <tbody>{"".join(rows)}</tbody>
      </table></div>
      <p class="slip-sub"><a href="methodology/">How prices are collected</a> · <a href="data/">Download the rankings (CSV)</a></p>
    </section>"""

    blocks = {
        "head": head_tags(site, title=title, description=desc, canonical=site.abs(""),
                          image=site.abs(share_image(None))),
        "tabs": tabs,
        "intro": intro,
        "headline": headline,
        "cities": cities_html,
        "footer": footer(site, path, latest),
        "goatcounter": goatcounter_tag(site),
    }
    return fill(template, blocks)


