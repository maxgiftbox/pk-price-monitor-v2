from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
import threading
from typing import Any

import pandas as pd

from src.domain.pricing import COMPETITOR_LOOKBACK_DAYS, calculate_gap_table, daraz_stock, daraz_stock_index, stock_state


SORTS = {
    "date": "crawl_date",
    "country": "country",
    "brand": "brand",
    "sku": "model",
    "memory": "memory",
    "mrp": "mrp",
    "discountPct": "discount_pct",
    "darazPrice": "daraz_price",
    "competitorPlatform": "competitor_platform",
    "competitorPrice": "competitor_price",
    "gapAmount": "gap_amount",
    "gapPct": "gap_pct",
    "alert": "alert",
    "comparisonStatus": "comparison_status",
}


# ============================================================
# Gap table cache
#
# calculate_gap_table(snapshot.data) is relatively expensive.
# The same snapshot can be requested multiple times by
# Today Action SKU and Price Gap Analysis.
#
# Cache the calculated gap table and only rebuild it when
# snapshot.generated_at changes.
# ============================================================

_gap_cache_key = None
_gap_cache_frame = None
_gap_cache_lock = threading.Lock()

GAP_WINDOW_DAYS = 7
TREND_WINDOW_DAYS = 14
# Today Action and Price Gap Analysis show each country's latest crawl day only
# (today, or the day before while today's crawl has not synced). The gap table
# still reads a few days back so a competitor price up to COMPETITOR_LOOKBACK_DAYS
# older can be used, plus one day in case a country is a day behind.
GAP_INPUT_DAYS = COMPETITOR_LOOKBACK_DAYS + 2


def latest_day_per_country(frame):
    """Only the rows on each country's newest crawl_date."""
    if frame.empty or "crawl_date" not in frame or "country" not in frame:
        return frame
    dates = pd.to_datetime(frame["crawl_date"], errors="coerce")
    latest = dates.groupby(frame["country"]).transform("max")
    return frame[dates.eq(latest)]


def _apply_date_window(
    df,
    params,
    default_days=GAP_WINDOW_DAYS,
    max_days=None,
):
    """Apply an explicit date range or a bounded window ending at latest data."""
    if "crawl_date" not in df or df.empty:
        return df

    dates = pd.to_datetime(df["crawl_date"], errors="coerce")
    latest_date = dates.max()
    if pd.isna(latest_date):
        return df.iloc[0:0]

    end = pd.Timestamp(params["date_to"]) if params.get("date_to") else latest_date
    start = (
        pd.Timestamp(params["date_from"])
        if params.get("date_from")
        else end - timedelta(days=default_days - 1)
    )
    if max_days is not None:
        start = max(start, end - timedelta(days=max_days - 1))

    df = df[(dates >= start) & (dates <= end)]

    return df


def _availability_data(availability):
    """The Availability rows, or None while that snapshot is not loaded yet."""
    return None if availability is None else availability.data


def _availability_stamp(availability):
    return None if availability is None else availability.generated_at


def _get_gap_frame(snapshot, availability=None):
    global _gap_cache_key, _gap_cache_frame

    cache_key = (snapshot.generated_at, _availability_stamp(availability))

    if _gap_cache_frame is None or _gap_cache_key != cache_key:
        with _gap_cache_lock:
            if _gap_cache_frame is None or _gap_cache_key != cache_key:
                recent_data = _apply_date_window(
                    snapshot.data,
                    {},
                    default_days=GAP_INPUT_DAYS,
                    max_days=GAP_INPUT_DAYS,
                )
                _gap_cache_frame = latest_day_per_country(
                    calculate_gap_table(recent_data, _availability_data(availability))
                )
                _gap_cache_key = cache_key

    # Return a shallow copy so filtering/pagination in gap()
    # does not mutate the cached DataFrame itself.
    return _gap_cache_frame.copy(deep=False)


def _filter(df, column, values):
    return df[df[column].isin(values)] if values and column in df else df


def _search_words(value):
    """Lower-case words; "S26+" reads as "S26 plus" and "8GB/256GB" as "8/256"."""
    text = str(value or "").casefold().replace("+", " plus ")
    text = re.sub(r"(\d)\s*gb\b", r"\1", text)
    return re.findall(r"[^\W_]+(?:/[^\W_]*)*", text)


