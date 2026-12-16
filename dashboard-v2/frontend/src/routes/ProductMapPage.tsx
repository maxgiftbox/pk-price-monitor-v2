import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { CSSProperties, PointerEvent as ReactPointerEvent } from 'react';
import { useQuery } from '@tanstack/react-query';

import { ProductTabs } from '../features/products/ProductTabs';
import { productMapApi } from '../lib/api';
import type { Market, ProductMapRow } from '../types/productMap';

export const TIERS = ['Entry', 'Mid-range', 'High-end', 'Flagship'];
const TIER_COLORS = ['#9cc0ec', '#5e98e0', '#2b6fc4', '#163f7a'];
export const DEFAULT_THRESHOLDS: Record<Market, [number, number, number]> = {
  PK: [60000, 100000, 200000],
  BD: [20000, 30000, 50000],
};
const CURRENCY: Record<Market, string> = { PK: 'Rs', BD: '৳' };
const SOURCE_NAME: Record<string, string> = { priceoye: 'PriceOye', pickaboo: 'Pickaboo' };
// Brand colours, softened to the dashboard palette.
const BRANDS: Record<string, [string, string]> = {
  apple: ['#1d1d1f', 'Apple'], samsung: ['#1f3f9e', 'SAMSUNG'], xiaomi: ['#ef7a2e', 'Xiaomi'],
  vivo: ['#3f63e0', 'vivo'], oppo: ['#2f8f5b', 'OPPO'], realme: ['#d9a400', 'realme'],
  infinix: ['#5b5b60', 'Infinix'], tecno: ['#1c8fd1', 'TECNO'], honor: ['#3a3a8c', 'HONOR'],
  nubia: ['#c0392b', 'nubia'], itel: ['#d9534f', 'itel'],
};
const brandColor = (b: string) => BRANDS[b]?.[0] ?? '#86868b';
const brandLabel = (b: string) => BRANDS[b]?.[1] ?? b;

// Card geometry of the compact (price band) layout.
const CW = 104, GAP = 4, CH = 47, BL = 16, PADX = 10, HEAD_H = 32;

type Level = 'model' | 'sku';
type Thresholds = [number, number, number];
export interface MapCard extends ProductMapRow {
  tier: number;
  lo: number;
  hi: number;
  items: ProductMapRow[];
}

const full = (n: number) => n.toLocaleString('en-US');
const kShort = (n: number) => (n >= 1e6 ? `${+(n / 1e6).toFixed(2)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : String(n));
const kAxis = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(n % 1e6 ? 1 : 0)}M` : n >= 1e3 ? `${+(n / 1e3).toFixed(1)}k` : String(n));

export function tierOf(value: number, th: Thresholds) {
  return value < th[0] ? 0 : value < th[1] ? 1 : value < th[2] ? 2 : 3;
}

function normModel(model: string) {
  return model.toLowerCase().replace(/^xiaomi (?=(redmi|poco))/, '').replace(/\s+/g, ' ').trim().replace(/\s+5g$/, '');
}

export function shortName(model: string, brand: string) {
  let s = model.replace(/^(samsung\s+galaxy|samsung|apple|xiaomi|oppo|vivo|realme|infinix|tecno|honor|nubia|itel)\s+/i, '');
  s = s.replace(/^iphone/i, 'iPhone').replace(/\s+5g$/i, '').replace(/Dream Edition/i, 'Dream Ed.')
    .replace(/^CAMON/i, 'Camon').replace(/Redmi Note\s*/i, 'Redmi N');
  if (brand === 'apple' && s.length > 13) s = s.replace(/^iPhone /, '');
  return s;
}

/** One card per SKU, or per model (memory variants of a model in the same tier merged). */
export function buildCards(rows: ProductMapRow[], market: Market, th: Thresholds, level: Level): MapCard[] {
  const mine = rows.filter(r => r.market === market).map(r => ({ ...r, tier: tierOf(r.mrp, th) }));
  if (level === 'sku') return mine.map(r => ({ ...r, lo: r.mrp, hi: r.mrp, items: [r] }));
  const groups = new Map<string, typeof mine>();
  mine.forEach(r => {
    const key = `${r.brand}|${normModel(r.model)}|${r.tier}`;
    groups.set(key, [...(groups.get(key) ?? []), r]);
  });
  return [...groups.values()].map(list => {
    list.sort((a, b) => a.mrp - b.mrp);
    return { ...list[0], lo: list[0].mrp, hi: list[list.length - 1].mrp, items: list, memory: list.map(x => x.memory).join(' · ') };
  });
}

