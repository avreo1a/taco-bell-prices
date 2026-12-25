# Taco Bell Prices: NYC, Atlanta, Seattle, Chicago, Boston, LA, and Austin

Taco Bell prices aren't the same everywhere. A Crunchwrap Supreme in one part of the Bronx can
cost more than the same Crunchwrap a few blocks away. This project collects the full menu price list from
**every Taco Bell in seven US metros once a week**, keeps the history, and
publishes a free static site that shows which stores are cheapest.

| City | Stores | Grouped by |
|---|---|---|
| New York City | 83 | Borough: Bronx, Brooklyn, Manhattan, Queens, Staten Island |
| Metro Atlanta | 74 | County: Fulton, DeKalb, Cobb, Gwinnett, Clayton (the five core counties), plus one Buford store in Hall |
| Seattle | 59 | County: King, Snohomish, Pierce |
| Chicago | 169 | County: Cook plus the five collar counties (DuPage, Kane, Lake, McHenry, Will) |
| Boston | 26 | County: Suffolk, Middlesex, Norfolk, Essex |
| Los Angeles | 236 | County: Los Angeles, Orange |
| Austin | 48 | County: Travis, Williamson, Hays |

Each city is tracked separately, and stores are only ranked against stores in the same city. The
site has a city switch (NYC / ATL / SEA / CHI / BOS / LA / ATX); `?city=atlanta` links straight to Atlanta,
and the other ids are `seattle`, `chicago`, `boston`, `la`, and `austin`.

**Live site:** https://avreo1a.github.io/taco-bell-prices/

- A weekly GitHub Actions job downloads each store's menu, checks the data, and commits the results.
- Prices go through a **bronze → silver → gold** pipeline (raw JSON → clean history → summary tables).
- The website is plain HTML/JS on GitHub Pages: a map, a sortable table, and an item picker.
- Everything runs for free: public repo, standard Actions runner, GitHub Pages.

## Architecture

```mermaid
flowchart LR
    subgraph Actions["GitHub Actions (weekly cron)"]
        S[stores CSVs<br/>one per city] --> I[ingest<br/>1 store at a time<br/>1–3s delay, retries]
        I --> B[(bronze<br/>raw JSON.gz)]
        B --> P[transform/parse<br/>JSON → rows]
        P --> Q{quality checks}
        Q -- fail --> X[run fails loudly<br/>nothing written]
        Q -- pass --> SV[(silver<br/>Parquet per week)]
        SV --> G[transform/gold<br/>DuckDB SQL]
        G --> E[export<br/>docs/data/city/*.json]
    end
    API[tacobell.com<br/>menu API] --> I
    B -. uploaded .-> R[GitHub Release<br/>raw-YYYY-MM-DD]
    SV -. committed .-> Git[(git history)]
    E -. committed .-> Pages[GitHub Pages site<br/>Leaflet map + table]
```

| Layer | What it holds | Where it lives |
|---|---|---|
| **Bronze** | Each store's menu response exactly as the server sent it, gzipped | `data/raw/YYYY-MM-DD/{store_code}.json.gz` locally; online as one `raw-YYYY-MM-DD.tar.gz` on the **GitHub Release** `raw-YYYY-MM-DD` |
| **Silver** | One row per (run_date, store, item) with the regular price | `data/silver/{city}/run_date=YYYY-MM-DD/prices.parquet`, committed to git, never overwritten |
| **Gold** | Summary tables, rebuilt every run from all of silver | `data/warehouse_{city}.duckdb` locally, and exported to `docs/data/{city}/*.json` |

**Gold tables**

| Table | Question it answers |
|---|---|
| `item_prices` | What does each item cost at each store, and where does that store rank (1 = cheapest)? |
| `basket_totals` | What does the basket cost at each store? |
| `price_changes` | Which prices changed since last week? |
| `borough_spread` | Cheapest, priciest, and spread per borough (county in Atlanta), for every item and the basket |
| `operator_summary` | NYC only: store count, average / cheapest / priciest basket, and average item price spread per operator entity, operator group, and ownership type (franchise vs. corporate, unconfirmed) |

