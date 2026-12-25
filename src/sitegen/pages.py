"""One function per page type. Each returns a layout.Page (or None when there isn't enough data).

Every number on a page comes from the exported data. Sentences only describe that data.
"""

import statistics
from typing import Any

from sitegen.data import (
    Area,
    CityData,
    Item,
    area_rank,
    clean_name,
    nearest,
    nearest_cheaper,
    ties_at,
)
from sitegen.layout import REPO_URL, Page, Site, e, long_date, money

# ---------- paths ----------


def city_path(c: CityData) -> str:
    return f"{c.id}/"


def area_path(c: CityData, a: Area) -> str:
    return f"{c.id}/{a.slug}/"


def store_path(c: CityData, s: dict[str, Any]) -> str:
    return f"{c.id}/store/{s['store_code']}/"


def item_path(c: CityData, it: Item) -> str:
    return f"{c.id}/item/{it.slug}/"


def share_image(c: CityData | None) -> str:
    return f"share/{c.id}.png" if c else "share/home.png"


def csv_path(c: CityData | None) -> str:
    return f"data/{c.id}-basket-rankings.csv" if c else "data/basket-rankings.csv"


# ---------- wording helpers ----------


def place(s: dict[str, Any]) -> str:
    """'8301 37th Ave, Jackson Heights'."""
    loc = s.get("city") or s["borough"]
    return f"{s['street']}, {loc}"


def join_and(parts: list[str]) -> str:
    if len(parts) <= 2:
        return " and ".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def plural(n: int, word: str, many: str | None = None) -> str:
    return f"{n} {word if n == 1 else (many or word + 's')}"


def basket_labels(c: CityData) -> list[str]:
    return [b["label"] for b in c.basket]


def basket_sentence(c: CityData) -> str:
    return (f"The basket is one each of {join_and(basket_labels(c))}, at regular menu prices "
            "before tax. Stores are only compared with stores in the same city.")


def missing_text(s: dict[str, Any]) -> str:
    missing = s.get("missing_items") or []
    if not missing:
        return "isn't missing any basket item, but has no basket total"
    return f"doesn't sell the {join_and(missing)}"


def cat_label(cat: str) -> str:
    text = cat.replace("-", " ").strip()
    return text[:1].upper() + text[1:]


def link(site: Site, page_path: str, target: str, text: str) -> str:
    return f'<a href="{e(site.href(page_path, target))}">{e(text)}</a>'


def store_link(site: Site, page_path: str, c: CityData, s: dict[str, Any]) -> str:
    return link(site, page_path, store_path(c, s), place(s))


def lowest_sentence(scope: str, rows: list[dict[str, Any]], key: str, linker,
                    item: str = "") -> str:
    """The page's one-sentence answer. For the basket: 'The cheapest Taco Bell in Queens is X,
    where the basket costs $Y.' For an item: 'The cheapest Crunchwrap Supreme at a Taco Bell in
    NYC is $Y, at X.' Ties name up to three stores."""
    lo = rows[0][key]
    tied = ties_at(rows, lo, key)
    names = [linker(s) for s in tied[:3]]
    more = f" and {len(tied) - 3} more" if len(tied) > 3 else ""
    if item:
        where = names[0] if len(tied) == 1 else f"{len(tied)} stores: {', '.join(names)}{more}"
        return (f"The cheapest {e(item)} at a Taco Bell in {e(scope)} is "
                f"<strong>{money(lo)}</strong>, at {where}.")
    if len(tied) == 1:
        return (f"The cheapest Taco Bell in {e(scope)} is {names[0]}, "
                f"where the basket costs <strong>{money(lo)}</strong>.")
    return (f"The cheapest basket at a Taco Bell in {e(scope)} is <strong>{money(lo)}</strong>, "
            f"at {len(tied)} stores: {', '.join(names)}{more}.")


def highest_sentence(rows: list[dict[str, Any]], key: str, linker, same: str = "order") -> str:
    """'The priciest is X at $Y, $D more for the same order.' Handles ties."""
    lo, hi = rows[0][key], rows[-1][key]
    if hi == lo:
        return f"Every store here charges the same: {money(lo)}."
    tied = ties_at(rows, hi, key)
    gap = f"{money(hi - lo)} more for the same {same}"
    if len(tied) == 1:
        return f"The priciest is {linker(tied[0])} at <strong>{money(hi)}</strong>, {gap}."
    names = ", ".join(linker(s) for s in tied[:3])
    more = f" and {len(tied) - 3} more" if len(tied) > 3 else ""
    return (f"The priciest, <strong>{money(hi)}</strong>, is charged at {len(tied)} stores "
            f"({names}{more}): {gap}.")


