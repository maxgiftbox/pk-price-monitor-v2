"""Consumer Voice metrics for the products on the Product comparison board.

Reviews are linked to a product SKU by Daraz product id (the weekly Product Master
sync stores them in `daraz_product_ids`) and, for catalog rows without ids, by the
review's "model memory" product name. When a SKU has no reviews of its own, the
metrics fall back to every variant of the same model in the same market.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

import pandas as pd

from src.domain.product import normalize_memory

# Consumer Voice topics that describe the phone itself, mapped to comparison groups.
TOPIC_GROUPS = {
    "Performance & processor": "performance",
    "Software & UI": "performance",
    "Storage & memory": "performance",
    "Camera quality": "camera",
    "Battery life": "battery",
    "Charging & adapter": "battery",
    "Display & touch": "display",
    "Build & design": "design",
    "Audio & speaker": "design",
    "Price & value": "commercial",
}
BRAND_WORDS = {
    "apple", "honor", "infinix", "itel", "nubia", "oppo", "realme", "samsung",
    "tecno", "vivo", "xiaomi", "zte",
}
NOISE_WORDS = {"galaxy", "mi", "5g", "4g"}
MEMORY_TAIL = re.compile(r"\s*\(?((?<![a-z\d])\d+(?:\.\d+)?\s*(?:gb|tb)?\s*[/+]\s*\d+(?:\.\d+)?\s*(?:gb|tb)?|\d+\s*(?:gb|tb))\)?\s*$", re.I)
RECENT_DAYS = 90
MIN_TOPIC_MENTIONS = 2


def _model_key(name: str) -> str:
    # "5G+" is a network label, not the "Plus" model ("Infinix HOT 70 Pro 5G+").
    text = re.sub(r"\b([45]g)\+", r"\1 ", str(name).casefold()).replace("+", " plus ")
    words = re.sub(r"[^a-z0-9]+", " ", text).split()
    # Spacing differs between sources ("GT7" / "GT 7", "Reno 15F" / "Reno 15 F"),
    # and "Galaxy", "MI" and network suffixes are often left out.
    return "".join(word for word in words if word not in BRAND_WORDS | NOISE_WORDS)


def _split_name(name: str) -> tuple[str, str]:
    """'Realme Note 70 4/128' -> ('note 70', '4/128')."""
    match = MEMORY_TAIL.search(str(name))
    if not match:
        return _model_key(name), ""
    return _model_key(name[:match.start()]), normalize_memory(match.group(1))


def _ids(value: Any) -> set[str]:
    return {part for part in re.split(r"[,\s]+", str(value or "")) if part}


def prepare_review_index(reviews: pd.DataFrame) -> pd.DataFrame:
    """Consumer reviews (no seller replies) with keys used to link them to SKUs."""
    frame = reviews[~reviews["is_seller_reply"]].copy()
    frame["venture"] = frame["venture"].astype(str).str.upper()
    frame["product_id"] = frame["product_id"].astype(str)
    split = frame["product_name"].map(_split_name)
    frame["model_key"] = split.map(lambda item: item[0])
    frame["memory_key"] = split.map(lambda item: item[1])
    return frame


def _metrics(frame: pd.DataFrame, latest: pd.Timestamp | None) -> dict[str, Any]:
    rated = frame[frame["rating_valid"]]
    recent = frame
    if latest is not None and pd.notna(latest):
        recent = frame[frame["created_at"] >= latest - pd.Timedelta(days=RECENT_DAYS)]
    alerts = recent[
        recent["rating_valid"] & ((recent["rating"] <= 2) | recent["sensitive_terms"].map(bool))
    ]

    counts: Counter[tuple[str, str]] = Counter(
        signal for signals in frame["topic_signals"] for signal in signals
    )
    topics = []
    for label in dict.fromkeys(label for label, _ in counts):
        positive, negative = counts[(label, "positive")], counts[(label, "negative")]
        mentions = positive + negative + counts[(label, "neutral")]
        topics.append({
            "label": label,
            "groupId": TOPIC_GROUPS.get(label),
            "mentions": mentions,
            "positive": positive,
            "negative": negative,
        })
    topics.sort(key=lambda topic: (-topic["mentions"], topic["label"]))

    product_topics = [topic for topic in topics if topic["groupId"]]
    praised = [t for t in product_topics if t["positive"] >= MIN_TOPIC_MENTIONS]
    complained = [t for t in product_topics if t["negative"] >= MIN_TOPIC_MENTIONS]
    groups: dict[str, dict[str, int]] = {}
    for topic in product_topics:
        group = groups.setdefault(topic["groupId"], {"mentions": 0, "positive": 0, "negative": 0})
        for key in group:
            group[key] += topic[key]

    dates = frame["created_at"].dropna()
    return {
        "reviewCount": int(len(frame)),
        "ratedCount": int(len(rated)),
        "averageRating": round(float(rated["rating"].mean()), 2) if not rated.empty else None,
        "positiveRate": round(float((rated["rating"] >= 4).mean()), 4) if not rated.empty else None,
        "negativeRate": round(float((rated["rating"] <= 2).mean()), 4) if not rated.empty else None,
        "latestReview": dates.max().date().isoformat() if not dates.empty else None,
        "recentReviewCount": int(len(recent)),
        "recentAlertCount": int(len(alerts)),
        "topPraise": max(praised, key=lambda t: t["positive"])["label"] if praised else None,
        "topComplaint": max(complained, key=lambda t: t["negative"])["label"] if complained else None,
        "topics": topics[:8],
        "groupSignals": groups,
    }


def product_voice(reviews: pd.DataFrame, products: pd.DataFrame, sku_ids: list[str]) -> dict[str, Any]:
    """Map each requested SKU id to its Consumer Voice summary (or None without reviews)."""
    if reviews.empty:
        return {sku_id: None for sku_id in sku_ids}
    latest = reviews["created_at"].max()
    rows = products.set_index("sku_id", drop=False)
    result: dict[str, Any] = {}
    for sku_id in sku_ids:
        if sku_id not in rows.index:
            continue
        row = rows.loc[sku_id]
        venture = str(row["venture"]).upper()
        model_key = _model_key(row["model"])
        market = reviews[reviews["venture"] == venture]
        siblings = products[
            (products["venture"] == row["venture"])
            & (products["brand"] == row["brand"])
            & (products["model"] == row["model"])
        ]
        sku_ids_set = _ids(row.get("daraz_product_ids")) | _ids(row.get("product_id"))
        model_ids = set().union(*(
            _ids(value) for value in siblings.get("daraz_product_ids", pd.Series(dtype=str))
        ), *(_ids(value) for value in siblings.get("product_id", pd.Series(dtype=str))))

        same_model = market["model_key"] == model_key
        sku_frame = market[
            market["product_id"].isin(sku_ids_set)
            | (same_model & (market["memory_key"] == row["memory"]) & (row["memory"] != ""))
        ]
        model_frame = market[market["product_id"].isin(model_ids) | same_model]
        frame, scope = (sku_frame, "sku") if not sku_frame.empty else (model_frame, "model")
        if frame.empty:
            result[sku_id] = None
            continue
        result[sku_id] = {
            "scope": scope,
            "modelReviewCount": int(len(model_frame)),
            "productIds": sorted(frame["product_id"].unique().tolist()),
            **_metrics(frame, latest),
        }
    return result
