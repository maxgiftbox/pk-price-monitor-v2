import io
import json
from datetime import datetime, timezone

from src.data_sources.access_analytics import (
    HEADERS,
    LEGACY_HEADERS,
    AccessAnalyticsWriter,
    AccessEvent,
    IpCountryResolver,
)


class Worksheet:
    def __init__(self, headers=None):
        self.rows = []
        self.headers = list(headers or [])
        self.col_count = len(self.headers)

    def append_row(self, row, value_input_option):
        self.rows.append((row, value_input_option))

    def row_values(self, row):
        assert row == 1
        return self.headers

    def resize(self, cols):
        self.col_count = cols

    def update_cell(self, row, column, value):
        assert row == 1
        while len(self.headers) < column:
            self.headers.append("")
        self.headers[column - 1] = value


def test_writer_appends_utc_local_time_path_and_ip(monkeypatch):
    monkeypatch.setenv("ACCESS_ANALYTICS_TIMEZONE", "Asia/Dhaka")
    writer = AccessAnalyticsWriter(country_resolver=lambda ip: "BD")
    worksheet = Worksheet()
    writer._worksheet = worksheet

    writer.record(AccessEvent(
        session_id="7c15ec3a-7ab9-4f15-8a6c-aaf430b9a5a9",
        event_type="session_start",
        path="/social-intelligence",
        ip_address="203.0.113.10",
        occurred_at=datetime(2026, 11, 26, 4, 30, tzinfo=timezone.utc),
    ))

    row, mode = worksheet.rows[0]
    assert mode == "RAW"
    assert row == [
        "2026-11-26T04:30:00+00:00",
        "2026-11-26T10:30:00+06:00",
        "session_start",
        "7c15ec3a-7ab9-4f15-8a6c-aaf430b9a5a9",
        "/social-intelligence",
        "203.0.113.10",
        "BD",
    ]


def test_existing_worksheet_header_is_extended_without_rewriting_rows(monkeypatch):
    writer = AccessAnalyticsWriter(country_resolver=lambda ip: "BD")
    worksheet = Worksheet(LEGACY_HEADERS)
    writer._worksheet = None

    class Spreadsheet:
        def worksheet(self, name):
            return worksheet

    class Client:
        def open_by_key(self, sheet_id):
            return Spreadsheet()

    writer.sheet_id = "sheet-id"
    writer._credentials = lambda: object()
    monkeypatch.setattr(
        "src.data_sources.access_analytics.gspread.authorize",
        lambda credentials: Client(),
    )
    assert writer._get_worksheet() is worksheet

    assert worksheet.headers == HEADERS
    assert worksheet.col_count == len(HEADERS)
    assert worksheet.rows == []


class JsonResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_country_resolver_caches_two_letter_country_code():
    calls = []

    def opener(request, timeout):
        calls.append((request.full_url, timeout))
        return JsonResponse(json.dumps({"ip": "8.8.8.8", "country": "US"}).encode())

    resolver = IpCountryResolver(opener=opener, timeout_seconds=1)

    assert resolver.resolve("8.8.8.8") == "US"
    assert resolver.resolve("8.8.8.8") == "US"
    assert calls == [("https://api.country.is/8.8.8.8", 1)]


def test_country_resolver_degrades_for_private_ip_or_lookup_failure():
    def failing_opener(request, timeout):
        raise TimeoutError

    resolver = IpCountryResolver(opener=failing_opener, timeout_seconds=1)

    assert resolver.resolve("127.0.0.1") == "Unknown"
    assert resolver.resolve("8.8.4.4") == "Unknown"
