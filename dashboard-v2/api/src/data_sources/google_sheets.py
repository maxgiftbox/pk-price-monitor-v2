"""Read-only Google Sheets adapter with stale-while-revalidate caching."""
from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from dataclasses import dataclass
from datetime import datetime, timezone

import gspread
import pandas as pd
from google.oauth2.service_account import Credentials

from src.domain.pricing import (
    enrich_with_sku_master,
    prepare_price_daily_df,
)


SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]


class DataSourceUnavailable(RuntimeError):
    pass


# The Pricing pages need at most the last 14 days (the trend chart; the gap tables
# use the latest day plus a 2-day competitor lookback). Keep 14 days before the
# newest date, so a country a day behind still has its full 14. Reading only these
# rows of price_daily, instead of its whole history since June, cuts the load
# from ~16s to a few seconds.
PRICE_HISTORY_DAYS = int(os.getenv("PRICING_HISTORY_DAYS", "14"))
RECENT_ROWS_CHUNK = 20_000


def records_frame(values: list[list]) -> pd.DataFrame:
    """A header row plus data rows -> DataFrame, numbers parsed like gspread's get_all_records."""
    if not values:
        return pd.DataFrame()
    header = [str(value).strip() for value in values[0]]
    return rows_frame(header, values[1:])


def rows_frame(header: list[str], values: list[list]) -> pd.DataFrame:
    width = len(header)
    rows = [
        gspread.utils.numericise_all((list(row) + [""] * width)[:width], default_blank="")
        for row in values
        if any(cell != "" for cell in row)
    ]
    return pd.DataFrame(rows, columns=header)


def read_recent_rows(fetch, title: str, row_count: int, days: int = PRICE_HISTORY_DAYS,
                     chunk: int = RECENT_ROWS_CHUNK, extra_ranges: tuple[str, ...] = ()) -> tuple[pd.DataFrame, list]:
    """The rows of a date-ordered sheet whose crawl_date is within `days` of the newest.

    `fetch(ranges)` returns one list of rows per A1 range, in one request. price_daily
    is appended in date order, so the newest rows are at the bottom: read the bottom
    `chunk` rows (plus the header and any `extra_ranges`); if the oldest of them is
    still inside the window, read further back until it is not or the sheet is read.
    Returns the frame and the values of `extra_ranges`.
    """
    size = chunk
    while True:
        first_row = max(2, row_count - size + 1)
        header_rows, values, *extras = fetch([f"'{title}'!1:1", f"'{title}'!{first_row}:{max(row_count, 2)}", *extra_ranges])
        header = [str(value).strip() for value in (header_rows[0] if header_rows else [])]
        frame = rows_frame(header, values)
        if "crawl_date" not in header or frame.empty:
            if first_row > 2 and header:
                size = row_count
                continue
            return frame, extras
        dates = pd.to_datetime(frame["crawl_date"], errors="coerce")
        if dates.isna().all():
            return frame, extras
        cutoff = dates.max() - pd.Timedelta(days=days)
        if first_row == 2 or dates.min() < cutoff:
            return frame[dates >= cutoff].reset_index(drop=True), extras
        size *= 2


@dataclass
class Snapshot:
    data: pd.DataFrame
    generated_at: datetime
    stale: bool = False


