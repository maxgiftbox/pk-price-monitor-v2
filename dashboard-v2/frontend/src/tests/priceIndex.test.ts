import { describe, expect, it } from "vitest";
import { buildPriceIndex } from "../features/pricing/trend/priceIndex";
import type { TrendRow } from "../types/pricing";

const row = (platform: string, sku: string, price: number, extra: Partial<TrendRow> = {}): TrendRow => ({
  date: "2026-12-05", country: "pk", brand: "vivo", platform, sku, memory: "8/128", price, ...extra,
});

describe("buildPriceIndex", () => {
  it("compares only products priced on both sides and averages the ratios", () => {
    const points = buildPriceIndex([
      row("daraz", "Y500", 110), row("priceoye", "Y500", 100),
      row("daraz", "Y05", 90), row("priceoye", "Y05", 100),
      // Daraz-only, high-priced product: must not move the index.
      row("daraz", "MacBook", 480000),
      // Gap above 15%: treated as a wrong match, as in the gap table.
      row("daraz", "S26+", 445), row("priceoye", "S26+", 368),
    ], ["priceoye"]);
    expect(points).toEqual([{ date: "2026-12-05", priceoye: 100, priceoye__n: 2 }]);
  });

  it("skips out-of-stock listings and prefers the after-voucher price", () => {
    const points = buildPriceIndex([
      row("daraz", "Y500", 120, { effectivePrice: 105 }), row("priceoye", "Y500", 100),
      row("daraz", "Y05", 200), row("priceoye", "Y05", 100, { outOfStock: true }),
    ], ["priceoye"]);
    expect(points[0]).toMatchObject({ priceoye: 105, priceoye__n: 1 });
  });
});
