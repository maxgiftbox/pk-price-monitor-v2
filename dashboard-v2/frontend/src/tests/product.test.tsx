import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';

afterEach(cleanup);

import { ComparisonBoard } from '../features/products/ComparisonBoard';
import { ProductIntelligencePage } from '../routes/ProductIntelligencePage';
import type { ProductComparisonResponse } from '../types/product';

const comparison: ProductComparisonResponse = {
  products: [
    {
      skuId: 'pk-samsung-galaxy-a56-8-256',
      venture: 'PK',
      brand: 'Samsung',
      model: 'Galaxy A56',
      memory: '8/256',
      productUrl: null,
      darazUrl: 'https://www.daraz.pk/i1.html',
      specStatus: 'needs_review',
      specSources: [],
      specs: { memory: '8/256', displayType: 'AMOLED', sellingPrice: null },
    },
    {
      skuId: 'pk-xiaomi-redmi-15-8-128',
      venture: 'PK',
      brand: 'Xiaomi',
      model: 'Redmi 15',
      memory: '8/128',
      productUrl: null,
      darazUrl: null,
      specStatus: 'auto',
      specSources: ['https://www.mi.com/pk/'],
      specs: { memory: '8/128', displayType: 'LCD', sellingPrice: null },
    },
  ],
  groups: [
    { id: 'commercial', label: 'Commercial', fields: [{ key: 'sellingPrice', label: 'Selling Price' }] },
    { id: 'display', label: 'Display', fields: [{ key: 'displayType', label: 'Display Type' }] },
  ],
  warnings: [],
  meta: { dataAsOf: '2026-09-27', cacheGeneratedAt: '2026-09-27T00:00:00Z', stale: false },
};

test('renders populated grouped fields and hides empty groups', () => {
  render(<ComparisonBoard data={comparison} loading={false} />);
  expect(screen.getByText('Galaxy A56')).toBeInTheDocument();
  expect(screen.getByText('Redmi 15')).toBeInTheDocument();
  expect(screen.queryByText('Commercial')).not.toBeInTheDocument();
  expect(screen.queryByText('Selling Price')).not.toBeInTheDocument();
  expect(screen.getByText('Display')).toBeInTheDocument();
  expect(screen.getByText('AMOLED')).toBeInTheDocument();
  expect(screen.queryByText('—')).not.toBeInTheDocument();
});

test('shows Daraz link and spec status badges', () => {
  render(<ComparisonBoard data={comparison} loading={false} />);
  expect(screen.getByRole('link', { name: 'Daraz' })).toHaveAttribute('href', 'https://www.daraz.pk/i1.html');
  expect(screen.getByText('Needs review')).toBeInTheDocument();
  expect(screen.getByText('Auto-filled')).toBeInTheDocument();
});

test('shows Consumer Voice metrics, group signals and a link to the reviews', () => {
  const withVoice: ProductComparisonResponse = {
    ...comparison,
    meta: { ...comparison.meta, voiceAsOf: '2026-11-29' },
    products: [
      {
        ...comparison.products[0],
        voice: {
          scope: 'model', modelReviewCount: 40, productIds: ['111', '112'],
          reviewCount: 40, ratedCount: 38, averageRating: 4.26, positiveRate: 0.82, negativeRate: 0.16,
          latestReview: '2026-11-20', recentReviewCount: 12, recentAlertCount: 3,
          topPraise: 'Camera quality', topComplaint: 'Battery life',
          topics: [], groupSignals: { display: { mentions: 10, positive: 4, negative: 5 } },
        },
      },
      { ...comparison.products[1], voice: null },
    ],
  };
  render(<ComparisonBoard data={withVoice} loading={false} />);
  expect(screen.queryByText(/Daraz reviews to/)).not.toBeInTheDocument();
  expect(screen.getByText('★ 4.3')).toBeInTheDocument();
  expect(screen.getByText('All variants of this model')).toBeInTheDocument();
  expect(screen.getByText('82%')).toBeInTheDocument();
  expect(screen.getByText('Battery life')).toBeInTheDocument();
  expect(screen.queryByText('Alerts (90 days)')).not.toBeInTheDocument();
  expect(screen.getByText('No reviews linked')).toBeInTheDocument();
  expect(screen.getByText('10 mentions · 5 negative')).toHaveClass('is-negative');
  expect(screen.getByRole('link', { name: /View in Consumer Voice/ }))
    .toHaveAttribute('href', '/consumer-voice?venture=PK&productId=111&productId=112');
});

