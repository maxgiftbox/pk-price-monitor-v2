import { useState, type ReactNode } from 'react';

import type { ComparedProduct, ProductComparisonResponse, ProductVoice } from '../../types/product';

function displayValue(value: string | number | null | undefined, suffix?: string) {
  if (value === null || value === undefined || value === '') return '—';
  return suffix && typeof value === 'number' ? `${value} ${suffix}` : String(value);
}

const CURRENCY: Record<string, string> = { PK: 'PKR', BD: 'BDT' };
const PLATFORM: Record<string, string> = { daraz: 'Daraz', priceoye: 'PriceOye', pickaboo: 'Pickaboo' };

function priceValue(value: string | number | null | undefined, venture: string) {
  if (typeof value !== 'number') return displayValue(value);
  return `${CURRENCY[venture] ?? ''} ${value.toLocaleString('en-US')}`.trim();
}

function SpecCell({ product, field }: { product: ComparedProduct; field: { key: string; suffix?: string } }) {
  const value = product.specs[field.key];
  if (field.key !== 'mrpPrice') return <>{displayValue(value, field.suffix)}</>;
  const source = product.mrpSource ? PLATFORM[product.mrpSource] ?? product.mrpSource : 'Pricing';
  return <span title={product.mrpAsOf ? `MRP on ${source}, Pricing crawl of ${product.mrpAsOf}` : undefined}>
    {priceValue(value, product.venture)}
  </span>;
}

const percent = (value: number | null) => (value === null ? '—' : `${Math.round(value * 100)}%`);

export function consumerVoiceLink(product: ComparedProduct) {
  const params = new URLSearchParams({ venture: product.venture });
  product.voice?.productIds.forEach((id) => params.append('productId', id));
  return `/consumer-voice?${params.toString()}`;
}

const VOICE_ROWS: { label: string; render: (voice: ProductVoice, product: ComparedProduct) => ReactNode }[] = [
  {
    label: 'Rating',
    render: (voice, product) => <>
      <strong className="product-voice-rating">{voice.averageRating === null ? '—' : `★ ${voice.averageRating.toFixed(1)}`}</strong>
      <span className="product-voice-sub"> · {voice.reviewCount} review{voice.reviewCount === 1 ? '' : 's'}</span>
      <a className="product-voice-link" href={consumerVoiceLink(product)}>View in Consumer Voice →</a>
      {voice.scope === 'model' && <div className="product-voice-scope" title="This variant has no reviews of its own, so all variants of the model are counted">All variants of this model</div>}
    </>,
  },
  {
    label: 'Positive / Negative',
    render: (voice) => <>
      <span className="product-voice-positive">{percent(voice.positiveRate)}</span>
      {' / '}
      <span className={(voice.negativeRate ?? 0) >= 0.15 ? 'product-voice-negative' : undefined}>{percent(voice.negativeRate)}</span>
    </>,
  },
  { label: 'Most praised', render: (voice) => voice.topPraise ?? '—' },
  { label: 'Most complained', render: (voice) => voice.topComplaint ?? '—' },
  {
    label: 'Alerts (90 days)',
    render: (voice) => <span className={voice.recentAlertCount ? 'product-voice-negative' : undefined}
      title="1–2 star reviews and reviews mentioning issues such as overheating or warranty">
      {voice.recentAlertCount} of {voice.recentReviewCount} recent
    </span>,
  },
];

function GroupSignal({ voice, groupId }: { voice?: ProductVoice | null; groupId: string }) {
  const signal = voice?.groupSignals[groupId];
  if (!signal || !signal.mentions) return null;
  const negativeShare = signal.negative / signal.mentions;
  return <span
    className={`product-voice-chip${negativeShare >= 0.3 ? ' is-negative' : ''}`}
    title={`Consumer Voice: ${signal.mentions} review mentions, ${signal.positive} positive, ${signal.negative} negative`}
  >
    {signal.mentions} mention{signal.mentions === 1 ? '' : 's'} · {signal.negative} negative
  </span>;
}

function GroupToggle({ label, collapsed, onToggle, extra }: {
  label: string; collapsed: boolean; onToggle: () => void; extra?: ReactNode;
}) {
  return <button type="button" className="product-group-toggle" aria-expanded={!collapsed} onClick={onToggle}>
    <span aria-hidden="true" className="product-group-caret">{collapsed ? '▸' : '▾'}</span>
    {label}{extra}
  </button>;
}

