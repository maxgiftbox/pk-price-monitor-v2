"""Excel export of the sheet rows that match the Review explorer filters."""
from __future__ import annotations

import io
from typing import Any

import pandas as pd
import xlsxwriter

from src.domain.consumer_voice import prepare_reviews
from src.services.consumer_voice import _filter

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

NUMBER_COLUMNS = {"rating", "product_rating", "seller_rating", "logistics_rating", "upvotes", "downvotes", "image_count"}
WIDTHS = {"standard_product_name": 36, "review_content": 60, "sales_order_id": 20, "review_id": 20}


def matching_rows(raw: pd.DataFrame, params: dict[str, Any]) -> pd.DataFrame:
    """The untouched sheet rows, every column, chosen by the filters the page uses."""
    raw = raw.drop_duplicates()
    matching = _filter(prepare_reviews(raw), params).sort_values("created_at", ascending=False)
    return raw.loc[matching.index]


def export_workbook(raw: pd.DataFrame, params: dict[str, Any]) -> bytes:
    rows = matching_rows(raw, params)
    output = io.BytesIO()
    # Review text is written by customers: never let Excel read it as a formula.
    options = {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}
    with xlsxwriter.Workbook(output, options) as book:
        sheet = book.add_worksheet("Consumer_voice_dump")
        header = book.add_format({"bold": True, "bg_color": "#EDF4FC"})
        for position, title in enumerate(rows.columns):
            sheet.set_column(position, position, WIDTHS.get(title, 15))
            sheet.write_string(0, position, title, header)
            numbers = pd.to_numeric(rows[title], errors="coerce") if title in NUMBER_COLUMNS else None
            for row, value in enumerate(rows[title], start=1):
                if value == "":
                    continue
                if numbers is not None and pd.notna(numbers.iloc[row - 1]):
                    sheet.write_number(row, position, numbers.iloc[row - 1])
                else:  # IDs stay text: Excel rounds numbers longer than 15 digits.
                    sheet.write_string(row, position, value)
        sheet.freeze_panes(1, 0)
        sheet.autofilter(0, 0, len(rows), len(rows.columns) - 1)
    return output.getvalue()
