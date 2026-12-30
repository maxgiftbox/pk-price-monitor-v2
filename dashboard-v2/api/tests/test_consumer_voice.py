import io
import zipfile


import pandas as pd
from datetime import datetime, timezone
from fastapi.testclient import TestClient

from src.data_sources.google_sheets import Snapshot
from src.data_sources.consumer_voice import ConsumerVoiceRepository
from src.domain.consumer_voice import prepare_reviews
from src.main import app
from src.services.consumer_voice import dashboard, filters


def fixture() -> pd.DataFrame:
    return prepare_reviews(pd.DataFrame([
        {"venture": "PK", "create_date_short": "2026-09-01", "product_id": "1", "product_name": "Samsung A", "seller_name": "Seller", "review_status": "approved", "rating": 5, "product_rating": 5, "seller_rating": 4, "logistics_rating": 5, "review_content": "Great product and fast delivery", "upvotes": 2, "downvotes": 0, "image_1": "https://example.com/a.jpg", "image_2": "\\N", "image_3": "\\N", "image_4": "\\N", "image_5": "\\N", "image_6": "\\N", "image_count": 1},
        {"venture": "PK", "create_date_short": "2026-09-02", "product_id": "2", "product_name": "Realme B", "seller_name": "Seller", "review_status": "approved", "rating": 1, "product_rating": 1, "seller_rating": 1, "logistics_rating": 5, "review_content": "Not recommend, phone has heating and warranty issue", "upvotes": 8, "downvotes": 0, "image_1": "\\N", "image_2": "\\N", "image_3": "\\N", "image_4": "\\N", "image_5": "\\N", "image_6": "\\N", "image_count": 0},
        {"venture": "BD", "create_date_short": "2026-09-03", "product_id": "3", "product_name": "Oppo C", "seller_name": "Seller", "review_status": "approved", "rating": 0, "product_rating": "\\N", "seller_rating": "\\N", "logistics_rating": "\\N", "review_content": "Seller reply", "upvotes": 0, "downvotes": 0, "image_1": "\\N", "image_2": "\\N", "image_3": "\\N", "image_4": "\\N", "image_5": "\\N", "image_6": "\\N", "image_count": 0},
    ]))


def test_zero_rating_is_excluded_from_rating_metrics():
    result = dashboard(fixture(), {})
    assert result["metrics"]["averageRating"] == 3
    assert result["metrics"]["positiveRate"] == 0.5
    assert result["metrics"]["reviewCount"] == 3
    assert result["metrics"]["ratedReviewCount"] == 2


def test_alerts_and_images_are_serialized():
    result = dashboard(fixture(), {"sort": "helpful"})
    assert result["alerts"][0]["rating"] == 1
    assert "Overheating" in result["alerts"][0]["reasons"]
    assert result["reviews"][1]["images"] == ["https://example.com/a.jpg"]


def test_action_queue_excludes_seller_replies_and_prioritizes_recent_consumer_issues():
    data = prepare_reviews(pd.DataFrame([
        {"venture": "PK", "create_date_short": "2025-05-01", "product_id": 1, "product_name": "Old phone", "rating": 0, "review_content": "Dear Customer, you can always return the item under our return policy", "upvotes": 50},
        {"venture": "PK", "create_date_short": "2026-06-01", "product_id": 2, "product_name": "Older issue", "rating": 1, "review_content": "Worst phone and warranty issue", "upvotes": 100},
        {"venture": "PK", "create_date_short": "2026-10-30", "product_id": 3, "product_name": "Recent severe issue", "rating": 1, "review_content": "Phone is overheating and defective", "upvotes": 2},
        {"venture": "PK", "create_date_short": "2026-11-01", "product_id": 4, "product_name": "Recent warranty issue", "rating": 4, "review_content": "Good phone but warranty is missing", "upvotes": 8},
    ]))

    alerts = dashboard(data, {"section": "signals"})["alerts"]

    assert [alert["productName"] for alert in alerts] == [
        "Recent severe issue",
        "Recent warranty issue",
    ]
    assert all(alert["rating"] is not None for alert in alerts)


