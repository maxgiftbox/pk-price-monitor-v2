import base64
import binascii
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import threading
import time
from collections import OrderedDict, deque
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from dotenv import load_dotenv

load_dotenv()

import pandas as pd
from fastapi import BackgroundTasks, FastAPI, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from src.data_sources.google_sheets import (
    DataSourceUnavailable,
    GoogleSheetsRepository,
)
from src.data_sources.access_analytics import AccessAnalyticsWriter, AccessEvent
from src.services.pricing import filters, gap, meta, trend
from src.data_sources.consumer_voice import ConsumerVoiceRepository
from src.data_sources.availability import AvailabilityRepository
from src.data_sources.product_features import ProductFeaturesRepository
from src.data_sources.social_intelligence import SocialIntelligenceRepository
from src.data_sources.golden_eye import GoldenEyeRepository
from src.routes.golden_eye import router as golden_eye_router
from src.services.consumer_voice import dashboard as consumer_voice_dashboard
from src.services.consumer_voice import filters as consumer_voice_filters
from src.services.consumer_voice_export import XLSX_MEDIA_TYPE, export_workbook
from src.services.product import compare as product_compare
from src.services.product_price import prepare_mrp_index, product_mrp
from src.services.product import filters as product_filters
from src.services.product_voice import prepare_review_index, product_voice
from src.services.response_cache import ResponseCache
from src.services.social_intelligence import dashboard as social_intelligence_dashboard
from src.services.social_intelligence import filters as social_intelligence_filters
from src.services.social_intelligence import brand_ratings as social_brand_ratings
from src.services.social_gtm import gtm_details as social_gtm_details, gtm_rows as social_gtm_rows
from src.services.availability import dashboard as availability_dashboard
from src.services.weekly_brief import build_weekly_brief
from src.services.product_map import build_product_map


app = FastAPI(
    title="Mob Price Monitor V2 API",
    docs_url=None,
    redoc_url=None,
)

logger = logging.getLogger(__name__)


origins = [
    x.strip()
    for x in os.getenv(
        "FRONTEND_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://127.0.0.1:5176"
    ).split(",")
    if x.strip()
]


app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Accept", "Authorization", "Content-Type"],
)
# Compress here rather than only at Cloudflare: the free Render instance sends
# large bodies slowly and the connection sometimes drops mid-body, so the Social
# Voice feed (~850 KB of JSON) is much safer at ~180 KB.
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)

PRICING_ACCESS_PASSWORD = os.getenv("PRICING_ACCESS_PASSWORD", "")
PRICING_SESSION_SECONDS = int(os.getenv("PRICING_SESSION_SECONDS", "28800"))
PRICING_COOKIE_NAME = "el_pricing_session"
TRACKED_DASHBOARD_PATHS = {
    "/pricing",
    "/pricing/gap",
    "/availability",
    "/products",
    "/products/map",
    "/weekly-brief",
    "/consumer-voice",
    "/social-intelligence",
    "/golden-eye",
}


def _pricing_signature(expires_at: str) -> str:
    return hmac.new(
        PRICING_ACCESS_PASSWORD.encode(), expires_at.encode(), hashlib.sha256
    ).hexdigest()


def _pricing_session_token(expires_at: int) -> str:
    payload = str(expires_at)
    raw = f"{payload}.{_pricing_signature(payload)}".encode()
    return base64.urlsafe_b64encode(raw).decode()


def _has_pricing_access(request: Request) -> bool:
    if not PRICING_ACCESS_PASSWORD:
        return False
    authorization = request.headers.get("authorization", "")
    bearer_token = authorization[7:] if authorization.lower().startswith("bearer ") else ""
    token = bearer_token or request.cookies.get(PRICING_COOKIE_NAME, "")
    try:
        decoded = base64.urlsafe_b64decode(token.encode()).decode()
        expires_at, signature = decoded.split(".", 1)
        return (
            int(expires_at) > int(time.time())
            and hmac.compare_digest(signature, _pricing_signature(expires_at))
        )
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return False


@app.middleware("http")
async def protect_pricing_api(request: Request, call_next):
    if (
        request.method != "OPTIONS"
        and
        (request.url.path.startswith("/api/pricing/") or request.url.path.startswith("/api/availability/"))
        and request.url.path != "/api/pricing/auth"
        and not _has_pricing_access(request)
    ):
        return JSONResponse(
            status_code=401,
            content={"error": {"code": "PRICING_AUTH_REQUIRED", "message": "Pricing access requires a password."}},
        )
    return await call_next(request)