def share_bar(site: Site, page_path: str, c: CityData | None) -> str:
    canonical = site.abs(page_path)
    parts = [f'<button type="button" class="btn" data-share="{e(canonical)}" '
             'data-goatcounter-click="share-button" data-goatcounter-title="Share button">Share this page</button>']
    if c:
        parts.insert(0, f'<a class="btn" href="{e(site.href(page_path, "") + "?city=" + c.id)}">'
                        f"Open the {e(c.name)} map</a>")
        parts.append(f'<a class="btn" href="{e(site.href(page_path, csv_path(c)))}" download '
                     'data-goatcounter-click="csv-download" '
                     f'data-goatcounter-title="CSV download: {e(c.id)}">Download rankings (CSV)</a>')
    return f'<p class="actions">{"".join(parts)}</p>'


TITLE_MAX = 65


def fit_title(*candidates: str) -> str:
    """The first candidate that fits in about 60 characters (the last one if none do)."""
    for c in candidates:
        if len(c) <= TITLE_MAX:
            return c
    return candidates[-1]


DESC_MAX = 160


def fit_desc(*candidates: str) -> str:
    """The first description that fits in what search results show (the last if none do)."""
    for c in candidates:
        if len(c) <= DESC_MAX:
            return c
    return candidates[-1]


def table(head: list[str], rows: list[list[str]], num_cols: set[int] = frozenset(),
          caption: str = "") -> str:
    th = "".join(f'<th scope="col"{" class=\"num\"" if i in num_cols else ""}>{h}</th>'
                 for i, h in enumerate(head))
    body = "".join(
        "<tr>" + "".join(f'<td{" class=\"num\"" if i in num_cols else ""}>{cell}</td>'
                         for i, cell in enumerate(r)) + "</tr>"
        for r in rows)
    cap = f"<caption>{caption}</caption>" if caption else ""
    return (f'<div class="table-scroll"><table class="slip">{cap}<thead><tr>{th}</tr></thead>'
            f"<tbody>{body}</tbody></table></div>")


def section(title: str, inner: str, sub: str = "") -> str:
    sub_html = f'<p class="section-sub">{sub}</p>' if sub else ""
    return (f'<section class="block"><h2 class="section-title">{e(title)}</h2>'
            f"{sub_html}{inner}</section>")


def rank_text(rank: int, total: int, tied: bool) -> str:
    return f"{'tied for ' if tied else ''}#{rank} of {total}"


def changes_section(site: Site, page_path: str, c: CityData, rows: list[dict[str, Any]],
                    with_store: bool, with_item: bool, limit: int = 25) -> str:
    if not c.previous_run_date:
        return ""
    since = long_date(c.previous_run_date)
    if not rows:
        return section(f"Changed since {since}", f'<p class="empty-line">No price changes since {e(since)}.</p>')
    rows = sorted(rows, key=lambda r: (-abs(r["change"]), r["item_name"], r["store_code"]))
    by_code = {s["store_code"]: s for s in c.stores}
    body = []
    for r in rows[:limit]:
        cells = []
        if with_item:
            cells.append(e(clean_name(r["item_name"])))
        if with_store:
            s = by_code.get(r["store_code"])
            cells.append(store_link(site, page_path, c, s) if s else e(r["street"]))
        up = r["change"] > 0
        cells += [money(r["old_price"]),
                  f'<span class="{"up" if up else "down"}">{"▲" if up else "▼"} {money(r["new_price"])}</span>']
        body.append(cells)
    head = (["Item"] if with_item else []) + (["Store"] if with_store else []) + ["Was", "Now"]
    n = len(head)
    sub = f"{plural(len(rows), 'price change')} since {e(since)}"
    sub += f"; the {limit} biggest are shown." if len(rows) > limit else "."
    return section(f"Changed since {since}", table(head, body, {n - 2, n - 1}), sub)


def unranked_list(site: Site, page_path: str, c: CityData, stores: list[dict[str, Any]]) -> str:
    rows = [s for s in stores if s.get("basket_total") is None]
    if not rows:
        return ""
    items = "".join(f"<li>{store_link(site, page_path, c, s)}: {e(missing_text(s))}</li>"
                    for s in sorted(rows, key=lambda s: s["street"]))
    return section("No basket total", f'<ul class="plain">{items}</ul>',
                   f"{plural(len(rows), 'store')} can't be ranked this week because a basket "
                   "item isn't on their menu. They are not counted as cheap.")


