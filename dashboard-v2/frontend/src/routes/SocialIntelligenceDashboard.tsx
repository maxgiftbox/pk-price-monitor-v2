import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { socialIntelligenceApi } from "../lib/api";
import type { SocialGtmRow } from "../types/socialIntelligence";

/* Social Voice for GTM / Marketing. Every module aggregates the same tagged rows client-side,
   so each one carries its own market and period filter. */

type Market = "PK" | "BD" | "All";
type Group = "video" | "feed";

const COLORS: Record<string, string> = { vivo: "#2b7bd9", TECNO: "#4fb3bf", OPPO: "#3fa46a", Xiaomi: "#e09a3e", itel: "#d9534f", Infinix: "#b98a4e", realme: "#d4b23f", Samsung: "#5b6bd6", HONOR: "#9b7fd1", nubia: "#3d9a8e" };
const BRANDS = Object.keys(COLORS);
// Operators appear in social posts but are not phone brands; keep them apart in the brand filter.
const OPERATORS = new Set(["jazz", "zong", "telenor", "ufone", "grameenphone", "banglalink", "robi", "airtel", "teletalk"]);
const isOperator = (name: string) => OPERATORS.has(name.toLowerCase());
const CAT_NAME: Record<string, string> = { P: "Product", F: "Feature", C: "Campaign", M: "Market" };
const CAT_COLOR: Record<string, string> = { Product: "#2b7bd9", Feature: "#4fb3bf", Campaign: "#e09a3e", Market: "#86868b" };
const ANGLES = ["Launch", "Promo", "Product / Lifestyle", "Sports / Events", "KOL / Review", "News / Industry"];
const VIDEO = new Set(["TikTok", "YouTube"]);
const FEED = new Set(["Facebook", "Instagram", "X"]);
const MARKET_NAME: Record<Market, string> = { PK: "Pakistan", BD: "Bangladesh", All: "Both" };
const KINDS: [string, string][] = [["price", "Price cut / cashback"], ["gift", "Gift & bundle"], ["fin", "Installments"], ["list", "Launch price"]];
const KIND_NAME = Object.fromEntries(KINDS) as Record<string, string>;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const color = (brand: string) => COLORS[brand] ?? "#aeaeb2";
const firstBrand = (row: SocialGtmRow) => row.b[0] ?? "—";
const engagement = (row: SocialGtmRow) => (row.l ?? 0) + (row.cm ?? 0);
const shortDate = (day: string) => `${MONTHS[Number(day.slice(5, 7)) - 1]} ${Number(day.slice(8))}`;
const addDays = (day: string, n: number) => { const date = new Date(`${day}T00:00:00Z`); date.setUTCDate(date.getUTCDate() + n); return date.toISOString().slice(0, 10); };
const fmt = (n: number | null | undefined) => n == null ? "—" : n >= 1e9 ? `${(n / 1e9).toFixed(1)}B` : n >= 1e6 ? `${(n / 1e6).toFixed(n >= 1e8 ? 0 : 1)}M` : n >= 1e3 ? `${(n / 1e3).toFixed(n >= 1e5 ? 0 : 1)}K` : String(Math.round(n));
const titleCase = (text: string) => text.replace(/(^|\s)([a-z])/g, (_m, a: string, b: string) => a + b.toUpperCase()).replace(/\bRs\.?/gi, "Rs").replace(/\bBdt\b/g, "BDT").replace(/\bPkr\b/g, "PKR").replace(/\bTk\b/g, "Tk").replace(/\bEmi\b/g, "EMI");

const rangeLabel = (from: string, to: string) => from === to ? shortDate(to) : `${shortDate(from)} – ${shortDate(to)}`;

function Dot({ brand }: { brand: string }) { return <i className="sv-dot" style={{ background: color(brand) }} />; }

function Seg<T extends string | number>({ label, value, options, onChange }: { label: string; value: T; options: { value: T; label: string; disabled?: boolean }[]; onChange: (value: T) => void }) {
  return <><span className="sv-lbl">{label}</span><div className="sv-seg">{options.map((item) => <button key={String(item.value)} type="button" disabled={item.disabled} aria-pressed={item.value === value} onClick={() => onChange(item.value)}>{item.label}</button>)}</div></>;
}

function FilterBar({ market, period, markets, periods, onMarket, onPeriod, range, children }: { market: Market; period: number; markets: Market[]; periods: number[]; onMarket: (m: Market) => void; onPeriod: (p: number) => void; range?: string; children?: React.ReactNode }) {
  return <div className="sv-bar">
    <Seg label="Market" value={market} options={markets.map((m) => ({ value: m, label: MARKET_NAME[m] }))} onChange={onMarket} />
    <Seg label="Period" value={period} options={periods.map((p) => ({ value: p, label: p === 1 ? "Latest day" : p ? `${p} days` : "All time" }))} onChange={onPeriod} />
    {children}
    {range && <span className="sv-range">{range}</span>}
  </div>;
}

function selectRows(rows: SocialGtmRow[], market: Market, period: number, end: string, first: string) {
  const start = period ? addDays(end, -period + 1) : first;
  return rows.filter((row) => (market === "All" || row.c === market) && row.d >= start && row.d <= end);
}