export function ComparisonBoard({ data, loading, differencesOnly = false }: {
  data?: ProductComparisonResponse;
  loading: boolean;
  differencesOnly?: boolean;
}) {
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const toggle = (id: string) => setCollapsed((current) => {
    const next = new Set(current);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });

  if (loading) {
    return <section className="product-empty-state">Loading product specifications…</section>;
  }
  if (!data?.products.length) {
    return <section className="product-empty-state">
      <div className="product-empty-icon">PI</div>
      <h2>Build your comparison</h2>
      <p>Use “Add product” to pick up to six phone variants. Their specifications and Daraz reviews will appear side by side here.</p>
    </section>;
  }

  const hideSame = differencesOnly && data.products.length > 1;
  const visibleGroups = data.groups.flatMap((group) => {
    const fields = group.fields.filter((field) => {
      if (field.key === 'memory') return false;
      const values = data.products.map((product) => displayValue(product.specs[field.key], field.suffix));
      if (values.every((value) => value === '—')) return false;
      return !hideSame || new Set(values).size > 1;
    });
    return fields.length ? [{ ...group, fields }] : [];
  });
  const hasVoice = data.products.some((product) => product.voice);
  const hasGroupSignals = (groupId: string) => data.products.some((product) => product.voice?.groupSignals[groupId]?.mentions);
  const columns = data.products.length + 1;
  const voiceCollapsed = collapsed.has('voice');
  const groupNote = (groupId: string) => (groupId === 'commercial' && data.meta.priceAsOf
    ? <span className="product-voice-asof"> · MRP from the latest Pricing crawl ({data.meta.priceAsOf})</span> : null);

  return <section className="product-board-card">
    <div className="product-table-scroll">
      <table className="product-comparison-table">
        <colgroup>
          <col className="product-spec-col" />
          {data.products.map((product) => <col key={product.skuId} />)}
        </colgroup>
        <thead>
          <tr>
            <th className="product-spec-column">Specification</th>
            {data.products.map((product) => <th key={product.skuId}>
              <div className="product-column-brand">{product.venture} · {product.brand}</div>
              <div className="product-column-title">{product.model}</div>
              <div className="product-column-meta">
                <span className="product-column-memory">{product.memory || 'Variant not specified'}</span>
                {product.darazUrl && <a href={product.darazUrl} target="_blank" rel="noreferrer">Daraz</a>}
                {product.specStatus === 'needs_review' && <span className="product-spec-flag" title="Some specifications failed automatic checks and await review">Needs review</span>}
                {product.specStatus === 'auto' && <span className="product-spec-note" title={product.specSources.join('\n') || 'Auto-filled by the weekly sync'}>Auto-filled</span>}
              </div>
            </th>)}
          </tr>
        </thead>
        <tbody>
          <tr className="product-group-row product-voice-group">
            <th colSpan={columns}>
              <GroupToggle label="Consumer Voice" collapsed={voiceCollapsed} onToggle={() => toggle('voice')}
                extra={data.meta.voiceAsOf ? <span className="product-voice-asof"> · Daraz reviews to {data.meta.voiceAsOf}</span> : null} />
            </th>
          </tr>
          {!voiceCollapsed && (hasVoice
            ? VOICE_ROWS.map((row) => <tr key={`voice-${row.label}`}>
              <th className="product-spec-column">{row.label}</th>
              {data.products.map((product) => <td key={`${product.skuId}-voice-${row.label}`}>
                {product.voice ? row.render(product.voice, product) : row.label === 'Rating' ? <span className="product-voice-sub">No reviews linked</span> : '—'}
              </td>)}
            </tr>)
            : <tr><td className="product-voice-empty" colSpan={columns}>No Daraz reviews are linked to these products yet.</td></tr>)}
          {visibleGroups.map((group) => {
            const isCollapsed = collapsed.has(group.id);
            const heading = hasGroupSignals(group.id)
              ? <tr className="product-group-row" key={`${group.id}-heading`}>
                <th className="product-spec-column">
                  <GroupToggle label={group.label} collapsed={isCollapsed} onToggle={() => toggle(group.id)} extra={groupNote(group.id)} />
                </th>
                {data.products.map((product) => <td key={`${product.skuId}-${group.id}-signal`}>
                  <GroupSignal voice={product.voice} groupId={group.id} />
                </td>)}
              </tr>
              : <tr className="product-group-row" key={`${group.id}-heading`}>
                <th colSpan={columns}>
                  <GroupToggle label={group.label} collapsed={isCollapsed} onToggle={() => toggle(group.id)} extra={groupNote(group.id)} />
                </th>
              </tr>;
            return [
              heading,
              ...(isCollapsed ? [] : group.fields.map((field) => <tr key={`${group.id}-${field.key}`}>
                <th className="product-spec-column">{field.label}</th>
                {data.products.map((product) => <td key={`${product.skuId}-${field.key}`}>
                  <SpecCell product={product} field={field} />
                </td>)}
              </tr>)),
            ];
          })}
          {hideSame && !visibleGroups.length && <tr>
            <td className="product-voice-empty" colSpan={columns}>These products have the same specifications.</td>
          </tr>}
        </tbody>
      </table>
    </div>
  </section>;
}
