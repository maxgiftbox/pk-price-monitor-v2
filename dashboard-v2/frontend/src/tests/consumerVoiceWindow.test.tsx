import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, test, vi } from 'vitest';

import { consumerVoiceApi } from '../lib/api';
import { ConsumerVoiceDashboard, defaultWindow, windowLabel } from '../routes/ConsumerVoiceDashboard';
import type { ConsumerVoiceDashboard as DashboardData, ConsumerVoiceFilters } from '../types/consumerVoice';

describe('default review window', () => {
  test('covers the last 7 days of data, not of the calendar', () => {
    expect(defaultWindow('2026-12-04')).toEqual({ dateFrom: '2026-11-28', dateTo: '2026-12-04' });
    expect(defaultWindow('2026-12-04', '2026-12-01')).toEqual({ dateFrom: '2026-12-01', dateTo: '2026-12-04' });
    expect(defaultWindow(null)).toEqual({ dateFrom: '', dateTo: '' });
  });

  test('labels the window', () => {
    expect(windowLabel({ dateFrom: '2026-11-28', dateTo: '2026-12-04' }, '2026-12-04')).toBe('Last 7 days · 28 Nov – 4 Dec');
    expect(windowLabel({ dateFrom: '2026-11-01', dateTo: '2026-11-30' }, '2026-12-04')).toBe('1 Nov – 30 Nov');
    expect(windowLabel({ dateFrom: '', dateTo: '' }, '2026-12-04')).toBe('All time');
  });
});

const filters = {
  options: { ventures: ['PK'], brands: ['Samsung'], products: [], dateRange: { min: '2026-01-01', max: '2026-12-04' } },
  meta: { cacheGeneratedAt: '2026-12-05T00:00:00Z', stale: false },
} as unknown as ConsumerVoiceFilters;
const empty = { metrics: {}, dimensions: [], stars: [], tags: [], alerts: [], reviews: [], meta: { filteredCount: 0 } } as unknown as DashboardData;

afterEach(() => { vi.restoreAllMocks(); window.history.replaceState(null, '', '/'); });

test('the first request of every module already asks for the last 7 days', async () => {
  vi.spyOn(consumerVoiceApi, 'filters').mockResolvedValue(filters);
  const dashboard = vi.spyOn(consumerVoiceApi, 'dashboard').mockResolvedValue(empty);
  render(<QueryClientProvider client={new QueryClient()}><ConsumerVoiceDashboard /></QueryClientProvider>);
  await waitFor(() => expect(dashboard).toHaveBeenCalledTimes(3));
  for (const [params] of dashboard.mock.calls) {
    expect(params.get('dateFrom')).toBe('2026-11-28');
    expect(params.get('dateTo')).toBe('2026-12-04');
  }
  expect(await screen.findAllByText(/Last 7 days · 28 Nov – 4 Dec/)).toHaveLength(3);
});

test('a link from the Product module keeps all of that product\'s reviews', async () => {
  window.history.replaceState(null, '', '/consumer-voice?venture=PK&productId=42');
  vi.spyOn(consumerVoiceApi, 'filters').mockResolvedValue(filters);
  const dashboard = vi.spyOn(consumerVoiceApi, 'dashboard').mockResolvedValue(empty);
  render(<QueryClientProvider client={new QueryClient()}><ConsumerVoiceDashboard /></QueryClientProvider>);
  await waitFor(() => expect(dashboard).toHaveBeenCalledTimes(3));
  for (const [params] of dashboard.mock.calls) {
    expect(params.get('productId')).toBe('42');
    expect(params.get('dateFrom')).toBeNull();
  }
});