function tierRange(t: number, th: Thresholds, cur: string) {
  return t === 0 ? `< ${cur} ${full(th[0])}` : t === 3 ? `≥ ${cur} ${full(th[2])}` : `${cur} ${full(th[t - 1])}–${full(th[t])}`;
}

/** Price bands of a tier, highest first, in round steps. */
function bandsFor(t: number, th: Thresholds, values: number[]) {
  let lo = t ? th[t - 1] : 0;
  const hi = t < 3 ? th[t] : values.length ? Math.max(...values) + 1 : th[2] * 1.5;
  if (t === 0 && values.length) lo = Math.min(...values);
  const raw = (hi - lo) / 4, mag = Math.pow(10, Math.floor(Math.log10(Math.max(raw, 1))));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw * 0.8) ?? mag * 10;
  const out: Array<[number, number]> = [];
  for (let a = Math.floor(lo / step) * step; a < hi; a += step) {
    out.push([Math.max(a, t ? th[t - 1] : a), Math.min(a + step, t < 3 ? th[t] : Infinity)]);
  }
  return out.reverse();
}

interface Layout {
  columns: number[];
  height: number;
  tiers: Array<{ bands: Array<{ label: string; top: number }>; cards: Array<{ card: MapCard; left: number; top: number }> }>;
}

function layoutBands(all: MapCard[], shown: MapCard[], th: Thresholds, width: number): Layout {
  const byTier: MapCard[][] = [[], [], [], []];
  shown.forEach(c => byTier[c.tier].push(c));
  const bands = [0, 1, 2, 3].map(t => bandsFor(t, th, all.filter(c => c.tier === t).map(c => c.mrp))
    .map(([a, b]) => ({ a, b, items: byTier[t].filter(c => c.mrp >= a && c.mrp < b).sort((p, q) => q.mrp - p.mrp) }))
    .filter(b => b.items.length));
  const heightOf = (t: number, slots: number) => bands[t].reduce((h, b) => h + BL + Math.ceil(b.items.length / slots) * CH, 0);
  // Give card columns to whichever tier is currently tallest.
  const total = Math.max(4, Math.floor((width - 4 * PADX) / (CW + GAP)));
  const slots = [1, 1, 1, 1];
  for (let i = 4; i < total; i++) {
    let m = 0;
    for (let t = 1; t < 4; t++) if (heightOf(t, slots[t]) > heightOf(m, slots[m])) m = t;
    if (heightOf(m, slots[m]) === heightOf(m, slots[m] + 1)) {
      let g = -1, gain = 0;
      for (let t = 0; t < 4; t++) { const d = heightOf(t, slots[t]) - heightOf(t, slots[t] + 1); if (d > gain) { gain = d; g = t; } }
      if (g < 0) break;
      m = g;
    }
    slots[m]++;
  }
  const fr = slots.map(s => s * (CW + GAP) + PADX);
  const frSum = fr.reduce((a, b) => a + b, 0);
  const tiers = [0, 1, 2, 3].map(t => {
    const colWidth = width * fr[t] / frSum;
    const slotWidth = (colWidth - PADX) / slots[t];
    const out: Layout['tiers'][number] = { bands: [], cards: [] };
    let y = 6;
    bands[t].forEach(b => {
      out.bands.push({ label: b.b === Infinity ? `≥ ${kShort(b.a)}` : `${kShort(b.a)}–${kShort(b.b)}`, top: y + 3 });
      y += BL;
      b.items.forEach((card, i) => {
        const row = Math.floor(i / slots[t]), col = i % slots[t];
        out.cards.push({ card, left: PADX / 2 + col * slotWidth + (slotWidth - CW) / 2, top: y + row * CH });
      });
      y += Math.ceil(b.items.length / slots[t]) * CH;
    });
    return out;
  });
  return { columns: fr, height: Math.max(...[0, 1, 2, 3].map(t => heightOf(t, slots[t])), 100) + 10, tiers };
}

