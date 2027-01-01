import base64
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src.data_sources import golden_eye as source
from src.data_sources.google_sheets import DataSourceUnavailable, Snapshot
from src.main import app
from src.routes import golden_eye as routes

ID, OTHER = "7000000000000000001", "7000000000000000002"
VIDEOS = [
    ["video_id", "url", "account", "published", "group", "type", "title", "views", "times_usual", "compare_with"],
    [7.0e18, f"https://www.tiktok.com/@shop.one/video/{ID}", "shop.one", "2026-12-01", "GM", "viral", "Sample", "12,345", 4.2, OTHER],
    ["", "javascript:alert(1)", "bad", "", "", "viral", "x", 1, 1],
    [],
]
BREAKDOWNS = [["video_id", "product_short", "why"], [ID, "Sample product", "Sample reason"]]
INSIGHTS = [["order", "finding", "status", "evidence"], [2, "Second", "", ""], [1, "First", "", ""]]
JPEG = b"\xff\xd8\xff-sample"
CARDS = [
    ["url", "name", "intro", "price", "group", "is_product", "cover"],
    [VIDEOS[1][1], "Sample card", "An intro", "Rs 500", "Lifestyle", "yes", base64.b64encode(JPEG).decode()],
]
TABLES = dict(zip((*source.TABS, source.CARDS_TAB), (VIDEOS, BREAKDOWNS, INSIGHTS, CARDS)))


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("GOLDEN_EYE_ACCESS_PASSWORD", "golden-test")
    routes.wrong_passwords.clear()
    payload = source.build_payload({tab: source.to_records(tab, rows) for tab, rows in TABLES.items()})

    class Repository:
        def get(self):
            return Snapshot(data=payload, generated_at=datetime.now(timezone.utc))

    monkeypatch.setitem(app.state._state, "golden_eye_repository", Repository())
    yield TestClient(app)
    routes.wrong_passwords.clear()


def login(client, password="golden-test"):
    return client.post("/api/golden-eye/auth", json={"password": password})


def test_data_needs_the_password(client):
    assert client.get("/api/golden-eye/dashboard").status_code == 401
    assert login(client, "wrong").status_code == 401
    token = login(client).json()["token"]
    client.cookies.clear()
    response = client.get("/api/golden-eye/dashboard", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert len(body["videos"]) == 1 and body["skippedRows"] == 1
    assert body["videos"][0]["video_id"] == ID  # not the rounded number in the sheet
    assert body["videos"][0]["views"] == 12345
    assert body["videos"][0]["group"] == "Lifestyle"  # the card's group wins
    assert body["videos"][0]["card"]["is_product"] is True
    assert "covers" not in body
    assert body["videos"][0]["breakdown"]["product_short"] == "Sample product"
    assert [item["finding"] for item in body["insights"]] == ["First", "Second"]


def test_covers_need_the_password_and_must_be_jpeg(client):
    path = f"/api/golden-eye/covers/{ID}"
    assert client.get(path).status_code == 401
    login(client)
    response = client.get(path)
    assert response.content == JPEG and response.headers["content-type"] == "image/jpeg"
    assert client.get(f"/api/golden-eye/covers/{OTHER}").status_code == 404
    assert source._cover(base64.b64encode(b"<svg onload=x>").decode()) is None
    assert source._cover("not base64!") is None


def test_cookie_works_and_forged_or_expired_tokens_do_not(client):
    login(client)
    assert client.get("/api/golden-eye/auth").json() == {"authenticated": True}
    client.cookies.clear()
    expired = routes._token(1)
    forged = base64.urlsafe_b64encode(b"9999999999.bad").decode()
    for token in (expired, forged, "%%%", "é"):
        headers = {"Authorization": f"Bearer {token}".encode("latin-1")}
        assert client.get("/api/golden-eye/dashboard", headers=headers).status_code == 401


def test_pricing_session_does_not_open_golden_eye(client, monkeypatch):
    monkeypatch.setenv("GOLDEN_EYE_ACCESS_PASSWORD", "test-password")  # same as Pricing in tests
    token = client.post("/api/pricing/auth", json={"password": "test-password"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/golden-eye/dashboard", headers=headers).status_code == 401


def test_closed_when_password_is_missing(client, monkeypatch):
    monkeypatch.delenv("GOLDEN_EYE_ACCESS_PASSWORD")
    assert login(client, "").status_code == 503
    assert client.get("/api/golden-eye/dashboard").status_code == 401


def test_login_pauses_after_too_many_wrong_passwords(client):
    for _ in range(routes.MAX_WRONG_PASSWORDS):
        assert login(client, "wrong").status_code == 401
    assert login(client).status_code == 429


def test_sheet_error_returns_503_without_details(client, monkeypatch):
    class Broken:
        def get(self):
            raise RuntimeError("secret detail")

    monkeypatch.setitem(app.state._state, "golden_eye_repository", Broken())
    login(client)
    response = client.get("/api/golden-eye/dashboard")
    assert response.status_code == 503 and "secret" not in response.text


@pytest.mark.parametrize("has_cards", [True, False])
def test_reads_the_tabs_from_google(monkeypatch, has_cards):
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", "{}")
    monkeypatch.setenv("GOLDEN_EYE_GOOGLE_SHEET_ID", "sheet-id")

    titles = list(TABLES) if has_cards else list(source.TABS)

    class Sheet:
        def worksheets(self):
            return [SimpleNamespace(title=title) for title in titles]

        def values_batch_get(self, ranges, params):
            assert params == {"valueRenderOption": "UNFORMATTED_VALUE"}
            assert [name.strip("'") for name in ranges] == titles
            return {"valueRanges": [{"values": TABLES[name.strip("'")]} for name in ranges]}

    class Client:
        def open_by_key(self, key):
            assert key == "sheet-id"
            return Sheet()

    monkeypatch.setattr(source.Credentials, "from_service_account_info", lambda info, scopes: None)
    monkeypatch.setattr(source.gspread, "authorize", lambda credentials: Client())
    video = source.GoldenEyeRepository().get().data["videos"][0]
    assert video["account"] == "shop.one" and bool(video["card"]) is has_cards


def test_missing_configuration_and_columns_are_reported(monkeypatch):
    monkeypatch.delenv("GOLDEN_EYE_GOOGLE_SHEET_ID", raising=False)
    with pytest.raises(DataSourceUnavailable):
        source.GoldenEyeRepository()._load_from_google()
    with pytest.raises(ValueError, match="missing columns"):
        source.to_records("videos", [["url"]])
