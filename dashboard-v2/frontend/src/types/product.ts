export interface ProductMeta {
  dataAsOf: string | null;
  voiceAsOf?: string | null;
  priceAsOf?: string | null;
  pricingPending?: boolean;
  cacheGeneratedAt: string;
  stale: boolean;
}

export interface ProductSkuOption {
  skuId: string;
  venture: string;
  brand: string;
  model: string;
  memory: string | null;
  label: string;
}

export interface ProductFiltersResponse {
  options: {
    ventures: string[];
    brands: string[];
    models: string[];
    memories: string[];
    skus: ProductSkuOption[];
  };
  meta: ProductMeta;
}

export interface ProductFeatureField {
  key: string;
  label: string;
  suffix?: string;
}

export interface ProductFeatureGroup {
  id: string;
  label: string;
  fields: ProductFeatureField[];
}

export interface VoiceTopic {
  label: string;
  groupId: string | null;
  mentions: number;
  positive: number;
  negative: number;
}

export interface VoiceGroupSignal {
  mentions: number;
  positive: number;
  negative: number;
}

export interface ProductVoice {
  scope: 'sku' | 'model';
  modelReviewCount: number;
  productIds: string[];
  reviewCount: number;
  ratedCount: number;
  averageRating: number | null;
  positiveRate: number | null;
  negativeRate: number | null;
  latestReview: string | null;
  recentReviewCount: number;
  recentAlertCount: number;
  topPraise: string | null;
  topComplaint: string | null;
  topics: VoiceTopic[];
  groupSignals: Record<string, VoiceGroupSignal>;
}

export interface ComparedProduct {
  skuId: string;
  venture: string;
  brand: string;
  model: string;
  memory: string | null;
  productUrl: string | null;
  darazUrl: string | null;
  specStatus: string | null;
  specSources: string[];
  voice?: ProductVoice | null;
  mrpAsOf?: string | null;
  mrpSource?: string | null;
  specs: Record<string, string | number | null>;
}

export interface ProductComparisonResponse {
  products: ComparedProduct[];
  groups: ProductFeatureGroup[];
  warnings: string[];
  meta: ProductMeta;
}

