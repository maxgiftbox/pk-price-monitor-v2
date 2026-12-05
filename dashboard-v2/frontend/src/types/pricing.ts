export type Alert='Red'|'Orange'|'Green'; export type ComparisonStatus='comparable'|'daraz_out_of_stock'|'competitor_out_of_stock'|'no_competitor'|'needs_review'; export interface Meta{dataAsOf:string|null;cacheGeneratedAt:string;stale:boolean} export interface GapRow{productId:string;date:string;country:string;brand:string;sku:string;memory:string;mrp:number|null;discountPct:number|null;darazPrice:number;darazUrl:string|null;competitorPlatform:string|null;competitorPrice:number|null;competitorUrl:string|null;gapAmount:number|null;gapPct:number|null;alert:Alert|null;comparisonStatus?:ComparisonStatus|null;competitorDate?:string|null;darazStock?:string|null;competitorStock?:string|null} export interface GapResponse{rows:GapRow[];pagination:{page:number;pageSize:number;total:number;totalPages:number};meta:Meta} export interface FilterResponse{options:{countries:string[];brands:string[];skus:string[];memories:string[];dateRange:{min:string|null;max:string|null};competitors:string[]};meta:Meta}
export interface TrendRow {
  date: string;
  country: string;
  brand: string;
  platform: string;
  sku: string;
  memory: string;
  price: number;
  effectivePrice?: number | null;
  outOfStock?: boolean;
}

export interface TrendResponse {
  rows: TrendRow[];
  total: number;
  meta?: Meta;
}

export interface PricingDashboardResponse {
  filters: FilterResponse;
  todayAction: GapResponse;
  gap: GapResponse;
  trend: TrendResponse;
  meta: Meta;
}