/* ---------- ① brand social index ---------- */
type Series = { brand: string; scores: number[]; avg: number };
function indexSeries(rows: SocialGtmRow[], market: Market, period: number, group: Group) {
  const platforms = group === "video" ? VIDEO : FEED;
  const inGroup = rows.filter((row) => row.c === market && platforms.has(row.p));
  if (!inGroup.length) return { days: [] as string[], series: [] as Series[], matureIdx: -1 };
  const groupEnd = inGroup.reduce((max, row) => (row.d > max ? row.d : max), inGroup[0].d);
  const groupFirst = inGroup.reduce((min, row) => (row.d < min ? row.d : min), inGroup[0].d);
  const earliest = addDays(groupFirst, 6);
  let start = period ? addDays(groupEnd, -period + 1) : earliest;
  if (start < earliest) start = earliest;
  const days: string[] = [];
  for (let day = start; day <= groupEnd; day = addDays(day, 1)) days.push(day);
  type Agg = { posts: number; earned: number; views: number; eng: number };
  const daily = new Map<string, Agg>();
  for (const row of inGroup) for (const brand of row.b) {
    if (!COLORS[brand]) continue;
    const key = `${brand}|${row.d}`;
    const agg = daily.get(key) ?? { posts: 0, earned: 0, views: 0, eng: 0 };
    if (row.at === "Brand") agg.posts += 1; else agg.earned += 1;
    agg.views += row.v ?? 0; agg.eng += engagement(row);
    daily.set(key, agg);
  }
  const raw: Record<string, Agg[]> = {};
  for (const brand of BRANDS) raw[brand] = days.map((day) => {
    const total = { posts: 0, earned: 0, views: 0, eng: 0 };
    for (let i = 0; i < 7; i += 1) { const agg = daily.get(`${brand}|${addDays(day, -i)}`); if (agg) { total.posts += agg.posts; total.earned += agg.earned; total.views += agg.views; total.eng += agg.eng; } }
    return total;
  });
  const components: Record<string, (a: Agg) => number> = group === "video"
    ? { reach: (a) => Math.log1p(a.views), eng: (a) => Math.log1p(a.eng), act: (a) => a.posts, ear: (a) => a.earned }
    : { eng: (a) => Math.log1p(a.eng), act: (a) => a.posts, ear: (a) => a.earned };
  let weights: Record<string, number> = group === "video" ? { reach: 0.4, eng: 0.3, act: 0.15, ear: 0.15 } : { eng: 0.45, act: 0.25, ear: 0.3 };
  const max: Record<string, number> = {};
  for (const key of Object.keys(components)) max[key] = Math.max(0, ...BRANDS.flatMap((brand) => raw[brand].map(components[key])));
  if (!max.ear) { const total = Object.entries(weights).filter(([k]) => k !== "ear").reduce((s, [, w]) => s + w, 0); weights = Object.fromEntries(Object.entries(weights).filter(([k]) => k !== "ear").map(([k, w]) => [k, w / total])); }
  const series = BRANDS.filter((brand) => raw[brand].some((a) => a.posts || a.earned)).map((brand) => {
    const scores = raw[brand].map((a) => Object.entries(weights).reduce((s, [k, w]) => s + (max[k] ? (components[k](a) / max[k]) * 100 : 0) * w, 0));
    return { brand, scores, avg: scores.reduce((s, x) => s + x, 0) / (scores.length || 1) };
  }).sort((a, b) => b.avg - a.avg);
  return { days, series, matureIdx: days.indexOf(addDays(groupEnd, -6)) };
}

function spreadLabels(items: { brand: string; score: number }[]) {
  const sorted = [...items].sort((a, b) => b.score - a.score);
  const gap = 7;
  const pos = sorted.map((item) => Math.max(2, Math.min(96, 100 - item.score)));
  for (let i = 1; i < pos.length; i += 1) pos[i] = Math.max(pos[i], pos[i - 1] + gap);
  const overflow = Math.max(0, (pos.at(-1) ?? 96) - 96);
  if (overflow) for (let i = 0; i < pos.length; i += 1) pos[i] -= overflow;
  return sorted.map((item, i) => ({ ...item, top: Math.max(0, pos[i]) }));
}

