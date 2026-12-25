from datetime import datetime, timezone
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from src.data_sources.google_sheets import Snapshot
from src.domain.pricing import alert_level, calculate_gap_table, daraz_stock, daraz_stock_index, enrich_with_sku_master, prepare_price_daily_df, product_id
from src.main import app
from src.services.pricing import product_matches


def authenticated_client():
    client = TestClient(app)
    response = client.post("/api/pricing/auth", json={"password": "test-password"})
    assert response.status_code == 200
    return client

@pytest.mark.parametrize("value, expected", [(-.01,"Green"),(0,"Green"),(.0001,"Orange"),(.0299,"Orange"),(.03,"Red"),(.031,"Red")])
def test_alert_boundaries(value, expected): assert alert_level(value) == expected

def fixture():
    return pd.DataFrame([
      {"crawl_date":"2026-09-03","crawl_time":"09:00","country":"PK","brand":"Samsung","model":"A55 raw","memory":"8GB 256GB","platform":"Daraz","effective_price":"129,999","original_price":"139999","product_url":"https://daraz/a55"},
      {"crawl_date":"2026-09-03","crawl_time":"10:00","country":"PK","brand":"Samsung","model":"A55 raw","memory":"8GB 256GB","platform":"Daraz","effective_price":"130000","original_price":"139999","product_url":"https://daraz/a55"},
      {"crawl_date":"2026-09-03","crawl_time":"08:00","country":"PK","brand":"Samsung","model":"wrong","memory":"wrong","platform":"PriceOye","effective_price":"122000","product_url":"https://priceoye/a55?ref=x"},
      {"crawl_date":"2026-09-03","crawl_time":"08:00","country":"BD","brand":"Xiaomi","model":"Note","memory":"6/128","platform":"Daraz","effective_price":"30000","original_price":"32000","product_url":"d"},
      {"crawl_date":"2026-09-03","crawl_time":"08:00","country":"BD","brand":"Xiaomi","model":"Note","memory":"6/128","platform":"Pickaboo","effective_price":"30000","product_url":"p"},
      {"crawl_date":"2026-09-03","crawl_time":"08:00","country":"BD","brand":"Xiaomi","model":"Note","memory":"8/256","platform":"Daraz","effective_price":"35000","original_price":"37000","product_url":"d2"},
    ])

def prepared():
    master=pd.DataFrame([{"platform":"PriceOye","country":"PK","brand":"","model":"","memory":"","product_url":"https://priceoye/a55","standard_model":"Galaxy A55","standard_memory":"8/256"},{"platform":"Daraz","country":"PK","brand":"Samsung","model":"A55 raw","memory":"8/256","product_url":"https://daraz/a55","standard_model":"Galaxy A55","standard_memory":"8/256"}])
    return enrich_with_sku_master(prepare_price_daily_df(fixture()),master)

def missing_competitor_url_fixture():
    return prepared()[lambda rows: rows.country.eq("BD") & rows.memory.eq("8/256")]

def test_parity_mapping_latest_competitors_memories_and_missing_price():
    result=calculate_gap_table(prepared())
    pk=result[result.country.eq("PK")].iloc[0]
    assert pk.model == "Galaxy A55" and pk.daraz_price == 130000 and pk.competitor_platform == "priceoye"
    assert set(result[result.country.eq("BD")].memory)=={"6/128","8/256"}
    assert result[result.memory.eq("8/256") & result.country.eq("BD")].competitor_price.isna().all()
    assert result[result.country.eq("BD") & result.memory.eq("6/128")].iloc[0].competitor_platform == "pickaboo"

def test_product_id_is_order_independent():
    expected=product_id("PK","Samsung","Galaxy A55","8GB 256GB")
    assert expected == "pk-samsung-galaxy-a55-8-256" == product_id("PK","Samsung","Galaxy A55","8/256")

def test_endpoints_cascade_and_paginate():
    snap=Snapshot(prepared(),datetime.now(timezone.utc))
    app.state.repository=type("Repo",(),{"get":lambda self:snap})()
    client=authenticated_client()
    assert client.get("/api/health").json()=={"status":"ok"}
    opts=client.get("/api/pricing/filters",params={"country":"PK"}).json()["options"]
    assert opts["brands"]==["Samsung"] and opts["skus"]==["Galaxy A55"]
    response=client.get("/api/pricing/gap",params={"pageSize":1}).json()
    assert len(response["rows"])==1 and response["pagination"]["total"]==3

def test_gap_endpoint_serializes_missing_competitor_url_as_null():
    snap=Snapshot(missing_competitor_url_fixture(),datetime.now(timezone.utc))
    app.state.repository=type("Repo",(),{"get":lambda self:snap})()
    response=authenticated_client().get("/api/pricing/gap")
    assert response.status_code == 200
    assert response.json()["rows"][0]["competitorUrl"] is None


