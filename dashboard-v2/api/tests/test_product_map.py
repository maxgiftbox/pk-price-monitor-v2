from datetime import date, datetime, timezone

import pandas as pd
from fastapi.testclient import TestClient

from src.data_sources.google_sheets import Snapshot
from src.main import app
from src.services.product_map import build_product_map


def row(platform, country, brand, model, memory, mrp, day, price=None):
    return {"platform": platform, "country": country, "brand": brand, "model": model,
            "memory": memory, "original_price": mrp, "product_price": price,
            "crawl_date": date.fromisoformat(day)}


def prices() -> pd.DataFrame:
    return pd.DataFrame([
        # Daraz MRP of the latest day.
        row("Daraz", "PK", "itel", "itel A100C", "4/64", 32999, "2026-12-16", 32998),
        # A second listing of the same SKU is shown once.
        row("Daraz", "PK", "itel", "itel A100C", "4/64", 33999, "2026-12-16", 33000),
        # No Daraz MRP → PriceOye of the same day.
        row("Daraz", "PK", "vivo", "vivo Y05", "4/128", None, "2026-12-16"),
        row("PriceOye", "PK", "vivo", "vivo Y05", "4/128", 52999, "2026-12-16"),
        # No MRP today anywhere → Daraz of 3 days ago.
        row("Daraz", "PK", "realme", "realme GT7", "16/512", None, "2026-12-16"),
        row("Daraz", "PK", "realme", "realme GT7", "16/512", 219999, "2026-12-13"),
        # Daraz history older than 7 days is not used.
        row("Daraz", "BD", "Xiaomi", "Redmi 15C", "6/128", 0, "2026-12-16"),
        row("Daraz", "BD", "Xiaomi", "Redmi 15C", "6/128", 17999, "2026-11-30"),
        # BD falls back to Pickaboo, never to PriceOye.
        row("Daraz", "BD", "OPPO", "OPPO A6x", "4/64", None, "2026-12-16"),
        row("PriceOye", "BD", "OPPO", "OPPO A6x", "4/64", 15000, "2026-12-16"),
        row("Daraz", "BD", "HONOR", "HONOR X7d", "8/256", None, "2026-12-16"),
        row("Pickaboo", "BD", "HONOR", "HONOR X7d", "8/256", 27999, "2026-12-16"),
        # Not phones.
        row("Daraz", "PK", "Xiaomi", "Xiaomi Pad 7", "8/256", 99999, "2026-12-16"),
        row("Daraz", "PK", "Apple", "MagSafe Charger", "N/A", 15000, "2026-12-16"),
        # An earlier day is not shown.
        row("Daraz", "PK", "Samsung", "Samsung Galaxy A06", "4/64", 29999, "2026-12-15"),
    ])


def test_product_map_uses_latest_day_and_fallbacks():
    data = build_product_map(prices())
    assert data["date"] == "2026-12-16"
    got = {(r["market"], r["model"]): (r["mrp"], r["source"], r["asOf"]) for r in data["rows"]}
    assert got == {
        ("PK", "itel A100C"): (32999, "daraz", "2026-12-16"),
        ("PK", "vivo Y05"): (52999, "priceoye", "2026-12-16"),
        ("PK", "realme GT7"): (219999, "daraz_history", "2026-12-13"),
        ("BD", "HONOR X7d"): (27999, "pickaboo", "2026-12-16"),
    }
    assert {(r["market"], r["model"]) for r in data["missing"]} == {("BD", "Redmi 15C"), ("BD", "OPPO A6x")}
    assert {r["brand"] for r in data["rows"]} == {"itel", "vivo", "realme", "honor"}


def test_product_map_without_daraz_rows():
    data = build_product_map(pd.DataFrame([row("PriceOye", "PK", "vivo", "vivo Y05", "4/128", 1, "2026-12-16")]))
    assert data["rows"] == [] and data["date"] is None


def test_product_map_endpoint_is_public(monkeypatch):
    snapshot = Snapshot(data=prices(), generated_at=datetime.now(timezone.utc), stale=False)
    monkeypatch.setattr(app.state.repository, "get", lambda: snapshot)
    response = TestClient(app).get("/api/product-map")
    assert response.status_code == 200
    body = response.json()
    assert body["date"] == "2026-12-16" and len(body["rows"]) == 4
    assert body["meta"]["stale"] is False