function IndexChart({ rows, market, period, group }: { rows: SocialGtmRow[]; market: Market; period: number; group: Group }) {
  const { days, series, matureIdx } = useMemo(() => indexSeries(rows, market, period, group), [rows, market, period, group]);
  const [shown, setShown] = useState<Set<string> | null>(null);
  useEffect(() => setShown(null), [market]);
  const visible = shown ?? new Set(series.slice(0, 5).map((s) => s.brand));
  const toggle = (brand: string) => { const next = new Set(visible); if (next.has(brand)) next.delete(brand); else next.add(brand); setShown(next); };
  const data = days.map((day, i) => {
    const point: Record<string, number | string | null> = { day };
    for (const s of series) {
      const value = Math.round(s.scores[i] * 10) / 10;
      point[s.brand] = matureIdx < 0 || i <= matureIdx ? value : null;
      point[`${s.brand}~`] = matureIdx >= 0 && i >= matureIdx ? value : null;
    }
    return point;
  });
  const lastFull = matureIdx > 0 ? matureIdx : days.length - 1;
  const labels = spreadLabels(series.filter((s) => visible.has(s.brand)).map((s) => ({ brand: s.brand, score: s.scores.at(-1) ?? 0 })));
  if (!days.length) return <p className="sv-empty">No channel data for this market.</p>;
  return <>
    <div className="sv-chart">
      <div className="sv-chart-plot"><ResponsiveContainer width="100%" height="100%"><LineChart data={data} margin={{ top: 8, right: 6, bottom: 0, left: -8 }}>
        <CartesianGrid stroke="#ececf0" vertical={false} />
        <XAxis dataKey="day" tickFormatter={shortDate} tick={{ fill: "#6e6e73", fontSize: 11 }} axisLine={{ stroke: "#d2d2d7" }} tickLine={false} minTickGap={24} />
        <YAxis domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} tick={{ fill: "#6e6e73", fontSize: 11 }} axisLine={false} tickLine={false} width={34} />
        <Tooltip content={({ active, payload, label }) => {
          if (!active || !payload?.length) return null;
          const seen = new Map<string, number>();
          payload.forEach((entry) => { const brand = String(entry.dataKey).replace(/~$/, ""); if (entry.value != null && !seen.has(brand)) seen.set(brand, Number(entry.value)); });
          return <div className="sv-tip"><strong>{shortDate(String(label))}</strong>{[...seen.entries()].sort((a, b) => b[1] - a[1]).map(([brand, value]) => <div key={brand}><Dot brand={brand} /><span>{brand}</span><b>{Math.round(value)}</b></div>)}</div>;
        }} />
        {series.filter((s) => visible.has(s.brand)).flatMap((s) => [
          <Line key={s.brand} dataKey={s.brand} type="monotone" stroke={color(s.brand)} strokeWidth={2} dot={false} activeDot={{ r: 4 }} connectNulls={false} isAnimationActive={false} />,
          <Line key={`${s.brand}~`} dataKey={`${s.brand}~`} type="monotone" stroke={color(s.brand)} strokeWidth={2} strokeDasharray="4 4" dot={false} activeDot={{ r: 4 }} isAnimationActive={false} legendType="none" />,
        ])}
      </LineChart></ResponsiveContainer></div>
      <aside className="sv-chart-labels" aria-hidden="true">{labels.map((item) => <span key={item.brand} style={{ top: `${item.top}%` }}>{item.brand}</span>)}</aside>
    </div>
    <div className="sv-legend">{series.map((s) => { const delta = s.scores[lastFull] - s.scores[0]; return <button key={s.brand} type="button" aria-pressed={visible.has(s.brand)} onClick={() => toggle(s.brand)}><Dot brand={s.brand} />{s.brand} <span className="sv-num">{Math.round(s.avg)}</span><span className={`sv-delta ${delta > 2 ? "up" : delta < -2 ? "dn" : ""}`}>{delta > 0 ? "▲" : delta < 0 ? "▼" : ""}{Math.abs(Math.round(delta))}</span></button>; })}</div>
  </>;
}

function IndexModule({ rows }: { rows: SocialGtmRow[] }) {
  const [market, setMarket] = useState<Market>("PK");
  const [period, setPeriod] = useState(7);
  const groups: { group: Group; title: string; plats: string[] }[] = [
    { group: "video", title: "Content & interest channels", plats: ["TikTok", "YouTube"] },
    { group: "feed", title: "Feed & community channels", plats: ["Facebook", "Instagram", "X"] },
  ];
  return <section className="sv-mod">
    <header><span className="sv-kicker">① Brand social index</span><h2>Brand attention over time, by channel type</h2></header>
    <div className="sv-bar">
      <Seg label="Market" value={market} options={(["PK", "BD"] as Market[]).map((m) => ({ value: m, label: MARKET_NAME[m] }))} onChange={setMarket} />
      <Seg label="Period" value={period} options={[{ value: 7, label: "7 days" }, { value: 14, label: "14 days" }, { value: 0, label: "All" }]} onChange={setPeriod} />
    </div>
    <div className="sv-row2">{groups.map((g) => <div key={g.group} className="sv-chartcard">
      <div className="sv-chart-head"><h3>{g.title}</h3><div>{g.plats.map((p) => <span key={p} className="sv-chip">{p}</span>)}</div></div>
      <IndexChart rows={rows} market={market} period={period} group={g.group} />
    </div>)}</div>
  </section>;
}

/* ---------- ② topics ---------- */
type Topic = { k: string; t: string; cat: string; n: number; e: number; v: number; early: number; late: number; w: number; top: string[] };
function topicStats(rows: SocialGtmRow[], period: number, end: string): Topic[] {
  const half = addDays(end, -Math.floor((period || 78) / 2) + 1);
  const map = new Map<string, Topic & { brands: Record<string, number> }>();
  for (const row of rows) for (const k of row.k) {
    const [code, t] = k.split("|");
    const o = map.get(k) ?? { k, t, cat: CAT_NAME[code] ?? code, n: 0, e: 0, v: 0, early: 0, late: 0, w: 0, top: [], brands: {} };
    o.n += 1; o.e += engagement(row); o.v += row.v ?? 0; if (row.d >= half) o.late += 1; else o.early += 1;
    for (const brand of row.b) o.brands[brand] = (o.brands[brand] ?? 0) + 1;
    map.set(k, o);
  }
  return [...map.values()].filter((o) => o.n >= 2).map((o) => ({ ...o, w: (Math.log1p(o.n) * 0.6 + Math.log1p(o.e) * 0.25 + Math.log1p(o.v) * 0.15) * (o.cat === "Feature" ? 0.85 : 1), top: Object.entries(o.brands).sort((a, b) => b[1] - a[1]).slice(0, 2).map(([b]) => b) })).sort((a, b) => b.w - a.w);
}