def dated_history(days=9):
    frames = []
    for offset in range(days):
        frame = prepared().copy()
        day = (pd.Timestamp("2026-09-01") + pd.Timedelta(days=offset)).date()
        frame["crawl_date"] = day
        frame["crawl_datetime"] = pd.Timestamp(day) + pd.Timedelta(hours=10)
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def test_gap_shows_each_countrys_latest_day_only():
    history = dated_history()
    countries = sorted(history["country"].dropna().unique())
    # One country has not synced its newest day yet: it shows its own latest day (T-1).
    behind = countries[-1]
    history = history[~((history["country"] == behind) & (history["crawl_date"] == pd.Timestamp("2026-09-09").date()))]
    snap = Snapshot(history, datetime.now(timezone.utc))
    app.state.repository = type("Repo", (), {"get": lambda self: snap})()
    app.state.response_cache.clear()
    rows = authenticated_client().get("/api/pricing/gap", params={"pageSize": 500}).json()["rows"]

    dates = {(row["country"], row["date"]) for row in rows}
    assert {date for country, date in dates if country == behind} == {"2026-09-08"}
    if len(countries) > 1:
        assert {date for country, date in dates if country != behind} == {"2026-09-09"}


def test_trend_defaults_to_latest_fourteen_days_and_includes_meta():
    snap = Snapshot(dated_history(days=16), datetime.now(timezone.utc))
    app.state.repository = type("Repo", (), {"get": lambda self: snap})()
    payload = authenticated_client().get("/api/pricing/trend").json()

    assert {row["date"] for row in payload["rows"]} == {
        f"2026-09-{day:02d}" for day in range(3, 17)
    }
    assert payload["total"] == len(payload["rows"])
    assert payload["meta"]["dataAsOf"] == "2026-09-16"


def test_dashboard_endpoint_combines_default_pricing_payloads():
    snap = Snapshot(dated_history(days=16), datetime.now(timezone.utc))
    app.state.repository = type("Repo", (), {"get": lambda self: snap})()
    app.state.response_cache.clear()
    payload = authenticated_client().get("/api/pricing/dashboard").json()

    assert set(payload) == {"filters", "todayAction", "gap", "trend", "meta"}
    assert {row["date"] for row in payload["todayAction"]["rows"]} == {"2026-09-16"}
    assert payload["gap"]["pagination"]["pageSize"] == 50
    assert len({row["date"] for row in payload["trend"]["rows"]}) == 14


def comparison_fixture(rows):
    base = {"crawl_time": "09:00", "country": "PK", "brand": "vivo", "memory": "8/128", "original_price": "", "product_url": "u"}
    return prepare_price_daily_df(pd.DataFrame([{**base, **row} for row in rows]))


def test_gap_pct_is_measured_against_the_competitor_price():
    result = calculate_gap_table(comparison_fixture([
        {"crawl_date": "2026-12-05", "model": "Y500", "platform": "Daraz", "effective_price": "110000", "stock_status": "active"},
        {"crawl_date": "2026-12-05", "model": "Y500", "platform": "PriceOye", "effective_price": "100000", "stock_status": "active"},
    ]))
    row = result.iloc[0]
    assert row.gap_pct == pytest.approx(0.10)
    assert row.comparison_status == "comparable" and row.alert == "Red"


def availability_rows(*rows):
    """Availability snapshot rows: (item id, product name, memory, colour, status)."""
    return pd.DataFrame([
        {"venture": "PK", "url_daraz": f"https://www.daraz.pk/products/x-i{item}-s{n}.html",
         "short_item_eng_name": name, "memory": memory, "color": color, "availability_status": status}
        for n, (item, name, memory, color, status) in enumerate(rows)
    ])


def y500_prices(daraz_url="https://www.daraz.pk/products/vivo-i111111-s1.html", competitor_stock="active"):
    return comparison_fixture([
        {"crawl_date": "2026-12-05", "model": "Y500", "platform": "Daraz", "effective_price": "105000",
         "stock_status": "out_of_stock", "product_url": daraz_url},
        {"crawl_date": "2026-12-05", "model": "Y500", "platform": "PriceOye", "effective_price": "100000",
         "stock_status": competitor_stock},
    ])


@pytest.mark.parametrize("statuses, expected_status", [
    (["unavailable", "available"], "comparable"),   # one colour can be bought
    (["unavailable", "unavailable"], "daraz_out_of_stock"),
    (["unavailable", "unknown"], "comparable"),     # not proven out of stock
])
def test_daraz_stock_comes_from_availability_across_colours(statuses, expected_status):
    availability = availability_rows(*[
        ("111111", "vivo Y500 8GB/128GB", "128GB", color, status)
        for color, status in zip(["Blue", "White"], statuses)
    ])
    row = calculate_gap_table(y500_prices(), availability).iloc[0]
    assert row.comparison_status == expected_status
    assert (row.alert is None) if expected_status != "comparable" else row.alert == "Red"


def test_price_crawl_stock_is_ignored_for_daraz_when_availability_has_no_match():
    row = calculate_gap_table(y500_prices(), availability_rows()).iloc[0]
    assert row.daraz_stock == "unknown" and row.comparison_status == "comparable"


