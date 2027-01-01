import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { goldenEyeApi } from '../lib/goldenEyeApi';
import { GoldenEyePage } from '../routes/GoldenEyePage';
import { formatTimes, formatViews } from '../routes/goldenEyeShared';
import { PricingAccessGate } from '../routes/PricingAccessGate';
import type { GoldenEyeDashboard, GoldenEyeVideo } from '../types/goldenEye';

const video = (id: string, extra: Partial<GoldenEyeVideo>): GoldenEyeVideo => ({
  video_id: id, url: `https://www.tiktok.com/@shop/video/${id}`, account: 'shop', published: '2026-12-01', group: 'GM', type: 'viral',
  title: `Video ${id}`, views: 1000, times_usual: 5, breakdown: null, ...extra,
});
const data: GoldenEyeDashboard = {
  videos: [
    video('1', { views: 50_000, compare_with: '3', breakdown: { video_id: '1', product_short: 'Lamp', why: 'Lights up', storyboard: '0–3s: box: closed | 4s: lit' } }),
    video('2', { group: 'Fashion', possible_paid_boost: 'yes', title: 'Coat', card: { name: 'Winter haul', is_product: false } }),
    video('3', { type: 'normal', breakdown: { video_id: '3', product_short: 'Fan', why: 'No demo' } }),
  ],
  insights: [{ finding: 'Finding one', status: 'Still a theory', evidence: 'Small sample' }],
  skippedRows: 0, meta: { loadedAt: '2026-12-29T00:00:00Z', stale: false },
};
// jsdom has no modal dialogs.
HTMLDialogElement.prototype.showModal = function showModal() { this.open = true; };
HTMLDialogElement.prototype.close = function close() { this.open = false; };

const open = (path: string) => render(<QueryClientProvider client={new QueryClient()}><MemoryRouter initialEntries={[path]}><GoldenEyePage /></MemoryRouter></QueryClientProvider>);

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); window.sessionStorage.clear(); });

describe('Golden Eye', () => {
  it('shows cards and a product ranking, and opens the same pop-up from both', async () => {
    vi.spyOn(goldenEyeApi, 'dashboard').mockResolvedValue(data);
    open('/golden-eye');
    const row = await screen.findByRole('group', { name: 'General merchandise' });
    const ranking = screen.getByRole('complementary', { name: 'Product ranking' });
    expect(within(ranking).queryByText('Winter haul')).toBeNull(); // not a single product
    expect(screen.queryByText('Fan')).toBeNull(); // ordinary videos are only for comparison
    fireEvent.click(within(row).getByText('Lamp'));
    expect(within(screen.getByRole('dialog')).getByText('box: closed')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    fireEvent.click(within(ranking).getByText('Lamp'));
    fireEvent.click(within(screen.getByRole('dialog')).getByText('Fan'));
    expect(within(screen.getByRole('dialog')).getByText('Why it stayed ordinary')).toBeTruthy();
  });

  it('filters by category, search and possible paid boosts', async () => {
    vi.spyOn(goldenEyeApi, 'dashboard').mockResolvedValue(data);
    open('/golden-eye?group=Fashion');
    expect(await screen.findByText('Winter haul')).toBeTruthy();
    expect(screen.queryByText('Lamp')).toBeNull();
    fireEvent.click(screen.getByRole('checkbox'));
    expect(screen.getByText(/No videos match/)).toBeTruthy();
    fireEvent.click(screen.getByRole('link', { name: /All categories/ }));
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'nothing' } });
    expect(screen.getByText(/No videos match/)).toBeTruthy();
  });

  it('dragging a row scrolls it without opening a card', async () => {
    vi.spyOn(goldenEyeApi, 'dashboard').mockResolvedValue(data);
    open('/golden-eye');
    const row = await screen.findByRole('group', { name: 'General merchandise' });
    const pointer = (type: string, clientX: number) => fireEvent(row, Object.assign(new MouseEvent(type, { bubbles: true, clientX, buttons: 1 }), { pointerType: 'mouse' }));
    pointer('pointerdown', 200);
    pointer('pointermove', 120);
    pointer('pointerup', 120);
    expect(row.scrollLeft).toBe(80);
    fireEvent.click(within(row).getByText('Lamp'));
    expect(screen.queryByRole('dialog')).toBeNull();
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
