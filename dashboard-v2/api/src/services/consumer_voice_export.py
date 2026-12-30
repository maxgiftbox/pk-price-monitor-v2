"""Excel export of the reviews that match the Review explorer filters."""
from __future__ import annotations

import io
from typing import Any

import pandas as pd
import xlsxwriter

from src.services.consumer_voice import _filter

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# (header, column in the prepared data, width). Review, order and buyer IDs are
# not in the prepared data at all; comment_id is how a review is looked up.
COLUMNS = [
    ("comment_id", "comment_id", 12),
    ("venture", "venture", 8),
    ("create_date", "created_at", 12),
    ("product_id", "product_id", 14),
    ("standard_product_name", "product_name", 36),
    ("brand", "brand", 12),
    ("type", "type", 12),
    ("review_status", "review_status", 13),
    ("rating", "rating", 8),
    ("product_rating", "product_rating", 14),
    ("seller_rating", "seller_rating", 13),
    ("logistics_rating", "logistics_rating", 15),
    ("review_content", "review_content", 60),
    ("sentiment", "sentiment", 11),
    ("upvotes", "upvotes", 9),
    ("downvotes", "downvotes", 10),
    *[(f"image_{index}", f"image_{index}", 20) for index in range(1, 7)],
    ("image_count", "image_count", 12),
]


def export_workbook(data: pd.DataFrame, params: dict[str, Any]) -> bytes:
    frame = _filter(data, params).sort_values("created_at", ascending=False)
    columns = [column for column in COLUMNS if column[1] in frame.columns]
    output = io.BytesIO()
    # Review text is written by customers: never let Excel read it as a formula.
    options = {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}
    with xlsxwriter.Workbook(output, options) as book:
        sheet = book.add_worksheet("Consumer Voice")
        header = book.add_format({"bold": True, "bg_color": "#EDF4FC"})
        day = book.add_format({"num_format": "yyyy-mm-dd"})
        for position, (title, column, width) in enumerate(columns):
            sheet.set_column(position, position, width)
            sheet.write_string(0, position, title, header)
            for row, value in enumerate(frame[column], start=1):
                if pd.isna(value) or value == "":
                    continue
                if column == "created_at":
                    sheet.write_datetime(row, position, value.to_pydatetime(), day)
                elif isinstance(value, str):
                    sheet.write_string(row, position, value)
                else:
                    sheet.write_number(row, position, value)
        sheet.freeze_panes(1, 1)
        sheet.autofilter(0, 0, len(frame), len(columns) - 1)
    return output.getvalue()
