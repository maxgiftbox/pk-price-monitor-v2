from datetime import datetime, timezone

import pandas as pd
from fastapi.testclient import TestClient

from src.data_sources.google_sheets import Snapshot
from src.domain.consumer_voice import prepare_reviews
from src.domain.product import prepare_product_features
from src.main import app
from src.services.product_voice import _split_name, prepare_review_index, product_voice


def products() -> pd.DataFrame:
    return prepare_product_features(pd.DataFrame([
        {"venture": "BD", "brand": "HONOR", "model": "HONOR 400 Pro", "memory": "12/512",
         "standard_model_memory": "HONOR 400 Pro 12/512", "daraz_product_ids": "568262129",
         "spec_status": "auto"},
        {"venture": "PK", "brand": "realme", "model": "realme Note 70", "memory": "4/128",
         "standard_model_memory": "realme Note 70 4/128", "spec_status": "auto"},
        {"venture": "PK", "brand": "realme", "model": "realme Note 70", "memory": "4/64",
         "standard_model_memory": "realme Note 70 4/64", "spec_status": "auto"},
        {"venture": "PK", "brand": "Vivo", "model": "Vivo Y05", "memory": "4/64",
         "standard_model_memory": "Vivo Y05 4/64", "spec_status": "auto"},
    ]))


def review(venture, product_id, name, rating, text, date="2026-11-20"):
    return {"venture": venture, "create_date_short": date, "product_id": product_id,
            "product_name": name, "rating": rating, "review_content": text}


def reviews() -> pd.DataFrame:
    return prepare_reviews(pd.DataFrame([
        # Linked by Daraz id even though the review name says "5G".
        review("BD", "568262129", "HONOR 400 Pro 5G 12/512", 5, "Camera is excellent and battery life is long"),
        review("BD", "568262129", "HONOR 400 Pro 5G 12/512", 5, "Great camera, good display"),
        review("BD", "568262129", "HONOR 400 Pro 5G 12/512", 1, "Battery drain problem and heating"),
        review("BD", "568262129", "HONOR 400 Pro 5G 12/512", 2, "Battery drain issue"),
        review("BD", "568262129", "HONOR 400 Pro 5G 12/512", 0, "Dear customer, thanks for your kind review"),
        # Same name in another market must not leak into BD.
        review("PK", "999", "HONOR 400 Pro 12/512", 1, "Worst"),
        # No ids in the catalog row: linked by "model memory" name; 4/64 has none of its own.
        review("PK", "111", "Realme Note 70 4/128", 4, "Good phone, nice display"),
        review("PK", "112", "Realme Note 70 4/128", 5, "Value for money, good price", "2026-06-01"),
    ]))


def test_split_name_handles_memory_formats():
    assert _split_name("Realme Note 70 4/128") == ("note70", "4/128")
    assert _split_name("Samsung Galaxy A07 (4GB/64GB)") == ("a07", "4/64")
    assert _split_name("Samsung A57 5G 8/256")[0] == _split_name("Samsung Galaxy A57 8/256")[0]
    assert _split_name("Realme GT7 Dream Edition 16/512")[0] == "gt7dreamedition"
    assert _split_name("MI 15T 5G 12/512") == ("15t", "12/512")
    assert _split_name("Itel A300+ 6/128") == ("a300plus", "6/128")
    assert _split_name("Tecno Spark Go 3 128GB") == ("sparkgo3", "128GB")
    # "+" after a model number is "Plus", not a RAM+ROM separator.
    assert _split_name("Samsung Galaxy S26+ 512GB") == ("s26plus", "512GB")
    assert _split_name("Samsung Galaxy S26+ 512GB")[0] == _split_name("Samsung Galaxy S26 Plus")[0]
    assert _split_name("Infinix X 8+256")[1] == "8/256"
    # "5G+" is a network label.
    assert _split_name("Infinix HOT 70 Pro 5G+ 8/128") == ("hot70pro", "8/128")


def test_reviews_link_by_id_then_name_and_fall_back_to_model():
    data = products()
    voice = product_voice(prepare_review_index(reviews()), data, list(data["sku_id"]))

    honor = voice["bd-honor-honor-400-pro-12-512"]
    assert honor["scope"] == "sku" and honor["reviewCount"] == 4  # seller reply excluded
    assert honor["averageRating"] == 3.25 and honor["negativeRate"] == 0.5
    assert honor["topPraise"] == "Camera quality" and honor["topComplaint"] == "Battery life"
    assert honor["groupSignals"]["battery"] == {"mentions": 3, "positive": 1, "negative": 2}
    assert honor["recentAlertCount"] == 2

    note_128 = voice["pk-realme-realme-note-70-4-128"]
    assert note_128["scope"] == "sku" and note_128["productIds"] == ["111", "112"]
    assert note_128["recentReviewCount"] == 1  # June review is outside the 90-day window

    note_64 = voice["pk-realme-realme-note-70-4-64"]
    assert note_64["scope"] == "model" and note_64["reviewCount"] == 2

    assert voice["pk-vivo-vivo-y05-4-64"] is None


def test_compare_endpoint_returns_voice_and_survives_missing_reviews():
    snap = Snapshot(data=products(), generated_at=datetime.now(timezone.utc))
    cv = Snapshot(data=reviews(), generated_at=datetime.now(timezone.utc))
    app.state.product_repository = type("Repo", (), {"get": lambda self: snap})()
    app.state.consumer_voice_repository = type("Repo", (), {"get": lambda self: cv})()
    empty = Snapshot(data=pd.DataFrame(), generated_at=datetime.now(timezone.utc))
    app.state.repository = type("Repo", (), {"peek": lambda self: empty})()
    app.state.response_cache.clear()
    client = TestClient(app)

    payload = client.get("/api/products/compare", params={"skuId": [
        "bd-honor-honor-400-pro-12-512", "pk-vivo-vivo-y05-4-64"]}).json()
    assert payload["products"][0]["voice"]["reviewCount"] == 4
    assert payload["products"][1]["voice"] is None
    assert payload["meta"]["voiceAsOf"] == "2026-11-20"

    broken = Snapshot(data=pd.DataFrame({"created_at": pd.to_datetime([])}),
                      generated_at=datetime.now(timezone.utc))
    app.state.consumer_voice_repository = type("Repo", (), {"get": lambda self: broken})()
    app.state.response_cache.clear()
    result = client.get("/api/products/compare", params={"skuId": "bd-honor-honor-400-pro-12-512"})
    assert result.status_code == 200
    assert result.json()["products"][0]["voice"] is None