The **basket** is set in `config.yaml`: Crunchwrap Supreme, Chalupa Supreme, Cheesy Gordita
Crunch, Large Baja Blast, and Classic Luxe Box. A store missing any basket item gets no total,
so it isn't ranked as falsely cheap.

A basket item can list **alternates**: same-price stand-ins used only where a store doesn't sell
the item. Only the drink has them. Large fountain drinks are one price per store: on 2026-11-28
Large Pepsi, Mtn Dew, Baja Blast Zero Sugar, Sweet Tea and the rest matched Large Baja Blast at
every store that sold both. About 1 in 9 stores don't sell regular Baja Blast, and one Atlanta
store pours Coca-Cola, not Pepsi. Before this, those stores all dropped out of the ranking.
The food items have no alternates. Their look-alikes (Doritos Cheesy Gordita Crunch, other Luxe
Boxes) usually cost more, so a store that doesn't sell one still gets no total. Each store's
`basket_item_ids` in `stores.json` records what filled each slot, and its receipt on the site
names the stand-in.

## Data quality checks

These run **before** anything is written to silver, separately for each city. If one city fails,
the other city's data is still written, but the run is marked failed. If any check fails, the run fails and the
GitHub Actions page shows which one failed and why.

| Check | Rule |
|---|---|
| Store coverage | Every store returned a menu, or it's logged by name. Fails if more than 10% of a city's stores failed (more than 8 of 83 in NYC). |
| Price range | Every price is above $0 and at most $60 (LA party packs reach $44.99). Known-free items (sauce packets, breakfast salsa, some sauces, and straws, napkins and forks in LA) are allowed at $0; pass-redemption rewards are dropped by the parser. Any other $0 item fails the run. |
| Item counts | Fails if more than 10% of a city's stores changed item count by more than 35% since the last saved run. A few stores doing so is normal (one ran out of all fountain drinks), so those are listed but don't fail the run. |
| No duplicates | No repeated (run_date, store_code, item_id). |
| Operator stores | NYC only: every store_code in `data/stores/store_operators.csv` is in `nyc_stores.csv`. Also checked on `--gold-only` runs. |

## Project layout

```
config.yaml              every setting: URLs, delays, quality limits, basket
src/
  config.py              loads config.yaml into typed settings
  pipeline.py            runs everything in order; the entry point
  ingest/client.py       HTTP: clear User-Agent, retries with backoff, polite pauses
  ingest/scrape.py       loops over stores one at a time, saves bronze
  transform/parse.py     raw menu JSON → silver rows
  transform/silver.py    writes/reads weekly Parquet; opens DuckDB over it
  transform/gold.py      the five gold tables, in DuckDB SQL
  quality/checks.py      the data quality checks
  reference/operators.py FDD parsing, address normalization, entity grouping, store matching
  export/to_json.py      gold → docs/data/{city}/*.json, plus docs/data/cities.json
  build_site.py          builds the public website into _site/ and checks it
  sitegen/               the page generator: data, page types, share images, site checks
scripts/build_stores.py  picks a city's stores out of stores.csv and adds counties (run by hand)
scripts/build_operators.py  works out who runs each NYC store, from the FDD + NY SLA (run by hand)
tests/                   pytest; saved real response in tests/fixtures/, no network
docs/                    the interactive map (index.html, app.js, style.css, pages.js, data/)
assets/fonts/            open-licence fonts for the share images (SIL OFL)
.github/workflows/       scrape.yml (weekly), pages.yml (build + deploy), ci.yml (every push)
```

## Run it locally

You need Python 3.15.

```bash
# 1. Set up (once)
python -m venv .venv
.venv\Scripts\activate          # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements-dev.txt

# 2. Run the tests
pytest
ruff check src tests

# 3. Quick check against 3 real stores per city (writes only raw files)
python src/pipeline.py --limit 3

# 4. Full run (~30 minutes: ~700 stores, 1–3 seconds apart)
python src/pipeline.py

# 5. Build the site (all pages, sitemap, share images) and look at it
python src/build_site.py                # writes _site/ and checks it; exits 1 on any problem
python -m http.server -d _site 8000     # then open http://localhost:8000
```

