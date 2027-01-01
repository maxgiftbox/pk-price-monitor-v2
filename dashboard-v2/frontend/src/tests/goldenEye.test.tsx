import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { goldenEyeApi } from '../lib/goldenEyeApi';
import { GoldenEyePage, formatTimes, formatViews } from '../routes/GoldenEyePage';
import { PricingAccessGate } from '../routes/PricingAccessGate';
import type { GoldenEyeDashboard, GoldenEyeVideo } from '../types/goldenEye';

const video = (id: string, extra: Partial<GoldenEyeVideo>): GoldenEyeVideo => ({
  video_id: id, url: `https://www.tiktok.com/@shop/video/${id}`, account: 'shop', published: '2026-12-01', group: 'GM', type: 'viral',
  title: `Video ${id}`, views: 1000, times_usual: 5, breakdown: null, ...extra,
});
const data: GoldenEyeDashboard = {
  videos: [
    video('1', { views: 50_000, compare_with: '3', breakdown: { video_id: '1', product_short: 'Lamp', why: 'Lights up', storyboard: '0–3s: box: closed | 4s: lit' } }),
    video('2', { group: 'Fashion', possible_paid_boost: 'yes', title: 'Coat' }),
    video('3', { type: 'normal', breakdown: { video_id: '3', product_short: 'Fan', why: 'No demo' } }),
  ],
  insights: [{ finding: 'Finding one', status: 'Still a theory', evidence: 'Small sample' }],
  skippedRows: 0, meta: { loadedAt: '2026-12-29T00:00:00Z', stale: false },
};
const open = (path: string) => render(<QueryClientProvider client={new QueryClient()}><MemoryRouter initialEntries={[path]}><GoldenEyePage /></MemoryRouter></QueryClientProvider>);

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); window.sessionStorage.clear(); });

describe('Golden Eye', () => {
  it('lists only analysed viral videos and opens one with its comparison', async () => {
    vi.spyOn(goldenEyeApi, 'dashboard').mockResolvedValue(data);
    open('/golden-eye');
    fireEvent.click(await screen.findByText('Lamp'));
    expect(screen.queryByText('Coat')).toBeNull();
    expect(screen.getByText('box: closed')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Fan' })).toBeTruthy();
  });

  it('filters the library by search and possible paid boosts', async () => {
    vi.spyOn(goldenEyeApi, 'dashboard').mockResolvedValue(data);
    open('/golden-eye?tab=library');
    expect(await screen.findByText('2 of 2 videos')).toBeTruthy();
    fireEvent.click(screen.getByRole('checkbox'));
    expect(screen.getByText('1 of 2 videos')).toBeTruthy();
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'nothing' } });
    expect(screen.getByText(/No videos match/)).toBeTruthy();
  });

  it('formats large numbers', () => {
    expect([formatViews(1_276_218), formatViews(59_128), formatViews(3_757), formatTimes(8133), formatTimes(null)]).toEqual(['1.28M', '59K', '3,757', 'Over 100×', '–']);
  });

  it('keeps the page closed until the password is right', async () => {
    const replies = [[200, { authenticated: false }], [401, {}], [200, { authenticated: true, token: 't' }]] as const;
    let index = 0;
    vi.stubGlobal('fetch', vi.fn(async () => { const [status, body] = replies[index++]; return new Response(JSON.stringify(body), { status }); }));
    render(<PricingAccessGate auth={goldenEyeApi} title="Golden Eye"><p>Secret</p></PricingAccessGate>);
    const input = await screen.findByLabelText(/password/i);
    fireEvent.change(input, { target: { value: 'x' } });
    fireEvent.submit(input.closest('form')!);
    expect(await screen.findByText(/Incorrect password/)).toBeTruthy();
    expect(screen.queryByText('Secret')).toBeNull();
    fireEvent.submit(input.closest('form')!);
    await waitFor(() => expect(screen.getByText('Secret')).toBeTruthy());
    expect(window.sessionStorage.getItem('el-golden-eye-session')).toBe('t');
  });
});
