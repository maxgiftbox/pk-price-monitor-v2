# Mob Price Monitor V2 — Phase 2A

Read-only vertical slice: Google Sheets (`price_daily`, `sku_master`) → FastAPI → React. V1 remains independent and unchanged.

## Run
```bash
cd dashboard-v2/api && python -m uvicorn src.main:app --reload
cd dashboard-v2/frontend && npm install && npm run dev
```
The API requires `GOOGLE_SERVICE_ACCOUNT_JSON`; `GOOGLE_SHEET_NAME` defaults to `Mob Price Monitor`. `FRONTEND_ORIGINS` is a comma-separated allowlist and defaults to local Vite only. Credentials never reach the browser. Sheet reads use a configurable 900-second in-process TTL (`PRICING_CACHE_TTL_SECONDS`). The initial load has a 12-second response budget (`PRICING_INITIAL_LOAD_TIMEOUT_SECONDS`); the single background load is allowed to finish so a retry can reuse it. A previous snapshot is served with `stale: true` if refresh fails; without one the API returns a sanitized 503. Pricing responses use a bounded single-flight cache keyed by snapshot and query parameters (`PRICING_RESPONSE_CACHE_TTL_SECONDS`, `PRICING_RESPONSE_CACHE_MAX_ENTRIES`) so concurrent users share one computation.

## Production deployment preparation

No production deployment is performed by this repository change. The intended
topology is Vercel (frontend) → Render (API) → the existing Google Sheet.

### Render API

Create a Render Blueprint using `dashboard-v2/render.yaml`, or create a Python
web service with root directory `dashboard-v2/api`. The Blueprint installs the
deployment-only `requirements.txt`, starts Uvicorn on Render's assigned `PORT`,
and checks `/api/health` without reading Google Sheets.

Set these Render environment variables before the first deployment:

- `GOOGLE_SERVICE_ACCOUNT_JSON`: the complete Google service-account key JSON.
  Keep it secret and never add it to an `.env` file or Vercel.
- `GOOGLE_SHEET_NAME`: the existing spreadsheet name (the default is
  `Mob Price Monitor`).
- `FRONTEND_ORIGINS`: the exact Vercel production origin, for example
  `https://your-dashboard.vercel.app`. Multiple origins must be comma-separated.

The spreadsheet must be shared with the service account's `client_email` as a
viewer. The API already reads credentials exclusively from the environment.

## Dashboard access analytics

Every dashboard session and module navigation is appended to a Google Sheets
worksheet named `dashboard_access_log`. This tracking is global and does not
depend on the Pricing password, so visits to Social Voice, Consumer Voice and
the other public modules are included. Each row contains UTC and local event
times, `session_start` or `page_view`, an anonymous per-tab session ID, the
module path, the server-observed IP address and a two-letter ISO country code.
Count `session_start` rows for visits; use `page_view` rows for module usage. A
new anonymous session starts after 30 minutes without dashboard navigation.

Set `ACCESS_ANALYTICS_GOOGLE_SHEET_ID` to write into a dedicated spreadsheet,
or leave it empty to use `ACCESS_ANALYTICS_GOOGLE_SHEET_NAME` (which defaults
to `GOOGLE_SHEET_NAME`). The worksheet is created automatically when missing.
The destination spreadsheet must be shared with the service account as an
editor because analytics is append-only. Configure the worksheet name and
display timezone with `ACCESS_ANALYTICS_WORKSHEET` and
`ACCESS_ANALYTICS_TIMEZONE`. Analytics failures are logged but never block the
dashboard.

Country lookup uses `https://api.country.is/{ip}` by default. It runs inside
the existing background analytics task, has a two-second timeout and caches
each IP result for 24 hours, so lookup latency or failure cannot block the
dashboard. Failed or non-public IP lookups are recorded as `Unknown`. On an
existing worksheet, deployment extends the legacy six-column header with a
new `country` column without changing historical rows. Override the lookup
URL, timeout or cache TTL with `ACCESS_ANALYTICS_COUNTRY_LOOKUP_URL`,
`ACCESS_ANALYTICS_COUNTRY_LOOKUP_TIMEOUT_SECONDS` and
`ACCESS_ANALYTICS_COUNTRY_CACHE_TTL_SECONDS`.

Consumer Voice reads `Consumer_voice_dump` from
`CONSUMER_VOICE_GOOGLE_SHEET_ID`. Its in-process snapshot refreshes every 15
minutes by default. `review_id`, `sales_order_id` and `user_id` are sensitive and
are dropped on load; the pages show `comment_id` (one per `review_id`, for example
`PK-00012`) so a review can be looked up in the sheet. If Google Sheets is temporarily unavailable, the API serves
the bundled `data/consumer_voice_reviews.csv` snapshot and marks the response
as stale.

Product Intelligence reads the `product_master` worksheet of the dedicated
"EL Product Master" spreadsheet (`PRODUCT_FEATURES_SOURCE=google`,
`PRODUCT_FEATURES_GOOGLE_SHEET_ID`). It uses an isolated six-hour cache and falls
back to the bundled `api/data/product_features.csv` snapshot (PK only) when the
sheet is unavailable. Rows whose `spec_status` is `pending` are hidden until
they have been researched; `needs_review` and `auto` rows show a badge.