def test_competitor_out_of_stock_still_comes_from_its_own_crawl():
    row = calculate_gap_table(y500_prices(competitor_stock="Sold Out")).iloc[0]
    assert row.comparison_status == "competitor_out_of_stock" and row.alert is None


def test_ram_versions_of_one_item_keep_their_own_stock():
    index = daraz_stock_index(availability_rows(
        ("222222", "vivo Y500 6GB/128GB", "128GB", "Blue", "available"),
        ("222222", "vivo Y500 8GB/128GB", "128GB", "Blue", "unavailable"),
        ("333333", "Samsung Galaxy S26 Ultra 512GB", "512GB", "Black", "available"),
    ))
    url = "https://www.daraz.pk/products/x-i{}-s9.html"
    assert daraz_stock(index, "pk", url.format(222222), "6/128") == "in_stock"
    assert daraz_stock(index, "pk", url.format(222222), "8/128") == "out_of_stock"
    assert daraz_stock(index, "pk", url.format(222222), "12/128") == "unknown"
    # Names without RAM match on storage alone.
    assert daraz_stock(index, "pk", url.format(333333), "12/512") == "in_stock"
    assert daraz_stock(index, "bd", url.format(333333), "12/512") == "unknown"


def test_large_gap_is_compared_and_red():
    # Daraz at MRP while the competitor discounts: a real gap above 15%, not a wrong match.
    result = calculate_gap_table(comparison_fixture([
        {"crawl_date": "2026-12-05", "model": "S26+", "platform": "Daraz", "effective_price": "444999", "stock_status": "active"},
        {"crawl_date": "2026-12-05", "model": "S26+", "platform": "PriceOye", "effective_price": "367995", "stock_status": "active"},
    ]))
    assert result.iloc[0].comparison_status == "comparable"
    assert result.iloc[0].alert == "Red"


def test_competitor_price_from_up_to_two_days_earlier_is_used_and_dated():
    result = calculate_gap_table(comparison_fixture([
        {"crawl_date": "2026-12-03", "model": "Y05", "platform": "PriceOye", "effective_price": "40000", "stock_status": "active"},
        {"crawl_date": "2026-12-05", "model": "Y05", "platform": "Daraz", "effective_price": "41000", "stock_status": "active"},
        {"crawl_date": "2026-12-01", "model": "Y11", "platform": "PriceOye", "effective_price": "60000", "stock_status": "active"},
        {"crawl_date": "2026-12-05", "model": "Y11", "platform": "Daraz", "effective_price": "61000", "stock_status": "active"},
    ]))
    y05 = result[result.model.eq("Y05")].iloc[0]
    y11 = result[result.model.eq("Y11")].iloc[0]
    assert y05.competitor_price == 40000 and str(y05.competitor_date) == "2026-12-03"
    assert y11.comparison_status == "no_competitor" and pd.isna(y11.competitor_price)


def test_gap_endpoint_reads_daraz_stock_from_the_availability_snapshot():
    prices = Snapshot(y500_prices(), datetime.now(timezone.utc))
    stock = Snapshot(availability_rows(
        ("111111", "vivo Y500 8GB/128GB", "128GB", "Blue", "unavailable"),
    ), datetime.now(timezone.utc))
    app.state.repository = type("Repo", (), {"get": lambda self: prices})()
    previous = app.state.availability_repository
    app.state.availability_repository = type("Stock", (), {"peek": lambda self: stock})()
    app.state.response_cache.clear()
    try:
        row = authenticated_client().get("/api/pricing/gap", params={"windowDays": 1}).json()["rows"][0]
    finally:
        app.state.availability_repository = previous
    assert row["darazStock"] == "out_of_stock"
    assert row["comparisonStatus"] == "daraz_out_of_stock" and row["alert"] is None


@pytest.mark.parametrize("search, expected", [
    ("", True), ("  ", True), ("redmi", True), ("NOTE 14", True), ("note14", True), ("14 note", True),
    ("note-14 pro+", True), ("pro plus", True), ("xiaomi", True), ("edm", True),
    ("note 14 8/256", True), ("8GB/256GB", True), ("8/", True),
    ("note 15", False), ("256", False), ("4/128", False), ("samsung note", False),
])
def test_product_search_matches_loosely(search, expected):
    assert product_matches(search, "Xiaomi", "Redmi Note 14 Pro+", "8/256") == expected


def test_product_search_does_not_match_across_the_middle_of_words():
    assert not product_matches("y17", "Samsung", "Galaxy 17", "8/256")


def test_gap_endpoint_search_covers_all_pages_and_combines_with_filters():
    snap = Snapshot(prepared(), datetime.now(timezone.utc))
    app.state.repository = type("Repo", (), {"get": lambda self: snap})()
    client = authenticated_client()

    def total(**params):
        response = client.get("/api/pricing/gap", params={"pageSize": 1, **params})
        assert response.status_code == 200
        return response.json()["pagination"]["total"]

    assert total() == 3
    assert total(search="a55") == 1
    assert total(search="xiaomi note") == 2
    assert total(search="note 8/256") == 1
    assert total(search="note", country="PK") == 0
    assert total(search="nothing like this") == 0