class PricingLogin(BaseModel):
    password: str


class DashboardAccessEvent(BaseModel):
    sessionId: UUID
    eventType: Literal["session_start", "page_view"]
    path: str


def _client_ip(request: Request) -> str:
    candidates = [
        part.strip()
        for part in request.headers.get("x-forwarded-for", "").split(",")
        if part.strip()
    ]
    if request.client:
        candidates.append(request.client.host)
    for candidate in candidates:
        try:
            return str(ipaddress.ip_address(candidate))
        except ValueError:
            continue
    return "unknown"


def _record_access_event(writer: AccessAnalyticsWriter, event: AccessEvent) -> None:
    try:
        writer.record(event)
    except Exception:
        logger.exception("Could not record dashboard access event")


@app.post("/api/analytics/access", status_code=202)
def record_dashboard_access(
    event: DashboardAccessEvent,
    request: Request,
    background_tasks: BackgroundTasks,
):
    path = event.path.strip()
    if path not in TRACKED_DASHBOARD_PATHS:
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "INVALID_PATH", "message": "Invalid dashboard path."}},
        )
    background_tasks.add_task(
        _record_access_event,
        app.state.access_analytics_writer,
        AccessEvent(
            session_id=str(event.sessionId),
            event_type=event.eventType,
            path=path,
            ip_address=_client_ip(request),
            occurred_at=datetime.now(timezone.utc),
        ),
    )
    return {"accepted": True}


@app.get("/api/pricing/auth")
def pricing_auth_status(request: Request):
    return {"authenticated": _has_pricing_access(request)}


@app.post("/api/pricing/auth")
def pricing_auth_login(credentials: PricingLogin, request: Request, response: Response):
    if not PRICING_ACCESS_PASSWORD:
        return JSONResponse(
            status_code=503,
            content={"error": {"code": "PRICING_AUTH_NOT_CONFIGURED", "message": "Pricing access is not configured."}},
        )
    if not hmac.compare_digest(credentials.password, PRICING_ACCESS_PASSWORD):
        return JSONResponse(
            status_code=401,
            content={"error": {"code": "INVALID_PASSWORD", "message": "Incorrect password."}},
        )
    expires_at = int(time.time()) + PRICING_SESSION_SECONDS
    response.set_cookie(
        PRICING_COOKIE_NAME,
        _pricing_session_token(expires_at),
        max_age=PRICING_SESSION_SECONDS,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="none" if request.url.scheme == "https" else "lax",
        # Pricing and Availability intentionally share the same access gate.
        # Scope the session cookie to both APIs instead of requiring the
        # Availability frontend to rely exclusively on the bearer token.
        path="/api",
    )
    return {"authenticated": True, "token": _pricing_session_token(expires_at)}


