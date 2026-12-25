import io
import json
import random
import urllib.error
from datetime import date

import pytest

from config import load_config
from ingest.client import FetchError, MenuClient
from ingest.scrape import FailureStreak, load_raw, load_stores, raw_path, scrape_all

RUN_DATE = date(2026, 11, 28)


@pytest.fixture
def cfg():
    return load_config().scrape


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def opener_from(responses):
    """Each call pops the next item: bytes -> a response, Exception -> raised."""
    calls = []

    def opener(req, timeout):
        calls.append(req)
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return FakeResponse(item)

    return opener, calls


def http_error(code):
    return urllib.error.HTTPError("u", code, "err", {}, None)


# --- client -------------------------------------------------------------------

def test_sends_clear_user_agent_and_store_url(cfg):
    opener, calls = opener_from([b'{"menuProductCategories": []}'])
    MenuClient(cfg, opener=opener, sleep=lambda s: None).fetch_menu("032879")
    req = calls[0]
    assert req.full_url.endswith("/menu/032879")
    assert req.get_header("User-agent").startswith("taco-bell-prices/")
    assert req.get_header("Referer").endswith("store=032879")


def test_retries_with_growing_backoff_then_succeeds(cfg):
    opener, calls = opener_from([http_error(503), urllib.error.URLError("reset"), b"{}"])
    waits = []
    client = MenuClient(cfg, opener=opener, sleep=waits.append, rng=random.Random(0))
    assert client.fetch_menu("1") == {}
    assert len(calls) == 3
    assert 2 <= waits[0] < 3 and 4 <= waits[1] < 5  # 2s, 4s, plus up to 1s jitter


def test_gives_up_after_max_attempts(cfg):
    opener, calls = opener_from([http_error(500)] * cfg.max_attempts)
    with pytest.raises(FetchError):
        MenuClient(cfg, opener=opener, sleep=lambda s: None).fetch_menu("1")
    assert len(calls) == cfg.max_attempts


def test_does_not_retry_404(cfg):
    opener, calls = opener_from([http_error(404)])
    with pytest.raises(FetchError):
        MenuClient(cfg, opener=opener, sleep=lambda s: None).fetch_menu("1")
    assert len(calls) == 1


def test_polite_pause_is_within_configured_range(cfg):
    waits = []
    client = MenuClient(cfg, sleep=waits.append, rng=random.Random(1))
    for _ in range(50):
        client.polite_pause()
    lo, hi = cfg.delay_seconds
    assert all(lo <= w <= hi for w in waits)


# --- scrape loop --------------------------------------------------------------

class FakeClient:
    def __init__(self, bad=()):
        self.bad = set(bad)
        self.fetched = []
        self.pauses = 0

    def fetch_menu(self, code):
        self.fetched.append(code)
        if code in self.bad:
            raise FetchError(f"store {code}: boom")
        return {"menuProductCategories": [], "store": code}

    def polite_pause(self):
        self.pauses += 1


def test_scrape_saves_raw_logs_failures_and_pauses_between_stores(tmp_path):
    client = FakeClient(bad={"B"})
    result = scrape_all(["A", "B", "C"], RUN_DATE, tmp_path, client)
    assert result.succeeded == ["A", "C"]
    assert set(result.failed) == {"B"}
    assert client.pauses == 2  # between stores, not before the first
    assert load_raw(raw_path(tmp_path, RUN_DATE, "A"))["store"] == "A"
    assert not raw_path(tmp_path, RUN_DATE, "B").exists()


def test_rerun_only_fetches_missing_stores(tmp_path):
    scrape_all(["A", "B"], RUN_DATE, tmp_path, FakeClient(bad={"B"}))
    client = FakeClient()
    result = scrape_all(["A", "B"], RUN_DATE, tmp_path, client)
    assert client.fetched == ["B"]
    assert result.skipped == ["A"] and result.succeeded == ["B"]


def test_load_stores_keeps_leading_zeros(tmp_path):
    csv = tmp_path / "s.csv"
    csv.write_text(
        "store_code,street,city,state,zip,latitude,longitude,borough\n"
        "032879,249 E 149th,Bronx,NY,10451,40.8,-73.9,Bronx\n"
    )
    df = load_stores(csv)
    assert df["store_code"].item() == "032879"
    assert df["zip"].item() == "10451"


def test_load_stores_rejects_duplicates(tmp_path):
    csv = tmp_path / "s.csv"
    csv.write_text(
        "store_code,street,city,zip,latitude,longitude,borough\n"
        "1,a,b,1,0,0,X\n1,a,b,1,0,0,X\n"
    )
    with pytest.raises(ValueError, match="duplicate"):
        load_stores(csv)