The sheet is maintained by `product_sync.py` (GitHub Actions workflow
"Product Master Weekly Sync": Mondays, and whenever `product_spec_patches.csv`
changes on `main`). It reads `drz_sku_virants` read-only, adds PK and BD Mobile
products that are missing, attaches Daraz product ids, copies specs between
memory variants of a model, applies the reviewed specs in
`product_spec_patches.csv` (one row per model; `memory` limits a row to one
variant) and validates every row. Models still missing valid specs are listed
in the `product_spec_queue` tab; add their specs to the patch file, or edit
`product_master` directly and set `spec_status` to `verified`. Rows that are
`verified` or have `locked` set to `TRUE` are never rewritten by patches. No paid
API is used. The workflow needs the `GOOGLE_SERVICE_ACCOUNT_JSON` secret and the
`PRODUCT_MASTER_SHEET_ID` repository variable; the service account needs
Editor access to the spreadsheet.

The comparison board also shows Consumer Voice metrics per product
(`api/src/services/product_voice.py`): rating, positive/negative share, most
praised and most complained topics, recent alerts, and review mentions per spec
group (battery, camera, display...). Reviews are linked to a SKU by Daraz product
id (`daraz_product_ids`) and, for rows without ids, by the review's "model
memory" name in the same market. A SKU without reviews of its own shows the
whole model, labelled "All variants of this model". "View in Consumer Voice"
opens `/consumer-voice?venture=..&productId=..` with that product pre-filtered.

Social Voice reads `social_intelligence_master` from the same Google Sheet and
refreshes its in-process snapshot every 15 minutes. The bundled
`api/data/social_intelligence_v2_2.csv` is used only when Google Sheets is
temporarily unavailable. Historical social images are deployed from
`api/data/social_media_assets`; future crawler output should move to object
storage so new media can be published without a redeploy.

### Vercel frontend

Import the repository into Vercel and set the root directory to
`dashboard-v2/frontend`. `vercel.json` supplies the Vite build/output settings
and the SPA fallback required for React Router routes.

Set `VITE_API_BASE_URL` to the Render service origin (for example,
`https://your-api-service.onrender.com`) for Production and any desired Preview
environment. Vite embeds this public value at build time; it must not contain
credentials. A trailing slash is accepted and normalized. When the variable is
unset, requests remain relative so local development continues to use Vite's
localhost-only development proxy.

## Pricing access password

Pricing pages and every `/api/pricing/*` data endpoint are protected by a
server-validated password. Set `PRICING_ACCESS_PASSWORD` on the Render service;
the application fails closed when this variable is missing. Successful login
creates an eight-hour session by default. Override `PRICING_SESSION_SECONDS` if
a different duration is required. Never add the real password to a frontend
environment variable or commit it to this repository.

## Consumer Voice download password

The Review explorer filter has a Download button that exports the matching
reviews to Excel. Set `CONSUMER_VOICE_DOWNLOAD_PASSWORD` on the Render service;
downloads stay off while it is missing. The API checks the password on every
download and pauses downloads after 20 wrong passwords in 15 minutes. The file
has every column of the sheet, including review, order and buyer IDs, which no
other endpoint returns, so share the password only with people who may see them.
This repository is public: never commit the real password, or a hash of it.

After both services have URLs, update `FRONTEND_ORIGINS` on Render with the
final Vercel origin and redeploy the API. Verify `/api/health`, then open Price
Gap Analysis in the deployed frontend and confirm browser requests target the
Render origin without CORS errors.

## Golden Eye

Golden Eye (`/golden-eye`) shows viral videos and why they worked. It is in a
confidential test phase, so every data endpoint needs its own password. Set two
variables on the Render service; the module stays closed while either is missing:

- `GOLDEN_EYE_ACCESS_PASSWORD`: the module password. Changing it signs everyone out.
- `GOLDEN_EYE_GOOGLE_SHEET_ID`: the spreadsheet with the tabs `videos`,
  `breakdowns` and `insights`, shared with the service account as Viewer.

An optional fourth tab, `cards`, gives each video its display name, intro, price,
group, `is_product` (yes/no) and `cover`, a small JPEG as base64 text (keep it
under 32,000 characters, the Excel cell limit). TikTok's own cover links expire, so they are not used.

Login pauses after 20 wrong passwords in 15 minutes. The sheet is re-read every
15 minutes. Keep video ids as plain text, because Sheets rounds 19-digit numbers.
This repository is public: never commit the password, the sheet id or sheet data.

## Parity and identity
The framework-neutral domain module safely copies/adapts V1 preparation, `sku_master` primary and unique URL fallback mapping, latest platform-row selection, and gap calculation. No Streamlit formatting was copied. `gapPct` remains `(darazPrice - competitorPrice) / darazPrice`. Alert policy intentionally changes to Green ≤ 0, Orange > 0 and < 0.03, Red ≥ 0.03.

`productId` is a deterministic slug of normalized `country + brand + standardized model + normalized memory` (for example `pk-samsung-galaxy-a55-8-256`). It never depends on DataFrame order or Python `hash()`.

## Endpoints
- `GET /api/health` (never accesses Sheets)
- `GET /api/pricing/filters`
- `GET /api/pricing/gap` (server filtered; 100 rows by default, maximum 500)
- `GET /api/pricing/trend`
- `GET /api/pricing/dashboard` (cached combined first-screen payload)
- `GET /api/products/filters` (cascading Brand, Model, Memory and SKU options)
- `GET /api/products/compare` (one to six repeated `skuId` query parameters)
- `GET /api/social-intelligence/filters`
- `GET /api/social-intelligence/dashboard`
- `GET /api/social-intelligence/media/{filename}`

Gap and trend endpoints default to the latest seven calendar days available in
the data. Today Action requests a one-day window. Trend responses are capped to
a maximum 31-day window even when a wider explicit range is supplied.
