from datetime import datetime, timezone
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from src.data_sources.google_sheets import Snapshot
from src.domain.pricing import alert_level, calculate_gap_table, enrich_with_sku_master, prepare_price_daily_df, product_id
from src.main import app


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


def test_gap_defaults_to_latest_seven_calendar_days_and_action_can_request_one():
    snap = Snapshot(dated_history(), datetime.now(timezone.utc))
    app.state.repository = type("Repo", (), {"get": lambda self: snap})()
    client = authenticated_client()

    default_rows = client.get(
        "/api/pricing/gap", params={"pageSize": 500}
    ).json()["rows"]
    assert {row["date"] for row in default_rows} == {
        f"2026-09-{day:02d}" for day in range(3, 10)
    }
    assert default_rows[0]["date"] == "2026-09-09"

    latest_rows = client.get(
        "/api/pricing/gap", params={"pageSize": 500, "windowDays": 1}
    ).json()["rows"]
    assert {row["date"] for row in latest_rows} == {"2026-09-09"}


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


@pytest.mark.parametrize("daraz_stock, competitor_stock, expected", [
    ("out_of_stock", "active", "daraz_out_of_stock"),
    ("active", "Sold Out", "competitor_out_of_stock"),
    ("active", "", "comparable"),
])
def test_out_of_stock_rows_get_no_alert(daraz_stock, competitor_stock, expected):
    result = calculate_gap_table(comparison_fixture([
        {"crawl_date": "2026-12-05", "model": "Y500", "platform": "Daraz", "effective_price": "105000", "stock_status": daraz_stock},
        {"crawl_date": "2026-12-05", "model": "Y500", "platform": "PriceOye", "effective_price": "100000", "stock_status": competitor_stock},
    ]))
    row = result.iloc[0]
    assert row.comparison_status == expected
    assert (row.alert == "Red") if expected == "comparable" else row.alert is None


def test_implausible_gap_is_held_for_review():
    result = calculate_gap_table(comparison_fixture([
        {"crawl_date": "2026-12-05", "model": "S26+", "platform": "Daraz", "effective_price": "444999", "stock_status": "active"},
        {"crawl_date": "2026-12-05", "model": "S26+", "platform": "PriceOye", "effective_price": "367995", "stock_status": "active"},
    ]))
    assert result.iloc[0].comparison_status == "needs_review"
    assert result.iloc[0].alert is None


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