def product_matches(search, brand, model, memory):
    """True when every typed word is found in the product.

    Case, order, spaces and hyphens do not matter: "note14", "NOTE-14" and
    "14 note" all find "Redmi Note 14". A word may be part of a name word
    ("sung"), but one that spans several must start where a word starts, so
    "y17" does not find "Galaxy 17". Memory is only searched by words with a
    slash ("8/256"), so "12" finds iPhone 12 and not every 12 GB phone.
    """
    words = _search_words(f"{brand or ''} {model or ''}")
    joined = ["".join(words[index:]) for index in range(len(words))]
    memory_text = "".join(_search_words(memory))

    def found(term):
        if "/" in term and memory_text.startswith(term):
            return True
        return any(term in word for word in words) or any(text.startswith(term) for text in joined)

    return all(found(term) for term in _search_words(search))


def _search(df, search):
    if not _search_words(search) or df.empty:
        return df
    return df[[
        product_matches(search, brand, model, memory)
        for brand, model, memory in zip(df["brand"], df["model"], df["memory"])
    ]]


def meta(snapshot):
    dates = (
        pd.to_datetime(
            snapshot.data.get("crawl_date"),
            errors="coerce",
        ).dropna()
        if "crawl_date" in snapshot.data
        else pd.Series(dtype="datetime64[ns]")
    )

    return {
        "dataAsOf": (
            dates.max().date().isoformat()
            if not dates.empty
            else None
        ),
        "cacheGeneratedAt": snapshot.generated_at.isoformat(),
        "stale": snapshot.stale,
    }


def filters(
    snapshot,
    country=None,
    brand=None,
    sku=None,
    memory=None,
    date_from=None,
    date_to=None,
):
    base = snapshot.data

    if date_from:
        base = base[
            pd.to_datetime(base.crawl_date)
            >= pd.Timestamp(date_from)
        ]

    if date_to:
        base = base[
            pd.to_datetime(base.crawl_date)
            <= pd.Timestamp(date_to)
        ]

    countries = sorted(
        base.country.dropna().unique().tolist()
    )

    by_country = _filter(
        base,
        "country",
        country,
    )

    brands = sorted(
        by_country.brand.dropna().unique().tolist()
    )

    by_brand = _filter(
        by_country,
        "brand",
        brand,
    )

    skus = sorted(
        by_brand.model.dropna().unique().tolist()
    )

    by_sku = _filter(
        by_brand,
        "model",
        sku,
    )

    memories = sorted(
        by_sku.memory.dropna().unique().tolist()
    )

    dates = pd.to_datetime(
        base.crawl_date,
        errors="coerce",
    ).dropna()

    competitors = sorted(
        p
        for p in base.platform.str.casefold().unique()
        if p in {"priceoye", "pickaboo"}
    )

    return {
        "options": {
            "countries": countries,
            "brands": brands,
            "skus": skus,
            "memories": memories,
            "dateRange": {
                "min": (
                    dates.min().date().isoformat()
                    if not dates.empty
                    else None
                ),
                "max": (
                    dates.max().date().isoformat()
                    if not dates.empty
                    else None
                ),
            },
            "competitors": competitors,
        },
        "meta": meta(snapshot),
    }


