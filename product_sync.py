"""Weekly Product Master sync: Daraz SKU list -> EL Product Master Google Sheet.

Reads ``drz_sku_virants`` (read-only; it belongs to the Availability module),
adds Mobile products that are missing from ``product_master``, attaches Daraz
product ids, copies specs between memory variants of the same model, applies
reviewed spec patches from ``product_spec_patches.csv`` and validates every row.
Models that still lack valid specs are listed in the ``product_spec_queue`` tab.
No paid API is called. Rows marked ``verified`` or ``locked`` are never
rewritten by patches.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

SOURCE_SHEET_NAME = os.getenv("PRODUCT_SOURCE_SHEET_NAME", "Mob Price Monitor")
SOURCE_TAB = "drz_sku_virants"
MASTER_TAB = "product_master"
SYNC_LOG_TAB = "product_sync_log"
SEED_CSV = Path(__file__).resolve().parent / "dashboard-v2" / "api" / "data" / "product_features.csv"
VENTURES = tuple(
    item.strip().upper()
    for item in os.getenv("PRODUCT_SYNC_VENTURES", "PK,BD").split(",")
    if item.strip()
)
CATEGORIES = {"mobile"}
PATCH_CSV = Path(__file__).resolve().parent / "product_spec_patches.csv"
QUEUE_TAB = "product_spec_queue"

SPEC_COLUMNS = [
    "display_type", "display_size", "resolution", "refresh_rate_hz", "os",
    "chipset", "cpu", "gpu", "main_camera", "main_camera_mp", "selfie_camera",
    "selfie_camera_mp", "battery", "battery_mah", "charging", "charging_w", "colors",
]
MASTER_COLUMNS = [
    "venture", "sku_id", "brand", "model", "memory", "standard_model_memory",
    "daraz_product_ids", "product_id", "product_url", "daraz_url",
    *SPEC_COLUMNS,
    "mrp_price", "selling_price",
    "spec_status", "spec_issues", "spec_confidence", "spec_source_urls", "source",
    "locked", "notes", "first_seen", "last_synced", "last_updated",
]
SYNC_LOG_COLUMNS = [
    "run_at", "source_rows", "source_products", "matched", "new_rows",
    "copied_specs", "patched_rows", "needs_review", "pending", "errors",
]
STATUS_VERIFIED = "verified"
STATUS_AUTO = "auto"
STATUS_REVIEW = "needs_review"
STATUS_PENDING = "pending"

BRANDS = {
    "apple": "Apple", "honor": "HONOR", "infinix": "Infinix", "itel": "Itel",
    "nubia": "nubia", "oppo": "Oppo", "realme": "realme", "samsung": "Samsung",
    "tecno": "Tecno", "vivo": "Vivo", "xiaomi": "Xiaomi",
}
# Words dropped before comparing model names: brand prefixes and Samsung's "Galaxy".
MODEL_NOISE = {"galaxy", "xiaomi", *BRANDS}
NUMERIC_LIMITS = {
    "refresh_rate_hz": (30, 240),
    "main_camera_mp": (1, 250),
    "selfie_camera_mp": (1, 250),
    "battery_mah": (1_000, 15_000),
    "charging_w": (1, 300),
}


# ---------------------------------------------------------------- name parsing

def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _slug(value: Any) -> str:
    ascii_value = unicodedata.normalize("NFKD", _text(value)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"(^-|-$)", "", re.sub(r"[^a-z0-9]+", "-", ascii_value))


def canonical_brand(value: Any) -> str:
    text = _text(value)
    return BRANDS.get(text.casefold(), text)


def _gb(number: str, unit: str) -> str:
    value = float(number) * (1024 if unit.casefold() == "tb" else 1)
    return str(int(value)) if value.is_integer() else str(value)


MEMORY_PAIRS = (
    # "4GB/64GB", "4/64GB", "4GB + 128GB": unit on the RAM part is optional
    re.compile(r"\(?\s*(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*(GB|TB)?\s*[/+]\s*(\d+(?:\.\d+)?)\s*(GB|TB)\s*\)?\s*$", re.I),
    # "8GB 256GB": a space separator needs a unit on both parts
    re.compile(r"\(?\s*(\d+(?:\.\d+)?)\s*(GB|TB)\s+(\d+(?:\.\d+)?)\s*(GB|TB)\s*\)?\s*$", re.I),
)
MEMORY_SINGLE = re.compile(r"\(?\s*(\d+(?:\.\d+)?)\s*(GB|TB)\s*\)?\s*$", re.I)


def split_daraz_name(name: Any) -> tuple[str, str]:
    """Split a Daraz item name into (model text, memory), e.g. ``4GB/64GB`` -> ``4/64``.

    Storage-only names (``iPhone 17 256GB``) return memory ``256GB``; the
    matcher resolves those against variants whose storage is 256.
    """
    text = re.sub(r"\s+", " ", _text(name))
    pair = next((m for pattern in MEMORY_PAIRS if (m := pattern.search(text))), None)
    if pair:
        ram, ram_unit, storage, storage_unit = pair.groups()
        memory = f"{_gb(ram, ram_unit or 'GB')}/{_gb(storage, storage_unit)}"
        return text[: pair.start()].strip(" (-/"), memory
    single = MEMORY_SINGLE.search(text)
    if single:
        return text[: single.start()].strip(" (-/"), f"{_gb(*single.groups())}GB"
    return text, ""


def display_model(brand: str, raw_model: str) -> str:
    """Daraz model text -> catalog naming (``OPPO A6`` -> ``Oppo A6``, ``Xiaomi Redmi 17`` -> ``Redmi 17``)."""
    words = raw_model.split()
    while words and words[0].casefold() in BRANDS:
        words.pop(0)
    if brand == "Xiaomi":
        if words and words[0].casefold() in {"redmi", "poco"}:
            return " ".join(words)  # catalog names Redmi/POCO without "Xiaomi"
        if words and words[0].casefold() == "mi":
            words.pop(0)
        return " ".join(["Xiaomi", *words])
    if brand == "Samsung" and words and words[0].casefold() != "galaxy":
        words.insert(0, "Galaxy")
    return " ".join([brand, *words]).strip()


def model_key(model: Any, loose: bool = False) -> str:
    # "5G+" is a network label ("Infinix HOT 70 Pro 5G+"), not the Plus model.
    text = re.sub(r"\b([45]g)\+", r"\1", _text(model).casefold())
    words = [word for word in re.split(r"[\s\-_]+", text) if word]
    words = [word for word in words if word not in MODEL_NOISE]
    key = re.sub(r"[^a-z0-9+]", "", "".join(words).replace("plus", "+"))
    if loose:
        key = key.replace("5g", "")
    return key


def storage_of(memory: str) -> str:
    memory = _text(memory)
    if "/" in memory:
        return memory.split("/", 1)[1]
    match = re.match(r"(\d+)", memory)
    return match.group(1) if match else ""


def sku_id(venture: str, brand: str, model: str, memory: str) -> str:
    parts = [_slug(venture), _slug(brand), _slug(model), _slug(memory)]
    return "-".join(part for part in parts if part)


# ------------------------------------------------------------------ validation

def _number(value: Any) -> float | None:
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


# Spec-page text that runs into the next field: "Android 15Packing List", "850 MHzMemory",
# "Gold, BlackDune Gray", "ProcessorCPU: 8 Cores", "RAM：4GB".
SCRAPED_TEXT = re.compile(
    r"packing list|package content|memory & storage|core count|process node|clock speed|"
    r"extended ram|ai\s*:|\brear\s*:|[a-z]CPU\b|\b(?:cpu|gpu|ram|rom)\s*[:：]|：",
    re.I,
)
GLUED_WORDS = re.compile(r"[a-z]{2,}[A-Z][a-z]{2,}")
CAMEL_CASE_NAMES = {"MagSafe", "TrueDepth", "ProMotion", "MediaTek", "IceSense"}
TEXT_SPEC_COLUMNS = ["display_type", "os", "chipset", "cpu", "gpu", "main_camera", "selfie_camera",
                     "charging", "colors"]


def looks_scraped(value: str) -> bool:
    glued = any(
        GLUED_WORDS.search(word) and not any(name in word for name in CAMEL_CASE_NAMES)
        for word in value.split()
    )
    repeated = re.search(r"([A-Z][a-z]{2,})\1", value)  # "GoldGoldGrey", "TealTealBlack"
    return bool(SCRAPED_TEXT.search(value) or glued or repeated)


def validate_specs(row: dict[str, Any]) -> list[str]:
    """Return issue codes for spec values that look scraped, truncated or out of range."""
    issues: list[str] = []
    get = lambda key: _text(row.get(key))  # noqa: E731
    if not get("display_type") or re.search(r"camera|resolution|color depth", get("display_type"), re.I):
        issues.append("display_type")
    if not re.fullmatch(r"\d{1,2}(\.\d{1,2})? inches", get("display_size")):
        issues.append("display_size")
    if not re.search(r"\d{3,4}\s*x\s*\d{3,4}", get("resolution")):
        issues.append("resolution")
    if not get("chipset"):
        issues.append("chipset")
    if get("cpu") and not re.search(r"core|ghz", get("cpu"), re.I):
        issues.append("cpu")
    if not re.match(r"^\d{1,3}(\.\d)? ?MP", get("main_camera"), re.I):
        issues.append("main_camera")
    if not re.match(r"^(\d{1,3}(\.\d)? ?MP|dual|none)", get("selfie_camera"), re.I):
        issues.append("selfie_camera")
    if not re.search(r"\d{4,5}\s*mAh", get("battery"), re.I):
        issues.append("battery")
    if not re.search(r"\d+(\.\d+)?\s*W", get("charging")) or len(get("charging")) > 90:
        issues.append("charging")
    if len(get("os")) > 80 or not get("os"):
        issues.append("os")
    for column in TEXT_SPEC_COLUMNS:
        if column not in issues and looks_scraped(get(column)):
            issues.append(column)
    if "colors" not in issues and re.search(r"sensor|\bcolou?rs?\b", get("colors"), re.I):
        issues.append("colors")
    for column, (low, high) in NUMERIC_LIMITS.items():
        value = _number(row.get(column))
        if value is None or not low <= value <= high:
            issues.append(column)
    return issues


def has_specs(row: dict[str, Any]) -> bool:
    return any(_text(row.get(column)) for column in SPEC_COLUMNS)


# ------------------------------------------------------------------- the merge

@dataclass
class SourceProduct:
    venture: str
    product_id: str
    brand: str
    model: str
    memory: str
    url: str
    name: str


@dataclass
class SyncStats:
    source_rows: int = 0
    source_products: int = 0
    matched: int = 0
    new_rows: int = 0
    copied_specs: int = 0
    patched_rows: int = 0
    errors: list[str] = field(default_factory=list)


def source_products(rows: Iterable[dict[str, Any]]) -> list[SourceProduct]:
    """One entry per (venture, Daraz product id) for Mobile rows in the chosen ventures."""
    products: dict[tuple[str, str], SourceProduct] = {}
    for row in rows:
        venture = _text(row.get("venture")).upper()
        category = _text(row.get("Category") or row.get("category")).casefold()
        product_id = _text(row.get("product_id"))
        if venture not in VENTURES or category not in CATEGORIES or not product_id:
            continue
        if (venture, product_id) in products:
            continue
        brand = canonical_brand(row.get("brand_name"))
        raw_model, memory = split_daraz_name(row.get("short_item_eng_name"))
        products[(venture, product_id)] = SourceProduct(
            venture=venture, product_id=product_id, brand=brand,
            model=display_model(brand, raw_model), memory=memory,
            url=f"https://www.daraz.{'com.bd' if venture == 'BD' else venture.lower()}/i{product_id}.html",
            name=_text(row.get("short_item_eng_name")),
        )
    return list(products.values())


def seed_rows(records: Iterable[dict[str, Any]], today: str) -> list[dict[str, Any]]:
    """Convert the bundled dashboard CSV into master rows (all PK)."""
    rows = []
    for record in records:
        row = {column: _text(record.get(column)) for column in MASTER_COLUMNS}
        row["venture"] = "PK"
        row["brand"] = canonical_brand(row["brand"])
        row["daraz_product_ids"] = ""  # bundled ids were inconsistent; Daraz list repopulates them
        row["product_id"] = ""
        row["first_seen"] = row["last_updated"] or today
        rows.append(row)
    return rows


STATUS_RANK = {STATUS_VERIFIED: 0, STATUS_AUTO: 1, STATUS_REVIEW: 2, STATUS_PENDING: 3}


def _row_preference(row: dict[str, Any]) -> tuple[int, int, str]:
    """Locked and verified rows first, then the best specs, then the oldest row."""
    return (0 if _is_locked(row) else 1, STATUS_RANK.get(row.get("spec_status", ""), 4),
            _text(row.get("first_seen")) or "0")


def _find_row(rows: list[dict[str, Any]], venture: str, product: SourceProduct) -> dict[str, Any] | None:
    for loose in (False, True):
        key = model_key(product.model, loose)
        candidates = [
            row for row in rows
            if row["venture"] == venture and row["brand"] == product.brand
            and model_key(row["model"], loose) == key
        ]
        if not candidates:
            continue
        candidates.sort(key=_row_preference)
        exact = [row for row in candidates if row["memory"] == product.memory]
        if exact:
            return exact[0]
        if product.memory.endswith("GB"):  # storage only -> any variant with that storage
            storage = storage_of(product.memory)
            by_storage = [row for row in candidates if storage_of(row["memory"]) == storage]
            if by_storage:
                return by_storage[0]
        if not product.memory and len(candidates) == 1:
            return candidates[0]
    return None


def _sibling_with_specs(rows: list[dict[str, Any]], brand: str, model: str) -> dict[str, Any] | None:
    key = model_key(model, loose=False)
    siblings = [
        row for row in rows
        if row["brand"] == brand and model_key(row["model"]) == key and has_specs(row)
        and row.get("spec_status") in (STATUS_VERIFIED, STATUS_AUTO, "")
    ]
    siblings.sort(key=lambda row: (row.get("spec_status") != STATUS_VERIFIED, row["venture"] != "PK"))
    return siblings[0] if siblings else None


def merge_source(rows: list[dict[str, Any]], products: list[SourceProduct], today: str, stats: SyncStats) -> None:
    """Attach Daraz ids to existing rows and add rows for products the master lacks."""
    for row in rows:
        if row.get("daraz_product_ids"):
            row["daraz_product_ids"] = ""  # rebuilt from the current Daraz list each run
            row["product_id"] = ""
    for product in products:
        row = _find_row(rows, product.venture, product)
        if row is None:
            stats.new_rows += 1
            row = {column: "" for column in MASTER_COLUMNS}
            row.update(
                venture=product.venture, brand=product.brand, model=product.model,
                memory=product.memory,
                standard_model_memory=" ".join(part for part in [product.model, product.memory] if part),
                sku_id=sku_id(product.venture, product.brand, product.model, product.memory),
                spec_status=STATUS_PENDING, first_seen=today,
            )
            sibling = _sibling_with_specs(rows, product.brand, product.model)
            if sibling:
                for column in [*SPEC_COLUMNS, "spec_source_urls", "spec_confidence"]:
                    row[column] = sibling.get(column, "")
                row["source"] = f"Copied from {sibling['sku_id'] or sibling['standard_model_memory']}"
                row["spec_status"] = STATUS_AUTO
                row["last_updated"] = today
                stats.copied_specs += 1
            rows.append(row)
        else:
            stats.matched += 1
        ids = [item for item in row["daraz_product_ids"].split(",") if item]
        if product.product_id not in ids:
            ids.append(product.product_id)
        row["daraz_product_ids"] = ",".join(ids)
        row["product_id"] = ids[0]
        row["daraz_url"] = row["daraz_url"] or product.url
        row["last_synced"] = today


def refresh_statuses(rows: list[dict[str, Any]]) -> None:
    for row in rows:
        row["venture"] = row["venture"] or "PK"
        row["sku_id"] = row["sku_id"] or sku_id(row["venture"], row["brand"], row["model"], row["memory"])
        if _text(row.get("locked")).casefold() in {"true", "yes", "1", "y"}:
            continue
        if row.get("spec_status") == STATUS_VERIFIED:
            continue
        if not has_specs(row):
            row["spec_status"] = STATUS_PENDING
            row["spec_issues"] = ""
            continue
        issues = validate_specs(row)
        row["spec_issues"] = ",".join(issues)
        if issues or row.get("spec_confidence") == "low":
            row["spec_status"] = STATUS_REVIEW
        else:
            row["spec_status"] = STATUS_AUTO


PATCH_COLUMNS = ["brand", "model", "memory", *SPEC_COLUMNS, "spec_source_urls", "spec_confidence", "notes"]
QUEUE_COLUMNS = ["brand", "model", "status", "issues", "ventures", "memories", "daraz_urls", "first_seen"]


def _is_locked(row: dict[str, Any]) -> bool:
    return _text(row.get("locked")).casefold() in {"true", "yes", "1", "y"}


def apply_patches(rows: list[dict[str, Any]], patches: Iterable[dict[str, Any]], today: str,
                  stats: SyncStats) -> None:
    """Write reviewed specs onto every variant of the patched model (or one memory, if given)."""
    for patch in patches:
        brand = canonical_brand(patch.get("brand"))
        memory = _text(patch.get("memory"))
        if not brand or not _text(patch.get("model")):
            continue
        for loose in (False, True):
            key = model_key(patch["model"], loose)
            targets = [
                row for row in rows
                if row["brand"] == brand and model_key(row["model"], loose) == key
                and (not memory or row["memory"] == memory)
            ]
            if targets:
                break
        for row in targets:
            if _is_locked(row) or row.get("spec_status") == STATUS_VERIFIED:
                continue
            changed = False
            for column in [*SPEC_COLUMNS, "spec_source_urls", "spec_confidence", "notes"]:
                if column in patch and row.get(column, "") != _text(patch.get(column)):
                    row[column] = _text(patch.get(column))
                    changed = True
            if changed:  # patches are re-applied every week; only real changes count
                row["source"] = "Spec patch (product_spec_patches.csv)"
                row["last_updated"] = today
                stats.patched_rows += 1


def spec_queue(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    """One line per model that still needs specs: pending first, then needs_review."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        if _is_locked(row) or row.get("spec_status") not in (STATUS_PENDING, STATUS_REVIEW):
            continue
        groups.setdefault((row["brand"], model_key(row["model"])), []).append(row)
    queue = []
    for group in groups.values():
        statuses = {row["spec_status"] for row in group}
        issues = sorted({issue for row in group for issue in row.get("spec_issues", "").split(",") if issue})
        queue.append({
            "brand": group[0]["brand"],
            "model": group[0]["model"],
            "status": STATUS_PENDING if STATUS_PENDING in statuses else STATUS_REVIEW,
            "issues": ",".join(issues),
            "ventures": ",".join(sorted({row["venture"] for row in group})),
            "memories": ",".join(sorted({row["memory"] for row in group if row["memory"]})),
            "daraz_urls": " ".join(sorted({row["daraz_url"] for row in group if row.get("daraz_url")})),
            "first_seen": min((row.get("first_seen") or "") for row in group),
        })
    queue.sort(key=lambda item: (item["status"] != STATUS_PENDING, item["brand"].casefold(), item["model"].casefold()))
    return queue


