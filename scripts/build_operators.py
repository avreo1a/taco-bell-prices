"""Work out who operates each NYC store, from public sources. Run by hand, not weekly.

  python scripts/build_operators.py --fdd data/reference/taco_bell_fdd_2026.pdf

Sources:
  1. Taco Bell's Franchise Disclosure Document, Exhibit I (franchised units by address and
     entity). Needs xpdf's `pdftotext` (it has `-table`; Git for Windows ships it).
  2. NY State Liquor Authority active licenses (data.ny.gov dataset 9s3h-dpkz): the legal
     entity at each licensed (Cantina) address. Cached in data/reference/; --refresh-sla
     downloads it again.

Reads also:
  data/reference/sla_store_links.csv      licenses linked to a store by hand (a corner store
                                          licensed under its cross street, a number a few
                                          doors off). Overrides address matching for those.

Writes:
  data/reference/fdd_franchisees_ny.csv   NY rows of Exhibit I: company names + unit addresses
  data/reference/sla_taco_bell_nyc.csv    the SLA rows used
  data/stores/store_operators.csv         one row per NYC store
  data/reference/operator_review.csv      everything that isn't an exact match, to check by hand

The PDF itself is git-ignored: it lists owners' personal names and phone numbers. Only company
names and store addresses are written out.
"""

import argparse
import csv
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from reference.operators import (  # noqa: E402
    FDD_COLUMNS,
    WITHHELD,
    Match,
    group_entities,
    match_store,
    normalize_address,
    parse_exhibit_i,
)

REF = ROOT / "data" / "reference"
SLA_URL = "https://data.ny.gov/resource/9s3h-dpkz.json"
SLA_COLUMNS = ("legalname", "dba", "actualaddressofpremises", "city", "zipcode",
               "premisescounty", "description")
NYC_COUNTIES = ("NEW YORK", "KINGS", "QUEENS", "BRONX", "RICHMOND")
USER_AGENT = ("taco-bell-prices/0.1 (operator lookup; "
              "+https://github.com/avreo1a/taco-bell-prices)")

OPERATOR_COLUMNS = ("store_code", "operator_entity", "operator_group", "ownership_type",
                    "source", "match_method", "match_confidence", "group_note", "sla_entity")
REVIEW_COLUMNS = ("store_code", "store_street", "store_zip", "candidate_entity",
                  "candidate_street", "candidate_zip", "source", "match_method",
                  "match_confidence", "reason")
CORPORATE = "corporate (unconfirmed)"
UNNAMED_GROUP = "Not in FDD (unnamed)"   # corporate (unconfirmed) and no source names an entity


def pdf_text(pdf: Path) -> str:
    exe = shutil.which("pdftotext")
    if not exe:
        sys.exit("pdftotext not found (install xpdf tools, or use Git Bash, which ships it)")
    with tempfile.TemporaryDirectory() as tmp:  # the full text has personal data: temp only
        out = Path(tmp) / "fdd.txt"
        r = subprocess.run([exe, "-q", "-table", str(pdf), str(out)], capture_output=True)
        if r.returncode != 0 or not out.exists():
            sys.exit("pdftotext -table failed; this needs xpdf's pdftotext, not poppler's")
        text = out.read_text(encoding="utf-8", errors="replace")
    start = text.find("INFORMATION REGARDING TACO BELL")
    if start < 0:
        sys.exit("couldn't find Exhibit I ('INFORMATION REGARDING TACO BELL') in the PDF")
    return text[start:]