test('shows the Daraz MRP from Pricing in local currency', () => {
  const priced: ProductComparisonResponse = {
    ...comparison,
    groups: [{ id: 'commercial', label: 'Commercial', fields: [{ key: 'mrpPrice', label: 'MRP' }] }, ...comparison.groups.slice(1)],
    products: comparison.products.map((product, index) => ({
      ...product,
      mrpAsOf: index === 0 ? '2026-12-03' : null,
      mrpSource: index === 0 ? 'priceoye' : null,
      specs: { ...product.specs, mrpPrice: index === 0 ? 129999 : null },
    })),
    meta: { ...comparison.meta, priceAsOf: '2026-12-03' },
  };
  render(<ComparisonBoard data={priced} loading={false} />);
  expect(screen.getByText('PKR 129,999')).toHaveAttribute('title', 'MRP on PriceOye, Pricing crawl of 2026-12-03');
  expect(screen.queryByText(/latest Pricing crawl/)).not.toBeInTheDocument();
  expect(screen.getByText('—')).toBeInTheDocument();
});

test('says when no reviews are linked', () => {
  render(<ComparisonBoard data={comparison} loading={false} />);
  expect(screen.getByText('No Daraz reviews are linked to these products yet.')).toBeInTheDocument();
});

test('collapses a group and hides identical rows with "differences only"', () => {
  const same: ProductComparisonResponse = {
    ...comparison,
    groups: [
      ...comparison.groups,
      { id: 'battery', label: 'Battery & Charging', fields: [{ key: 'battery', label: 'Battery' }] },
    ],
    products: comparison.products.map((product) => ({ ...product, specs: { ...product.specs, battery: '5000 mAh' } })),
  };
  const { rerender } = render(<ComparisonBoard data={same} loading={false} />);
  expect(screen.getByText('Battery')).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: /Display/ }));
  expect(screen.getByRole('button', { name: /Display/ })).toHaveAttribute('aria-expanded', 'false');
  expect(screen.queryByText('AMOLED')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /Display/ }));
  expect(screen.getByText('AMOLED')).toBeInTheDocument();

  rerender(<ComparisonBoard data={same} loading={false} differencesOnly />);
  expect(screen.queryByText('Battery')).not.toBeInTheDocument();
  expect(screen.getByText('AMOLED')).toBeInTheDocument();
});

test('picks products from the "Add product" popover', async () => {
  const fetchMock = vi.fn((url: string) => Promise.resolve(new Response(JSON.stringify(
    url.includes('/compare') ? comparison : {
      options: {
        ventures: ['PK'], brands: ['Samsung'], models: ['Galaxy A56'], memories: ['8/256'],
        skus: [{ skuId: 'pk-samsung-galaxy-a56-8-256', venture: 'PK', brand: 'Samsung', model: 'Galaxy A56', memory: '8/256', label: 'Galaxy A56 8/256' }],
      },
      meta: comparison.meta,
    },
  ), { headers: { 'Content-Type': 'application/json' } })));
  vi.stubGlobal('fetch', fetchMock);
  render(<MemoryRouter><QueryClientProvider client={new QueryClient()}><ProductIntelligencePage /></QueryClientProvider></MemoryRouter>);

  const dialog = await screen.findByRole('dialog', { name: /Add a product/ });
  fireEvent.change(await within(dialog).findByLabelText('Brand'), { target: { value: 'Samsung' } });
  fireEvent.change(within(dialog).getByLabelText('Model'), { target: { value: 'Galaxy A56' } });
  await within(dialog).findByRole('option', { name: 'Galaxy A56 8/256' });
  fireEvent.change(within(dialog).getByLabelText('SKU'), { target: { value: 'pk-samsung-galaxy-a56-8-256' } });
  fireEvent.click(within(dialog).getByRole('button', { name: 'Add to comparison' }));
  expect(await screen.findByRole('button', { name: /PK · Galaxy A56 8\/256/ })).toBeInTheDocument();

  fireEvent.keyDown(document, { key: 'Escape' });
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  vi.unstubAllGlobals();
});
