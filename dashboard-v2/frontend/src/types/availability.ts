export type AvailabilityStatus = 'available' | 'unavailable' | 'unknown';

export interface AvailabilitySummary {
  products: number;
  variants: number;
  available: number;
  unavailable: number;
  unknown: number;
  availabilityRate: number | null;
  unavailableWithL30Sales: number;
}

export interface AvailabilityRow {
  runId: string;
  crawledAt: string | null;
  venture: string;
  brand: string;
  productId: string;
  darazSku: string;
  productName: string;
  memory: string | null;
  color: string;
  category: string;
  url: string;
  status: AvailabilityStatus;
  statusReason: string;
  selectedSkuVerified: boolean;
  l30Gis: number | null;
  l30Gmv: number | null;
  /** From the L30 SKU Transaction Flag; null when the flag is not filled in. */
  hasL30Sales: boolean | null;
}

export interface AvailabilityBrand extends AvailabilitySummary { brand: string }

export interface AvailabilityDashboard {
  summary: AvailabilitySummary;
  brands: AvailabilityBrand[];
  actions: AvailabilityRow[];
  rows: AvailabilityRow[];
  options: {
    ventures: string[];
    brands: string[];
    categories: string[];
    statuses: AvailabilityStatus[];
  };
  meta: {
    dataAsOf: string | null;
    cacheGeneratedAt: string;
    stale: boolean;
    coverage: number;
  };
}
