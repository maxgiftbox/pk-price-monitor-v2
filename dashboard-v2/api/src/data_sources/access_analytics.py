from __future__ import annotations

import ipaddress
import json
import os
import threading
import time
import urllib.parse
import urllib.request
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable
from zoneinfo import ZoneInfo

import gspread
from google.oauth2.service_account import Credentials
from gspread.exceptions import WorksheetNotFound


WRITE_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly",
]

HEADERS = [
    "event_time_utc",
    "event_time_local",
    "event_type",
    "session_id",
    "path",
    "ip_address",
    "country",
]
LEGACY_HEADERS = HEADERS[:-1]


class IpCountryResolver:
    """Resolve and cache two-letter country codes for access events."""

    def __init__(
        self,
        lookup_url: str | None = None,
        timeout_seconds: float | None = None,
        cache_ttl_seconds: int | None = None,
        max_cache_entries: int = 2048,
        opener: Callable = urllib.request.urlopen,
    ) -> None:
        self.lookup_url = lookup_url or os.getenv(
            "ACCESS_ANALYTICS_COUNTRY_LOOKUP_URL",
            "https://api.country.is/{ip}",
        )
        self.timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else float(os.getenv("ACCESS_ANALYTICS_COUNTRY_LOOKUP_TIMEOUT_SECONDS", "2"))
        )
        self.cache_ttl_seconds = (
            cache_ttl_seconds
            if cache_ttl_seconds is not None
            else int(os.getenv("ACCESS_ANALYTICS_COUNTRY_CACHE_TTL_SECONDS", "86400"))
        )
        self.max_cache_entries = max_cache_entries
        self._opener = opener
        self._cache: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self._lock = threading.Lock()

    def resolve(self, ip_address: str) -> str:
        try:
            parsed_ip = ipaddress.ip_address(ip_address)
        except ValueError:
            return "Unknown"
        if not parsed_ip.is_global:
            return "Unknown"

        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(ip_address)
            if cached and now - cached[0] < self.cache_ttl_seconds:
                self._cache.move_to_end(ip_address)
                return cached[1]

            country = self._lookup(ip_address)
            self._cache[ip_address] = (now, country)
            self._cache.move_to_end(ip_address)
            while len(self._cache) > self.max_cache_entries:
                self._cache.popitem(last=False)
            return country

    def _lookup(self, ip_address: str) -> str:
        encoded_ip = urllib.parse.quote(ip_address, safe="")
        request = urllib.request.Request(
            self.lookup_url.format(ip=encoded_ip),
            headers={"Accept": "application/json", "User-Agent": "EL-Intelligence/1.0"},
        )
        try:
            with self._opener(request, timeout=self.timeout_seconds) as response:
                country = str(json.load(response).get("country", "")).upper()
        except (OSError, TimeoutError, ValueError):
            return "Unknown"
        return country if len(country) == 2 and country.isalpha() else "Unknown"


@dataclass(frozen=True)
class AccessEvent:
    session_id: str
    event_type: str
    path: str
    ip_address: str
    occurred_at: datetime


class AccessAnalyticsWriter:
    """Append-only Google Sheets writer for anonymous dashboard access events."""

    def __init__(self, country_resolver: Callable[[str], str] | None = None) -> None:
        self.sheet_id = os.getenv("ACCESS_ANALYTICS_GOOGLE_SHEET_ID", "")
        self.sheet_name = os.getenv(
            "ACCESS_ANALYTICS_GOOGLE_SHEET_NAME",
            os.getenv("GOOGLE_SHEET_NAME", "Mob Price Monitor"),
        )
        self.worksheet_name = os.getenv(
            "ACCESS_ANALYTICS_WORKSHEET",
            "dashboard_access_log",
        )
        self.timezone = ZoneInfo(os.getenv("ACCESS_ANALYTICS_TIMEZONE", "Asia/Dhaka"))
        self._worksheet = None
        self._lock = threading.Lock()
        self._country_resolver = country_resolver or IpCountryResolver().resolve

    @staticmethod
    def _credentials() -> Credentials:
        service_json = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")
        service_file = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE")
        if service_json:
            return Credentials.from_service_account_info(
                json.loads(service_json),
                scopes=WRITE_SCOPES,
            )
        if service_file:
            return Credentials.from_service_account_file(
                service_file,
                scopes=WRITE_SCOPES,
            )
        raise ValueError("Google service account credentials not configured")

    def _get_worksheet(self):
        if self._worksheet is not None:
            return self._worksheet

        client = gspread.authorize(self._credentials())
        spreadsheet = (
            client.open_by_key(self.sheet_id)
            if self.sheet_id
            else client.open(self.sheet_name)
        )
        try:
            worksheet = spreadsheet.worksheet(self.worksheet_name)
        except WorksheetNotFound:
            worksheet = spreadsheet.add_worksheet(
                title=self.worksheet_name,
                rows=1000,
                cols=len(HEADERS),
            )
        current_headers = worksheet.row_values(1)
        if not current_headers:
            worksheet.append_row(HEADERS, value_input_option="RAW")
        elif current_headers == LEGACY_HEADERS:
            if worksheet.col_count < len(HEADERS):
                worksheet.resize(cols=len(HEADERS))
            worksheet.update_cell(1, len(HEADERS), HEADERS[-1])
        elif current_headers[:len(HEADERS)] != HEADERS:
            raise ValueError("Unexpected dashboard access worksheet headers")
        self._worksheet = worksheet
        return worksheet

    def record(self, event: AccessEvent) -> None:
        occurred_at = event.occurred_at.astimezone(timezone.utc)
        with self._lock:
            worksheet = self._get_worksheet()
            worksheet.append_row(
                [
                    occurred_at.isoformat(),
                    occurred_at.astimezone(self.timezone).isoformat(),
                    event.event_type,
                    event.session_id,
                    event.path,
                    event.ip_address,
                    self._country_resolver(event.ip_address),
                ],
                value_input_option="RAW",
            )
