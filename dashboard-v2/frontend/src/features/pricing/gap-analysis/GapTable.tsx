import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  useReactTable,
  type SortingState,
} from "@tanstack/react-table";

import { useMemo } from "react";

import type { GapRow } from "../../../types/pricing";
import { date, money, percent } from "../../../lib/format";


const c = createColumnHelper<GapRow>();


const showMoney = (v: number | null) =>
  v == null ? "—" : money.format(v);


const showPct = (v: number | null) =>
  v == null ? "—" : percent.format(v);


// Why a row carries no alert. Rows without a status come from an older API.
export const COMPARISON_LABELS: Record<string, { label: string; hint: string }> = {
  daraz_out_of_stock: {
    label: "Daraz OOS",
    hint: "No colour of this memory version can be bought on Daraz (Availability check), so the gap is not counted.",
  },
  competitor_out_of_stock: {
    label: "LC OOS",
    hint: "Out of stock at the competitor, so the gap is not counted.",
  },
  no_competitor: {
    label: "No match",
    hint: "No competitor price on this day or the two days before.",
  },
  needs_review: {
    label: "Check match",
    hint: "Gap above 15%: usually a wrong SKU match (edition, official vs unofficial). Not counted until checked.",
  },
};

export const GAP_PCT_HINT =
  "Gap % = (Daraz price − competitor price) ÷ competitor price. Prices are after vouchers. Red ≥ 3%, Orange above 0%, Green at or below 0%. Only in-stock listings on both sides are compared.";



export function GapTable({
  rows,
  sort,
  onSort,
}: {
  rows: GapRow[];
  sort: SortingState;
  onSort: (s: SortingState) => void;
}) {


  const columns = useMemo(
    () => [

      c.accessor("date", {
        header: "Date",
        cell: (i) => date(i.getValue()),
      }),


      c.accessor("country", {
        header: "Country",
      }),


      c.accessor("brand", {
        header: "Brand",
      }),


      c.accessor("sku", {
        header: "Model",
        cell: (i) => (
          <a
            className="font-semibold text-blue-700 hover:underline"
            href={i.row.original.darazUrl ?? undefined}
            target="_blank"
            rel="noreferrer"
          >
            {i.getValue()}
          </a>
        ),
      }),


      c.accessor("memory", {
        header: "Memory",
      }),


      c.accessor("mrp", {
        header: "MRP",
        cell: (i) => showMoney(i.getValue()),
      }),


      c.accessor("discountPct", {
        header: "Disc %",
        cell: (i) => showPct(i.getValue()),
      }),


      c.accessor("darazPrice", {
        header: "Drz Price",
        cell: (i) => (
          <a
            className="font-medium text-blue-700 hover:underline"
            href={i.row.original.darazUrl ?? undefined}
            target="_blank"
            rel="noreferrer"
          >
            {showMoney(i.getValue())}
          </a>
        ),
      }),


      c.accessor("competitorPlatform", {
        header: "LC",
        cell: (i) => (
          <a
            className="capitalize text-blue-700 hover:underline"
            href={i.row.original.competitorUrl ?? undefined}
            target="_blank"
            rel="noreferrer"
          >
            {i.getValue() ?? "—"}
          </a>
        ),
      }),


      c.accessor("competitorPrice", {
        header: "LC Price",
        cell: (i) => {
          const { competitorDate, date: rowDate } = i.row.original;
          const older = competitorDate && rowDate && competitorDate !== rowDate;
          return (
            <span>
              {showMoney(i.getValue())}
              {older && (
                <span className="block text-[10px] text-slate-400">
                  as of {date(competitorDate)}
                </span>
              )}
            </span>
          );
        },
      }),


      c.accessor("gapAmount", {
        header: "Gap",
        cell: (i) => showMoney(i.getValue()),
      }),


      c.accessor("gapPct", {
        header: () => (
          <span title={GAP_PCT_HINT} className="cursor-help underline decoration-dotted">
            Gap %
          </span>
        ),
        cell: (i) => showPct(i.getValue()),
      }),


      c.accessor("alert", {
        header: "Alert",
        cell: (i) => {

          const v = i.getValue();
          const status = COMPARISON_LABELS[i.row.original.comparisonStatus ?? ""];

          return v ? (
            <span
              className={
                `rounded-full px-2 py-1 text-xs font-bold ${
                  v === "Red"
                    ? "bg-red-100 text-red-700"
                    : v === "Orange"
                    ? "bg-orange-100 text-orange-700"
                    : "bg-emerald-100 text-emerald-700"
                }`
              }
            >
              {v}
            </span>
          ) : status ? (
            <span
              title={status.hint}
              className="cursor-help rounded-full bg-slate-100 px-2 py-1 text-xs font-semibold text-slate-600"
            >
              {status.label}
            </span>
          ) : (
            "—"
          );

        },
      }),

    ],
    []
  );



  const table = useReactTable({
    data: rows,
    columns,

    getCoreRowModel:
      getCoreRowModel(),

    manualSorting: true,

    state: {
      sorting: sort,
    },

    onSortingChange: (u) =>
      onSort(
        typeof u === "function"
          ? u(sort)
          : u
      ),
  });



  return (
    <div
      className="
        max-h-[75vh]
        overflow-auto
      "
    >

      <table
        className="
          w-full
          min-w-[1180px]
          border-collapse
          text-left
          text-sm
        "
      >


        <thead
          className="
            sticky
            top-0
            z-20
            bg-slate-100
          "
        >

          {table
            .getHeaderGroups()
            .map((g) => (

              <tr key={g.id}>

                {g.headers.map((h, n) => (

                  <th
                    key={h.id}
                    className={`
                      whitespace-nowrap
                      border-b
                      px-3
                      py-3
                      text-xs
                      uppercase
                      tracking-wide
                      text-slate-500
                      ${
                        n < 4
                        ? "sticky bg-slate-100 z-30"
                        : ""
                      }
                    `}
                    style={
                      n < 4
                        ? {
                            left:
                              [0, 92, 170, 270][n],
                          }
                        : undefined
                    }
                  >

                    <button
                      onClick={
                        h.column.getToggleSortingHandler()
                      }
                    >

                      {flexRender(
                        h.column.columnDef.header,
                        h.getContext()
                      )}

                      {
                        h.column.getIsSorted() === "asc"
                          ? " ↑"
                          : h.column.getIsSorted() === "desc"
                          ? " ↓"
                          : ""
                      }

                    </button>

                  </th>

                ))}

              </tr>

          ))}

        </thead>



        <tbody>

          {table
            .getRowModel()
            .rows
            .map((row) => (

              <tr
                key={
                  row.original.productId +
                  "-" +
                  row.original.competitorPlatform
                }
                className="
                  border-b
                  hover:bg-slate-50
                "
              >

                {row
                  .getVisibleCells()
                  .map((cell, n) => (

                    <td
                      key={cell.id}
                      className={`
                        whitespace-nowrap
                        px-3
                        py-3
                        ${
                          n < 4
                          ? "sticky bg-white z-10"
                          : ""
                        }
                      `}
                      style={
                        n < 4
                          ? {
                              left:
                                [0, 92, 170, 270][n],
                            }
                          : undefined
                      }
                    >

                      {flexRender(
                        cell.column.columnDef.cell,
                        cell.getContext()
                      )}

                    </td>

                ))}

              </tr>

          ))}

        </tbody>


      </table>

    </div>
  );
}