class GoogleSheetsRepository:
    """
    Google Sheets repository using stale-while-revalidate caching.

    Behaviour:
    1. First request:
       No snapshot exists, so load Google Sheets synchronously.

    2. Fresh snapshot:
       Return cached data immediately.

    3. Expired snapshot:
       Return existing data immediately and refresh Google Sheets
       in a background thread.

    4. Refresh failure:
       Keep serving the last successful snapshot.
    """

    def __init__(self, ttl_seconds: int = 900, initial_load_timeout_seconds: int = 12):
        self.ttl_seconds = ttl_seconds
        self.initial_load_timeout_seconds = initial_load_timeout_seconds

        self._snapshot: Snapshot | None = None
        self._monotonic = 0.0
        self._sheet_id: str | None = None

        self._lock = threading.Lock()
        self._refresh_lock = threading.Lock()
        self._refreshing = False
        self._load_executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="google-sheets-initial-load",
        )
        self._load_future: Future[Snapshot] | None = None

    def _is_fresh(self) -> bool:
        return (
            self._snapshot is not None
            and time.monotonic() - self._monotonic < self.ttl_seconds
        )

    def _load_from_google(self) -> Snapshot:
        service_json = os.environ.get(
            "GOOGLE_SERVICE_ACCOUNT_JSON"
        )
        service_file = os.environ.get(
            "GOOGLE_SERVICE_ACCOUNT_FILE"
        )

        # Render production mode
        if service_json:
            credentials = Credentials.from_service_account_info(
                json.loads(service_json),
                scopes=SCOPES,
            )

        # Local development mode
        elif service_file:
            credentials = Credentials.from_service_account_file(
                service_file,
                scopes=SCOPES,
            )

        else:
            raise ValueError(
                "Google service account credentials not configured"
            )

        client = gspread.authorize(credentials)
        # Opening by id skips a Drive search by name (~2s). The id is remembered
        # after the first open, or can be set with GOOGLE_SHEET_ID.
        sheet_id = os.getenv("GOOGLE_SHEET_ID") or self._sheet_id
        sheet = (
            client.open_by_key(sheet_id)
            if sheet_id
            else client.open(os.getenv("GOOGLE_SHEET_NAME", "Mob Price Monitor"))
        )
        self._sheet_id = sheet.id

        grid = {
            item["properties"]["title"]: item["properties"].get("gridProperties", {})
            for item in sheet.fetch_sheet_metadata().get("sheets", [])
        }
        if "price_daily" not in grid:
            raise DataSourceUnavailable("Google Sheet has no price_daily tab")

        def fetch(ranges):
            response = sheet.values_batch_get(list(ranges))
            return [item.get("values", []) for item in response.get("valueRanges", [])]

        # price_daily (recent rows only) and sku_master come back in one request.
        prices, extras = read_recent_rows(
            fetch,
            "price_daily",
            int(grid["price_daily"].get("rowCount", 2)),
            extra_ranges=("'sku_master'",) if "sku_master" in grid else (),
        )
        master = records_frame(extras[0]) if extras else pd.DataFrame()

        data = (
            enrich_with_sku_master(
                prepare_price_daily_df(prices),
                master,
            )
            if not prices.empty
            else prices
        )

        required_columns = {
            "crawl_date",
            "country",
            "brand",
            "model",
            "memory",
            "platform",
        }
        if data.empty or not required_columns.issubset(data.columns):
            raise DataSourceUnavailable("Google Sheet contains no usable pricing data")

        return Snapshot(
            data=data,
            generated_at=datetime.now(timezone.utc),
            stale=False,
        )

    def _load_initial_snapshot(self) -> Snapshot:
        if self._load_future is None or (
            self._load_future.done() and self._load_future.exception() is not None
        ):
            self._load_future = self._load_executor.submit(self._load_from_google)

        try:
            snapshot = self._load_future.result(
                timeout=self.initial_load_timeout_seconds
            )
        except FutureTimeoutError as exc:
            raise DataSourceUnavailable(
                "Pricing data source timed out during initial load."
            ) from exc

        self._load_future = None
        return snapshot

    def _background_refresh(self) -> None:
        try:
            new_snapshot = self._load_from_google()

            with self._lock:
                self._snapshot = new_snapshot
                self._monotonic = time.monotonic()

        except Exception as exc:
            print("===== GOOGLE SHEET BACKGROUND REFRESH ERROR =====")
            print(type(exc))
            print(repr(exc))
            print("================================================")

        finally:
            with self._refresh_lock:
                self._refreshing = False

    def _start_background_refresh(self) -> None:
        with self._refresh_lock:
            if self._refreshing:
                return

            self._refreshing = True

        thread = threading.Thread(
            target=self._background_refresh,
            name="google-sheets-refresh",
            daemon=True,
        )
        thread.start()

    def peek(self) -> Snapshot | None:
        """The current snapshot without ever waiting for Google Sheets.

        Returns None while there is no data yet and starts the initial load in the
        background, so callers that only enrich their own data (the Product MRP) stay
        fast after a restart instead of blocking on the pricing sheet.
        """
        if self._snapshot is not None:
            return self.get()  # never blocks once a snapshot exists
        if self._lock.acquire(blocking=False):  # else a request is loading it right now
            try:
                if self._snapshot is None and (
                    self._load_future is None
                    or (self._load_future.done() and self._load_future.exception() is not None)
                ):
                    self._load_future = self._load_executor.submit(self._load_from_google)
                    self._load_future.add_done_callback(self._adopt_initial_load)
            finally:
                self._lock.release()
        return None

    def _adopt_initial_load(self, future: Future[Snapshot]) -> None:
        if future.cancelled() or future.exception() is not None:
            print("===== GOOGLE SHEET BACKGROUND LOAD ERROR =====", repr(future.exception()))
            return
        with self._lock:
            if self._snapshot is None:
                self._snapshot = future.result()
                self._monotonic = time.monotonic()

    def get(self) -> Snapshot:
        # Fast path: cached snapshot is still fresh.
        if self._is_fresh():
            return self._snapshot

        # Stale-while-revalidate:
        # If we already have usable data, never block the user while
        # refreshing Google Sheets.
        if self._snapshot is not None:
            stale_snapshot = Snapshot(
                data=self._snapshot.data,
                generated_at=self._snapshot.generated_at,
                stale=True,
            )

            self._start_background_refresh()

            return stale_snapshot

        # Cold start:
        # There is no usable snapshot yet, so the first request must
        # load Google Sheets synchronously.
        with self._lock:
            # Another request may have completed the initial load
            # while this request was waiting for the lock.
            if self._snapshot is not None:
                return self._snapshot

            try:
                self._snapshot = self._load_initial_snapshot()
                self._monotonic = time.monotonic()

            except Exception as exc:
                print("===== GOOGLE SHEET ERROR =====")
                print(type(exc))
                print(repr(exc))
                print("==============================")

                raise DataSourceUnavailable(
                    "Pricing data is temporarily unavailable."
                ) from exc

            return self._snapshot
