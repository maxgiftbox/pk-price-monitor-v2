export type ConsumerVoiceFilters = {
  options: {
    ventures: string[];
    brands: string[];
    products: { id: string; ids: string[]; name: string; brand: string; venture: string }[];
    dateRange: { min: string | null; max: string | null };
  };
  meta?: ConsumerVoiceMeta;
};

export type ConsumerVoiceMeta = {
  filteredCount?: number;
  sourceCount?: number;
  dataAsOf?: string | null;
  cacheGeneratedAt?: string;
  stale?: boolean;
};

export type ConsumerVoiceDashboard = {
  metrics?: {
    averageRating: number | null;
    positiveRate: number | null;
    reviewCount: number;
    ratedReviewCount: number;
    imageReviewCount: number;
  };
  dimensions?: { dimension: string; score: number | null }[];
  stars?: { rating: number; count: number }[];
  tags?: { label: string; count: number; sentiment: "positive" | "neutral" | "negative" }[];
  alerts?: {
    commentId?: string | null;
    productId: string;
    productName: string;
    venture: string;
    rating: number | null;
    review: string;
    reasons: string[];
    date: string | null;
  }[];
  reviews?: {
    id: string;
    commentId?: string | null;
    productId: string;
    productName: string;
    brand: string;
    venture: string;
    date: string | null;
    rating: number | null;
    sentiment: "positive" | "neutral" | "negative";
    review: string;
    upvotes: number;
    tags: string[];
    images: string[];
  }[];
  meta?: ConsumerVoiceMeta;
};

export type ConsumerVoiceDownload = {
  password: string;
  venture: string[];
  brand: string[];
  productId: string[];
  sentiment: string;
  dateFrom: string | null;
  dateTo: string | null;
};
