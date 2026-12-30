import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Cell, Pie, PieChart, PolarAngleAxis, PolarGrid, Radar, RadarChart, ResponsiveContainer, Tooltip } from "recharts";

import { SidePanel } from "../components/SidePanel";
import { ApiError, consumerVoiceApi } from "../lib/api";
import type { ConsumerVoiceDashboard as ConsumerVoiceData, ConsumerVoiceFilters } from "../types/consumerVoice";

const COLORS = ["#d9534f", "#e8875a", "#e0b34e", "#8cc59e", "#3fa46a"];
const sentimentLabel = { all: "All", positive: "Positive", neutral: "Neutral", negative: "Negative" } as const;
type FilterState = { venture: string; brand: string; productIds: string; dateFrom: string; dateTo: string };
const emptyFilter = (): FilterState => ({ venture: "", brand: "", productIds: "", dateFrom: "", dateTo: "" });
export const DEFAULT_WINDOW_DAYS = 7;
const addDays = (iso: string, days: number) => {
  const date = new Date(`${iso}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
};
/** The last 7 days of data, ending on the newest review date. */
export const defaultWindow = (latest: string | null | undefined, earliest?: string | null) => {
  if (!latest) return { dateFrom: "", dateTo: "" };
  const from = addDays(latest, -(DEFAULT_WINDOW_DAYS - 1));
  return { dateFrom: earliest && from < earliest ? earliest : from, dateTo: latest };
};
const shortDate = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
export function windowLabel(filter: { dateFrom: string; dateTo: string }, latest?: string | null, earliest?: string | null) {
  if (!filter.dateFrom && !filter.dateTo) return "All time";
  const standard = defaultWindow(latest, earliest);
  const range = `${filter.dateFrom ? shortDate(filter.dateFrom) : "Start"} – ${filter.dateTo ? shortDate(filter.dateTo) : "latest"}`;
  return filter.dateFrom === standard.dateFrom && filter.dateTo === standard.dateTo ? `Last ${DEFAULT_WINDOW_DAYS} days · ${range}` : range;
}
// The Product module links here with ?venture=PK&productId=1&productId=2 to open one product's reviews.
const linkedFilter = (): FilterState => {
  const params = new URLSearchParams(window.location.search);
  return { ...emptyFilter(), venture: params.get("venture") ?? "", productIds: params.getAll("productId").join(",") };
};

function buildParams(filter: FilterState, section: string, extras?: Record<string, string>) {
  const params = new URLSearchParams({ section, ...extras });
  if (filter.venture) params.set("venture", filter.venture);
  if (filter.brand) params.set("brand", filter.brand);
  if (filter.productIds) filter.productIds.split(",").forEach((id) => params.append("productId", id));
  if (filter.dateFrom) params.set("dateFrom", filter.dateFrom);
  if (filter.dateTo) params.set("dateTo", filter.dateTo);
  return params;
}

function Stars({ rating }: { rating: number | null }) {
  if (!rating) return <span className="not-rated">Not rated</span>;
  return <span aria-label={`${rating} stars`} className="stars">{"★★★★★".slice(0, rating)}<span>{"★★★★★".slice(rating)}</span></span>;
}

/** The public ID of one review; colleagues look it up in the sheet. Click to copy. */
function CommentId({ id }: { id?: string | null }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 1500);
    return () => window.clearTimeout(timer);
  }, [copied]);
  if (!id) return null;
  const copy = () => { navigator.clipboard?.writeText(id).then(() => setCopied(true), () => undefined); };
  return <button type="button" className="comment-id" title="Copy comment ID" aria-label={`Copy comment ID ${id}`} onClick={copy}>{copied ? "Copied" : `ID ${id}`}</button>;
}

type Review = NonNullable<ConsumerVoiceData["reviews"]>[number];

function ReviewPanel({ review, onClose }: { review: Review; onClose: () => void }) {
  return <SidePanel label={`Review of ${review.productName}`} onClose={onClose}>
    <div className="side-panel-chips"><span>{review.venture}</span><span>{review.brand}</span><span className={review.sentiment}>{sentimentLabel[review.sentiment]}</span></div>
    <h2>{review.productName}</h2>
    <div className="side-panel-by"><Stars rating={review.rating} />{review.date && <span>{review.date}</span>}<span>Helpful {review.upvotes}</span><CommentId id={review.commentId} /></div>
    <div className="side-panel-text">{review.review || "No written review"}</div>
    {review.tags.length > 0 && <div className="side-panel-chips">{review.tags.map((tag) => <span key={tag}>{tag}</span>)}</div>}
    {review.images.length > 0 && <div className="side-panel-photos">{review.images.map((image, index) => <a key={image} href={image} target="_blank" rel="noreferrer"><img src={image} alt={`Customer photo ${index + 1} of ${review.images.length}`} /></a>)}</div>}
  </SidePanel>;
}

/** Click anywhere on the card to read the whole review; the photo strip still scrolls sideways. */
export function ReviewCard({ review }: { review: Review }) {
  const [open, setOpen] = useState(false);
  return <article className="review-card">{review.images.length > 0 && <div className="review-images" onClick={() => setOpen(true)}>{review.images.map((image, index) => <img key={image} src={image} alt={`${review.productName} customer photo ${index + 1}`} loading="lazy" />)}</div>}<div className="review-body"><div className="review-top"><Stars rating={review.rating} /><span>{review.date}</span></div><h3 title={review.productName}><button type="button" className="review-open" aria-haspopup="dialog" onClick={() => setOpen(true)}>{review.productName}</button></h3><p>{review.review || "No written review"}</p><div className="review-tags">{review.tags.slice(0, 2).map((tag) => <span key={tag}>{tag}</span>)}</div><footer><span>{review.venture} · {review.brand}</span><CommentId id={review.commentId} /><span>Helpful {review.upvotes}</span></footer></div>{open && <ReviewPanel review={review} onClose={() => setOpen(false)} />}</article>;
}

function MetricCard({ label, value, note, accent }: { label: string; value: string; note: string; accent: string }) {
  return <div className="metric-card"><div className={`metric-accent ${accent}`} /><p>{label}</p><strong>{value}</strong><span>{note}</span></div>;
}

/** Exports the reviews matching the filters to Excel, after a password the server checks. */
function DownloadReviews({ filter, sentiment, count }: { filter: FilterState; sentiment: string; count?: number }) {
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const close = () => { setOpen(false); setPassword(""); setError(""); };
  const download = async (event: React.FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const file = await consumerVoiceApi.download({
        password,
        venture: filter.venture ? [filter.venture] : [],
        brand: filter.brand ? [filter.brand] : [],
        productId: filter.productIds ? filter.productIds.split(",") : [],
        sentiment,
        dateFrom: filter.dateFrom || null,
        dateTo: filter.dateTo || null,
      });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(file);
      link.download = `consumer_voice_${filter.dateFrom || "start"}_to_${filter.dateTo || "latest"}.xlsx`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(link.href), 30_000);
      close();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Download failed. Please try again shortly.");
    } finally {
      setBusy(false);
    }
  };
  if (!open) return <button type="button" className="download-open" onClick={() => setOpen(true)}>Download</button>;
  return <form className="download-form" onSubmit={download}>
    <span>{count != null ? `${count.toLocaleString("en")} matching reviews · Excel` : "Matching reviews · Excel"}</span>
    <input type="password" aria-label="Download password" placeholder="Password" autoComplete="off" autoFocus required value={password} onChange={(event) => { setPassword(event.target.value); setError(""); }} />
    <button type="submit" className="download-open" disabled={busy || count === 0}>{busy ? "Preparing…" : "Download Excel"}</button>
    <button type="button" onClick={close}>Cancel</button>
    {error && <p role="alert">{error}</p>}
  </form>;
}

function LocalFilters({ label, value, onChange, options, children }: {
  label: string;
  value: FilterState;
  onChange: (value: FilterState) => void;
  options?: ConsumerVoiceFilters["options"];
  children?: React.ReactNode;
}) {
  const availableProducts = options?.products.filter((product) => !value.venture || product.venture === value.venture) ?? [];
  const brands = value.venture
    ? [...new Set(availableProducts.map((product) => product.brand))].sort()
    : options?.brands ?? [];
  const products = availableProducts.filter((product) => !value.brand || product.brand === value.brand);
  const activeCount = Object.values(value).filter(Boolean).length;
  return <details className="module-filter">
    <summary>Filters{activeCount > 0 && <b>{activeCount}</b>}</summary>
    <div className="module-filter-popover" aria-label={`${label} filters`}>
      <label>Venture<select value={value.venture} onChange={(event) => onChange({ ...value, venture: event.target.value, brand: "", productIds: "" })}><option value="">All ventures</option>{options?.ventures.map((item) => <option key={item}>{item}</option>)}</select></label>
      <label>Brand<select value={value.brand} onChange={(event) => onChange({ ...value, brand: event.target.value, productIds: "" })}><option value="">All brands</option>{brands.map((item) => <option key={item}>{item}</option>)}</select></label>
      <label className="product-filter">Product<select value={value.productIds} onChange={(event) => onChange({ ...value, productIds: event.target.value })}><option value="">All products</option>{products.map((item) => <option key={`${item.venture}-${item.id}`} value={item.ids.join(",")}>{item.name}</option>)}</select></label>
      <label>From<input type="date" lang="en" min={options?.dateRange.min ?? undefined} max={options?.dateRange.max ?? undefined} value={value.dateFrom} onChange={(event) => onChange({ ...value, dateFrom: event.target.value })} /></label>
      <label>To<input type="date" lang="en" min={options?.dateRange.min ?? undefined} max={options?.dateRange.max ?? undefined} value={value.dateTo} onChange={(event) => onChange({ ...value, dateTo: event.target.value })} /></label>
      <div className="module-filter-actions">
        <button onClick={() => onChange({ ...value, dateFrom: "", dateTo: "" })}>All time</button>
        <button onClick={() => onChange({ ...emptyFilter(), ...defaultWindow(options?.dateRange.max, options?.dateRange.min) })}>Reset</button>
        {children}
      </div>
    </div>
  </details>;
}

function SectionHeader({ eyebrow, title, count, period, filter }: { eyebrow: string; title: string; count?: number; period?: string; filter: React.ReactNode }) {
  return <header className="section-heading"><div><span>{eyebrow}</span><h2>{title}</h2>{count != null && <small>{count} matching reviews{period ? ` · ${period}` : ""}</small>}</div>{filter}</header>;
}

export function ConsumerVoiceDashboard() {
  const filters = useQuery({ queryKey: ["consumer-voice-filters"], queryFn: consumerVoiceApi.filters });
  const [overviewFilter, setOverviewFilter] = useState<FilterState>(linkedFilter);
  const [signalsFilter, setSignalsFilter] = useState<FilterState>(linkedFilter);
  const [reviewsFilter, setReviewsFilter] = useState<FilterState>(linkedFilter);
  const [sentiment, setSentiment] = useState<keyof typeof sentimentLabel>("all");
  const [sort, setSort] = useState("recent");
  const latest = filters.data?.options.dateRange.max;
  const earliest = filters.data?.options.dateRange.min;

  // Open on the last 7 days once the newest review date is known. A link from the
  // Product module to one product's reviews keeps all of that product's history.
  const [windowApplied, setWindowApplied] = useState(false);
  useEffect(() => {
    if (windowApplied || !latest) return;
    setWindowApplied(true);
    const start = (filter: FilterState) => (filter.productIds || filter.dateFrom || filter.dateTo ? filter : { ...filter, ...defaultWindow(latest, earliest) });
    setOverviewFilter(start);
    setSignalsFilter(start);
    setReviewsFilter(start);
  }, [latest, earliest, windowApplied]);
  // Wait for the filter options so the page does not load all-time data first.
  const ready = windowApplied || filters.isError || (filters.isSuccess && !latest);

  const overviewParams = useMemo(() => buildParams(overviewFilter, "overview"), [overviewFilter]);
  const signalsParams = useMemo(() => buildParams(signalsFilter, "signals"), [signalsFilter]);
  const reviewsParams = useMemo(() => buildParams(reviewsFilter, "reviews", { sentiment, sort, limit: "24" }), [reviewsFilter, sentiment, sort]);
  const overview = useQuery({ queryKey: ["consumer-voice-overview", overviewParams.toString()], queryFn: () => consumerVoiceApi.dashboard(overviewParams), enabled: ready });
  const signals = useQuery({ queryKey: ["consumer-voice-signals", signalsParams.toString()], queryFn: () => consumerVoiceApi.dashboard(signalsParams), enabled: ready });
  const reviews = useQuery({ queryKey: ["consumer-voice-reviews", reviewsParams.toString()], queryFn: () => consumerVoiceApi.dashboard(reviewsParams), enabled: ready });

  const options = filters.data?.options;
  const overviewData = overview.data;
  const signalsData = signals.data;
  const reviewData = reviews.data;
  const totalStars = overviewData?.stars?.reduce((sum, row) => sum + row.count, 0) ?? 0;
  const allQueries = [overview, signals, reviews];
  const hasFatalError = allQueries.some((query) => query.isError && !query.data);
  const hasRefreshError = filters.isError || allQueries.some((query) => query.isError && query.data);
  const sourceMeta = overviewData?.meta ?? filters.data?.meta;
  const refreshedAt = sourceMeta?.cacheGeneratedAt
    ? new Date(sourceMeta.cacheGeneratedAt).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })
    : null;

  if (hasFatalError) return <div className="error-panel"><p>Consumer Voice data is temporarily unavailable.</p><button onClick={() => { filters.refetch(); overview.refetch(); signals.refetch(); reviews.refetch(); }}>Retry</button></div>;

  return <div className="consumer-page compact-consumer-page">
    {hasRefreshError && <div className="refresh-warning"><span>Could not refresh all Consumer Voice modules. Showing the last successful result where available.</span><button onClick={() => { filters.refetch(); overview.refetch(); signals.refetch(); reviews.refetch(); }}>Retry</button></div>}
    <div className="page-intro"><div><span>Consumer Voice Intelligence</span><h1>Customer experience at a glance</h1></div><p>{sourceMeta?.stale ? "Using the latest saved snapshot" : "Data Synced"}{refreshedAt ? ` - ${refreshedAt}` : ""}</p></div>

    <section className="dashboard-module overview-module">
      <SectionHeader eyebrow="Business overview" title="Ratings and experience health" count={overviewData?.meta?.filteredCount} period={windowLabel(overviewFilter, latest, earliest)} filter={<LocalFilters label="Business overview" value={overviewFilter} onChange={setOverviewFilter} options={options} />} />
      {overview.isPending ? <div className="module-loading">Loading overview…</div> : <>
        <div className="metric-grid compact-metrics">
          <MetricCard label="Overall rating" value={overviewData?.metrics?.averageRating?.toFixed(2) ?? "—"} note={`${overviewData?.metrics?.ratedReviewCount ?? 0} rated`} accent="accent-violet" />
          <MetricCard label="Positive rate" value={overviewData?.metrics?.positiveRate != null ? `${Math.round(overviewData.metrics.positiveRate * 100)}%` : "—"} note="4–5 star share" accent="accent-emerald" />
          <MetricCard label="Review volume" value={(overviewData?.metrics?.reviewCount ?? 0).toLocaleString()} note={`${overviewData?.metrics?.imageReviewCount ?? 0} with images`} accent="accent-sky" />
        </div>
        <div className="analytics-grid compact-analytics">
          <article className="panel radar-panel"><header><div><span>Experience dimensions</span><h3>Product, seller and logistics</h3></div><span className="panel-note">/ 5</span></header>
            <div className="dimension-scores">{overviewData?.dimensions?.map((item) => <div key={item.dimension}><span>{item.dimension}</span><strong>{item.score?.toFixed(2) ?? "—"}</strong></div>)}</div>
            <div className="chart-wrap"><ResponsiveContainer width="100%" height="100%"><RadarChart data={overviewData?.dimensions}><PolarGrid stroke="#e8e8ed" /><PolarAngleAxis dataKey="dimension" tick={{ fill: "#6e6e73", fontSize: 11 }} /><Radar dataKey="score" stroke="#2b7bd9" fill="#2b7bd9" fillOpacity={0.24} strokeWidth={2} /><Tooltip /></RadarChart></ResponsiveContainer></div>
          </article>
          <article className="panel star-panel"><header><div><span>Rating mix</span><h3>Star distribution</h3></div><span className="panel-note">{totalStars} rated</span></header>
            <div className="star-layout"><div className="donut"><ResponsiveContainer width="100%" height="100%"><PieChart><Pie data={overviewData?.stars} dataKey="count" nameKey="rating" innerRadius={48} outerRadius={68} paddingAngle={2}>{overviewData?.stars?.map((entry, index) => <Cell key={entry.rating} fill={COLORS[index]} />)}</Pie><Tooltip formatter={(value, name) => [`${value} reviews`, `${name} star`]} /></PieChart></ResponsiveContainer><div><strong>{overviewData?.metrics?.averageRating?.toFixed(1) ?? "—"}</strong><span>average</span></div></div>
            <div className="star-bars">{[...(overviewData?.stars ?? [])].reverse().map((row) => <div key={row.rating}><span>{row.rating} ★</span><i><b style={{ width: totalStars ? `${(row.count / totalStars) * 100}%` : "0%", background: COLORS[row.rating - 1] }} /></i><strong>{row.count}</strong></div>)}</div></div>
          </article>
        </div>
      </>}
    </section>

    <section className="dashboard-module signals-module">
      <SectionHeader eyebrow="Customer signals" title="Topics and exceptions" count={signalsData?.meta?.filteredCount} period={windowLabel(signalsFilter, latest, earliest)} filter={<LocalFilters label="Customer signals" value={signalsFilter} onChange={setSignalsFilter} options={options} />} />
      {signals.isPending ? <div className="module-loading">Loading signals…</div> : <div className="signals-grid compact-signals">
        <article className="panel tag-panel"><header><div><span>Customer language</span><h3>Detailed review themes</h3></div><span className="panel-note">Aspect · sentiment</span></header>
          <div className="tag-cloud">{signalsData?.tags?.length ? signalsData.tags.slice(0, 14).map((tag) => <span key={`${tag.label}-${tag.sentiment}`} className={`tag tag-${tag.sentiment}`} style={{ fontSize: `${Math.min(15, 11 + tag.count * 0.22)}px` }}><span>{tag.label}</span><em>{tag.sentiment}</em><b>{tag.count}</b></span>) : <p className="empty">No recurring themes.</p>}</div>
        </article>
        <article className="panel alert-panel"><header><div><span>Action queue</span><h3>Exceptions</h3></div><span className="alert-count">{signalsData?.alerts?.length ?? 0}</span></header>
          <div className="alert-list">{signalsData?.alerts?.length ? signalsData.alerts.slice(0, 6).map((alert, index) => <div className="alert-row" key={`${alert.productId}-${index}`}><div className="alert-icon">!</div><div><div className="alert-meta"><span>{alert.venture}</span><span>{alert.rating ? `${alert.rating} ★` : "Unrated"}</span><span>{alert.date}</span><CommentId id={alert.commentId} /></div><h3>{alert.productName}</h3><p>{alert.review}</p><div className="reason-list">{alert.reasons.slice(0, 3).map((reason) => <span key={reason}>{reason}</span>)}</div></div></div>) : <p className="empty">No exceptions detected.</p>}</div>
        </article>
      </div>}
    </section>

    <section className="dashboard-module review-section compact-review-section">
      <SectionHeader eyebrow="Review explorer" title="Read the customer voice" count={reviewData?.meta?.filteredCount} period={windowLabel(reviewsFilter, latest, earliest)} filter={<LocalFilters label="Review explorer" value={reviewsFilter} onChange={setReviewsFilter} options={options}><DownloadReviews filter={reviewsFilter} sentiment={sentiment} count={reviewData?.meta?.filteredCount} /></LocalFilters>} />
      <div className="review-toolbar"><div className="segments">{Object.entries(sentimentLabel).map(([key, label]) => <button key={key} className={sentiment === key ? "active" : ""} onClick={() => setSentiment(key as keyof typeof sentimentLabel)}>{label}</button>)}</div><select value={sort} onChange={(event) => setSort(event.target.value)}><option value="recent">Most recent</option><option value="helpful">Most helpful</option></select></div>
      {reviews.isPending ? <div className="module-loading">Loading reviews…</div> : <div className="review-grid">{reviewData?.reviews?.map((review) => <ReviewCard key={review.id} review={review} />)}</div>}
      {!reviews.isPending && !reviewData?.reviews?.length && <p className="empty">No reviews match the selected filters.</p>}
    </section>
  </div>;
}
