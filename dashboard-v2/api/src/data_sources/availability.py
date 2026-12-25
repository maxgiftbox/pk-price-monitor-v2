"""Read-only Google Sheets source for the latest availability snapshot."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from datetime import datetime, timezone

import gspread
import pandas as pd
from google.oauth2.service_account import Credentials

from src.data_sources.google_sheets import DataSourceUnavailable, Snapshot
from src.domain.brands import canonical_brand


SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]

SALES_TAB = "drz_sku_virants"
SALES_COLUMNS = {
    "L30 GIS": "l30_gis",
    "L30 GMV": "l30_gmv",
    "L30 SKU Transaction Flag": "l30_sku_transaction_flag",
}

logger = logging.getLogger(__name__)


def _number(value: object) -> float | None:
    """Parse a sheet number such as ``1,125``; blanks and ``-`` mean no value."""
    parsed = pd.to_numeric(str(value).replace(",", "").strip(), errors="coerce")
    return None if pd.isna(parsed) else float(parsed)


def attach_l30_sales(rows: pd.DataFrame, values: list[list[str]] | None) -> pd.DataFrame:
    """Add last-30-day sales per SKU from the source tab.

    Sales are maintained by hand in the source tab, so reading them from there
    shows an update without waiting for the next availability crawl. When the
    tab or its columns are missing, the values the crawler copied are kept.
    """
    rows = rows.copy()
    header = [str(cell).strip() for cell in values[0]] if values else []
    if {"daraz_sku", *SALES_COLUMNS}.issubset(header):
        sku_index = header.index("daraz_sku")
        sales = {
            str(record[sku_index]).strip(): record
            for record in values[1:]
            if str(record[sku_index]).strip()
        }
        skus = rows["daraz_sku"].astype(str).str.strip()
        for source, target in SALES_COLUMNS.items():
            index = header.index(source)
            rows[target] = [sales[sku][index] if sku in sales else "" for sku in skus]
    else:
        logger.warning("L30 sales columns not found in %s; using crawl snapshot values", SALES_TAB)
        for target in SALES_COLUMNS.values():
            if target not in rows:
                rows[target] = ""
    for column in ("l30_gis", "l30_gmv"):
        rows[column] = pd.Series([_number(value) for value in rows[column]], index=rows.index, dtype="float64")
    return rows


class AvailabilityRepository:
    def __init__(self, ttl_seconds: int = 900, initial_load_timeout_seconds: int = 12):
        self.ttl_seconds = ttl_seconds
        self.initial_load_timeout_seconds = initial_load_timeout_seconds
        self._snapshot: Snapshot | None = None
        self._monotonic = 0.0
        self._lock = threading.Lock()
        self._refreshing = False
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="availability-load")
        self._future = None

    def _load(self) -> Snapshot:
        raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
        service_file = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE")
        if raw:
            credentials = Credentials.from_service_account_info(json.loads(raw), scopes=SCOPES)
        elif service_file:
            credentials = Credentials.from_service_account_file(service_file, scopes=SCOPES)
        else:
            raise DataSourceUnavailable("Google service account credentials not configured")
        sheet = gspread.authorize(credentials).open(os.getenv("GOOGLE_SHEET_NAME", "Mob Price Monitor"))
        rows = pd.DataFrame(sheet.worksheet("drz_availability_current").get_all_records())
        required = {
            "run_id", "crawled_at", "venture", "brand_name", "product_id",
            "daraz_sku", "short_item_eng_name", "color", "category",
            "url_daraz", "availability_status", "status_reason",
        }
        if rows.empty or not required.issubset(rows.columns):
            raise DataSourceUnavailable("Availability snapshot is missing or incomplete")
        try:
            sales_values = sheet.worksheet(SALES_TAB).get_all_values()
        except gspread.exceptions.GSpreadException:
            logger.warning("Could not read %s", SALES_TAB, exc_info=True)
            sales_values = None
        rows = attach_l30_sales(rows, sales_values)
        rows["availability_status"] = rows["availability_status"].astype(str).str.strip().str.lower()
        rows["brand_name"] = rows["brand_name"].map(canonical_brand)
        rows["crawled_at"] = pd.to_datetime(rows["crawled_at"], errors="coerce", utc=True)
        return Snapshot(rows, datetime.now(timezone.utc), stale=False)

    def _refresh(self) -> None:
        try:
            snapshot = self._load()
            with self._lock:
                self._snapshot = snapshot
                self._monotonic = time.monotonic()
        finally:
            with self._lock:
                self._refreshing = False

    def peek(self) -> Snapshot | None:
        """The current snapshot without waiting for Google Sheets.

        Returns None until the first load finishes and starts that load in the
        background, so Pricing can use stock status without blocking on this sheet.
        """
        with self._lock:
            snapshot = self._snapshot
        if snapshot is not None:
            return self.get()  # never blocks once a snapshot exists
        with self._lock:
            if self._future is None or (self._future.done() and self._future.exception() is not None):
                self._future = self._executor.submit(self._load)
                self._future.add_done_callback(self._adopt_initial_load)
        return None

    def _adopt_initial_load(self, future) -> None:
        if future.cancelled() or future.exception() is not None:
            return
        with self._lock:
            if self._snapshot is None:
                self._snapshot = future.result()
                self._monotonic = time.monotonic()

    def get(self) -> Snapshot:
        with self._lock:
            fresh = self._snapshot is not None and time.monotonic() - self._monotonic < self.ttl_seconds
            snapshot = self._snapshot
        if fresh:
            return snapshot
        if snapshot is not None:
            with self._lock:
                if not self._refreshing:
                    self._refreshing = True
                    threading.Thread(target=self._refresh, daemon=True).start()
            return Snapshot(snapshot.data, snapshot.generated_at, stale=True)
        if self._future is None or (self._future.done() and self._future.exception() is not None):
            self._future = self._executor.submit(self._load)
        try:
            loaded = self._future.result(timeout=self.initial_load_timeout_seconds)
        except FutureTimeoutError as exc:
            raise DataSourceUnavailable("Availability data source timed out") from exc
        with self._lock:
            self._snapshot = loaded
            self._monotonic = time.monotonic()
        self._future = None
        return loaded