app.state.repository = GoogleSheetsRepository(
    ttl_seconds=int(os.getenv("PRICING_CACHE_TTL_SECONDS", "900")),
    initial_load_timeout_seconds=int(
        os.getenv("PRICING_INITIAL_LOAD_TIMEOUT_SECONDS", "12")
    ),
)
app.state.access_analytics_writer = AccessAnalyticsWriter()
app.state.consumer_voice_repository = ConsumerVoiceRepository(
    ttl_seconds=int(os.getenv("CONSUMER_VOICE_CACHE_TTL_SECONDS", "900")),
    initial_load_timeout_seconds=int(
        os.getenv("CONSUMER_VOICE_INITIAL_LOAD_TIMEOUT_SECONDS", "12")
    ),
)
app.state.product_repository = ProductFeaturesRepository(
    ttl_seconds=int(os.getenv("PRODUCT_FEATURES_CACHE_TTL_SECONDS", "21600")),
    initial_load_timeout_seconds=int(
        os.getenv("PRODUCT_FEATURES_INITIAL_LOAD_TIMEOUT_SECONDS", "12")
    ),
)
app.state.social_intelligence_repository = SocialIntelligenceRepository(
    ttl_seconds=int(os.getenv("SOCIAL_INTELLIGENCE_CACHE_TTL_SECONDS", "900")),
    initial_load_timeout_seconds=int(os.getenv("SOCIAL_INTELLIGENCE_INITIAL_LOAD_TIMEOUT_SECONDS", "30")),
)
app.state.availability_repository = AvailabilityRepository(
    ttl_seconds=int(os.getenv("AVAILABILITY_CACHE_TTL_SECONDS", "900")),
    initial_load_timeout_seconds=int(os.getenv("AVAILABILITY_INITIAL_LOAD_TIMEOUT_SECONDS", "12")),
)
app.state.golden_eye_repository = GoldenEyeRepository(
    ttl_seconds=int(os.getenv("GOLDEN_EYE_CACHE_TTL_SECONDS", "900")),
    initial_load_timeout_seconds=int(os.getenv("GOLDEN_EYE_INITIAL_LOAD_TIMEOUT_SECONDS", "12")),
)
app.include_router(golden_eye_router)  # before the catch-all page route at the end
app.state.response_cache = ResponseCache(
    ttl_seconds=int(os.getenv("PRICING_RESPONSE_CACHE_TTL_SECONDS", "900")),
    max_entries=int(os.getenv("PRICING_RESPONSE_CACHE_MAX_ENTRIES", "256")),
)
# Responses keyed on data_fingerprint() stay right for as long as the rows do, so
# they do not need the 15-minute expiry; a data change gives them a new key.
app.state.content_cache = ResponseCache(
    ttl_seconds=int(os.getenv("CONTENT_CACHE_TTL_SECONDS", str(24 * 3600))),
    max_entries=int(os.getenv("CONTENT_CACHE_MAX_ENTRIES", "64")),
)
# Consumer Voice responses, keyed on data_fingerprint(): the sheet is re-read every
# 15 minutes, but an unchanged sheet must not throw away the computed responses.
# Kept apart from content_cache so the many filter combinations cannot evict the
# heavy Social bodies.
app.state.consumer_voice_cache = ResponseCache(
    ttl_seconds=int(os.getenv("CONTENT_CACHE_TTL_SECONDS", str(24 * 3600))),
    max_entries=int(os.getenv("CONSUMER_VOICE_RESPONSE_CACHE_MAX_ENTRIES", "96")),
)

WARM_REPOSITORIES = (
    "repository",
    "availability_repository",
    "consumer_voice_repository",
    "product_repository",
    "social_intelligence_repository",
    "golden_eye_repository",
)


def warm_data_sources() -> list[str]:
    """Start the first Google Sheets load of every data source in the background.

    After a restart or a deploy, the first visitor would otherwise trigger the
    load and wait for it (or get a 503 when it takes longer than the initial
    load timeout). peek() never blocks, so startup is not delayed. Returns the
    sources whose load was started or that already had data.
    """
    started = []
    for name in WARM_REPOSITORIES:
        repository = getattr(app.state, name, None)
        peek = getattr(repository, "peek", None)
        if peek is None:
            continue
        try:
            peek()
            started.append(name)
        except Exception as exc:  # warming is best effort; requests still load on demand
            logger.warning("Could not start warming %s: %r", name, exc)
    return started


def warm_responses(attempts: int = 12, pause_seconds: float = 10.0) -> list[str]:
    """Build the slowest responses once their data has loaded.

    Runs in a background thread after startup so the first visitor to Social
    Voice or the Weekly Brief gets a cached answer instead of waiting for it.
    """
    builders = {
        "social-gtm": social_intelligence_gtm_rows,
        "social-gtm-detail": lambda: social_intelligence_gtm_detail(id="-"),
        "weekly-brief-PK": lambda: weekly_brief_data(country="PK", week=None),
        "weekly-brief-BD": lambda: weekly_brief_data(country="BD", week=None),
    }
    built: list[str] = []
    for name, build in builders.items():
        for attempt in range(attempts):
            try:
                build()
                built.append(name)
                break
            except DataSourceUnavailable:  # sheet still loading: try again shortly
                time.sleep(pause_seconds)
            except Exception as exc:
                logger.warning("Could not prewarm %s: %r", name, exc)
                break
    return built


@app.on_event("startup")
def _warm_on_startup() -> None:
    warm_data_sources()
    if os.getenv("DASHBOARD_PREWARM", "1") != "0":
        threading.Thread(target=warm_responses, name="warm-responses", daemon=True).start()


