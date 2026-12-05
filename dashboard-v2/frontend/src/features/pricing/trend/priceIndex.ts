import type { TrendRow } from "../../../types/pricing";

export const productKey = (row: TrendRow) =>
  [row.country, row.brand, row.sku, row.memory].join("|");

// Same rule as the gap table: a gap above 15% is treated as a wrong SKU match.
export const REVIEW_GAP_PCT = 0.15;

export interface IndexPoint {
  date: string;
  [series: string]: string | number;
}

/**
 * Daraz price index per competitor and day.
 *
 * Only products priced on Daraz and on that competitor on the same day, with
 * neither listing out of stock and a gap of at most 15%, take part. The index is the average of
 * Daraz ÷ competitor across those products, × 100: 100 is parity and 104 means
 * Daraz is 4% dearer. Averaging ratios keeps a 500K iPhone from outweighing a
 * 30K phone and lets PKR and BDT products share one line.
 */
export function buildPriceIndex(rows: TrendRow[], competitors: string[]): IndexPoint[] {
  const priceOf = (row: TrendRow) => row.effectivePrice ?? row.price;
  const byDate = new Map<string, Map<string, Map<string, number>>>();

  for (const row of rows) {
    if (row.outOfStock) continue;
    const price = priceOf(row);
    if (!price || price <= 0) continue;
    const platforms = byDate.get(row.date) ?? new Map<string, Map<string, number>>();
    const prices = platforms.get(row.platform) ?? new Map<string, number>();
    prices.set(productKey(row), price);
    platforms.set(row.platform, prices);
    byDate.set(row.date, platforms);
  }

  return [...byDate.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([date, platforms]) => {
      const point: IndexPoint = { date };
      const daraz = platforms.get("daraz");
      if (!daraz) return point;
      for (const competitor of competitors) {
        const theirs = platforms.get(competitor);
        if (!theirs) continue;
        const ratios: number[] = [];
        daraz.forEach((price, key) => {
          const other = theirs.get(key);
          if (other && Math.abs(price / other - 1) <= REVIEW_GAP_PCT) ratios.push(price / other);
        });
        if (!ratios.length) continue;
        const mean = ratios.reduce((sum, value) => sum + value, 0) / ratios.length;
        point[competitor] = Math.round(mean * 1000) / 10;
        point[`${competitor}__n`] = ratios.length;
      }
      return point;
    });
}
