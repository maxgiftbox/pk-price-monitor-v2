import http.client
import json
import os
import random
import re
import socket
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple, TypeVar

import gspread
import pandas as pd
import requests
from bs4 import BeautifulSoup
from google.auth.exceptions import TransportError as GoogleAuthTransportError
from google.oauth2.service_account import Credentials
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright
from urllib3.exceptions import ProtocolError as Urllib3ProtocolError

SHEET_NAME = "Mob Price Monitor"
SKU_MASTER_TAB = "sku_master"
PRICE_DAILY_TAB = "price_daily"
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]
PRICE_DAILY_COLUMNS = [
    "crawl_date",
    "platform",
    "country",
    "brand",
    "model",
    "memory",
    "original_price",
    "product_price",
    "stock_status",
    "voucher_amount",
    "effective_price",
    "product_url",
    "crawl_time",
    "error_message",
]

TRANSIENT_GOOGLE_SHEETS_STATUS_CODES = {429, 500, 502, 503, 504}
GOOGLE_SHEETS_MAX_ATTEMPTS = 5
GOOGLE_SHEETS_MAX_BACKOFF_SECONDS = 32.0
GOOGLE_SHEETS_NETWORK_DELAYS = (5.0, 10.0, 20.0, 30.0)
TRANSIENT_GOOGLE_SHEETS_NETWORK_ERRORS = (
    GoogleAuthTransportError,
    requests.exceptions.ProxyError,
    requests.exceptions.ConnectionError,
    requests.exceptions.Timeout,
    requests.exceptions.ChunkedEncodingError,
    requests.exceptions.ContentDecodingError,
    Urllib3ProtocolError,
    http.client.IncompleteRead,
    http.client.RemoteDisconnected,
    ConnectionResetError,
    ConnectionAbortedError,
    BrokenPipeError,
    socket.gaierror,
)
T = TypeVar("T")


def reset_google_sheets_connection_pool(operation: Callable[..., Any]) -> None:
    """Discard pooled sockets after a proxy/TLS transport failure.

    Reusing the same requests adapter after an unexpected TLS EOF can keep a
    poisoned proxy connection alive across every outer retry. Closing the
    adapters is safe: requests lazily creates fresh pools on the next call.
    """
    owner = getattr(operation, "__self__", None)
    client = getattr(owner, "client", None)
    session = getattr(client, "session", None) or getattr(owner, "session", None)
    for adapter in getattr(session, "adapters", {}).values():
        try:
            adapter.close()
        except Exception:
            pass


