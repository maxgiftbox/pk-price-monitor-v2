"""One spelling per brand across every dashboard module.

Each source sheet writes brands its own way (HONOR/Honor, TECNO/Tecno, Itel/itel,
XIAOMI/Xiaomi, Redmi as its own brand), so the same brand showed up under
different names from page to page. Every module maps brand values through
`canonical_brand` when it loads data. Mobile operators are kept apart from
phone brands: they appear in social data but are not part of brand rankings.
"""
from __future__ import annotations

import re
from typing import Any

# Official spelling of each phone brand, keyed by its lower-case form.
PHONE_BRANDS = {
    "apple": "Apple", "samsung": "Samsung", "xiaomi": "Xiaomi", "oppo": "OPPO",
    "vivo": "vivo", "realme": "realme", "honor": "HONOR", "tecno": "TECNO",
    "infinix": "Infinix", "itel": "itel", "nubia": "nubia", "oneplus": "OnePlus",
    "huawei": "Huawei", "motorola": "Motorola", "nokia": "Nokia", "google": "Google",
}
# Sub-brands and other spellings that belong to a brand above.
BRAND_ALIASES = {
    "redmi": "xiaomi", "poco": "xiaomi", "mi": "xiaomi", "zte nubia": "nubia",
    "one plus": "oneplus", "moto": "motorola", "google pixel": "google", "pixel": "google",
    "iphone": "apple",
}
# Mobile operators in Pakistan and Bangladesh.
OPERATORS = {
    "jazz": "Jazz", "zong": "Zong", "telenor": "Telenor", "ufone": "Ufone",
    "grameenphone": "Grameenphone", "banglalink": "Banglalink", "robi": "Robi",
    "airtel": "Airtel", "teletalk": "Teletalk",
}
MISSING = {"", "nan", "none", "null", "n/a", "-"}


def _key(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip().casefold()


def canonical_brand(value: Any) -> str:
    """The display name for a brand or operator; unknown names are kept as written."""
    key = _key(value)
    if key in MISSING:
        return ""
    key = BRAND_ALIASES.get(key, key)
    if key in PHONE_BRANDS:
        return PHONE_BRANDS[key]
    if key in OPERATORS:
        return OPERATORS[key]
    return re.sub(r"\s+", " ", str(value)).strip()


def brand_key(value: Any) -> str:
    """Lower-case id of the canonical brand, for grouping and matching."""
    return canonical_brand(value).casefold()


def is_operator(value: Any) -> bool:
    return BRAND_ALIASES.get(_key(value), _key(value)) in OPERATORS
