import { useState } from 'react';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';

import { Filters } from '../features/pricing/gap-analysis/Filters';
import type { FilterResponse } from '../types/pricing';

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const data: FilterResponse = {
  options: {
    countries: ['pk', 'bd'],
    brands: ['infinix', 'samsung', 'vivo'],
    skus: ['Infinix Hot 70', 'Galaxy S26+', 'vivo V70'],
    memories: ['6/128', '8/256'],
    competitors: ['priceoye', 'pickaboo'],
    dateRange: { min: '2026-11-01', max: '2026-11-12' },
  },
  meta: {
    dataAsOf: '2026-11-12',
    cacheGeneratedAt: '2026-11-12T10:00:00Z',
    stale: false,
  },
};

function FilterHarness({ initial = '' }: { initial?: string }) {
  const [params, setParams] = useState(() => new URLSearchParams(initial));
  return (
    <>
      <Filters data={data} params={params} set={setParams} />
      <output data-testid="params">{params.toString()}</output>
    </>
  );
}

test('supports multiple values for a filter', () => {
  render(<FilterHarness />);

  fireEvent.click(screen.getByRole('checkbox', { name: 'infinix' }));
  fireEvent.click(screen.getByRole('checkbox', { name: 'vivo' }));

  const params = new URLSearchParams(screen.getByTestId('params').textContent ?? '');
  expect(params.getAll('brand')).toEqual(['infinix', 'vivo']);
  expect(screen.getByLabelText('Brand: 2 selected')).toBeInTheDocument();
});

test('closes the dropdown after selecting a value', () => {
  render(<FilterHarness />);

  const brandSummary = screen.getByLabelText('Brand: All');
  fireEvent.click(brandSummary);
  expect(brandSummary).toHaveAttribute('aria-expanded', 'true');

  fireEvent.click(screen.getByRole('checkbox', { name: 'infinix' }));
  expect(brandSummary).toHaveAttribute('aria-expanded', 'false');
});

test('only keeps one dropdown open and closes it with Escape', () => {
  render(<FilterHarness />);

  const countrySummary = screen.getByLabelText('Country: All');
  const brandSummary = screen.getByLabelText('Brand: All');

  fireEvent.click(countrySummary);
  fireEvent.click(brandSummary);
  expect(countrySummary).toHaveAttribute('aria-expanded', 'false');
  expect(brandSummary).toHaveAttribute('aria-expanded', 'true');

  fireEvent.keyDown(document, { key: 'Escape' });
  expect(brandSummary).toHaveAttribute('aria-expanded', 'false');
});

test('changing a parent filter clears dependent selections and the page', () => {
  render(<FilterHarness initial="country=pk&brand=samsung&search=s26%2B&memory=8%2F256&page=3" />);

  fireEvent.click(screen.getByRole('checkbox', { name: 'bd' }));

  const params = new URLSearchParams(screen.getByTestId('params').textContent ?? '');
  expect(params.getAll('country')).toEqual(['pk', 'bd']);
  expect(params.has('brand')).toBe(false);
  expect(params.get('search')).toBe('s26+');
  expect(params.has('memory')).toBe(false);
  expect(params.has('page')).toBe(false);
});

test('typing a product name filters after a pause and returns to page one', () => {
  vi.useFakeTimers();
  render(<FilterHarness initial="country=pk&page=3" />);
  const box = screen.getByLabelText('Product Name');

  fireEvent.change(box, { target: { value: 'no' } });
  act(() => { vi.advanceTimersByTime(100); });
  fireEvent.change(box, { target: { value: 'note 14 ' } });
  act(() => { vi.advanceTimersByTime(200); });
  expect(screen.getByTestId('params')).toHaveTextContent('country=pk&page=3');

  act(() => { vi.advanceTimersByTime(100); });
  expect(screen.getByTestId('params')).toHaveTextContent('country=pk&search=note+14');
  expect(box).toHaveValue('note 14 ');

  fireEvent.change(box, { target: { value: '' } });
  act(() => { vi.advanceTimersByTime(300); });
  expect(screen.getByTestId('params').textContent).toBe('country=pk');
});

test('a dropdown choice made while typing keeps both filters', () => {
  vi.useFakeTimers();
  render(<FilterHarness />);

  fireEvent.change(screen.getByLabelText('Product Name'), { target: { value: 'hot' } });
  fireEvent.click(screen.getByRole('checkbox', { name: 'infinix' }));
  act(() => { vi.advanceTimersByTime(300); });

  expect(screen.getByTestId('params').textContent).toBe('brand=infinix&search=hot');
});