Other options:

```bash
python src/pipeline.py --city atlanta                # just one city (repeatable)
python src/pipeline.py --skip-scrape                 # rebuild from raw files already on disk
python src/pipeline.py --gold-only                   # rebuild site data from saved history (after a basket/SQL change)
python src/pipeline.py --date 2026-11-28 --replace   # redo a week that already ran
```

To explore the data yourself after a run:

```bash
python -c "import duckdb; con = duckdb.connect('data/warehouse_nyc.duckdb'); print(con.sql('SELECT * FROM basket_totals LIMIT 10'))"
```

## The website

`src/build_site.py` turns the exported JSON into a static site in `_site/` (not committed):

| Page | URL | Built when |
|---|---|---|
| Home (the interactive map) | `/` | always; `?city=atlanta` still works and its canonical is `/` |
| City | `/nyc/` | the city has at least 3 stores with a basket total |
| Borough / county | `/nyc/queens/` | the area has at least 3 stores with a basket total (`site.min_area_stores`) |
| Store | `/nyc/store/019851/` | the store has menu prices; a store with no basket total says so and isn't ranked |
| Item | `/nyc/item/crunchwrap-supreme/` | the basket items, then items sold at 90%+ of the city's stores whose price varies, up to 25 per city (sauces never) |
| Methodology, data + CSV | `/methodology/`, `/data/` | always |

