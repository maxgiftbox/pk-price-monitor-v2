import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';

import { ApiError, consumerVoiceApi } from '../lib/api';
import { ConsumerVoiceDashboard } from '../routes/ConsumerVoiceDashboard';
import type { ConsumerVoiceDashboard as DashboardData, ConsumerVoiceFilters } from '../types/consumerVoice';

const filters = {
  options: { ventures: ['PK'], brands: ['Samsung'], products: [], dateRange: { min: '2026-01-01', max: '2026-12-30' } },
  meta: { cacheGeneratedAt: '2026-12-30T00:00:00Z', stale: false },
} as unknown as ConsumerVoiceFilters;
const data = { metrics: {}, dimensions: [], stars: [], tags: [], alerts: [], reviews: [], meta: { filteredCount: 98 } } as unknown as DashboardData;

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

test('only the Review explorer offers a download, for its own filters and after a password', async () => {
  vi.spyOn(consumerVoiceApi, 'filters').mockResolvedValue(filters);
  vi.spyOn(consumerVoiceApi, 'dashboard').mockResolvedValue(data);
  const download = vi.spyOn(consumerVoiceApi, 'download').mockRejectedValueOnce(new ApiError('Incorrect password.', 401)).mockResolvedValueOnce(new Blob(['x']));
  URL.createObjectURL = vi.fn(() => 'blob:x');
  URL.revokeObjectURL = vi.fn();
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
  render(<QueryClientProvider client={new QueryClient()}><ConsumerVoiceDashboard /></QueryClientProvider>);

  fireEvent.click(await screen.findByText('Download'));
  await screen.findByText('98 matching reviews · Excel');
  const type = (value: string) => {
    fireEvent.change(screen.getByLabelText('Download password'), { target: { value } });
    fireEvent.click(screen.getByText('Download Excel'));
  };
  type('nope');
  expect((await screen.findByRole('alert')).textContent).toBe('Incorrect password.');
  expect(click).not.toHaveBeenCalled();

  type('right');
  await waitFor(() => expect(click).toHaveBeenCalledTimes(1));
  expect(download).toHaveBeenLastCalledWith({ password: 'right', venture: [], brand: [], productId: [], sentiment: 'all', dateFrom: '2026-12-24', dateTo: '2026-12-30' });
  await waitFor(() => expect(screen.queryByLabelText('Download password')).toBeNull());
});
