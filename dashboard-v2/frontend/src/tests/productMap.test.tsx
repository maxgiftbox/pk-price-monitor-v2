import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, test, vi } from 'vitest';

import { productMapApi } from '../lib/api';
import { buildCards, DEFAULT_THRESHOLDS, ProductMapPage, shortName, tierOf } from '../routes/ProductMapPage';
import type { ProductMapResponse, ProductMapRow } from '../types/productMap';

const row = (o: Partial<ProductMapRow>): ProductMapRow => ({
  market: 'PK', brand: 'itel', model: 'itel A100C', memory: '4/64', mrp: 32999, price: 32998,
  source: 'daraz', asOf: '2026-12-16', ...o,
});
const rows = [
  row({}),
  row({ memory: '2/64', mrp: 26999 }),
  row({ brand: 'vivo', model: 'vivo Y05', memory: '4/128', mrp: 52999, source: 'priceoye' }),
  row({ brand: 'samsung', model: 'Samsung Galaxy S26 Ultra', memory: '12/256', mrp: 449999 }),
  row({ market: 'BD', brand: 'honor', model: 'HONOR X7d', memory: '8/256', mrp: 27999, source: 'pickaboo' }),
];
const data: ProductMapResponse = {
  date: '2026-12-16', rows, missing: [{ market: 'PK', brand: 'samsung', model: 'Samsung Galaxy A56', memory: '8/256' }],
  lookbackDays: 7, meta: { stale: false, cacheGeneratedAt: '2026-12-16T03:00:00Z' },
};

test('tiers follow the market thresholds', () => {
  expect(tierOf(59999, DEFAULT_THRESHOLDS.PK)).toBe(0);
  expect(tierOf(60000, DEFAULT_THRESHOLDS.PK)).toBe(1);
  expect(tierOf(200000, DEFAULT_THRESHOLDS.PK)).toBe(3);
  expect(tierOf(27999, DEFAULT_THRESHOLDS.BD)).toBe(1);
});

test('model view merges memory variants of a model in the same tier', () => {
  const cards = buildCards(rows, 'PK', DEFAULT_THRESHOLDS.PK, 'model');
  const itel = cards.find(c => c.brand === 'itel')!;
  expect(cards).toHaveLength(3);
  expect([itel.lo, itel.hi, itel.memory]).toEqual([26999, 32999, '2/64 · 4/64']);
  expect(buildCards(rows, 'PK', DEFAULT_THRESHOLDS.PK, 'sku')).toHaveLength(4);
  expect(shortName('Samsung Galaxy S26 Ultra', 'samsung')).toBe('S26 Ultra');
});

test('renders the map with MRP only and switches market', async () => {
  vi.spyOn(productMapApi, 'get').mockResolvedValue(data);
  render(<MemoryRouter><QueryClientProvider client={new QueryClient()}><ProductMapPage /></QueryClientProvider></MemoryRouter>);
  await waitFor(() => expect(screen.getByText('Price Tier Map')).toBeInTheDocument());
  expect(screen.getByText(/MRP as of 2026-12-16/)).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Comparison' })).toHaveAttribute('href', '/products');
  expect(screen.getByRole('link', { name: 'Price Map' })).toHaveAttribute('href', '/products/map');
  expect(screen.getByText('A100C')).toBeInTheDocument();
  expect(screen.getByText('27k–33k')).toBeInTheDocument();
  expect(screen.getByText(/1 SKU without any MRP/)).toBeInTheDocument();
  fireEvent.pointerEnter(screen.getByText('Y05').closest('.pm-card')!);
  expect(screen.getByText(/MRP Rs 52,999 \* PriceOye/)).toBeInTheDocument();
  expect(screen.queryByText(/52,998/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Bangladesh · BDT' }));
  expect(screen.getByText('X7d')).toBeInTheDocument();
  expect(screen.queryByText('A100C')).not.toBeInTheDocument();
});
