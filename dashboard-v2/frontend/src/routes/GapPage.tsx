import { keepPreviousData, useQuery } from '@tanstack/react-query';
import type { SortingState } from '@tanstack/react-table';
import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';

import { api } from '../lib/api';
import { Filters } from '../features/pricing/gap-analysis/Filters';
import { GapTable } from '../features/pricing/gap-analysis/GapTable';
import type { FilterResponse, GapResponse } from '../types/pricing';


const filterKeys = [
  'country',
  'brand',
  'memory',
];


export function GapPage({ initialFilters, initialGap }: { initialFilters?: FilterResponse; initialGap?: GapResponse }) {

  const [params, setParams] = useSearchParams();
  // Remounts the filters on reset, which also drops text still being typed.
  const [resets, setResets] = useState(0);


  const filterParams = new URLSearchParams();

  filterKeys.forEach((k) =>
    params
      .getAll(k)
      .forEach((v) =>
        filterParams.append(k, v)
      )
  );


  const filters = useQuery({
    queryKey: [
      'filters',
      filterParams.toString(),
    ],

    queryFn: () =>
      api.filters(filterParams),

    initialData: filterParams.toString() ? undefined : initialFilters,
  });


  const request = new URLSearchParams(params);
  // Links saved before the SKU list became a search box must not filter unseen.
  request.delete('sku');


  request.set(
    'page',
    params.get('page') ?? '1'
  );


  // Pagination default page size
  request.set(
    'pageSize',
    '50'
  );


  const gaps = useQuery({
    queryKey: [
      'gaps',
      request.toString(),
    ],

    queryFn: () =>
      api.gap(request),

    // Keep the table in place while the next search or page loads.
    placeholderData: keepPreviousData,

    initialData: params.toString() ? undefined : initialGap,

  });



  const sort: SortingState =
    params.get('sort')
      ? [
          {
            id: params.get('sort')!,
            desc:
              params.get('direction') !== 'asc',
          },
        ]
      : [];



  function onSort(value: SortingState) {

    const next =
      new URLSearchParams(params);


    if (value[0]) {

      next.set(
        'sort',
        value[0].id
      );


      next.set(
        'direction',
        value[0].desc
          ? 'desc'
          : 'asc'
      );

    } else {

      next.delete('sort');
      next.delete('direction');

    }


    next.delete('page');

    setParams(next);
  }



  function page(delta:number) {

    const next =
      new URLSearchParams(params);


    next.set(
      'page',
      String(
        Math.max(
          1,
          Number(params.get('page') ?? 1)
          + delta
        )
      )
    );


    setParams(next);
  }



  return (

    <>

      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">

        <div>

          <p className="text-sm font-semibold text-blue-700">
            Pricing Intelligence
          </p>

          <h1 className="text-3xl font-bold tracking-tight">
            Price Gap Analysis
          </h1>

          <p className="mt-1 text-slate-500">
            Each country's latest crawl day (today, or yesterday until today's crawl syncs), compared with local competitors.
          </p>

        </div>


        <div className="text-right text-xs text-slate-500">

          Last Data Update:

          <strong>
            {gaps.data?.meta?.dataAsOf ?? '—'}
          </strong>


          {
            gaps.data?.meta?.stale &&
            <span className="ml-2 rounded bg-amber-100 px-2 py-1 font-bold text-amber-700">
              Stale data
            </span>
          }

        </div>

      </div>



      <section className="mb-5 rounded-xl border bg-white p-4 shadow-sm">


        <div className="mb-3 flex justify-between">

          <h2 className="font-semibold">
            Filters
          </h2>


          <button
            className="text-sm font-semibold text-blue-700"
            onClick={() => {
              setParams({});
              setResets((count) => count + 1);
            }}
          >
            Reset Filters
          </button>


        </div>


        <Filters
          key={resets}
          data={filters.data}
          params={params}
          set={setParams}
        />

        {filters.isError && (
          <div className="mt-3 flex items-center justify-between rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700">
            <span>{filters.data ? 'Could not refresh filter options. Showing saved options.' : 'Filter options are temporarily unavailable.'}</span>
            <button className="font-semibold underline" onClick={() => filters.refetch()}>
              Retry
            </button>
          </div>
        )}


      </section>




      <section className="overflow-hidden rounded-xl border bg-white shadow-sm">


        {
          gaps.isLoading

          ?

          <div className="p-12 text-center text-slate-500">
            Loading pricing data…
          </div>


          :

          gaps.isError && !gaps.data

          ?

          <div className="p-12 text-center">

            <h2 className="font-bold text-red-700">
              API unavailable
            </h2>


            <p className="mt-2 text-slate-500">
              Pricing data is temporarily unavailable.
              Please try again.
            </p>

          </div>


          :


          (gaps.data?.rows?.length ?? 0) === 0

          ?

          <div className="p-12 text-center text-slate-500">
            No prices match these filters.
          </div>


          :

          <>
            {gaps.isError && (
              <div className="m-4 flex items-center justify-between rounded-lg bg-amber-50 px-4 py-3 text-sm text-amber-800">
                <span>Could not refresh pricing data. Showing the last successful result.</span>
                <button className="font-semibold underline" onClick={() => gaps.refetch()}>Retry</button>
              </div>
            )}
            <GapTable
              rows={gaps.data?.rows ?? []}
              sort={sort}
              onSort={onSort}
            />
          </>

        }



        <footer
          className="
            flex
            items-center
            justify-between
            border-t
            bg-slate-50
            px-4
            py-3
            text-sm
          "
        >

          <span>
            {gaps.data?.pagination?.total ?? 0}
            {' '}
            total rows
          </span>


          <div className="flex items-center gap-3">


            <button
              disabled={
                (gaps.data?.pagination?.page ?? 1) <= 1
              }
              onClick={() => page(-1)}
              className="
                rounded
                border
                bg-white
                px-3
                py-1.5
                disabled:opacity-40
              "
            >
              Previous
            </button>


            <span>
              Page
              {' '}
              {gaps.data?.pagination?.page ?? 1}
              {' '}
              of
              {' '}
              {gaps.data?.pagination?.totalPages ?? 1}
            </span>


            <button
              disabled={
                (gaps.data?.pagination?.page ?? 1)
                >=
                (gaps.data?.pagination?.totalPages ?? 1)
              }
              onClick={() => page(1)}
              className="
                rounded
                border
                bg-white
                px-3
                py-1.5
                disabled:opacity-40
              "
            >
              Next
            </button>


          </div>


        </footer>


      </section>


    </>

  );
}
