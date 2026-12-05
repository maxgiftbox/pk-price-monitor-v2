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
    app.state.content_cache.clear()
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
        app.state.content_cache.clear()


def test_gtm_is_rebuilt_only_when_the_rows_change(monkeypatch):
    import src.main as main

    calls = []
    real = main.social_gtm_rows
    monkeypatch.setattr(main, "social_gtm_rows", lambda data: calls.append(1) or real(data))
    data = fixture()
    snapshots = [
        Snapshot(data, datetime(2026, 11, 24, tzinfo=timezone.utc)),
        # a stale copy while a reload runs, then a reload with the same rows
        Snapshot(data, datetime(2026, 11, 24, tzinfo=timezone.utc), stale=True),
        Snapshot(fixture(), datetime(2026, 11, 24, 0, 15, tzinfo=timezone.utc)),
    ]
    current = {"snapshot": snapshots[0]}
    original = app.state.social_intelligence_repository
    app.state.social_intelligence_repository = type("Repo", (), {"get": lambda self: current["snapshot"]})()
    app.state.response_cache.clear()
    app.state.content_cache.clear()
    try:
        client = TestClient(app)
        for snapshot in snapshots:
            current["snapshot"] = snapshot
            body = client.get("/api/social-intelligence/gtm").json()
            assert body["meta"]["cacheGeneratedAt"] == snapshot.generated_at.isoformat()
            assert len(body["rows"]) == 4
        assert len(calls) == 1
        # the 15-minute response cache expiring does not force a rebuild either
        app.state.response_cache.clear()
        client.get("/api/social-intelligence/gtm")
        assert len(calls) == 1
        changed = fixture()
        changed.loc[0, "title"] = "TECNO 12.12 Sale"
        current["snapshot"] = Snapshot(changed, datetime(2026, 11, 24, 0, 30, tzinfo=timezone.utc))
        assert client.get("/api/social-intelligence/gtm").json()["rows"][-1]["t"] == "TECNO 12.12 Sale"
        assert len(calls) == 2
    finally:
        app.state.social_intelligence_repository = original
        app.state.response_cache.clear()
        app.state.content_cache.clear()


def test_one_post_detail_assets_cache_and_compression():
    snapshot = Snapshot(fixture(), datetime(2026, 11, 24, tzinfo=timezone.utc))
    original = app.state.social_intelligence_repository
    app.state.social_intelligence_repository = type("Repo", (), {"get": lambda self: snapshot})()
    app.state.content_cache.clear()
    try:
        client = TestClient(app)
        detail = client.get("/api/social-intelligence/gtm/detail", params={"id": "b"})
        assert detail.status_code == 200 and detail.json()["T"] == "Meet the vivo V80"
        assert client.get("/api/social-intelligence/gtm/detail", params={"id": "zzz"}).status_code == 404
        feed = client.get("/api/social-intelligence/gtm", headers={"Accept-Encoding": "gzip"})
        assert feed.headers.get("content-encoding") == "gzip" and len(feed.json()["rows"]) == 4
    finally:
        app.state.social_intelligence_repository = original
        app.state.content_cache.clear()


def test_unchanged_feed_is_revalidated_not_downloaded_again():
    snapshot = Snapshot(fixture(), datetime(2026, 11, 24, tzinfo=timezone.utc))
    original = app.state.social_intelligence_repository
    app.state.social_intelligence_repository = type("Repo", (), {"get": lambda self: snapshot})()
    app.state.content_cache.clear()
    try:
        client = TestClient(app)
        first = client.get("/api/social-intelligence/gtm")
        etag = first.headers["etag"]
        assert first.headers["cache-control"] == "no-cache"
        again = client.get("/api/social-intelligence/gtm", headers={"If-None-Match": f"W/{etag}"})
        assert again.status_code == 304 and again.content == b""
        assert client.get("/api/social-intelligence/gtm", headers={"If-None-Match": '"other"'}).status_code == 200
    finally:
        app.state.social_intelligence_repository = original
        app.state.content_cache.clear()