def test_load_stores_skips_rows_without_store_code(tmp_path):
    csv = tmp_path / "s.csv"
    csv.write_text(
        "store_code,street,city,zip,latitude,longitude,borough\n"
        ",a,b,1,0,0,X\n,c,d,1,0,0,X\n000002,e,f,1,0,0,X\n"
    )
    assert load_stores(csv)["store_code"].to_list() == ["000002"]


def test_real_store_file_loads():
    df = load_stores(load_config().city("nyc").paths.stores_csv)
    assert df.height == 83  # 87 NYC stores, 4 have no store code
    assert df["store_code"].str.len_chars().min() == 6
    assert json.dumps(df["borough"].unique().sort().to_list()) == json.dumps(
        ["Bronx", "Brooklyn", "Manhattan", "Queens", "Staten Island"])


def test_config_keeps_each_city_separate():
    cfg = load_config()
    assert [c.id for c in cfg.cities] == [
        "nyc", "atlanta", "seattle", "chicago", "boston", "la", "austin"]
    nyc, atl = cfg.city("nyc").paths, cfg.city("atlanta").paths
    assert nyc.raw_dir == atl.raw_dir  # store codes are unique chain-wide
    assert len({nyc.silver_dir, atl.silver_dir}) == 2
    assert len({nyc.export_dir, atl.export_dir}) == 2
    assert len({nyc.warehouse, atl.warehouse}) == 2


def test_real_atlanta_store_file_loads():
    df = load_stores(load_config().city("atlanta").paths.stores_csv)
    assert df.height > 30
    assert df["store_code"].str.len_chars().min() == 6
    counties = {"Fulton", "DeKalb", "Cobb", "Gwinnett", "Clayton", "Hall"}
    assert set(df["borough"].unique()) <= counties


@pytest.mark.parametrize("city_id, counties", [
    ("seattle", {"King", "Snohomish", "Pierce"}),
    ("chicago", {"Cook", "DuPage", "Kane", "Lake", "McHenry", "Will"}),
    ("boston", {"Suffolk", "Middlesex", "Norfolk", "Essex"}),
    ("la", {"Los Angeles", "Orange"}),
    ("austin", {"Travis", "Williamson", "Hays"}),
])
def test_real_new_city_store_files_load(city_id, counties):
    df = load_stores(load_config().city(city_id).paths.stores_csv)
    assert df.height > 20
    assert df["store_code"].str.len_chars().min() == 6
    assert df["store_code"].n_unique() == df.height
    assert set(df["borough"].unique()) == counties


# --- stopping after many failures in a row -----------------------------------

def test_stops_after_too_many_failures_in_a_row(tmp_path):
    codes = [f"S{i:02d}" for i in range(10)]
    client = FakeClient(bad=set(codes))
    streak = FailureStreak(limit=3)
    result = scrape_all(codes, RUN_DATE, tmp_path, client, streak)
    assert client.fetched == codes[:3]                # no request after the 3rd failure
    assert streak.tripped
    assert result.not_tried == codes[3:]
    assert set(result.failed) == set(codes)            # every store is accounted for
    assert result.failed["S05"].startswith("not tried: scrape stopped after 3")


def test_a_success_resets_the_streak(tmp_path):
    codes = ["A", "B", "C", "D", "E"]
    client = FakeClient(bad={"A", "B", "D", "E"})      # C works, so never 3 in a row
    streak = FailureStreak(limit=3)
    scrape_all(codes, RUN_DATE, tmp_path, client, streak)
    assert client.fetched == codes and not streak.tripped


def test_streak_is_shared_across_cities(tmp_path):
    streak = FailureStreak(limit=2)
    scrape_all(["A", "B"], RUN_DATE, tmp_path, FakeClient(bad={"A", "B"}), streak)
    second_city = FakeClient()
    result = scrape_all(["C", "D"], RUN_DATE, tmp_path, second_city, streak)
    assert second_city.fetched == [] and result.not_tried == ["C", "D"]


def test_stores_already_on_disk_are_kept_after_a_stop(tmp_path):
    scrape_all(["A"], RUN_DATE, tmp_path, FakeClient())
    streak = FailureStreak(limit=1)
    streak.failure("boom")
    result = scrape_all(["A", "B"], RUN_DATE, tmp_path, FakeClient(), streak)
    assert result.skipped == ["A"] and result.not_tried == ["B"]


def test_limit_zero_never_stops(tmp_path):
    codes = [f"S{i}" for i in range(30)]
    client = FakeClient(bad=set(codes))
    scrape_all(codes, RUN_DATE, tmp_path, client, FailureStreak(limit=0))
    assert client.fetched == codes


def test_config_sets_the_stop_limit():
    from config import load_config
    assert load_config().scrape.max_consecutive_failures == 20