function TopicModule({ rows, end, first, activeTopic, onTopic }: { rows: SocialGtmRow[]; end: string; first: string; activeTopic: string | null; onTopic: (k: string, market: Market, period: number) => void }) {
  const [market, setMarket] = useState<Market>("PK");
  const [period, setPeriod] = useState(7);
  const list = useMemo(() => topicStats(selectRows(rows, market, period, end, first), period, end), [rows, market, period, end, first]);
  const top = list.slice(0, 36);
  const maxW = top[0]?.w ?? 1, minW = top.at(-1)?.w ?? 0;
  const lead = list.filter((o) => o.cat !== "Feature").slice(0, 3);
  const cloud = top.map((o, i) => ({ o, s: (i * 37) % top.length })).sort((a, b) => a.s - b.s).map((x) => x.o);
  const movers = list.filter((o) => o.n >= 3).map((o) => ({ ...o, d: o.late - o.early })).sort((a, b) => b.d - a.d).slice(0, 6);
  return <section className="sv-mod">
    <header><span className="sv-kicker">② What people are talking about</span><h2>Topic map</h2></header>
    <FilterBar market={market} period={period} markets={["PK", "BD"]} periods={[7, 14, 28]} onMarket={setMarket} onPeriod={setPeriod} range={`${shortDate(addDays(end, -period + 1))} – ${shortDate(end)}`} />
    <div className="sv-topics">
      <div>
        <div className="sv-lead3">{lead.map((o, i) => <button key={o.k} type="button" onClick={() => onTopic(o.k, market, period)}><small>#{i + 1} topic · {o.cat.toLowerCase()}</small><strong>{o.t}</strong><small className="sv-num">{o.n} posts · {fmt(o.v || o.e)} {o.v ? "views" : "engagement"} · {o.top.join(", ")}</small></button>)}</div>
        <div className="sv-cloud">{cloud.length ? cloud.map((o) => { const size = 12 + ((o.w - minW) / (maxW - minW || 1)) * 22; const up = o.late > o.early * 1.3 && o.late >= 3; return <button key={o.k} type="button" aria-pressed={activeTopic === o.k} style={{ fontSize: `${size.toFixed(1)}px`, color: CAT_COLOR[o.cat] }} title={`${o.t}: ${o.n} posts · ${fmt(o.e)} likes+comments${o.v ? ` · ${fmt(o.v)} views` : ""}`} onClick={() => onTopic(o.k, market, period)}>{o.t}{up && <sup>▲</sup>}</button>; }) : <p className="sv-empty">No topics in this period.</p>}</div>
        <div className="sv-cat-legend">{Object.entries(CAT_COLOR).map(([cat, c]) => <span key={cat}><i className="sv-dot" style={{ background: c }} />{cat === "Product" ? "Product / model" : cat === "Feature" ? "Selling point" : cat === "Campaign" ? "Campaign & offer" : "Market & policy"}</span>)}</div>
      </div>
      <div className="sv-movers"><h3>Rising this period</h3><ol>{movers.map((o) => <li key={o.k}><span><span style={{ color: CAT_COLOR[o.cat], fontWeight: 650 }}>{o.t}</span><small>{o.top.join(", ") || "Multi-brand"}</small></span><span className={`sv-chip ${o.d > 0 ? "good" : ""}`}>{o.d > 0 ? "+" : ""}{o.d}</span></li>)}</ol></div>
    </div>
  </section>;
}

/* ---------- ③ creatives ---------- */
function CreativesModule({ rows, end, first, onOpen }: { rows: SocialGtmRow[]; end: string; first: string; onOpen: (id: string) => void }) {
  const [market, setMarket] = useState<Market>("PK");
  const [period, setPeriod] = useState(7);
  const [group, setGroup] = useState<Group>("video");
  const [rank, setRank] = useState<"views" | "likes">("views");
  const [ang, setAng] = useState("All");
  const isVideo = group === "video";
  let list = selectRows(rows, market, period, end, first).filter((row) => (isVideo ? VIDEO.has(row.p) : FEED.has(row.p)));
  if (isVideo && rank === "views") list = list.filter((row) => row.v);
  const counts: Record<string, number> = {};
  list.forEach((row) => { counts[row.ang] = (counts[row.ang] ?? 0) + 1; });
  if (ang !== "All") list = list.filter((row) => row.ang === ang);
  const key = rank === "views" ? (row: SocialGtmRow) => row.v ?? 0 : (row: SocialGtmRow) => row.l ?? 0;
  const top10 = [...list].sort((a, b) => key(b) - key(a) || engagement(b) - engagement(a)).slice(0, 10);
  return <section className="sv-mod">
    <header><span className="sv-kicker">③ Top 10 creatives</span><h2>Best-performing posts</h2></header>
    <FilterBar market={market} period={period} markets={["PK", "BD"]} periods={[1, 7, 14, 28]} onMarket={setMarket} onPeriod={setPeriod} range={rangeLabel(addDays(end, -period + 1), end)}>
      <Seg label="Channel" value={group} options={[{ value: "video" as Group, label: "TikTok + YouTube" }, { value: "feed" as Group, label: "FB + IG + X" }]} onChange={(g) => { setGroup(g); setAng("All"); if (g === "feed") setRank("likes"); }} />
      <Seg label="Rank by" value={rank} options={[{ value: "views" as const, label: "Views", disabled: !isVideo }, { value: "likes" as const, label: "Likes" }]} onChange={setRank} />
    </FilterBar>
    <div className="sv-chips">{["All", ...ANGLES.filter((a) => counts[a])].map((a) => <button key={a} type="button" aria-pressed={ang === a} onClick={() => setAng(a)}>{a}{a !== "All" && ` · ${counts[a]}`}</button>)}</div>
    <div className="sv-crlist">{top10.length ? top10.map((row, i) => { const rate = row.v ? ((row.l ?? 0) / row.v) * 100 : null; return <div key={row.id} className="sv-cr" role="button" tabIndex={0} onClick={() => onOpen(row.id)} onKeyDown={(e) => { if (e.key === "Enter") onOpen(row.id); }}>
      <span className="sv-rk">{i + 1}</span>
      <div className="sv-tt"><strong>{row.t}</strong><div className="sv-meta"><Dot brand={firstBrand(row)} /><span>{row.a}</span><span className="sv-chip">{row.p}</span><span className="sv-chip ac">{row.ang}</span>{row.at !== "Brand" && <span className="sv-chip warn">{row.at}</span>}{rank === "views" && rate != null && (row.v ?? 0) >= 50000 && rate < 0.3 && <span className="sv-chip bad" title="Many views but few likes, often a sign of paid boosting">Low like rate</span>}<span>{shortDate(row.d)}</span></div></div>
      <div className="sv-vv">{rank === "views" ? <><strong className="sv-num">{fmt(row.v)}</strong><small>views</small><span className="sv-num">{fmt(row.l)} likes · {rate == null ? "—" : `${rate.toFixed(1)}%`} like rate</span></> : <><strong className="sv-num">{fmt(row.l)}</strong><small>likes</small><span className="sv-num">{isVideo && row.v ? `${fmt(row.v)} views · ${rate!.toFixed(1)}% like rate` : `${fmt(row.cm ?? 0)} comments`}</span></>}</div>
    </div>; }) : <p className="sv-empty">No posts for this filter in the selected period.</p>}</div>
  </section>;
}

/* ---------- ④ promos ---------- */
type Offer = { key: string; ids: string[]; id: string; c: string; b: string; model: string[]; mech: string[]; val: string[]; valid: string; event: string; first: string; last: string; posts: number; plats: Set<string>; src: Set<string>; kind: string };
const kindOf = (mech: string[]) => mech.includes("Discount") || mech.includes("Cashback") ? "price" : mech.includes("Free gift / bundle") || mech.includes("Pre-booking bonus") || mech.includes("Service perk") ? "gift" : mech.includes("Installments") ? "fin" : "list";
function offers(rows: SocialGtmRow[]): Offer[] {
  const map = new Map<string, Offer>();
  for (const row of [...rows].sort((a, b) => (a.d < b.d ? -1 : 1))) {
    const p = row.pr; if (!p) continue;
    const brand = firstBrand(row);
    const key = [row.c, brand, p.model[0] ?? "", [...p.mech].sort().join("+"), p.val[0] ?? ""].join("|");
    let offer = map.get(key);
    if (!offer) { offer = { key, ids: [], id: row.id, c: row.c, b: brand, model: p.model, mech: p.mech, val: p.val, valid: p.valid, event: p.event, first: row.d, last: row.d, posts: 0, plats: new Set(), src: new Set(), kind: kindOf(p.mech) }; map.set(key, offer); }
    offer.last = row.d; offer.posts += 1; offer.ids.unshift(row.id); offer.plats.add(row.p); offer.src.add(row.at === "Brand" ? "Brand" : row.a);
    if (!offer.valid && p.valid) offer.valid = p.valid;
    if (row.at === "Brand") offer.id = row.id;
  }
  return [...map.values()].sort((a, b) => (a.last < b.last ? 1 : -1));
}

function PromoModule({ rows, end, first, onOpen }: { rows: SocialGtmRow[]; end: string; first: string; onOpen: (id: string, related: string[]) => void }) {
  const [market, setMarket] = useState<Market>("PK");
  const [period, setPeriod] = useState(7);
  const [kind, setKind] = useState("All");
  const all = useMemo(() => offers(selectRows(rows, market, period, end, first)), [rows, market, period, end, first]);
  const counts: Record<string, number> = {};
  all.forEach((o) => { counts[o.kind] = (counts[o.kind] ?? 0) + 1; });
  const list = kind === "All" ? all : all.filter((o) => o.kind === kind);
  const change = <T,>(setter: (v: T) => void) => (v: T) => { setter(v); setKind("All"); };
  return <section className="sv-mod">
    <header><span className="sv-kicker">④ Promo tracker</span><h2>Price and bundle offers from brands</h2></header>
    <FilterBar market={market} period={period} markets={["PK", "BD", "All"]} periods={[1, 7, 14, 28, 0]} onMarket={change(setMarket)} onPeriod={change(setPeriod)} range={rangeLabel(period ? addDays(end, -period + 1) : first, end)} />
    <div className="sv-sum"><div><small>Offers spotted</small><strong>{all.length}</strong></div><div><small>Brands promoting</small><strong>{new Set(all.map((o) => o.b)).size}</strong></div><div><small>Price cuts / cashback</small><strong style={{ color: "#ef7d3c" }}>{counts.price ?? 0}</strong></div><div><small>Gifts &amp; bundles</small><strong style={{ color: "#ef7d3c" }}>{counts.gift ?? 0}</strong></div></div>
    <div className="sv-chips">{[["All", "All"] as [string, string], ...KINDS.filter(([k]) => counts[k])].map(([k, label]) => <button key={k} type="button" aria-pressed={kind === k} onClick={() => setKind(k)}>{label}{k !== "All" && ` · ${counts[k]}`}</button>)}</div>
    <div className="sv-pgrid">{list.length ? list.map((o) => { const vals = o.val.map(titleCase); const via = [...o.src].filter((s) => s !== "Brand"); return <article key={o.key} className={`sv-pc k-${o.kind}`} role="button" tabIndex={0} onClick={() => onOpen(o.id, o.ids)} onKeyDown={(e) => { if (e.key === "Enter") onOpen(o.id, o.ids); }}>
      <div className="sv-pc-top"><span className="sv-pc-br"><Dot brand={o.b} />{o.b}<small>{o.model.join(", ") || "Range-wide"}{market === "All" ? ` · ${o.c}` : ""}</small></span><span className={`sv-chip ${o.kind === "price" ? "daraz" : o.kind === "gift" ? "ac" : ""}`}>{KIND_NAME[o.kind]}</span></div>
      <div className="sv-pc-hl">{vals[0] || o.mech.join(" + ")}</div>
      {vals.length > 1 && <div className="sv-pc-sub">{vals.slice(1).join(" · ")}</div>}
      <div className="sv-pc-sub">{o.mech.map((m) => <span key={m} className="sv-chip">{m}</span>)}{o.event && <span className="sv-chip warn">{o.event}</span>}</div>
      {o.valid && <div className="sv-pc-sub">⏱ {titleCase(o.valid)}</div>}
      <div className="sv-pc-ft"><span>Seen {shortDate(o.first)}{o.last !== o.first ? ` – ${shortDate(o.last)}` : ""} · {o.posts} post{o.posts > 1 ? "s" : ""} · {[...o.plats].join(", ")}{via.length ? ` · via ${via.slice(0, 2).join(", ")}` : ""}</span><span className="sv-link">Details →</span></div>
    </article>; }) : <p className="sv-empty">No price or bundle offers in this period.</p>}</div>
  </section>;
}

/* ---------- ⑤ feed ---------- */
type FeedState = { market: Market; from: string; to: string; q: string; brand: string; platform: string; source: string; accountType: string; angle: string; topic: string | null };
const emptyFeed: FeedState = { market: "PK", from: "", to: "", q: "", brand: "", platform: "", source: "", accountType: "", angle: "", topic: null };

function FeedModule({ rows, end, first, state, setState, onOpen }: { rows: SocialGtmRow[]; end: string; first: string; state: FeedState; setState: (s: FeedState) => void; onOpen: (id: string) => void }) {
  const [shown, setShown] = useState(25);
  useEffect(() => setShown(25), [state]);
  // Empty from/to means the default window: the latest 7 days of data.
  const defaultFrom = addDays(end, -6) < first ? first : addDays(end, -6);
  const from = state.from || defaultFrom;
  const to = state.to || end;
  const base = useMemo(() => rows.filter((r) => (state.market === "All" || r.c === state.market) && r.d >= from && r.d <= to), [rows, state.market, from, to]);
  const uniq = (f: (r: SocialGtmRow) => string[]) => [...new Set(base.flatMap(f).filter(Boolean))].sort((a, b) => a.localeCompare(b));
  const q = state.q.toLowerCase();
  const list = base
    .filter((r) => !state.topic || r.k.includes(state.topic))
    .filter((r) => !q || `${r.t} ${r.a} ${r.s} ${r.k.join(" ")}`.toLowerCase().includes(q))
    .filter((r) => (!state.brand || r.b.includes(state.brand)) && (!state.platform || r.p === state.platform) && (!state.source || r.m === state.source) && (!state.accountType || r.at === state.accountType) && (!state.angle || r.ang === state.angle))
    .sort((a, b) => (a.d < b.d ? 1 : a.d > b.d ? -1 : 0));
  const set = (patch: Partial<FeedState>) => setState({ ...state, ...patch });
  const select = (label: string, value: string, options: string[], key: keyof FeedState, all: string, name: (v: string) => string = (v) => v) => <label>{label}<select value={value} onChange={(e) => set({ [key]: e.target.value } as Partial<FeedState>)}><option value="">{all}</option>{options.map((o) => <option key={o} value={o}>{name(o)}</option>)}</select></label>;
  return <section className="sv-mod">
    <header className="sv-head-row"><div><span className="sv-kicker">⑤ All posts</span><h2>Every social record</h2></div><small>{list.length.toLocaleString()} of {rows.length.toLocaleString()} records · newest first</small></header>
    <div className="sv-bar">
      <Seg label="Market" value={state.market} options={(["All", "PK", "BD"] as Market[]).map((m) => ({ value: m, label: MARKET_NAME[m] }))} onChange={(market) => set({ market })} />
      <span className="sv-lbl">Date</span>
      <div className="sv-dates">
        <input type="date" aria-label="From date" value={from} min={first} max={to} onChange={(e) => { const v = e.target.value; if (v) set({ from: v, to: v > to ? v : to }); }} />
        <span>–</span>
        <input type="date" aria-label="To date" value={to} min={from} max={end} onChange={(e) => { const v = e.target.value; if (v) set({ to: v, from: v < from ? v : from }); }} />
      </div>
      <div className="sv-seg">{([["Latest day", end, end], ["7 days", addDays(end, -6), end], ["30 days", addDays(end, -29), end], ["All time", first, end]] as [string, string, string][]).map(([label, f, t]) => { const fr = f < first ? first : f; return <button key={label} type="button" aria-pressed={from === fr && to === t} onClick={() => set({ from: fr, to: t })}>{label}</button>; })}</div>
      <span className="sv-range">Data through {shortDate(end)}</span>
    </div>
    <div className="sv-feedbar">
      <label className="sv-search">Search<input value={state.q} placeholder="Title, account or topic" onChange={(e) => set({ q: e.target.value })} /></label>
      {(() => {
        const names = uniq((r) => r.b);
        const operators = names.filter(isOperator);
        return <label>Brand<select value={state.brand} onChange={(e) => set({ brand: e.target.value })}>
          <option value="">All brands</option>
          {names.filter((name) => !isOperator(name)).map((name) => <option key={name} value={name}>{name}</option>)}
          {operators.length > 0 && <optgroup label="Mobile operators">{operators.map((name) => <option key={name} value={name}>{name}</option>)}</optgroup>}
        </select></label>;
      })()}
      {select("Platform", state.platform, uniq((r) => [r.p]), "platform", "All platforms")}
      {select("Source", state.source, uniq((r) => [r.m]), "source", "All sources", (v) => (v === "watchlist" ? "Watchlist" : "Trend discovery"))}
      {select("Account type", state.accountType, uniq((r) => [r.at]), "accountType", "All account types")}
      {select("Content angle", state.angle, ANGLES, "angle", "All angles")}
      <button type="button" className="sv-reset" onClick={() => setState({ ...emptyFeed })}>Reset</button>
    </div>
    {state.topic && <div className="sv-active">Filtered by topic <span className="sv-chip ac">{state.topic.split("|")[1]} <button type="button" aria-label="Clear topic filter" onClick={() => set({ topic: null })}>×</button></span></div>}
    <div>{list.slice(0, shown).map((r) => <article key={r.id} className="sv-fr" role="button" tabIndex={0} onClick={() => onOpen(r.id)} onKeyDown={(e) => { if (e.key === "Enter") onOpen(r.id); }}>
      <time dateTime={r.d}>{shortDate(r.d)}</time>
      <div className="sv-fr-body"><div className="sv-meta"><Dot brand={firstBrand(r)} /><b>{r.a}</b>{state.market === "All" && <span className="sv-chip">{r.c}</span>}<span className="sv-chip">{r.p}</span><span className="sv-chip ac">{r.ang}</span>{r.at !== "Brand" && <span className="sv-chip warn">{r.at}</span>}{r.m === "trend_discovery" && <span className="sv-chip">Trend discovery</span>}{r.pr && <span className="sv-chip daraz">Promo</span>}</div><strong>{r.t || "(untitled)"}</strong>{r.s && r.s.slice(0, 60) !== r.t.slice(0, 60) && <p>{r.s}</p>}</div>
      <div className="sv-fr-m">{r.v ? <>{fmt(r.v)}<small>views</small></> : null}{r.l != null || r.cm != null ? <>{fmt(engagement(r))}<small>likes + comments</small></> : <small>No engagement data</small>}</div>
    </article>)}{!list.length && <p className="sv-empty">No posts match these filters. Clear a filter to see more.</p>}</div>
    {list.length > shown && <button type="button" className="sv-more" onClick={() => setShown(shown + 25)}>Show 25 more ({list.length - shown} left)</button>}
  </section>;
}

/* ---------- post drawer ---------- */
function PostDrawer({ id, related, byId, onOpen, onClose }: { id: string; related: string[] | null; byId: Map<string, SocialGtmRow>; onOpen: (id: string) => void; onClose: () => void }) {
  const details = useQuery({ queryKey: ["social-gtm-detail", id], queryFn: () => socialIntelligenceApi.gtmDetail(id), staleTime: 15 * 60_000 });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    const previous = document.body.style.overflow; document.body.style.overflow = "hidden";
    return () => { document.removeEventListener("keydown", onKey); document.body.style.overflow = previous; };
  }, [onClose]);
  const row = byId.get(id);
  if (!row) return null;
  const detail = details.data;
  const title = detail?.T || row.t;
  let body = (detail?.x || row.s || "").trim();
  if (title && body.startsWith(title)) body = body.slice(title.length).trim();
  const rate = row.v && row.l != null ? `${((row.l / row.v) * 100).toFixed(2)}%` : null;
  const when = detail?.ts ? `${new Date(detail.ts).toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "UTC" })} UTC` : shortDate(row.d);
  const rel = (related ?? []).map((r) => byId.get(r)).filter((r): r is SocialGtmRow => Boolean(r));
  return <div className="sv-scrim" onClick={onClose}>
    <aside className="sv-drawer" role="dialog" aria-modal="true" aria-label={title} onClick={(e) => e.stopPropagation()}>
      <button type="button" className="sv-x" aria-label="Close" onClick={onClose} autoFocus>×</button>
      <div className="sv-meta sv-dw-chips"><span className="sv-chip">{row.c}</span><span className="sv-chip">{row.p}</span><span className="sv-chip">{row.m === "trend_discovery" ? "Trend discovery" : "Watchlist"}</span><span className={`sv-chip ${row.at === "Brand" ? "" : "warn"}`}>{row.at}</span>{!(row.pr && row.ang === "Promo") && <span className="sv-chip ac">{row.ang}</span>}{row.pr && <span className="sv-chip daraz">Promo</span>}</div>
      <h2>{title || "(untitled)"}</h2>
      <div className="sv-dw-by"><Dot brand={firstBrand(row)} /><b>{row.a}</b><span>·</span><span>{when}</span>{row.b.length > 0 && <><span>·</span><span>{row.b.join(", ")}</span></>}</div>
      <div className="sv-dw-m"><div><small>Views</small><strong>{row.v ? fmt(row.v) : "—"}</strong></div><div><small>Likes</small><strong>{fmt(row.l)}</strong></div><div><small>Comments</small><strong>{fmt(row.cm)}</strong></div>{rate && <div><small>Like rate</small><strong>{rate}</strong></div>}</div>
      {row.pr && <div className="sv-dw-pr"><b>{titleCase(row.pr.val[0] || row.pr.mech.join(" + "))}</b><span>{row.pr.mech.join(" · ")}{row.pr.model.length ? ` · ${row.pr.model.join(", ")}` : ""}{row.pr.valid ? ` · ${titleCase(row.pr.valid)}` : ""}</span></div>}
      {row.k.length > 0 && <div className="sv-meta sv-dw-chips">{row.k.map((k) => <span key={k} className="sv-chip" style={{ color: CAT_COLOR[CAT_NAME[k[0]]] }}>{k.split("|")[1]}</span>)}</div>}
      {body ? <div className="sv-dw-text">{body}</div> : details.isLoading ? <p className="sv-empty">Loading full text…</p> : null}
      {rel.length > 1 && <><div className="sv-dw-sec">All {rel.length} posts for this offer</div><div className="sv-dw-rel">{rel.map((o) => <button key={o.id} type="button" aria-current={o.id === id} onClick={() => onOpen(o.id)}><time>{shortDate(o.d)}</time><span>{o.a} · {o.p} — {o.t.slice(0, 80)}</span></button>)}</div></>}
      <a className="sv-dw-open" href={row.u} target="_blank" rel="noreferrer">Open original post ↗</a>
    </aside>
  </div>;
}

