import { useEffect, useRef, useState } from 'react';

import type { FilterResponse } from '../../../types/pricing';

type Props = {
  data?: FilterResponse;
  params: URLSearchParams;
  set: (next: URLSearchParams, options?: { replace?: boolean }) => void;
};

const config = [
  ['country', 'Country', 'countries'],
  ['brand', 'Brand', 'brands'],
  ['memory', 'Memory', 'memories'],
  ['competitor', 'Competitor', 'competitors'],
  ['alert', 'Alert', 'alerts'],
] as const;

// Wait for a pause in typing, so one word is one request.
const SEARCH_DELAY_MS = 250;

function selectionLabel(values: string[]) {
  if (values.length === 0) return 'All';
  if (values.length === 1) return values[0];
  return `${values.length} selected`;
}

export function Filters({ data, params, set }: Props) {
  const [openKey, setOpenKey] = useState<string | null>(null);
  const filtersRef = useRef<HTMLDivElement>(null);
  const urlSearch = params.get('search') ?? '';
  const [search, setSearch] = useState(urlSearch);
  const appliedSearch = useRef(urlSearch);
  const options = {
    ...data?.options,
    alerts: ['Red', 'Orange', 'Green'],
  } as Record<string, string[] | object | undefined>;

  useEffect(() => {
    function closeOnOutsideClick(event: PointerEvent) {
      if (!filtersRef.current?.contains(event.target as Node)) {
        setOpenKey(null);
      }
    }

    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === 'Escape') setOpenKey(null);
    }

    document.addEventListener('pointerdown', closeOnOutsideClick);
    document.addEventListener('keydown', closeOnEscape);

    return () => {
      document.removeEventListener('pointerdown', closeOnOutsideClick);
      document.removeEventListener('keydown', closeOnEscape);
    };
  }, []);

  // Follow the URL when it changes from outside the box (Reset, browser Back).
  useEffect(() => {
    if (urlSearch !== appliedSearch.current) {
      appliedSearch.current = urlSearch;
      setSearch(urlSearch);
    }
  }, [urlSearch]);

  useEffect(() => {
    const value = search.trim();
    if (value === appliedSearch.current) return;
    const timer = window.setTimeout(() => {
      appliedSearch.current = value;
      const next = new URLSearchParams(params);
      if (value) next.set('search', value);
      else next.delete('search');
      next.delete('page');
      set(next, { replace: true });
    }, SEARCH_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [search, params, set]);

  function changeMany(key: string, values: string[]) {
    const next = new URLSearchParams(params);
    next.delete(key);
    values.forEach((value) => next.append(key, value));
    next.delete('page');

    if (key === 'country') {
      next.delete('brand');
      next.delete('memory');
    }
    if (key === 'brand') next.delete('memory');

    set(next);
  }

  return (
    <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-[1fr_1fr_minmax(280px,3fr)_1fr_1fr_1fr]" ref={filtersRef}>
      {config.map(([key, label, list]) => {
        const available = (options[list] as string[]) ?? [];
        const selected = params.getAll(key);

        const dropdown = (
          <div className="text-xs font-semibold text-slate-600" key={key}>
            <span>{label}</span>
            <div className="relative mt-1">
              <button
                aria-label={`${label}: ${selectionLabel(selected)}`}
                aria-expanded={openKey === key}
                className="flex w-full cursor-pointer items-center justify-between rounded-lg border bg-white px-3 py-2 text-sm font-normal text-slate-800"
                onClick={() => setOpenKey((current) => (current === key ? null : key))}
                type="button"
              >
                <span className="truncate">{selectionLabel(selected)}</span>
                <span className={`ml-2 text-slate-400 transition-transform ${openKey === key ? 'rotate-180' : ''}`}>⌄</span>
              </button>
              <div
                className={`${openKey === key ? '' : 'hidden'} absolute z-50 mt-1 max-h-64 w-full min-w-48 overflow-y-auto rounded-lg border bg-white p-2 shadow-lg`}
              >
                <label className="flex cursor-pointer items-center gap-2 rounded px-2 py-2 font-normal hover:bg-slate-50">
                  <input
                    aria-label={`All ${label}`}
                    checked={selected.length === 0}
                    onChange={() => {
                      changeMany(key, []);
                      setOpenKey(null);
                    }}
                    type="checkbox"
                  />
                  All
                </label>
                {available.map((value) => (
                  <label className="flex cursor-pointer items-center gap-2 rounded px-2 py-2 font-normal hover:bg-slate-50" key={value}>
                    <input
                      checked={selected.includes(value)}
                      onChange={(event) => {
                        const next = event.target.checked
                          ? [...selected, value]
                          : selected.filter((item) => item !== value);
                        changeMany(key, next);
                        setOpenKey(null);
                      }}
                      type="checkbox"
                    />
                    <span>{value}</span>
                  </label>
                ))}
              </div>
            </div>
          </div>
        );

        if (key !== 'brand') return dropdown;

        return [
          dropdown,
          <label className="text-xs font-semibold text-slate-600" key="search">
            <span>Product Name</span>
            <input
              className="mt-1 block w-full rounded-lg border bg-white px-3 py-2 text-sm font-normal text-slate-800 outline-none placeholder:text-slate-400 focus:border-blue-500"
              maxLength={100}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search product name, e.g. note 14 8/256"
              type="search"
              value={search}
            />
          </label>,
        ];
      })}
    </div>
  );
}