def read_patches(path: Path = PATCH_CSV) -> list[dict[str, Any]]:
    import csv

    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        # A blank cell means "keep the sheet's value", so a patch can fix single fields.
        return [
            {key: value for key, value in row.items() if _text(value)}
            for row in csv.DictReader(handle) if _text(row.get("model"))
        ]


# --------------------------------------------------------------- Google Sheets

def _ensure_worksheet(spreadsheet: Any, title: str, columns: list[str]) -> Any:
    import gspread

    try:
        return spreadsheet.worksheet(title)
    except gspread.WorksheetNotFound:
        sheet = spreadsheet.add_worksheet(title=title, rows=1000, cols=len(columns))
        sheet.update([columns], "A1")
        return sheet


def _sorted(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda row: (row["venture"], row["brand"].casefold(), row["model"].casefold(), row["memory"]))


def build(rows: list[dict[str, Any]], products: list[SourceProduct], patches: list[dict[str, Any]],
          today: str, stats: SyncStats) -> list[dict[str, Any]]:
    refresh_statuses(rows)  # so variants only inherit specs that pass validation
    merge_source(rows, products, today, stats)
    apply_patches(rows, patches, today, stats)
    # Drop rows that never got specs and no longer match a Daraz product (e.g. after
    # a name-parsing fix or a delisting): they hold nothing worth keeping.
    rows = [
        row for row in rows
        if row["daraz_product_ids"] or has_specs(row) or _is_locked(row)
        or row.get("spec_status") == STATUS_VERIFIED
    ]
    # Also drop unlinked duplicates of a linked row (same SKU id), e.g. a row created
    # for "HOT 70 Pro 5G+" before it was recognised as "HOT 70 Pro 5G".
    linked = {row["sku_id"] for row in rows if row["daraz_product_ids"]}
    rows = [
        row for row in rows
        if row["daraz_product_ids"] or row["sku_id"] not in linked or _is_locked(row)
        or row.get("spec_status") == STATUS_VERIFIED
    ]
    refresh_statuses(rows)
    return _sorted(rows)