class ImmutableStaticFiles(StaticFiles):
    """Vite puts a content hash in every asset name, so an asset never changes."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


SOCIAL_MEDIA_DIR = Path(
    os.getenv(
        "SOCIAL_INTELLIGENCE_MEDIA_DIR",
        str(Path(__file__).resolve().parents[1] / "data" / "social_media_assets"),
    )
)
SOCIAL_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
app.mount(
    "/api/social-intelligence/media",
    StaticFiles(directory=str(SOCIAL_MEDIA_DIR)),
    name="social-intelligence-media",
)


def _cache_key(endpoint: str, snapshot, *parts):
    return (
        endpoint,
        snapshot.generated_at.isoformat(),
        snapshot.stale,
        *parts,
    )


_FINGERPRINTS: "OrderedDict[int, tuple[Any, str]]" = OrderedDict()
_FINGERPRINT_LOCK = threading.Lock()


def data_fingerprint(snapshot) -> str:
    """A hash of a snapshot's rows, computed once per data frame.

    Repositories reload Google Sheets every 15 minutes and mark a snapshot stale
    while a reload runs, but the rows rarely change. Keying heavy responses on
    the rows instead of the load time means they are rebuilt only when the data
    really changed.
    """
    frame = snapshot.data
    with _FINGERPRINT_LOCK:
        known = _FINGERPRINTS.get(id(frame))
        if known is not None and known[0] is frame:
            return known[1]
    try:
        try:
            hashed = pd.util.hash_pandas_object(frame, index=False)
        except TypeError:
            # List cells (e.g. Consumer Voice tags) cannot be hashed: hash their text.
            text = frame.copy()
            for column in text.columns[text.dtypes == object]:
                text[column] = text[column].map(repr)
            hashed = pd.util.hash_pandas_object(text, index=False)
        digest = hashlib.sha1(hashed.values.tobytes())
        digest.update(",".join(map(str, frame.columns)).encode())
        fingerprint = digest.hexdigest()
    except Exception:  # still unhashable: fall back to the load time
        fingerprint = f"{snapshot.generated_at.isoformat()}|{snapshot.stale}"
    with _FINGERPRINT_LOCK:
        # Keep a reference to the frame so its id cannot be reused by another frame.
        _FINGERPRINTS[id(frame)] = (frame, fingerprint)
        while len(_FINGERPRINTS) > 16:
            _FINGERPRINTS.popitem(last=False)
    return fingerprint


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str).encode()


def _with_meta(body: bytes, meta: dict[str, Any]) -> Response:
    """Add per-request meta to a cached JSON object body without re-encoding it."""
    return Response(body[:-1] + b',"meta":' + _json_bytes(meta) + b"}", media_type="application/json")


def _pricing_availability():
    """Availability snapshot for Daraz stock in Pricing; None until it has loaded.

    Never waits for the Availability sheet, so Pricing stays fast after a restart.
    """
    try:
        return app.state.availability_repository.peek()
    except Exception:
        return None


def _availability_key(availability):
    return None if availability is None else availability.generated_at.isoformat()


def _values(values):
    return tuple(sorted(values or []))


@app.exception_handler(DataSourceUnavailable)
def unavailable(
    _request: Request,
    _exc: DataSourceUnavailable,
):
    return JSONResponse(
        status_code=503,
        content={
            "error": {
                "code": "DATA_SOURCE_UNAVAILABLE",
                "message": "Pricing data is temporarily unavailable.",
            }
        },
    )


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/weekly-brief")
def weekly_brief_data(
    country: str = "PK",
    week: str = None,
):
    consumer_snapshot = app.state.consumer_voice_repository.get()
    social_snapshot = app.state.social_intelligence_repository.get()
    key = (
        "weekly-brief",
        data_fingerprint(consumer_snapshot),
        data_fingerprint(social_snapshot),
        country,
        week,
        # without a week the brief shows the last full week, which moves on Mondays
        None if week else datetime.now(timezone.utc).date().isoformat(),
    )

    def build():
        return build_weekly_brief(
            consumer_snapshot.data,
            social_snapshot.data,
            country=country,
            week=week,
        )

    payload = app.state.content_cache.get_or_compute(key, build)
    return {
        **payload,
        "meta": {
            "consumerStale": consumer_snapshot.stale,
            "socialStale": social_snapshot.stale,
            "cacheGeneratedAt": max(
                consumer_snapshot.generated_at,
                social_snapshot.generated_at,
            ).isoformat(),
        },
    }


@app.get("/api/product-map")
def product_map_data():
    snapshot = app.state.repository.get()
    key = ("product-map", data_fingerprint(snapshot))
    payload = app.state.content_cache.get_or_compute(key, lambda: build_product_map(snapshot.data))
    return {
        **payload,
        "meta": {"stale": snapshot.stale, "cacheGeneratedAt": snapshot.generated_at.isoformat()},
    }


@app.get("/api/availability/dashboard")
def availability_dashboard_data(
    venture: list[str] = Query([]),
    brand: list[str] = Query([]),
    category: list[str] = Query([]),
    status: list[str] = Query([]),
    l30_sales: list[str] = Query([]),
    search: str = "",
):
    snapshot = app.state.availability_repository.get()
    key = _cache_key(
        "availability-dashboard",
        snapshot,
        _values(venture), _values(brand), _values(category),
        _values(status), _values(l30_sales), search,
    )
    params = {
        "venture": venture,
        "brand": brand,
        "category": category,
        "status": status,
        "l30_sales": l30_sales,
        "search": search,
    }
    return app.state.response_cache.get_or_compute(
        key,
        lambda: availability_dashboard(snapshot, params),
    )


@app.get("/api/pricing/filters")
def pricing_filters(
    country: list[str] = Query([]),
    brand: list[str] = Query([]),
    sku: list[str] = Query([]),
    memory: list[str] = Query([]),
    dateFrom: str | None = None,
    dateTo: str | None = None,
):
    snapshot = app.state.repository.get()
    key = _cache_key(
        "filters", snapshot, _values(country), _values(brand),
        _values(sku), _values(memory), dateFrom, dateTo,
    )
    return app.state.response_cache.get_or_compute(
        key,
        lambda: filters(snapshot, country, brand, sku, memory, dateFrom, dateTo),
    )


@app.get("/api/pricing/gap")
def pricing_gap(
    country: list[str] = Query([]),
    brand: list[str] = Query([]),
    sku: list[str] = Query([]),
    memory: list[str] = Query([]),
    competitor: list[str] = Query([]),
    alert: list[str] = Query([]),
    search: str = Query("", max_length=100),
    dateFrom: str | None = None,
    dateTo: str | None = None,
    page: int = 1,
    pageSize: int = Query(100, ge=1, le=500),
    windowDays: int = Query(7, ge=1, le=7),
    sort: str | None = None,
    direction: str = Query("desc", pattern="^(asc|desc)$"),
):
    snapshot = app.state.repository.get()
    availability = _pricing_availability()
    params = {
            "country": country,
            "brand": brand,
            "sku": sku,
            "memory": memory,
            "competitor": competitor,
            "alert": alert,
            "search": search,
            "date_from": dateFrom,
            "date_to": dateTo,
            "page": page,
            "page_size": pageSize,
            "window_days": windowDays,
            "sort": sort,
            "direction": direction,
    }
    if search.strip():
        # Free text has endless variants, which would push the shared responses
        # out of the cache. The gap table itself is cached, so this stays cheap.
        return gap(snapshot, params, availability)
    key = _cache_key(
        "gap", snapshot, _values(country), _values(brand), _values(sku),
        _values(memory), _values(competitor), _values(alert), dateFrom, dateTo,
        page, pageSize, windowDays, sort, direction,
        _availability_key(availability),
    )
    return app.state.response_cache.get_or_compute(
        key,
        lambda: gap(snapshot, params, availability),
    )


@app.get("/api/pricing/trend")
def pricing_trend(
    country: list[str] = Query([]),
    brand: list[str] = Query([]),
    sku: list[str] = Query([]),
    memory: list[str] = Query([]),
    platform: list[str] = Query([]),
    dateFrom: str | None = None,
    dateTo: str | None = None,
):
    snapshot = app.state.repository.get()
    availability = _pricing_availability()
    params = {
            "country": country,
            "brand": brand,
            "sku": sku,
            "memory": memory,
            "platform": platform,
            "date_from": dateFrom,
            "date_to": dateTo,
    }
    key = _cache_key(
        "trend", snapshot, _values(country), _values(brand), _values(sku),
        _values(memory), _values(platform), dateFrom, dateTo,
        _availability_key(availability),
    )
    return app.state.response_cache.get_or_compute(
        key,
        lambda: trend(snapshot, params, availability),
    )


@app.get("/api/pricing/dashboard")
def pricing_dashboard():
    snapshot = app.state.repository.get()
    availability = _pricing_availability()
    key = _cache_key("dashboard", snapshot, _availability_key(availability))

    def build_dashboard():
        country_values = snapshot.data["country"].dropna().astype(str).unique()
        pk_country = next(
            (value for value in country_values if value.casefold() == "pk"),
            "pk",
        )
        return {
            "filters": filters(snapshot),
            "todayAction": gap(snapshot, {
                "country": [pk_country], "page": 1, "page_size": 500,
                "direction": "desc",
            }, availability),
            "gap": gap(snapshot, {
                "page": 1, "page_size": 50,
                "direction": "desc",
            }, availability),
            "trend": trend(snapshot, {}, availability),
            "meta": meta(snapshot),
        }

    return app.state.response_cache.get_or_compute(key, build_dashboard)


@app.get("/api/consumer-voice/filters")
def consumer_voice_filter_options():
    snapshot = app.state.consumer_voice_repository.get()
    key = ("consumer-voice-filters", data_fingerprint(snapshot))
    payload = app.state.consumer_voice_cache.get_or_compute(
        key, lambda: consumer_voice_filters(snapshot.data)
    )
    return _with_consumer_voice_meta(payload, snapshot)


def _consumer_voice_meta(snapshot):
    dates = snapshot.data["created_at"].dropna()
    return {
        "dataAsOf": dates.max().date().isoformat() if not dates.empty else None,
        "cacheGeneratedAt": snapshot.generated_at.isoformat(),
        "stale": snapshot.stale,
    }


@app.get("/api/consumer-voice/dashboard")
def consumer_voice_dashboard_data(
    venture: list[str] = Query([]),
    brand: list[str] = Query([]),
    productId: list[str] = Query([]),
    sentiment: str = "all",
    sort: str = "recent",
    dateFrom: str | None = None,
    dateTo: str | None = None,
    section: str = "all",
    limit: int = Query(100, ge=1, le=100),
):
    snapshot = app.state.consumer_voice_repository.get()
    params = {
            "venture": venture,
            "brand": brand,
            "product_id": productId,
            "sentiment": sentiment,
            "sort": sort,
            "date_from": dateFrom,
            "date_to": dateTo,
            "section": section,
            "limit": limit,
    }
    key = (
        "consumer-voice-dashboard", data_fingerprint(snapshot), _values(venture), _values(brand),
        _values(productId), sentiment, sort, dateFrom, dateTo, section, limit,
    )
    payload = app.state.consumer_voice_cache.get_or_compute(
        key, lambda: consumer_voice_dashboard(snapshot.data, params)
    )
    return _with_consumer_voice_meta(payload, snapshot)


class ConsumerVoiceDownload(BaseModel):
    password: str
    venture: list[str] = []
    brand: list[str] = []
    productId: list[str] = []
    sentiment: str = "all"
    dateFrom: date | None = None
    dateTo: date | None = None


# The export holds review, order and buyer IDs, so guessing the password must be
# slow. Counted for everyone together: client addresses can be forged.
DOWNLOAD_MAX_WRONG_PASSWORDS = 20
DOWNLOAD_WRONG_PASSWORD_WINDOW_SECONDS = 900
app.state.download_wrong_passwords = deque()


@app.post("/api/consumer-voice/download")
def consumer_voice_download(body: ConsumerVoiceDownload):
    """The reviews matching the filters as an Excel file. POST keeps the password out of URLs and logs."""
    expected = os.getenv("CONSUMER_VOICE_DOWNLOAD_PASSWORD", "")
    if not expected:
        return JSONResponse(
            status_code=501,
            content={"error": {"code": "DOWNLOAD_NOT_CONFIGURED", "message": "Download is not configured."}},
        )
    wrong = app.state.download_wrong_passwords
    while wrong and wrong[0] <= time.time() - DOWNLOAD_WRONG_PASSWORD_WINDOW_SECONDS:
        wrong.popleft()
    if len(wrong) >= DOWNLOAD_MAX_WRONG_PASSWORDS:
        return JSONResponse(
            status_code=429,
            content={"error": {"code": "TOO_MANY_ATTEMPTS", "message": "Too many wrong passwords."}},
        )
    if not hmac.compare_digest(body.password.encode(), expected.encode()):
        wrong.append(time.time())
        return JSONResponse(
            status_code=401,
            content={"error": {"code": "INVALID_PASSWORD", "message": "Incorrect password."}},
        )
    try:
        raw = app.state.consumer_voice_repository.read_sheet()
    except Exception:
        logger.exception("Could not read the Consumer Voice sheet for a download")
        return JSONResponse(
            status_code=503,
            content={"error": {"code": "SHEET_UNAVAILABLE", "message": "The sheet is unavailable."}},
        )
    content = export_workbook(raw, {
        "venture": body.venture,
        "brand": body.brand,
        "product_id": body.productId,
        "sentiment": body.sentiment,
        "date_from": body.dateFrom,
        "date_to": body.dateTo,
    })
    return Response(content, media_type=XLSX_MEDIA_TYPE, headers={
        "Content-Disposition": 'attachment; filename="consumer_voice.xlsx"',
        "Cache-Control": "no-store",
    })


def _with_consumer_voice_meta(payload, snapshot):
    """Add this request's cache meta without touching the cached payload."""
    return {**payload, "meta": {**payload.get("meta", {}), **_consumer_voice_meta(snapshot)}}


