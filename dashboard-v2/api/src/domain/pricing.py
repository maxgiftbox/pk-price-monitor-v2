"""Framework-neutral pricing logic copied from V1 and adapted to typed API output."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any

import pandas as pd

from src.domain.brands import canonical_brand

PRICE_COLUMNS = ["original_price", "product_price", "voucher_amount", "effective_price"]
COMPETITORS = {"priceoye", "pickaboo"}


def _text(value: Any) -> str:
    return "" if pd.isna(value) else str(value).strip()


def normalize_memory(value: Any) -> str:
    value = _text(value)
    if not value:
        return ""
    if value.casefold() in {"n/a", "na", "none", "null"}:
        return "N/A"
    parts = re.findall(r"(\d+(?:\.\d+)?)\s*(tb|gb)?", value, re.I)
    if not parts:
        return value
    output = []
    for number, unit in parts:
        parsed = float(number) * (1024 if unit.casefold() == "tb" else 1)
        output.append(str(int(parsed)) if parsed.is_integer() else str(parsed).rstrip("0").rstrip("."))
    return "/".join(output)


def normalize_url(value: Any) -> str:
    value = _text(value).casefold().split("?", 1)[0].split("#", 1)[0]
    return re.sub(r"^www\.", "", re.sub(r"^https?://", "", value)).rstrip("/")


def _slug(value: Any) -> str:
    ascii_value = unicodedata.normalize("NFKD", _text(value)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"(^-|-$)", "", re.sub(r"[^a-z0-9]+", "-", ascii_value))


def product_id(country: Any, brand: Any, model: Any, memory: Any) -> str:
    """Stable readable identity with a SHA-256 suffix if all identity components are blank."""
    parts = [_slug(country), _slug(brand), _slug(model), _slug(normalize_memory(memory))]
    readable = "-".join(part for part in parts if part)
    if readable:
        return readable
    return "product-" + hashlib.sha256("|||".join(map(_text, (country, brand, model, memory))).encode()).hexdigest()[:16]


def alert_level(gap_pct: Any) -> str | None:
    if pd.isna(gap_pct):
        return None
    value = float(gap_pct)
    if value >= 0.03:
        return "Red"
    if value > 0:
        return "Orange"
    return "Green"


def prepare_price_daily_df(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.copy()
    df.columns = [_text(c) for c in df.columns]
    for col in PRICE_COLUMNS:
        if col in df:
            cleaned = df[col].fillna("").astype(str).str.replace(",", "", regex=False).str.replace(r"[^0-9.\-]", "", regex=True).replace("", pd.NA)
            df[col] = pd.to_numeric(cleaned, errors="coerce")
    for col in ["platform", "country", "brand", "model", "memory", "product_url", "stock_status"]:
        if col not in df:
            df[col] = ""
        df[col] = df[col].fillna("").astype(str).str.strip()
    df["brand"] = df["brand"].map(canonical_brand)
    df["memory"] = df["memory"].apply(normalize_memory)
    df["crawl_date"] = pd.to_datetime(df.get("crawl_date"), errors="coerce").dt.date
    date_text = df["crawl_date"].astype(str)
    time_text = df.get("crawl_time", pd.Series("", index=df.index)).astype(str)
    # crawl_time is a full ISO timestamp: parsing it as such takes milliseconds,
    # where guessing the format of "date + time" row by row took ~2s.
    iso = pd.to_datetime(time_text, errors="coerce", utc=True, format="ISO8601")
    if len(df) and iso.notna().all():
        df["crawl_datetime"] = iso
    else:
        df["crawl_datetime"] = pd.to_datetime(date_text + " " + time_text, errors="coerce")
    return df


def enrich_with_sku_master(df: pd.DataFrame, master: pd.DataFrame) -> pd.DataFrame:
    """Apply V1 primary identity match, then unique platform/country/URL fallback."""
    out = df.copy()
    out["raw_model"], out["raw_memory"] = out["model"], out["memory"]
    out["standard_model"], out["standard_memory"] = "", ""
    if not master.empty:
        right = master.copy()
        for col in ["platform", "country", "brand", "model", "memory", "product_url", "standard_model", "standard_memory"]:
            if col not in right: right[col] = ""
            right[col] = right[col].fillna("").astype(str).str.strip()
        right["brand"] = right["brand"].map(canonical_brand)
        right["memory"] = right["memory"].apply(normalize_memory)
        keys = ["platform", "country", "brand", "model", "memory"]
        for frame in (out, right):
            for key in keys: frame[f"_k_{key}"] = frame[key].str.casefold()
        keycols = [f"_k_{k}" for k in keys]
        lookup = right.drop_duplicates(keycols)[keycols + ["standard_model", "standard_memory"]]
        out = out.merge(lookup, on=keycols, how="left", suffixes=("", "_m"))
        for col in ["standard_model", "standard_memory"]:
            out[col] = out[f"{col}_m"].fillna("").where(out[f"{col}_m"].fillna("").ne(""), out[col])
        missing = out["standard_model"].eq("") | out["standard_memory"].eq("")
        right["_url"] = right["product_url"].apply(normalize_url)
        out["_url"] = out["product_url"].apply(normalize_url)
        urlkeys = ["_k_platform", "_k_country", "_url"]
        unique = right[right["_url"].ne("")].drop_duplicates(urlkeys, keep=False)
        fallback = out.loc[missing, urlkeys].merge(unique[urlkeys + ["standard_model", "standard_memory"]], on=urlkeys, how="left")
        out.loc[missing, ["standard_model", "standard_memory"]] = fallback[["standard_model", "standard_memory"]].fillna("").to_numpy()
    out["model"] = out["standard_model"].where(out["standard_model"].ne(""), out["raw_model"])
    out["memory"] = out["standard_memory"].where(out["standard_memory"].ne(""), out["raw_memory"]).apply(normalize_memory)
    return out


OUT_OF_STOCK_PATTERN = re.compile(r"out[\s_-]*of[\s_-]*stock|sold[\s_-]*out|unavailable", re.I)
IN_STOCK_PATTERN = re.compile(r"^(active|available|in[\s_-]*stock|add to cart|buy now)$", re.I)

# Competitor prices older than this many days are not used for a comparison.
COMPETITOR_LOOKBACK_DAYS = 2

COMPARISON_STATUSES = (
    "comparable",
    "daraz_out_of_stock",
    "competitor_out_of_stock",
    "no_competitor",
)


def stock_state(value: Any) -> str:
    """Normalise the free-text stock column to in_stock / out_of_stock / unknown."""
    text = _text(value)
    if not text:
        return "unknown"
    if OUT_OF_STOCK_PATTERN.search(text):
        return "out_of_stock"
    if IN_STOCK_PATTERN.match(text):
        return "in_stock"
    return "unknown"


DARAZ_ITEM_ID = re.compile(r"[/-]i(\d{5,})(?:-s\d+)?\.html", re.I)
RAM_STORAGE_IN_NAME = re.compile(r"(\d+)\s*GB\s*[/+]\s*(\d+(?:\.\d+)?\s*(?:GB|TB))", re.I)


def daraz_item_id(url: Any) -> str:
    match = DARAZ_ITEM_ID.search(_text(url))
    return match.group(1) if match else ""


def _memory_keys(memory: Any) -> tuple[str, str]:
    """(ram/storage or "", storage) from a memory value such as 8/128, 128GB or 1TB."""
    parts = normalize_memory(memory).split("/")
    storage = parts[-1] if parts and parts[-1] not in {"", "N/A"} else ""
    full = "/".join(parts[-2:]) if len(parts) >= 2 else ""
    return full, storage


def daraz_stock_index(availability: pd.DataFrame | None) -> dict[tuple[str, str, str], str]:
    """Stock per Daraz item and memory version from the Availability snapshot.

    The snapshot has one row per colour. A memory version is in stock when any
    colour can be bought and out of stock only when every colour is unavailable.
    Keys are (country, item id, "full:ram/storage") when the product name states
    the RAM, and (country, item id, "storage:storage") for every row.
    """
    if availability is None or availability.empty or "url_daraz" not in availability:
        return {}
    statuses: dict[tuple[str, str, str], set[str]] = {}
    for row in availability.to_dict("records"):
        item = daraz_item_id(row.get("url_daraz"))
        if not item:
            continue
        country = _text(row.get("venture")).casefold()
        status = _text(row.get("availability_status")).casefold()
        named = RAM_STORAGE_IN_NAME.search(_text(row.get("short_item_eng_name")))
        full = _memory_keys(f"{named.group(1)}/{named.group(2)}")[0] if named else ""
        storage = _memory_keys(row.get("memory"))[1] or (full.split("/")[-1] if full else "")
        for kind, value in (("full", full), ("storage", storage)):
            if value:
                statuses.setdefault((country, item, f"{kind}:{value}"), set()).add(status)
    index: dict[tuple[str, str, str], str] = {}
    for key, values in statuses.items():
        if "available" in values:
            index[key] = "in_stock"
        elif values <= {"unavailable"}:
            index[key] = "out_of_stock"
        else:
            index[key] = "unknown"
    return index


def daraz_stock(index: dict[tuple[str, str, str], str], country: Any, url: Any, memory: Any) -> str:
    """Daraz stock for one price row, or "unknown" when Availability has no match.

    The stock column that the price crawl writes for Daraz only covers the colour
    the product link opens on, so it is not used.
    """
    item = daraz_item_id(url)
    if not item or not index:
        return "unknown"
    country = _text(country).casefold()
    full, storage = _memory_keys(memory)
    if full and (country, item, f"full:{full}") in index:
        return index[(country, item, f"full:{full}")]
    if full and any(k[0] == country and k[1] == item and k[2].startswith("full:") for k in index):
        return "unknown"  # the item lists other RAM versions; do not borrow their stock
    return index.get((country, item, f"storage:{storage}"), "unknown")


def comparison_status(daraz_stock: Any, competitor_stock: Any, competitor_price: Any) -> str:
    # Large gaps are kept: Daraz selling at MRP while the competitor discounts is a real gap.
    if daraz_stock == "out_of_stock":
        return "daraz_out_of_stock"
    if pd.isna(competitor_price):
        return "no_competitor"
    if competitor_stock == "out_of_stock":
        return "competitor_out_of_stock"
    return "comparable"


def calculate_gap_table(df: pd.DataFrame, availability: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per Daraz product, day and competitor.

    Gap % is measured against the competitor price ("Daraz is x% dearer than
    the competitor"). Only in-stock, same-SKU matches within the review limit
    get an alert; every other row carries the reason in comparison_status.
    Daraz stock comes from the Availability snapshot (see daraz_stock).
    """
    if df.empty:
        return pd.DataFrame()

    work = df.copy()
    work["_platform"] = work["platform"].str.casefold()
    work["_stock"] = work.get("stock_status", pd.Series("", index=work.index)).apply(stock_state)
    work["_day"] = pd.to_datetime(work["crawl_date"], errors="coerce")
    work = work[work["_day"].notna()]

    identity = ["crawl_date", "country", "brand", "model", "memory", "_platform"]
    priced = (
        work[work["effective_price"].notna()]
        .sort_values("crawl_datetime", ascending=False)
        .drop_duplicates(identity)
    )

    product = ["country", "brand", "model", "memory"]

    daraz = priced[priced["_platform"].eq("daraz")].rename(columns={
        "effective_price": "daraz_price",
        "original_price": "mrp",
        "product_url": "daraz_url",
    })[["crawl_date", "_day", *product, "daraz_price", "mrp", "daraz_url"]]
    stock_index = daraz_stock_index(availability)
    daraz["daraz_stock"] = [
        daraz_stock(stock_index, country, url, memory)
        for country, url, memory in zip(daraz["country"], daraz["daraz_url"], daraz["memory"])
    ]

    comp = priced[priced["_platform"].isin(COMPETITORS)].rename(columns={
        "effective_price": "competitor_price",
        "product_url": "competitor_url",
        "_platform": "competitor_platform",
        "_stock": "competitor_stock",
    })
    comp = comp.assign(competitor_day=comp["_day"])[
        ["_day", "competitor_day", *product, "competitor_platform", "competitor_price", "competitor_url", "competitor_stock"]
    ]

    # Use the latest competitor price from the same day or up to
    # COMPETITOR_LOOKBACK_DAYS before it, separately for each competitor.
    daraz = daraz.sort_values("_day", kind="stable")
    merged = []
    for platform, group in comp.groupby("competitor_platform"):
        matched = pd.merge_asof(
            daraz,
            group.sort_values("_day", kind="stable"),
            on="_day",
            by=product,
            direction="backward",
            tolerance=pd.Timedelta(days=COMPETITOR_LOOKBACK_DAYS),
        )
        merged.append(matched[matched["competitor_price"].notna()])
    matched = pd.concat(merged, ignore_index=True) if merged else daraz.iloc[0:0]
    unmatched_keys = matched[["crawl_date", *product]].drop_duplicates()
    unmatched = daraz.merge(unmatched_keys, on=["crawl_date", *product], how="left", indicator=True)
    unmatched = unmatched[unmatched["_merge"].eq("left_only")].drop(columns="_merge")
    gap = pd.concat([matched, unmatched], ignore_index=True)
    for column in ["competitor_platform", "competitor_url", "competitor_stock", "competitor_day"]:
        if column not in gap:
            gap[column] = pd.NA
    gap["competitor_price"] = pd.to_numeric(gap.get("competitor_price"), errors="coerce")
    gap["competitor_date"] = pd.to_datetime(gap["competitor_day"], errors="coerce").dt.date
    gap = gap.drop(columns=["_day", "competitor_day"])

    gap["gap_amount"] = gap["daraz_price"] - gap["competitor_price"]
    gap["gap_pct"] = (gap["gap_amount"] / gap["competitor_price"]).where(gap["competitor_price"].gt(0))
    gap["discount_pct"] = (1 - gap["daraz_price"] / gap["mrp"]).where(gap["mrp"].gt(0))

    gap["comparison_status"] = [
        comparison_status(d, c, price)
        for d, c, price in zip(gap["daraz_stock"], gap["competitor_stock"], gap["competitor_price"])
    ]
    gap["alert"] = [
        alert_level(pct) if status == "comparable" else None
        for status, pct in zip(gap["comparison_status"], gap["gap_pct"])
    ]
    gap["product_id"] = [
        product_id(*values) for values in zip(gap["country"], gap["brand"], gap["model"], gap["memory"])
    ]
    return gap.sort_values(["crawl_date", *product], ascending=[False, True, True, True, True], kind="stable").reset_index(drop=True)
