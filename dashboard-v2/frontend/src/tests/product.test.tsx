import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, test } from 'vitest';

afterEach(cleanup);

import { ComparisonBoard } from '../features/products/ComparisonBoard';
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
