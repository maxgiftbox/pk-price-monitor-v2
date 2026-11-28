"""Social Voice GTM view: per-record tagging for the GTM / Marketing dashboard.

The frontend aggregates these rows itself (brand index, topics, creatives, promos, feed),
so every module can carry its own market and period filter without extra API calls.
Tags come from keyword rules on the post text; they are signals, not ground truth.
"""
from __future__ import annotations

import re
from typing import Any

import pandas as pd

from src.services.social_intelligence import _record_brands

# Meta interface text that the Facebook crawler sometimes captures instead of a post.
JUNK_TITLE = re.compile(r"^(Accounts with a verified badge|By using Meta AI)")

CANONICAL = {
    "oppo": "OPPO", "vivo": "vivo", "xiaomi": "Xiaomi", "redmi": "Xiaomi", "poco": "Xiaomi",
    "tecno": "TECNO", "infinix": "Infinix", "realme": "realme", "samsung": "Samsung", "itel": "itel",
    "honor": "HONOR", "apple": "Apple", "huawei": "Huawei", "nubia": "nubia", "oneplus": "OnePlus",
    "motorola": "Motorola",
}
# Used to correct brand-account posts whose brand cell names a different brand than the text.
BRAND_TEXT = {
    "vivo": r"\bvivo\b", "TECNO": r"\btecno\b|camon|spark go|pova", "OPPO": r"\boppo\b|find ?x10|reno",
    "Xiaomi": r"xiaomi|redmi|poco", "itel": r"\bitel\b", "Infinix": r"infinix", "realme": r"realme",
    "Samsung": r"samsung|galaxy", "HONOR": r"\bhonor\b", "nubia": r"nubia",
}
TELECOM = {"Jazz", "Zong", "Telenor", "Ufone", "Airtel", "Banglalink", "Grameenphone", "Robi"}

FEATURES = [
    (r"\b(\d{2,3})\s?mp\b", "{}MP camera"), (r"\b(\d{4,5})\s?mah\b", "{}mAh battery"),
    (r"\b(\d{2,3})\s?w\b(?! ?ireless)", "{}W charging"), (r"\b(\d{2,3})\s?hz\b", "{}Hz display"),
    (r"\bzeiss\b", "ZEISS optics"), (r"\bamoled\b", "AMOLED"), (r"galaxy ai|\bai\b", "AI features"),
    (r"telephoto", "Telephoto"), (r"night (camera|mode|portrait)", "Night camera"),
    (r"ip6[89]|waterproof|military.grade|durab", "Durability"), (r"portrait", "Portrait"),
    (r"gorilla glass", "Gorilla Glass"), (r"snapdragon|dimensity|helio", "Chipset"),
]
CAMPAIGNS = [
    (r"11\.11|double ?11|1111", "11.11 sale"), (r"12\.12", "12.12 sale"), (r"saff", "SAFF Championship"),
    (r"wedding", "Wedding season"), (r"service day", "Service day"), (r"cashback", "Cashback"),
    (r"install|\bemi\b|bnpl|buy now,? pay later", "Installments / BNPL"),
    (r"free (smart ?watch|gift|blue|premium|speaker|earbud)", "Free gift"), (r"pre-?book|pre-?order", "Pre-booking"),
    (r"% ?off|discount|save (rs|tk|up)", "Discount"), (r"grand opening|exclusive store|new store", "Store opening"),
    (r"cricket", "Cricket"), (r"football|fifa", "Football"),
]
MODELS = [
    (r"\bv80\b", "vivo V80"), (r"\by\d{2,3}\w?\b", "vivo Y-series"), (r"camon\s?50", "CAMON 50"),
    (r"spark\s?go\s?3", "SPARK Go 3"), (r"pova\s?\d", "POVA"), (r"redmi\s?17", "REDMI 17 5G"),
    (r"redmi\s?note\s?1[57]|redminote1[57]", "REDMI Note"), (r"redmi\s?pad", "REDMI Pad"),
    (r"redmi\s?watch", "REDMI Watch"), (r"find\s?x10", "Find X10"), (r"reno\s?\d+", "Reno"),
    (r"\ba7\s?pro|redmia7pro", "A7 Pro"), (r"note\s?60", "NOTE 60"), (r"hot\s?70", "HOT 70"),
    (r"\bc100x?\b", "realme C100"), (r"\ba(100c|200|300)\b", "itel A-series"), (r"s26", "Galaxy S26"),
    (r"tab\s?s12", "Galaxy Tab S12"), (r"z\s?fold|flip\s?\d", "Galaxy Z"), (r"neo\s?5", "nubia Neo 5"),
    (r"iphone\s?1[78]", "iPhone 18"), (r"magic\s?\d|honor\s?x\d", "HONOR Magic/X"),
]
MARKET = [
    (r"tax|duty|levy", "Phone tax"), (r"pta|btrc|regulat", "Regulation"),
    (r"local (manufactur|assembl|production)|assembl", "Local assembly"), (r"import", "Imports"),
    (r"5g", "5G rollout"), (r"broadband|internet|fiber", "Connectivity"),
]
PROMO_VALUES = [
    r"up to \d+% off", r"save (?:up to )?(?:rs\.?|tk|pkr|bdt)\s?[\d,]+",
    r"cashback (?:of )?up to (?:bdt|pkr|rs\.?|tk|৳)\s?[\d,]+", r"(?:up to )?(?:bdt|pkr|rs\.?|tk|৳)\s?[\d,]+ (?:exclusive )?cashback",
    r"\d+% cashback[^.!]{0,30}", r"free [a-z ]{3,25}?(?:watch|smartwatch|speaker|gift box|delivery|smart watch)",
    r"365[- ]day[s]? (?:of )?screen replacement", r"0% emi up to \d+ months", r"installments? (?:of )?up to \d+ months",
    r"now (?:at|available for) (?:bdt|pkr|rs\.?|tk)\s?[\d,/-]+", r"for (?:rs\.?|pkr|bdt|tk)\s?[\d,]+",
]