def test_action_queue_honors_explicit_date_filter_for_older_reviews():
    data = prepare_reviews(pd.DataFrame([
        {"venture": "PK", "create_date_short": "2026-06-01", "product_id": 1, "product_name": "Older issue", "rating": 1, "review_content": "Worst phone and warranty issue", "upvotes": 1},
        {"venture": "PK", "create_date_short": "2026-11-01", "product_id": 2, "product_name": "Recent issue", "rating": 1, "review_content": "Defective phone", "upvotes": 1},
    ]))

    alerts = dashboard(data, {
        "section": "signals",
        "date_from": "2026-06-01",
        "date_to": "2026-06-30",
    })["alerts"]

    assert [alert["productName"] for alert in alerts] == ["Older issue"]


def test_consumer_voice_endpoints(monkeypatch):
    snapshot = Snapshot(fixture(), datetime(2026, 9, 25, tzinfo=timezone.utc))
    monkeypatch.setitem(app.state._state, "consumer_voice_repository", type("Repo", (), {"get": lambda self: snapshot})())
    app.state.consumer_voice_cache.clear()
    client = TestClient(app)
    assert client.get("/api/consumer-voice/filters").status_code == 200
    response = client.get("/api/consumer-voice/dashboard", params={"venture": "PK"})
    assert response.status_code == 200
    assert response.json()["metrics"]["reviewCount"] == 2
    assert response.json()["meta"]["dataAsOf"] == "2026-09-03"
    assert response.json()["meta"]["stale"] is False


def test_consumer_voice_responses_survive_a_reload_of_unchanged_rows(monkeypatch):
    import src.main as main

    data = fixture()
    first = Snapshot(data, datetime(2026, 9, 25, tzinfo=timezone.utc))
    # A 15-minute reload of the same sheet: new load time and a new frame, same rows.
    reloaded = Snapshot(data.copy(), datetime(2026, 9, 25, 0, 15, tzinfo=timezone.utc), stale=True)
    changed = Snapshot(data.iloc[:-1].copy(), datetime(2026, 9, 25, 0, 30, tzinfo=timezone.utc))
    current = {"snapshot": first}
    monkeypatch.setitem(app.state._state, "consumer_voice_repository", type("Repo", (), {"get": lambda self: current["snapshot"]})())
    calls = []
    real_dashboard = main.consumer_voice_dashboard
    monkeypatch.setattr(main, "consumer_voice_dashboard", lambda *args: calls.append(1) or real_dashboard(*args))
    app.state.consumer_voice_cache.clear()
    client = TestClient(app)

    client.get("/api/consumer-voice/dashboard", params={"venture": "PK"})
    current["snapshot"] = reloaded
    response = client.get("/api/consumer-voice/dashboard", params={"venture": "PK"})
    assert len(calls) == 1
    # The meta still describes the snapshot this request was served from.
    assert response.json()["meta"]["cacheGeneratedAt"].startswith("2026-09-25T00:15")
    assert response.json()["meta"]["stale"] is True

    current["snapshot"] = changed
    client.get("/api/consumer-voice/dashboard", params={"venture": "PK"})
    assert len(calls) == 2
    app.state.consumer_voice_cache.clear()


def test_fingerprint_hashes_rows_with_list_cells():
    from src.main import data_fingerprint

    data = fixture()
    assert isinstance(data["tags"].iloc[0], list)
    first = Snapshot(data, datetime(2026, 9, 25, tzinfo=timezone.utc))
    reloaded = Snapshot(data.copy(), datetime(2026, 9, 26, tzinfo=timezone.utc), stale=True)
    retagged = data.copy()
    retagged["tags"] = [["Other"] for _ in range(len(retagged))]
    assert data_fingerprint(first) == data_fingerprint(reloaded)
    assert "2026-09" not in data_fingerprint(first)
    assert data_fingerprint(Snapshot(retagged, first.generated_at)) != data_fingerprint(first)


