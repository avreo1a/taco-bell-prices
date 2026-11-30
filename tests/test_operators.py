import csv
import re
from pathlib import Path

import pytest

from reference.operators import (
    FDD_COLUMNS,
    WITHHELD,
    group_entities,
    house_number,
    is_company_name,
    match_store,
    normalize_address,
    parse_exhibit_i,
)

ROOT = Path(__file__).resolve().parent.parent

# Shaped like `pdftotext -table` output of FDD Exhibit I. All names, numbers and addresses
# are made up; the person's name and phone numbers are what extraction must drop.
EXHIBIT_I = """\
INFORMATION REGARDING TACO BELL
                   FRANCHISES
  Address     Address2     City     State     Zip     Entity     Phone
880 River Avenue          Bronx  NY-New York  10452  GFE River Avenue LLC  (555) 010-0001
8 W Fordham Rd            Bronx  NY-New York  10468  GFE W Fordham LLC  (555) 010-0002
785 Flushing Avenue  Graham Strip  Brooklyn  NY-New York  11206  Taco NY Inc.
22-24 31st Street         Astoria  NY-New York  11105  2224 31st Taco LLC  (555) 010-0003
321 1st Avenue            New York  NY-New York  10003  321 Taco LLC  (555) 010-0003
1 Main St                 Albany  NY-New York  12207  Jane Q. Example  (555) 010-0009
2624 E. Tudor Road        Anchorage  AK-Alaska  99507  Denali Example, Inc.  (555) 010-0004
CLOSED OR TRANSFERRED TRADITIONAL FRANCHISE UNITS IN 2025
          John Example    Bronx  NY-New York  10451  (555) 010-0005
"""


# ---------- address normalization ----------

@pytest.mark.parametrize("a,b", [
    ("249 East 149th St.", "249 E 149th Street"),
    ("450 East 149 St.", "450 E. 149th Street"),
    ("321 1st Avenue", "321 First Ave"),
    ("1614 2ND AVENUE", "1614 Second Ave."),
    ("135-25 79 th Street", "135-25 79th St"),
    ("40-09 21st Street, Unit E", "40-09 21st St"),
    ("61-22H Fresh Pond Road STE 101", "61-22H Fresh Pond Rd"),
    ("1351 ST. NICHOLAS AVE.", "1351 St Nicholas Avenue"),
])
def test_same_address_normalizes_the_same(a, b):
    assert normalize_address(a) == normalize_address(b)


def test_different_addresses_stay_different():
    assert normalize_address("249 East 149th St") != normalize_address("249 West 149th St")
    assert normalize_address("1359 Broadway") != normalize_address("1539 Broadway")


def test_house_number():
    assert house_number("22-24 31st Street") == "2224"
    assert house_number("58A Fulton Street") == "58a"
    assert house_number("Broadway") == ""


# ---------- FDD extraction ----------

def test_parses_only_the_state_and_only_open_units():
    rows = parse_exhibit_i(EXHIBIT_I)
    assert [r.street for r in rows] == ["880 River Avenue", "8 W Fordham Rd",
                                        "785 Flushing Avenue", "22-24 31st Street",
                                        "321 1st Avenue", "1 Main St"]
    assert rows[0].entity_name == "GFE River Avenue LLC"
    assert (rows[2].city, rows[2].zip) == ("Brooklyn", "11206")   # Address2 skipped


def test_no_personal_name_or_phone_survives_extraction():
    rows = parse_exhibit_i(EXHIBIT_I)
    assert rows[-1].entity_name == WITHHELD          # a person's name, not a company
    written = [{c: getattr(r, c, "") for c in FDD_COLUMNS} for r in rows]
    assert not any(c in FDD_COLUMNS for c in ("phone", "owner", "contact", "email"))
    text = repr(written)
    for secret in ("555", "010-000", "Jane", "John"):
        assert secret not in text


def test_company_name_check():
    assert is_company_name("GFE River Avenue LLC")
    assert is_company_name("Taco Inc.")
    assert is_company_name("FQSR, LLC (dba KBP Foods)")
    assert not is_company_name("Jane Q. Example")


def test_real_fdd_csv_has_no_personal_columns():
    path = ROOT / "data/reference/fdd_franchisees_ny.csv"
    if not path.exists():
        pytest.skip("FDD extract not built")
    with path.open(encoding="utf-8") as f:
        header = next(csv.reader(f))
        body = f.read()
    assert tuple(header) == FDD_COLUMNS
    assert not re.search(r"\(?\d{3}\)?[\s.-]\d{3}-\d{4}", body)  # no phone numbers


# ---------- grouping ----------

def test_groups_by_shared_phone_and_name_root():
    groups = group_entities(parse_exhibit_i(EXHIBIT_I))
    assert groups["GFE River Avenue LLC"][0] == groups["GFE W Fordham LLC"][0] == "GFE group"
    assert "name root 'GFE'" in groups["GFE River Avenue LLC"][1]
    # shared phone, no shared name
    assert groups["321 Taco LLC"][0] == groups["2224 31st Taco LLC"][0]
    assert "phone" in groups["321 Taco LLC"][1]
    assert "555" not in groups["321 Taco LLC"][1]
    assert groups["Taco NY Inc."] == ("Taco NY Inc.", "single entity")


# ---------- matching ----------

CANDIDATES = [
    {"entity_name": "GFE River Avenue LLC", "street": "880 River Avenue", "zip": "10452"},
    {"entity_name": "HAZA Example LLC", "street": "2259 Richmond Ave", "zip": "10309"},
    {"entity_name": "MHF 79 LLC", "street": "135-25 79 th Street", "zip": "11414"},
]


def test_exact_match():
    m = match_store({"street": "880 River Ave.", "zip": "10452"}, CANDIDATES)
    assert (m.confidence, m.method) == ("exact", "address+zip")
    assert m.candidate["entity_name"] == "GFE River Avenue LLC"
    m = match_store({"street": "135-25 79th St", "zip": "11414"}, CANDIDATES)
    assert m.confidence == "exact"


def test_fuzzy_match_same_address_different_zip():
    m = match_store({"street": "2259 Richmond Avenue", "zip": "10314"}, CANDIDATES)
    assert (m.confidence, m.method) == ("fuzzy", "number+street")


def test_fuzzy_match_same_number_and_zip_similar_street():
    m = match_store({"street": "880 Rivers Avenue", "zip": "10452"}, CANDIDATES)
    assert (m.confidence, m.method) == ("fuzzy", "number+zip")


def test_no_match():
    m = match_store({"street": "2655 Richmond Ave", "zip": "10314"}, CANDIDATES)
    assert (m.confidence, m.candidate) == ("none", None)
    # same number, unrelated street, other ZIP: not a match
    m = match_store({"street": "880 Broadway", "zip": "10003"}, CANDIDATES)
    assert m.confidence == "none"
