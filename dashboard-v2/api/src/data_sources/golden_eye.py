"""Golden Eye data: viral videos, their breakdowns and the findings, from one Google Sheet."""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any

import gspread
from google.oauth2.service_account import Credentials

from src.data_sources.google_sheets import (
    SCOPES,
    DataSourceUnavailable,
    GoogleSheetsRepository,
    Snapshot,
)

logger = logging.getLogger(__name__)

TABS = ("videos", "breakdowns", "insights")
REQUIRED = {
    "videos": {"url", "account", "published", "group", "type", "title", "views", "times_usual"},
    "breakdowns": {"video_id", "product_short", "why"},
    "insights": {"order", "finding", "status", "evidence"},
}
NUMBERS = {
    "duration_s", "views", "account_usual_views", "times_usual", "likes", "comments", "shares",
    "saves", "share_rate", "account_usual_share_rate", "order",
}
VIDEO_URL = re.compile(r"^https://www\.tiktok\.com/@[\w.]+/video/(\d{15,20})$")


def _number(value: Any) -> float | None:
    try:
        return float(str(value).replace(",", ""))
    except ValueError:
        return None


def to_records(tab: str, values: list[list]) -> list[dict[str, Any]]:
    """A header row plus data rows -> dicts. Blank cells become None."""
    head = [str(cell or "").strip() for cell in values[0]] if values else []
    missing = REQUIRED[tab] - set(head)
    if missing:
        raise ValueError(f"Golden Eye tab '{tab}' is missing columns: {', '.join(sorted(missing))}")
    records = []
    for row in values[1:]:
        cells = list(row) + [None] * (len(head) - len(row))
        record: dict[str, Any] = {}
        for name, cell in zip(head, cells):
            if not name:
                continue
            text = "" if cell is None else str(cell).strip()
            record[name] = None if text == "" else _number(text) if name in NUMBERS else text
        if any(value is not None for value in record.values()):
            records.append(record)
    return records


def build_payload(tables: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    breakdowns = {row["video_id"]: row for row in tables["breakdowns"] if row.get("video_id")}
    videos, skipped = [], 0
    for row in tables["videos"]:
        match = VIDEO_URL.match(row.get("url") or "")
        if match is None or row.get("views") is None:
            skipped += 1
            continue
        # The id comes from the link, because Sheets rounds a 19-digit number.
        videos.append({**row, "video_id": match[1], "breakdown": breakdowns.get(match[1])})
    if not videos:
        raise ValueError("Golden Eye tab 'videos' has no usable rows")
    if skipped:
        logger.warning("Golden Eye skipped %s video rows without a valid link or view count", skipped)
    insights = sorted(tables["insights"], key=lambda row: row.get("order") or 99)
    return {"videos": videos, "insights": insights, "skippedRows": skipped}


class GoldenEyeRepository(GoogleSheetsRepository):
    """Read-only. Snapshot.data is the response payload, not a data frame."""

    def _load_from_google(self) -> Snapshot:
        sheet_id = os.getenv("GOLDEN_EYE_GOOGLE_SHEET_ID", "").strip()
        service_json = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")
        service_file = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE")
        if not sheet_id or not (service_json or service_file):
            raise DataSourceUnavailable("Golden Eye sheet is not configured")
        credentials = (
            Credentials.from_service_account_info(json.loads(service_json), scopes=SCOPES)
            if service_json
            else Credentials.from_service_account_file(service_file, scopes=SCOPES)
        )
        sheet = gspread.authorize(credentials).open_by_key(sheet_id)
        response = sheet.values_batch_get(
            [f"'{tab}'" for tab in TABS], params={"valueRenderOption": "UNFORMATTED_VALUE"}
        )
        ranges = [item.get("values", []) for item in response.get("valueRanges", [])]
        tables = {tab: to_records(tab, values) for tab, values in zip(TABS, ranges, strict=True)}
        return Snapshot(data=build_payload(tables), generated_at=datetime.now(timezone.utc))
