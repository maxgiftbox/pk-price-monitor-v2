from datetime import date, datetime, timezone

import pandas as pd
from fastapi.testclient import TestClient

from src.data_sources.google_sheets import Snapshot
from src.main import app
from src.services.product_price import _item_id, prepare_mrp_index, product_mrp
from tests.test_product_voice import products, reviews


def price(platform, country, brand, model, memory, mrp, day, url=""):
    return {"platform": platform, "country": country, "brand": brand, "model": model,
            "memory": memory, "original_price": mrp, "effective_price": mrp * 0.9,
            "product_url": url, "crawl_date": date.fromisoformat(day)}


def prices() -> pd.DataFrame:
    return pd.DataFrame([
        # Linked by Daraz item id although the Pricing name differs from the Product name.
        price("Daraz", "BD", "HONOR", "HONOR 400 Pro 5G", "12+512", 70000, "2026-11-20",
              "https://www.daraz.com.bd/products/honor-400-pro-i568262129-s1.html"),
        price("Daraz", "BD", "HONOR", "HONOR 400 Pro 5G", "12+512", 72000, "2026-12-01",
              "https://www.daraz.com.bd/products/honor-400-pro-i568262129-s1.html"),
        # Linked by product identity; two listings on the latest day → median.
        price("Daraz", "PK", "realme", "realme Note 70", "4/128", 30000, "2026-12-02"),
        price("Daraz", "PK", "realme", "realme Note 70", "4/128", 32000, "2026-12-02"),
        price("Daraz", "PK", "realme", "realme Note 70", "4/128", 99999, "2026-11-01"),
        # Latest day has no MRP anywhere → blank, the older MRP is not used.
        price("Daraz", "PK", "realme", "realme Note 70", "4/64", 20000, "2026-11-01"),
        price("Daraz", "PK", "realme", "realme Note 70", "4/64", 0, "2026-12-02"),
        price("PriceOye", "PK", "realme", "realme Note 70", "4/64", 0, "2026-12-02"),
        # Same day on another platform: Daraz wins.
        price("PriceOye", "PK", "realme", "realme Note 70", "4/128", 28000, "2026-12-02"),
        # Latest day's Daraz MRP is empty → that day's PriceOye MRP is used.
        price("Daraz", "PK", "Vivo", "Vivo Y05", "4/64", 24000, "2026-11-01"),
        price("Daraz", "PK", "Vivo", "Vivo Y05", "4/64", 0, "2026-12-02"),
        price("PriceOye", "PK", "Vivo", "Vivo Y05", "4/64", 25000, "2026-12-02"),
    ])


def test_item_id_from_daraz_url():
    assert _item_id("https://www.daraz.pk/products/x-i123456789-s987.html?spm=a") == "123456789"
    assert _item_id("https://www.daraz.pk/products/x-i123456789.html") == "123456789"
    assert _item_id("") == ""


def test_mrp_links_by_item_id_then_identity_and_uses_latest_crawl():
    result = product_mrp(prepare_mrp_index(prices()), products(), [
        "bd-honor-honor-400-pro-12-512", "pk-realme-realme-note-70-4-128", "pk-vivo-vivo-y05-4-64",
        "pk-realme-realme-note-70-4-64"])
    assert result == {
        "bd-honor-honor-400-pro-12-512": {"mrp": 72000, "asOf": "2026-12-01", "platform": "daraz"},
        "pk-realme-realme-note-70-4-128": {"mrp": 31000, "asOf": "2026-12-02", "platform": "daraz"},
        "pk-vivo-vivo-y05-4-64": {"mrp": 25000, "asOf": "2026-12-02", "platform": "priceoye"},
    }
    assert product_mrp(prepare_mrp_index(pd.DataFrame()), products(), ["x"]) == {}


def test_compare_endpoint_fills_mrp_and_survives_pricing_failure():
    now = datetime.now(timezone.utc)
    snap, cv, px = Snapshot(products(), now), Snapshot(reviews(), now), Snapshot(prices(), now)
    app.state.product_repository = type("Repo", (), {"get": lambda self: snap})()
    app.state.consumer_voice_repository = type("Repo", (), {"get": lambda self: cv})()
    app.state.repository = type("Repo", (), {"peek": lambda self: px})()
    app.state.response_cache.clear()
    client = TestClient(app)
    params = {"skuId": ["bd-honor-honor-400-pro-12-512", "pk-vivo-vivo-y05-4-64"]}

    payload = client.get("/api/products/compare", params=params).json()
    assert payload["products"][0]["specs"]["mrpPrice"] == 72000
    assert payload["products"][0]["mrpAsOf"] == "2026-12-01"
    assert payload["products"][0]["mrpSource"] == "daraz"
    assert payload["products"][1]["specs"]["mrpPrice"] == 25000
    assert payload["products"][1]["mrpSource"] == "priceoye"
    assert payload["meta"]["priceAsOf"] == "2026-12-02"
    assert payload["meta"]["pricingPending"] is False

    def fail(self):
        raise RuntimeError("sheet unavailable")
    app.state.repository = type("Repo", (), {"peek": fail})()
    app.state.response_cache.clear()
    result = client.get("/api/products/compare", params=params)
    assert result.status_code == 200
    assert result.json()["products"][0]["specs"]["mrpPrice"] is None
    assert result.json()["meta"]["priceAsOf"] is None


def test_compare_does_not_wait_for_or_cache_missing_pricing():
    now = datetime.now(timezone.utc)
    snap, cv, px = Snapshot(products(), now), Snapshot(reviews(), now), Snapshot(prices(), now)
    app.state.product_repository = type("Repo", (), {"get": lambda self: snap})()
    app.state.consumer_voice_repository = type("Repo", (), {"get": lambda self: cv})()
    loaded = {"snapshot": None}
    app.state.repository = type("Repo", (), {"peek": lambda self: loaded["snapshot"]})()
    app.state.response_cache.clear()
    client = TestClient(app)
    params = {"skuId": "bd-honor-honor-400-pro-12-512"}

    first = client.get("/api/products/compare", params=params).json()
    assert first["products"][0]["specs"]["mrpPrice"] is None
    assert first["meta"]["pricingPending"] is True

    loaded["snapshot"] = px  # Pricing finished loading in the background
    second = client.get("/api/products/compare", params=params).json()
    assert second["products"][0]["specs"]["mrpPrice"] == 72000
    assert second["meta"]["pricingPending"] is False


def test_peek_starts_loading_in_background_without_waiting():
    import threading
    from src.data_sources.google_sheets import GoogleSheetsRepository

    release = threading.Event()
    repo = GoogleSheetsRepository(ttl_seconds=900, initial_load_timeout_seconds=12)
    snapshot = Snapshot(prices(), datetime.now(timezone.utc))

    def slow_load():
        release.wait(5)
        return snapshot
    repo._load_from_google = slow_load

    assert repo.peek() is None  # returns at once while the sheet is loading
    assert repo.peek() is None  # and does not start a second load
    release.set()
    repo._load_future.result(timeout=5)
    for _ in range(50):
        if repo._snapshot is not None:
            break
        threading.Event().wait(0.02)
    assert repo.peek() is snapshot