def test_official_sheet_schema_uses_supplied_brand_and_product_name():
    raw = pd.DataFrame([{
        "venture": "PK", "create_date_short": "2026-09-25", "user_id": 1,
        "product_id": 9, "standard_product_name": "A model without a brand",
        "Brand": "Honor", "rating": 5, "review_content": "Excellent",
    }])
    prepared = ConsumerVoiceRepository._validate(raw)
    assert prepared.iloc[0]["product_name"] == "A model without a brand"
    assert prepared.iloc[0]["brand"] == "HONOR"


def test_dashboard_section_only_returns_required_payload():
    overview = dashboard(fixture(), {"section": "overview"})
    signals = dashboard(fixture(), {"section": "signals"})
    reviews = dashboard(fixture(), {"section": "reviews"})
    assert set(overview) == {"metrics", "dimensions", "stars", "meta"}
    assert set(signals) == {"tags", "alerts", "meta"}
    assert set(reviews) == {"reviews", "meta"}


def test_review_payload_respects_limit():
    result = dashboard(fixture(), {"section": "reviews", "limit": 1})
    assert len(result["reviews"]) == 1


def test_topics_keep_aspect_and_sentiment_granular():
    data = prepare_reviews(pd.DataFrame([
        {"venture": "PK", "create_date_short": "2026-09-01", "product_id": 1, "product_name": "Phone A", "brand": "Brand", "rating": 5, "review_content": "Camera is crisp and performance is smooth"},
        {"venture": "PK", "create_date_short": "2026-09-02", "product_id": 1, "product_name": "Phone A", "brand": "Brand", "rating": 1, "review_content": "Camera is poor and processor is slow"},
    ]))
    topics = dashboard(data, {"section": "signals"})["tags"]
    assert {("Camera quality", "positive"), ("Camera quality", "negative")} <= {
        (topic["label"], topic["sentiment"]) for topic in topics
    }
    assert {("Performance & processor", "positive"), ("Performance & processor", "negative")} <= {
        (topic["label"], topic["sentiment"]) for topic in topics
    }


def test_filter_options_cascade_and_group_duplicate_model_names():
    data = prepare_reviews(pd.DataFrame([
        {"venture": "PK", "create_date_short": "2026-09-01", "product_id": 1, "product_name": "Infinix Note 60 8/256", "brand": "Infinix", "rating": 5, "review_content": "Good"},
        {"venture": "PK", "create_date_short": "2026-09-02", "product_id": 2, "product_name": "Infinix Note 60 8/256", "brand": "Infinix", "rating": 5, "review_content": "Good"},
        {"venture": "BD", "create_date_short": "2026-09-03", "product_id": 3, "product_name": "Infinix Note 60 8/256", "brand": "Infinix", "rating": 5, "review_content": "Good"},
    ]))
    products = filters(data)["options"]["products"]
    assert len(products) == 2
    pk_product = next(product for product in products if product["venture"] == "PK")
    assert pk_product["ids"] == ["1", "2"]


def test_escaped_line_breaks_in_reviews_become_real_ones():
    from src.domain.consumer_voice import _review_text

    assert _review_text("Performance:Best\\n Battery Life:Superb") == "Performance:Best\nBattery Life:Superb"
    assert _review_text("claim warranty , \\r\\n\\n\\n\\nPlease seller") == "claim warranty ,\n\nPlease seller"
    assert _review_text("nan") == ""


def test_one_star_review_that_praises_the_product_is_flagged_as_a_mismatch():
    from src.domain.consumer_voice import _praises

    assert _praises("Performance:Best Battery Life:Superb Screen Quality:Awesome")
    assert not _praises("good")  # one word is not enough
    assert not _praises("Good phone but delivery late")
    assert not _praises("Original product nahi hai, bekar")