function fitBrandLabels(root: HTMLElement | null) {
  // One line: condense horizontally first (down to 72%), only then shrink the font.
  root?.querySelectorAll<HTMLElement>('.pm-dev b').forEach(b => {
    const s = b.querySelector('span');
    if (!s) return;
    b.style.fontSize = '6.5px'; s.style.transform = ''; s.style.margin = '';
    const r = (b.clientWidth - 2) / s.offsetWidth;
    if (!(r < 1)) return;
    const sx = Math.max(r, 0.72);
    s.style.transform = `scaleX(${sx.toFixed(3)})`;
    if (r < 0.72) b.style.fontSize = `${(6.5 * r / 0.72).toFixed(2)}px`;
    s.style.margin = `0 ${(-(1 - sx) * s.offsetWidth / 2).toFixed(1)}px`;
  });
}

function Card({ card, cur, onEnter, onMove, onLeave, style, highlight }: {
  card: MapCard; cur: string; style: CSSProperties; highlight: boolean;
  onEnter: (e: ReactPointerEvent, c: MapCard) => void; onMove: (e: ReactPointerEvent) => void; onLeave: () => void;
}) {
  const color = brandColor(card.brand);
  const fallback = card.items.some(x => x.source === 'priceoye' || x.source === 'pickaboo');
  const history = card.items.some(x => x.source === 'daraz_history');
  return <div className={`pm-card ${highlight ? 'hl' : ''}`} data-brand={card.brand} style={style}
    onPointerEnter={e => onEnter(e, card)} onPointerMove={onMove} onPointerLeave={onLeave}>
    <div className="pm-dev" style={{ borderColor: color }}><b style={{ background: color }}><span>{brandLabel(card.brand)}</span></b></div>
    <div className="pm-tx">
      <div className="pm-m">{shortName(card.model, card.brand)}</div>
      <div className="pm-mm">{card.memory}</div>
      <div className="pm-p">{card.lo === card.hi ? `${cur} ${full(card.lo)}` : `${kShort(card.lo)}–${kShort(card.hi)}`}
        {fallback && <sup className="pm-fb">*</sup>}{history && <sup className="pm-fh">†</sup>}</div>
    </div>
  </div>;
}

function Matrix({ rows, th }: { rows: Array<ProductMapRow & { tier: number }>; th: Thresholds }) {
  const byBrand: Record<string, number[]> = {};
  const total = [0, 0, 0, 0];
  rows.forEach(r => { (byBrand[r.brand] ??= [0, 0, 0, 0])[r.tier]++; total[r.tier]++; });
  const score = (v: number[]) => v.reduce((p, c, i) => p + c * i, 0) / v.reduce((p, c) => p + c, 0);
  const brands = Object.keys(byBrand).sort((a, b) => score(byBrand[b]) - score(byBrand[a]));
  const line = (name: string, v: number[], color?: string, isTotal = false) => {
    const sum = v.reduce((a, b) => a + b, 0);
    return <tr key={name} className={isTotal ? 'tot' : ''}>
      <td className="b">{color && <i style={{ background: color }} />}{name}</td>
      {v.map((c, i) => {
        if (!c) return <td key={i} className="zero">—</td>;
        const share = c / sum;
        return <td key={i} style={{ background: `rgba(43,111,196,${0.08 + share * 0.62})`, color: share > 0.5 ? '#fff' : '#1d1d1f' }}>
          <span className="cnt">{c}</span><span className="pct">{Math.round(share * 100)}%</span></td>;
      })}
      <td>{sum}</td>
      <td><div className="pm-mini">{v.map((c, i) => c ? <div key={i} style={{ flex: c, background: TIER_COLORS[i] }} /> : null)}</div></td>
    </tr>;
  };
  return <table className="pm-matrix">
    <thead><tr><th>Brand</th>{TIERS.map((n, i) => <th key={n}>{n}<br /><span>{i === 0 ? `< ${kAxis(th[0])}` : i === 3 ? `≥ ${kAxis(th[2])}` : `${kAxis(th[i - 1])}–${kAxis(th[i])}`}</span></th>)}<th>Total</th><th>Mix</th></tr></thead>
    <tbody>{brands.map(b => line(brandLabel(b), byBrand[b], brandColor(b)))}{line('Daraz total', total, undefined, true)}</tbody>
  </table>;
}