def gap(snapshot, params, availability=None):
    # Use cached calculated gap table instead of recalculating
    # calculate_gap_table(snapshot.data) for every request.
    frame = _get_gap_frame(snapshot, availability)

    for col, key in [
        ("country", "country"),
        ("brand", "brand"),
        ("model", "sku"),
        ("memory", "memory"),
        ("competitor_platform", "competitor"),
        ("alert", "alert"),
    ]:
        if params.get(key):
            frame = frame[
                frame[col].isin(params[key])
            ]

    frame = _search(frame, params.get("search"))

    sort_column = SORTS.get(params.get("sort"))
    if sort_column and sort_column in frame:
        frame = frame.sort_values(
            sort_column,
            ascending=params.get("direction") == "asc",
            kind="stable",
        )
    elif "crawl_date" in frame:
        frame = frame.sort_values("crawl_date", ascending=False, kind="stable")

    page = params.get("page", 1)
    size = params.get("page_size", 50)

    total = len(frame)

    frame = frame.iloc[
        (page - 1) * size : page * size
    ]

    def nullable(value):
        if pd.isna(value):
            return None

        if hasattr(value, "item"):
            return value.item()

        return value

    rows = []

    for _, r in frame.iterrows():
        rows.append(
            {
                "productId": nullable(
                    r.get("product_id")
                ),

                "date": nullable(
                    r.get("crawl_date")
                ),

                "country": nullable(
                    r.get("country")
                ),

                "brand": nullable(
                    r.get("brand")
                ),

                "sku": nullable(
                    r.get("model")
                ),

                "memory": nullable(
                    r.get("memory")
                ),

                # MRP
                "mrp": nullable(
                    r.get("mrp")
                ),

                # Discount %
                "discountPct": nullable(
                    r.get("discount_pct")
                ),

                # Daraz
                "darazPrice": nullable(
                    r.get("daraz_price")
                ),

                "darazUrl": nullable(
                    r.get("daraz_url")
                ),

                # Competitor
                "competitorPlatform": nullable(
                    r.get("competitor_platform")
                ),

                "competitorPrice": nullable(
                    r.get("competitor_price")
                ),

                "competitorUrl": nullable(
                    r.get("competitor_url")
                ),

                # Gap
                "gapAmount": nullable(
                    r.get("gap_amount")
                ),

                "gapPct": nullable(
                    r.get("gap_pct")
                ),

                "alert": nullable(
                    r.get("alert")
                ),

                # Why a row has or lacks an alert, and how fresh the
                # competitor price is (it can be up to two days older).
                "comparisonStatus": nullable(
                    r.get("comparison_status")
                ),

                "competitorDate": nullable(
                    r.get("competitor_date")
                ),

                "darazStock": nullable(
                    r.get("daraz_stock")
                ),

                "competitorStock": nullable(
                    r.get("competitor_stock")
                ),
            }
        )

    return {
        "rows": rows,

        "pagination": {
            "page": page,
            "pageSize": size,
            "total": total,
            "totalPages": max(
                1,
                (total + size - 1) // size,
            ),
        },

        "meta": meta(snapshot),
    }


def trend(snapshot, params, availability=None):
    df = snapshot.data
    stock_index = daraz_stock_index(_availability_data(availability))
    price_column = (
        "product_price" if "product_price" in df else "effective_price"
    )

    # filter
    for col, key in [
        ("country", "country"),
        ("brand", "brand"),
        ("model", "sku"),
        ("memory", "memory"),
    ]:
        values = params.get(key)

        if values and col in df:
            df = df[
                df[col].isin(values)
            ]

    # platform filter
    if params.get("platform"):
        df = df[
            df["platform"].str.casefold().isin(
                [value.casefold() for value in params["platform"]]
            )
        ]

    df = _apply_date_window(
        df,
        params,
        default_days=TREND_WINDOW_DAYS,
        max_days=TREND_WINDOW_DAYS,
    )

    # Multiple crawls can exist for the same product/platform/day. The chart
    # needs only the latest observation, not every raw crawl.
    identity = [
        "crawl_date",
        "country",
        "brand",
        "platform",
        "model",
        "memory",
    ]
    if "crawl_datetime" in df:
        df = (
            df.sort_values("crawl_datetime", ascending=False)
            .drop_duplicates(identity)
        )

    result = []

    for _, r in df.iterrows():
        price = r.get(price_column)

        # Skip rows without a valid price
        if pd.isna(price):
            continue

        crawl_date = r.get("crawl_date")

        if pd.isna(crawl_date):
            continue

        result.append(
            {
                "date": (
                    crawl_date.isoformat()
                    if hasattr(crawl_date, "isoformat")
                    else str(crawl_date)
                ),
                "country": r.get("country"),
                "brand": r.get("brand"),
                "platform": str(
                    r.get("platform")
                ).lower(),
                "sku": r.get("model"),
                "memory": r.get("memory"),
                "price": float(price),
                # The comparable price index uses the same price as the gap
                # table (after vouchers) and skips out-of-stock listings.
                "effectivePrice": (
                    None
                    if pd.isna(r.get("effective_price", float("nan")))
                    else float(r.get("effective_price"))
                ),
                # Daraz stock from Availability (all colours); competitors
                # from their own crawl.
                "outOfStock": (
                    daraz_stock(stock_index, r.get("country"), r.get("product_url"), r.get("memory"))
                    if str(r.get("platform")).lower() == "daraz"
                    else stock_state(r.get("stock_status"))
                ) == "out_of_stock",
            }
        )

    return {
        "rows": result,
        "total": len(result),
        "meta": meta(snapshot),
    }