# ---------- city ----------


def city_page(site: Site, c: CityData) -> Page | None:
    if len(c.ranked) < 3:
        return None
    path = city_path(c) + "index.html"
    lk = lambda s: store_link(site, path, c, s)  # noqa: E731
    lo, hi = c.ranked[0], c.ranked[-1]
    n_ranked = len(c.ranked)

    area_rows = []
    for a in c.areas:
        name = link(site, path, area_path(c, a), a.label) if a.has_page else e(a.label)
        if a.ranked:
            area_rows.append([name, str(len(a.ranked)), f"{money(a.ranked[0]['basket_total'])}",
                              f"{money(a.ranked[-1]['basket_total'])}"])
        else:
            area_rows.append([name, "0", "—", "—"])
    word = c.area_word.lower()
    plural_area = word[:-1] + "ies" if word.endswith("y") else word + "s"

    ranking = [[str(s["basket_rank"]), lk(s), e(c.area_of(s).label), money(s["basket_total"])]
               for s in c.ranked]

    item_rows = [[link(site, path, item_path(c, it), it.name), str(len(it.prices)),
                  money(it.min_price), money(it.max_price)] for it in c.page_items]

    body = f"""
    <p class="answer">{lowest_sentence(c.name, c.ranked, "basket_total", lk)}</p>
    <p>{highest_sentence(c.ranked, "basket_total", lk)} {plural(n_ranked, "store")} out of {len(c.stores)} have a basket total this week.</p>
    <p class="note">{e(basket_sentence(c))} <a href="{e(site.href(path, "methodology/"))}">How prices are collected</a>.</p>
    {share_bar(site, path, c)}
    {section(f"By {c.area_word.lower()}", table([c.area_word, "Stores ranked", "Cheapest", "Priciest"], area_rows, {1, 2, 3}),
             f"Cheapest and priciest basket in each {c.area_word.lower()}. {e(plural_area.capitalize())} with fewer than 3 ranked stores have no page of their own.")}
    {section("Every store, cheapest first", table(["#", "Store", c.area_word, "Basket"], ranking, {0, 3}),
             f"{n_ranked} stores ranked by basket price. Stores with the same total share a rank.")}
    {unranked_list(site, path, c, c.stores)}
    {section("Item prices", table(["Item", "Stores", "Cheapest", "Priciest"], item_rows, {1, 2, 3}),
             f"The basket items and the most widely sold items whose price differs between {c.name} stores.") if item_rows else ""}
    {changes_section(site, path, c, c.changes, with_store=True, with_item=True)}
    """
    desc = (f"The same {len(c.basket)}-item Taco Bell order costs {money(lo['basket_total'])} to "
            f"{money(hi['basket_total'])} across {n_ranked} {c.name} stores. See the cheapest store "
            f"in every {c.area_word.lower()}, with full menu prices.")
    return Page(
        path=path,
        title=f"Cheapest Taco Bell in {c.name}: {len(c.stores)} Stores Compared",
        description=desc, h1=f"Cheapest Taco Bell in {c.name}", body=body,
        crumbs=[("Home", ""), (c.name, city_path(c))],
        last_checked=c.run_date, og_image=share_image(c), current_city=c.id, lastmod=c.run_date,
    )


# ---------- area ----------