interface Tip { card: MapCard; x: number; y: number }

export function ProductMapPage() {
  const query = useQuery({ queryKey: ['product-map'], queryFn: productMapApi.get });
  const [market, setMarket] = useState<Market>('PK');
  const [level, setLevel] = useState<Level>('model');
  const [thresholds, setThresholds] = useState(DEFAULT_THRESHOLDS);
  const [off, setOff] = useState<Set<string>>(new Set());
  const [hoverBrand, setHoverBrand] = useState<string | null>(null);
  const [tip, setTip] = useState<Tip | null>(null);
  const [width, setWidth] = useState(0);
  const quadRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const el = quadRef.current;
    if (!el) return;
    const measure = () => setWidth(el.clientWidth);
    measure();
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', measure);
      return () => window.removeEventListener('resize', measure);
    }
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [query.data]);

  const th = thresholds[market];
  const cur = CURRENCY[market];
  const cards = useMemo(() => buildCards(query.data?.rows ?? [], market, th, level), [query.data, market, th, level]);
  const shown = useMemo(() => cards.filter(c => !off.has(c.brand)), [cards, off]);
  const layout = useMemo(() => layoutBands(cards, shown, th, width || 1500), [cards, shown, th, width]);
  const counts = useMemo(() => {
    const out: Record<string, number> = {};
    cards.forEach(c => { out[c.brand] = (out[c.brand] ?? 0) + 1; });
    return Object.entries(out).sort((a, b) => b[1] - a[1]);
  }, [cards]);

  useLayoutEffect(() => fitBrandLabels(quadRef.current), [layout]);
  // A card that disappears under the pointer never fires pointerleave.
  useLayoutEffect(() => { setHoverBrand(null); setTip(null); }, [market, level, off, thresholds]);

  if (query.isLoading) return <div className="loading-panel">Loading product map…</div>;
  if (query.isError || !query.data) return <div className="error-panel"><p>Product map data is temporarily unavailable.</p><button onClick={() => query.refetch()}>Retry</button></div>;

  const data = query.data;
  const missing = data.missing.filter(m => m.market === market).length;
  const toggleBrand = (b: string) => {
    const all = counts.map(([x]) => x);
    const next = new Set(off);
    if (!off.size) all.forEach(x => { if (x !== b) next.add(x); });
    else if (off.has(b)) next.delete(b);
    else next.add(b);
    setOff(next.size === all.length ? new Set() : next);
  };
  const setThreshold = (i: number, value: number) => {
    if (!(value > 0)) return;
    const next = [...th] as Thresholds;
    next[i] = value;
    next.sort((a, b) => a - b);
    setThresholds({ ...thresholds, [market]: next });
  };
  const enter = (e: ReactPointerEvent, card: MapCard) => { setHoverBrand(card.brand); setTip({ card, x: e.clientX, y: e.clientY }); };
  const move = (e: ReactPointerEvent) => setTip(t => t && { ...t, x: e.clientX, y: e.clientY });
  const leave = () => { setHoverBrand(null); setTip(null); };
  const unit = level === 'sku' ? 'SKUs' : 'models';

  return <div className="pm-page">
    <header className="pm-head">
      <div className="pm-title">
        <ProductTabs />
        <div>
        <div className="pm-eyebrow"><b>DARAZ</b> · Smartphones · MRP as of {data.date ?? '—'}{data.meta.stale ? ' · cached' : ''}</div>
        <h1>Product Map · Smartphone Price Tiers</h1>
        </div>
      </div>
      <div className="pm-filters">
        <div className="pm-seg">{(['PK', 'BD'] as Market[]).map(m => <button key={m} aria-pressed={market === m} onClick={() => { setMarket(m); setOff(new Set()); }}>{m === 'PK' ? 'Pakistan · PKR' : 'Bangladesh · BDT'}</button>)}</div>
        <div className="pm-seg">
          <button aria-pressed={level === 'model'} onClick={() => setLevel('model')}>By model (memory merged)</button>
          <button aria-pressed={level === 'sku'} onClick={() => setLevel('sku')}>By SKU (model × memory)</button>
        </div>
        <label className="pm-thr">Tier thresholds {th.map((v, i) => <input key={`${market}-${i}-${v}`} aria-label={`Threshold ${i + 1}`} defaultValue={v} inputMode="numeric"
          onBlur={e => setThreshold(i, Number(e.target.value))} onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); }} />)}</label>
      </div>
    </header>

    <section className="pm-panel">
      <div className="pm-qtop">
        <h2>Price Tier Map</h2>
        <div className="pm-chips">
          <button className={`pm-chip ${off.size ? 'off' : ''}`} onClick={() => setOff(new Set())}>All brands</button>
          {counts.map(([b, n]) => <button key={b} className={`pm-chip ${off.has(b) ? 'off' : ''}`} onClick={() => toggleBrand(b)}>
            <i style={{ background: brandColor(b) }} />{brandLabel(b)}<span>{n}</span></button>)}
        </div>
      </div>
      <div ref={quadRef} className={`pm-quad ${hoverBrand ? 'dim' : ''}`}
        style={{ gridTemplateColumns: layout.columns.map(f => `${f}fr`).join(' ') }}>
        {layout.tiers.map((tier, t) => {
          const n = cards.filter(c => c.tier === t).length;
          return <div className="pm-col" key={t}>
            <div className="pm-colhead" style={{ height: HEAD_H }}>
              <div className="tn"><span style={{ background: TIER_COLORS[t] }} />{TIERS[t]}</div>
              <div className="tr">{tierRange(t, th, cur)}</div>
              <div className="tc">{n} {unit} · {cards.length ? Math.round(n / cards.length * 100) : 0}%</div>
            </div>
            <div className="pm-plot" style={{ height: layout.height }}>
              {!tier.cards.length && <div className="pm-empty">No models in this tier</div>}
              {tier.bands.map((b, i) => <div key={b.label} className={`pm-band ${i ? '' : 'first'}`} style={{ top: b.top }}><span>{b.label}</span></div>)}
              {tier.cards.map(({ card, left, top }) => <Card key={`${card.brand}|${card.model}|${card.memory}`} card={card} cur={cur}
                style={{ left, top, width: CW, height: CH - 4 }} highlight={card.brand === hoverBrand} onEnter={enter} onMove={move} onLeave={leave} />)}
            </div>
          </div>;
        })}
      </div>
      <p className="pm-note"><b>*</b> MRP from {market === 'PK' ? 'PriceOye' : 'Pickaboo'} — Daraz Original Price not captured on this date. &nbsp;<b className="h">†</b> Last Daraz Original Price within {data.lookbackDays} days (date on hover).
        {missing > 0 && <> &nbsp;{missing} SKU{missing > 1 ? 's' : ''} without any MRP are not shown.</>}</p>
    </section>

    <section className="pm-panel">
      <h2>Brand × Tier Matrix</h2>
      <p className="pm-hint">Cell = SKU count (share within brand); darker = larger share for that brand. Last row = Daraz total. “—” = brand has no SKU in this tier.</p>
      <Matrix rows={shown.flatMap(c => c.items.map(x => ({ ...x, tier: c.tier })))} th={th} />
    </section>

    {tip && <div className="pm-tip" style={{ left: Math.min(tip.x + 14, window.innerWidth - 240), top: tip.y + 14 }}>
      <div className="t1">{tip.card.model}</div>
      {tip.card.items.map(x => <div className="row" key={x.memory}><span>{x.memory}</span><b>MRP {cur} {full(x.mrp)}
        {x.source === 'priceoye' || x.source === 'pickaboo' ? ` * ${SOURCE_NAME[x.source]}` : x.source === 'daraz_history' ? ` † Daraz ${x.asOf}` : ''}</b></div>)}
      <div className="row"><span>Tier</span><b>{TIERS[tip.card.tier]}</b></div>
    </div>}
  </div>;
}
