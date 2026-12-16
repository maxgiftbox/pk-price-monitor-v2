"""Product Map: Daraz smartphones of the latest crawl day, placed by MRP tier.

Rules agreed with the business owner:
- Only Daraz rows of the latest Daraz crawl date, per market (PK / BD), no FX conversion.
- Only phones: tablets, laptops and accessories are dropped by a keyword rule on the
  model name (sku_master has no category column yet).
- MRP = Daraz `original_price`.
- If Daraz has no MRP that day, the same SKU's MRP on the market's comparison platform
  of the same day is used: PriceOye for PK, Pickaboo for BD.
- If neither has one, the SKU's latest Daraz MRP of the previous LOOKBACK_DAYS days.
- Otherwise the SKU is left out and counted in `missing`.

A SKU is the Pricing product identity (market + brand + sku_master standard model +
memory), so a Daraz listing and its PriceOye / Pickaboo listing match even when the
shops write the name differently.
"""
from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

import pandas as pd

from src.domain.brands import brand_key
from src.domain.pricing import product_id

LOOKBACK_DAYS = 7
FALLBACK_PLATFORM = {"pk": "priceoye", "bd": "pickaboo"}
NON_PHONE = re.compile(
    r"\b(?:pad|tab|megapad|xpad|ipad|macbook|adapter|charger|magsafe|watch|buds|band)\b",
    re.I,
)


def _int(value: Any) -> int | None:
    return None if pd.isna(value) else int(value)


def _prepare(prices: pd.DataFrame) -> pd.DataFrame:
    df = prices[prices["crawl_date"].notna()].copy()
    df["pm_platform"] = df["platform"].astype(str).str.strip().str.casefold()
    df["pm_country"] = df["country"].astype(str).str.strip().str.casefold()
    df["pm_mrp"] = pd.to_numeric(df.get("original_price"), errors="coerce").where(lambda v: v > 0)
    df["pm_sp"] = pd.to_numeric(df.get("product_price"), errors="coerce").where(lambda v: v > 0)
    df["pm_key"] = [
        product_id(r.country, r.brand, r.model, r.memory)
        for r in df[["country", "brand", "model", "memory"]].itertuples(index=False)
    ]
    return df


def build_product_map(prices: pd.DataFrame, lookback_days: int = LOOKBACK_DAYS) -> dict[str, Any]:
    empty = {"date": None, "rows": [], "missing": [], "lookbackDays": lookback_days}
    if prices is None or prices.empty or "original_price" not in prices:
        return empty
    df = _prepare(prices)
    daraz = df[df["pm_platform"].eq("daraz")]
    if daraz.empty:
        return empty
    day = max(daraz["crawl_date"])
    today = df[df["crawl_date"].eq(day)]

    fallback = (
        today[today["pm_platform"].isin(FALLBACK_PLATFORM.values()) & today["pm_mrp"].notna()]
        .groupby(["pm_platform", "pm_key"])["pm_mrp"]
        .first()
    )
    start = day - timedelta(days=lookback_days)
    history = daraz[(daraz["crawl_date"] < day) & (daraz["crawl_date"] >= start) & daraz["pm_mrp"].notna()]
    sort_cols = ["crawl_date"] + (["crawl_datetime"] if "crawl_datetime" in history else [])
    last = history.sort_values(sort_cols).groupby(["pm_country", "pm_key"]).tail(1).set_index(["pm_country", "pm_key"])

    rows: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    listings = today[today["pm_platform"].eq("daraz")].sort_values("pm_mrp", na_position="last")
    for r in listings.itertuples():
        if NON_PHONE.search(str(r.model)) or (r.pm_country, r.pm_key) in seen:
            continue
        seen.add((r.pm_country, r.pm_key))
        market = r.pm_country.upper()
        mrp, source, as_of = r.pm_mrp, "daraz", day
        if pd.isna(mrp):
            alt = fallback.get((FALLBACK_PLATFORM.get(r.pm_country), r.pm_key))
            if alt is not None and not pd.isna(alt):
                mrp, source = alt, FALLBACK_PLATFORM[r.pm_country]
        if pd.isna(mrp) and (r.pm_country, r.pm_key) in last.index:
            old = last.loc[(r.pm_country, r.pm_key)]
            mrp, source, as_of = old["pm_mrp"], "daraz_history", old["crawl_date"]
        item = {"market": market, "brand": brand_key(r.brand), "model": str(r.model), "memory": str(r.memory)}
        if pd.isna(mrp):
            missing.append(item)
            continue
        rows.append({**item, "mrp": int(mrp), "price": _int(r.pm_sp), "source": source, "asOf": str(as_of)})
    rows.sort(key=lambda x: (x["market"], x["brand"], x["mrp"]))
    return {"date": str(day), "rows": rows, "missing": missing, "lookbackDays": lookback_days}