def run(dry_run: bool) -> SyncStats:
    from scraper import get_gspread_client, google_sheets_retry

    today = datetime.now(timezone.utc).date().isoformat()
    stats = SyncStats()
    client = get_gspread_client()
    source_ws = google_sheets_retry(client.open, SOURCE_SHEET_NAME).worksheet(SOURCE_TAB)
    source = google_sheets_retry(source_ws.get_all_records)  # read only
    stats.source_rows = len(source)
    products = source_products(source)
    stats.source_products = len(products)

    master = google_sheets_retry(client.open_by_key, os.environ["PRODUCT_MASTER_SHEET_ID"])
    master_ws = _ensure_worksheet(master, MASTER_TAB, MASTER_COLUMNS)
    existing = google_sheets_retry(master_ws.get_all_records)
    if existing:
        rows = [{column: _text(record.get(column)) for column in MASTER_COLUMNS} for record in existing]
    else:
        import csv

        with SEED_CSV.open(newline="", encoding="utf-8") as handle:
            rows = seed_rows(csv.DictReader(handle), today)
        print(f"[SEED] product_master empty; seeded {len(rows)} rows from {SEED_CSV.name}")

    rows = build(rows, products, read_patches(), today, stats)
    queue = spec_queue(rows)
    needs_review = sum(row["spec_status"] == STATUS_REVIEW for row in rows)
    pending = sum(row["spec_status"] == STATUS_PENDING for row in rows)
    print(json.dumps({**stats.__dict__, "rows": len(rows), "needs_review": needs_review,
                      "pending": pending, "queue_models": len(queue)}, indent=2))
    if dry_run:
        print("[DRY RUN] Google Sheet not written.")
        return stats

    values = [MASTER_COLUMNS] + [[row.get(column, "") for column in MASTER_COLUMNS] for row in rows]
    google_sheets_retry(master_ws.clear)
    google_sheets_retry(master_ws.update, values, "A1", value_input_option="RAW")
    google_sheets_retry(master_ws.freeze, rows=1)
    queue_ws = _ensure_worksheet(master, QUEUE_TAB, QUEUE_COLUMNS)
    google_sheets_retry(queue_ws.clear)
    google_sheets_retry(queue_ws.update, [QUEUE_COLUMNS] + [[item[c] for c in QUEUE_COLUMNS] for item in queue],
                        "A1", value_input_option="RAW")
    log_ws = _ensure_worksheet(master, SYNC_LOG_TAB, SYNC_LOG_COLUMNS)
    google_sheets_retry(log_ws.append_row, [
        datetime.now(timezone.utc).isoformat(timespec="seconds"), stats.source_rows,
        stats.source_products, stats.matched, stats.new_rows, stats.copied_specs,
        stats.patched_rows, needs_review, pending, " | ".join(stats.errors)[:2000],
    ], value_input_option="RAW")
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Do everything except write the sheet.")
    run(parser.parse_args(argv).dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
