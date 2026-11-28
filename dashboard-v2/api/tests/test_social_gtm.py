from datetime import datetime, timezone

import pandas as pd
from fastapi.testclient import TestClient

from src.data_sources.google_sheets import Snapshot
from src.main import app
from src.services.social_gtm import gtm_details, gtm_rows


def fixture() -> pd.DataFrame:
    rows = [
        {"record_id": "a", "published_at": "2026-11-20T10:00:00Z", "country": "PK", "platform": "Instagram", "monitor_type": "watchlist", "account_name": "TECNO Pakistan", "account_type": "Brand", "brand": "Tecno",
         "title": "TECNO 11.11 Mega Sale", "content": "Buy CAMON 50 and get a FREE smartwatch plus 365-day screen replacement. Valid: 7th–21st November 2026", "content_summary": "", "source_url": "https://example.com/a", "views": None, "likes": 120},
        {"record_id": "b", "published_at": "2026-11-21T10:00:00Z", "country": "PK", "platform": "TikTok", "monitor_type": "watchlist", "account_name": "vivo Pakistan", "account_type": "Brand", "brand": "vivo",
         "title": "Meet the vivo V80", "content": "ZEISS portrait camera", "content_summary": "", "source_url": "https://example.com/b", "views": 50000, "likes": 900},
        {"record_id": "c", "published_at": "2026-11-22T10:00:00Z", "country": "BD", "platform": "Facebook", "monitor_type": "watchlist", "account_name": "Meta", "account_type": "Brand", "brand": "vivo",
         "title": "Accounts with a verified badge have been authenticated", "content": "", "content_summary": "", "source_url": "https://example.com/c", "views": None, "likes": 1},
        {"record_id": "d", "published_at": "2026-11-23T10:00:00Z", "country": "BD", "platform": "RSS", "monitor_type": "trend_discovery", "account_name": "Tech News", "account_type": "News / Media", "brand": "",
         "title": "Phone tax changes", "content": "New import duty on handsets announced.", "content_summary": "", "source_url": "https://example.com/d", "views": None, "likes": None},
        {"record_id": "e", "published_at": "2026-11-23T11:00:00Z", "country": "PK", "platform": "Instagram", "monitor_type": "watchlist", "account_name": "vivo Pakistan", "account_type": "Brand", "brand": "vivo",
         "title": "Get ready", "content": "The REDMI 17 5G with 7500mAh battery is almost here", "content_summary": "", "source_url": "https://example.com/e", "views": None, "likes": 40},
    ]
    frame = pd.DataFrame(rows)
    for column in ["category", "topic", "why_it_matters", "business_impact", "topic_tags", "views_status", "media_type", "media_url", "quality_status"]:
        frame[column] = ""
    frame["published_at"] = pd.to_datetime(frame["published_at"], utc=True)
    return frame


def test_gtm_rows_tags_promos_topics_and_drops_meta_junk():
    result = gtm_rows(fixture())
    rows = {row["id"]: row for row in result["rows"]}
    assert "c" not in rows
    assert [row["id"] for row in result["rows"]] == ["e", "d", "b", "a"]
    assert result["dateRange"] == {"min": "2026-11-20", "max": "2026-11-23"}
    promo = rows["a"]["pr"]
    assert promo and "Free gift / bundle" in promo["mech"] and promo["model"] == ["CAMON 50"]
    assert rows["a"]["b"] == ["TECNO"] and rows["a"]["ang"] == "Promo"
    assert "P|vivo V80" in rows["b"]["k"] and "F|ZEISS optics" in rows["b"]["k"]
    assert rows["d"]["ang"] == "News / Industry" and "M|Phone tax" in rows["d"]["k"]
    # A brand account whose text only names another brand is corrected to that brand.
    assert rows["e"]["b"] == ["Xiaomi"]


def test_gtm_details_and_endpoints():
    details = gtm_details(fixture())["details"]
    assert details["a"]["x"].startswith("Buy CAMON 50") and "c" not in details
    snapshot = Snapshot(fixture(), datetime(2026, 11, 24, tzinfo=timezone.utc))
    original = app.state.social_intelligence_repository
    app.state.social_intelligence_repository = type("Repo", (), {"get": lambda self: snapshot})()
    app.state.response_cache.clear()
    try:
        client = TestClient(app)
        response = client.get("/api/social-intelligence/gtm")
        assert response.status_code == 200
        assert len(response.json()["rows"]) == 4
        assert response.json()["meta"]["sourceRowCount"] == 5
        assert client.get("/api/social-intelligence/gtm/details").json()["details"]["b"]["T"] == "Meet the vivo V80"
    finally:
        app.state.social_intelligence_repository = original
        app.state.response_cache.clear()