def _social_meta(snapshot):
    dates = snapshot.data["published_at"].dropna()
    repository = app.state.social_intelligence_repository
    return {
        "dataAsOf": dates.max().isoformat() if not dates.empty else None,
        "cacheGeneratedAt": snapshot.generated_at.isoformat(),
        "stale": snapshot.stale,
        "dataSource": "fallback_csv" if snapshot.stale else "live_sheet",
        "sourceRowCount": int(len(snapshot.data)),
        "fallbackReason": getattr(repository, "last_error", None) if snapshot.stale else None,
    }


@app.get("/api/social-intelligence/filters")
def social_intelligence_filter_options():
    snapshot = app.state.social_intelligence_repository.get()
    key = _cache_key("social-intelligence-filters", snapshot)
    return app.state.response_cache.get_or_compute(key, lambda: {**social_intelligence_filters(snapshot.data), "meta": _social_meta(snapshot)})


@app.get("/api/social-intelligence/dashboard")
def social_intelligence_dashboard_data(
    country: list[str] = Query([]), platform: list[str] = Query([]), monitorType: list[str] = Query([]),
    brand: list[str] = Query([]), accountType: list[str] = Query([]), mediaType: list[str] = Query([]),
    dateFrom: str | None = None, dateTo: str | None = None, query: str = "", sort: str = "recent",
    limit: int = Query(40, ge=1, le=100),
):
    snapshot = app.state.social_intelligence_repository.get()
    params = {"country": country, "platform": platform, "monitor_type": monitorType, "brand": brand, "account_type": accountType, "media_type": mediaType, "date_from": dateFrom, "date_to": dateTo, "query": query, "sort": sort, "limit": limit}
    key = _cache_key("social-intelligence-dashboard", snapshot, _values(country), _values(platform), _values(monitorType), _values(brand), _values(accountType), _values(mediaType), dateFrom, dateTo, query, sort, limit)
    def build_social_dashboard():
        payload = social_intelligence_dashboard(snapshot.data, params)
        payload["meta"].update(_social_meta(snapshot))
        return payload
    return app.state.response_cache.get_or_compute(key, build_social_dashboard)


