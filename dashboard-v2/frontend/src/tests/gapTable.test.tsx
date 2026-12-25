import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, test } from 'vitest';

import { GapTable } from '../features/pricing/gap-analysis/GapTable';
import type { GapRow } from '../types/pricing';

afterEach(cleanup);

const row = (sku: string, productId: string): GapRow => ({
  productId, sku, date: '2026-12-25', country: 'pk', brand: 'Samsung', memory: '12/256',
  mrp: 100, discountPct: 0, darazPrice: 100, darazUrl: null, competitorPlatform: 'priceoye',
  competitorPrice: 100, competitorUrl: null, gapAmount: 0, gapPct: 0, alert: 'Green',
});

test('rows that share a product ID do not stay behind when the results change', () => {
  // The ID drops the "+", so the S26 and the S26+ get the same one.
  const same = 'pk-samsung-samsung-galaxy-s26-12-256';
  const table = (rows: GapRow[]) => <GapTable rows={rows} sort={[]} onSort={() => {}} />;
  const { container, rerender } = render(table([
    row('Galaxy S26', same), row('Galaxy S26+', same), row('Galaxy A07', 'a07'),
  ]));

  rerender(table([row('vivo Y31d', 'y31d')]));
  rerender(table([row('realme C71', 'c71')]));

  expect(container.querySelectorAll('tbody tr')).toHaveLength(1);
  expect(screen.getByText('realme C71')).toBeInTheDocument();
});