export function SocialIntelligenceDashboard() {
  const gtm = useQuery({ queryKey: ["social-gtm"], queryFn: socialIntelligenceApi.gtm, staleTime: 5 * 60_000 });
  const [feed, setFeed] = useState<FeedState>(emptyFeed);
  const [open, setOpen] = useState<{ id: string; related: string[] | null } | null>(null);
  const rows = gtm.data?.rows ?? [];
  const byId = useMemo(() => new Map(rows.map((r) => [r.id, r])), [rows]);
  const end = gtm.data?.dateRange.max ?? "";
  const first = gtm.data?.dateRange.min ?? "";
  if (gtm.isError && !gtm.data) return <div className="error-panel"><p>Social Voice data is temporarily unavailable.</p><button onClick={() => gtm.refetch()}>Retry</button></div>;
  if (gtm.isLoading || !end) return <div className="sv"><div className="module-loading">Loading Social Voice…</div></div>;
  const openPost = (id: string, related: string[] | null = null) => setOpen({ id, related });
  return <div className="sv">
    <IndexModule rows={rows} />
    <TopicModule rows={rows} end={end} first={first} activeTopic={feed.topic} onTopic={(k, market, period) => { const on = feed.topic !== k; setFeed({ ...feed, topic: on ? k : null, market, from: addDays(end, -period + 1), to: end }); if (on) document.getElementById("sv-feed")?.scrollIntoView({ behavior: "smooth", block: "start" }); }} />
    <CreativesModule rows={rows} end={end} first={first} onOpen={(id) => openPost(id)} />
    <PromoModule rows={rows} end={end} first={first} onOpen={(id, related) => openPost(id, related)} />
    <div id="sv-feed"><FeedModule rows={rows} end={end} first={first} state={feed} setState={setFeed} onOpen={(id) => openPost(id)} /></div>
    {open && <PostDrawer id={open.id} related={open.related} byId={byId} onOpen={(id) => setOpen({ id, related: open.related })} onClose={() => setOpen(null)} />}
  </div>;
}