@app.get("/api/social-intelligence/ratings")
def social_intelligence_brand_ratings(
    periodDays: int = Query(7, ge=1, le=30),
    country: str = "",
    platform: str = "",
    monitorType: str = "",
    dateTo: str | None = None,
    topN: int = Query(6, ge=3, le=10),
):
    snapshot = app.state.social_intelligence_repository.get()
    params = {"period_days": periodDays, "country": country, "platform": platform, "monitor_type": monitorType, "date_to": dateTo, "top_n": topN}
    key = _cache_key("social-intelligence-ratings", snapshot, periodDays, country, platform, monitorType, dateTo, topN)
    def build_ratings():
        payload = social_brand_ratings(snapshot.data, params)
        payload["meta"] = _social_meta(snapshot)
        return payload
    return app.state.response_cache.get_or_compute(key, build_ratings)


@app.get("/api/social-intelligence/gtm")
def social_intelligence_gtm_rows(request: Request = None):
    # ~1,700 posts / 850 KB: cache the encoded body so a hit skips building and encoding it.
    snapshot = app.state.social_intelligence_repository.get()
    key = ("social-intelligence-gtm", data_fingerprint(snapshot))
    body = app.state.content_cache.get_or_compute(key, lambda: _json_bytes(social_gtm_rows(snapshot.data)))
    # Let the browser revalidate instead of downloading ~180 KB again when the
    # rows have not changed (the link from Render manages about 50 KB/s).
    etag = f'"{key[1][:20]}-{int(snapshot.stale)}"'
    headers = {"ETag": etag, "Cache-Control": "no-cache"}
    sent = {tag.strip().removeprefix("W/") for tag in (request.headers.get("if-none-match", "") if request else "").split(",")}
    if etag in sent:
        return Response(status_code=304, headers=headers)
    response = _with_meta(body, _social_meta(snapshot))
    response.headers.update(headers)
    return response


