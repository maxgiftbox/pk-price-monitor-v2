import type { ReactNode } from 'react';

import type { ComparedProduct, ProductComparisonResponse, ProductVoice } from '../../types/product';

function displayValue(value: string | number | null | undefined, suffix?: string) {
  if (value === null || value === undefined || value === '') return '—';
  return suffix && typeof value === 'number' ? `${value} ${suffix}` : String(value);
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
    render: (voice) => <>
      <strong className="product-voice-rating">{voice.averageRating === null ? '—' : `★ ${voice.averageRating.toFixed(1)}`}</strong>
      <span className="product-voice-sub"> · {voice.reviewCount} review{voice.reviewCount === 1 ? '' : 's'}</span>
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
  {
    label: 'Reviews',
    render: (_voice, product) => <a className="product-voice-link" href={consumerVoiceLink(product)}>View in Consumer Voice →</a>,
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

export function ComparisonBoard({ data, loading }: {
  data?: ProductComparisonResponse;
  loading: boolean;
}) {
  if (loading) {
    return <section className="product-empty-state">Loading product specifications…</section>;
  }
  if (!data?.products.length) {
    return <section className="product-empty-state">
      <div className="product-empty-icon">PI</div>
      <h2>Build your comparison</h2>
      <p>Select up to six product variants. Their specifications will appear side by side here.</p>
    </section>;
  }

  const visibleGroups = data.groups.flatMap((group) => {
    const fields = group.fields.filter((field) => {
      if (field.key === 'memory') return false;
      return data.products.some((product) => {
        const value = product.specs[field.key];
        return value !== null && value !== undefined && value !== '';
      });
    });
    return fields.length ? [{ ...group, fields }] : [];
  });
  const hasVoice = data.products.some((product) => product.voice);
  const hasGroupSignals = (groupId: string) => data.products.some((product) => product.voice?.groupSignals[groupId]?.mentions);

  return <section className="product-board-card">
    <div className="product-card-heading product-board-heading">
      <div>
        <p className="product-eyebrow">FEATURE COMPARISON</p>
        <h2>Comparison board</h2>
      </div>
      <span className="product-selection-count">
        {data.products.length} product{data.products.length === 1 ? '' : 's'}
      </span>
    </div>
    <div className="product-table-scroll">
      <table className="product-comparison-table">
        <thead>
          <tr>
            <th className="product-spec-column">Specification</th>
            {data.products.map((product) => <th key={product.skuId}>
              <div className="product-column-brand">{product.venture} · {product.brand}</div>
              <div className="product-column-title">{product.model}</div>
              <div className="product-column-memory">{product.memory || 'Variant not specified'}</div>
              <div className="product-column-meta">
                {product.darazUrl && <a href={product.darazUrl} target="_blank" rel="noreferrer">Daraz</a>}
                {product.specStatus === 'needs_review' && <span className="product-spec-flag" title="Some specifications failed automatic checks and await review">Needs review</span>}
                {product.specStatus === 'auto' && <span className="product-spec-note" title={product.specSources.join('\n') || 'Auto-filled by the weekly sync'}>Auto-filled</span>}
              </div>
            </th>)}
          </tr>
        </thead>
        <tbody>
          <tr className="product-group-row product-voice-group" key="voice-heading">
            <th colSpan={data.products.length + 1}>
              Consumer Voice{data.meta.voiceAsOf ? <span className="product-voice-asof"> · Daraz reviews to {data.meta.voiceAsOf}</span> : null}
            </th>
          </tr>
          {hasVoice
            ? VOICE_ROWS.map((row) => <tr key={`voice-${row.label}`}>
              <th className="product-spec-column">{row.label}</th>
              {data.products.map((product) => <td key={`${product.skuId}-voice-${row.label}`}>
                {product.voice ? row.render(product.voice, product) : row.label === 'Rating' ? <span className="product-voice-sub">No reviews linked</span> : '—'}
              </td>)}
            </tr>)
            : <tr><td className="product-voice-empty" colSpan={data.products.length + 1}>No Daraz reviews are linked to these products yet.</td></tr>}
          {visibleGroups.map((group) => [
            hasGroupSignals(group.id)
              ? <tr className="product-group-row" key={`${group.id}-heading`}>
                <th>{group.label}</th>
                {data.products.map((product) => <td key={`${product.skuId}-${group.id}-signal`}>
                  <GroupSignal voice={product.voice} groupId={group.id} />
                </td>)}
              </tr>
              : <tr className="product-group-row" key={`${group.id}-heading`}>
                <th colSpan={data.products.length + 1}>{group.label}</th>
              </tr>,
            ...group.fields.map((field) => <tr key={`${group.id}-${field.key}`}>
              <th className="product-spec-column">{field.label}</th>
              {data.products.map((product) => <td key={`${product.skuId}-${field.key}`}>
                {displayValue(product.specs[field.key], field.suffix)}
              </td>)}
            </tr>),
          ])}
        </tbody>
      </table>
    </div>
  </section>;
}