def area_page(site: Site, c: CityData, a: Area) -> Page | None:
    if not a.has_page:
        return None
    path = area_path(c, a) + "index.html"
    lk = lambda s: store_link(site, path, c, s)  # noqa: E731
    lo = a.ranked[0]
    city_rank_note = (f"That's #{lo['basket_rank']} of {len(c.ranked)} in {e(c.name)}."
                      if lo["basket_rank"] != 1 else f"That's also the cheapest in all of {e(c.name)}.")
    rows = []
    for s in a.ranked:
        r = area_rank(a, s)
        rows.append([str(r), lk(s), money(s["basket_total"]), f"#{s['basket_rank']} of {len(c.ranked)}"])

    codes = {s["store_code"] for s in a.stores}
    item_rows = []
    for it in c.page_items:
        here = [(code, p) for code, p, _ in it.prices if code in codes]
        if not here:
            continue
        cheapest = min(here, key=lambda x: (x[1], c.by_code[x[0]]["street"]))
        item_rows.append([link(site, path, item_path(c, it), it.name), str(len(here)),
                          money(cheapest[1]), lk(c.by_code[cheapest[0]]),
                          money(max(p for _, p in here))])

    others = [link(site, path, area_path(c, o), o.label) for o in c.areas if o.has_page and o is not a]
    body = f"""
    <p class="answer">{lowest_sentence(a.label, a.ranked, "basket_total", lk)} {city_rank_note}</p>
    <p>{highest_sentence(a.ranked, "basket_total", lk)}</p>
    <p class="note">{e(basket_sentence(c))}</p>
    {share_bar(site, path, c)}
    {section(f"Every store in {a.label}, cheapest first", table(["#", "Store", "Basket", f"Rank in {c.short}"], rows, {0, 2, 3}),
             f"{plural(len(a.ranked), 'store')} with a basket total. Stores with the same total share a rank.")}
    {unranked_list(site, path, c, a.stores)}
    {section(f"Item prices in {a.label}", table(["Item", "Stores", "Cheapest", "Where", "Priciest"], item_rows, {1, 2, 4})) if item_rows else ""}
    {changes_section(site, path, c, [r for r in c.changes if r["store_code"] in codes], with_store=True, with_item=True)}
    {section(f"Other {c.area_word.lower()} pages", f'<p>{" · ".join(others)}</p>') if others else ""}
    """
    lead = (f"The cheapest Taco Bell in {a.label} is {place(lo)}, where a {len(c.basket)}-item basket "
            f"costs {money(lo['basket_total'])}.")
    desc = fit_desc(f"{lead} Compare all {len(a.stores)} stores in {a.label}, {c.name}.",
                    f"{lead} Compare all {len(a.stores)} stores.",
                    f"The cheapest Taco Bell in {a.label} is {lo['street']}: {money(lo['basket_total'])} "
                    f"for a {len(c.basket)}-item basket. All {len(a.stores)} stores compared.")
    return Page(
        path=path,
        title=f"Cheapest Taco Bell in {a.label}, {c.name}: {len(a.stores)} Stores",
        description=desc, h1=f"Cheapest Taco Bell in {a.label}", body=body,
        crumbs=[("Home", ""), (c.name, city_path(c)), (a.label, area_path(c, a))],
        last_checked=c.run_date, og_image=share_image(c), current_city=c.id, lastmod=c.run_date,
    )


# ---------- store ----------