@app.get("/api/social-intelligence/gtm/details")
def social_intelligence_gtm_details():
    snapshot = app.state.social_intelligence_repository.get()
    key = ("social-intelligence-gtm-details", data_fingerprint(snapshot))
    body = app.state.content_cache.get_or_compute(key, lambda: _json_bytes(social_gtm_details(snapshot.data)))
    return Response(body, media_type="application/json")


@app.get("/api/social-intelligence/gtm/detail")
def social_intelligence_gtm_detail(id: str = Query(..., min_length=1, max_length=200)):
    """One post's full text, so opening a post does not download every post (~950 KB)."""
    snapshot = app.state.social_intelligence_repository.get()
    key = ("social-intelligence-gtm-details-map", data_fingerprint(snapshot))
    details = app.state.content_cache.get_or_compute(key, lambda: social_gtm_details(snapshot.data)["details"])
    detail = details.get(id)
    if detail is None:
        return JSONResponse(status_code=404, content={"error": {"code": "NOT_FOUND", "message": "Post not found."}})
    return {"id": id, **detail}


@app.get("/api/products/filters")
def product_filter_options(
    venture: str | None = Query(None),
    brand: list[str] = Query([]),
    model: list[str] = Query([]),
):
    snapshot = app.state.product_repository.get()
    key = _cache_key(
        "product-filters", snapshot, venture or "", _values(brand), _values(model)
    )
    return app.state.response_cache.get_or_compute(
        key,
        lambda: product_filters(snapshot, brand, model, venture),
    )