Every page gets a unique title and description with a real price, one H1, a canonical URL, Open
Graph and Twitter tags, breadcrumbs (and BreadcrumbList JSON-LD), and the date prices were last
checked. The build also writes `sitemap.xml` (lastmod = each city's run date), `404.html`, one share
image per city in `share/`, and `data/*basket-rankings.csv`. There's no `robots.txt` because the
site isn't at a domain root; add one if you move it to its own domain.

**Changing the domain:** set `site.base_url` in `config.yaml`. Canonical URLs, the sitemap, share
image URLs and JSON-LD all come from it; page-to-page links are relative.

**Checks:** after building, the script checks for duplicate titles or descriptions, missing
descriptions, broken internal links, sitemap URLs without a page, and URLs outside `base_url`. If
any check fails it exits 1, nothing deploys, and GitHub Pages keeps the last good site.

**Analytics:** GoatCounter page views plus these events: `store-search`, `map-click`,
`item-filter`, `csv-download`, `share-button`.

## Setting it up on GitHub

1. Push this repo to GitHub as a **public** repo named `taco-bell-prices`.
2. **Settings → Pages**: Source = *GitHub Actions*. `pages.yml` builds and deploys the site on every
   push to `main`, when you run it by hand, and at the end of each weekly scrape.
3. **Settings → Actions → General → Workflow permissions**: choose *Read and write permissions*
   (the weekly job commits data and creates releases).
4. **Actions → Weekly scrape → Run workflow** to do the first run now instead of waiting for Monday.

If the site doesn't update after a weekly run, open the weekly run in **Actions** and check its
`deploy-site` job: a failed test or site check there stops the deploy on purpose.

**When a run needs attention:** if a weekly run fails, is cancelled or times out, or saves no new
data, it opens an issue titled "Weekly scrape needs attention" (label `scrape-failure`) with the
failed checks and the end of the pipeline log. Later problems are added to that issue as
comments while it's open, and the next run that passes and saves new data closes it. If 20 stores
in a row fail (`scrape.max_consecutive_failures`), the run stops sending requests for every city
and reports it, instead of running into the 2-hour limit. The data is committed before the raw
upload, and the push rebases onto anything pushed in the meantime (up to 3 retries).

Note: GitHub pauses scheduled workflows in repos with no activity for 60 days. The weekly data
commit counts as activity, so this only matters if runs keep failing for two months.

## Design choices

**Why DuckDB and Polars, not Spark?** Each run is about 15,000 rows (83 stores × ~176 items),
and a year of history is under a million. That fits in memory on a laptop many times over.
Spark would add a JVM, a cluster abstraction, and slow startup for no benefit. DuckDB runs
SQL directly on Parquet files with no server. Polars handles the row-level work (parsing,
checks) with a strict schema. The gold layer is plain SQL that would port to Spark SQL or a
warehouse unchanged if the data ever got big.

**Why GitHub Actions, not AWS Lambda?** The job runs once a week for a few minutes. Actions is
free for public repos, keeps the schedule, logs, and code in one place, and can commit results
straight back to the repo that hosts the site. Lambda would need an AWS account, IAM roles,
somewhere to store data (S3), and a separate way to publish the site. That's more moving parts
and possible cost for a job that runs 52 times a year. Lambda also caps a run at 15 minutes;
Actions allows up to 6 hours.

**Why Parquet files in git instead of a `.duckdb` database file?** A database file is one binary
blob. Git would store a full new copy every week, and one corrupted write could lose all
history. One small Parquet file per week (~100 KB) is append-only by design: a run only adds a
new folder, and replacing a week needs an explicit `--replace`. DuckDB reads all the files as
one table.

**Why raw responses on Releases instead of git?** Each response is ~730 KB (45 KB gzipped), so
83 stores is ~4 MB a week. That would bloat the repo forever. A weekly Release keeps every
raw file downloadable (one `.tar.gz` per week: `tar -xzf raw-YYYY-MM-DD.tar.gz -C data/raw`), so silver can always be rebuilt from bronze, without making every clone
bigger.

**Other choices**

- **Prices are exact decimals** (`DECIMAL(8,2)`), not floats, so $3.72 never becomes 3.7199999.
- **Items are matched by ID, not name.** Names carry ®/™ symbols and get renamed; IDs don't.
- **Each drink size is its own item.** The menu nests sizes under one drink, and the parser
  splits them so "Large Baja Blast" is comparable across stores.
- **Only regular prices are used.** Happier Hour discounts are ignored so results don't depend on
  what time the job ran.
- **Polite scraping**: one request at a time, a random 1–3 second pause between stores, retries
  with growing waits (2s, 4s, 8s) on errors, and a User-Agent that names this project.
  tacobell.com has no robots.txt rules for this endpoint.
- **4 of the 87 NYC store pages have no store code** (usually stores that haven't opened yet), so
  they're skipped with a warning rather than counted as failures.
- **Atlanta means the five core counties**, not the city limits. Only 9 Taco Bells have an
  Atlanta mailing address, which is too few to compare. Fulton, DeKalb, Cobb, Gwinnett, and
  Clayton are the usual "metro core" and play the role boroughs do in NYC. Buford, Duluth, and
  Doraville stores are always kept; one Buford store (2422 Hancock Dr) is just over the line in
  Hall County, so Hall shows up as a sixth county with one store. Each store's county
  comes from the U.S. Census geocoder, using the store's coordinates. It is stored in the
  `borough` column so every city shares one schema.
- **The other metros follow the same idea**: a few core counties, so stores can be grouped and
  there are enough of them to compare. Seattle is King, Snohomish, and Pierce. Chicago is Cook
  plus the five collar counties. Boston is Suffolk, Middlesex, Norfolk, and Essex (only 26 stores;
  Massachusetts has few Taco Bells). LA is Los Angeles plus Orange County. Austin is Travis, Williamson,
  and Hays.

## Adding a city

1. Build its store list from the nationwide crawl in `stores.csv`:
   `python scripts/build_stores.py --state GA --counties Fulton DeKalb Cobb Gwinnett Clayton
   --include-cities Buford Duluth Doraville --out data/stores/atlanta_stores.csv`. It adds each
   store's county from the Census geocoder and keeps the ones you asked for. For a big state,
   add `--bbox SOUTH WEST NORTH EAST` so only stores near the metro are geocoded.
2. Add it under `cities:` in `config.yaml`, with an id, a name, a short label, and what its area
   column means (`Borough`, `County`, ...).
3. Optionally add a map center, area abbreviations, and neighborhood names to `CITIES` in
   `docs/app.js`. Without them the site still works, with generic defaults.

## Data sources

| Source | What it gives | Used for |
|---|---|---|
| tacobell.com menu API | Each store's full menu and regular prices | All prices (weekly) |
| [locations.tacobell.com](https://locations.tacobell.com/) crawl (`stores.csv`) | Store codes, addresses, coordinates | Store lists for every city |
| [U.S. Census geocoder](https://geocoding.geo.census.gov/) | County for each store's coordinates | Grouping stores outside NYC |
| **Taco Bell Franchise Disclosure Document, 2026** (Taco Bell Franchisor, LLC; issued March 26, 2026). Exhibit I lists franchised units open on December 31, 2025, by address and entity | Which franchise entity runs each NYC store | `operator_group`, `ownership_type` |
| **NY State Liquor Authority, "Current Liquor Authority Active Licenses"** ([data.ny.gov dataset 9s3h-dpkz](https://data.ny.gov/d/9s3h-dpkz)) | The legal entity on each licensed (Cantina) premises | A second source for Cantina stores, and the entity name for stores not on the franchise list |

### Store operators (NYC)

`scripts/build_operators.py --fdd <the FDD PDF>` builds `data/stores/store_operators.csv`
(store_code, operator_entity, operator_group, ownership_type, source, match_method,
match_confidence, group_note, sla_entity). It's run by hand when a new FDD comes out (once a
year), not weekly. How it works:

- **Extraction.** Exhibit I is read with xpdf's `pdftotext -table` (Git for Windows ships it).
  Its `-layout` mode shifts the entity column onto the wrong rows on some pages, so it isn't used.
  NY rows go to `data/reference/fdd_franchisees_ny.csv` (entity_name, street, city, zip,
  operator_group, group_note).
- **Matching.** Addresses are normalized (lowercase, no punctuation, St → Street, E → East,
  First → 1st, "149 St" → "149th Street", unit numbers dropped), then matched to
  `nyc_stores.csv`. *Exact* = same normalized address and ZIP. *Fuzzy* = same house number and
  ZIP with a similar street name, or same house number and nearly the same street in another ZIP.
  Everything that isn't exact goes to `data/reference/operator_review.csv` to check by hand,
  along with stores where the SLA license names a different entity than the FDD, and
  licenses that matched no store. A license confirmed by hand to belong to a store (a corner
  store licensed under its cross street, say) goes in `data/reference/sla_store_links.csv`;
  a link that stops pointing at a real license or store fails the script.
- **Ownership.** A store on the FDD franchise list is `franchise`. Any other store is
  `corporate (unconfirmed)`: the FDD doesn't list company-owned units by address, so a store
  missing from the franchise list is probably, but not certainly, company-owned. If an SLA
  license names its entity, that's the operator (for example TB CANTINA LLC); otherwise the
  operator group is "Not in FDD (unnamed)".
- **Groups.** Entities are one `operator_group` if they share a business phone number in the
  FDD or a distinctive name root (GFE…, MHF…, United…). `group_note` says which rule applied.
  A group made only by a shared phone is named after one of its entities.

On 2026-11-29, 68 of 83 NYC stores matched the FDD exactly, 1 matched fuzzily (2259 Richmond
Ave: the FDD has ZIP 10309, the store list 10314), and 14 weren't on the franchise list. Of
those 14, 5 Manhattan Cantinas are licensed to TB CANTINA LLC.

**Privacy.** Only company names are stored. The FDD also lists franchisees' phone numbers and,
for closed units, owners' names and home phone numbers. Phone numbers are used in memory to
group entities and never written, the closed-units section isn't read at all, and an entity
that doesn't look like a company (no LLC / Inc / Corp ...) is written as "(withheld: not a
company name)". The FDD PDF itself is git-ignored (`data/reference/*.pdf`).

## Findings

_To be filled in after a few weeks of data._

- Cheapest basket in each city:
- Priciest basket in each city:
- Biggest price gap for a single item:
- Borough / county with the widest spread:
- How often prices change week to week:

---

Not affiliated with Taco Bell. Prices are from tacobell.com's public menu data and may differ
in-store.