def store_page(site: Site, c: CityData, s: dict[str, Any]) -> Page | None:
    menu = c.store_prices.get(s["store_code"], {})
    if not menu:
        return None
    path = store_path(c, s) + "index.html"
    lk = lambda x: store_link(site, path, c, x)  # noqa: E731
    a = c.area_of(s)
    total = s.get("basket_total")
    n_ranked = len(c.ranked)
    address = f"{s['street']}, {s.get('city') or a.name}, {c.state} {s['zip']}".replace(" ,", ",").strip()

    if total is not None:
        rank = s["basket_rank"]
        tied = len(ties_at(c.ranked, total)) > 1
        if rank == 1:
            standing = (f"the cheapest of {n_ranked} ranked stores in {e(c.name)}" if not tied
                        else f"tied for the cheapest of {n_ranked} ranked stores in {e(c.name)}")
        elif total == c.ranked[-1]["basket_total"]:
            standing = f"{'tied for ' if tied else ''}the priciest of {n_ranked} ranked stores in {e(c.name)}"
        else:
            standing = f"{rank_text(rank, n_ranked, tied)} in {e(c.name)}, where #1 is the cheapest"
        answer = (f"The basket at the Taco Bell at {e(place(s))} costs <strong>{money(total)}</strong>, "
                  f"{standing}.")
        ar = area_rank(a, s)
        facts_rank = (f"<dt>Rank in {e(c.name)}</dt><dd>{rank_text(rank, n_ranked, tied)} (1 = cheapest)</dd>"
                      f"<dt>Rank in {e(a.label)}</dt><dd>#{ar} of {len(a.ranked)}</dd>")
    else:
        answer = (f"The Taco Bell at {e(place(s))} has no basket total this week because it "
                  f"{e(missing_text(s))}, so it isn't ranked.")
        facts_rank = f"<dt>Rank</dt><dd>Not ranked: {e(missing_text(s))}</dd>"

    # The basket, line by line: what filled each slot (a same-price stand-in where used).
    lines = []
    ids = s.get("basket_item_ids") or [None] * len(c.basket)
    for b, used in zip(c.basket, ids, strict=False):
        if used and used in menu:
            name = b["label"] if used == b["item_id"] else f"{c.items[used].name} (stands in for {b['label']})"
            lines.append([e(name), money(menu[used][0])])
        else:
            lines.append([e(b["label"]), '<span class="na">not sold</span>'])
    lines.append(["<strong>Total</strong>",
                  f"<strong>{money(total)}</strong>" if total is not None else '<span class="na">no total</span>'])

    cheaper = nearest_cheaper(c, s)
    cheaper_html = ""
    if total is not None:
        if cheaper:
            rows = [[lk(x), f"{d:.1f} mi", money(x["basket_total"]), money(total - x["basket_total"])]
                    for x, d in cheaper]
            cheaper_html = section("Nearest cheaper stores", table(["Store", "Distance", "Basket", "You save"], rows, {1, 2, 3}),
                                   "Straight-line distance. Only stores with a lower basket total.")
        else:
            cheaper_html = section("Nearest cheaper stores", f'<p class="empty-line">No store in {e(c.name)} has a cheaper basket.</p>')

    near = nearest(c, s, c.stores)
    near_rows = [[lk(x), e(c.area_of(x).label), f"{d:.1f} mi",
                  money(x["basket_total"]) if x.get("basket_total") is not None else '<span class="na">no total</span>']
                 for x, d in near]

    page_items = {it.item_id: it for it in c.page_items}
    by_cat: dict[str, list[tuple[str, float, int, int]]] = {}
    for item_id, (price, rank) in menu.items():
        it = c.items[item_id]
        by_cat.setdefault(it.category, []).append((item_id, price, rank, len(it.prices)))
    menu_html = []
    for cat in sorted(by_cat):
        rows = []
        for item_id, price, rank, n in sorted(by_cat[cat], key=lambda x: c.items[x[0]].name):
            it = c.items[item_id]
            name = link(site, path, item_path(c, it), it.name) if item_id in page_items else e(it.name)
            rows.append([name, money(price), f"#{rank} of {n}"])
        menu_html.append(f"<h3>{e(cat_label(cat))}</h3>"
                         + table(["Item", "Price", "Rank"], rows, {1, 2}))

    own_changes = [r for r in c.changes if r["store_code"] == s["store_code"]]
    area_link = (link(site, path, area_path(c, a), a.label) if a.has_page else e(a.label))
    body = f"""
    <p class="answer">{answer}</p>
    <dl class="facts">
      <dt>Address</dt><dd>{e(address)}</dd>
      <dt>{e(c.area_word)}</dt><dd>{area_link}</dd>
      <dt>Store number</dt><dd>{e(s["store_code"])}</dd>
      {facts_rank}
      <dt>Items on the menu</dt><dd>{len(menu)}</dd>
    </dl>
    {share_bar(site, path, None)}
    {section("The basket here", table(["Item", "Price"], lines, {1}), e(basket_sentence(c)))}
    {cheaper_html}
    {section("Nearby stores", table(["Store", c.area_word, "Distance", "Basket"], near_rows, {2, 3}), "The closest stores, by straight-line distance.") if near_rows else ""}
    {changes_section(site, path, c, own_changes, with_store=False, with_item=True)}
    {section("Full menu prices", "".join(menu_html), f"Regular prices for all {len(menu)} items on this store's online menu. Rank compares the same item across {e(c.name)} stores (1 = cheapest; equal prices share a rank).")}
    """
    loc = f"{s.get('city') or a.name} {c.state}".strip()
    title = fit_title(f"{s['street']} Taco Bell, {loc}: Menu Prices",
                      f"{s['street']} Taco Bell, {loc}: Prices",
                      f"{s['street']} Taco Bell, {loc}",
                      f"{s['street']} Taco Bell Prices",
                      f"{s['street']} Taco Bell")
    if total is not None:
        desc = (f"Menu prices at the Taco Bell at {place(s)}: the {len(c.basket)}-item basket costs "
                f"{money(total)}, #{s['basket_rank']} of {n_ranked} in {c.name}. All {len(menu)} items.")
    else:
        sample_id = next((b["item_id"] for b in c.basket if b["item_id"] in menu), next(iter(sorted(menu))))
        desc = (f"Menu prices for {len(menu)} items at the Taco Bell at {place(s)}, such as "
                f"{c.items[sample_id].name} at {money(menu[sample_id][0])}. No basket total this week.")
    crumbs = [("Home", ""), (c.name, city_path(c))]
    if a.has_page:
        crumbs.append((a.label, area_path(c, a)))
    crumbs.append((s["street"], store_path(c, s)))
    return Page(
        path=path, title=title, description=desc,
        h1=f"Taco Bell prices at {place(s)}", body=body, crumbs=crumbs,
        last_checked=c.run_date, og_image=share_image(c), current_city=c.id, lastmod=c.run_date,
    )


