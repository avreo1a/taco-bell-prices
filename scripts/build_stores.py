"""Build a city's store list from the nationwide crawl (stores.csv), kept to chosen counties.

Run by hand when a city is added or its stores need refreshing. Not part of the weekly job.

  python scripts/build_stores.py --state GA \
      --counties Fulton DeKalb Cobb Gwinnett Clayton \
      --include-cities Buford Duluth Doraville \
      --out data/stores/atlanta_stores.csv

--include-cities keeps stores with that mailing city even if they're outside the counties
(one Buford store is just over the line in Hall County).

--bbox SOUTH WEST NORTH EAST skips stores outside a lat/lon box before geocoding, so a big
state (California has ~850 stores) only looks up the ones near the metro:

  python scripts/build_stores.py --state CA --counties "Los Angeles" Orange \
      --bbox 33.3 -119.0 34.9 -117.4 --out data/stores/la_stores.csv

stores.csv has every store's address and coordinates but no county, so the U.S. Census
geocoder turns each store's coordinates into a county (one request per store in the state,
a short pause between them). The county goes in the `borough` column, which the pipeline
uses as the store's area. Rows with no store code or coordinates are dropped: there is no
menu to fetch for them, and no way to place them in a county.
"""

import argparse
import csv
import json
import sys
import time
import urllib.request
from pathlib import Path

CENSUS = ("https://geocoding.geo.census.gov/geocoder/geographies/coordinates"
          "?x={lon}&y={lat}&benchmark=Public_AR_Current&vintage=Current_Current"
          "&layers=Counties&format=json")
USER_AGENT = ("taco-bell-prices/0.1 (store list builder; "
              "+https://github.com/avreo1a/taco-bell-prices)")


def county_of(lat: str, lon: str, tries: int = 4) -> str:
    for attempt in range(tries):
        try:
            req = urllib.request.Request(CENSUS.format(lat=lat, lon=lon),
                                         headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode("utf-8"))
            counties = data["result"]["geographies"].get("Counties") or []
            return counties[0]["BASENAME"] if counties else ""
        except Exception as e:
            if attempt == tries - 1:
                raise
            print(f"  retry ({lat}, {lon}): {e}", file=sys.stderr)
            time.sleep(2 * 2**attempt)
    raise AssertionError("unreachable")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--crawl", type=Path, default=Path("stores.csv"),
                   help="nationwide store crawl (default: stores.csv)")
    p.add_argument("--state", required=True, help="two-letter state, e.g. GA")
    p.add_argument("--counties", nargs="+", required=True, help="county names to keep")
    p.add_argument("--include-cities", nargs="*", default=[],
                   help="also keep stores with these mailing cities, whatever their county")
    p.add_argument("--bbox", nargs=4, type=float, metavar=("SOUTH", "WEST", "NORTH", "EAST"),
                   help="only geocode stores inside this lat/lon box (speeds up big states)")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    keep = {c.lower() for c in args.counties}
    also = {c.lower() for c in args.include_cities}

    with args.crawl.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        columns = [*reader.fieldnames, "borough"]
        rows = [r for r in reader if r["state"].upper() == args.state.upper()]
    usable = [r for r in rows if r["store_code"] and r["latitude"] and r["longitude"]]
    print(f"{len(rows)} {args.state.upper()} stores in {args.crawl}, "
          f"{len(rows) - len(usable)} without a store code or coordinates", file=sys.stderr)
    if args.bbox:
        south, west, north, east = args.bbox
        usable = [r for r in usable if south <= float(r["latitude"]) <= north
                  and west <= float(r["longitude"]) <= east]
        print(f"{len(usable)} inside the bounding box", file=sys.stderr)

    kept = []
    for i, r in enumerate(usable, 1):
        r["borough"] = county_of(r["latitude"], r["longitude"])
        if r["borough"].lower() in keep or r["city"].lower() in also:
            kept.append(r)
        if i % 25 == 0:
            print(f"  {i}/{len(usable)} looked up, {len(kept)} kept", file=sys.stderr)
        time.sleep(0.2)

    kept.sort(key=lambda r: (r["borough"], r["city"], r["street"]))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        w.writerows(kept)
    by: dict[str, int] = {}
    for r in kept:
        by[r["borough"]] = by.get(r["borough"], 0) + 1
    print(f"wrote {len(kept)} stores to {args.out}: {by}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
