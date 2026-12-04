"""Daraz MRP from the Pricing crawl (`price_daily`) for the products on the comparison board.

A price row is linked to a product SKU by the Daraz item id in its product URL (the
weekly Product Master sync stores the SKU's ids in `daraz_product_ids`) and, for SKUs
without ids, by the Pricing product identity (country + brand + standard model +
memory), which uses the same slug as the Product `sku_id`.
"""
from __future__ import annotations

import re
from typing import Any

import pandas as pd

from src.domain.pricing import product_id

DARAZ_ITEM_ID = re.compile(r"[/-]i(\d{5,})(?:-s\d+)?\.html", re.I)


def _item_id(url: Any) -> str:
    match = DARAZ_ITEM_ID.search(str(url or ""))
    return match.group(1) if match else ""


def prepare_mrp_index(prices: pd.DataFrame) -> pd.DataFrame:
    """Daraz rows with an MRP, keyed by Daraz item id and by Pricing product id."""
    columns = ["item_id", "price_product_id", "crawl_date", "mrp"]
    if prices.empty or "original_price" not in prices:
        return pd.DataFrame(columns=columns)
    daraz = prices[
        prices["platform"].astype(str).str.casefold().eq("daraz")
        & pd.to_numeric(prices["original_price"], errors="coerce").gt(0)
        & prices["crawl_date"].notna()
    ]
    if daraz.empty:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame({
        "item_id": daraz["product_url"].map(_item_id),
        "price_product_id": [
            product_id(row.country, row.brand, row.model, row.memory)
            for row in daraz[["country", "brand", "model", "memory"]].itertuples(index=False)
        ],
        "crawl_date": daraz["crawl_date"],
        "mrp": pd.to_numeric(daraz["original_price"], errors="coerce"),
    })


def _ids(value: Any) -> set[str]:
    return {part for part in re.split(r"[,\s]+", str(value or "")) if part}


def product_mrp(index: pd.DataFrame, products: pd.DataFrame, sku_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Map each requested SKU id to its latest Daraz MRP and the crawl date it was seen."""
    if index.empty:
        return {}
    rows = products.set_index("sku_id", drop=False)
    result: dict[str, dict[str, Any]] = {}
    for sku_id in sku_ids:
        if sku_id not in rows.index:
            continue
        row = rows.loc[sku_id]
        ids = _ids(row.get("daraz_product_ids")) | _ids(row.get("product_id"))
        matches = index[index["item_id"].isin(ids)] if ids else index.iloc[0:0]
        if matches.empty:
            matches = index[index["price_product_id"] == sku_id]
        if matches.empty:
            continue
        latest = matches["crawl_date"].max()
        # Several listings of one SKU can show different MRPs; use the typical one.
        mrp = float(matches.loc[matches["crawl_date"] == latest, "mrp"].median())
        result[sku_id] = {"mrp": round(mrp), "asOf": str(latest)}
    return result