def _text(row: dict[str, Any]) -> str:
    return f"{row['title']} {row['content']}"


def brands(row: dict[str, Any]) -> list[str]:
    found = list(dict.fromkeys(CANONICAL.get(item.casefold(), item) for item in _record_brands(row)))
    if row["account_type"] != "Brand":
        return found
    text = _text(row).lower()
    hits = [brand for brand, pattern in BRAND_TEXT.items() if re.search(pattern, text)]
    if found and found[0] in BRAND_TEXT and not re.search(BRAND_TEXT[found[0]], text) and len(hits) == 1:
        return hits
    return found


def angle(row: dict[str, Any]) -> str:
    text = _text(row).lower()
    if row["account_type"] == "Influencer / KOL":
        return "KOL / Review"
    if row["account_type"] != "Brand":
        return "News / Industry"
    if re.search(r"saff|cricket|football|goal|match|fifa|champion|psl|player|wedding|concert|festival", text):
        return "Sports / Events"
    if re.search(r"sale|11\.11|12\.12|discount|% ?off|cashback|install|\bemi\b|bnpl|pre-?book|pre-?order|free (smart|gift|blue|premium)|voucher|save (rs|tk|up)", text):
        return "Promo"
    if re.search(r"launch|meet the|all-new|introduc|coming soon|unveil|get ready|almost here|officially|arriv|the wait", text):
        return "Launch"
    return "Product / Lifestyle"


def topics(row: dict[str, Any]) -> list[str]:
    """Topic entities as 'P|label' (Product), 'F|' (Feature), 'C|' (Campaign), 'M|' (Market)."""
    text = _text(row).lower()
    out: set[str] = set()
    for pattern, label in MODELS:
        if re.search(pattern, text):
            out.add(f"P|{label}")
    for pattern, label in FEATURES:
        match = re.search(pattern, text)
        if not match:
            continue
        if "{}" in label:
            value = int(match.group(1))
            if (label.endswith("camera") and value < 12) or (label.endswith("charging") and value < 15):
                continue
            label = label.format(value)
        out.add(f"F|{label}")
    for pattern, label in CAMPAIGNS:
        if re.search(pattern, text):
            out.add(f"C|{label}")
    if row["account_type"] != "Brand":
        for pattern, label in MARKET:
            if re.search(pattern, text):
                out.add(f"M|{label}")
    return sorted(out)