def google_sheets_retry(operation: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run a Google Sheets operation with bounded transient API/network retries."""
    api_retried = network_retried = False
    for attempt in range(1, GOOGLE_SHEETS_MAX_ATTEMPTS + 1):
        try:
            result = operation(*args, **kwargs)
            if network_retried:
                print("[GSHEET NETWORK RECOVERED] Google Sheets connection restored.")
            elif api_retried:
                print("[GSHEET RETRY] Google Sheets connection recovered.")
            return result
        except gspread.exceptions.APIError as exc:
            status_code = exc.code
            if status_code not in TRANSIENT_GOOGLE_SHEETS_STATUS_CODES:
                raise
            if attempt == GOOGLE_SHEETS_MAX_ATTEMPTS:
                print(
                    "[GSHEET ERROR] Google Sheets unavailable after "
                    f"{GOOGLE_SHEETS_MAX_ATTEMPTS} attempts."
                )
                raise

            delay = min(2**attempt, GOOGLE_SHEETS_MAX_BACKOFF_SECONDS) + random.uniform(0, 1)
            print(
                f"[GSHEET RETRY] API returned {status_code}. Retry "
                f"{attempt}/{GOOGLE_SHEETS_MAX_ATTEMPTS} in {delay:.1f} seconds."
            )
            api_retried = True
            time.sleep(delay)
        except TRANSIENT_GOOGLE_SHEETS_NETWORK_ERRORS as exc:
            reset_google_sheets_connection_pool(operation)
            if attempt == GOOGLE_SHEETS_MAX_ATTEMPTS:
                print(
                    "[GSHEET NETWORK ERROR] Google Sheets unavailable after "
                    f"{GOOGLE_SHEETS_MAX_ATTEMPTS} transport retries."
                )
                raise

            delay = GOOGLE_SHEETS_NETWORK_DELAYS[attempt - 1]
            print(
                f"[GSHEET NETWORK RETRY] {type(exc).__name__} "
                f"attempt={attempt}/{GOOGLE_SHEETS_MAX_ATTEMPTS} waiting={delay:g}s"
            )
            network_retried = True
            time.sleep(delay)

    raise RuntimeError("Google Sheets retry loop exited unexpectedly.")


def get_gspread_client() -> gspread.Client:
    raw_json = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw_json:
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON is not set.")

    try:
        service_account_info = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON.") from exc

    credentials = Credentials.from_service_account_info(service_account_info, scopes=SCOPES)
    return gspread.authorize(credentials)


def clean_price(value: Optional[str]) -> str:
    if not value:
        return ""
    return " ".join(value.replace("\xa0", " ").split())




def parse_price_to_int(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return value

    cleaned = str(value).replace(" ", " ").replace("\xa0", " ")
    cleaned = re.sub(r"(?i)(rs|pkr|tk|bdt)\.?", "", cleaned)
    cleaned = cleaned.replace("৳", "")
    cleaned = cleaned.replace(",", "")
    cleaned = re.sub(r"\s+", "", cleaned)

    if not cleaned:
        return ""

    if not cleaned.isdigit():
        return ""

    try:
        return int(cleaned)
    except ValueError:
        return ""


def parse_tk_bdt_price_to_int(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return value

    text = str(value).replace("\xa0", " ")
    text = re.sub(r"(?i)(tk|bdt)\.?\s*", "", text)
    text = text.replace("৳", "")
    text = text.replace(",", "")
    text = re.sub(r"\s+", "", text)
    if not text or not text.isdigit():
        return ""
    try:
        return int(text)
    except ValueError:
        return ""

PICKABOO_MAX_PROCESSING_SECONDS = 20
PICKABOO_NAVIGATION_TIMEOUT_MS = 15000
PICKABOO_POST_GOTO_WAIT_MS = 3000
PICKABOO_PARSE_TIMEOUT_MS = 2000
PICKABOO_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"
)
PICKABOO_PRICE_FAIL_ARTIFACT_COUNT = 0
PICKABOO_PRICE_FAIL_ARTIFACT_LIMIT = 5
PICKABOO_REQUEST_DELAY_SECONDS = (7.0, 11.0)
PICKABOO_429_RETRY_DELAYS_SECONDS = (60.0,)

PICKABOO_PRICE_PATTERN = re.compile(r"(?i)(?:৳|tk|bdt)\s*([\d,]+)|\b(\d{1,3}(?:,\d{3})+)\b")
PICKABOO_OFFER_CONTEXT_PATTERN = re.compile(
    r"(?i)(available offer|checkout discount|voucher|coupon|promo|cashback|save|discount)"
)


def first_tk_bdt_price_to_int(text: str) -> Any:
    for match in PICKABOO_PRICE_PATTERN.finditer(text or ""):
        parsed = parse_tk_bdt_price_to_int(match.group(1) or match.group(2))
        if isinstance(parsed, int) and parsed > 0:
            return parsed
    return ""


def extract_pickaboo_product_price(page: Any, body_text: str) -> Any:
    candidate_texts = page.evaluate(
        r"""
        () => {
            const selectors = [
                '.current-price',
                '.product-price',
                '.product_price',
                '.special-price',
                '.final-price',
                '.price-box .price',
                '.product-info-main .price',
                '.product-details .price',
                '.pdp-price',
                '[class*=\"product\"][class*=\"price\"]',
                '[class*=\"price\"]'
            ];
            const nodes = Array.from(document.querySelectorAll(selectors.join(',')));
            const isVisible = (el) => {
                const style = window.getComputedStyle(el);
                if (!style) return false;
                if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
                const rect = el.getBoundingClientRect();
                return rect.width > 0 && rect.height > 0;
            };
            return nodes
                .filter(isVisible)
                .map((el) => {
                    const text = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
                    const context = (el.closest('section, article, div')?.innerText || text)
                        .replace(/\s+/g, ' ')
                        .trim();
                    return { text, context, isPrimary: el.matches('.current-price') };
                })
                .filter((item) => item.text);
        }
        """
    )
    if isinstance(candidate_texts, list):
        for item in candidate_texts:
            if not isinstance(item, dict):
                continue
            text = clean_price(str(item.get("text", "")))
            context = clean_price(str(item.get("context", "")))
            if not text:
                continue
            is_primary_price = bool(item.get("isPrimary"))
            if not is_primary_price and PICKABOO_OFFER_CONTEXT_PATTERN.search(context) and not re.search(
                r"(?i)(regular price|special price|sale price|current price)", context
            ):
                continue
            parsed = first_tk_bdt_price_to_int(text)
            if isinstance(parsed, int):
                return parsed

    for line in [clean_price(line) for line in (body_text or "").splitlines()]:
        if not line or PICKABOO_OFFER_CONTEXT_PATTERN.search(line):
            continue
        parsed = first_tk_bdt_price_to_int(line)
        if isinstance(parsed, int):
            return parsed

    return ""


def extract_pickaboo_original_price(page: Any, product_price: Any) -> Any:
    original_texts = page.evaluate(
        r"""
        () => Array.from(document.querySelectorAll('del, s, .old-price, .regular-price'))
            .filter((el) => {
                const style = window.getComputedStyle(el);
                if (!style) return false;
                if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
                const rect = el.getBoundingClientRect();
                return rect.width > 0 && rect.height > 0;
            })
            .map((el) => (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim())
            .filter(Boolean)
        """
    )
    if isinstance(original_texts, list):
        for text in original_texts:
            parsed = first_tk_bdt_price_to_int(str(text))
            if isinstance(parsed, int) and parsed > 0:
                return parsed
    return product_price if isinstance(product_price, int) else ""


def extract_pickaboo_voucher_amount(text: str) -> int:
    if not re.search(r"(?i)(available offer|checkout discount)", text or ""):
        return 0

    patterns = [
        re.compile(r"(?i)(?:৳|tk|bdt)\s*([\d,]+)\s*(?:checkout discount|discount)"),
        re.compile(r"(?i)(?:checkout discount|discount)\D{0,40}(?:৳|tk|bdt)?\s*([\d,]+)"),
    ]
    for pattern in patterns:
        match = pattern.search(text or "")
        if not match:
            continue
        parsed = parse_tk_bdt_price_to_int(match.group(1))
        if isinstance(parsed, int) and parsed > 0:
            return parsed
    return 0


def extract_pickaboo_stock_status(page: Any, body_text: str) -> str:
    signals = page.evaluate(
        r"""
        () => {
            let availability = '';
            for (const script of document.querySelectorAll('script[type="application/ld+json"]')) {
                try {
                    const value = JSON.parse(script.textContent || 'null');
                    const items = Array.isArray(value) ? value : [value];
                    for (const item of items) {
                        if (!item || item['@type'] !== 'Product') continue;
                        const offers = Array.isArray(item.offers) ? item.offers : [item.offers];
                        const offer = offers.find(Boolean);
                        if (offer && offer.availability) availability = String(offer.availability);
                    }
                } catch (_) {}
            }
            const purchaseControls = Array.from(document.querySelectorAll('button, a'))
                .filter((el) => {
                    const style = window.getComputedStyle(el);
                    const rect = el.getBoundingClientRect();
                    return style && style.display !== 'none' && style.visibility !== 'hidden'
                        && rect.width > 0 && rect.height > 0 && !el.disabled;
                })
                .some((el) => /^(add to cart|buy now)$/i.test(
                    (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim()
                ));
            return { availability, purchaseControls };
        }
        """
    )
    if isinstance(signals, dict):
        availability = str(signals.get("availability", "")).casefold()
        if availability.endswith("/instock") or availability == "instock":
            return "active"
        if availability.endswith("/outofstock") or availability == "outofstock":
            return "out_of_stock"
        if bool(signals.get("purchaseControls")):
            return "active"

    # Fallback for legacy pages without structured availability. Purchase
    # controls take precedence because unrelated product cards can say sold out.
    if re.search(r"(?i)(add to cart|buy now)", body_text or ""):
        return "active"
    if re.search(r"(?i)(out of stock|sold out)", body_text or ""):
        return "out_of_stock"
    return "unknown"


def save_pickaboo_failure_artifacts(
    page: Any,
    debug_identity: Dict[str, str],
    debug_dir: str = "debug_pickaboo",
) -> None:
    global PICKABOO_PRICE_FAIL_ARTIFACT_COUNT
    if PICKABOO_PRICE_FAIL_ARTIFACT_COUNT >= PICKABOO_PRICE_FAIL_ARTIFACT_LIMIT:
        return

    PICKABOO_PRICE_FAIL_ARTIFACT_COUNT += 1
    os.makedirs(debug_dir, exist_ok=True)
    safe_brand = sanitize_filename(debug_identity.get("brand", ""), "unknown_brand")
    safe_model = sanitize_filename(debug_identity.get("model", ""), "unknown_model")
    prefix = os.path.join(
        debug_dir,
        f"{safe_brand}_{safe_model}_{PICKABOO_PRICE_FAIL_ARTIFACT_COUNT}",
    )
    try:
        with open(f"{prefix}.html", "w", encoding="utf-8") as handle:
            handle.write(page.content())
        print(f"[PICKABOO DEBUG] Saved HTML: {prefix}.html")
    except Exception as exc:
        print(f"[PICKABOO DEBUG] Failed to save HTML: {exc}")

    try:
        page.screenshot(path=f"{prefix}.png", full_page=True)
        print(f"[PICKABOO DEBUG] Saved screenshot: {prefix}.png")
    except Exception as exc:
        print(f"[PICKABOO DEBUG] Failed to save screenshot: {exc}")

def extract_price_data(page_html: str) -> Dict[str, str]:
    soup = BeautifulSoup(page_html, "html.parser")

    product_price = ""
    original_price = ""
    stock_status = ""

    current_selectors = [
        "p.price",
        "span.price",
        "[data-testid='product-price']",
        ".price-box .price",
    ]
    original_selectors = [
        "p.actual-price",
        "span.actual-price",
        ".price-box .actual-price",
        "del",
    ]
    stock_selectors = [
        ".stock-status",
        ".availability",
        "[data-testid='stock-status']",
        ".product-status",
    ]

    for selector in current_selectors:
        node = soup.select_one(selector)
        if node and node.get_text(strip=True):
            product_price = clean_price(node.get_text(" ", strip=True))
            break

    for selector in original_selectors:
        node = soup.select_one(selector)
        if node and node.get_text(strip=True):
            original_price = clean_price(node.get_text(" ", strip=True))
            break

    for selector in stock_selectors:
        node = soup.select_one(selector)
        if node and node.get_text(strip=True):
            stock_status = clean_price(node.get_text(" ", strip=True))
            break

    return {
        "product_price": product_price,
        "original_price": original_price,
        "stock_status": stock_status,
    }


def normalize_memory(text: str) -> str:
    ram, storage = parse_memory_to_ram_storage(text)
    if ram and storage:
        return f"{ram}/{storage}"
    value = (text or "").lower()
    compact = re.sub(r"\s+", "", value)
    return compact




def parse_memory_to_ram_storage(text: str) -> Tuple[Optional[str], Optional[str]]:
    value = (text or "").lower().replace("＋", "+")
    value = re.sub(r"\s+", " ", value).strip()
    if not value:
        return (None, None)

    capacity_tokens = re.findall(r"(\d+)\s*(tb|gb)?", value)
    capacities = [
        int(number) * (1024 if unit == "tb" else 1)
        for number, unit in capacity_tokens
    ]
    if not capacities:
        return (None, None)

    # Apple and laptop pages often expose storage-only controls such as
    # "256GB", "1TB", or "512". Keep RAM unknown and normalize TB to GB.
    if len(capacities) == 1:
        return (None, str(capacities[0]))

    # PriceOye-like format: "256GB - 8GB RAM" => storage first then RAM.
    if "ram" in value and "-" in value:
        left_part, right_part = value.split("-", 1)
        left_tokens = re.findall(r"(\d+)\s*(tb|gb)?", left_part)
        right_tokens = re.findall(r"(\d+)\s*(tb|gb)?", right_part)
        if left_tokens and right_tokens:
            left_number, left_unit = left_tokens[0]
            right_number, right_unit = right_tokens[0]
            storage = str(int(left_number) * (1024 if left_unit == "tb" else 1))
            ram = str(int(right_number) * (1024 if right_unit == "tb" else 1))
            return (ram, storage)

    # sku_master format and related variants: "8/256", "8GB/256GB", "8GB + 256GB" => RAM first then storage.
    ram = str(capacities[0])
    storage = str(capacities[1])
    return (ram, storage)


def priceoye_memory_matches(requested_memory: str, candidate_memory: str) -> bool:
    requested_ram, requested_storage = parse_memory_to_ram_storage(requested_memory)
    candidate_ram, candidate_storage = parse_memory_to_ram_storage(candidate_memory)
    if not requested_storage or not candidate_storage:
        return False
    if requested_storage != candidate_storage:
        return False
    # iPhone/MacBook controls contain storage only. Android controls generally
    # include RAM, in which case require an exact RAM match to avoid collisions.
    if candidate_ram:
        return bool(requested_ram and requested_ram == candidate_ram)
    return True


def normalize_priceoye_product_title(value: str) -> str:
    normalized = (value or "").lower().replace("+", " plus ")
    tokens = re.findall(r"[a-z0-9]+", normalized)
    return " ".join(token for token in tokens if token not in {"4g", "5g"})


def _priceoye_title_tokens(value: str) -> List[str]:
    return normalize_priceoye_product_title(value).split()


def _priceoye_tokens_contain(haystack: List[str], needle: List[str]) -> bool:
    """True when needle appears in haystack starting and ending on word boundaries.

    Spaces and hyphens inside a model name are ignored ("A35-E" == "A35e"), but
    a match must start and end on a word boundary.
    """
    needle_compact = "".join(needle)
    haystack_compact = "".join(haystack)
    if not needle_compact or not haystack_compact:
        return False
    boundaries = {0}
    position = 0
    for token in haystack:
        position += len(token)
        boundaries.add(position)
    start = haystack_compact.find(needle_compact)
    while start != -1:
        if start in boundaries and start + len(needle_compact) in boundaries:
            return True
        start = haystack_compact.find(needle_compact, start + 1)
    return False


def _drop_inserted_generation_numbers(tokens: List[str]) -> List[str]:
    """Drop a bare number sitting before a word, e.g. "iPhone 17 Air" -> "iPhone Air"."""
    return [
        token
        for index, token in enumerate(tokens)
        if not (
            token.isdigit()
            and index + 1 < len(tokens)
            and tokens[index + 1].isalpha()
        )
    ]


def priceoye_product_title_matches(expected: str, actual: str) -> bool:
    """Check the PriceOye page is the SKU we asked for, tolerating naming differences.

    Accepted: brand prefixes ("ZTE Nubia A35e" for "Nubia A35-E"), case,
    spacing, hyphens, a 4G/5G suffix, and a generation number PriceOye adds to
    a name that has none ("Apple Iphone 17 Air" for "Apple iPhone Air").
    Rejected: a different model or variant ("Galaxy S26 Plus" for
    "Galaxy A57", "Poco M8" for "POCO M8 Pro").
    """
    expected_tokens = _priceoye_title_tokens(expected)
    actual_tokens = _priceoye_title_tokens(actual)
    if not expected_tokens or not actual_tokens:
        return True
    expected_joined = " ".join(expected_tokens)
    actual_joined = " ".join(actual_tokens)
    # Everything the original check accepted stays accepted.
    if expected_joined in actual_joined or actual_joined in expected_joined:
        return True
    if _priceoye_tokens_contain(actual_tokens, expected_tokens) or _priceoye_tokens_contain(
        expected_tokens, actual_tokens
    ):
        return True
    expected_has_number = any(any(char.isdigit() for char in token) for token in expected_tokens)
    if not expected_has_number:
        return _priceoye_tokens_contain(
            _drop_inserted_generation_numbers(actual_tokens), expected_tokens
        )
    return False


def extract_priceoye_variant_from_product_data(
    product_data: Any, requested_memory: str
) -> Dict[str, str]:
    if not isinstance(product_data, dict):
        return {}
    product_config = product_data.get("product_config")
    if not isinstance(product_config, dict):
        return {}
    data_prices = product_config.get("dataPrices")
    if not isinstance(data_prices, dict):
        return {}

    matching_offers: List[Tuple[str, Dict[str, Any]]] = []
    for color, sizes in data_prices.items():
        if not isinstance(sizes, dict):
            continue
        for candidate_memory, offers in sizes.items():
            if not priceoye_memory_matches(requested_memory, str(candidate_memory)):
                continue
            if not isinstance(offers, list):
                offers = [offers]
            for offer in offers:
                if isinstance(offer, dict):
                    matching_offers.append((str(color), offer))

    if not matching_offers:
        return {}

    def offer_price(item: Tuple[str, Dict[str, Any]]) -> int:
        parsed = parse_price_to_int(item[1].get("product_price", ""))
        return parsed if isinstance(parsed, int) and parsed > 0 else 10**18

    def is_in_stock(offer: Dict[str, Any]) -> bool:
        availability = str(offer.get("product_availability", "")).strip().lower()
        stock_qty = offer.get("stock_qty")
        availability_index = offer.get("product_availability_index")
        return (
            "in stock" in availability
            or availability_index in (1, "1")
            or (isinstance(stock_qty, (int, float)) and stock_qty > 0)
        )

    in_stock_offers = [item for item in matching_offers if is_in_stock(item[1])]
    candidates = in_stock_offers or matching_offers
    selected_color = str(product_config.get("selectedColor", ""))
    selected_color_candidates = [item for item in candidates if item[0] == selected_color]
    chosen_color, chosen = min(selected_color_candidates or candidates, key=offer_price)

    product_price = parse_price_to_int(chosen.get("product_price", ""))
    original_price = parse_price_to_int(chosen.get("retail_price", ""))
    if not isinstance(product_price, int) or product_price <= 0:
        return {}
    if not isinstance(original_price, int) or original_price < product_price:
        original_price = product_price

    return {
        "product_price": str(product_price),
        "original_price": str(original_price),
        "stock_status": "active" if in_stock_offers else "out_of_stock",
        "matched_memory": str(chosen.get("product_size", requested_memory)),
        "matched_color": chosen_color,
    }


def sanitize_filename(value: str, fallback: str) -> str:
    cleaned = re.sub(r"[\\/]+", "_", (value or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "", cleaned)
    cleaned = cleaned.strip("._-")
    return cleaned or fallback


def save_debug_artifacts(page: Any, screenshot_path: Optional[str] = None, html_path: Optional[str] = None) -> None:
    try:
        if screenshot_path:
            page.screenshot(path=screenshot_path, full_page=True)
            print(f"[DEBUG][PriceOye] Saved screenshot: {screenshot_path}")
    except Exception as exc:
        print(f"[DEBUG][PriceOye] Failed to save screenshot {screenshot_path}: {exc}")

    try:
        if html_path:
            with open(html_path, "w", encoding="utf-8") as handle:
                handle.write(page.content())
            print(f"[DEBUG][PriceOye] Saved HTML: {html_path}")
    except Exception as exc:
        print(f"[DEBUG][PriceOye] Failed to save HTML {html_path}: {exc}")


def collect_memory_click_candidates(page: Any) -> List[Dict[str, Any]]:
    script = """
    () => {
        const selectors = [
            'button',
            '[role="button"]',
            'label',
            'li',
            'a',
            'span',
            'div'
        ];
        const nodes = Array.from(document.querySelectorAll(selectors.join(',')));
        const isVisible = (el) => {
            const style = window.getComputedStyle(el);
            if (!style) return false;
            if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
            const rect = el.getBoundingClientRect();
            return rect.width > 0 && rect.height > 0;
        };
        const clickableNodeNames = new Set(['A', 'BUTTON', 'LABEL', 'INPUT', 'OPTION']);
        const output = [];
        for (const el of nodes) {
            if (!isVisible(el)) continue;
            const text = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
            if (!text) continue;
            const role = (el.getAttribute('role') || '').toLowerCase();
            const tabIndex = Number(el.getAttribute('tabindex') || '');
            const isClickable = clickableNodeNames.has(el.tagName) || role === 'button' || role === 'option' || !Number.isNaN(tabIndex);
            if (!isClickable) continue;
            output.push({
                tag: el.tagName.toLowerCase(),
                text,
                class_name: el.className || '',
                aria_label: el.getAttribute('aria-label') || ''
            });
        }
        return output;
    }
    """
    data = page.evaluate(script)
    if not isinstance(data, list):
        return []
    cleaned: List[Dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        cleaned.append(
            {
                "tag": clean_price(str(item.get("tag", ""))),
                "text": clean_price(str(item.get("text", ""))),
                "class_name": clean_price(str(item.get("class_name", ""))),
                "aria_label": clean_price(str(item.get("aria_label", ""))),
            }
        )
    return cleaned


def extract_prices_near_memory(text: str, memory: str) -> Dict[str, str]:
    if not text or not memory:
        return {}

    normalized_memory = normalize_memory(memory)
    if not normalized_memory or "/" not in normalized_memory:
        return {}

    ram, rom = normalized_memory.split("/", 1)
    memory_patterns = [
        rf"\b{ram}\s*/\s*{rom}\b",
        rf"\b{ram}\s*gb\s*\+\s*{rom}\s*gb\b",
        rf"\b{ram}\s*gb\s*ram\s*{rom}\s*gb\s*rom\b",
        rf"\b{ram}\s*gb\s*/\s*{rom}\s*gb\b",
    ]

    price_pattern = re.compile(r"Rs\.?\s*[\d,]+", re.I)
    compiled_patterns = [re.compile(p, re.I) for p in memory_patterns]

    best: Dict[str, str] = {}
    for pattern in compiled_patterns:
        for match in pattern.finditer(text):
            window_start = max(0, match.start() - 220)
            window_end = min(len(text), match.end() + 220)
            snippet = text[window_start:window_end]
            prices = [clean_price(p) for p in price_pattern.findall(snippet)]
            if not prices:
                continue
            best = {
                "product_price": prices[0],
                "original_price": prices[1] if len(prices) > 1 else "",
            }
            return best
    return best




def extract_prices_from_body_text_top(body_text: str) -> Tuple[str, str, List[str]]:
    if not body_text:
        return "", "", []

    # Prefer the top product section first.
    top_window = body_text[:4500]
    price_pattern = re.compile(r"Rs\.?\s*[\d,]+", re.I)
    matches = [clean_price(m) for m in price_pattern.findall(top_window)]

    if len(matches) < 2:
        full_matches = [clean_price(m) for m in price_pattern.findall(body_text)]
        if len(full_matches) > len(matches):
            matches = full_matches

    product_price = matches[0] if matches else ""
    original_price = ""
    if len(matches) > 1:
        unique_prices = []
        for item in matches:
            if item not in unique_prices:
                unique_prices.append(item)
        if len(unique_prices) > 1:
            original_price = unique_prices[1]
        else:
            original_price = matches[1]

    return product_price, original_price, matches


def extract_variant_map_from_scripts(html_or_scripts: str) -> Dict[str, Dict[str, str]]:
    variant_map: Dict[str, Dict[str, str]] = {}
    if not html_or_scripts:
        return variant_map

    soup = BeautifulSoup(html_or_scripts, "html.parser")
    script_texts = [s.get_text(" ", strip=False) for s in soup.find_all("script")]
    if not script_texts:
        script_texts = [html_or_scripts]
    source_text = "\n".join(script_texts + [html_or_scripts])

    memory_token = r"(4\s*/\s*64|4\s*/\s*128|6\s*/\s*128|8\s*/\s*128|8\s*/\s*256|12\s*/\s*256|12\s*/\s*512|16\s*/\s*512|\d+\s*gb\s*\+\s*\d+\s*gb|\d+\s*gb\s*ram\s*\d+\s*gb\s*rom|\d+\s*gb\s*/\s*\d+\s*gb)"
    pair_pattern = re.compile(
        rf"(?P<memory>{memory_token}).{{0,220}}?(?P<price>Rs\.?\s*[\d,]+)(?:.{{0,120}}?(?P<orig>Rs\.?\s*[\d,]+))?(?:.{{0,220}}?(?P<url>https?://[^\s\"'<>]+))?",
        re.I | re.S,
    )

    for match in pair_pattern.finditer(source_text):
        mem = normalize_memory(match.group("memory"))
        if not mem:
            continue
        if mem in variant_map and variant_map[mem].get("product_price"):
            continue
        variant_map[mem] = {
            "product_price": clean_price(match.group("price") or ""),
            "original_price": clean_price(match.group("orig") or ""),
            "url": clean_price(match.group("url") or ""),
        }

    return variant_map


def get_visible_texts_for_selector(page: Any, selector: str) -> List[str]:
    script = """
    (selector) => {
        const nodes = Array.from(document.querySelectorAll(selector));
        const isVisible = (el) => {
            const style = window.getComputedStyle(el);
            if (!style) return false;
            if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
            const rect = el.getBoundingClientRect();
            return rect.width > 0 && rect.height > 0;
        };

        const output = [];
        for (const el of nodes) {
            if (!isVisible(el)) continue;
            const text = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
            if (text) output.push(text);
        }
        return output;
    }
    """
    values = page.evaluate(script, selector)
    if not isinstance(values, list):
        return []
    return [clean_price(str(v)) for v in values if clean_price(str(v))]


def get_memory_debug_matches(text: str) -> List[Dict[str, str]]:
    pattern = re.compile(r"(4\s*/\s*64|4\s*/\s*128|6\s*/\s*128|8\s*/\s*128|8\s*/\s*256|12\s*/\s*256|12\s*/\s*512)", re.I)
    matches: List[Dict[str, str]] = []
    for match in pattern.finditer(text):
        start = max(0, match.start() - 150)
        end = min(len(text), match.end() + 150)
        snippet = clean_price(text[start:end])
        matches.append(
            {
                "match": clean_price(match.group(0)),
                "snippet": snippet,
            }
        )
    return matches


def parse_memory_variants(page: Any) -> List[Tuple[str, str]]:
    """Returns [(memory_text, linked_price_text), ...] found on the page."""
    variants: List[Tuple[str, str]] = []
    memory_pattern = re.compile(r"\b\d+\s*/\s*\d+\b")
    # Gather from likely interactive controls and text containers.
    candidate_selectors = [
        "button",
        "[role='button']",
        "label",
        "li",
        "a",
        "span",
        "div",
    ]

    for selector in candidate_selectors:
        locator = page.locator(selector)
        count = min(locator.count(), 250)
        for i in range(count):
            text = clean_price(locator.nth(i).inner_text())
            memory_match = memory_pattern.search(text)
            if not memory_match:
                continue
            memory = clean_price(memory_match.group(0))
            price_match = re.search(r"Rs\.?\s?[\d,]+", text)
            linked_price = clean_price(price_match.group(0)) if price_match else ""
            pair = (memory, linked_price)
            if pair not in variants:
                variants.append(pair)

    return variants


def crawl_priceoye_page(
    browser_context: Any,
    product_url: str,
    memory: str = "",
    is_variant_sku: bool = False,
    force_debug_artifacts: bool = False,
    debug_identity: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    page = browser_context.new_page()
    try:
        os.makedirs("debug_screenshots", exist_ok=True)
        page.goto(product_url, wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(5000)

        body_text = page.locator("body").inner_text()
        html = page.content()
        scripts_text = page.evaluate(
            """() => Array.from(document.querySelectorAll('script'))
                .map((s) => s.textContent || '')
                .join('\\n')"""
        )
        body_text_lower = body_text.lower()

        normalized_requested_memory = normalize_memory(memory)
        current_url = page.url
        visible_button_texts = get_visible_texts_for_selector(page, "button, [role='button']")
        visible_link_texts = get_visible_texts_for_selector(page, "a")
        memory_debug_matches = get_memory_debug_matches(body_text)

        print(f"[DEBUG][PriceOye] Crawling URL (input): {product_url}")
        print(f"[DEBUG][PriceOye] Current page URL: {current_url}")
        print(f"[DEBUG][PriceOye] Requested memory from sku_master: {memory or '(blank)'}")
        print(f"[DEBUG][PriceOye] Visible body text (first 5000 chars):\n{body_text[:5000]}")
        print(f"[DEBUG][PriceOye] All visible button texts ({len(visible_button_texts)}): {visible_button_texts}")
        print(f"[DEBUG][PriceOye] All visible link texts ({len(visible_link_texts)}): {visible_link_texts}")
        print(
            "[DEBUG][PriceOye] Memory-pattern visible snippets: "
            f"{[m.get('match', '') for m in memory_debug_matches]}"
        )
        for idx, item in enumerate(memory_debug_matches, start=1):
            print(
                "[DEBUG][PriceOye] Memory match context "
                f"#{idx} [{item.get('match', '')}] (~300 chars): {item.get('snippet', '')}"
            )

        requested_ram, requested_storage = parse_memory_to_ram_storage(memory)
        print(f"[DEBUG][PriceOye] requested memory: {memory or '(blank)'}")
        print(f"[DEBUG][PriceOye] normalized requested memory: {normalized_requested_memory or '(blank)'}")
        print(
            "[DEBUG][PriceOye] requested memory parsed as "
            f"RAM={requested_ram or 'unknown'}, storage={requested_storage or 'unknown'}"
        )
        safe_brand = sanitize_filename((debug_identity or {}).get("brand", ""), "unknown_brand")
        safe_model = sanitize_filename(
            (debug_identity or {}).get("model", "") or product_url.rstrip("/").split("/")[-1],
            "unknown_model",
        )
        safe_memory = sanitize_filename(memory or "default", "default_memory")
        debug_prefix = os.path.join("debug_screenshots", f"{safe_brand}_{safe_model}_{safe_memory}")

        # PriceOye publishes the complete color/size offer matrix in
        # window.product_data. Reading it directly is both more reliable and
        # faster than clicking a control and scraping arbitrary body prices.
        product_data = page.evaluate(
            """() => {
                const config = window.product_data?.product_config;
                if (!config) return null;
                return {
                    product_config: {
                        dataPrices: config.dataPrices || null,
                        selectedColor: config.selectedColor || ''
                    },
                    product_title: window.product_data?.dataSet?.title || ''
                };
            }"""
        )
        product_config = product_data.get("product_config", {}) if isinstance(product_data, dict) else {}
        has_variant_catalog = isinstance(product_config.get("dataPrices"), dict)
        if normalized_requested_memory and has_variant_catalog:
            expected_title = str((debug_identity or {}).get("model", "")).strip()
            actual_title = str(product_data.get("product_title", "")).strip()
            if not priceoye_product_title_matches(expected_title, actual_title):
                print(
                    "[DEBUG][PriceOye] Product title mismatch: "
                    f"expected={expected_title}, actual={actual_title}"
                )
                return {
                    "product_price": "",
                    "original_price": "",
                    "stock_status": "unknown",
                    "error_message": (
                        f"PriceOye product mismatch: expected {expected_title}, got {actual_title}"
                    ),
                }
            catalog_result = extract_priceoye_variant_from_product_data(product_data, memory)
            if force_debug_artifacts:
                save_debug_artifacts(
                    page,
                    screenshot_path=f"{debug_prefix}_catalog.png",
                    html_path=f"{debug_prefix}.html",
                )
            if catalog_result:
                print(
                    "[DEBUG][PriceOye] Product catalog match: "
                    f"requested={memory}, matched={catalog_result.get('matched_memory', '')}, "
                    f"color={catalog_result.get('matched_color', '')}, "
                    f"product_price={catalog_result.get('product_price', '')}, "
                    f"original_price={catalog_result.get('original_price', '')}, "
                    f"stock_status={catalog_result.get('stock_status', '')}"
                )
                return catalog_result
            print(f"[DEBUG][PriceOye] Product catalog has no exact variant for {memory}")
            return {
                "product_price": "",
                "original_price": "",
                "stock_status": "unknown",
                "error_message": f"Requested memory {memory} not found in PriceOye product catalog",
            }

        parsed_data = extract_price_data(html)
        base_product_price = parsed_data.get("product_price", "")
        base_original_price = parsed_data.get("original_price", "")
        _, _, before_matches = extract_prices_from_body_text_top(body_text)
        print(f"[DEBUG][PriceOye] body_text sample before click: {body_text[:500]}")
        print(f"[DEBUG][PriceOye] matched prices before click: {before_matches[:10]}")
        fallback_used = False
        error_message = ""
        selected_button_text_after_click = ""
        matched_button_text = ""
        if force_debug_artifacts:
            save_debug_artifacts(page, screenshot_path=f"{debug_prefix}_before.png")

        if normalized_requested_memory:
            candidates = collect_memory_click_candidates(page)
            print(f"[DEBUG][PriceOye] Candidate clickable memory elements ({len(candidates)}):")
            for idx, candidate in enumerate(candidates, start=1):
                print(
                    "[DEBUG][PriceOye] candidate "
                    f"#{idx} tag={candidate.get('tag', '')} "
                    f"text={candidate.get('text', '')} "
                    f"class={candidate.get('class_name', '')} "
                    f"aria-label={candidate.get('aria_label', '')}"
                )

            matched_candidate: Optional[Dict[str, Any]] = None
            for candidate in candidates:
                candidate_text = candidate.get("text", "")
                candidate_ram, candidate_storage = parse_memory_to_ram_storage(candidate_text)
                print(
                    "[DEBUG][PriceOye] candidate button text: "
                    f"{candidate_text}"
                )
                print(
                    "[DEBUG][PriceOye] candidate parsed RAM/storage: "
                    f"RAM={candidate_ram or 'unknown'}, storage={candidate_storage or 'unknown'}"
                )
                if (
                    requested_ram
                    and requested_storage
                    and candidate_ram == requested_ram
                    and candidate_storage == requested_storage
                ):
                    matched_candidate = candidate
                    matched_button_text = candidate_text
                    break

            if matched_candidate:
                clicked_text = matched_candidate.get("text", "")
                print(f"[DEBUG][PriceOye] matched button text: {clicked_text}")
                print(f"[DEBUG][PriceOye] price before click: {base_product_price}")
                selector = (
                    f"{matched_candidate.get('tag', '')}"
                    f"{'.' + '.'.join([c for c in matched_candidate.get('class_name', '').split() if c]) if matched_candidate.get('class_name', '') else ''}"
                )
                clicked = False

                if selector:
                    locator = page.locator(selector).filter(has_text=clicked_text).first
                    if locator.count() > 0:
                        locator.click(timeout=5000)
                        clicked = True

                if not clicked:
                    locator = page.locator("*").filter(has_text=clicked_text).first
                    if locator.count() > 0:
                        locator.click(timeout=5000)
                        clicked = True

                page.wait_for_timeout(3000)
                if force_debug_artifacts:
                    save_debug_artifacts(
                        page,
                        screenshot_path=f"{debug_prefix}_after.png",
                        html_path=f"{debug_prefix}.html",
                    )
                refreshed_body_text = page.locator("body").inner_text()
                selected_button_texts = collect_memory_click_candidates(page)
                selected_button_text_after_click = ""
                for item in selected_button_texts:
                    classes = (item.get("class_name", "") or "").lower()
                    if any(flag in classes for flag in ["active", "selected", "current", "checked"]):
                        selected_button_text_after_click = item.get("text", "")
                        break
                refreshed_html = page.content()
                refreshed_data = extract_price_data(refreshed_html)
                body_product_price, body_original_price, after_matches = extract_prices_from_body_text_top(refreshed_body_text)
                print(f"[DEBUG][PriceOye] body_text sample after click: {refreshed_body_text[:500]}")
                print(f"[DEBUG][PriceOye] matched prices after click: {after_matches[:10]}")
                price_after_click = body_product_price or refreshed_data.get("product_price", "")
                original_after_click = body_original_price or refreshed_data.get("original_price", "")

                if (
                    price_after_click == base_product_price
                    and original_after_click == base_original_price
                    and clicked
                ):
                    if selector:
                        js_locator = page.locator(selector).filter(has_text=clicked_text).first
                    else:
                        js_locator = page.locator("*").filter(has_text=clicked_text).first
                    if js_locator.count() > 0:
                        js_locator.evaluate("el => el.click()")
                        page.wait_for_timeout(3000)
                        refreshed_body_text = page.locator("body").inner_text()
                        refreshed_html = page.content()
                        refreshed_data = extract_price_data(refreshed_html)
                        body_product_price, body_original_price, after_matches = extract_prices_from_body_text_top(refreshed_body_text)
                        print(f"[DEBUG][PriceOye] body_text sample after click (js): {refreshed_body_text[:500]}")
                        print(f"[DEBUG][PriceOye] matched prices after click (js): {after_matches[:10]}")
                        price_after_click = body_product_price or refreshed_data.get("product_price", "")
                        original_after_click = body_original_price or refreshed_data.get("original_price", "")

                print(f"[DEBUG][PriceOye] price after click: {price_after_click}")
                print(f"[DEBUG][PriceOye] selected button text after click: {selected_button_text_after_click or '(unknown)'}")
                print(
                    "[DEBUG][PriceOye] Click result: "
                    f"requested memory={memory}, "
                    f"clicked element text={clicked_text}, "
                    f"price before click={base_product_price}, "
                    f"price after click={price_after_click}"
                )

                parsed_data["product_price"] = price_after_click or base_product_price
                parsed_data["original_price"] = original_after_click or base_original_price
                if requested_ram and requested_storage:
                    selected_ram, selected_storage = parse_memory_to_ram_storage(selected_button_text_after_click)
                    if (
                        selected_button_text_after_click
                        and (selected_ram != requested_ram or selected_storage != requested_storage)
                    ):
                        error_message = "Selected memory validation uncertain"
                    elif not selected_button_text_after_click:
                        error_message = "Selected memory validation uncertain"

                if (
                    price_after_click == base_product_price
                    and original_after_click == base_original_price
                    and not error_message
                ):
                    error_message = f"Matched memory {memory} but price did not change"
            else:
                fallback_used = True
                error_message = f"Memory clickable element not found for {memory}; fallback default price used"

        stock_status = "unknown"
        matched_keyword = ""
        out_of_stock_keywords = ["out of stock", "sold out", "unavailable"]
        active_keywords = ["add to cart", "buy now", "available", "in stock"]

        for keyword in out_of_stock_keywords:
            if keyword in body_text_lower:
                stock_status = "out_of_stock"
                matched_keyword = keyword
                break

        if stock_status == "unknown":
            for keyword in active_keywords:
                if keyword in body_text_lower:
                    stock_status = "active"
                    matched_keyword = keyword
                    break

        parsed_data["stock_status"] = stock_status
        print(f"[DEBUG][PriceOye] Stock status matched keyword: {matched_keyword or 'none'}")

        fallback_product_from_body, fallback_original_from_body, normalized_matches = extract_prices_from_body_text_top(body_text)
        print(f"[DEBUG][PriceOye] Regex matched prices: {normalized_matches}")

        if fallback_product_from_body and not parsed_data.get("product_price"):
            parsed_data["product_price"] = fallback_product_from_body
        if fallback_original_from_body and not parsed_data.get("original_price"):
            parsed_data["original_price"] = fallback_original_from_body

        if error_message:
            parsed_data["error_message"] = error_message

        print(f"[DEBUG][PriceOye] fallback_used: {'yes' if fallback_used else 'no'}")
        print(f"[DEBUG][PriceOye] requested memory: {memory or '(blank)'}")
        print(f"[DEBUG][PriceOye] matched button text: {matched_button_text if normalized_requested_memory else '(n/a)'}")
        print(f"[DEBUG][PriceOye] selected button text after click: {selected_button_text_after_click or '(n/a)'}")
        print(f"[DEBUG][PriceOye] final product_price: {parsed_data.get('product_price', '')}")
        print(f"[DEBUG][PriceOye] final original_price: {parsed_data.get('original_price', '')}")
        print(f"[DEBUG][PriceOye] final stock_status: {parsed_data.get('stock_status', '')}")
        print(
            "[DEBUG][PriceOye] Parsed prices summary: "
            f"product_price={parsed_data.get('product_price', '')}, "
            f"original_price={parsed_data.get('original_price', '')}"
        )
        print(f"[DEBUG][PriceOye] Final stock_status: {parsed_data.get('stock_status', '')}")

        if (
            not parsed_data.get("product_price")
            and not parsed_data.get("original_price")
            and not parsed_data.get("stock_status")
        ):
            with open("debug_output.txt", "w", encoding="utf-8") as debug_file:
                debug_file.write(body_text)
            print("[DEBUG][PriceOye] Parsing failed. Saved full body text to debug_output.txt")

        return parsed_data
    except PlaywrightTimeoutError:
        return {
            "product_price": "",
            "original_price": "",
            "stock_status": "unknown",
            "error_message": "Timeout while loading page",
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "product_price": "",
            "original_price": "",
            "stock_status": "unknown",
            "error_message": f"Crawl failed: {exc}",
        }
    finally:
        if force_debug_artifacts:
            safe_brand = sanitize_filename((debug_identity or {}).get("brand", ""), "unknown_brand")
            safe_model = sanitize_filename(
                (debug_identity or {}).get("model", "") or product_url.rstrip("/").split("/")[-1],
                "unknown_model",
            )
            safe_memory = sanitize_filename(memory or "default", "default_memory")
            debug_prefix = os.path.join("debug_screenshots", f"{safe_brand}_{safe_model}_{safe_memory}")
            save_debug_artifacts(
                page,
                screenshot_path=f"{debug_prefix}_after.png",
                html_path=f"{debug_prefix}.html",
            )
        page.close()


DARAZ_PRICE_PATTERN = re.compile(r"(?i)(?:৳|rs\.?|pkr|tk|bdt)\s*[\d,]+")
DARAZ_PRIMARY_PRICE_SELECTOR = ".pdp-price_type_normal"
DARAZ_CURRENT_PRICE_SELECTORS = [
    ".pdp-product-price .pdp-price_type_normal",
    ".pdp-price_type_normal",
    ".pdp-price",
    "[class*='pdp-price_type_normal']",
    "[class*='product-price']",
    "[class*='sale-price']",
]
# Daraz fills the price in from a separate request after the page opens; on a slow
# connection that takes well over the few seconds the page itself needs.
DARAZ_PRICE_WAIT_SECONDS = float(os.getenv("DARAZ_PRICE_WAIT_SECONDS", "25"))
DARAZ_PRICE_POLL_MS = 500
# The "unusual traffic" notice is an iframe, so its text is not in the page body.
DARAZ_BLOCK_SELECTOR = "iframe[src*='/punish/']"
DARAZ_BLOCKED_ERROR = "Blocked by Daraz (unusual traffic); crawl not bypassed"
DARAZ_SKIPPED_ERROR = "Skipped: Daraz blocked this run (unusual traffic)"
DARAZ_BLOCK_LIMIT = 3
DARAZ_MIN_SUCCESS_RATE = float(os.getenv("DARAZ_MIN_SUCCESS_RATE", "80"))
DARAZ_PRICE_FAIL_ARTIFACT_COUNT = 0
DARAZ_PRICE_FAIL_ARTIFACT_LIMIT = 5
DARAZ_ORIGINAL_PRICE_SELECTORS = [
    "del",
    "s",
    ".pdp-price_type_deleted",
    "[class*='pdp-price_type_deleted']",
    "[class*='original-price']",
    "[class*='old-price']",
    "[class*='regular-price']",
]


def parse_daraz_price_to_int(value: Any) -> Any:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return value

    text = str(value).replace("\xa0", " ")
    match = DARAZ_PRICE_PATTERN.search(text)
    if match:
        text = match.group(0)
    text = re.sub(r"(?i)(rs|pkr|tk|bdt)\.?\s*", "", text)
    text = text.replace("৳", "")
    text = text.replace(",", "")
    text = re.sub(r"\s+", "", text)
    if not text or not text.isdigit():
        return ""
    try:
        return int(text)
    except ValueError:
        return ""


def first_daraz_price_to_int(text: str) -> Any:
    for match in DARAZ_PRICE_PATTERN.finditer(text or ""):
        parsed = parse_daraz_price_to_int(match.group(0))
        if isinstance(parsed, int) and parsed > 0:
            return parsed
    return ""


def get_visible_daraz_texts(page: Any, selectors: List[str]) -> List[Dict[str, str]]:
    values = page.evaluate(
        r"""
        (selectors) => {
            const nodes = Array.from(document.querySelectorAll(selectors.join(',')));
            const isVisible = (el) => {
                const style = window.getComputedStyle(el);
                if (!style) return false;
                if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
                const rect = el.getBoundingClientRect();
                return rect.width > 0 && rect.height > 0;
            };
            return nodes
                .filter(isVisible)
                .map((el) => ({
                    text: (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim(),
                    class_name: String(el.className || ''),
                    tag_name: String(el.tagName || '').toLowerCase()
                }))
                .filter((item) => item.text);
        }
        """,
        selectors,
    )
    if not isinstance(values, list):
        return []

    output: List[Dict[str, str]] = []
    for item in values:
        if not isinstance(item, dict):
            continue
        output.append(
            {
                "text": clean_price(str(item.get("text", ""))),
                "class_name": clean_price(str(item.get("class_name", ""))),
                "tag_name": clean_price(str(item.get("tag_name", ""))),
            }
        )
    return output


def read_daraz_selector_price(page: Any) -> str:
    value = page.evaluate(
        r"""
        ({ primarySelector, selectors }) => {
            const normalize = (text) => (text || '').replace(/\s+/g, ' ').trim();
            const primary = normalize(document.querySelector(primarySelector)?.innerText);
            if (primary) return primary;

            for (const selector of selectors) {
                const nodes = Array.from(document.querySelectorAll(selector));
                for (const el of nodes) {
                    const text = normalize(el.innerText || el.textContent);
                    if (text) return text;
                }
            }
            return '';
        }
        """,
        {"primarySelector": DARAZ_PRIMARY_PRICE_SELECTOR, "selectors": DARAZ_CURRENT_PRICE_SELECTORS},
    )
    return clean_price(str(value)) if value else ""


def is_daraz_blocked(page: Any) -> bool:
    return page.locator(DARAZ_BLOCK_SELECTOR).count() > 0


def extract_daraz_product_price(page: Any) -> Tuple[str, Any]:
    """Wait for the price, returning as soon as it shows or Daraz blocks the page."""
    deadline = time.monotonic() + DARAZ_PRICE_WAIT_SECONDS
    while True:
        selector_price = read_daraz_selector_price(page)
        parsed_price = first_daraz_price_to_int(selector_price)
        if isinstance(parsed_price, int):
            return selector_price, parsed_price
        if time.monotonic() >= deadline or is_daraz_blocked(page):
            return selector_price, ""
        page.wait_for_timeout(DARAZ_PRICE_POLL_MS)


def daraz_success_problem(success: int, unavailable: int, total: int) -> str:
    """Describe a run whose Daraz price coverage is too low, or return an empty string.

    Pages Daraz reports as 404 have no price to find, so they are left out.
    """
    expected = total - unavailable
    if expected <= 0:
        return ""
    rate = success / expected * 100
    if rate >= DARAZ_MIN_SUCCESS_RATE:
        return ""
    return (
        f"Daraz prices found for {success} of {expected} available pages "
        f"({rate:.0f}%, minimum {DARAZ_MIN_SUCCESS_RATE:.0f}%)"
    )


def save_daraz_price_failure_artifacts(
    page: Any, debug_identity: Dict[str, str], debug_dir: str = "debug_daraz"
) -> None:
    global DARAZ_PRICE_FAIL_ARTIFACT_COUNT
    if DARAZ_PRICE_FAIL_ARTIFACT_COUNT >= DARAZ_PRICE_FAIL_ARTIFACT_LIMIT:
        return

    DARAZ_PRICE_FAIL_ARTIFACT_COUNT += 1
    os.makedirs(debug_dir, exist_ok=True)
    safe_country = sanitize_filename(debug_identity.get("country", ""), "unknown_country")
    safe_brand = sanitize_filename(debug_identity.get("brand", ""), "unknown_brand")
    safe_model = sanitize_filename(debug_identity.get("model", ""), "unknown_model")
    prefix = os.path.join(
        debug_dir,
        f"{safe_country}_{safe_brand}_{safe_model}_{DARAZ_PRICE_FAIL_ARTIFACT_COUNT}",
    )
    html_path = f"{prefix}.html"
    screenshot_path = f"{prefix}.png"
    try:
        with open(html_path, "w", encoding="utf-8") as handle:
            handle.write(page.content())
        print(f"[DARAZ DEBUG] Saved HTML: {html_path}")
    except Exception as exc:
        print(f"[DARAZ DEBUG] Failed to save HTML {html_path}: {exc}")

    try:
        page.screenshot(path=screenshot_path, full_page=True)
        print(f"[DARAZ DEBUG] Saved screenshot: {screenshot_path}")
    except Exception as exc:
        print(f"[DARAZ DEBUG] Failed to save screenshot {screenshot_path}: {exc}")


def log_daraz_price_failure_debug(
    page: Any,
    product_url: str,
    navigation_status: Optional[int],
    raw_body_text: str,
) -> None:
    body_text_lower = raw_body_text.lower()
    print("[DARAZ DEBUG] Product price not parsed")
    print(f"[DARAZ DEBUG] input_product_url={product_url}")
    print(f"[DARAZ DEBUG] final_page_url={page.url}")
    status_text = navigation_status if navigation_status is not None else "unavailable"
    print(f"[DARAZ DEBUG] navigation_status={status_text}")
    print(f"[DARAZ DEBUG] page_title={clean_price(page.title())}")
    print(f"[DARAZ DEBUG] body_text_length={len(raw_body_text)}")
    print(f"[DARAZ DEBUG] visible_body_text_first_2000={raw_body_text[:2000]}")
    for marker in [
        "captcha",
        "verify",
        "access denied",
        "robot",
        "unusual traffic",
        "out of stock",
        "buy now",
        "add to cart",
    ]:
        print(f"[DARAZ DEBUG] body_contains[{marker}]={marker in body_text_lower}")

    for selector in DARAZ_CURRENT_PRICE_SELECTORS:
        values = [item["text"] for item in get_visible_daraz_texts(page, [selector])]
        print("[DARAZ DEBUG]")
        print(f"selector={selector}")
        print(f"values={values}")

    price_candidates = [clean_price(match.group(0)) for match in DARAZ_PRICE_PATTERN.finditer(raw_body_text)]
    print(f"[DARAZ DEBUG] raw_price_candidates={price_candidates[:20]}")

    script_diagnostics = page.evaluate(
        r"""
        () => {
            const normalize = (text) => (text || '').replace(/\s+/g, ' ').trim();
            const shorten = (text) => normalize(text).slice(0, 500);
            const ldJson = Array.from(document.querySelectorAll('script[type="application/ld+json"]'))
                .map((script) => shorten(script.textContent))
                .filter(Boolean);
            const priceKeys = /salePrice|originalPrice|offerPrice|price/i;
            const aroundPriceKey = (text) => {
                const match = priceKeys.exec(text);
                if (!match) return '';
                return normalize(text.slice(Math.max(0, match.index - 150), match.index + 350));
            };
            const priceScripts = Array.from(document.querySelectorAll('script'))
                .map((script) => script.textContent || '')
                .filter((text) => priceKeys.test(text))
                .map(aroundPriceKey)
                .filter(Boolean);
            return { ldJson: ldJson.slice(0, 10), priceScripts: priceScripts.slice(0, 10) };
        }
        """
    )
    print(f"[DARAZ DEBUG] json_ld_snippets={script_diagnostics.get('ldJson', [])}")
    print(f"[DARAZ DEBUG] price_script_snippets={script_diagnostics.get('priceScripts', [])}")


def extract_daraz_original_price(page: Any, product_price: Any) -> Any:
    for item in get_visible_daraz_texts(page, DARAZ_ORIGINAL_PRICE_SELECTORS):
        parsed = first_daraz_price_to_int(item.get("text", ""))
        if isinstance(parsed, int) and parsed > 0:
            return parsed
    return product_price if isinstance(product_price, int) else ""


def parse_daraz(
    browser_context: Any,
    product_url: str,
    debug_identity: Optional[Dict[str, str]] = None,
    debug_dir: str = "debug_daraz",
) -> Dict[str, Any]:
    page = browser_context.new_page()
    try:
        response = page.goto(product_url, wait_until="domcontentloaded", timeout=30000)
        raw_body_text = page.locator("body").inner_text()
        body_text = clean_price(raw_body_text)

        captcha_markers = ("captcha", "verify you are human", "unusual traffic", "robot check")
        if any(marker in body_text.lower() for marker in captcha_markers):
            save_daraz_price_failure_artifacts(page, debug_identity or {}, debug_dir)
            return {
                "product_price": "",
                "original_price": "",
                "stock_status": "unknown",
                "voucher_amount": 0,
                "effective_price": "",
                "error_message": "CAPTCHA detected; crawl not bypassed",
            }

        title = clean_price(page.title()).casefold()
        unavailable_markers = (
            "we're sorry, an error has occurred",
            "we’re sorry, an error has occurred",
            "we seem to have lost this page",
        )
        if (response is not None and response.status == 404) or "error" in title or any(
            marker in body_text.casefold() for marker in unavailable_markers
        ):
            return {
                "product_price": "",
                "original_price": "",
                "stock_status": "unknown",
                "voucher_amount": 0,
                "effective_price": "",
                "error_message": "Daraz PDP unavailable / 404",
            }

        # Only inspect product-price selectors after ruling out Daraz error pages;
        # those pages can contain unrelated recommendation-card prices.
        selector_price, product_price = extract_daraz_product_price(page)
        print(
            f"[DARAZ PRICE DEBUG] url={product_url} "
            f"selector_price={selector_price} parsed_price={product_price}"
        )

        stock_status = "unknown"
        if re.search(r"(?i)(out of stock|sold out|this item is no longer available)", body_text):
            stock_status = "out_of_stock"
        elif re.search(r"(?i)(buy now|add to cart|almost sold out)", body_text):
            stock_status = "active"

        if not isinstance(product_price, int):
            blocked = is_daraz_blocked(page)
            log_daraz_price_failure_debug(
                page,
                product_url,
                response.status if response is not None else None,
                raw_body_text,
            )
            save_daraz_price_failure_artifacts(page, debug_identity or {}, debug_dir)
            return {
                "product_price": "",
                "original_price": "",
                "stock_status": "unknown",
                "voucher_amount": 0,
                "effective_price": "",
                "error_message": DARAZ_BLOCKED_ERROR if blocked else "Product price not parsed",
            }

        original_price = extract_daraz_original_price(page, product_price)
        if not isinstance(original_price, int):
            original_price = product_price

        return {
            "product_price": product_price,
            "original_price": original_price,
            "stock_status": stock_status,
            "voucher_amount": 0,
            "effective_price": product_price,
            "final_url": page.url,
        }
    except PlaywrightTimeoutError:
        print(f"[DARAZ PRICE DEBUG] url={product_url} selector_price= parsed_price=")
        save_daraz_price_failure_artifacts(page, debug_identity or {}, debug_dir)
        return {
            "product_price": "",
            "original_price": "",
            "stock_status": "unknown",
            "voucher_amount": 0,
            "effective_price": "",
            "error_message": "Timeout while loading page",
        }
    except Exception as exc:  # noqa: BLE001
        print(f"[DARAZ PRICE DEBUG] url={product_url} selector_price= parsed_price=")
        save_daraz_price_failure_artifacts(page, debug_identity or {}, debug_dir)
        return {
            "product_price": "",
            "original_price": "",
            "stock_status": "unknown",
            "voucher_amount": 0,
            "effective_price": "",
            "error_message": f"Crawl failed: {exc}",
        }
    finally:
        page.close()


def crawl_pickaboo_page(
    browser_context: Any,
    product_url: str,
    debug_identity: Optional[Dict[str, str]] = None,
    debug_dir: str = "debug_pickaboo",
) -> Dict[str, Any]:
    started_at = time.monotonic()
    page = browser_context.new_page()
    try:
        page.set_default_navigation_timeout(PICKABOO_NAVIGATION_TIMEOUT_MS)
        page.set_default_timeout(PICKABOO_PARSE_TIMEOUT_MS)
        response = page.goto(
            product_url,
            wait_until="domcontentloaded",
            timeout=PICKABOO_NAVIGATION_TIMEOUT_MS,
        )
        page.wait_for_timeout(PICKABOO_POST_GOTO_WAIT_MS)

        navigation_status = response.status if response is not None else None
        if navigation_status is not None and navigation_status >= 400:
            print(
                f"[PICKABOO DEBUG] HTTP {navigation_status} | "
                f"input_url={product_url} | final_url={page.url}"
            )
            save_pickaboo_failure_artifacts(page, debug_identity or {}, debug_dir)
            return {
                "product_price": "",
                "original_price": "",
                "stock_status": "unknown",
                "voucher_amount": 0,
                "effective_price": "",
                "error_message": f"Pickaboo HTTP {navigation_status} blocked",
            }

        elapsed_ms = int((time.monotonic() - started_at) * 1000)
        if elapsed_ms >= PICKABOO_MAX_PROCESSING_SECONDS * 1000:
            raise PlaywrightTimeoutError("Pickaboo SKU processing exceeded max time")
        remaining_ms = max(1, (PICKABOO_MAX_PROCESSING_SECONDS * 1000) - elapsed_ms)
        page.set_default_timeout(min(PICKABOO_PARSE_TIMEOUT_MS, remaining_ms))

        raw_body_text = page.locator("body").inner_text()
        body_text = clean_price(raw_body_text)

        attr_values = page.evaluate(
            """() => Array.from(document.querySelectorAll('img'))
                .flatMap((img) => [img.getAttribute('alt') || '', img.getAttribute('title') || ''])
                .filter(Boolean)
            """
        )
        attr_text = clean_price(" ".join([str(v) for v in attr_values])) if isinstance(attr_values, list) else ""
        combined_text = clean_price(f"{body_text} {attr_text}")

        stock_status = extract_pickaboo_stock_status(page, raw_body_text)

        # Out-of-stock PDPs can still contain insurance, add-on, or installment
        # amounts. Do not treat those unrelated values as the product price.
        if stock_status == "out_of_stock":
            return {
                "product_price": "",
                "original_price": "",
                "stock_status": stock_status,
                "voucher_amount": 0,
                "effective_price": "",
                "error_message": "Product out of stock",
            }

        product_price = extract_pickaboo_product_price(page, raw_body_text)
        voucher_amount = extract_pickaboo_voucher_amount(combined_text)

        if not isinstance(product_price, int):
            print(
                f"[PICKABOO DEBUG] Product price not parsed | "
                f"http_status={navigation_status} | input_url={product_url} | "
                f"final_url={page.url} | title={clean_price(page.title())}"
            )
            save_pickaboo_failure_artifacts(page, debug_identity or {}, debug_dir)
            return {
                "product_price": "",
                "original_price": "",
                "stock_status": stock_status,
                "voucher_amount": voucher_amount,
                "effective_price": "",
                "error_message": "Product price not parsed",
            }

        original_price = extract_pickaboo_original_price(page, product_price)
        if not isinstance(original_price, int):
            original_price = product_price

        effective_price = max(product_price - voucher_amount, 0)

        # TODO: Add OCR-based PDP banner parsing for voucher extraction from embedded images.
        return {
            "product_price": product_price,
            "original_price": original_price,
            "stock_status": stock_status,
            "voucher_amount": voucher_amount,
            "effective_price": effective_price,
        }
    except PlaywrightTimeoutError:
        save_pickaboo_failure_artifacts(page, debug_identity or {}, debug_dir)
        return {
            "product_price": "",
            "original_price": "",
            "stock_status": "unknown",
            "voucher_amount": "",
            "effective_price": "",
            "error_message": "Timeout while loading page",
        }
    except Exception as exc:  # noqa: BLE001
        save_pickaboo_failure_artifacts(page, debug_identity or {}, debug_dir)
        return {
            "product_price": "",
            "original_price": "",
            "stock_status": "unknown",
            "voucher_amount": "",
            "effective_price": "",
            "error_message": f"Crawl failed: {exc}",
        }
    finally:
        page.close()


def crawl_pickaboo_with_retries(
    browser_context: Any,
    product_url: str,
    debug_identity: Optional[Dict[str, str]] = None,
    debug_dir: str = "debug_pickaboo",
) -> Dict[str, Any]:
    attempts = len(PICKABOO_429_RETRY_DELAYS_SECONDS) + 1
    result: Dict[str, Any] = {}
    for attempt in range(attempts):
        result = crawl_pickaboo_page(
            browser_context,
            product_url,
            debug_identity=debug_identity,
            debug_dir=debug_dir,
        )
        if result.get("error_message") != "Pickaboo HTTP 429 blocked":
            return result
        if attempt >= len(PICKABOO_429_RETRY_DELAYS_SECONDS):
            break
        delay = PICKABOO_429_RETRY_DELAYS_SECONDS[attempt]
        print(
            f"[PICKABOO RATE LIMIT] HTTP 429 | attempt={attempt + 1}/{attempts} | "
            f"cooldown={delay:g}s | url={product_url}"
        )
        time.sleep(delay)
    return result

def build_price_daily_row(base: Dict[str, str], crawl_result: Dict[str, Any]) -> Dict[str, Any]:
    now_utc = datetime.now(timezone.utc)
    platform = str(base.get("platform", "")).strip().lower()

    product_price = parse_price_to_int(crawl_result.get("product_price", ""))
    product_price_valid = isinstance(product_price, int) and product_price > 0
    if not product_price_valid:
        product_price = ""

    original_price = parse_price_to_int(crawl_result.get("original_price", ""))
    if not isinstance(original_price, int):
        original_price = product_price if product_price_valid else ""
    elif original_price == 0 and product_price_valid:
        original_price = product_price

    voucher_amount = parse_price_to_int(crawl_result.get("voucher_amount", ""))
    if not isinstance(voucher_amount, int):
        voucher_amount = 0

    if platform == "priceoye":
        voucher_amount = 0

    effective_price: Any = ""
    if product_price_valid:
        effective_price = max(product_price - voucher_amount, 0)
    error_message = str(crawl_result.get("error_message", "")).strip()
    if not product_price_valid and not error_message:
        error_message = "Product price not parsed"

    print(
        f"[DEBUG][{platform or 'unknown'}] platform: {str(base.get('platform', '')).strip()} | "
        f"model: {str(base.get('model', '')).strip()} | "
        f"memory: {str(base.get('memory', '')).strip()} | "
        f"product_price: {product_price} | original_price: {original_price} | "
        f"voucher_amount: {voucher_amount} | effective_price: {effective_price} | "
        f"error_message: {error_message}"
    )

    row = {
        "crawl_date": now_utc.date().isoformat(),
        "platform": str(base.get("platform", "")).strip(),
        "country": str(base.get("country", "")).strip(),
        "brand": str(base.get("brand", "")).strip(),
        "model": str(base.get("model", "")).strip(),
        "memory": str(base.get("memory", "")).strip(),
        "original_price": original_price,
        "product_price": product_price,
        "stock_status": crawl_result.get("stock_status", ""),
        "voucher_amount": voucher_amount,
        "effective_price": effective_price,
        "product_url": str(base.get("product_url", "")).strip(),
        "crawl_time": now_utc.isoformat(timespec="seconds"),
        "error_message": error_message,
    }
    return row


def ensure_price_daily_header(worksheet: gspread.Worksheet) -> None:
    existing_header = google_sheets_retry(worksheet.row_values, 1)
    if existing_header != PRICE_DAILY_COLUMNS:
        # Updating a fixed range is idempotent, so retrying cannot duplicate rows.
        google_sheets_retry(worksheet.update, "A1:N1", [PRICE_DAILY_COLUMNS])


# One price_daily row per SKU per crawl_date. product_url is part of the key so
# two sku_master rows that share a model/memory but point at different pages
# never overwrite each other.
PRICE_DAILY_KEY_COLUMNS = (
    "crawl_date",
    "platform",
    "country",
    "brand",
    "model",
    "memory",
    "product_url",
)
PRICE_DAILY_LAST_COLUMN = "N"
PRICE_DAILY_BATCH_UPDATE_CHUNK = 500


def price_daily_key(row: Dict[str, Any]) -> Tuple[str, ...]:
    """Case- and whitespace-insensitive daily identity of one SKU row."""
    return tuple(str(row.get(column, "")).strip().casefold() for column in PRICE_DAILY_KEY_COLUMNS)


def price_daily_has_price(row: Dict[str, Any]) -> bool:
    price = parse_price_to_int(row.get("product_price", ""))
    return isinstance(price, int) and price > 0


def _price_daily_values(row: Dict[str, Any]) -> List[Any]:
    return [row.get(column, "") for column in PRICE_DAILY_COLUMNS]


def _price_daily_range(row_number: int) -> str:
    return f"A{row_number}:{PRICE_DAILY_LAST_COLUMN}{row_number}"


def upsert_price_daily_rows(worksheet: Any, rows: Iterable[Dict[str, Any]]) -> Dict[str, int]:
    """Write crawl rows into price_daily so each SKU keeps one row per day.

    For every SKU that already has a row for the same crawl_date:
      * the new crawl found a price      -> the row is replaced with the new crawl;
      * the old row had no price          -> the new crawl fills it in;
      * the new crawl failed, old had one -> the old price is kept.
    SKUs with no row for that day are appended. If earlier runs left several
    rows for the same SKU and day, all of them get the merged result so the
    dashboard reads the same value whichever one it picks.

    The read-merge-write unit is retried as a whole: a retry re-reads the
    sheet, so an append whose response was lost is found and updated instead
    of being appended twice.
    """
    pending: Dict[Tuple[str, ...], Dict[str, Any]] = {}
    for row in rows:
        key = price_daily_key(row)
        previous = pending.get(key)
        # Within one batch the later row wins, unless it lost a price we had.
        if previous is None or price_daily_has_price(row) or not price_daily_has_price(previous):
            pending[key] = row
    if not pending:
        return {"replaced": 0, "filled": 0, "kept": 0, "appended": 0}

    def upsert_once() -> Dict[str, int]:
        values = worksheet.get_all_values(value_render_option="UNFORMATTED_VALUE")
        existing: Dict[Tuple[str, ...], List[Tuple[int, Dict[str, Any]]]] = {}
        for row_number, raw in enumerate(values[1:], start=2):
            record = dict(zip(PRICE_DAILY_COLUMNS, list(raw) + [""] * len(PRICE_DAILY_COLUMNS)))
            key = price_daily_key(record)
            if key in pending:
                existing.setdefault(key, []).append((row_number, record))

        counts = {"replaced": 0, "filled": 0, "kept": 0, "appended": 0}
        updates: List[Dict[str, Any]] = []
        appends: List[List[Any]] = []
        for key, new_row in pending.items():
            matches = existing.get(key)
            if not matches:
                appends.append(_price_daily_values(new_row))
                counts["appended"] += 1
                continue

            priced = [record for _, record in matches if price_daily_has_price(record)]
            if price_daily_has_price(new_row):
                merged = new_row
                counts["replaced" if priced else "filled"] += 1
            elif priced:
                # New crawl failed; keep the most recent priced row from today.
                merged = max(priced, key=lambda record: str(record.get("crawl_time", "")))
                counts["kept"] += 1
            else:
                merged = new_row
                counts["replaced"] += 1

            merged_values = _price_daily_values(merged)
            for row_number, record in matches:
                if _price_daily_values(record) != merged_values:
                    updates.append({"range": _price_daily_range(row_number), "values": [merged_values]})

        for start in range(0, len(updates), PRICE_DAILY_BATCH_UPDATE_CHUNK):
            worksheet.batch_update(
                updates[start:start + PRICE_DAILY_BATCH_UPDATE_CHUNK],
                value_input_option="RAW",
            )
        if appends:
            worksheet.append_rows(appends, value_input_option="RAW")
        return counts

    return google_sheets_retry(upsert_once)


def main() -> None:
    os.makedirs("debug_screenshots", exist_ok=True)
    print(f"[DEBUG][PriceOye] Debug directory ready: {os.path.abspath('debug_screenshots')}")

    client = get_gspread_client()
    sheet = google_sheets_retry(client.open, SHEET_NAME)

    sku_ws = google_sheets_retry(sheet.worksheet, SKU_MASTER_TAB)
    price_ws = google_sheets_retry(sheet.worksheet, PRICE_DAILY_TAB)

    ensure_price_daily_header(price_ws)

    sku_records = google_sheets_retry(sku_ws.get_all_records)
    if not sku_records:
        print("No SKU rows found in sku_master.")
        return

    active_rows = [
        row for row in sku_records if str(row.get("status", "")).strip().lower() == "active"
    ]

    if not active_rows:
        print("No active rows found in sku_master.")
        return

    output_rows = []
    total_sku_rows = len(sku_records)
    print(f"[DEBUG][PriceOye] total sku_master rows: {total_sku_rows}")

    rows_by_url: Dict[str, List[Dict[str, Any]]] = {}
    for row in active_rows:
        key = str(row.get("product_url", "")).strip()
        if not key:
            continue
        rows_by_url.setdefault(key, []).append(row)

    variant_debug_urls: Dict[str, List[Dict[str, Any]]] = {}
    priceoye_variant_urls: set[str] = set()
    for product_url, rows in rows_by_url.items():
        if len(rows) < 2:
            continue
        memories = {normalize_memory(str(r.get("memory", "")).strip()) for r in rows if str(r.get("memory", "")).strip()}
        memories = {m for m in memories if m}
        if len(memories) > 1:
            variant_debug_urls[product_url] = rows
            platforms = {str(r.get("platform", "")).strip().lower() for r in rows}
            if "priceoye" in platforms:
                priceoye_variant_urls.add(product_url)

    print(f"[DEBUG][PriceOye] number of variant product_url groups: {len(variant_debug_urls)}")
    for product_url, rows in variant_debug_urls.items():
        memory_values = [str(r.get('memory', '')).strip() or "(blank)" for r in rows]
        print(f"[DEBUG][PriceOye] product_url selected for screenshot debugging: {product_url}")
        print(f"[DEBUG][PriceOye] memory values under variant URL: {memory_values}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context()
        pickaboo_context = browser.new_context(
            user_agent=PICKABOO_BROWSER_USER_AGENT,
            locale="en-US",
            viewport={"width": 1365, "height": 900},
            extra_http_headers={
                "Accept-Language": "en-US,en;q=0.9",
                "Upgrade-Insecure-Requests": "1",
            },
        )
        daraz_blocks_in_a_row = 0
        for row in active_rows:
            product_url = str(row.get("product_url", "")).strip()
            platform = str(row.get("platform", "")).strip().lower()

            crawl_result: Dict[str, str]
            if not product_url:
                crawl_result = {
                    "product_price": "",
                    "original_price": "",
                    "stock_status": "unknown",
                    "voucher_amount": "",
                    "effective_price": "",
                    "error_message": "Missing product_url",
                }
            elif platform == "priceoye":
                memory = str(row.get("memory", "")).strip()
                force_debug_artifacts = product_url in variant_debug_urls
                crawl_result = crawl_priceoye_page(
                    context,
                    product_url,
                    memory=memory,
                    is_variant_sku=product_url in priceoye_variant_urls,
                    force_debug_artifacts=force_debug_artifacts,
                    debug_identity={
                        "brand": str(row.get("brand", "")).strip(),
                        "model": str(row.get("model", "")).strip(),
                    },
                )
            elif platform == "pickaboo":
                request_delay = random.uniform(*PICKABOO_REQUEST_DELAY_SECONDS)
                print(
                    f"[PICKABOO PACE] waiting={request_delay:.1f}s before request | "
                    f"url={product_url}"
                )
                time.sleep(request_delay)
                crawl_result = crawl_pickaboo_with_retries(
                    pickaboo_context,
                    product_url,
                    debug_identity={
                        "brand": str(row.get("brand", "")).strip(),
                        "model": str(row.get("model", "")).strip(),
                    },
                )
            elif platform == "daraz" and daraz_blocks_in_a_row >= DARAZ_BLOCK_LIMIT:
                crawl_result = {"stock_status": "unknown", "error_message": DARAZ_SKIPPED_ERROR}
            elif platform == "daraz":
                crawl_result = parse_daraz(
                    context,
                    product_url,
                    debug_identity={
                        "country": str(row.get("country", "")).strip(),
                        "brand": str(row.get("brand", "")).strip(),
                        "model": str(row.get("model", "")).strip(),
                    },
                )
                if crawl_result.get("error_message") == DARAZ_BLOCKED_ERROR:
                    daraz_blocks_in_a_row += 1
                    if daraz_blocks_in_a_row >= DARAZ_BLOCK_LIMIT:
                        print("[DARAZ] Blocked repeatedly; skipping the remaining Daraz SKUs.")
                elif crawl_result.get("product_price"):
                    # Not reset by 404 pages: those load even while prices are blocked.
                    daraz_blocks_in_a_row = 0
            else:
                crawl_result = {
                    "product_price": "",
                    "original_price": "",
                    "stock_status": "unknown",
                    "voucher_amount": "",
                    "effective_price": "",
                    "error_message": f"Unsupported platform: {platform}",
                }

            if (
                not crawl_result.get("product_price")
                and not crawl_result.get("original_price")
                and not crawl_result.get("stock_status")
                and not crawl_result.get("error_message")
            ):
                crawl_result["error_message"] = "Price parsing failed"

            output_row = build_price_daily_row(row, crawl_result)
            print(
                f"[DEBUG][SKU] platform={output_row.get('platform','')} | country={output_row.get('country','')} | "
                f"brand={output_row.get('brand','')} | model={output_row.get('model','')} | memory={output_row.get('memory','')} | "
                f"product_url={output_row.get('product_url','')} | original_price={output_row.get('original_price','')} | "
                f"product_price={output_row.get('product_price','')} | voucher_amount={output_row.get('voucher_amount','')} | "
                f"effective_price={output_row.get('effective_price','')} | stock_status={output_row.get('stock_status','')} | "
                f"error_message={output_row.get('error_message','')}"
            )
            output_rows.append(output_row)

        pickaboo_context.close()
        context.close()
        browser.close()

    df = pd.DataFrame(output_rows, columns=PRICE_DAILY_COLUMNS).fillna("")
    counts = upsert_price_daily_rows(price_ws, df.to_dict("records"))
    print(
        f"Wrote {len(df)} crawl row(s) to {PRICE_DAILY_TAB}: "
        f"{counts['replaced']} replaced, {counts['filled']} filled, "
        f"{counts['kept']} kept earlier price, {counts['appended']} appended."
    )

    # Checked last, so every price that was found is already saved.
    daraz_rows = [row for row in output_rows if str(row["platform"]).strip().lower() == "daraz"]
    problem = daraz_success_problem(
        success=sum(price_daily_has_price(row) for row in daraz_rows),
        unavailable=sum("PDP unavailable" in str(row["error_message"]) for row in daraz_rows),
        total=len(daraz_rows),
    )
    if problem:
        print(f"::error title=Daraz price crawl::{problem}. Other platforms were saved normally.")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
