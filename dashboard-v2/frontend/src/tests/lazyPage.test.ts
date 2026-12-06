import { describe, expect, it, vi } from 'vitest';

import { loadPage } from '../lib/lazyPage';

function memoryStorage(): Storage {
  const values = new Map<string, string>();
  return {
    get length() { return values.size; },
    clear: () => values.clear(),
    getItem: (key) => values.get(key) ?? null,
    key: (index) => [...values.keys()][index] ?? null,
    removeItem: (key) => { values.delete(key); },
    setItem: (key, value) => { values.set(key, value); },
  };
}

describe('loading a page on demand', () => {
  it('returns the page when its file loads', async () => {
    const reload = vi.fn();
    await expect(loadPage(async () => 'page', memoryStorage(), reload)).resolves.toBe('page');
    expect(reload).not.toHaveBeenCalled();
  });

  it('reloads once when the page file is gone after a deploy, then reports the error', async () => {
    const storage = memoryStorage();
    const reload = vi.fn();
    const missing = () => Promise.reject(new TypeError('Failed to fetch dynamically imported module'));

    void loadPage(missing, storage, reload);
    await vi.waitFor(() => expect(reload).toHaveBeenCalledTimes(1));

    // the same failure right after the reload is a real error, not an old version
    await expect(loadPage(missing, storage, reload)).rejects.toThrow('Failed to fetch dynamically imported module');
    expect(reload).toHaveBeenCalledTimes(1);
  });
});
