export type Market = 'PK' | 'BD';

export type MrpSource = 'daraz' | 'priceoye' | 'pickaboo' | 'daraz_history';

export interface ProductMapRow {
  market: Market;
  /** Lower-case brand key, e.g. "samsung". */
  brand: string;
  model: string;
  memory: string;
  mrp: number;
  price: number | null;
  source: MrpSource;
  asOf: string;
}

export interface ProductMapResponse {
  date: string | null;
  rows: ProductMapRow[];
  missing: Array<Pick<ProductMapRow, 'market' | 'brand' | 'model' | 'memory'>>;
  lookbackDays: number;
  meta: { stale: boolean; cacheGeneratedAt: string };
}