def _promo_raw(row: dict[str, Any]) -> dict[str, Any] | None:
    text = re.sub(r"\s+", " ", _text(row))
    lower = text.lower()
    mech: list[str] = []
    if re.search(r"free (smart ?watch|gift|blue|premium|speaker|earbud|delivery)|gifts? worth|gift box|with purchase", lower):
        mech.append("Free gift / bundle")
    if "cashback" in lower:
        mech.append("Cashback")
    if re.search(r"% ?off|discount|save (rs|tk|up|pkr|bdt)", lower):
        mech.append("Discount")
    if re.search(r"install|\b0% emi|\bemi\b|bnpl|buy now,? pay later", lower):
        mech.append("Installments")
    if re.search(r"pre-?book|pre-?order", lower):
        mech.append("Pre-booking bonus")
    if re.search(r"screen replacement|warranty|damage coverage", lower):
        mech.append("Service perk")
    price = re.search(r"(?:rs\.?|pkr|bdt|tk\.?|৳)\s?([\d,]{3,})", lower)
    if not mech and not price:
        return None
    if not mech:
        mech.append("Price point")
    values = [m.group(0) for pattern in PROMO_VALUES if (m := re.search(pattern, lower))]
    valid = re.search(r"valid:? ?([^.]{4,30}20\d\d)|(?:till|until) ?(\d{1,2}(?:st|nd|rd|th)? ?nov\w*)|between (nov \d+[–-]\d+)", lower)
    return {
        "mech": mech, "val": values[:3], "valid": valid.group(0) if valid else "",
        "model": [label for pattern, label in MODELS if re.search(pattern, lower)][:2],
        "event": "11.11" if re.search(r"11\.11|double ?11|1111", lower) else "",
    }


def promo(row: dict[str, Any], row_brands: list[str]) -> dict[str, Any] | None:
    """Price or bundle offer in the post. Media posts count only when they name a concrete offer."""
    is_brand = row["account_type"] == "Brand"
    if not is_brand and not row_brands:
        return None
    found = _promo_raw(row)
    if not found:
        return None
    if found["mech"] == ["Price point"]:
        if not is_brand:
            return None
        if not found["val"]:
            match = re.search(r"(?:rs\.?|pkr|bdt|tk\.?|৳)\s?[\d,]{3,}[\d,/-]*", _text(row).lower())
            found["val"] = [match.group(0)] if match else []
    strong = set(found["mech"]) & {"Discount", "Cashback", "Free gift / bundle"}
    keep = (bool(found["val"]) or bool(strong)) if is_brand else (bool(found["val"]) and any(b not in TELECOM for b in row_brands))
    return found if keep else None


def _clean(value: Any) -> str:
    return "" if value is None or (isinstance(value, float) and pd.isna(value)) else str(value)


def _int(value: Any) -> int | None:
    number = pd.to_numeric(value, errors="coerce")
    return None if pd.isna(number) else int(number)


def _rows(data: pd.DataFrame) -> list[dict[str, Any]]:
    frame = data[data["published_at"].notna()].sort_values("published_at", ascending=False)
    rows = []
    for raw in frame.to_dict("records"):
        row = {key: _clean(raw.get(key)) for key in ("record_id", "title", "content", "content_summary", "account_name", "account_type", "brand", "country", "platform", "monitor_type", "source_url", "media_type", "views_status")}
        row["account_type"] = row["account_type"] or "Other"
        if JUNK_TITLE.match(row["title"]):
            continue
        row["published_at"] = raw["published_at"]
        row["views"], row["likes"], row["comments"] = _int(raw.get("views")), _int(raw.get("likes")), _int(raw.get("comments"))
        rows.append(row)
    return rows


def gtm_rows(data: pd.DataFrame) -> dict[str, Any]:
    out = []
    for row in _rows(data):
        row_brands = brands(row)
        found = promo(row, row_brands)
        out.append({
            "id": row["record_id"], "d": row["published_at"].date().isoformat(), "c": row["country"], "p": row["platform"],
            "m": row["monitor_type"], "at": row["account_type"], "a": row["account_name"], "b": row_brands,
            "t": row["title"][:140], "s": row["content_summary"][:180], "u": row["source_url"],
            "v": row["views"], "l": row["likes"], "cm": row["comments"], "ang": angle(row), "k": topics(row),
            "pr": found,
        })
    dates = [item["d"] for item in out]
    return {"rows": out, "dateRange": {"min": min(dates) if dates else None, "max": max(dates) if dates else None}}


def gtm_details(data: pd.DataFrame) -> dict[str, Any]:
    details = {}
    for row in _rows(data):
        content = row["content"].strip()
        if len(content) > 6000:
            content = content[:6000].rsplit(" ", 1)[0] + " …"
        details[row["record_id"]] = {"T": row["title"], "x": content, "ts": row["published_at"].isoformat()}
    return {"details": details}