# ---------- item ----------


def item_page(site: Site, c: CityData, it: Item) -> Page | None:
    if len(it.prices) < 3:
        return None
    path = item_path(c, it) + "index.html"
    lk = lambda x: store_link(site, path, c, x)  # noqa: E731
    rows = [{**c.by_code[code], "price": price, "price_rank": rank} for code, price, rank in it.prices]
    rows.sort(key=lambda r: (r["price"], r["street"]))
    lo, hi = rows[0]["price"], rows[-1]["price"]
    middle = statistics.median(r["price"] for r in rows)

    area_rows = []
    for a in c.areas:
        here = [r for r in rows if r["borough"] == a.name]
        if here:
            name = link(site, path, area_path(c, a), a.label) if a.has_page else e(a.label)
            area_rows.append([name, str(len(here)), money(here[0]["price"]), money(here[-1]["price"])])

    store_rows = [[str(r["price_rank"]), lk(r), e(c.area_of(r).label), money(r["price"])] for r in rows]
    others = [link(site, path, item_path(c, o), o.name) for o in c.page_items if o is not it]
    changes = [r for r in c.changes if str(r["item_id"]) == it.item_id]
    body = f"""
    <p class="answer">{lowest_sentence(c.name, rows, "price", lk, item=it.name)}</p>
    <p>{highest_sentence(rows, "price", lk, same="item")}</p>
    <dl class="facts">
      <dt>Sold at</dt><dd>{len(rows)} of {len(c.stores)} stores</dd>
      <dt>Price range</dt><dd>{money(lo)} to {money(hi)}</dd>
      <dt>Middle price</dt><dd>{money(middle)} (half the stores charge less, half more)</dd>
    </dl>
    {share_bar(site, path, None)}
    {section(f"By {c.area_word.lower()}", table([c.area_word, "Stores", "Cheapest", "Priciest"], area_rows, {1, 2, 3}))}
    {section("Every store, cheapest first", table(["#", "Store", c.area_word, "Price"], store_rows, {0, 3}), "Regular menu price before tax. Equal prices share a rank.")}
    {changes_section(site, path, c, changes, with_store=True, with_item=False)}
    {section(f"Other items in {c.name}", f'<p>{" · ".join(others)}</p>') if others else ""}
    """
    title = fit_title(f"{it.name} Price in {c.name}: {money(lo)} to {money(hi)}",
                      f"{it.name} Price in {c.name}",
                      f"{it.name} Price, {c.short}")
    lead = f"A {it.name} costs {money(lo)} to {money(hi)} at Taco Bell in {c.name}."
    desc = fit_desc(f"{lead} Cheapest at {place(rows[0])}. Prices at all {len(rows)} stores that sell it.",
                    f"{lead} Cheapest at {place(rows[0])}. Prices at all {len(rows)} stores.",
                    f"{lead} Cheapest at {rows[0]['street']}. All {len(rows)} stores.",
                    f"{lead} Prices at all {len(rows)} stores that sell it.")
    return Page(
        path=path, title=title, description=desc, h1=f"{it.name} price in {c.name}", body=body,
        crumbs=[("Home", ""), (c.name, city_path(c)), (it.name, item_path(c, it))],
        last_checked=c.run_date, og_image=share_image(c), current_city=c.id, lastmod=c.run_date,
    )


# ---------- site-wide pages ----------