_MRP_INDEX: dict[str, Any] = {}


def _mrp_index(prices):
    """Daraz MRP rows of the current Pricing snapshot, built once per snapshot."""
    stamp = prices.generated_at.isoformat()
    if _MRP_INDEX.get("stamp") != stamp:
        _MRP_INDEX.update(stamp=stamp, index=prepare_mrp_index(prices.data))
    return _MRP_INDEX["index"]


@app.get("/api/products/compare")
def product_comparison(
    skuId: list[str] = Query(..., min_length=1, max_length=6),
):
    snapshot = app.state.product_repository.get()
    reviews = app.state.consumer_voice_repository.get()
    try:
        # Never wait for the pricing sheet here: without it the board just has no MRP yet.
        prices = app.state.repository.peek()
    except Exception as exc:  # Pricing must never break the spec comparison
        print("===== PRODUCT MRP ERROR =====", repr(exc))
        prices = None
    key = (
        *_cache_key("product-compare", snapshot, _values(skuId)),
        data_fingerprint(reviews),
        prices.generated_at.isoformat() if prices is not None else "",
    )

    def build():
        try:
            voice = product_voice(prepare_review_index(reviews.data), snapshot.data, _values(skuId))
        except Exception as exc:  # Consumer Voice must never break the spec comparison
            print("===== PRODUCT VOICE ERROR =====", repr(exc))
            voice = {}
        try:
            mrp = product_mrp(_mrp_index(prices), snapshot.data, _values(skuId)) if prices is not None else {}
        except Exception as exc:
            print("===== PRODUCT MRP ERROR =====", repr(exc))
            mrp = {}
        payload = product_compare(snapshot, skuId, voice, mrp)
        payload["meta"]["voiceAsOf"] = _consumer_voice_meta(reviews).get("dataAsOf")
        dates = [item["asOf"] for item in mrp.values()]
        payload["meta"]["priceAsOf"] = max(dates) if dates else None
        payload["meta"]["pricingPending"] = prices is None
        return payload

    if prices is None:
        return build()  # not cached, so the MRP appears as soon as Pricing has loaded
    return app.state.response_cache.get_or_compute(key, build)


# ==============================
# Serve React Frontend
# ==============================

BASE_DIR = os.path.dirname(
    os.path.dirname(
        os.path.abspath(__file__)
    )
)

frontend_dist = os.path.join(
    BASE_DIR,
    "..",
    "frontend",
    "dist",
)


if os.path.exists(
    os.path.join(frontend_dist, "assets")
):
    app.mount(
        "/assets",
        ImmutableStaticFiles(
            directory=os.path.join(
                frontend_dist,
                "assets",
            )
        ),
        name="assets",
    )


@app.get("/{full_path:path}")
def serve_frontend(full_path: str):
    # Always revalidate the page so a deploy is picked up; the hashed assets it
    # points to are cached for a year.
    return FileResponse(
        os.path.join(
            frontend_dist,
            "index.html",
        ),
        headers={"Cache-Control": "no-cache"},
    )
