import { lazy, type ComponentType } from 'react';

const RELOAD_KEY = 'el-page-reload-at';
const RELOAD_GUARD_MS = 60_000;

/**
 * Load a page only when it is opened, so the first visit downloads just that page.
 *
 * Each deploy replaces the page files. Someone who opened the dashboard before a
 * deploy and then switches page asks for a file that no longer exists; reload once
 * to pick up the new version instead of showing an error. The guard stops a reload
 * loop when the file is missing for another reason.
 */
export function loadPage<T>(load: () => Promise<T>, storage: Storage = window.sessionStorage, reload: () => void = () => window.location.reload()): Promise<T> {
  return load().catch((error: unknown) => {
    const last = Number(storage.getItem(RELOAD_KEY) ?? 0);
    if (Date.now() - last > RELOAD_GUARD_MS) {
      storage.setItem(RELOAD_KEY, String(Date.now()));
      reload();
      return new Promise<T>(() => {}); // the page is reloading
    }
    throw error;
  });
}

export function lazyPage<M, K extends keyof M>(load: () => Promise<M>, name: K) {
  return lazy(() => loadPage(load).then((module) => ({ default: module[name] as ComponentType })));
}