def fetch_sla(path: Path) -> None:
    # premisescounty is title case in the dataset ("Kings"), so compare upper-cased.
    where ="upper(dba) like '%TACO BELL%' AND upper(premisescounty) in(" + ",".join(
        f"'{c}'" for c in NYC_COUNTIES) + ")"
    q = urllib.parse.urlencode({"$where": where, "$select": ",".join(SLA_COLUMNS),
                                "$limit": "1000"})
    req = urllib.request.Request(f"{SLA_URL}?{q}", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        rows = json.loads(r.read().decode("utf-8"))
    write_csv(path, SLA_COLUMNS, rows)
    print(f"downloaded {len(rows)} SLA licenses to {path.relative_to(ROOT)}", file=sys.stderr)


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, columns, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(columns), extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--fdd", type=Path, required=True, help="the FDD PDF")
    p.add_argument("--stores", type=Path, default=ROOT / "data/stores/nyc_stores.csv")
    p.add_argument("--refresh-sla", action="store_true", help="download the SLA data again")
    args = p.parse_args()

    # 1. FDD: NY rows, grouped. Phone numbers live only inside parse/group, never written.
    fdd = parse_exhibit_i(pdf_text(args.fdd))
    groups = group_entities(fdd)
    fdd_rows = [{"entity_name": r.entity_name, "street": r.street, "city": r.city, "zip": r.zip,
                 "operator_group": groups.get(r.entity_name, (WITHHELD, ""))[0],
                 "group_note": groups.get(r.entity_name, ("", "withheld"))[1]} for r in fdd]
    write_csv(REF / "fdd_franchisees_ny.csv", FDD_COLUMNS, fdd_rows)
    print(f"FDD: {len(fdd_rows)} NY franchised units, "
          f"{len({r['entity_name'] for r in fdd_rows})} entities", file=sys.stderr)

    # 2. SLA licenses (cached).
    sla_path = REF / "sla_taco_bell_nyc.csv"
    if args.refresh_sla or not sla_path.exists():
        fetch_sla(sla_path)
    sla = [{**r, "street": r["actualaddressofpremises"], "zip": r["zipcode"]}
           for r in read_csv(sla_path)]
    stores = [s for s in read_csv(args.stores) if s["store_code"]]

    # Hand-confirmed license -> store links. A link that no longer points at a license or a
    # store stops the run, so a stale link can't silently do nothing.
    links: dict[str, dict] = {}
    links_path = REF / "sla_store_links.csv"
    codes = {s["store_code"] for s in stores}
    for link in read_csv(links_path) if links_path.exists() else []:
        hits = [r for r in sla if r["street"] == link["sla_street"] and r["zip"] == link["sla_zip"]]
        if len(hits) != 1 or link["store_code"] not in codes:
            sys.exit(f"sla_store_links.csv: no single license at {link['sla_street']} "
                     f"{link['sla_zip']}, or no store {link['store_code']}")
        links[link["store_code"]] = hits[0]

    # 3. Match every store with a code.
    out, review, matched_fdd, matched_sla = [], [], set(), set()
    for s in stores:
        m = match_store(s, fdd_rows)
        sm = (Match(links[s["store_code"]], "manual link", "exact", "sla_store_links.csv")
              if s["store_code"] in links
              else match_store(s, [r for r in sla if not any(r is v for v in links.values())]))
        sla_entity = sm.candidate["legalname"] if sm.candidate else ""
        if sm.candidate:
            matched_sla.add(id(sm.candidate))
        if m.candidate:
            matched_fdd.add(id(m.candidate))
            c = m.candidate
            row = {"operator_entity": c["entity_name"], "operator_group": c["operator_group"],
                   "ownership_type": "franchise", "source": "FDD 2026 Exhibit I",
                   "match_method": m.method, "match_confidence": m.confidence,
                   "group_note": c["group_note"]}
        else:
            row = {"operator_entity": sla_entity, "operator_group": sla_entity or UNNAMED_GROUP,
                   "ownership_type": CORPORATE,
                   "source": "NY SLA license" if sla_entity else "not in FDD franchisee list",
                   "match_method": sm.method if sla_entity else "none",
                   "match_confidence": sm.confidence if sla_entity else "none",
                   "group_note": "not in the FDD franchisee list" + (
                       "; entity from the SLA license" if sla_entity else "")}
        out.append({"store_code": s["store_code"], "sla_entity": sla_entity, **row})

        reasons = []
        if not m.candidate:
            reasons.append("not in the FDD franchisee list" + (
                f"; SLA {sm.confidence} match" if sm.candidate else "; no SLA license either"))
        elif m.confidence == "fuzzy":
            reasons.append(f"fuzzy FDD match ({m.method}, {m.note})")
        if m.note and m.confidence == "exact":
            reasons.append(m.note)
        if m.candidate and sla_entity and sla_entity.lower().replace(",", "") != \
                m.candidate["entity_name"].lower().replace(",", ""):
            reasons.append(f"SLA license names a different entity: {sla_entity}")
        if m.candidate and m.candidate["entity_name"] == WITHHELD:
            reasons.append("FDD entity isn't a company name; withheld")
        if reasons:
            c = m.candidate or sm.candidate or {}
            review.append({"store_code": s["store_code"], "store_street": s["street"],
                           "store_zip": s["zip"],
                           "candidate_entity": c.get("entity_name") or c.get("legalname", ""),
                           "candidate_street": c.get("street", ""),
                           "candidate_zip": c.get("zip", ""),
                           "source": "FDD" if m.candidate else ("SLA" if sm.candidate else ""),
                           "match_method": row["match_method"],
                           "match_confidence": row["match_confidence"],
                           "reason": "; ".join(reasons)})

    # FDD rows in NYC that no store matched (closed, not yet open, or address mismatch).
    nyc_zips = {s["zip"][:5] for s in stores}
    for r in fdd_rows:
        if r["zip"] in nyc_zips and id(r) not in matched_fdd:
            review.append({"store_code": "", "store_street": "", "store_zip": "",
                           "candidate_entity": r["entity_name"], "candidate_street": r["street"],
                           "candidate_zip": r["zip"], "source": "FDD", "match_method": "none",
                           "match_confidence": "none",
                           "reason": "FDD unit in an NYC ZIP that matched no store"})

    # SLA licenses that no store matched: often a corner store licensed under its cross
    # street, or a house number a few doors off. Suggest stores on the same street and ZIP.
    for r in sla:
        if id(r) in matched_sla:
            continue
        street = normalize_address(r["street"]).split(" ", 1)[-1]
        near = [s for s in stores if s["zip"][:5] == r["zip"][:5]
                and normalize_address(s["street"]).split(" ", 1)[-1] == street]
        hint = ("; same street and ZIP as store " + ", ".join(
            f"{s['store_code']} ({s['street']})" for s in near)) if near else ""
        review.append({"store_code": "", "store_street": "", "store_zip": "",
                       "candidate_entity": r["legalname"], "candidate_street": r["street"],
                       "candidate_zip": r["zip"], "source": "SLA", "match_method": "none",
                       "match_confidence": "none",
                       "reason": "SLA license that matched no store" + hint})

    write_csv(ROOT / "data/stores/store_operators.csv", OPERATOR_COLUMNS, out)
    write_csv(REF / "operator_review.csv", REVIEW_COLUMNS, review)
    fdd_conf = Counter(r["match_confidence"] if r["ownership_type"] == "franchise" else "none"
                       for r in out)
    sla_only = sum(r["source"] == "NY SLA license" for r in out)
    own = Counter(r["ownership_type"] for r in out)
    print(f"stores: {len(out)}; FDD match exact {fdd_conf['exact']}, fuzzy {fdd_conf['fuzzy']}, "
          f"none {fdd_conf['none']} ({sla_only} of those named by an SLA license); "
          f"{dict(own)}; {len(review)} rows to review", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
