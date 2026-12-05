import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

import { ApiError, RETRY_DELAYS_MS, retryDelayMs, shouldRetryQuery } from '../lib/api';
import { ConnectionStatus } from '../app/Shell';

describe('retry policy while the API wakes up', () => {
  it('retries 503s and timeouts with growing pauses, then gives up', () => {
    const unavailable = new ApiError('Data is temporarily unavailable.', 503);
    expect(RETRY_DELAYS_MS.map((_, n) => shouldRetryQuery(n, unavailable))).toEqual([true, true, true, true]);
    expect(shouldRetryQuery(RETRY_DELAYS_MS.length, unavailable)).toBe(false);
    expect(shouldRetryQuery(0, new ApiError('timed out'))).toBe(true);
    expect([0, 1, 2, 3, 9].map(retryDelayMs)).toEqual([2_000, 5_000, 10_000, 15_000, 15_000]);
  });

  it('does not retry errors a retry cannot fix', () => {
    expect(shouldRetryQuery(0, new ApiError('Unauthorized', 401))).toBe(false);
    expect(shouldRetryQuery(0, new ApiError('Bad request', 422))).toBe(false);
  });
});

describe('ConnectionStatus', () => {
  const renderWith = (client: QueryClient) =>
    render(<QueryClientProvider client={client}><ConnectionStatus /></QueryClientProvider>);

  it('says the dashboard is loaded when nothing is fetching', () => {
    renderWith(new QueryClient());
    expect(screen.getByText(/Dashboard loaded/)).toBeInTheDocument();
  });

  it('says the server is waking up while a request is being retried', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: shouldRetryQuery, retryDelay: 60_000 } } });
    client.fetchQuery({ queryKey: ['x'], queryFn: () => Promise.reject(new ApiError('down', 503)) }).catch(() => {});
    renderWith(client);
    expect(await screen.findByText(/Waking up the server/)).toBeInTheDocument();
    client.cancelQueries();
  });
});
