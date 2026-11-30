"""Who operates each store: parse the FDD franchisee list, group entities, match to stores.

Used by scripts/build_operators.py (run by hand) and by the tests. Nothing here touches the
network or the PDF; the script does that and passes text and rows in.

Privacy: only company names leave this module. The FDD's phone column is read just long
enough to group entities that share a business line, then dropped, and an entity that doesn't
look like a company (no LLC / Inc / Corp ...) is withheld rather than written out.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

import polars as pl

# Columns written to data/reference/fdd_franchisees_ny.csv. Nothing personal: no phone,
# no person's name, no home address.
FDD_COLUMNS = ("entity_name", "street", "city", "zip", "operator_group", "group_note")
WITHHELD = "(withheld: not a company name)"

# ---------- address normalization ----------

_SUFFIX = {
    "st": "street", "str": "street", "ave": "avenue", "av": "avenue", "avenue": "avenue",
    "rd": "road", "blvd": "boulevard", "pkwy": "parkway", "pky": "parkway", "hwy": "highway",
    "dr": "drive", "pl": "place", "ln": "lane", "ct": "court", "sq": "square", "tpke": "turnpike",
    "tpk": "turnpike", "plz": "plaza", "ter": "terrace", "expy": "expressway", "cir": "circle",
}
_DIRECTION = {"e": "east", "w": "west", "n": "north", "s": "south"}
_ORDINAL_WORDS = {
    "first": "1st", "second": "2nd", "third": "3rd", "fourth": "4th", "fifth": "5th",
    "sixth": "6th", "seventh": "7th", "eighth": "8th", "ninth": "9th", "tenth": "10th",
    "eleventh": "11th", "twelfth": "12th",
}
# Suite/unit tails ("Unit E", "STE 101", "#3") say nothing about which store it is.
_UNIT = re.compile(r"\b(?:unit|ste|suite|apt|fl|floor|rm|room|space|spc|#)\s*[\w-]*\s*$")


def _ordinal(n: str) -> str:
    v = int(n)
    if 10 <= v % 100 <= 20:
        return f"{v}th"
    return f"{v}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(v % 10, 'th') }"


def normalize_address(street: str) -> str:
    """'249 East 149th St.' and '249 E 149th Street' -> '249 east 149th street'."""
    s = (street or "").lower().strip()
    s = s.split(",")[0]                                   # "40-09 21st Street, Unit E"
    s = _UNIT.sub("", s)
    # "79 th street" -> "79th street", but "149 st" is "149 street", not "149st".
    s = re.sub(r"\b(\d+)\s+(st|nd|rd|th)\b",
               lambda m: _ordinal(m[1]) if _ordinal(m[1]).endswith(m[2]) else m[0], s)
    s = re.sub(r"[^\w\s-]", " ", s)                       # drop . # ' etc; keep 22-24
    tokens = s.split()
    out = []
    for i, t in enumerate(tokens):
        if t in _ORDINAL_WORDS:
            t = _ORDINAL_WORDS[t]
        elif i > 0 and t in _DIRECTION and i < len(tokens) - 1:
            t = _DIRECTION[t]                             # not the last word: "Avenue E" stays
        elif i > 0 and t in _SUFFIX:
            t = _SUFFIX[t]
        elif i > 0 and re.fullmatch(r"\d+", t) and i < len(tokens) - 1 \
                and tokens[i + 1] in {"street", "st", "avenue", "ave", "av", "road", "rd",
                                      "drive", "dr", "place", "pl"}:
            t = _ordinal(t)                               # "450 East 149 St" -> "149th"
        out.append(t)
    return " ".join(out)


def house_number(street: str) -> str:
    """'22-24 31st Street' -> '2224'; '58A Fulton St' -> '58a'; '' when there is none."""
    m = re.match(r"\s*(\d[\d-]*[a-z]?)\b", (street or "").lower())
    return m.group(1).replace("-", "") if m else ""


def _street_name(normalized: str) -> str:
    return normalized.split(" ", 1)[1] if " " in normalized else normalized


# ---------- FDD Exhibit I parsing ----------

_COMPANY = re.compile(
    r"\b(llc|l\.l\.c|inc|incorporated|corp|corporation|co|company|ltd|limited|lp|llp|pllc|"
    r"enterprises?|group|holdings?|partners(hip)?|foods?|restaurants?|management|mgmt|ventures?)"
    r"\b\.?", re.I)
_PHONE = re.compile(r"\(?\d{3}\)?[\s.-]?\d{3}-\d{4}")


def is_company_name(name: str) -> bool:
    return bool(_COMPANY.search(name or ""))


@dataclass
class FddRow:
    entity_name: str
    street: str
    city: str
    zip: str
    _phone_key: str = field(default="", repr=False)   # in memory only, for grouping


def parse_exhibit_i(text: str, state: str = "NY-New York") -> list[FddRow]:
    """Rows for one state from `pdftotext -table` output of Exhibit I.

    Stops at the 'CLOSED OR TRANSFERRED' section: that part lists people by name with
    "last known home telephone", which we never want.
    """
    text = re.split(r"CLOSED OR TRANSFERRED", text, maxsplit=1)[0]
    rows = []
    for line in text.splitlines():
        if state not in line:
            continue
        before, _, after = line.partition(state)
        m = re.match(r"\s*(\d{5})\s+(.*)$", after)
        if not m:
            continue
        zip_code, rest = m.groups()
        phone = _PHONE.search(rest)
        entity = (rest[:phone.start()] if phone else rest).strip()
        parts = [p for p in re.split(r"\s{2,}", before.strip()) if p]
        if not parts:
            continue
        street, city = parts[0], (parts[-1] if len(parts) > 1 else "")
        if not is_company_name(entity):
            entity = WITHHELD
        rows.append(FddRow(entity, street, city, zip_code,
                           re.sub(r"\D", "", phone.group()) if phone else ""))
    return rows


# ---------- grouping ----------

# First words that don't identify an operator on their own.
_GENERIC_ROOTS = {"taco", "tacos", "tb", "the", "new", "ny", "nyc", "broadway", "bronx",
                  "jamaica", "hillside", "fresh", "lic", "east", "west", "north", "south"}


def _root(entity: str) -> str:
    first = re.sub(r"[^a-z]", "", (entity.split() or [""])[0].lower())
    return "" if len(first) < 2 or first in _GENERIC_ROOTS else first


def group_entities(rows: list[FddRow]) -> dict[str, tuple[str, str]]:
    """entity_name -> (operator_group, group_note).

    Two entities are one group if they share a business phone number in the FDD, or share
    a distinctive first word (GFE..., MHF..., United...). Groups chain: A~B and B~C means one
    group. The note says which rule joined them; it never includes the number itself.
    """
    entities = sorted({r.entity_name for r in rows if r.entity_name != WITHHELD})
    parent = {e: e for e in entities}

    def find(e):
        while parent[e] != e:
            parent[e] = parent[parent[e]]
            e = parent[e]
        return e

    def union(a, b):
        parent[find(a)] = find(b)

    by_phone, by_root = defaultdict(set), defaultdict(set)
    for r in rows:
        if r.entity_name == WITHHELD:
            continue
        if r._phone_key:
            by_phone[r._phone_key].add(r.entity_name)
        if root := _root(r.entity_name):
            by_root[root].add(r.entity_name)
    phone_linked, root_linked = set(), defaultdict(set)
    for members in by_phone.values():
        if len(members) > 1:
            phone_linked |= members
            first, *others = sorted(members)
            for o in others:
                union(first, o)
    for root, members in by_root.items():
        if len(members) > 1:
            for e in members:
                root_linked[e].add(root)
            first, *others = sorted(members)
            for o in others:
                union(first, o)

    units = Counter(r.entity_name for r in rows)
    groups = defaultdict(list)
    for e in entities:
        groups[find(e)].append(e)

    out = {}
    for members in groups.values():
        if len(members) == 1:
            e = members[0]
            out[e] = (e, "single entity")
            continue
        roots = Counter(root for e in members for root in root_linked[e])
        if roots:
            label = roots.most_common(1)[0][0].upper() + " group"
        else:
            # Most units; ties go to the shortest (usually plainest) name.
            biggest = min(members, key=lambda e: (-units[e], len(e), e))
            label = f"{biggest} group"
        reasons = []
        if any(e in phone_linked for e in members):
            reasons.append("share a business phone number in the FDD")
        if roots:
            reasons.append("same name root " + ", ".join(f"'{r.upper()}'" for r in sorted(roots)))
        note = f"{len(members)} NY entities; " + " and ".join(reasons)
        for e in members:
            out[e] = (label, note)
    return out


# ---------- matching ----------

@dataclass
class Match:
    candidate: dict | None
    method: str        # "address+zip", "number+zip", "number+street", "none"
    confidence: str    # "exact", "fuzzy", "none"
    note: str = ""


def match_store(store: dict, candidates: list[dict]) -> Match:
    """Best candidate (dict with street, zip) for one store (dict with street, zip).

    exact: normalized address and ZIP both equal.
    fuzzy: same house number and ZIP with a similar street name, or same house number and
           nearly the same street name in a different ZIP. Always goes to review.
    """
    s_norm, s_zip = normalize_address(store["street"]), str(store["zip"])[:5]
    s_num, s_name = house_number(store["street"]), _street_name(s_norm)

    exact = [c for c in candidates
             if normalize_address(c["street"]) == s_norm and str(c["zip"])[:5] == s_zip]
    if exact:
        note = f"{len(exact)} rows with this address" if len(exact) > 1 else ""
        return Match(exact[0], "address+zip", "exact", note)

    scored = []
    for c in candidates:
        c_norm = normalize_address(c["street"])
        if not s_num or house_number(c["street"]) != s_num:
            continue
        sim = SequenceMatcher(None, s_name, _street_name(c_norm)).ratio()
        if str(c["zip"])[:5] == s_zip and sim >= 0.5:
            scored.append((sim + 1, "number+zip", c, sim))
        elif sim >= 0.85:
            scored.append((sim, "number+street", c, sim))
    if scored:
        scored.sort(key=lambda t: -t[0])
        _, method, c, sim = scored[0]
        return Match(c, method, "fuzzy", f"street similarity {sim:.2f}")
    return Match(None, "none", "none")


# ---------- the store -> operator table the pipeline reads ----------

OPERATOR_SCHEMA: dict[str, pl.DataType] = {
    "store_code": pl.String(),
    "operator_entity": pl.String(),
    "operator_group": pl.String(),
    "ownership_type": pl.String(),
    "source": pl.String(),
    "match_confidence": pl.String(),
}


def load_operators(path: Path | None) -> pl.DataFrame:
    """data/stores/store_operators.csv as a table; empty (same columns) when there is none."""
    if path is None or not Path(path).exists():
        return pl.DataFrame(schema=OPERATOR_SCHEMA)
    df = pl.read_csv(path, infer_schema=False, columns=list(OPERATOR_SCHEMA))
    return df.with_columns(pl.col(pl.String).replace("", None)).cast(OPERATOR_SCHEMA)