def test_comment_id_is_shown_and_private_ids_never_leave_the_api(monkeypatch):
    raw = pd.DataFrame([
        {"venture": "PK", "create_date_short": "2026-12-01", "user_id": "777000111", "product_id": 1,
         "standard_product_name": "Samsung Galaxy A07 4/64", "Brand": "Samsung", "rating": 1,
         "review_content": "Worst phone, heating issue", "sales_order_id": "888000222",
         "review_id": "999000333", "comment_id": "PK-00001"},
        {"venture": "PK", "create_date_short": "2026-12-02", "user_id": "777000112", "product_id": 1,
         "standard_product_name": "Samsung Galaxy A07 4/64", "Brand": "Samsung", "rating": 5,
         "review_content": "Nice", "sales_order_id": "888000223", "review_id": "999000334", "comment_id": ""},
    ])
    data = ConsumerVoiceRepository._validate(raw)
    assert not {"review_id", "sales_order_id", "user_id"} & set(data.columns)
    snapshot = Snapshot(data, datetime(2026, 12, 3, tzinfo=timezone.utc))
    monkeypatch.setitem(app.state._state, "consumer_voice_repository", type("Repo", (), {"get": lambda self: snapshot})())
    app.state.consumer_voice_cache.clear()
    response = TestClient(app).get("/api/consumer-voice/dashboard")
    app.state.consumer_voice_cache.clear()
    body = response.json()
    assert body["alerts"][0]["commentId"] == "PK-00001"
    assert [review["commentId"] for review in body["reviews"]] == [None, "PK-00001"]
    for private in ("777000", "888000", "999000"):
        assert private not in response.text


def _download(monkeypatch, body, configured="test-only"):
    raw = pd.DataFrame([
        {"venture": "PK", "create_date_short": "2026-12-24", "product_id": "1", "standard_product_name": "Samsung A", "rating": 5, "review_content": "=1+1", "user_id": "777777777777", "sales_order_id": "888888888888888", "review_id": "999999999999999", "comment_id": "PK-00001"},
        {"venture": "PK", "create_date_short": "2026-12-30", "product_id": "2", "standard_product_name": "Realme B", "rating": 1, "review_content": "Bad", "user_id": "777777777778", "sales_order_id": "888888888888889", "review_id": "999999999999998", "comment_id": "PK-00002"},
        {"venture": "BD", "create_date_short": "2026-12-31", "product_id": "3", "standard_product_name": "Oppo C", "rating": 4, "review_content": "Good", "user_id": "777777777779", "sales_order_id": "888888888888880", "review_id": "999999999999997", "comment_id": "BD-00001"},
    ])
    snapshot = Snapshot(data=prepare_reviews(raw), generated_at=datetime.now(timezone.utc), stale=False)
    monkeypatch.setitem(app.state._state, "consumer_voice_repository", type("Repo", (), {"get": lambda self: snapshot})())
    if configured is None:
        monkeypatch.delenv("CONSUMER_VOICE_DOWNLOAD_PASSWORD", raising=False)
    else:
        monkeypatch.setenv("CONSUMER_VOICE_DOWNLOAD_PASSWORD", configured)
    return TestClient(app).post("/api/consumer-voice/download", json=body)


def test_download_needs_the_right_password(monkeypatch):
    assert _download(monkeypatch, {"password": "wröng"}).status_code == 401
    assert _download(monkeypatch, {"password": ""}, configured=None).status_code == 501
    assert _download(monkeypatch, {"password": "test-only", "dateFrom": "nonsense"}).status_code == 422


def test_download_exports_only_matching_reviews_without_private_ids(monkeypatch):
    response = _download(monkeypatch, {"password": "test-only", "dateFrom": "2026-12-24", "dateTo": "2026-12-30"})
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as book:
        text = "".join(book.read(name).decode() for name in book.namelist() if name.endswith(".xml"))
    assert "PK-00001" in text and "PK-00002" in text
    assert "BD-00001" not in text
    assert "=1+1" in text and "<f>" not in text
    for private in ("review_id", "sales_order_id", "user_id", "999999999", "888888888", "777777777"):
        assert private not in text