def methodology_page(site: Site, cities: list[CityData], basket: list[dict[str, Any]]) -> Page:
    path = "methodology/index.html"
    latest = max(c.run_date for c in cities)
    total_stores = sum(len(c.stores) for c in cities)
    city_rows = [[link(site, path, city_path(c), c.name), str(len(c.stores)), str(len(c.ranked)),
                  e(", ".join(c.meta.get("failed_stores") or []) or "none"),
                  f'<time datetime="{c.run_date.isoformat()}">{long_date(c.run_date)}</time>']
                 for c in cities]
    alternates = [b for b in basket if b.get("alternates")]
    alt_text = ""
    if alternates:
        alt_text = (f"<p>A store that doesn't sell the {e(join_and([b['label'] for b in alternates]))} "
                    "is priced with a same-price stand-in from the same size of fountain drink. On "
                    "November 28, 2026, every large fountain drink matched Large Baja Blast at every "
                    "store that sold both. The store's page names the stand-in. Food items have no "
                    "stand-ins: a store missing one gets no basket total and isn't ranked.</p>")
    first = cities[0]
    op_cities = [c.name for c in cities if c.meta.get("has_operators")]
    ownership = section(f"Who runs each store ({e(join_and(op_cities))} only)", '''
      <ul class="plain">
        <li>Taco Bell's 2026 Franchise Disclosure Document lists every franchised restaurant and the company that operates it. A store whose address and ZIP code match an entry exactly is shown as a franchise run by that company. Companies that share contact details in the document are grouped under one operator name.</li>
        <li>A close but not exact match (same house number and ZIP code, similar street name) is marked as a loose address match.</li>
        <li>A store that isn't on the franchise list is shown as <em>corporate (unconfirmed)</em>: it may be company-owned, or its address may simply not have matched. Where a New York State Liquor Authority license exists at the address (usually a Cantina), the company on the license is named.</li>
        <li>Only company names are published. The disclosure document also lists people's names and phone numbers; those aren't stored or shown.</li>
        <li>The ownership list is rebuilt by hand from these documents, not weekly, so a store that changed hands recently may be out of date.</li>
      </ul>''') if op_cities else ""
    body = f"""
    <p class="answer">Once a week, a script reads the public online menu of every Taco Bell in {len(cities)} US metro areas ({total_stores} stores this week) and records each item's regular price.</p>
    {section("How prices are collected", '''
      <ul class="plain">
        <li>The store list comes from Taco Bell's public store locator. Each store's online menu is requested once a week, one store at a time, with a 1 to 3 second pause between stores.</li>
        <li>Only the regular menu price is kept. Happier Hour and other time-limited discounts are ignored, so results don't depend on what time the job ran.</li>
        <li>Prices are before tax. Delivery apps and in-store menu boards may charge more or less.</li>
        <li>Before anything is published, automatic checks stop the run if too many stores fail, a price is outside $0 to $60, too many stores' menus change size sharply, or a row repeats.</li>
        <li>Stores are grouped by NYC borough or, in other metros, by county (from the U.S. Census geocoder, using each store's coordinates).</li>
      </ul>''')}
    {section("What's in the basket", f'''
      <p>{e(basket_sentence(first))} The basket total is the sum of those {len(basket)} regular prices. Stores are ranked by it, 1 = cheapest; stores with the same total share a rank.</p>
      <ul class="plain">{"".join(f"<li>{e(b['label'])}</li>" for b in basket)}</ul>
      {alt_text}''')}
    {section("Cities and coverage", table(["City", "Stores with prices", "Ranked", "Stores that failed this week", "Last checked"], city_rows, {1, 2}),
             "Stores that failed returned an error (often HTTP 404, usually a closed or moved store) and have no prices that week.")}
    {ownership}
    {section("Missing and incomplete data", '''
      <ul class="plain">
        <li>A store whose menu couldn't be loaded that week has no prices for that week. It's listed in the table above; nothing is filled in for it.</li>
        <li>A store that doesn't sell one of the basket's food items gets no basket total and no rank. Its page says which item is missing.</li>
        <li>Prices are never estimated, averaged in, or carried over from an earlier week.</li>
        <li>If the weekly job fails, that week has no data. The site shows the latest week that does, and compares it with the most recent earlier week that has prices, which the page names.</li>
      </ul>''')}
    {section("Limits", '''
      <ul class="plain">
        <li>One snapshot a week. A price can change between checks.</li>
        <li>Online menu prices can differ from what a store charges at the counter.</li>
        <li>Some store pages in the store locator have no store number (usually stores that haven't opened). They can't be checked and aren't listed.</li>
        <li>Item pages exist only for the basket items and the most widely sold items whose price differs between stores.</li>
        <li>This site is unofficial and isn't affiliated with Taco Bell. Nothing here is a review or a rating of a store.</li>
      </ul>''')}
    <p><a href="{e(site.href(path, "data/"))}">Download the rankings as CSV</a> · <a href="{REPO_URL}">Source code and full history on GitHub</a></p>
    """
    lo = first.ranked[0]["basket_total"] if first.ranked else None
    desc = (f"How weekly Taco Bell menu prices are collected at {total_stores} stores in {len(cities)} "
            f"cities, what's in the {len(basket)}-item basket"
            + (f" (from {money(lo)} in {first.short})" if lo else "") + " and the data's limits.")
    return Page(path=path, title="How Taco Bell Prices Are Collected: Methodology and Limits",
                description=desc, h1="How the prices are collected", body=body,
                crumbs=[("Home", ""), ("Methodology", "methodology/")],
                last_checked=latest, og_image=share_image(None), lastmod=latest)


