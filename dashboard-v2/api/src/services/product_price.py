"""MRP from the Pricing crawl (`price_daily`) for the products on the comparison board.

Only the SKU's most recent `price_daily` crawl date counts: the Daraz MRP
(`original_price`) of that day, else the same market's PriceOye or Pickaboo MRP of that
day, else no MRP. An older date is never used, so a Daraz listing that stopped working
does not leave an old price behind. Rows are linked to a product
SKU by the Pricing product identity (country + brand + standard model + memory, the same
slug as the Product `sku_id`) or by the Daraz item id in a Daraz product URL (the weekly
Product Master sync stores the SKU's ids in `daraz_product_ids`).
"""
from __future__ import annotations

import re
from typing import Any

import pandas as pd

from src.domain.pricing import product_id

PLATFORM_ORDER = ("daraz", "priceoye", "pickaboo")
DARAZ_ITEM_ID = re.compile(r"[/-]i(\d{5,})(?:-s\d+)?\.html", re.I)


def _item_id(url: Any) -> str:
    match = DARAZ_ITEM_ID.search(str(url or ""))
    return match.group(1) if match else ""


def prepare_mrp_index(prices: pd.DataFrame) -> pd.DataFrame:
    """Crawled rows (with or without an MRP), keyed by Pricing product id and (Daraz only) by item id."""
    columns = ["item_id", "price_product_id", "platform", "crawl_date", "mrp"]
    if prices.empty or "original_price" not in prices:
        return pd.DataFrame(columns=columns)
    rows = prices[prices["crawl_date"].notna()]
    if rows.empty:
        return pd.DataFrame(columns=columns)
    platform = rows["platform"].astype(str).str.strip().str.casefold()
    return pd.DataFrame({
        "item_id": rows["product_url"].map(_item_id).where(platform.eq("daraz"), ""),
        "price_product_id": [
            product_id(row.country, row.brand, row.model, row.memory)
            for row in rows[["country", "brand", "model", "memory"]].itertuples(index=False)
        ],
        "platform": platform,
        "crawl_date": rows["crawl_date"],
        "mrp": pd.to_numeric(rows["original_price"], errors="coerce").where(lambda v: v > 0),
    })


def _ids(value: Any) -> set[str]:
    return {part for part in re.split(r"[,\s]+", str(value or "")) if part}


def product_mrp(index: pd.DataFrame, products: pd.DataFrame, sku_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Map each requested SKU id to its latest MRP, the crawl date and the platform."""
    if index.empty:
        return {}
    rows = products.set_index("sku_id", drop=False)
    result: dict[str, dict[str, Any]] = {}
    for sku_id in sku_ids:
        if sku_id not in rows.index:
            continue
        row = rows.loc[sku_id]
        ids = _ids(row.get("daraz_product_ids")) | _ids(row.get("product_id"))
        by_id = index["item_id"].isin(ids) if ids else False
        matches = index[by_id | (index["price_product_id"] == sku_id)]
        if matches.empty:
            continue
        latest = matches["crawl_date"].max()
        day = matches[(matches["crawl_date"] == latest) & matches["mrp"].notna()]
        for platform in PLATFORM_ORDER:
            mrps = day.loc[day["platform"] == platform, "mrp"]
            if not mrps.empty:
                # Several listings of one SKU can show different MRPs; use the typical one.
                result[sku_id] = {"mrp": round(float(mrps.median())), "asOf": str(latest), "platform": platform}
                break
    return result
