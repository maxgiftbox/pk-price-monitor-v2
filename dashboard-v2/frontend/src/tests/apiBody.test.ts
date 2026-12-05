import { afterEach, describe, expect, it, vi } from 'vitest';

import { ApiError, api, isRetryableApiError } from '../lib/api';

describe('reading the response body', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('retries a body that was cut off', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{"rows":[{"id":"a"', { status: 200 })));
    const error = await api.filters(new URLSearchParams()).catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.message).toBe('Data arrived incomplete.');
    expect(isRetryableApiError(error)).toBe(true);
  });

  it('times out a body that stalls after the headers arrived', async () => {
    let abort: (() => void) | undefined;
    vi.spyOn(window, 'setTimeout').mockImplementation((handler) => {
      if (typeof handler === 'function') abort = handler as () => void;
      return 1;
    });
    vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => ({
      ok: true,
      status: 200,
      text: () => new Promise<string>((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')));
      }),
    }) as unknown as Response));
    const request = api.filters(new URLSearchParams());
    await Promise.resolve(); await Promise.resolve();
    abort?.();
    await expect(request).rejects.toThrow('Data request timed out.');
  });
});