def data_page(site: Site, cities: list[CityData]) -> Page:
    path = "data/index.html"
    latest = max(c.run_date for c in cities)
    first_date = min(min(c.meta.get("run_dates") or [c.run_date.isoformat()]) for c in cities)
    total_stores = sum(len(c.stores) for c in cities)

    def dl(target: str, label: str, title: str) -> str:
        return (f'<a href="{e(site.href(path, target))}" download data-goatcounter-click="csv-download" '
                f'data-goatcounter-title="{e(title)}">{e(label)}</a>')

    rows = [[e(c.name), dl(csv_path(c), f"{c.id}-basket-rankings.csv", f"CSV download: {c.id}"),
             str(len(c.stores)), f'<time datetime="{c.run_date.isoformat()}">{long_date(c.run_date)}</time>']
            for c in cities]
    distribution = [{"@type": "DataDownload", "encodingFormat": "text/csv",
                     "name": "All cities", "contentUrl": site.abs(csv_path(None))}]
    distribution += [{"@type": "DataDownload", "encodingFormat": "text/csv", "name": c.name,
                      "contentUrl": site.abs(csv_path(c))} for c in cities]
    dataset = {
        "@context": "https://schema.org",
        "@type": "Dataset",
        "name": "Weekly Taco Bell menu prices and basket rankings by store",
        "description": (f"Regular menu prices from the public online menus of {total_stores} Taco Bell "
                        f"stores in {len(cities)} US metro areas, collected once a week, with a "
                        f"{len(cities[0].basket)}-item basket total and rank (1 = cheapest) for each store. "
                        "Unofficial; not affiliated with Taco Bell."),
        "url": site.abs(path),
        "isAccessibleForFree": True,
        "dateModified": latest.isoformat(),
        "temporalCoverage": f"{first_date}/{latest.isoformat()}",
        "spatialCoverage": [c.name for c in cities],
        "variableMeasured": ["basket_total", "basket_rank", "regular menu price"],
        "distribution": distribution,
    }
    body = f"""
    <p class="answer">Download this week's basket rankings for all {total_stores} stores in {len(cities)} cities as one CSV file: {dl(csv_path(None), "basket-rankings.csv", "CSV download: all cities")}.</p>
    <p>One row per store: city, {e("borough or county")}, address, store number, coordinates, basket total, rank (1 = cheapest in its city), and any basket item it doesn't sell. Stores without a basket total have an empty total and rank.</p>
    {section("By city", table(["City", "File", "Stores", "Last checked"], rows, {2}))}
    {section("Full price data", f'''<p>Every item price at every store, and the full weekly history, is in the project's <a href="{REPO_URL}">GitHub repository</a> (Parquet files under <code>data/silver/</code>). The site's own JSON files are under <code>data/&lt;city&gt;/</code>, for example <a href="{e(site.href(path, "data/" + cities[0].id + "/stores.json"))}">{e(cities[0].id)}/stores.json</a>.</p>''')}
    <p><a href="{e(site.href(path, "methodology/"))}">How the prices are collected</a></p>
    """
    lo = cities[0].ranked[0]["basket_total"] if cities[0].ranked else None
    desc = (f"Download weekly Taco Bell basket rankings for {total_stores} stores in {len(cities)} cities "
            "as CSV" + (f"; {cities[0].name} baskets start at {money(lo)} this week." if lo else "."))
    return Page(path=path, title="Taco Bell Price Data: Weekly Store Rankings as CSV",
                description=desc, h1="Download the price data", body=body,
                crumbs=[("Home", ""), ("Data", "data/")], last_checked=latest,
                og_image=share_image(None), jsonld=[dataset], lastmod=latest)


def not_found_page(site: Site, cities: list[CityData]) -> Page:
    links = "".join(f'<li><a href="{e(site.abs(city_path(c)))}">Cheapest Taco Bell in {e(c.name)}</a></li>'
                    for c in cities)
    body = f"""
    <p class="answer">There's no page at this address. It may have moved, or the store may no longer be on the list.</p>
    <ul class="plain">{links}</ul>
    <p><a href="{e(site.abs(""))}">Back to the map of every store</a></p>
    """
    return Page(path="404.html", title="Page Not Found: Taco Bell Prices",
                description="This page doesn't exist. Find the cheapest Taco Bell in each city instead.",
                h1="Page not found", body=body, crumbs=[], last_checked=None,
                og_image=share_image(None), noindex=True)
